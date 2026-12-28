"""One brain for the news agent: Claude (Anthropic API) when ANTHROPIC_API_KEY is set, Gemini otherwise - and, opt-in
with --plan, Claude Code on your Claude Pro/Max plan (no API credits).

    ask_json(cfg, prompt, task)        -> (dict, sources)     text/JSON answers, optional live web search
    scan_video(path, start, length,..) -> [scene, ...]        footage scene log (Claude looks at frame sheets)
    usage_report()                     -> one line with tokens, searches and estimated cost of this run

Tasks pick the model:  "write" = scripts + topic choice (Sonnet), "fast" = research summaries, scans (Haiku).
"""
from __future__ import annotations

import base64
import re
import io
import os
import subprocess
import threading
import time
from pathlib import Path

from .utils import timed, log, warn

_LOCK = threading.Lock()
USAGE = {"in": 0, "out": 0, "searches": 0, "calls": 0, "cost": 0.0}
USAGE_BY: dict[str, dict] = {}      # step -> {"calls", "in", "out", "searches", "cost"}
_BAD_MODELS: set[str] = set()


# --------------------------------------------------------------------------- provider / models
def provider(cfg: dict) -> str:
    """Which brain family: "anthropic" (Claude - via Claude Code or the API) or "gemini"."""
    if uses_plan(cfg):
        return "anthropic"
    p = str(cfg.get("brain", {}).get("provider", "auto")).lower()
    if p in ("anthropic", "claude"):
        return "anthropic"
    if p == "gemini":
        return "gemini"
    return "anthropic" if os.environ.get("ANTHROPIC_API_KEY", "").strip() else "gemini"


def _claude_bin() -> str | None:
    import shutil
    return os.environ.get("DUB_CLAUDE_BIN") or shutil.which("claude") or shutil.which("claude.cmd")


PLAN_NAMES = ("claude_code", "claude-code", "plan", "pro")


def uses_plan(cfg: dict) -> bool:
    """True = every Claude call runs through the local Claude Code CLI on your Pro/Max subscription (no API
    credits). OPT-IN: `python -m dub_agent --plan ...`, DUB_BRAIN=plan in .env, or brain: provider: claude_code.
    Without it nothing changes: the API (ANTHROPIC_API_KEY) or Gemini, exactly as before."""
    p = str(cfg.get("brain", {}).get("provider", "auto")).lower()
    return (p in PLAN_NAMES or os.environ.get("DUB_BRAIN", "").strip().lower() in PLAN_NAMES) and bool(_claude_bin())


def brain_name(cfg: dict) -> str:
    if provider(cfg) != "anthropic":
        return "Gemini"
    return "Claude Code (your Pro plan - no API credits)" if uses_plan(cfg) else "Claude (Anthropic API - paid per call)"


def _acfg(cfg: dict) -> dict:
    d = {"write_model": "claude-sonnet-5-5", "fast_model": "claude-haiku-5-5", "script_model": "claude-opus-5-5",
         "max_searches_topics": 4,
         "max_searches_research": 4, "frames_per_sheet": 9, "max_sheets": 6,
         # USD per 1M tokens: input, output, cache read, cache write (same table as the edu agent)
         "price": {"sonnet": [2.0, 10.0, 0.10, 2.5], "haiku": [0.10, 0.50, 0.01, 0.125],
                   "opus": [4.0, 20.0, 0.20, 5.0], "search": 0.01}}
    d.update(cfg.get("anthropic") or {})
    return d


_CLIENT = None


def _client():
    global _CLIENT
    if _CLIENT is None:
        import anthropic
        _CLIENT = anthropic.Anthropic(max_retries=4, timeout=300)
    return _CLIENT


_MODEL_IDS: list[str] | None = None      # fetched once per run (it used to be one extra API request per call)


def _model_for(cfg: dict, task: str) -> list[str]:
    global _MODEL_IDS
    a = _acfg(cfg)
    if task == "script":                     # Opus: script + title + the final video review
        want, family = a.get("script_model") or "claude-opus-5-5", "opus"
    else:
        want = a["write_model"] if task == "write" else a["fast_model"]
        family = "sonnet" if task == "write" else "haiku"
    out = [m for m in [want] if m not in _BAD_MODELS]
    if _MODEL_IDS is None:
        try:  # newest model of the same family that this key can use, as a fallback
            with _LOCK:
                if _MODEL_IDS is None:
                    _MODEL_IDS = [m.id for m in _client().models.list(limit=50)]
        except Exception:  # noqa: BLE001
            _MODEL_IDS = []
    out += [m for m in (_MODEL_IDS or []) if family in m and m not in out and m not in _BAD_MODELS][:2]
    if task == "script" and a["write_model"] not in out:
        out.append(a["write_model"])         # no Opus access on this key -> Sonnet, never a failed video
    return out or [want]


