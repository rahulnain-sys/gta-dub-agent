"""CREATOR STORIES: news and stories about the Indian gaming creators people are searching for right now.

python -m dub_agent stories                 6 ideas
python -m dub_agent stories --about "Jonathan"
python -m dub_agent heat                    FREE: who / what is hot today (no Claude calls)

Why (measured on YouTube, 25 Dec 2026): GTA 6 is fading for the Hindi audience - the same creators mostly get more
views on their other games, and Flagrant's newest 15 Shorts have a median of 5.9K against 19.5K over its last 48. What
wins is the PERSON: two narrator channels with 100-200 subscribers got 60-76K on "Scout vs Jonathan | From "Hacker" to
Best Friends to India's Biggest Rivalry" and "Why Techno Gamerz Ended His 54.3M GTA 5 Empire".

  1. heat      Shorts of this week for every creator / Indian trend (views + age) -> views gained by the last 24-48 h
  2. subjects  Claude picks news (fresh), stories (why / how / rivalry / rise) and moments; only with evidence
  3. facts     web search with sources; under 2 sourced facts = no Short. These are real people: no rumours as facts,
               no private life, both sides of a dispute
  4. clips     up to 4 videos that show it, the creators' own channels first, never TV / film footage
  5. the usual storyboard -> voice -> render -> review -> repair
"""
from __future__ import annotations

import datetime as dt
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json
from . import secrets as X
from .ytpage import channel_shorts, search_shorts

# who Hindi gaming viewers search for: name -> what a title about them contains
PEOPLE = {
    "Techno Gamerz": r"techno ?gamerz|ujjwal", "Total Gaming": r"total ?gaming|aj+u ?bhai|aaju ?bhai|ajjubhai",
    "CarryMinati": r"carry", "Mythpat": r"mythpat|mithilesh", "Triggered Insaan": r"triggered|nischay",
    "Fukra Insaan": r"fukra|abhishek malhan", "Live Insaan": r"live ?insaan", "GamerFleet": r"fleet",
    "BeastBoyShub": r"beast ?boy ?shub|\bbbs\b", "Scout": r"scout", "Jonathan": r"jonathan|jonny",
    "Dynamo": r"dynamo", "Mortal": r"\bmortal\b|\bnaman\b", "Snax": r"\bsnax\b", "8bit Thug": r"8bit ?thug|animesh",
    "Goldy": r"goldy", "Payal Gaming": r"payal", "Kaashvi": r"kaashvi|kashvi|kaash ?plays", "Mamba": r"mamba",
    "Neyoo": r"neyoo", "Destro": r"destro", "Goblin": r"goblin", "SPower": r"spower", "Regaltos": r"regaltos",
    "Joker Ki Haveli": r"joker ?ki ?haveli", "Shreeman Legend": r"shreeman", "Gyan Gaming": r"gyan ?gaming",
    "RaiStar": r"rai ?star", "Desi Gamers": r"desi ?gamers|amit ?bhai", "Casetoo": r"casetoo", "RawKnee": r"raw ?knee",
    "Techno Ruhez": r"techno ?ruhez", "Smokey": r"smoke?y", "Team SouL": r"team ?soul|\bsoul\b", "GodLike": r"godlike|\bgodl\b",
    "S8UL": r"s8ul", "Sheru Bhai": r"sheru ?bhai", "Indian Bikes Driving 3D": r"indian bikes? driving",
    "Tonde Gamer": r"tonde", "Dattrax": r"dattrax",
    "IShowSpeed": r"speed", "BGMI": r"bgmi", "Free Fire": r"free ?fire",
}
QUERY = {"Scout": "scoutop", "Jonathan": "jonathan gaming", "Dynamo": "dynamo gaming", "Mortal": "soul mortal bgmi",
         "Goldy": "8bit goldy", "Mamba": "8bit mamba", "Destro": "destro bgmi", "Goblin": "goblin bgmi soul",
         "SPower": "spower bgmi", "Regaltos": "regaltos bgmi", "Smokey": "smokey nation", "Total Gaming": "ajju bhai",
         "IShowSpeed": "ishowspeed india", "BGMI": "bgmi news", "Free Fire": "free fire news hindi", "Snax": "snax gaming",
         "Kaashvi": "kaashvi gaming", "GodLike": "godlike esports"}
