"""SECRETS LIST: surprising things IN the game, from any date - the kind of Short that gets Flagrant 20-45K views
("Players Are Draining a Whole Lake for One Gun"). The 24-hour list (gta.py) stays for breaking stories.

python -m dub_agent secrets                 6 ideas, each built on 1-3 videos that show the SAME secret
python -m dub_agent secrets --count 10
python -m dub_agent pick 2                  make one (same pick as before)

  1. subjects   YouTube search without the 24 h limit: videos about one secret + the CHAPTERS of "50 secrets" videos
                (each chapter = one secret with its exact time) + gaming headlines and r/GTA6. Free.
  2. choice     Claude picks concrete, visual subjects - never one Flagrant, we, or the last lists already had
  3. clips      up to 3 different videos of that same subject; only the minutes that show it are downloaded
  4. facts      one web search per subject against guides / articles; only facts with a source URL are kept
  5. idea       written from the scenes + those facts; a video that turns out not to show the subject is dropped
Titles lead with the thing, not with a YouTuber's name.
"""
from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json

SP_MONTH = "EgQIBBAB"            # videos of the last month, by relevance
SP_ANY = "EgIQAQ%3D%3D"          # videos, any date, by relevance
QUERIES = ["GTA 6 easter egg", "GTA 6 hidden secret location", "GTA 6 mystery solved", "GTA 6 creepy secret",
           "GTA 6 what happens if you", "GTA 6 myth tested", "GTA 6 rare animal", "GTA 6 hidden weapon",
           "GTA 6 secret mission", "GTA 6 details you missed", "GTA 6 can you", "GTA 6 weird NPC secret",
           "GTA 6 underwater secret", "GTA 6 abandoned place"]
NEWS = ["\"GTA 6\" easter egg", "\"GTA 6\" players discover", "\"GTA 6\" secret found"]
_LIST = re.compile(r"\b\d{2,3}\+?\b.*\b(secrets?|easter eggs?|things|places|locations|details|myths|facts|mysteries|"
                   r"creepy|scariest|insane|encounters|entities)\b", re.I)
_NOT = re.compile(r"walkthrough|full game|no commentary|gameplay ?(part|#)|episode|\blive\b|money glitch|"
                  r"nude|topless|bottomless|reaction|review|\bpc\b|\bmods?\b", re.I)
_CH_SKIP = re.compile(r"^\W*(intro|outro|start|end(ing)?|sponsor|ad|conclusion|subscribe|bonus)\W*$", re.I)

PICK = """You choose subjects for a Hindi Shorts channel about GTA 6. The Shorts that work are about ONE surprising
thing in the GAME ITSELF: a secret, a hidden place, a strange creature, "can you do this?", something the game
reacts to. Proven: "Players Are Draining a Whole Lake for One Gun", "Swamp Python Is So Long You Can't See the End",
"You Can Bike Into Mandy's Bathroom. You Can't Bike Out", "Trains Never Stopped. In GTA 6, One Finally Did".

SOURCES (S = a video about one thing; L..@seconds = one chapter of a list video):
{sources}

PEOPLE ARE WRITING ABOUT (headlines, Reddit):
{news}

ALREADY DONE OR OFFERED - never the same subject again, also not from another angle ("Freed an Alien" is done = no
UFO, alien or abduction idea either):
{done}

Pick the {n} best DIFFERENT subjects, best first. Each must be
- ONE concrete thing you can name (not "10 secrets", a tip list, a theory without anything to see, a money glitch)
- VISIBLE: a place, creature, object or event a viewer sees and understands in 3 seconds
- surprising to someone who already plays GTA 6, with a natural question or payoff
- no nudity, no spoiler of the story's ending
Never invent a subject: it must come from the lines above, and every ref must be about that subject. Give every ref
that shows it (more than one is better).
Return JSON only: {{"subjects": [{{"subject": "the thing, max 12 words", "why": "why people stop, max 15 words",
"refs": ["S3", "L2@185"], "search": "YouTube search words for more clips of exactly this (4-7 words, with GTA 6)",
"keywords": ["the ONE most distinctive word first (e.g. whale)", "1-3 more"]}}]}}"""

