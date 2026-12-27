"""Final check: Opus 5.5 WATCHES the finished Short (frames of every line + the script) and decides UPLOAD / FIX / SKIP.

What it gets: the finished mp4 sampled twice per line (with captions, pills and cards burned in, exactly as a
viewer sees them) + the cover frame, the narration of each line, the verified facts and the title.
What it returns: per line "does the picture show what is said" (1-10), overall scores, a verdict, the fixes to
make, and what it would change in the title. Written to REVIEW.txt, review.json and the top of upload.txt.
Cost: ~20-25 small images + ~3K tokens of text -> about 6-9 cents per Short with Opus 5.5.
"""
from __future__ import annotations

import io
import subprocess
from pathlib import Path

from ..utils import log, read_json, warn, write_json

PROMPT = """You are the channel owner's toughest editor. Below are frames from a finished YouTube Short (in order;
each tile is labelled with its line number and second) and the script. Captions, label pills and info cards are
burned in exactly as viewers see them. Judge it like a viewer who scrolls fast, against the best Hindi gaming
news Shorts (clean, one clear story, the picture always shows what is said).

TITLE: {title}
VERIFIED FACTS: {facts}
SCRIPT (line: seconds - what is said):
{lines}

Return JSON only:
{{"lines": [{{"line": 1, "match": 1-10, "shows": "what the frames actually show (max 12 words)",
             "problem": "'' or what is wrong (mismatch, wrong game/person, empty/black/blurry frame, text covering faces,
                         unreadable card, wrong number on screen)"}}],
 "scores": {{"hook": 1-10, "readability": 1-10, "motion": 1-10, "variety": 1-10, "composition": 1-10,
             "accuracy": 1-10, "sound_sync": 1-10, "scene_match": 1-10}},
 "overall": 1-10,
 "verdict": "UPLOAD" | "FIX FIRST" | "SKIP",
 "why": "2 sentences max",
 "fixes": ["MAJOR: concrete fix, e.g. 'line 4: replace the trailer with Techno's own gameplay'", "minor: ..."],
 "better_title": "only if clearly better, else '' - ENGLISH, 45-90 characters, like the current one"}}
SCORES (the same rubric the 100K+ channels use):
  hook = the first 2 s (cover + first line + first picture) make a fast scroller stop
  readability = captions / pills / cards readable on a phone, never covering faces or the action
  motion = the picture keeps moving (no frozen frame or long static card)
  variety = shots change every 2-3 s, no shot or picture repeated
  composition = the subject is centred and big in the 9:16 frame, no black bars or tiny letterboxed video
  accuracy = every claim matches the facts and what the footage shows
               (the same clip or a look-alike picture coming back in another line = 5 or less)
  sound_sync = the picture changes land on the words they belong to (judge from line timings vs frames)
  scene_match = the frames show what each line says; a line that NAMES a game / person / team while another one is on
              screen is a match of 3 or less
Fixes start with "MAJOR:" (a viewer would notice: wrong or repeated picture, words over a face, wrong number, unclear
line) or "minor:" (only an editor would notice). List only what really is there; an empty list is a good answer.
{before}{draft}Rules: UPLOAD only if the average of the 8 scores is 8 or more AND no score is below 7 AND no line below 6 AND there is no MAJOR fix AND at most 2 minor ones.
SKIP if the story is not worth posting or facts look wrong. Otherwise FIX FIRST. Be specific; never praise for its
own sake."""


DRAFT = """THIS IS A QUICK DRAFT made from small preview clips, with a provisional cover: do not judge sharpness, colours or the
cover picture. Judge words, pictures, order, repeats, captions, cards.
"""