# the name people type and know. "Ujjwal Gave Everyone a Role..." got 1.1K, his other Shorts as "Techno Gamerz" 8-21K
ALIAS = {r"\bujj?a?wal( gamer)?\b": "Techno Gamerz"}


def known_name(text: str) -> str:
    for rx, name in ALIAS.items():
        if re.search(rx, text or "", re.I):
            text = re.sub(rx, name, text, flags=re.I) if name.lower() not in text.lower() else text
    return text


_COMMON = {"team", "live", "total", "beast", "game", "desi", "free", "indian", "the"}


def named(text: str, names: list, first: int = 0) -> bool:
    """Is one of these people named (in the first words)? "Techno ne ..." counts for Techno Gamerz."""
    s = " ".join(str(text or "").split()[:first or None])
    for n in map(str, names or []):
        w = (n.split() or [""])[0]
        if re.search(_pattern(n), s, re.I) or (len(w) >= 4 and w.lower() not in _COMMON and re.search(rf"\b{re.escape(w)}", s, re.I)):
            return True
    return False


# film / TV footage is claimed within minutes; these are never cut into a Short
NO_FOOTAGE = re.compile(r"hotstar|colors|star ?plus|zee|sony|mtv|netflix|prime video|t-series|pinkvilla|bhayani|news|"
                        r"\btak\b|aaj|india tv|filmi|bollywood|telly", re.I)

PICK = """You run the fastest-growing Hindi Shorts channel about INDIAN GAMING CREATORS. A viewer stops for a PERSON he
knows and a question he wants answered - not for a game clip. Measured this month:
- WINS (narrated, even by channels with 100-200 subscribers): "Scout vs Jonathan | From "Hacker" to Best Friends to
  India's Biggest Rivalry" 60K, "Jonathan | 2 Finals MVPs, 0 Official BGMI Trophies" 67K, "Why Techno Gamerz Ended His
  54.3M GTA 5 Empire" 76K, "Techno Gamerz Beat CarryMinati & Mythpat With ZERO Live Streams" 59K, "Why Did Chandler
  Disappear From MrBeast Videos?" 8.2M, "Goblin Left Team Soul?!" 320K, "Goldy Reacts on Snax & Joker Leaving S8UL" 599K
- FAILS (ours, 50-600 views): a clip of an unknown YouTuber, points tables, "went live", GTA 6 secrets, trailers

HOT RIGHT NOW (views of this week's Shorts; "24h" = uploaded in the last day):
{heat}

WHAT IS BEING WATCHED (ref: views, age, title):
{sources}

HEADLINES: {news}

ALREADY DONE OR OFFERED BY US - not again unless something new happened: {done}
{about}
Pick the {n} best subjects, best first, mixed: about half "news" (something that happened in the last 48 h), the rest
"story" (why / how / rivalry / rise / a record - true at any time, about a name that is hot now) and "moment" (one
scene from a creator's own new video or stream that people talk about).
Each must be: about a name from the hot list; ONE clear question; tellable in 40 s with facts that can be checked; and
showable with the creators' own gaming videos, streams or esports broadcasts.
THESE ARE REAL PEOPLE. Never: relationships, family, health, religion, looks, crime or cheating accusations, leaked or
private material, "exposed" stories. A public dispute only with what each side said in public, neutral. A clickbait
title in the list is not a fact.
Never invent a subject. "refs" = the lines it comes from.
Return JSON only: {{"subjects": [{{"subject": "what it is about, max 16 words", "kind": "news|story|moment",
"names": ["main name first"], "why": "why people stop, max 15 words", "refs": ["S3", "V2"],
"verify": "the 2-3 facts that must be checked", "search": "YouTube search for footage that shows it (4-7 words)",
"search2": "a second search for another part of the story",
"keywords": ["the main name as written in video titles", "1-3 more"]}}]}}"""

FACTS = """Research for a short news video about Indian gaming creators. Today is {today}.
Subject: {subject}
Must be checked: {verify}
Search the web (AFK Gaming, Sportskeeda, TalkEsport, InsideSport, Beebom, Economic Times, the creators' own posts and
videos, Wikipedia for careers). Only write what a page you found really says, each with that page's URL and the date
the thing happened. These are real people: an accusation is not a fact; say who said it. What YouTube titles claim is
not evidence. If the subject as written is false or unprovable: "wrong" says why, and "true_angle" gives the story the
facts DO support, if it is still a strong question about the same person (e.g. rumour "X left the team" -> "Why Do Fans
Think X Is Leaving? What Is Actually Confirmed"); else "". Never about looks, mannerisms, family or relationships.
"happened": the date of the newest event the subject is about; for an update, mode, collab or event: the day it was RELEASED,
not the day of an article. "" when it is not about one event.
Return JSON only: {{"happened": "YYYY-MM-DD or ''", "facts": [{{"fact": "one short sentence with names, numbers and date", "url": "https://..."}}],
"unsure": ["what is only claimed, by whom"], "wrong": "'' or what is false about the subject", "true_angle": "''  or the provable subject, max 16 words"}}"""

