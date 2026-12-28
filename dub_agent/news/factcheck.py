"""Fact check of the finished script against OFFICIAL sources first (v13.1).

Why: a PMGC Short said "Team Soul finished Day 1 at #11" - the official result was #9. The research digest had
taken the number from an early/mid-day article. Ranks, points, prize money and award counts are exactly what an
esports audience knows by heart, so one wrong number kills the channel's trust.

Order of trust (what the user asked for):
  1. OFFICIAL  - the organiser / publisher / broadcaster's own site, Liquipedia results tables, Wikipedia results
  2. BIG OUTLETS + big creators - AFK Gaming, Sportskeeda, Dexerto, IGN ... and what the creator says on stream
  3. otherwise the number is not said at all (the line is rewritten without it)

Every claim with a number, a rank, a score, a prize or a count in the narration, the section labels, the data
cards, the title and the cover is checked. Wrong ones are corrected in place; the voice text of a changed line is
re-written by the finishing step afterwards.
"""
from __future__ import annotations

import json
import re

from ..utils import log, warn

OFFICIAL = {
    "esports": ["liquipedia.net", "pubgmobile.com", "pubg.com", "krafton.com", "battlegroundsmobileindia.com",
                "esportsworldcup.com", "valorantesports.com", "lolesports.com", "ff.garena.com", "garena.com",
                "nodwingaming.com", "en.wikipedia.org"],
    "gaming": ["rockstargames.com", "thegameawards.com", "playstation.com", "xbox.com", "nintendo.com",
               "store.steampowered.com", "ea.com", "ubisoft.com", "krafton.com", "battlegroundsmobileindia.com",
               "en.wikipedia.org", "liquipedia.net"],
    "entertainment": ["jiohotstar.com", "colorstv.com", "sonyliv.com", "netflix.com", "en.wikipedia.org"],
}
BIG_OUTLETS = ["afkgaming.com", "sportskeeda.com", "revsportz.in", "talkesport.com", "esportsinsider.com",
               "dexerto.com", "ign.com", "gamespot.com", "pcgamer.com", "theverge.com", "polygon.com",
               "indianexpress.com", "hindustantimes.com", "ndtv.com", "timesofindia.indiatimes.com", "news18.com",
               "insidesport.in", "esportsgg.in"]

NUM = re.compile(r"\d|#|\b(first|second|third|top|last|no\.?\s*\d|pehl[aei]|dusr[aei]|teesr[aei]|"
                 r"lakh|crore|million|record|champion|winner|won|jeet)", re.I)

RULES = """You are the fact checker of a Hindi gaming/esports news channel. A wrong rank, score, prize or count is
the worst mistake we can make. Search ONLY the allowed sites. Check every claim below that contains a number, rank,
position, points, kills, prize, count, date or a winner, against the FINAL, most recent official result (not a
mid-day or preview article: if a day/match is over, use the end-of-day standings).
For each claim decide:
  ok         - the OFFICIAL BROADCAST STANDINGS below or an official site confirms it, or at least TWO independent
               outlets give exactly this value and none gives another
  wrong      - the official broadcast/site gives a different value (give the correct one)
  disputed   - sources disagree (e.g. one says 9th, another 10th, another 11th - common when teams are TIED on points
               and the tiebreak decides the rank). Never pick one: rewrite without the disputed value and say only
               what all agree on ("28 points ke saath neeche ke half mein")
  unverified - nothing found
A single outlet is NOT enough for a rank. Mid-day / "live" / "after game 4" articles are not end-of-day results.
Then write fixes for wrong and disputed claims, and - when told FINAL PASS - also for unverified ones: rewrite that line so
it no longer states the unverified number (keep it natural Hinglish, about the same length, keep the story flow).
A fix replaces the whole field. Keep labels 2-4 words CAPS; keep data_card JSON shape; keep cover_hook 2-4 words.
Return JSON only:
{"checks": [{"where": "beat 3" | "title" | "cover_hook" | "cover_text" | "label 3" | "card 3",
             "claim": "...", "verdict": "ok|wrong|disputed|unverified", "correct": "the right value or ''",
             "source": "https://... or ''"}],
 "fixes": {"beats": [{"i": 3, "narration": "...", "label": "...", "data_card": {...}}],
           "title": "", "cover_hook": "", "cover_text": ""},
 "verified_facts": ["short fact with its number (site)"]}
Leave a fix field out (or "") when it does not change."""


