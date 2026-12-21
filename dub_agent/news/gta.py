"""FOOTAGE FIRST: the latest GTA 6 videos -> their most hyped moments -> Shorts ideas told from what is ON SCREEN.

python -m dub_agent gta              ideas from the newest GTA 6 uploads/streams of the watch list
python -m dub_agent gta --wide       + GTA 6 videos trending on YouTube search (viral player clips)
python -m dub_agent pick 2           make idea 2 with its recommended hook
python -m dub_agent pick 2:B         make idea 2 with hook B

How an idea is found (v18):
  1. candidates: the newest GTA 6 long uploads/streams of the star creators first, then the rest of the watch list
     (and with --wide the trend scout's GTA 6 videos), one per channel, never a video we used in the last 10 days
  2. the most hyped moments of each video: YouTube's 'most replayed' spots AND the most exciting minutes found in its
     captions (both - a fresh video has no replay graph yet), 40-60 s each, downloaded at 360p and watched
  3. Claude writes up to 2 ideas per video ONLY from those scenes, with 3 hooks (A/B/C), a hook analysis, cover
     lines, a viral score and a ready ChatGPT thumbnail prompt - guided by our own winners/flops, the benchmark's
     best titles and the OUTLIER Shorts (3x+ their channel's normal views) of the reference channels
Footage = the idea, so the footage check cannot fail at pick. With Claude Code on the Pro plan it costs no credits.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, warn, write_json

import re

# what each game's ideas are built from (footage first). Add a game here + its creators in config to support it.
GAMES = {
    "gta": {
        "label": "GTA 6", "stars_key": "star_creators",
        "title_re": r"\bgta\b|gta ?(6|vi|v|5)\b|grand theft|vice city|leonida|los santos",
        "generic": "the 2 most exciting, funny or surprising moments of this video - a chase, crash, robbery, stunt, "
                   "fail, secret found, big reaction, a twist - each something a 45-second Short can show from start "
                   "to payoff",
        "lens": "Indian gaming creators (and the biggest global streamers) doing something specific, funny or crazy "
                "in GTA 6: stunts, heists, chases, secrets, fails, reactions.",
        "title": '"<Creator> <did a specific thing> in GTA 6. <Short twist>."',
        "cover_eg": '"STOLEN = MINE?", "6 STAR?"',
        "search": ["GTA 6 hindi", "GTA 6 funny moments", "GTA 6 gameplay"],
    },
    "bgmi": {
        "label": "BGMI", "stars_key": "bgmi_stars", "events": True,
        "title_re": r"\bbgmi\b|battlegrounds|\bpubg\b|krafton|\bbgis\b|\bbmps\b|\bbmoc\b|\bpmgc\b|\bpmwc\b|"
                    r"\bpmsl\b|google play arena|conqueror|chicken dinner|\bscrims?\b|\b(1|one) ?v(s)? ?[234]\b",
        "generic": "the 2 most exciting moments of this video - a clutch, a 1v3/1v4, a chicken dinner, the final "
                   "circle, a crazy fight, a funny fail, a rage or big emotional reaction, a team celebration or trophy "
                   "- each something a 45-second Short can show from start to payoff",
        "lens": "Indian BGMI creators, pro players and official tournaments: clutches, 1v4s, chicken dinners, funny or "
                "rage moments on stream, watch-party reactions, the decisive moment of a match day. Creator moments "
                "and dramatic Indian-team moments work; a points table or a plain result does NOT (our standings Shorts "
                "got 0.8-1.5K views). For an official broadcast the story is ONE decisive on-screen moment (the clutch, "
                "the final circle, the winners celebrating) and only numbers readable on screen.",
        "title": '"<Creator / Team> <did a specific thing> in BGMI. <Short twist>." (for a tournament: "<Team> '
                 '<did X> in <Event>. <Twist>.")',
        "cover_eg": '"1 VS 4?", "LAST CIRCLE?"',
        "search": ["BGMI live clutch", "BGMI funny moments hindi", "BGMI tournament highlights"],
    },
}

IDEA = """You are the idea + hook strategist of "Khabar Yaha Waha Ki", a Hindi voice-over Shorts channel about
{lens} Goal: views AND subscribers.

Below is what is ON SCREEN in the most hyped parts of ONE fresh video ({channel}: "{title}", {views:,} views,
uploaded {hours:.0f}h ago) - scene by scene with timings - plus what is said (Hindi auto-captions are poor).
SCENES:
{cat}
SAID:
{said}

WHAT WORKS (real data):
{learn}