IDEA = """You are the head writer of "Khabar Yaha Waha Ki", a Hindi voice-over Shorts channel about Indian gaming
creators. Goal: views AND subscribers. Subject ({kind}): {subject}

CHECKED FACTS (the story may use ONLY these and what the scenes show): {facts}
ONLY CLAIMED (say who claims it, or leave out): {unsure}
Below is what is ON SCREEN in {n} video(s) we may cut, and what is said in them.
SCENES:
{cat}
SAID:
{said}

WHAT WORKS (real data):
{learn}

Write ONE Short idea. The voice tells the story from the facts; the pictures show the people, their gameplay, stream or
tournament. First decide which videos fit ("videos"); leave out the others. "usable": false when the facts don't give a
story with a real answer ("nobody has confirmed it" is not an answer), or the clips show none of the people.
- NAMES as viewers type them: "Techno Gamerz" (spoken: "Techno"), never "Ujjwal"; "Scout", "Jonathan", "CarryMinati".
- title: name first + the question, contrast or event with its twist, answered in the video: "<name> <did X>. <The twist>", "Why Did <name> ...?", "<name> vs <name>: From
  ... to ...", "<name> Has <number>. But ...". English, 40-85 characters, true, ends with " 🎮". No "exposed", no
  invented drama, no view counts of our own.
- hooks: 3 first spoken lines (Hinglish, max 12 words, the name among the first words: "Jonathan ne do lakh UC uda diye..."): A = the question, B = the contrast or number
  that surprises, C = the moment everything changed. Each with "why" (max 10 words).
- best_hook: the one that stops a fan of that creator.
- story: 5 beats: the surprising thing -> how it began -> what changed (date, number) -> the turn -> the answer + a
  question fans will argue about in the comments. Neutral: no insults, both sides in a dispute.
- WHOSE VIDEOS (under SAID) counts: what another channel wrote or edited into its video is not a statement by the creator.
- key_refs: the scenes to show, in order, mixing the videos; the main person visible early.
- cover: 3 options, 1-3 words, CAPS, curiosity ("0 TROPHIES?", "WHY LEAVE?").
- thumbnail_prompt: a ChatGPT image prompt for a dramatic 9:16 background of this story (stage, trophy, broken controller,
  two silhouettes...), empty space at the top for text, no real person's face, no logos.
- viral: 1-10, honest, with "why_viral" (max 15 words).
Return JSON only: {{"usable": true, "videos": ["v1"], "title": "...", "angle": "one line", "hooks": {{"A": {{"line":
"...", "why": "..."}}, "B": {{...}}, "C": {{...}}}}, "best_hook": "A", "story": ["...", "...", "...", "...", "..."],
"key_refs": ["v1#2", "v2#1"], "on_screen": "2 sentences: what these clips really show", "cover": ["...", "...", "..."],
"thumbnail_prompt": "...", "viral": 7, "why_viral": "...", "why_not": ""}}"""