def _add_usage(cfg: dict, model: str, usage, step: str = "other", plan: bool = False) -> None:
    p = _acfg(cfg)["price"]
    fam = "haiku" if "haiku" in model else "opus" if "opus" in model else "sonnet"
    i = getattr(usage, "input_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    o = getattr(usage, "output_tokens", 0) or 0
    stu = getattr(usage, "server_tool_use", None)
    s = (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
    pi, po, pr, pw = (list(p[fam]) + [0, 0])[:4]
    if fam == "haiku" and i + cr + cw > 100_000:      # Haiku 5.5 costs 5x on very long prompts
        pi, po, pr, pw = pi * 5, po * 5, pr * 5, pw * 5
    with _LOCK:
        USAGE["in"] += i + cr + cw
        USAGE["out"] += o
        USAGE["searches"] += s
        USAGE["calls"] += 1
        c = 0.0 if plan else (i * pi + o * po + cr * pr + cw * pw) / 1e6 + s * p["search"]
        USAGE["plan_calls"] = USAGE.get("plan_calls", 0) + (1 if plan else 0)
        USAGE["cost"] += c
        b = USAGE_BY.setdefault(step or "other", {"calls": 0, "in": 0, "out": 0, "searches": 0, "cost": 0.0})
        b["calls"] += 1
        b["in"] += i + cr + cw
        b["out"] += o
        b["searches"] += s
        b["cost"] += c


def usage_report() -> str:
    if not USAGE["calls"]:
        return ""
    if USAGE.get("plan_calls") == USAGE["calls"]:
        return (f"Claude usage this run: {USAGE['calls']} calls on your Pro plan (Claude Code), "
                f"{USAGE['in'] / 1000:.0f}K in / {USAGE['out'] / 1000:.0f}K out tokens - no API credits used. "
                "Plan usage: claude.ai -> Settings -> Usage")
    lines = [f"Claude usage this run: {USAGE['calls']} calls, {USAGE['in'] / 1000:.0f}K in / {USAGE['out'] / 1000:.0f}K out "
             f"tokens, {USAGE['searches']} web searches = about ${USAGE['cost']:.2f} (estimate)"]
    for k, b in sorted(USAGE_BY.items(), key=lambda kv: -kv[1]["cost"]):
        lines.append(f"     {k:<16} ${b['cost']:.3f}  ({b['calls']} calls, {b['in'] / 1000:.0f}K in, {b['out'] / 1000:.1f}K out"
                     f"{', ' + str(b['searches']) + ' searches' if b['searches'] else ''})")
    return "\n".join(lines)


def save_usage(path) -> None:
    from .utils import write_json
    write_json(path, {"total": USAGE, "by_step": USAGE_BY})


# --------------------------------------------------------------------------- JSON answers
def _json_from(text: str):
    from .brain import _extract_json
    return _extract_json(text or "")


def _parse_any(text: str):
    """Strict JSON first, then a repaired version (unescaped quotes, cut-off answers). None if hopeless."""
    tail = text[text.find("{") if "{" in text else 0:]
    for t in (tail, text):
        try:
            d = _json_from(t)
            if isinstance(d, (dict, list)) and d:
                return d
        except Exception:  # noqa: BLE001
            continue
    return None


_BAD_DOMAINS: set = set()


class CreditsExhausted(RuntimeError):
    """The Anthropic balance is empty. Never swallowed: a Short made after this point would be a degraded one
    (no research, Roman-text voice), so the run stops instead."""


class VoiceLimit(CreditsExhausted):
    """The voice engine's daily limit is used up. The Short waits: another voice is never put in its place."""


class Offline(CreditsExhausted):
    """No internet for an hour. The run stops and is continued later; no idea is marked as failed."""


def with_net(fn, what: str = "", tries: int = 4):
    """Run fn; when it fails because the internet is gone, wait for it and try again."""
    from .utils import is_net_error, online, wait_online
    for k in range(tries):
        try:
            return fn()
        except CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            if not is_net_error(e) or k == tries - 1:
                raise
            if online():
                time.sleep(5 * (k + 1))                     # a short hiccup, or only that server
            elif not wait_online():
                raise Offline("there was no internet connection for an hour") from e


class PlanLimitReached(CreditsExhausted):
    """Claude Code says the Pro plan's usage limit is reached (5-hour window). Stops the run like empty credits."""


def _blocked_domains(msg: str) -> set:
    """'The following domains are not accessible to our user agent: a.com, b.com' -> {"a.com", "b.com"}"""
    m = re.search(r"following domains?[^:]*:\s*([^\"'}\]]+)", msg, re.I)
    if not m:
        return set()
    return {d.strip(" .[]'\"").lower() for d in re.split(r"[,\s]+", m.group(1)) if "." in d}


def _anthropic_call(cfg: dict, content, task: str, web: bool, max_searches: int, max_tokens: int, system: str,
                    step: str = "other", domains: list[str] | None = None):
    import anthropic
    tools = [{"type": "web_search_20250305", "name": "web_search", "max_uses": int(max_searches)}] if web else []
    if tools and domains:
        tools[0]["allowed_domains"] = [d for d in domains if d not in _BAD_DOMAINS] or list(domains)      # search ONLY these sites (official sources first)
    last = None
    for model in _model_for(cfg, task):
        messages = [{"role": "user", "content": content}]
        for attempt in range(4):
            try:
                kw = {"model": model, "max_tokens": max_tokens, "messages": messages}
                if system:   # long fixed instructions are cached: re-reads cost 1/20th
                    kw["system"] = ([{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                                    if len(system) > 4000 else system)
                if tools:
                    kw["tools"] = tools
                blocks, cut = [], False
                for _turn in range(4):          # server tools can pause a long turn - continue it
                    resp = _client().messages.create(**kw)
                    _add_usage(cfg, model, resp.usage, step)
                    blocks += list(resp.content)
                    cut = resp.stop_reason == "max_tokens"
                    if resp.stop_reason != "pause_turn":
                        break
                    kw["messages"] = messages + [{"role": "assistant", "content": resp.content}]
                return model, blocks, cut
            except anthropic.NotFoundError as e:
                warn(f"Claude model {model} not available to your key - trying another")
                _BAD_MODELS.add(model)
                last = e
                break
            except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
                last = e
                wait = 20 * (attempt + 1)
                warn(f"Claude busy/limited ({type(e).__name__}) - waiting {wait}s")
                time.sleep(wait)
            except anthropic.APIStatusError as e:
                last = e
                if getattr(e, "status_code", 0) == 529:
                    time.sleep(20 * (attempt + 1))
                    continue
                bad = _blocked_domains(str(e))
                if bad and tools and tools[0].get("allowed_domains"):
                    # web search refuses some sites (they block its crawler): drop them, remember, retry
                    _BAD_DOMAINS.update(bad)
                    left = [d for d in tools[0]["allowed_domains"] if d not in _BAD_DOMAINS]
                    warn(f"   web search can't read {', '.join(sorted(bad))} - searching without them")
                    if not left:
                        tools[0].pop("allowed_domains")
                    else:
                        tools[0]["allowed_domains"] = left
                    continue
                if "credit" in str(e).lower() or "billing" in str(e).lower():
                    raise CreditsExhausted("Anthropic credit balance is too low - add credits in console.anthropic.com "
                                           "(Plans & Billing)") from e
                raise
    raise RuntimeError(f"Claude request failed: {last}")


# --------------------------------------------------------------------------- Claude Code (Pro plan) backend
_PLAN_MODELS = {"write": "sonnet", "fast": "haiku", "script": "opus"}


def _cli_json(cfg: dict, prompt: str, task: str, web: bool, max_searches: int, system: str, step: str,
              images: list[bytes] | None) -> tuple[str, list[dict]]:
    return with_net(lambda: _cli_once(cfg, prompt, task, web, max_searches, system, step, images), step)


def _cli_once(cfg: dict, prompt: str, task: str, web: bool, max_searches: int, system: str, step: str,
              images: list[bytes] | None) -> tuple[str, list[dict]]:
    """One Claude call through `claude -p` (headless Claude Code). It signs in with YOUR claude.ai login, so it
    uses the Pro/Max plan's usage, not API credits. ANTHROPIC_API_KEY is removed from its environment on purpose:
    with the key present Claude Code would bill the API instead."""
    import json as _json
    import shutil
    import tempfile
    cc = cfg.get("claude_code") or {}
    model = str(cc.get(f"{task}_model") or _PLAN_MODELS.get(task, "sonnet"))
    tmp = Path(tempfile.mkdtemp(prefix="dubcc_"))
    try:
        text = (system + "\n\n" if system else "") + prompt
        tools: list[str] = []
        if images:
            paths = []
            for k, img in enumerate(images):
                p_ = tmp / f"image_{k + 1}.jpg"
                p_.write_bytes(img)
                paths.append(str(p_))
            text = ("First look at these image(s) with the Read tool - they are what the task below is about:\n"
                    + "\n".join(paths) + "\n\n" + text)
            tools.append("Read")
        if web:
            tools += ["WebSearch", "WebFetch"]
            text += f"\n\nUse web search (at most {max_searches} searches) before answering."
        text += "\n\nYour final message must be ONLY the JSON answer (no markdown fences, no commentary)."
        cmd = [_claude_bin(), "-p", "--output-format", "json", "--model", model, "--no-session-persistence",
               "--strict-mcp-config", "--max-turns", str(int(cc.get("max_turns", 6 + 2 * max_searches if web else 4 + len(images or []))))]
        cmd += ["--tools", ",".join(tools)] if tools else ["--tools", ""]
        if tools:
            cmd += ["--allowedTools", ",".join(tools), "--add-dir", str(tmp)]
        if cc.get("effort") and task != "fast":
            cmd += ["--effort", str(cc["effort"])]
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        try:
            r = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=float(cc.get("timeout_seconds", 900)), env=env, cwd=str(tmp))
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{step}: Claude Code took too long") from None
        out = (r.stdout or "").strip()
        try:
            d = _json.loads(out.splitlines()[-1] if out else "{}")
        except ValueError:
            d = {"is_error": True, "result": out[-400:] or (r.stderr or "")[-400:]}
        res = str(d.get("result") or "")
        if d.get("is_error") or r.returncode != 0:
            low = (res + " " + (r.stderr or "")).lower()
            if any(w in low for w in ("usage limit", "limit reached", "rate limit", "out of extra usage", "5-hour")):
                raise PlanLimitReached("Claude Pro plan usage limit reached - wait for the reset shown in Claude "
                                       "(claude.ai -> Settings -> Usage) and run the same command again")
            if any(w in low for w in ("not logged in", "/login", "invalid api key", "authentication")):
                raise RuntimeError("Claude Code is not signed in to your Pro account: run  claude  once in a "
                                   "terminal and log in with your claude.ai account (choose the subscription login)")
            raise RuntimeError(f"{step}: Claude Code failed: {res[:300] or (r.stderr or '')[:300]}")
        u = d.get("usage") or {}
        from types import SimpleNamespace
        _add_usage(cfg, model, SimpleNamespace(input_tokens=u.get("input_tokens", 0),
                                               output_tokens=u.get("output_tokens", 0),
                                               cache_read_input_tokens=u.get("cache_read_input_tokens", 0),
                                               cache_creation_input_tokens=u.get("cache_creation_input_tokens", 0),
                                               server_tool_use=None), step, plan=True)
        return res, []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _sources_from(blocks) -> list[dict]:
    seen, out = set(), []
    for b in blocks:
        t = getattr(b, "type", "")
        items = []
        if t == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
            items = [(getattr(r, "title", ""), getattr(r, "url", "")) for r in b.content]
        elif t == "text":
            for c in getattr(b, "citations", None) or []:
                items.append((getattr(c, "title", ""), getattr(c, "url", "")))
        for title, url in items:
            if url and url not in seen:
                seen.add(url)
                out.append({"title": title or url, "url": url})
    return out


@timed("Claude thinking")
def ask_json(cfg: dict, prompt: str, task: str = "write", web: bool = False, max_searches: int = 4,
             max_tokens: int = 12000, system: str = "", key: str = "items", images: list[bytes] | None = None,
             step: str = "", info: dict | None = None, domains: list[str] | None = None):
    """Ask for JSON. Returns (dict, sources). With web=True the model searches the live web first.

    info (optional dict) receives {"truncated": bool}: True when the answer was cut off at the token limit even
    after one bigger retry - the caller must then treat the LAST item of any list as unfinished."""
    from .brain import as_obj
    if info is not None:
        info["truncated"] = False
    if provider(cfg) == "anthropic" and uses_plan(cfg):
        st = step or ("scan" if images else task)
        text, _ = _cli_json(cfg, prompt, task, web, max_searches, system, st, images)
        data = _parse_any(text)
        if data is None:
            warn(f"   {st}: answer was not valid JSON - asking once more")
            text, _ = _cli_json(cfg, prompt + "\n\nReply with VALID JSON only, escape quotes inside strings.",
                                task, False, 1, system, st, images)
            data = _parse_any(text)
            if data is None:
                raise RuntimeError(f"{st}: Claude did not return readable JSON twice - try the command again")
        if info is not None:
            info["truncated"] = False
        return as_obj(data, key), []
    if provider(cfg) == "anthropic":
        content = []
        for img in images or []:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.b64encode(img).decode()}})
        content.append({"type": "text", "text": prompt + "\n\nReply with the JSON only (no markdown, no commentary)."})
        st = step or ("scan" if images else task)
        model, blocks, cut = _anthropic_call(cfg, content, task, web, max_searches, max_tokens, system, st, domains)
        text = "".join(getattr(b, "text", "") for b in blocks if getattr(b, "type", "") == "text")
        if cut and not web:
            # A cut-off answer used to be "repaired" and used as if complete (half sentences ended up in videos).
            # Ask once more with double the room; only if that is cut off too do we fall back to the repair.
            bigger = int(min(max_tokens * 2, 20000))
            warn(f"   {st}: answer hit the {max_tokens}-token limit - asking again with {bigger}")
            model, blocks, cut = _anthropic_call(cfg, content, task, False, 1, bigger, system, st)
            text = "".join(getattr(b, "text", "") for b in blocks if getattr(b, "type", "") == "text")
        if cut:
            warn(f"   {st}: answer was cut off at the token limit - the last item may be incomplete")
            if info is not None:
                info["truncated"] = True
        data = _parse_any(text)
        if data is None:
            # one re-ask, without web search (the facts are already in the first answer)
            warn(f"   {st}: answer was not valid JSON - asking once more")
            content[-1] = {"type": "text", "text": prompt + "\n\nReply with VALID JSON only: escape every double quote inside "
                           "strings as \\\" (or use single quotes inside titles), no markdown, no commentary, keep it compact."}
            model, blocks2, cut2 = _anthropic_call(cfg, content, task, False, 1, int(max(max_tokens * 1.5, 1500)), system, st)
            data = _parse_any("".join(getattr(b, "text", "") for b in blocks2 if getattr(b, "type", "") == "text"))
            if cut2 and info is not None:
                info["truncated"] = True
            if data is None:
                raise RuntimeError(f"{st}: Claude did not return readable JSON twice - try the command again")
        return as_obj(data, key), (_sources_from(blocks) if web else [])
    return _gemini_json(cfg, prompt, task, web, key, images)


