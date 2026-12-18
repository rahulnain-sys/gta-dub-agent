"""FOOTAGE FIRST: the latest GTA 6 videos -> their best 40-50 s -> a Short told from what is ON SCREEN.

python -m dub_agent gta            ideas from the newest GTA 6 uploads/streams of the watch list (~1 cent per video)
python -m dub_agent pick 2         make it (the same pick as for `options`)

Why: `options` wrote a story from a video's TITLE, then paid to scan the video, and most ideas died there
("then came the elections" - the clips showed walking). Here the clips are watched first and the idea is written
from them, so it cannot fail the footage check. No headlines, news feeds, event radar or topic-picker call.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, warn, write_json

GENERIC = ("the single most exciting, funny or surprising moment of this video - a chase, crash, robbery, stunt, "
           "fail, secret found, big reaction - something a 45-second Short can show from start to payoff")

IDEA = """You write YouTube Shorts for "Khabar Yaha Waha Ki" (Hindi voice-over, GTA 6 creator moments).
Below is what is ON SCREEN in the best parts of ONE fresh video ({channel}: "{title}", {views:,} views, uploaded
{hours:.0f}h ago), scene by scene, plus what is said (auto-transcript, Hindi auto captions are poor).
SCENES:
{cat}
SAID:
{said}
Write ONE Short told ONLY from these scenes: who does what, what goes wrong or surprises, the payoff. Never add
anything that is not in the scenes or the transcript (no invented police chase, money amount or quote).
If nothing here is a story (menus, loading, talking head, ads, generic driving with no event), say usable=false.
Title style (proven, 100K+ views on the benchmark): "<Creator> <did a specific thing> in GTA 6. <Short twist>." -
English, 45-90 characters, past tense, creator name first, ends with " 🎮". No view counts.
Return JSON only: {{"usable": true, "title": "...", "hook": "first spoken line, Hinglish, stops the scroll",
"angle": "one line", "story": ["setup", "what went wrong / surprised", "the turn", "payoff"],
"key_refs": ["v1#2"], "on_screen": "2 sentences: what the clips really show", "score": 1-10, "why_not": ""}}"""


def _candidates(cfg: dict, n: int) -> list[dict]:
    from .scout import recent_footage
    from .topics import is_gta_title, scan_hype
    nc = cfg.get("news", {})
    used = recent_footage(float(nc.get("footage_reuse_days", 10)))
    max_h = float(nc.get("gta_max_hours", 72))
    rank = {s.lower(): i for i, s in enumerate(nc.get("star_creators") or [])}
    vids = [x for x in scan_hype(cfg, "gaming", keep_all=True)
            if is_gta_title(x.get("title", "")) and not x.get("is_short") and float(x.get("hours") or 999) <= max_h
            and x["url"].split("v=")[-1][:11] not in used]
    vids.sort(key=lambda x: (rank.get(str(x.get("handle", "")).lower(), 99), -float(x.get("hype") or 0)))
    out, seen = [], set()
    for x in vids:                              # one video per channel: the star's newest, else the hottest
        if x.get("handle") in seen:
            continue
        seen.add(x.get("handle"))
        out.append(x)
    log(f"   {len(vids)} GTA 6 upload(s) in the last {max_h:.0f}h from the watch list; checking {min(n, len(out))}: "
        + "; ".join(f"{x.get('channel', '')}: {x['title'][:40]}" for x in out[:n]))
    return out[:n]


def _one(x: dict, cfg: dict, media: Path) -> dict | None:
    """Best moments of one video -> scenes -> an idea written from them (or None)."""
    from .. import llm
    from .make import _merge_same_video
    from .scout import VideoBlocked, locate_story, mine_video
    from .writer import scene_catalog
    who = f"{x.get('channel', '')}: {x['title'][:50]}"
    try:
        moms = mine_video(cfg, x, media, 3)                     # YouTube's 'most replayed' spots, if it has them
        if not moms:                                            # too fresh for the graph: find it in the captions
            r = locate_story(cfg, x["url"], x["title"], GENERIC)
            win = [[m["start"], m["end"]] for m in r.get("moments") or []][:3]
            moms = mine_video(cfg, x, media, 3, sample_if_no_heatmap=True, windows=win or None)
    except VideoBlocked as e:
        log(f"   skip {who} (blocked: {str(e)[:60]})")
        return None
    except Exception as e:  # noqa: BLE001
        log(f"   skip {who} ({str(e)[:80]})")
        return None
    if not moms:
        log(f"   skip {who} (no clip could be made)")
        return None
    items = _merge_same_video([{"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"],
                                "duration": m["duration"], "scenes": m["scenes"], "prescanned": True,
                                "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]}
                               for m in moms])
    said = "\n".join(m.get("said") or "" for m in moms)[:1800]
    try:
        r, _ = llm.ask_json(cfg, IDEA.format(channel=x.get("channel", ""), title=x["title"],
                                             views=int(x.get("views") or 0), hours=float(x.get("hours") or 0),
                                             cat=scene_catalog(items, 20, 0.0)[:9000], said=said or "(none)"),
                            task="fast", key="usable", max_tokens=1600, step="idea from footage")
    except Exception as e:  # noqa: BLE001
        from ..llm import CreditsExhausted
        if isinstance(e, CreditsExhausted):
            raise
        log(f"   skip {who} (idea call failed: {str(e)[:60]})")
        return None
    if not r.get("usable") or not r.get("title") or len([b for b in r.get("story") or [] if b]) < 3:
        log(f"   skip {who} (no story on screen: {str(r.get('why_not') or '')[:80]})")
        return None
    src = {"title": x["title"], "channel": x.get("channel", ""), "url": x["url"], "views": x.get("views"),
           "hours": x.get("hours")}
    m0 = moms[0]
    at = min(float(s["start"]) for it in items for s in it["lowres_sections"])
    sc = int(r.get("score") or 6)
    t = {"title": str(r["title"]), "hook": str(r.get("hook") or ""), "angle": str(r.get("angle") or ""),
         "story": [str(b) for b in r["story"]][:5], "format": "story", "subject": "creator", "category": "gaming",
         "creator": x.get("channel", ""), "names": [x.get("channel", ""), "GTA 6"],
         "footage_queries": [x["title"]], "footage_urls": [x["url"]], "source_videos": [src],
         "why_now": f"{int(x.get('views') or 0):,} views, uploaded {float(x.get('hours') or 0):.0f}h ago",
         "scorecard": {"format": 9, "fresh": 9, "story": sc, "india": 9 if x.get("star") else 6, "visual": 8,
                       "total": 50 + sc}, "footage_first": True,
         "moment": dict(m0, said=said),
         "_footage": items,
         "_footage_check": {"shows_story": True, "key_moment_visible": True, "key_refs": r.get("key_refs") or [],
                            "story_from_footage": str(r.get("on_screen") or "")},
         "_facts": {"summary": str(r.get("on_screen") or ""),
                    "confirmed": [f"On screen in {x.get('channel', '')}'s video \"{x['title']}\": "
                                  + str(r.get("on_screen") or "")], "claimed": [], "timeline": [],
                    "numbers": [], "people": [x.get("channel", "")], "open_questions": [], "said": said,
                    "in_video": str(r.get("on_screen") or ""), "gate_ok": True,
                    "sources": [{"title": f"{x.get('channel', '')}: {x['title']}", "url": x["url"]}],
                    "note": "footage first: the story is what the clips show - no web research"},
         "verified": {"status": "scanned", "video": who[:70], "at": f"{int(at) // 60}:{int(at) % 60:02d}"}}
    log(f"   OK   {t['title'][:70]}  <- {who}")
    return t


def gta_options(cfg: dict, videos: int = 8) -> Path:
    from .. import llm
    from .make import OPTIONS_FILE, _finish_batch
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_options")
    log(f"Footage first: the newest GTA 6 videos -> their best moments -> Shorts ideas "
        f"({'Claude' if llm.provider(cfg) == 'anthropic' else 'Gemini'})")
    cands = _candidates(cfg, videos)
    if not cands:
        warn("No fresh GTA 6 upload found on the watch list. Try later, or:  python -m dub_agent options")
        return batch
    media = Path(cfg["work_dir"]) / "moments"
    with ThreadPoolExecutor(max_workers=2) as ex:
        found = list(ex.map(lambda x: _one(x, cfg, media), cands))
    opts = sorted([t for t in found if t], key=lambda t: -t["scorecard"]["total"])
    write_json(batch / OPTIONS_FILE, {"made": stamp, "focus": "gta", "options": opts, "headlines": []})
    write_json(ensure_dir(Path(cfg["work_dir"]) / "memory") / "last_options.json", {"dir": str(batch)})
    lines = [f"\n{len(opts)} GTA 6 Short(s) - each written from clips already downloaded and watched:"]
    for i, t in enumerate(opts, 1):
        v = t["verified"]
        lines += [f"\n{i:>2}. {t['title']}", f"    from {v['video']} @ {v['at']}  ({t['why_now']})",
                  f"    ON SCREEN: {t['_footage_check']['story_from_footage'][:220]}",
                  "    story: " + " -> ".join(str(b)[:45] for b in t["story"][:4])]
    lines.append("\nMake one or more:   python -m dub_agent pick 1 3")
    txt = "\n".join(lines)
    (batch / "OPTIONS.txt").write_text(txt, encoding="utf-8")
    print(txt)
    _finish_batch(batch, [], videos=False)
    return batch