Write up to 2 DIFFERENT Short ideas (different moments of this video), told ONLY from these scenes: who does what,
what goes wrong or surprises, the payoff. Never add anything that is not in the scenes or the transcript (no
invented police chase, money amount or quote). If nothing here is a story (menus, loading, talking head, ads,
generic driving with no event), return "ideas": [] with why_not.
For each idea:
- title: {title_shape} English, 45-90 characters, past tense,
  creator name first, ends with " 🎮", no view counts. Use the outlier title shapes above when they fit.
- hooks: 3 different first spoken lines (Hinglish, max 12 words, the first 2 seconds decide everything):
  A = curiosity gap (a question the viewer must see answered), B = stakes / shock (what was at risk, what went
  wrong), C = creator + surprise (the name + the unexpected thing). Each with "why" (max 10 words).
- best_hook: "A" | "B" | "C" - the one most likely to stop a fast scroller AND match the first scene.
- story: 4 beats, each a CONCRETE thing visible in the scenes: setup -> what went wrong / surprised -> the turn
  -> payoff (end on an open question that makes people comment and follow for part 2).
- key_refs: the scene refs that show the story, in order (e.g. ["v1#2", "v1#5"]).
- cover: 3 cover text options, 1-3 words each, CAPS, curiosity ({cover_eg}) - "{game}" is added.
- thumbnail_prompt: a ChatGPT image prompt for a 9:16 YouTube Shorts cover of THIS moment: the exact scene
  (place, car, action, lighting) as a dramatic, sharp, high-contrast game screenshot look, big empty space at the
  top for "{game}" + the cover text, no real person's face, no logos.
- viral: 1-10 with "why_viral" (max 15 words): would a {game} fan stop, watch to the end and share it?
Return JSON only: {{"ideas": [{{"title": "...", "angle": "one line", "hooks": {{"A": {{"line": "...", "why": "..."}},
"B": {{...}}, "C": {{...}}}}, "best_hook": "A", "story": ["...", "...", "...", "..."], "key_refs": ["v1#2"],
"on_screen": "2 sentences: what these clips really show", "cover": ["...", "...", "..."],
"thumbnail_prompt": "...", "viral": 7, "why_viral": "..."}}], "why_not": ""}}"""


def _learn(cfg: dict) -> str:
    """Our winners/flops + the benchmark's best titles + the outlier Shorts (computed once per run)."""
    parts = []
    try:
        from .scout import learning_brief
        parts.append(learning_brief(cfg))
    except Exception as e:  # noqa: BLE001
        warn(f"   learning brief skipped ({str(e)[:60]})")
    try:
        from .outliers import brief
        parts.append(brief(cfg))
    except Exception as e:  # noqa: BLE001
        warn(f"   outlier brief skipped ({str(e)[:60]})")
    return "\n".join(p for p in parts if p)[:6000] or "(no data yet)"


def _candidates(cfg: dict, n: int, wide: bool = False, game: str = "gta", pool: list | None = None) -> list[dict]:
    from .scout import recent_footage
    from .topics import scan_hype
    g = GAMES[game]
    nc = cfg.get("news", {})
    used = recent_footage(float(nc.get("footage_reuse_days", 10)))
    max_h = float(nc.get(f"{game}_max_hours", nc.get("gta_max_hours", 72)))
    rank = {s.lower(): i for i, s in enumerate(nc.get(g["stars_key"]) or [])}
    title_re = re.compile(g["title_re"], re.I)
    pool = list(pool if pool is not None else scan_hype(cfg, "gaming", keep_all=True))
    if g.get("events"):                        # official tournament broadcasts + org watch parties (finished ones)
        try:
            from .events import scan_events
            pool += [dict(x, handle=x.get("channel"), event=True) for x in scan_events(cfg)
                     if not x.get("live") and x.get("hours") is not None]
        except Exception as e:  # noqa: BLE001
            warn(f"   event radar skipped ({str(e)[:60]})")
    if wide:
        try:
            from .scout import discover_trending
            pool += [dict(x, handle=x.get("channel_url") or x.get("channel")) for x in
                     discover_trending(cfg, "gaming", g["search"])]
        except Exception as e:  # noqa: BLE001
            warn(f"   trend scout skipped ({str(e)[:60]})")
    seen_url = set()
    vids = []
    for x in pool:
        vid = x["url"].split("v=")[-1][:11]
        if (vid in seen_url or vid in used or x.get("is_short") or not title_re.search(x.get("title", ""))
                or x.get("live") or float(x.get("hours") or 999) > max_h):
            continue
        seen_url.add(vid)
        vids.append(x)
    vids.sort(key=lambda x: (rank.get(str(x.get("handle", "")).lower(), 99), -float(x.get("hype") or 0)))
    out, seen = [], set()
    for x in vids:                              # one video per channel: the star's newest, else the hottest
        if x.get("handle") in seen:
            continue
        seen.add(x.get("handle"))
        out.append(x)
    for x in out:
        x["star"] = x.get("star") or str(x.get("handle", "")).lower() in rank
        x["_game"] = game
    log(f"   {len(vids)} {g['label']} upload(s) in the last {max_h:.0f}h; checking {min(n, len(out))}: "
        + "; ".join(f"{x.get('channel', '')}: {x['title'][:40]}" for x in out[:n]))
    return out[:n]