def _gemini_json(cfg: dict, prompt: str, task: str, web: bool, key: str, images):
    from . import brain
    client = brain._client()
    if web:
        from google.genai import types
        from . import models as M
        last = None
        for mdl in M.candidates(client, "text", [cfg["brain"].get("model", "auto")]):
            try:
                resp = client.models.generate_content(
                    model=mdl, contents=prompt,
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())],
                                                       temperature=0.4))
                srcs = []
                try:
                    for ch in (resp.candidates[0].grounding_metadata.grounding_chunks or []):
                        if getattr(ch, "web", None) and ch.web.uri:
                            srcs.append({"title": ch.web.title or ch.web.uri, "url": ch.web.uri})
                except Exception:  # noqa: BLE001
                    pass
                return brain.as_obj(brain._extract_json(resp.text or ""), key), srcs
            except Exception as e:  # noqa: BLE001
                last = e
                if M.is_gone_error(str(e)):
                    M.mark_bad(mdl)
        raise RuntimeError(f"Gemini web request failed: {last}")
    want = "pro" if task == "write" else "text"
    thinking = cfg["brain"].get("creative_thinking", "medium") if task == "write" else "low"
    return brain.as_obj(brain._generate(client, cfg, [prompt], want=want, thinking=thinking), key), []


# --------------------------------------------------------------------------- footage scanning
def _frame(path: Path, t: float, w: int = 426, h: int = 240):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
                          "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "5", "-"],
                         capture_output=True, timeout=60).stdout
    return raw or None