# ---------------------------------------------------------------------------------------------------- 1) heat
def heat(cfg: dict) -> tuple[list[dict], list[dict]]:
    """([{name, day, week, n, top}], hottest first, [the Shorts behind it]). Free."""
    people = {**PEOPLE, **(cfg.get("news", {}).get("people") or {})}
    names = list(people)
    log(f"Heat check: this week's Shorts about {len(names)} creators and Indian gaming trends...")
    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(lambda n: search_shorts(QUERY.get(n, n)), names))
    shorts: dict = {}
    rows = []
    for n, r in zip(names, res):
        hit = [x for x in r if re.search(people[n], x["title"], re.I)]
        for x in hit:
            shorts.setdefault(x["id"], dict(x, names=[]))["names"].append(n)
        # the biggest video counts at most as much as the next ones together: one freak hit is not a trend
        v = sorted((x["views"] for x in hit), reverse=True)
        d = sorted((x["views"] for x in hit if (x["hours"] if x["hours"] is not None else 999) <= 24), reverse=True)

        def damp(a):
            return min(a[0], sum(a[1:]) + 20000) + sum(a[1:]) if a else 0
        if hit:
            rows.append({"name": n, "day": int(damp(d)), "week": int(damp(v)), "n": len(hit),
                         "top": max(hit, key=lambda x: x["views"])["title"][:80]})
    rows.sort(key=lambda r: -(r["day"] * 2 + r["week"] / 3.5))
    allv = sorted(shorts.values(), key=lambda x: -x["views"] / max(6.0, x["hours"] or 168) ** 0.7)
    if not rows:
        warn("   YouTube gave no Shorts results (blocked? try again in a few minutes)")
    return rows, allv


def heat_text(rows: list[dict], k: int = 22) -> str:
    return "\n".join(f"- {r['name']}: {r['day'] // 1000}K in 24h, {r['week'] // 1000}K this week, {r['n']} Shorts"
                     for r in rows[:k])


def show_heat(cfg: dict) -> None:
    rows, shorts = heat(cfg)
    print(f"\nHOT IN INDIAN GAMING - Shorts views   ({time.strftime('%d %b %H:%M')})\n")
    print(f"{'#':>2}  {'who / what':<24} {'24 h':>9} {'week':>9}  biggest Short this week")
    for i, r in enumerate(rows[:25], 1):
        print(f"{i:>2}  {r['name']:<24} {r['day'] // 1000:>8}K {r['week'] // 1000:>8}K  {r['top']}")
    print("\nGROWING FASTEST:")
    for x in shorts[:15]:
        print(f"  {x['views'] // 1000:>6}K  {x['hours'] or 0:>4.0f}h  {x['title'][:95]}")
    print("\nTitles are other people's claims, not facts.   Ideas:  python -m dub_agent --plan stories")


# ---------------------------------------------------------------------------------------------------- 2) subjects
def _usable(v: dict) -> bool:
    return bool(v["status"] not in ("is_live", "is_upcoming") and v["duration"] >= 60 and v["views"] >= 1000
                and not NO_FOOTAGE.search(v["channel"]) and not re.search(r"bigg ?boss", v["title"], re.I))


def _own_uploads(cfg: dict) -> list[dict]:
    """The creators' newest own uploads (72 h) - the footage and the 'moment' stories."""
    from .radar import watch_feeds
    now, out = time.time(), []
    for h, feed in watch_feeds(cfg, []).items():
        for e in feed or []:
            a = (now - (e.get("timestamp") or 0)) / 3600
            if a <= 72 and not e.get("is_short"):
                out.append({"id": e["id"], "title": e["title"], "channel": e.get("channel") or h, "views": int(e["views"] or 0),
                            "url": f"https://www.youtube.com/watch?v={e['id']}", "duration": 600.0, "hours": a, "live": False,
                            "status": "", "own": True})
    return sorted(out, key=lambda x: -x["views"] / max(3.0, x["hours"]) ** 0.7)