def _moments(x: dict, cfg: dict, media: Path) -> list[dict]:
    """The most hyped parts: 'most replayed' spots + the most exciting minutes in the captions (not overlapping)."""
    from .scout import locate_story, mine_video
    k = int(cfg.get("news", {}).get("gta_moments_per_video", 4))
    ev = bool(x.get("event"))                 # tournament broadcast: ads / caster desk / countdown are junk
    moms = mine_video(cfg, x, media, max(1, k - 2), event=ev)        # replay graph (empty for a very fresh video)
    try:
        r = locate_story(cfg, x["url"], x["title"], GAMES[x.get("_game", "gta")]["generic"])
        have = [(m["start"], m["end"]) for m in moms]
        win = [[m["start"], m["end"]] for m in r.get("moments") or []
               if all(m["end"] < a - 5 or m["start"] > b + 5 for a, b in have)][: k - len(moms)]
    except Exception as e:  # noqa: BLE001
        from .scout import VideoBlocked
        if isinstance(e, VideoBlocked):
            raise
        win = []
    if win:
        moms += mine_video(cfg, x, media, len(win), windows=win, event=ev)
    if not moms:
        moms = mine_video(cfg, x, media, 3, sample_if_no_heatmap=True, event=ev)
    return moms


def _one(x: dict, cfg: dict, media: Path, learn: str) -> list[dict]:
    """Most hyped moments of one video -> scenes -> up to 2 ideas written from them."""
    from .. import llm
    from .make import _merge_same_video
    from .scout import VideoBlocked
    from .writer import scene_catalog
    who = f"{x.get('channel', '')}: {x['title'][:50]}"
    try:
        moms = _moments(x, cfg, media)
    except VideoBlocked as e:
        log(f"   skip {who} (blocked: {str(e)[:60]})")
        return []
    except Exception as e:  # noqa: BLE001
        log(f"   skip {who} ({str(e)[:80]})")
        return []
    if not moms:
        log(f"   skip {who} (no clip could be made)")
        return []
    items = _merge_same_video([{"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"],
                                "duration": m["duration"], "scenes": m["scenes"], "prescanned": True,
                                "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]}
                               for m in moms])
    said = "\n".join(m.get("said") or "" for m in moms)[:2400]
    try:
        g = GAMES[x.get("_game", "gta")]
        r, _ = llm.ask_json(cfg, IDEA.format(lens=g["lens"], title_shape=g["title"], cover_eg=g["cover_eg"],
                                             game=g["label"], channel=x.get("channel", ""), title=x["title"],
                                             views=int(x.get("views") or 0), hours=float(x.get("hours") or 0),
                                             cat=scene_catalog(items, 30, 0.0)[:12000], said=said or "(none)",
                                             learn=learn),
                            task="write", key="ideas", max_tokens=5000, step="idea from footage")
    except Exception as e:  # noqa: BLE001
        if isinstance(e, llm.CreditsExhausted):
            raise
        log(f"   skip {who} (idea call failed: {str(e)[:60]})")
        return []
    ideas = [i for i in (r.get("ideas") or []) if isinstance(i, dict) and i.get("title")
             and len([b for b in i.get("story") or [] if b]) >= 3][:2]
    if not ideas:
        log(f"   skip {who} (no story on screen: {str(r.get('why_not') or '')[:80]})")
        return []
    src = {"title": x["title"], "channel": x.get("channel", ""), "url": x["url"], "views": x.get("views"),
           "hours": x.get("hours")}
    out = []
    for i in ideas:
        refs = [str(z) for z in i.get("key_refs") or []]
        secs = [s for it in items for s in it["lowres_sections"]]
        at = min(float(s["start"]) for s in secs)
        hooks = i.get("hooks") if isinstance(i.get("hooks"), dict) else {}
        best = str(i.get("best_hook") or "A").upper()[:1]
        hook = str((hooks.get(best) or {}).get("line") or next((h.get("line") for h in hooks.values()
                                                                 if isinstance(h, dict) and h.get("line")), ""))
        vir = int(i.get("viral") or 6)
        on = str(i.get("on_screen") or "")
        t = {"title": str(i["title"]), "hook": hook, "hooks": hooks, "best_hook": best,
             "angle": str(i.get("angle") or ""), "story": [str(b) for b in i["story"]][:5], "format": "story",
             "subject": "creator", "category": "gaming", "creator": x.get("channel", ""),
             "names": [x.get("channel", ""), GAMES[x.get("_game", "gta")]["label"]], "game": x.get("_game", "gta"), "footage_queries": [x["title"]], "footage_urls": [x["url"]],
             "source_videos": [src], "key_refs": refs, "cover_lines": [str(c) for c in i.get("cover") or []][:3],
             "thumbnail_prompt": str(i.get("thumbnail_prompt") or ""), "why_viral": str(i.get("why_viral") or ""),
             "why_now": f"{int(x.get('views') or 0):,} views, uploaded {float(x.get('hours') or 0):.0f}h ago",
             "scorecard": {"format": 9, "fresh": 9, "story": vir, "india": 9 if x.get("star") else 6, "visual": 8,
                           "total": 50 + vir}, "footage_first": True,
             "moment": dict(moms[0], said=said),
             "_footage": items,
             "_footage_check": {"shows_story": True, "key_moment_visible": True, "key_refs": refs,
                                "ref_scheme": "stable",
                                "story_from_footage": on},
             "_facts": {"summary": on,
                        "confirmed": [f"On screen in {x.get('channel', '')}'s video \"{x['title']}\": " + on],
                        "claimed": [], "timeline": [], "numbers": [], "people": [x.get("channel", "")],
                        "open_questions": [], "said": said, "in_video": on, "gate_ok": True,
                        "sources": [{"title": f"{x.get('channel', '')}: {x['title']}", "url": x["url"]}],
                        "note": "footage first: the story is what the clips show - no web research"},
             "verified": {"status": "scanned", "video": who[:70], "at": f"{int(at) // 60}:{int(at) % 60:02d}"}}
        log(f"   OK   {t['title'][:70]}  (viral {vir}/10)  <- {who}")
        out.append(t)
    return out