FACTS = """Subject in GTA 6 (released 19 November 2026): {subject}
Find what guides and gaming articles say about it: exactly where it is, how to trigger it, what you get, what is
special, and any popular claim about it that is wrong. Only write what a page you found really says, each with that
page's URL. A fact is about the GAME ("she is near Emerald Springs farm"), never about a guide ("a guide covers ...").
If you find nothing reliable, return empty lists.
Return JSON only: {{"facts": [{{"fact": "one short sentence", "url": "https://..."}}],
"unsure": ["claims that are only rumours or that sources disagree on"]}}"""

IDEA = """You are the idea + hook strategist of "Khabar Yaha Waha Ki", a Hindi voice-over Shorts channel. Goal: views
AND subscribers. This Short is about ONE surprising thing in GTA 6: {subject}

Below is what is ON SCREEN in {n} video(s) found for it, scene by scene, and what is said in them.
SCENES:
{cat}
SAID:
{said}
FACTS FROM GUIDES / ARTICLES (may be used in the voice-over): {facts}
ONLY RUMOURS (say "log keh rahe hain" or leave out): {unsure}

WHAT WORKS (real data):
{learn}

Write ONE Short idea. The story comes from the scenes; the facts above may explain where / how / what you get. Never
add anything else. First decide which videos REALLY show this subject ("videos"): one that shows something else is
left out. If none shows it clearly, return "usable": false.
- title: leads with THE THING, never with a YouTuber's name: "GTA 6's <thing> ...", "You Can <do X> in GTA 6. <catch>",
  "GTA 6 Players Are <doing X> for <payoff>" or "This <thing> in GTA 6 <does X>. <Twist>." Never "A GTA 6 Player ...". English, 45-90 characters, true,
  ends with " 🎮", no view counts.
- hooks: 3 different first spoken lines (Hinglish, max 12 words): A = curiosity gap, B = stakes / shock,
  C = the strangest detail first. Each with "why" (max 10 words). No YouTuber's name in any hook.
- best_hook: the one most likely to stop a fast scroller AND match the first scene.
- story: 4 concrete beats: the strange thing -> how / where -> what goes wrong or surprises -> payoff + a question.
- key_refs: the scenes that show the story, in order. Mix the videos when several show it well.
- cover: 3 options, 1-3 words, CAPS, curiosity ("HOW LONG?!", "DON'T ENTER") - "GTA 6" is added.
- thumbnail_prompt: a ChatGPT image prompt for a 9:16 cover of this exact thing: dramatic, sharp, high-contrast game
  screenshot look, big empty space at the top for "GTA 6" + the cover text, no real person's face, no logos.
- viral: 1-10, honest, with "why_viral" (max 15 words).
Return JSON only: {{"usable": true, "videos": ["v1"], "title": "...", "angle": "one line", "hooks": {{"A": {{"line":
"...", "why": "..."}}, "B": {{...}}, "C": {{...}}}}, "best_hook": "A", "story": ["...", "...", "...", "..."],
"key_refs": ["v1#2", "v2#1"], "on_screen": "2 sentences: what these clips really show", "cover": ["...", "...", "..."],
"thumbnail_prompt": "...", "viral": 7, "why_viral": "...", "why_not": ""}}"""