def _frames(mp4: Path, timeline: list[dict], total: float, tmp: Path) -> list[bytes]:
    from PIL import Image, ImageDraw
    pts = [(0, 0.25)]                                    # the cover
    for k, b in enumerate(timeline, 1):
        t0, t1 = float(b["t0"]), float(b["t1"])
        if t1 - t0 < 0.4:
            continue
        pts += [(k, t0 + (t1 - t0) * 0.3), (k, t0 + (t1 - t0) * 0.8)]
    pts = [(k, min(t, total - 0.1)) for k, t in pts][:26]
    tiles = []
    for k, t in pts:
        f = tmp / f"rv_{t:.2f}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(mp4), "-frames:v", "1",
                        "-vf", "scale=360:640", str(f)], check=False)
        if not f.exists():
            continue
        im = Image.open(f).convert("RGB")
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 150, 34), fill=(0, 0, 0))
        d.text((8, 9), f"{'COVER' if k == 0 else 'line ' + str(k)}  {t:.1f}s", fill=(255, 255, 0))
        tiles.append(im)
    sheets = []
    for i in range(0, len(tiles), 6):                    # 3x2 sheets of 360x640 tiles = 1080x1280
        sh = Image.new("RGB", (1080, 1280))
        for j, im in enumerate(tiles[i:i + 6]):
            sh.paste(im, ((j % 3) * 360, (j // 3) * 640))
        b = io.BytesIO()
        sh.save(b, "JPEG", quality=82)
        sheets.append(b.getvalue())
    return sheets


def review(vdir: Path, mp4: Path, cfg: dict) -> dict | None:
    from .. import llm
    a = cfg.get("anthropic", {})
    mode = str(a.get("video_review", "off")).lower()
    meta = read_json(vdir / "meta.json") if (vdir / "meta.json").exists() else {}
    fmt = meta.get("format", "short")
    if llm.uses_plan(cfg) and mode in ("off", ""):
        mode = "short"                         # on the Pro plan the review costs no credits: always review Shorts
    if mode in ("off", "false", "no", "0") or (mode == "short" and fmt != "short") or llm.provider(cfg) != "anthropic":
        return None
    tl_p = vdir / "timeline.json"
    if not tl_p.exists():
        return None
    timeline = read_json(tl_p)
    script = read_json(vdir / "script.json")
    facts = read_json(vdir / "facts.json") if (vdir / "facts.json").exists() else {}
    try:
        total = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                      str(mp4)], capture_output=True, text=True).stdout.strip() or 0)
    except ValueError:
        total = 0.0
    tmp = vdir / "_review"
    tmp.mkdir(exist_ok=True)
    sheets = _frames(mp4, timeline, total or float(timeline[-1]["t1"]), tmp)
    if not sheets:
        return None
    lines = "\n".join(f"{k}: {b['t0']:.1f}-{b['t1']:.1f}s [{b.get('label') or b.get('role')}] {b.get('narration', '')}"
                      for k, b in enumerate(timeline, 1))
    before = llm.USAGE["cost"]
    old = read_json(vdir / "review.json") if (vdir / "review.json").exists() else {}
    prev = ("This is a repaired version. The last review asked for:\n" + "\n".join(f"- {f}" for f in old["fixes"][:12])
            + "\nCheck each of these first: is it fixed? Same standards as last time; do not raise a score without a visible "
              "change, and do not swap solved points for matters of taste.\n") if old.get("fixes") else ""
    log("   final video review (Opus): watching the finished Short...")
    try:
        r, _ = llm.ask_json(cfg, PROMPT.format(title=script.get("title", ""), lines=lines, before=prev, draft=DRAFT if cfg.get("_draft") else "",
                                               facts="; ".join(str(x) for x in (facts.get("confirmed") or [])[:16])[:3500]),
                            task=str(a.get("video_review_task", "script")), images=sheets, key="verdict",
                            max_tokens=3000, step="video review (Opus)")
    except Exception as e:  # noqa: BLE001
        warn(f"   video review failed ({str(e)[:100]})")
        return None
    cost = llm.USAGE["cost"] - before
    r["review_cost_usd"] = round(cost, 4)
    sc0 = {k: float(v) for k, v in (r.get("scores") or {}).items() if str(v).replace(".", "", 1).isdigit()}
    if sc0:                                    # enforce the pass rule ourselves: avg >= 8, nothing below 7
        avg = sum(sc0.values()) / len(sc0)
        r["average"] = round(avg, 1)
        r["major"] = sum(1 for f in r.get("fixes") or [] if not str(f).lower().lstrip().startswith("minor"))
        r["minor"] = len(r.get("fixes") or []) - r["major"]
        strict = any(str(f).lower().lstrip().startswith(("major", "minor")) for f in r.get("fixes") or [])
        low = [x for x in r.get("lines") or [] if isinstance(x, dict) and float(x.get("match") or 10) < 6]
        if r.get("verdict") == "UPLOAD" and (avg < 8 or min(sc0.values()) < 7 or low or (strict and (r["major"] or r["minor"] > 2))):
            r["verdict"] = "FIX FIRST"
            r["why"] = (f"average {avg:.1f}, lowest {min(sc0, key=sc0.get)} {min(sc0.values()):.0f}, {r['major']} major and "
                        f"{r['minor']} minor point(s) left. " + str(r.get("why") or ""))
        elif r.get("verdict") == "FIX FIRST" and avg >= 8 and min(sc0.values()) >= 7 and not low and strict and not r["major"] \
                and r["minor"] <= 2:
            r["verdict"] = "UPLOAD"            # only 1-2 small things left = done
    write_json(vdir / "review.json", r)
    sc = r.get("scores") or {}
    bad = [x for x in (r.get("lines") or []) if isinstance(x, dict) and float(x.get("match") or 10) < 6]
    txt = [f"REVIEW: {r.get('verdict', '?')}  -  average {r.get('average', r.get('overall', '?'))}/10 "
           f"(pass = 8+ average, nothing under 7, no major point, at most 2 minor)",
           "  " + "  ".join(f"{k} {v}" for k, v in sc.items()),
           f"  {r.get('why', '')}"]
    for x in bad:
        txt.append(f"  line {x.get('line')}: picture match {x.get('match')}/10 - {x.get('shows', '')} -> {x.get('problem', '')}")
    for f in (r.get("fixes") or [])[:6]:
        txt.append(f"  FIX: {f}")
    if r.get("better_title"):
        txt.append(f"  better title: {r['better_title']}")
    txt.append("  (reviewed on your Pro plan - no API cost)" if llm.uses_plan(cfg) else f"  (review cost ${cost:.3f})")
    block = "\n".join(txt)
    (vdir / "REVIEW.txt").write_text(block + "\n", encoding="utf-8")
    up = vdir / "upload.txt"
    if up.exists():
        up.write_text(block + "\n\n" + up.read_text(encoding="utf-8"), encoding="utf-8")
    log("   " + block.replace("\n", "\n   "))
    return r