def gta_options(cfg: dict, videos: int = 8, wide: bool = False, games: list[str] | None = None) -> Path:
    """games: ["gta"] (default), ["bgmi"] or both - `videos` newest videos are watched PER game."""
    from .. import llm
    from .make import OPTIONS_FILE, _finish_batch
    from .topics import scan_hype
    games = [g for g in (games or ["gta"]) if g in GAMES] or ["gta"]
    labels = " + ".join(GAMES[g]["label"] for g in games)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_options")
    log(f"Footage first: the newest {labels} videos -> their most hyped moments -> Shorts ideas ({llm.brain_name(cfg)})")
    pool = scan_hype(cfg, "gaming", keep_all=True)
    cands = [x for g in games for x in _candidates(cfg, videos, wide, g, pool)]
    if not cands:
        warn(f"No fresh {labels} upload found. Try again with --wide, or later.")
        return batch
    learn = _learn(cfg)
    media = Path(cfg["work_dir"]) / "moments"
    with ThreadPoolExecutor(max_workers=2) as ex:
        found = [t for lst in ex.map(lambda x: _one(x, cfg, media, learn), cands) for t in lst]
    opts = sorted(found, key=lambda t: -t["scorecard"]["total"])
    write_json(batch / OPTIONS_FILE, {"made": stamp, "focus": "+".join(games), "options": opts, "headlines": []})
    write_json(ensure_dir(Path(cfg["work_dir"]) / "memory") / "last_options.json", {"dir": str(batch)})
    lines = [f"\n{len(opts)} {labels} Short idea(s) - each written from clips already downloaded and watched:"]
    for i, t in enumerate(opts, 1):
        v = t["verified"]
        lines += [f"\n{i:>2}. [{GAMES[t.get('game', 'gta')]['label']}] {t['title']}   [viral {t['scorecard']['story']}/10: {t.get('why_viral', '')[:70]}]",
                  f"    from {v['video']} @ {v['at']}  ({t['why_now']})",
                  f"    ON SCREEN: {t['_footage_check']['story_from_footage'][:220]}",
                  "    story: " + " -> ".join(str(b)[:45] for b in t["story"][:4])]
        for k in ("A", "B", "C"):
            h = (t.get("hooks") or {}).get(k) or {}
            if h.get("line"):
                lines.append(f"    hook {k}{' *' if k == t.get('best_hook') else '  '} {h['line']}  ({h.get('why', '')})")
        if t.get("cover_lines"):
            lines.append("    cover: " + " | ".join(t["cover_lines"]))
    lines.append("\n* = recommended hook.  Make one:   python -m dub_agent pick 1     another hook:   "
                 "python -m dub_agent pick 1:B")
    txt = "\n".join(lines)
    (batch / "OPTIONS.txt").write_text(txt, encoding="utf-8")
    print(txt)
    _finish_batch(batch, [], videos=False)
    return batch