def _sheet(frames: list[tuple[float, bytes]], cols: int = 3) -> bytes:
    from PIL import Image, ImageDraw
    w, h = 426, 240
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, rows * h), (0, 0, 0))
    d = ImageDraw.Draw(sheet)
    try:
        from PIL import ImageFont
        font = ImageFont.load_default(size=26)
    except Exception:  # noqa: BLE001  (old Pillow)
        font = None
    for i, (t, jpg) in enumerate(frames):
        im = Image.open(io.BytesIO(jpg)).convert("RGB")
        x, y = (i % cols) * w, (i // cols) * h
        sheet.paste(im, (x, y))
        # plain SECONDS. The old "m:ss" labels were read back as one number by the model ("2:45" -> 245 s), so
        # every scene after the first minute of a trailer pointed at the wrong moment, often past the end of the video
        lab = f"{t:.0f}s"
        d.rectangle((x, y, x + 22 + 15 * len(lab), y + 34), fill=(0, 0, 0))
        d.text((x + 6, y + 3), lab, fill=(255, 255, 0), font=font)
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def scan_video(path, start: float, length: float, cfg: dict, note: str = "") -> list[dict]:
    """Scene log for [start, start+length] of a video. Claude reads timestamped frame sheets; Gemini watches video."""
    if provider(cfg) != "anthropic":
        from . import brain
        return brain.scan_chunk(Path(path), start, length, cfg, [], note)
    a = _acfg(cfg)
    per = int(a["frames_per_sheet"])
    n_frames = int(min(per * int(a["max_sheets"]), max(per * 2, length / 4)))   # ~1 frame / 4 s, 18-54 frames
    step = max(2.0, length / n_frames)
    times = [float(round(start + step * (k + 0.5))) for k in range(int(length / step))][:n_frames]
    # the file given starts at `start` (chunk files begin at 0); labels show the real time in the source video
    frames = [(t, f) for t in times if (f := _frame(Path(path), t - start))]
    if not frames:
        return []
    sheets = [_sheet(frames[i:i + per]) for i in range(0, len(frames), per)]
    prompt = f"""These {len(sheets)} image(s) are contact sheets of frames from one video, {step:.1f} s apart.
The yellow label on each frame is its time in the video in SECONDS (for example "125s" = 2 min 5 s).
Use exactly those numbers for start/end - do not convert them.
{note}
Log the usable SCENES for a news video: group neighbouring frames that show the same moment into one scene.
For each scene give start/end in SECONDS (from the labels; end = last frame's label + {step:.0f}), what is on screen,
how strong it is as a visual (score 1-10: faces/reactions, action, recognisable game/movie moments score high;
menus, black screens, logos, static text score 1-3), where the main subject is horizontally (focus_x 0-1),
and if a streamer webcam/facecam overlay is visible, its box as fractions [x, y, w, h], else null.
NEVER usable (category "junk", score 1): black or near-black frames, studio/publisher logos, title cards, credits
("music by", "a film by"), age-rating or disclaimer cards, YouTube END SCREENS (coloured panel with "watch more" /
"subscribe" boxes), sponsor reads, loading screens, an EMPTY room/chair or "starting soon"/"be right back" screen.
Score 2-3 when sponsor banners, donation/chat boxes or ID/ticker strips cover a big part of the frame.
"clean_box": when overlays (banners, chat, sponsor logos, webcam frame borders) sit on the edges, the box of the
CLEAN picture without them as fractions [x, y, w, h]; null when the frame is already clean.
"face": true when a real person's face is clearly visible.
Keep "what" under 20 words.
JSON: {{"scenes": [{{"start": 0, "end": 0, "score": 0, "category": "reaction|action|gameplay|trailer|interview|text|junk",
"what": "...", "focus_x": 0.5, "facecam": null, "clean_box": null, "face": false}}]}}"""
    try:
        data, _ = ask_json(cfg, prompt, task="fast", key="scenes", images=sheets, max_tokens=6000, step="footage scan")
    except Exception as e:  # noqa: BLE001
        warn(f"   frame scan failed: {str(e)[:120]}")
        return []
    out, bad = [], 0
    lo, hi = start - 1.0, start + length
    for s in data.get("scenes") or []:
        if not isinstance(s, dict):
            continue
        try:
            s0, s1 = float(str(s.get("start", 0)).rstrip("s")), float(str(s.get("end", 0)).rstrip("s"))
        except (TypeError, ValueError):
            continue
        if not (lo <= s0 < hi):             # a time that is not in this part of the video cannot be trusted
            bad += 1
            continue
        s1 = min(s1, hi)
        if s1 - s0 < 1.5:
            s1 = min(s0 + step, hi)
        try:
            score = float(s.get("score") or 5)
        except (TypeError, ValueError):
            score = 5.0
        out.append({**s, "start": round(s0, 2), "end": round(s1, 2), "score": score})
    if bad:
        warn(f"     {bad} scene(s) had times outside this part of the video - ignored")
    log(f"     Claude logged {len(out)} scene(s) from {len(frames)} frames")
    return out