def snapshot() -> tuple[float, dict]:
    from .. import llm
    return llm.USAGE["cost"], {k: v["cost"] for k, v in llm.USAGE_BY.items()}


def cost_line(snap: tuple[float, dict]) -> str:
    """'This Short: $0.31 in Claude calls (Opus extra vs Sonnet ~$0.12: script/title $0.05 + video review $0.07)'.
    Opus 5.5 costs 2x Sonnet 5.5 per token, so the extra for the Opus script/title steps = half of what they cost."""
    from .. import llm
    c0, by0 = snap
    if llm.uses_plan({}) and llm.USAGE.get("plan_calls") == llm.USAGE["calls"]:
        return "This video: made with Claude Code on your Pro plan - no API credits used."
    d = {k: v["cost"] - by0.get(k, 0.0) for k, v in llm.USAGE_BY.items()}
    scr = sum(v for k, v in d.items() if k.startswith("script"))
    ttl = sum(v for k, v in d.items() if k.startswith("title"))       # was Haiku (~free) before -> all of it is extra
    rev = sum(v for k, v in d.items() if k.startswith("video review"))
    extra = scr / 2 + ttl + rev
    return (f"This video: ${llm.USAGE['cost'] - c0:.2f} in Claude calls. Opus extra vs before: ~${extra:.2f} "
            f"(script ${scr / 2:.3f} + title ${ttl:.3f} + video review ${rev:.3f})")