def _claims(script: dict) -> list[str]:
    out = []
    for k in ("title", "cover_subject", "cover_hook", "cover_text"):
        v = str(script.get(k) or "")
        if v and NUM.search(v):
            out.append(f"{k}: {v}")
    for i, b in enumerate(script.get("beats") or [], 1):
        if b.get("narration") and NUM.search(b["narration"]):
            out.append(f"beat {i}: {b['narration']}")
        if b.get("label") and NUM.search(str(b["label"])):
            out.append(f"label {i}: {b['label']}")
        if isinstance(b.get("data_card"), dict):
            out.append(f"card {i}: {json.dumps(b['data_card'], ensure_ascii=False)}")
    return out


def _kind(topic: dict) -> str:
    t = " ".join(str(topic.get(k) or "") for k in ("title", "subject", "event", "category")).lower()
    if topic.get("event") or any(w in t for w in ("pmgc", "pgc", "bgis", "bmps", "bgms", "ewc", "vct", "ffws",
                                                  "esports", "tournament", "finals", "result", "standings")):
        return "esports"
    return "entertainment" if str(topic.get("category")) == "entertainment" else "gaming"


def _apply(script: dict, fixes: dict) -> list[int]:
    changed = []
    beats = script.get("beats") or []
    for f in (fixes or {}).get("beats") or []:
        try:
            i = int(f.get("i")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(beats):
            continue
        b = beats[i]
        if str(f.get("narration") or "").strip() and f["narration"].strip() != b["narration"]:
            b["narration"] = f["narration"].strip()
            b["speak"] = ""                     # the finishing step re-writes the Hindi voice text for this line
            changed.append(i)
        if str(f.get("label") or "").strip():
            b["label"] = str(f["label"]).strip().upper()[:28]
        if str(f.get("scene") or "").strip():
            b["scene"] = str(f["scene"]).strip()
        if isinstance(f.get("scenes"), list):
            b["scenes"] = [str(x) for x in f["scenes"] if str(x).strip()][:3]
        if isinstance(f.get("data_card"), dict) and f["data_card"].get("type"):
            b["data_card"] = f["data_card"]
        elif f.get("data_card") is None and "data_card" in f:
            b["data_card"] = None
    for k in ("title", "cover_hook", "cover_text"):
        v = str((fixes or {}).get(k) or "").strip()
        if v:
            script[k] = v
    return changed


def check(script: dict, topic: dict, facts: dict, cfg: dict) -> dict:
    """Checks and corrects the script in place. Returns {"wrong": n, "unverified": n, "changed": [...], "log": [...]}."""
    from .. import llm
    res = {"wrong": 0, "unverified": 0, "changed": [], "checks": []}
    n = cfg.get("news", {})
    if not n.get("fact_check", True) or llm.provider(cfg) != "anthropic":
        return res
    claims = _claims(script)
    if not claims:
        return res
    kind = _kind(topic)
    official = list(dict.fromkeys((n.get("official_domains") or {}).get(kind, []) + OFFICIAL[kind]))[:20]
    outlets = list(dict.fromkeys((n.get("trusted_outlets") or []) + BIG_OUTLETS))[:20]
    a = cfg.get("anthropic", {})
    searches = int(a.get("factcheck_searches", 3))
    said = str(facts.get("said") or "")[:2500]
    off = str(facts.get("official_standings") or "")
    base = (f"STORY: {topic.get('title', '')}\nEVENT: {topic.get('event', '')}\n"
            + (f"OFFICIAL BROADCAST STANDINGS (read from the organiser's own stream - this beats every website):\n{off}\n"
               if off else "")
            + "".join(f"{x}  <- read from YouTube itself today: this beats every website for views and subscribers\n"
                      for x in facts.get("confirmed") or [] if str(x).startswith("MEASURED ON YOUTUBE"))
            + ("A comparison that follows from these readings is ok as well (1.45M against 504K = \"about 3x\"; 257M = 25.7 crore).\n"
               if any(str(x).startswith("MEASURED ON YOUTUBE") for x in facts.get("confirmed") or []) else "")
            + "CLAIMS TO CHECK:\n" + "\n".join(f"- {c}" for c in claims))
    log(f"   fact check: {len(claims)} claim(s) with numbers/ranks -> official sites first ({kind})")
    passes = [("official", official, False, ""), ("big outlets + the creator's own words", outlets, True,
               (f"\nWHAT THE CREATOR / CASTER SAYS IN THE SOURCE VIDEO (evidence too - a creator talking about his "
                f"own team's result counts, a guess does not):\n{said}" if said else ""))]
    pending = claims
    for name, domains, final, extra in passes:
        prompt = (base.replace("\n".join(f"- {c}" for c in claims), "\n".join(f"- {c}" for c in pending))
                  + f"\nALLOWED SITES ({name}): {', '.join(domains)}" + extra
                  + ("\nFINAL PASS: also fix every claim you still cannot verify." if final else ""))
        try:
            r, src = llm.ask_json(cfg, prompt, task=str(a.get("factcheck_task", "fast")), web=True,
                                  max_searches=searches, key="checks", max_tokens=6000, system=RULES,
                                  step="fact check", domains=domains)
        except Exception as e:  # noqa: BLE001
            warn(f"   fact check ({name}) failed: {str(e)[:100]}")
            if final:
                break
            continue
        checks = [c for c in (r.get("checks") or []) if isinstance(c, dict)]
        res["checks"] += [dict(c, tier=name) for c in checks]
        res["changed"] += _apply(script, r.get("fixes") or {})
        vf = [str(x) for x in (r.get("verified_facts") or []) if str(x).strip()]
        if vf:
            facts.setdefault("confirmed", [])
            facts["confirmed"] = [f"VERIFIED ({name}): {x}" for x in vf] + facts["confirmed"]
            for s_ in src[:4]:
                if s_.get("url") and all(s_["url"] != x.get("url") for x in facts.setdefault("sources", [])):
                    facts["sources"].insert(0, s_)
        wrong = [c for c in checks if str(c.get("verdict")).lower() in ("wrong", "disputed")]
        res["wrong"] += len(wrong)
        for c in wrong:
            log(f"     {'FIXED' if c.get('verdict') == 'wrong' else 'DISPUTED, removed'} ({name}): "
                f"{str(c.get('claim'))[:70]} -> {str(c.get('correct') or 'not stated')[:50]}")
        unv = [c for c in checks if str(c.get("verdict")).lower() == "unverified"]
        if not unv:
            break
        if final:
            res["unverified"] = len(unv)
            for c in unv:
                log(f"     not verifiable, number removed: {str(c.get('claim'))[:80]}")
            break
        keys = {str(c.get("where", "")).lower() for c in unv}
        pending = [c for c in claims if c.split(":")[0].lower() in keys] or [str(c.get("claim")) for c in unv]
    res["changed"] = sorted(set(res["changed"]))
    return res


# ------------------------------------------------------------------------- official broadcast standings
READ_SHEET = """These are numbered frames (every {step}s) from the END of an official esports broadcast: {title}.
Which frames show an OVERALL STANDINGS / POINTS TABLE (team names with total points)? Prefer the LAST full table
shown after the final match. Return JSON: {{"frames": [numbers, best first, max 2], "note": "..."}}"""
READ_TABLE = """This is the official broadcast of {title}. Read the overall standings table in the image(s) exactly:
every visible row: rank, team, total points (and WWCD/kills if shown). Copy names as written. If two images show
different tables, use the one that is later / says "overall" / "after match N" with the highest N.
Return JSON: {{"table": [{{"rank": 1, "team": "...", "points": 0}}], "title_on_screen": "...", "after": "e.g. after
match 6 / end of day 1"}}"""


def official_standings(topic: dict, cfg: dict) -> str:
    """For an esports event: download the last minutes of the organiser's own broadcast VOD, find the overall
    standings screen and read it. That table is what the fact check trusts above every website."""
    vods = [v for v in (topic.get("event_vods") or []) if not v.get("live")]
    if not vods or not cfg.get("news", {}).get("broadcast_standings", True):
        return ""
    vods.sort(key=lambda v: ("[map]" in v["title"].lower(), float(v.get("hours") or 0)))
    import subprocess
    from pathlib import Path

    import yt_dlp
    from yt_dlp.utils import download_range_func

    from .. import llm
    from ..discover import cookie_opts
    from ..utils import ensure_dir
    media = ensure_dir(Path(cfg["work_dir"]) / "news_media")
    tail = float(cfg.get("news", {}).get("standings_tail_minutes", 12)) * 60
    for v in vods[:2]:
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "noplaylist": True, **cookie_opts()}) as y:
                info = y.extract_info(v["url"], download=False)
            dur = float(info.get("duration") or 0)
            if dur < 600:
                continue
            clip = media / f"{info['id']}_tail.mp4"
            if not clip.exists():
                opts = {"quiet": True, "noplaylist": True, "format": "bv*[height<=720]+ba/b[height<=720]/b",
                        "merge_output_format": "mp4", "outtmpl": str(media / f"{info['id']}_tail.%(ext)s"),
                        "download_ranges": download_range_func(None, [(max(0.0, dur - tail), dur)]),
                        "force_keyframes_at_cuts": True, **cookie_opts()}
                limit = float(cfg.get("news", {}).get("standings_download_seconds", 240))
                try:
                    from ..utils import ydl_download
                    ydl_download(v["url"], opts, limit, "standings download")
                    ok_ = True
                except RuntimeError:
                    ok_ = False
                if not ok_:
                    warn(f"   official standings: download took over {limit:.0f}s - skipped (web sources only)")
                    for f in media.glob(f"{info['id']}_tail*"):
                        try:                    # Windows: the stopped downloader may still hold the file
                            f.unlink(missing_ok=True)
                        except OSError:
                            pass                # WinError 32 - left behind, removed by `clean` later
                    continue
            if not clip.exists():
                continue
            log(f"   official standings: reading the end of '{v['title'][:60]}'")
            step = 10
            fdir = ensure_dir(media / f"{info['id']}_tailframes")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-vf", f"fps=1/{step},scale=1280:-2",
                            str(fdir / "f%03d.jpg")], check=True)
            frames = sorted(fdir.glob("f*.jpg"))
            if not frames:
                continue
            from PIL import Image, ImageDraw
            sheets, per = [], 12
            for k in range(0, len(frames), per):
                sh = Image.new("RGB", (4 * 480, 3 * 270))
                for j, f in enumerate(frames[k:k + per]):
                    im = Image.open(f).convert("RGB").resize((480, 270))
                    ImageDraw.Draw(im).rectangle((0, 0, 58, 30), fill=(0, 0, 0))
                    ImageDraw.Draw(im).text((6, 6), str(k + j + 1), fill=(255, 255, 0))
                    sh.paste(im, ((j % 4) * 480, (j // 4) * 270))
                import io
                b = io.BytesIO()
                sh.save(b, "JPEG", quality=80)
                sheets.append(b.getvalue())
            best = []
            for k in range(len(sheets) - 1, -1, -1):           # from the end: the last table is the final one
                r, _ = llm.ask_json(cfg, READ_SHEET.format(step=step, title=v["title"]), task="fast",
                                    images=[sheets[k]], key="frames", max_tokens=400, step="official standings")
                best = [int(x) for x in (r.get("frames") or []) if str(x).isdigit() and 0 < int(x) <= len(frames)]
                if best:
                    break
            if not best:
                continue
            imgs = [frames[i - 1].read_bytes() for i in best[:2]]
            r, _ = llm.ask_json(cfg, READ_TABLE.format(title=v["title"]), task="fast", images=imgs, key="table",
                                max_tokens=1500, step="official standings")
            rows = [x for x in (r.get("table") or []) if isinstance(x, dict) and x.get("team")]
            if len(rows) < 3:
                continue
            txt = (f"{v['title']} ({r.get('title_on_screen', '')}, {r.get('after', 'end of stream')}):\n"
                   + "\n".join(f"{x.get('rank')}. {x.get('team')} - {x.get('points')} pts" for x in rows[:20]))
            log("   official standings read: " + "; ".join(f"{x.get('rank')}. {x.get('team')} {x.get('points')}"
                                                       for x in rows[:5]))
            return txt
        except Exception as e:  # noqa: BLE001
            warn(f"   could not read the official standings from {v['url']} ({str(e)[:80]})")
    return ""


# ------------------------------------------------------------------------- final review (before any rendering)
REVIEW = """You are the editor-in-chief doing the LAST read of a Hindi/Hinglish YouTube Short script before it is
voiced and rendered. Nothing goes out with a silly mistake. Read it as the viewer will hear and see it, and fix:
  1. DUPLICATES - the same question asked twice (e.g. "upar jaayegi ya neeche?" in two lines), the same fact or idea
     said twice, two sign-offs, two "comment karo". Keep ONE (the last line keeps the question + sign-off).
  2. CONTRADICTIONS - a number/rank/name that differs between the narration, a section label, a data card, the
     title, the cover (e.g. label "11TH PLACE" but narration "9th"). The VERIFIED FACTS win; if a value is not in
     them, remove it everywhere rather than guess.
  3. PROMISE - title, cover and the first line are about the same thing, and that thing is THE CHOSEN STORY below
     (not an older event from the background). Old events said as if new -> fix or add when they happened.
  4. FLOW - every line follows from the one before; no line that makes no sense, no half sentence, no filler.
  5. PICTURE = WORDS - each line lists the footage scenes shown under it (ref: description). If a scene does not show
     what the line says (a trailer while we talk about a creator's gameplay, another game, a presenter, an empty
     room), replace "scene"/"scenes" with refs from the CATALOG that do. Never invent refs.
  6. THE QUESTION (last line) must be smart: about THIS story's open stake or a real disagreement, built from the
     story's own names, answerable in one word, and its answer must NOT already be in the video. Generic or random
     questions ("best start? car mode ya wall jump", "aapko kaisa laga?") must be rewritten. If the last line has a
     versus data_card, its two options must match the question.
  6b. NO UPLOAD TALK - lines that narrate a video's title, upload time, views or "episode N" must be rewritten to
     tell what HAPPENS (use ON SCREEN / what is said); a mid-day esports table is never told as the result.
  7. NO ANNOUNCED OPINIONS - delete "Hamari raay", "Meri raay", "Seedhi baat", "My take" wording; say the insight
     plainly. No "MY TAKE" label - give a content label.
  8. The LAST line = the question + the channel's fixed sign-off "{signoff}" exactly once. Do not change
     the sign-off's words.
Change as little as possible; keep each line's length and the Hinglish style. To delete a line, give "delete": true.
Return JSON only:
{{"issues": ["short description of each problem found"],
 "fixes": {{"beats": [{{"i": 3, "narration": "...", "label": "...", "data_card": {{...}} or null, "scene": "v1#4",
                       "scenes": ["v1#6"], "delete": false}}],
           "title": "", "cover_subject": "", "cover_hook": "", "cover_text": ""}}}}
Leave out anything that does not change. If the script is clean, return {{"issues": [], "fixes": {{}}}}."""


def _norm(t: str) -> set:
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split() if len(w) > 2}


META = re.compile(r"\b(\d[\d.,]*\s*(k|m|lakh|million|mn)?\s*views?|video ka naam|upload (hua|kiya|ho)"
                  r"|aaj hi upload|naya video|episode\s*\d+\s*mein|pichle episode)", re.I)


def lint(script: dict, signoff: str = "") -> list[str]:
    """Cheap rule checks that need no AI: repeated questions/lines, more than one sign-off."""
    beats = [b for b in script.get("beats") or [] if b.get("narration")]
    issues = []
    body = [b["narration"].replace(signoff, "") if signoff else b["narration"] for b in beats]
    qs = [(k, q.strip()) for k, t in enumerate(body) for q in re.findall(r"[^.!?]*\?", t) if len(q.split()) >= 3]
    if len(qs) > 1:
        issues.append("more than one question: " + " | ".join(q for _, q in qs[:3]))
    for i in range(len(body)):
        for j in range(i + 1, len(body)):
            a, b = _norm(body[i]), _norm(body[j])
            if a and b and len(a & b) / max(1, min(len(a), len(b))) > 0.7:
                issues.append(f"lines {i + 1} and {j + 1} say nearly the same thing")
    text = " ".join(b["narration"].lower() for b in beats)
    if text.count("subscribe") > 1:
        issues.append("'subscribe' is said more than once")
    for k, t in enumerate(body, 1):
        if META.search(t):
            issues.append(f"line {k} narrates upload stats/the video title ('{META.search(t).group(0)}') - tell the "
                          "moment instead")
    return issues


def final_review(script: dict, topic: dict, facts: dict, cfg: dict, footage: list[dict] | None = None,
                 per_video: int = 14) -> dict:
    """Last read before voicing: duplicates, contradictions, flow. Fixes in place; returns {"issues", "changed"}."""
    from .. import llm
    n = cfg.get("news", {})
    signoff = next((b["cta_tail"][0] for b in reversed(script.get("beats") or []) if b.get("cta_tail")), "")
    res = {"issues": [], "changed": []}
    if not n.get("final_review", True) or not script.get("beats"):
        return res
    found = lint(script, signoff)
    beats = script["beats"]
    lines = []
    cat, desc = "", {}
    if footage:
        from .writer import scene_catalog
        cat = scene_catalog(footage, per_video, 0.0)     # same numbering as the writer used
        for vi, it in enumerate(footage):
            for sc in it.get("scenes") or []:
                if sc.get("_ref"):
                    desc[sc["_ref"]] = f"{it.get('channel', '?')}: {str(sc.get('what', ''))[:90]}"
    for i, b in enumerate(beats, 1):
        dc = json.dumps(b["data_card"], ensure_ascii=False) if isinstance(b.get("data_card"), dict) else "-"
        shown = [str(x) for x in [b.get("scene")] + list(b.get("scenes") or []) if x]
        sv = "; ".join(f"{r} = {desc.get(r, '?')}" for r in shown) or "-"
        lines.append(f"{i}. [{b.get('role', '')}] LABEL: {b.get('label') or '-'} | CARD: {dc}\n   SAYS: "
                     f"{b.get('narration', '')}\n   SHOWS: {sv}")
    verified = [x for x in facts.get("confirmed") or []][:14]
    prompt = (f"THE CHOSEN STORY: {topic.get('title', '')} - {topic.get('why_now', '')}\n"
              f"LATEST EVENT DATE: {facts.get('latest_date', '?')} (today {__import__('time').strftime('%Y-%m-%d')})\n"
              f"TITLE: {script.get('title', '')}\nCOVER: {script.get('cover_subject', '')} / {script.get('cover_hook', '')}"
              f" / {script.get('cover_text', '')}\nVERIFIED FACTS:\n" + "\n".join(f"- {x}" for x in verified)
              + (f"\nOFFICIAL STANDINGS:\n{facts['official_standings']}" if facts.get("official_standings") else "")
              + ("\nRULE CHECKS ALREADY FOUND: " + "; ".join(found) if found else "")
              + (f"\nON SCREEN: {facts['on_screen']}" if facts.get("on_screen") else "")
              + "\n\nSCRIPT:\n" + "\n".join(lines)
              + (f"\n\nCATALOG (all footage scenes you may use):\n{cat}" if cat else ""))
    try:
        r, _ = llm.ask_json(cfg, prompt, task=str(cfg.get("anthropic", {}).get("review_task_final", "write")),
                            key="issues", max_tokens=5000, system=REVIEW.format(signoff=signoff), step="final review")
    except Exception as e:  # noqa: BLE001
        warn(f"   final review failed ({str(e)[:80]}) - rule checks only")
        res["issues"] = found
        return res
    fixes = r.get("fixes") or {}
    dels = sorted({int(f["i"]) - 1 for f in (fixes.get("beats") or []) if isinstance(f, dict) and f.get("delete")
                   and str(f.get("i", "")).isdigit()}, reverse=True)
    keep = {k: v for k, v in fixes.items() if k != "beats"}
    keep["beats"] = [f for f in (fixes.get("beats") or []) if isinstance(f, dict) and not f.get("delete")]
    res["changed"] = _apply(script, keep)
    for k in ("cover_subject",):
        v = str(fixes.get(k) or "").strip()
        if v:
            script[k] = v
    for i in dels:
        if 0 <= i < len(script["beats"]) - 1 and len(script["beats"]) > 3:   # never delete the last line
            del script["beats"][i]
            res["changed"].append(-1)
    res["issues"] = [str(x) for x in (r.get("issues") or []) if str(x).strip()]
    if signoff:
        from .writer import _sign_off
        _sign_off(script["beats"], (n.get("cta") or {}))   # the sign-off stays exactly once, at the end
    left = lint(script, signoff)
    for x in res["issues"]:
        log(f"     review fixed: {x[:110]}")
    if left:
        res["left"] = left
        for x in left:
            warn(f"     still: {x}")
    return res


# ------------------------------------------------------------------------- does the footage SHOW the story?
SHOWS = """A YouTube Short is about to be written. Before paying for the script, check the footage we have.
STORY: {title}
STORY BEATS: {story}
{kind}
FOOTAGE SCENES (ref: what is on screen):
{cat}
WHAT IS SAID IN THE SOURCE (auto-transcript, may be partial):
{said}
Answer honestly: does this footage SHOW the story's key moment(s) - the thing in the title (e.g. the Lamborghini
being rented; the match / chicken dinner / standings of the tournament day)? Ads, promos, presenters, a
different episode or a different game do NOT count.
key_moment_visible: true ONLY if the exact moment the TITLE promises (the thing a viewer clicks for - the reveal,
the fail, the cheat working, the result) is visible in at least one scene you can name. If the footage only shows
the setting / generic gameplay around it, or you can only guess it from the video title, it is false - and then
shows_story is false too. Missing side details (a view count, an opinion line) do not matter.
Return JSON only, "missing" max 30 words: {{"shows_story": true, "key_moment_visible": true, "key_refs": ["v1#3"],
"missing": "what the footage does not show, or ''",
"story_from_footage": "1-2 sentences: what actually happens in this footage that a Short can tell"}}"""


def footage_check(topic: dict, items: list[dict], facts: dict, cfg: dict) -> dict:
    """Cheap Haiku check (~0.2 cents) that the footage shows the story. If not, the Short stops BEFORE the Opus
    script: a story told over unrelated clips is what made the Techno and BGMI Shorts unusable."""
    from .. import llm
    from .writer import scene_catalog
    if not cfg.get("news", {}).get("footage_check", True) or not items:
        return {"shows_story": True}
    cat = scene_catalog(items, 14, 0.0)
    kind = ("This is an ESPORTS RESULT: the footage must show the event's own matches (gameplay, kill feed,"
            " chicken dinner, standings, the winning team) - not sponsor ads or the caster desk only."
            if topic.get("event") else
            "This is a CREATOR story: the footage must come from the creator's video in which it happened.")
    try:
        r, _ = llm.ask_json(cfg, SHOWS.format(title=topic.get("title", ""), story=" -> ".join(map(str, topic.get("story") or [])),
                                              kind=kind, cat=cat[:9000], said=str(facts.get("said") or "")[:1500] or "(none)"),
                            task="fast", key="shows_story", max_tokens=1600, step="footage check")
    except Exception as e:  # noqa: BLE001
        warn(f"   footage check failed ({str(e)[:80]}) - continuing")
        return {"shows_story": True}
    from .writer import REF_SCHEME
    r["ref_scheme"] = REF_SCHEME                 # key_refs use the stable scene numbering
    log(f"   footage check: {'shows the story' if r.get('shows_story') else 'DOES NOT show the story'}"
        + (f" - missing: {r.get('missing')}" if r.get("missing") else ""))
    return r
