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
 "scores": {{"story": 1-10, "scene_match": 1-10, "hook_and_cover": 1-10, "visual_quality": 1-10,
             "text_on_screen": 1-10, "ending": 1-10}},
 "overall": 1-10,
 "verdict": "UPLOAD" | "FIX FIRST" | "SKIP",
 "why": "2 sentences max",
 "fixes": ["concrete fix, e.g. 'line 4: replace scene v2#3 (trailer) with Techno's gameplay v1#6'"],
 "better_title": "only if clearly better, else ''"}}
Rules: UPLOAD only if overall >= 7, scene_match >= 7 and no line below 5. SKIP if the story is not worth posting or
facts look wrong. Be specific; never praise for its own sake."""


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
    mode = str(a.get("video_review", "short")).lower()
    meta = read_json(vdir / "meta.json") if (vdir / "meta.json").exists() else {}
    fmt = meta.get("format", "short")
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
    log("   final video review (Opus): watching the finished Short...")
    try:
        r, _ = llm.ask_json(cfg, PROMPT.format(title=script.get("title", ""), lines=lines,
                                               facts="; ".join(str(x) for x in (facts.get("confirmed") or [])[:8])[:1500]),
                            task=str(a.get("video_review_task", "script")), images=sheets, key="verdict",
                            max_tokens=3000, step="video review (Opus)")
    except Exception as e:  # noqa: BLE001
        warn(f"   video review failed ({str(e)[:100]})")
        return None
    cost = llm.USAGE["cost"] - before
    r["review_cost_usd"] = round(cost, 4)
    write_json(vdir / "review.json", r)
    sc = r.get("scores") or {}
    bad = [x for x in (r.get("lines") or []) if isinstance(x, dict) and float(x.get("match") or 10) < 6]
    txt = [f"OPUS REVIEW: {r.get('verdict', '?')}  -  overall {r.get('overall', '?')}/10",
           "  " + "  ".join(f"{k} {v}" for k, v in sc.items()),
           f"  {r.get('why', '')}"]
    for x in bad:
        txt.append(f"  line {x.get('line')}: picture match {x.get('match')}/10 - {x.get('shows', '')} -> {x.get('problem', '')}")
    for f in (r.get("fixes") or [])[:6]:
        txt.append(f"  FIX: {f}")
    if r.get("better_title"):
        txt.append(f"  better title: {r['better_title']}")
    txt.append(f"  (review cost ${cost:.3f})")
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
    d = {k: v["cost"] - by0.get(k, 0.0) for k, v in llm.USAGE_BY.items()}
    scr = sum(v for k, v in d.items() if k.startswith("script"))
    ttl = sum(v for k, v in d.items() if k.startswith("title"))       # was Haiku (~free) before -> all of it is extra
    rev = sum(v for k, v in d.items() if k.startswith("video review"))
    extra = scr / 2 + ttl + rev
    return (f"This video: ${llm.USAGE['cost'] - c0:.2f} in Claude calls. Opus extra vs before: ~${extra:.2f} "
            f"(script ${scr / 2:.3f} + title ${ttl:.3f} + video review ${rev:.3f})")