def _done(cfg: dict) -> list[str]:
    from .scout import recent_titles
    h = str(cfg.get("news", {}).get("channel_handle") or "")
    p = Path(cfg["work_dir"]) / "memory" / "stories_offered.json"
    try:
        off = [o["subject"] for o in read_json(p) if time.time() - o["at"] < 4 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        off = []
    return list(dict.fromkeys([x["title"] for x in (channel_shorts(h) if h else [])] + recent_titles(60) + off))


def choose(cfg: dict, rows, shorts, own, news, done, n: int, about: str = "") -> tuple[list[dict], dict]:
    from .. import llm
    refs = {f"V{k}": {"video": v, "title": v["title"], "window": None} for k, v in enumerate(own[:45], 1)}
    src = [f"S{k}: {x['views'] // 1000}K, {x['hours'] or 0:.0f}h | {x['title'][:120]}" for k, x in enumerate(shorts[:90], 1)]
    src += [f"{r}: {x['video']['views'] // 1000}K, {x['video']['hours']:.0f}h | {x['video']['channel']} (own video): "
            f"{x['title'][:100]}" for r, x in refs.items()]
    r, _ = llm.ask_json(cfg, PICK.format(heat=heat_text(rows), sources="\n".join(src), n=n,
                                         news="; ".join(news[:40]) or "(none)", done="; ".join(done[:120]) or "(none)",
                                         about=f"\nTHE OWNER WANTS: every subject is about {about}.\n" if about else ""),
                        task="write", key="subjects", max_tokens=6000, step="creator subjects")
    out = [s for s in r.get("subjects") or [] if isinstance(s, dict) and s.get("subject") and s.get("keywords")]
    for s in out:
        s["refs"] = [z for z in map(str, s.get("refs") or []) if z in refs and _usable(refs[z]["video"])]
    return out[:n], refs


# ---------------------------------------------------------------------------------------------------- 3) + 4) + 5)
def _pattern(name: str) -> str:
    """How titles write this name ("Total Gaming" is also Ajju Bhai). Never just its first word ("Team", "Live")."""
    for n, rx in PEOPLE.items():
        if n.lower() == name.lower() or re.search(rx, name, re.I):
            return rx
    return re.escape(name.lower())


def _clips(s: dict, refs: dict, k: int) -> list[dict]:
    """The creators' own videos first, then other footage of the subject; one video per channel, two for the main one."""
    names = [str(w) for w in list(s.get("names") or []) + [s["keywords"][0]] if str(w).strip()]
    main, others = _pattern(names[0]), "|".join(_pattern(w) for w in names)
    out = [{"video": refs[r]["video"], "window": None} for r in s["refs"] if X.is_original(refs[r]["video"])][:2]
    seen = {o["video"]["id"] for o in out}
    # his newest own uploads show his face and his game, whatever the story is
    fresh = [x["video"] for x in refs.values() if re.search(main, x["video"]["channel"], re.I) and _usable(x["video"])]
    found = []
    for q in (s.get("search"), s.get("search2")):
        if q:
            found += X._search([(str(q), X.SP_ANY)], 15)
    found = [v for v in found + fresh if _usable(v) and X.is_original(v) and v["id"] not in seen
             and re.search(others, f"{v['title']} {v['channel']}", re.I)]

    def order(v):
        own = bool(re.search(main, v["channel"], re.I)) and not re.search(r"fan|clip|short|extra|highlight|club", v["channel"], re.I)
        return (not own, not re.search(main, v["title"], re.I), bool(re.search(r"react", v["title"], re.I)), -v["views"])
    found.sort(key=order)
    per: dict = {}
    for o in out:
        per[o["video"]["channel"]] = per.get(o["video"]["channel"], 0) + 1
    for v in found:
        if len(out) >= k + 2:
            break
        if v["id"] in seen or per.get(v["channel"], 0) >= 2:
            continue
        seen.add(v["id"])
        per[v["channel"]] = per.get(v["channel"], 0) + 1
        out.append({"video": v, "window": None})
    return out


def _mine(c: dict, s: dict, cfg: dict, media: Path) -> list[dict]:
    from .scout import locate_story, mine_video
    v = c["video"]
    x = {"url": v["url"], "title": v["title"], "views": v["views"], "hours": v.get("hours") or 0}
    names = " / ".join(map(str, s.get("names") or []))
    r = locate_story(cfg, v["url"], v["title"], f"{s['subject']} - or, if that is not in the video, a strong moment that "
                                                f"shows {names} (face, gameplay highlight, trophy, reaction)")
    win = [[m["start"], min(m["end"], m["start"] + 40)] for m in r.get("moments") or []][:2]
    if win:
        return mine_video(cfg, x, media, len(win), windows=win)
    return mine_video(cfg, x, media, 2, sample_if_no_heatmap=v["duration"] <= 1800)


def _facts(s: dict, cfg: dict) -> tuple[list[dict], list[str]]:
    from .. import llm
    r, _ = llm.ask_json(cfg, FACTS.format(subject=s["subject"], verify=s.get("verify") or "-", today=dt.date.today()),
                        task="write", web=True, max_searches=5, key="facts", max_tokens=3500, step="creator facts")
    lane = str(s.get("lane") or s.get("kind") or "")
    if lane in ("news", "esports", "trend"):
        try:
            age = (dt.date.today() - dt.date.fromisoformat(str(r.get("happened") or "")[:10])).days
        except ValueError:
            age = None
        limit = int((cfg.get("daily") or {}).get("max_age_days", 3))
        if age is not None and age > limit:
            raise RuntimeError(f"not made: old news - it happened {age} days ago ({r['happened']}), everybody has told it")
    wrong, better = str(r.get("wrong") or "").strip(), str(r.get("true_angle") or "").strip()
    if wrong and not better:
        raise RuntimeError(f"not made: {wrong[:110]}")
    if better and wrong:
        log(f"   the viral claim is not true - using what is confirmed: {s['subject'][:45]} -> {better[:80]}")
        s["subject"] = better
    f = [x for x in r.get("facts") or [] if isinstance(x, dict) and x.get("fact")
         and str(x.get("url") or "").startswith("http")][:10]
    if len(f) < 2:
        raise RuntimeError(f"only {len(f)} fact(s) with a source - not safe to publish about real people")
    from . import ytfacts as YF
    try:                                                   # views and subscribers: YouTube itself, never a website
        m = YF.measure(cfg, f"{s['subject']} {' '.join(map(str, s.get('names') or []))} {' '.join(map(str, s.get('keywords') or []))}")
    except Exception as e:  # noqa: BLE001
        warn(f"   YouTube numbers not read ({str(e)[:60]})")
        m = {"facts": []}
    if m["facts"]:
        f = [{"fact": x, "url": y["url"]} for x, y in zip(m["facts"], m["sources"])] + [x for x in f if not YF.about_views(str(x["fact"]))]
    return f, [str(u) for u in r.get("unsure") or [] if not (m["facts"] and YF.about_views(str(u)))][:6]


def _idea_prompt(s: dict) -> str:
    return IDEA.replace("{kind}", str(s.get("kind") or "story"))


def stories_options(cfg: dict, count: int = 6, about: str = "") -> Path:
    from .. import llm
    from .gta import _learn, save_options
    from .topics import _gnews
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{dt.datetime.now().strftime('%Y%m%d_%H%M')}_options")
    log(f"Creator stories: news and stories about the creators people watch now ({llm.brain_name(cfg)})")
    rows, shorts = heat(cfg)
    if about:
        rows = [{"name": about, "day": 0, "week": 0, "n": 0, "top": ""}] + rows
        shorts = [dict(x, names=[about]) for x in search_shorts(about)] + shorts
    if not rows:
        return batch
    log("   hottest: " + ", ".join(f"{r['name']} ({r['day'] // 1000}K/24h)" for r in rows[:7]))
    own = [v for v in _own_uploads(cfg) if _usable(v)]
    with ThreadPoolExecutor(max_workers=6) as ex:
        news = list(dict.fromkeys(h["title"] for lst in ex.map(lambda r: _gnews(f"\"{r['name']}\" gaming", 3), rows[:10])
                                  for h in lst[:6]))
    subjects, refs = choose(cfg, rows, shorts, own, news, _done(cfg), count + 3, about)
    log(f"   {len(subjects)} subjects: " + "; ".join(f"[{s.get('kind')}] {s['subject'][:45]}" for s in subjects))
    learn, media = _learn(cfg), Path(cfg["work_dir"]) / "moments"

    def one(s):
        try:
            t = X.build_idea(s, cfg, media, learn, _clips(s, refs, 4), 4, mine=_mine, facts_fn=_facts,
                             prompt=_idea_prompt(s), tag="creator idea", facts_first=True)
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"   skip {s['subject'][:55]} ({str(e)[:130]})")
            return None
        if t:
            nm = [str(x) for x in s.get("names") or []]
            hot = next((r for r in rows if nm and re.search(PEOPLE.get(r["name"], re.escape(r["name"])), nm[0], re.I)), None)
            t.update({"subject": "creator", "creator": nm[0] if nm else "", "creator_famous": True, "names": nm,
                      "kind": s.get("kind"), "game": "creators"})
            t["_facts"]["people"] = nm
            t["rank"] = round(t["rank"] + min(15.0, (hot["day"] / 100000 if hot else 0)), 1)
        return t
    with ThreadPoolExecutor(max_workers=2) as ex:
        found = [t for t in ex.map(one, subjects) if t]
    opts = sorted(found, key=lambda t: -t["rank"])[:count]
    p = ensure_dir(Path(cfg["work_dir"]) / "memory") / "stories_offered.json"
    try:
        old = [o for o in read_json(p) if time.time() - o["at"] < 30 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        old = []
    write_json(p, old + [{"subject": t["secret"], "at": time.time()} for t in opts])
    return save_options(cfg, batch, opts, "stories", "creator")