# ------------------------------------------------------------------------------------------------ 1) subjects
def _search(jobs: list[tuple[str, str]], per: int = 15) -> list[dict]:
    from ..discover import _ydl

    def one(job):
        q, sp = job
        try:
            with _ydl({"extract_flat": "in_playlist", "playlistend": per, "sleep_interval_requests": 0,
                       "extractor_args": {"youtubetab": {"approximate_date": [""]}}}) as y:
                i = y.extract_info("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
                                   + "&sp=" + sp, download=False) or {}
            return [e for e in i.get("entries") or [] if e and e.get("id")]
        except Exception:  # noqa: BLE001
            return []
    out: dict = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        for ents in ex.map(one, jobs):
            for e in ents:
                ts = e.get("timestamp")
                out.setdefault(e["id"], {
                    "id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or "",
                    "handle": e.get("uploader_id") or "", "channel_id": e.get("channel_id") or "",
                    "verified": bool(e.get("channel_is_verified")),
                    "url": f"https://www.youtube.com/watch?v={e['id']}", "views": int(e.get("view_count") or 0),
                    "duration": float(e.get("duration") or 0), "hours": (time.time() - ts) / 3600 if ts else None,
                    "status": e.get("live_status") or "", "live": bool(e.get("live_status")) and e.get("live_status") != "not_live"})
    return list(out.values())


def is_own(v: dict) -> bool:
    from .desk import own_handles
    return bool(v.get("own")) or str(v.get("handle") or "").lower() in own_handles()


def is_original(v: dict) -> bool:
    """Only original uploads: a creator's own channel or a verified one. An unverified channel with a video ABOUT a known
    person is a fan page or a re-upload ("Techno Gamerz Exclusive" - its "END OF AN ERA" edit was told as his words)."""
    from .creators import PEOPLE
    if is_own(v) or v.get("verified"):
        return True
    names = [rx for n, rx in PEOPLE.items() if n not in ("BGMI", "Free Fire", "Sheru Bhai", "Indian Bikes Driving 3D", "IShowSpeed")]
    where = v["channel"] if "verified" not in v else f"{v['title']} {v['channel']}"      # radar rows don't know the badge
    return not any(re.search(rx, where, re.I) for rx in names)


def _usable(x: dict) -> bool:
    from .gta import GAMES
    return bool(re.search(GAMES["gta"]["title_re"], x["title"], re.I) and not _NOT.search(x["title"])
                and not x["live"] and 20 <= x["duration"] <= 5400 and x["views"] >= 2000)


def _chapters(x: dict) -> list[dict]:
    """[{start, end, title}] of a list video (free: no download)."""
    from ..discover import _ydl
    try:
        with _ydl({"noplaylist": True}) as y:
            i = y.extract_info(x["url"], download=False, process=False) or {}
    except Exception:  # noqa: BLE001
        return []
    out = []
    for c in i.get("chapters") or []:
        t = str(c.get("title") or "").strip()
        if len(t) > 3 and not _CH_SKIP.match(t):
            a = float(c.get("start_time") or 0)
            out.append({"start": a, "end": float(c.get("end_time") or a + 60), "title": t})
    return out


def discover(cfg: dict) -> tuple[dict, list[str]]:
    """({ref: {video, title, window or None}}, headlines)"""
    from .scout import recent_footage
    from .topics import _gnews, _reddit
    used = recent_footage(30)
    log(f"Secrets: {len(QUERIES)} YouTube searches (any day of the last month), list-video chapters, headlines, r/GTA6...")
    with ThreadPoolExecutor(max_workers=5) as ex:
        fv = ex.submit(_search, [(q, SP_MONTH) for q in QUERIES])
        fn = [ex.submit(_gnews, q, 30) for q in NEWS] + [ex.submit(_reddit, "GTA6")]
        vids = [x for x in fv.result() if _usable(x)]
        news = [h["title"] for f in fn for h in f.result()][:40]
    lists = sorted([x for x in vids if _LIST.search(x["title"])], key=lambda x: -x["views"])[:10]
    single = sorted([x for x in vids if not _LIST.search(x["title"]) and x["id"] not in used],
                    key=lambda x: -x["views"])[:80]
    refs = {f"S{k}": {"video": x, "title": x["title"], "window": None} for k, x in enumerate(single, 1)}
    with ThreadPoolExecutor(max_workers=4) as ex:
        chs = list(ex.map(_chapters, lists))
    n_ch = 0
    for k, (x, cs) in enumerate(zip(lists, chs), 1):
        for c in cs[:50]:
            refs[f"L{k}@{int(c['start'])}"] = {"video": x, "title": c["title"], "window": [c["start"], c["end"]]}
            n_ch += 1
    log(f"   {len(single)} single-subject videos, {n_ch} chapters from {sum(1 for c in chs if c)} list videos, "
        f"{len(news)} headlines")
    return refs, news


def _done(cfg: dict) -> list[str]:
    """Subjects that are taken: the reference channels' Shorts, ours, and what the last lists offered."""
    from ..discover import _flat
    from .scout import recent_titles
    nc = cfg.get("news", {})
    chans = list(nc.get("outlier_channels") or []) + [str(nc.get("channel_handle") or "")]
    out = []
    for h in chans:
        if h:
            got = [str(e.get("title") or "") for e in _flat(f"https://www.youtube.com/{h}/shorts", 100)]
            if not got:
                warn(f"   could not read the Shorts of {h} - check yourself that the idea isn't there already")
            out += got
    p = Path(cfg["work_dir"]) / "memory" / "secrets_offered.json"
    try:
        offered = [o["subject"] for o in read_json(p) if time.time() - o["at"] < 7 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        offered = []
    return list(dict.fromkeys(t for t in out + recent_titles(90) + offered if t))


def choose(cfg: dict, refs: dict, news: list[str], done: list[str], n: int) -> list[dict]:
    from .. import llm
    src = "\n".join(f"{r}: {x['title'][:110]}" + (f"  ({x['video']['views'] // 1000}K views)" if r[0] == "S" else "")
                    for r, x in refs.items())
    r, _ = llm.ask_json(cfg, PICK.format(sources=src[:26000], news="\n".join("- " + t[:120] for t in news) or "(none)",
                                         done="\n".join("- " + t[:110] for t in done[:260]) or "(none)", n=n),
                        task="write", key="subjects", max_tokens=5000, step="secret subjects")
    out = []
    for s in r.get("subjects") or []:
        if isinstance(s, dict) and s.get("subject"):
            s["refs"] = [z for z in dict.fromkeys(map(str, s.get("refs") or [])) if z in refs]
            if s["refs"]:
                out.append(s)
    return out[:n]


# ------------------------------------------------------------------------------------------------ 2) clips
def _clips_for(s: dict, refs: dict, k: int = 3) -> list[dict]:
    """Up to k+1 candidate videos of the same subject, different channels, the exact chapter first."""
    out, seen = [], set()

    def add(v, window):
        if v["id"] not in seen and v["channel"] not in {o["video"]["channel"] for o in out}:
            seen.add(v["id"])
            out.append({"video": v, "window": window})
    for r in sorted(s["refs"], key=lambda r: refs[r]["window"] is None):
        add(refs[r]["video"], refs[r]["window"])
    kw = [w.lower() for w in s.get("keywords") or [] if len(str(w)) > 2 and not re.fullmatch(r"gta ?6?|vi", str(w), re.I)]
    if len(out) <= k and s.get("search"):
        for v in _search([(str(s["search"]), SP_ANY)], 12):
            t = v["title"].lower()
            # the most distinctive word must be in the title; the idea step drops a clip that shows something else
            if kw and _usable(v) and not _LIST.search(v["title"]) and re.search(rf"\b{re.escape(kw[0].rstrip('s'))}", t):
                add(v, None)
    return out[: k + 1]


def _mine(c: dict, s: dict, cfg: dict, media: Path) -> list[dict]:
    """Only the minutes of this video that show the subject."""
    from .scout import locate_story, mine_video
    v, w = c["video"], c["window"]
    x = {"url": v["url"], "title": v["title"], "views": v["views"], "hours": v.get("hours") or 0}
    if w:
        return mine_video(cfg, x, media, 1, windows=[[w[0], min(w[1], w[0] + 55)]])
    r = locate_story(cfg, v["url"], v["title"], f"{s['subject']} - the moment it is SEEN on screen")
    win = [[m["start"], m["end"]] for m in r.get("moments") or []][:2]
    if win:
        return mine_video(cfg, x, media, len(win), windows=win)
    if r.get("found") is None and v["duration"] <= 300:          # no captions, but a short video about just this
        return mine_video(cfg, x, media, 2, sample_if_no_heatmap=True)
    return []


def _facts(s: dict, cfg: dict) -> tuple[list[dict], list[str]]:
    from .. import llm
    try:
        r, _ = llm.ask_json(cfg, FACTS.format(subject=s["subject"]), task="fast", web=True, max_searches=3, key="facts",
                            max_tokens=2500, step="secret facts")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   facts skipped ({str(e)[:60]})")
        return [], []
    f = [x for x in r.get("facts") or [] if isinstance(x, dict) and x.get("fact")
         and str(x.get("url") or "").startswith("http")
         and not re.search(r"\b(guide|article|video|page)s? (titled|called|covers?|explains?|compares?)\b", str(x["fact"]), re.I)][:8]
    return f, [str(u) for u in r.get("unsure") or []][:5]


# ------------------------------------------------------------------------------------------------ 3) the idea
def keep_videos(items: list[dict], keep: list[str], key_refs: list[str]) -> tuple[list[dict], list[str]]:
    """Drop the videos that don't show the subject. Scene numbers contain the video number, so the key refs are
    translated to the new numbering - otherwise the Short would cut the wrong clips again (see v18.2)."""
    from .writer import stable_refs
    old = stable_refs(items)
    want = {str(v).lower().strip() for v in keep} | {str(r).split("#")[0] for r in key_refs}
    left = [it for k, it in enumerate(items, 1) if f"v{k}" in want] or items
    scenes = [old[r][1] for r in key_refs if r in old]
    stable_refs(left)
    return left, [sc["_ref"] for sc in scenes]


def _one(s: dict, refs: dict, cfg: dict, media: Path, learn: str) -> dict | None:
    want = int(cfg.get("news", {}).get("secrets_videos", 3))
    return build_idea(s, cfg, media, learn, _clips_for(s, refs, want), want)


def build_idea(s: dict, cfg: dict, media: Path, learn: str, cands: list[dict], want: int, mine=None, facts_fn=None,
               prompt: str = "", tag: str = "secret idea", facts_first: bool = False) -> dict | None:
    """clips of the candidates + sourced facts -> one idea written from both (also used by creators.py)."""
    from .. import llm
    from .gta import make_topic
    from .make import _merge_same_video
    from .scout import VideoBlocked
    from .writer import scene_catalog
    name = s["subject"][:60]
    mine, facts_fn = mine or _mine, facts_fn or _facts
    facts, unsure = facts_fn(s, cfg) if facts_first else ([], [])       # real people: no sources = no download, no idea
    moms, vids = [], []
    for c in cands:
        if len(vids) >= want:
            break
        try:
            got = mine(c, s, cfg, media)
        except llm.CreditsExhausted:
            raise
        except (VideoBlocked, Exception) as e:  # noqa: BLE001
            log(f"      {c['video']['channel'][:25]}: no clip ({str(e)[:60]})")
            continue
        if got:
            moms += got
            vids.append(c["video"])
    if not moms:
        log(f"   skip {name} (no video shows it)")
        return None
    items = _merge_same_video([{"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"],
                                "duration": m["duration"], "scenes": m["scenes"], "prescanned": True,
                                "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]}
                               for m in moms])
    if not facts_first:
        facts, unsure = facts_fn(s, cfg)
    whose = "; ".join(f"\"{v['channel']}\" = " + ("the creator's OWN channel" if is_own(v) else
                      "ANOTHER channel: its captions, titles and edits are its own words, never the creator's") for v in
                      {v["channel"]: v for v in vids}.values())
    said = "WHOSE VIDEOS: " + whose + "\n" + "\n".join(f"[{m['creator']}] {m.get('said') or ''}" for m in moms if m.get("said"))[:2400]
    try:
        r, _ = llm.ask_json(cfg, (prompt or IDEA).format(subject=s["subject"], n=len(items), cat=scene_catalog(items, 30, 0.0)[:14000],
                                             said=said or "(none)", learn=learn, unsure="; ".join(unsure) or "none",
                                             facts="; ".join(f["fact"] for f in facts) or "(none found)"),
                            task="write", key="usable", max_tokens=4000, step=tag)
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        log(f"   skip {name} (idea call failed: {str(e)[:60]})")
        return None
    if not r.get("usable") or not r.get("title") or len([b for b in r.get("story") or [] if b]) < 3:
        log(f"   skip {name} (the clips don't show it: {str(r.get('why_not') or '')[:80]})")
        return None
    items, r["key_refs"] = keep_videos(items, r.get("videos") or [], [str(z) for z in r.get("key_refs") or []])
    ids = {it["id"] for it in items}
    moms = [m for m in moms if m["id"] in ids]
    src = [{"title": v["title"], "channel": v["channel"], "url": v["url"], "views": v["views"], "hours": v.get("hours")}
           for v in vids if v["id"] in ids]
    t = make_topic(r, items, moms, said, src, "gta", 0.0, "", famous=False)
    by = ", ".join(dict.fromkeys(it["channel"] for it in items))
    on = t["_footage_check"]["story_from_footage"]
    t.update({"subject": "secret", "creator": "", "names": ["GTA 6", s["subject"]], "secret": s["subject"],
              "rank": round(10 * t["scorecard"]["story"] + 3 * min(len(items), 3) + 2 * min(len(facts), 3), 1),
              "why_now": str(s.get("why") or ""), "momentum": ""})
    t["_facts"].update({"confirmed": [f"On screen (clips by {by}): {on} WHOSE VIDEOS: {whose}"] + [f["fact"] for f in facts],
                        "claimed": unsure, "people": [],
                        "sources": [{"title": f"{v['channel']}: {v['title']}", "url": v["url"]} for v in src]
                        + [{"title": urllib.parse.urlparse(f["url"]).netloc, "url": f["url"]} for f in facts],
                        "note": "secrets list: the clips show it, the facts come from the listed guides"})
    t["verified"]["video"] = by[:70]
    log(f"   OK   {t['title'][:70]}  (viral {t['scorecard']['story']}/10, {len(items)} video(s), {len(facts)} facts)")
    return t


def secrets_options(cfg: dict, count: int = 6) -> Path:
    from .. import llm
    from .gta import _learn, save_options
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{dt.datetime.now().strftime('%Y%m%d_%H%M')}_options")
    log(f"Secrets list: surprising things in GTA 6, from any date ({llm.brain_name(cfg)})")
    refs, news = discover(cfg)
    if not refs:
        warn("YouTube gave no results. Check the internet connection / cookies.txt and try again.")
        return batch
    subjects = choose(cfg, refs, news, _done(cfg), count + 2)
    log(f"   {len(subjects)} subjects: " + "; ".join(s["subject"][:40] for s in subjects))
    learn, media = _learn(cfg), Path(cfg["work_dir"]) / "moments"
    with ThreadPoolExecutor(max_workers=2) as ex:
        found = [t for t in ex.map(lambda s: _one(s, refs, cfg, media, learn), subjects) if t]
    opts = sorted(found, key=lambda t: -t["rank"])[:count]
    p = ensure_dir(Path(cfg["work_dir"]) / "memory") / "secrets_offered.json"
    try:
        old = [o for o in read_json(p) if time.time() - o["at"] < 30 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        old = []
    write_json(p, old + [{"subject": t["secret"], "at": time.time()} for t in opts])
    return save_options(cfg, batch, opts, "secrets", "GTA 6 secret")
