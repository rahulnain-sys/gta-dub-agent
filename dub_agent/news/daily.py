"""ONE COMMAND A DAY:   python -m dub_agent daily

  1 news desk     reads everything (desk.py, free)
  2 meeting       Claude proposes ~18 subjects from six lanes, then a second draft that answers the jury's complaints
  3 rating        a separate, strict jury + numbers we measured ourselves -> one rating out of 10
  4 build         best first: sourced facts, clips, idea; then the hook lab. Rated again with what was really found
  5 make          the best 3-4: script -> humanizer -> casting -> storyboard -> voice -> render -> review -> repair
  6 report        DAILY.html: watch, copy title / description / comment, see why each idea won or lost

7+ gets made. Is there less than a day's worth of 7+, the best 5-7 ideas fill the day, marked as fillers.
Stops at the plan's usage limit without losing anything: the same command later continues where it stopped.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import statistics as st
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json
from . import creators as C
from . import desk as D
from . import secrets as X

LANES = {
    "news": "something that happened in Indian gaming in the last 48 h (a creator, team, game, event)",
    "story": "why / how / rise / fall / comeback / record of a creator or team people search for now",
    "versus": "a rivalry or a difference between two creators or teams that is a STORY (what happened between them, how one overtook "
              "the other and why) - not a table of subs and views",
    "moment": "one scene of a NEW video or stream: a clutch, a fail, a rage, something funny or crazy - GTA 6, BGMI, any game",
    "esports": "BGMI tournament: the decisive moment or the human story behind a result (never a points table)",
    "trend": "a game or thing everybody plays now (Sheru Bhai, Indian Bikes, Minecraft, a new Indian game): what it is, why",
}
# told already by channels like ours (they are in the prompts as examples of what wins)
USED_UP = ("Why Techno Gamerz ended his GTA 5 series empire", "Jonathan 2 Finals MVPs 0 official BGMI trophies",
           "Scout vs Jonathan hacker best friends rivalry", "Goblin left Team Soul")


def _used_up(subject: str) -> bool:
    from .radar import _words

    def core(t):                                            # without the names: "Techno Gamerz started a series" is another story
        w = _words(re.sub(r"techno ?gamerz|jonathan|scout|goblin|team ?soul", " ", t, flags=re.I))
        return {re.sub(r"(ed|s)$", "", x) for x in w} - {"hi", "did", "really"}
    w = core(subject)
    return any(len(w & core(u)) >= 2 for u in USED_UP)


STAR = """You write for a small Hindi gaming Shorts channel. On THIS channel Shorts about {name} get three times the views of
everything else, so one Short a day is about him. Propose the {n} strongest, best first, all different from each other.

HIS OWN VIDEOS (ref: views, age | channel | title) - the footage; both channels are his:
{videos}
SHORTS PEOPLE WATCH ABOUT HIM (views, age, title; claims, not facts): {shorts}
HIS NUMBERS, measured today: {numbers}
OUR SHORTS ABOUT HIM so far, with views - learn from them, never the same story again: {ours}
DONE OR OFFERED ALREADY: {done}

The scene a video is NAMED after ("Stealing a supercar from a truck") is its strongest one: propose it first, told with the twist
inside it. That other channels tell it too is no reason to skip it - only our own list above is.
What worked: him DOING something in a video that raises a question (what did he find, what went wrong, what does it cost,
why did he do that), and a question about his career that can really be answered. At least half "moment" (one of his own
videos above in "refs": its surprise, turn, fail or reveal); the rest "story" (provable from pages or his own channel).
Never "who gets more views", never a plain summary ("he explored", "he bought"), nothing private, no rumours, nothing about
what other people's edits say. One question per subject, answered inside 40 seconds.
Return JSON only: {{"subjects": [{{"subject": "the question, max 16 words", "lane": "moment", "topic": "", "names": ["{name}"],
"refs": ["T1"], "verify": "2-3 facts to check", "search": "YouTube search for the footage (4-6 words)", "search2": "",
"keywords": ["{name}"], "why": "why the thumb stops, max 14 words"}}]}}"""


def star_subjects(cfg: dict, d: dict, refs: dict, allr: dict, ours: list[dict], done: list[str], used: set) -> list[dict]:
    """Rated subjects about the channel's star(s): he uploads every few days, so his last month counts, both channels."""
    from .. import llm
    from .scout import _channel_feed
    from .ytpage import search_shorts
    out = []
    for name, handles in ((cfg.get("daily") or {}).get("star_slot") or {}).items():
        now, vids = time.time(), []
        for h in handles:
            for e in _channel_feed(h):
                a = (now - (e.get("timestamp") or 0)) / 3600
                if a <= 35 * 24 and not e.get("is_short") and e["id"] not in used:
                    vids.append({"id": e["id"], "title": e["title"], "channel": e.get("channel") or name, "who": name, "own": True,
                                 "views": int(e["views"] or 0), "hours": max(0.3, a), "duration": 900.0, "live": False, "status": "",
                                 "url": f"https://www.youtube.com/watch?v={e['id']}"})
        vids = sorted([v for v in vids if C._usable(v)], key=lambda v: v["hours"])[:16]
        if not vids:
            log(f"   star slot: no unused video of {name} from the last month")
            continue
        base = len([k for k in refs if k.startswith("T")])
        mine = {f"T{base + k}": v for k, v in enumerate(vids, 1)}
        refs.update(mine)
        allr.update(mine)
        rx = C._pattern(name)
        try:
            r, _ = llm.ask_json(cfg, STAR.format(
                name=name, n=6, videos="\n".join(f"{k}: {D.human(v['views'])}, {v['hours'] / 24:.0f} days | {v['channel']} | {v['title'][:100]}"
                                                 for k, v in mine.items()),
                shorts="; ".join(f"{D.human(x['views'])}, {(x['hours'] or 0) / 24:.0f}d: {x['title'][:80]}" for x in
                                 sorted(search_shorts(name), key=lambda x: -x["views"])[:20]) or "?",
                numbers=_numbers_text({k: v for k, v in d["numbers"].items() if k == name}) or "?",
                ours="; ".join(f"{x['title'][:80]} ({D.human(x['views'])})" for x in ours if re.search(rx, x["title"], re.I)) or "(none yet)",
                done="; ".join(t for t in done if re.search(rx, t, re.I))[:3000] or "(none)"),
                task="script", key="subjects", max_tokens=5000, step="star slot")
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   star slot skipped ({str(e)[:80]})")
            continue
        got = _judge(cfg, _clean(r, refs, allr)[:6], d, allr, ours)
        for s in got:
            s["star"] = name
        if got:
            log(f"   star slot: {len(got)} subject(s) about {name}, best {got[0]['rating']}: {got[0]['subject'][:70]}")
        out += got
    return out


def _with_star(subs: list[dict], stars: list[dict]) -> list[dict]:
    """Best star subject first, then two others for every one of his: his slot is filled early, and since only one of his is
    made a day, most of the work goes into the others."""
    if not stars:
        return sorted(subs, key=lambda s: -pull(s))
    subs = sorted(subs, key=lambda s: -pull(s))
    names = {s["star"].lower() for s in stars}
    subs = [s for s in subs if not (is_stats(s["subject"]) and any(n.lower() in names for n in s.get("names") or []))]
    rest = [s for s in subs if not any(n.lower() in names for n in s.get("names") or [])]
    more = [dict(s, star=next(n for n in s["names"] if n.lower() in names)) for s in subs if any(n.lower() in names for n in s.get("names") or [])]
    a, b, out = _unique(stars + more), list(rest), []
    while a or b:
        out += a[:1] + b[:2]
        a, b = a[1:], b[2:]
    return out


SECOND = """You are the editor-in-chief of a Hindi gaming Shorts channel. A strict jury rated your ideas; most fail for the
same reason: they are reports, not questions a bored 17-year-old must see answered. Write a better second draft: {n} NEW
versions. Either sharpen an idea (find the one strange, specific, provable detail in the sources and build the question
on it) or drop it for a stronger subject from the sources.

What turns a 5 into an 8: a contradiction with a name in it; a number that makes no sense until it is explained; one tiny
cause with a huge effect; a choice nobody understands; a "wait, that's allowed?" in a game. What stays a 5: "how big was",
"what happened", "who gets more views", "how bizarre did it get".

FIRST DRAFT with the jury's rating and its biggest complaint:
{first}

SOURCES (same refs as before): {sources}
CHANNEL NUMBERS: {numbers}
DONE ALREADY: {done}

Same rules: true and provable (titles are claims, put what must be proven in "verify"), showable with gaming footage, real
people treated fairly, news / esports / trend only from the last 3 days or still to come (no relationships, family, health, religion, crime, cheating accusations, leaks), a "moment" needs its
U / G / B video in "refs", at least 4 lanes of: {lanes}.
Return JSON only, the same fields: {{"subjects": [{{"subject": "...", "lane": "...", "topic": "...", "names": ["..."], "refs": ["..."], "verify":
"...", "search": "...", "search2": "...", "keywords": ["..."], "why": "..."}}]}}"""

_STATS = re.compile(r"\bsubs?\b|subscriber|kaun (kitna )?aage|who('s| is) (ahead|bigger)|(more|fewer|less|double|triple|half|\d+ ?x|times)\b.{0,25}\bviews?\b|\bviews?\b.{0,25}\b(more|fewer|"
                    r"less|double|triple|half|\d+ ?x|per (video|upload)|ahead)|who (gets|has) more|views per", re.I)


def is_stats(text: str) -> bool:
    """A table told as a story: subs against views, who has more. (No fact check stops these - we measure the numbers ourselves -
    so nearly everything that survived was one of them.)"""
    return bool(_STATS.search(text or ""))


def _limit_stats(cfg: dict, subs: list[dict]) -> list[dict]:
    """Comparisons (subs against views, A vs B): none when one was made in the last days, else only the best one. Never in the
    star's slot."""
    from .scout import recent_titles
    days = float((cfg.get("daily") or {}).get("stats_gap_days", 4))
    room, out = not (any(is_stats(t) for t in recent_titles(days)) or _recent_lane("versus", days)), []
    for s in subs:
        if is_stats(s["subject"]) or s.get("lane") == "versus":
            if s.get("star") or not room:
                continue
            room = False
        out.append(s)
    if len(out) < len(subs):
        log(f"   {len(subs) - len(out)} comparison idea(s) left out - we had enough of those")
    return out


# One surprising moment of one known person beats everything else. 2 Jan 2027, same creators on The Gaming Kaand (a channel like
# ours) and here: Jonathan 128K "Spent 2 Lakh UC. The Golden X-Suit Was Still Locked" / 2K; GamerFleet 75K "Followed His Village
# Leader. He Was the Hackers' Spy" / 2K "GamerFleet vs BeastBoyShub"; esports results 1-3K on both. So between two ideas with about
# the same rating the moment is built and made first.
PULL = {"moment": 0.5, "news": 0.2, "esports": -0.4, "versus": -0.8}


def pull(t: dict) -> float:
    """The order in which ideas are built and made (the rating itself stays honest)."""
    return float(t.get("rating") or 0) + PULL.get(str(t.get("lane") or ""), 0.0) - (0.5 if is_stats(str(t.get("title") or t.get("subject") or "")) else 0.0)


def main_name(t: dict) -> str:
    return str((t.get("names") or [""])[0]).lower()


def _recent_lane(lane: str, days: float) -> bool:
    from .scout import HISTORY
    try:
        return any(h.get("lane") == lane and h.get("made", 0) >= time.time() - days * 86400 for h in read_json(HISTORY)) if HISTORY.exists() else False
    except Exception:  # noqa: BLE001
        return False


# never made, whatever the jury says
TABOO = re.compile(r"su[i*]cid|\bdeath of\b|passed away|dead body|\brape|molest|\bmms\b|leaked|girlfriend|boyfriend|dating|affair|"
                   r"breakup|divorce|\bpregnan|\bf\.?i\.?r\b|arrest|\bjail(ed)?\b(?!.*(gta|game))|cancer|hospital|\bcourt\b|lawsuit|defam|injunction|legal (notice|battle|action)|effemin|mannerism|\bgay\b|religio|hindu|muslim|"
                   r"caste|\bgirl gamer\b", re.I)

MEETING = """You are the editor-in-chief of "Khabar Yaha Waha Ki", Hindi voice-over Shorts for people who live in Indian
gaming YouTube. This is the morning meeting. Below is everything the desk found. Propose the {n} subjects that would
make a 16-24 year old Indian gamer stop, watch to the end, argue in the comments and subscribe.

LANES: {lanes}
At least half of your subjects are "moment": ONE surprising thing ONE known person did in a new video or stream, with its end. The
rest from at least 2 other lanes, at most {cap} of one, at most one "versus". At most a third about the same person: name at least
6 different creators.

WHAT BROKE OUT on channels like ours lately (learn the shape, the subjects are taken):
{broke}

MEASURED on this kind of channel (only to show what KIND wins - these subjects are used up by others: proposing one of
them, or the same question with other words, is a failure):
 WON  "Why Techno Gamerz Ended His 54.3M GTA 5 Empire" 76K and "Scout vs Jonathan: From "Hacker" to Best Friends to
      Biggest Rivalry" 60K (channels with under 200 subscribers); "Goblin Left Team Soul?!" 320K; swamp python so long you
      can't see its end (GTA 6) 113K; our own best: Techno Gamerz exploring Vice City 21K
 WON  moments on a channel as small as ours, last week: "Jonathan Spent 2 Lakh UC. The Golden X-Suit Was Still Locked" 128K,
      "GamerFleet Followed His Minecraft Village Leader. He Was The Hackers' Spy" 75K, "CarryMinati Won At Chess On MrBeast's Set By
      Accident. Then He Asked To Undo It" 35K, "Techno Gamerz Stole A Lamborghini From A Moving Truck" 18K - made 8 to 39 hours
      after the creator's upload. The same people as a comparison on OUR channel: 2K
 LOST (50-600 views) an unknown YouTuber's clip told as "he did X", points tables, "went live", trailers, movies
 TIRED "A has more subs, B has more views": we made five of these in five days. AT MOST ONE idea may be about subs or view counts.

HOT (Shorts views in the last 24 h / this week): {heat}
TRENDING GAMES in Hindi (typical Short of this week): {games}
CHANNEL NUMBERS, measured by us today (subscribers | typical views of their latest uploads | change): {numbers}
OUR OWN CHANNEL, what our viewers watched: {ours}
HEADLINES: {news}

SOURCES (ref: views, age | channel | title). U = a creator's own new upload, G = GTA 6 breaking out, B = BGMI breaking
out or tournament broadcast, S = Shorts people watch about creators, K = what other gaming-news channels posted:
{sources}

DONE OR OFFERED ALREADY - not again unless something new happened: {done}

Rules:
- One clear question per subject, answered inside 40 seconds with facts that can be checked, and showable with gaming
  videos, streams or esports broadcasts.
- A title in the list is a CLAIM, not a fact; S and K titles are often exaggerated or false. Put what must be proven in
  "verify". News and stories are about people viewers know; a moment by an unknown player works only when the thing
  itself is astonishing.
- Real people: nothing about relationships, family, health, religion, looks, crime, cheating accusations, leaks or a
  person's death. Disputes only with what both sides said in public.
- BE EARLY. news, esports and trend are about something from the last 3 days, or officially announced and coming in the next
  days. An update, mode, event or collab that has been out longer is dead: everybody has made that Short already. (A story,
  versus or moment about a person has no such limit.)
- "topic": the 2-3 words every other channel would put in its title for this event ("BGMI 4.8", "Arctic Chronicles").
- "moment": "refs" must contain the U, G or B video it is in. Nothing invented anywhere.
Return JSON only: {{"subjects": [{{"subject": "the question or thing, max 16 words", "lane": "story", "topic": "...", "names": ["main name
first"], "refs": ["U3", "S12"], "verify": "2-3 facts to check", "search": "YouTube search for the main footage (4-6 words)",
"search2": "search for the other half of the story", "keywords": ["main name as written in titles", "1-3 more"],
"why": "why the thumb stops, max 14 words"}}]}}"""

JURY = """You rate ideas for a small Hindi gaming Shorts channel (under 100 subscribers, so nobody watches out of
loyalty). You did not write them and you get no credit for being kind. Real results for calibration:
 9-10  "Techno Gamerz Stole a Car in GTA 6, Then Registered It in His Name" (314K), "Scout vs Jonathan: From "Hacker" to Best
       Friends to India's Biggest Rivalry" (247K on a 150-subscriber channel)
 8-9   "Jonathan Spent 2 Lakh UC. The Golden X-Suit Was Still Locked" (128K), "GamerFleet Followed His Village Leader. He Was the
       Hackers' Spy" (75K) - both from channels with under 500 subscribers
 7-8   "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery" (107K), "Falak: The Grenade That Took 4 Years to Explode"
 5-6   "Techno Gamerz Bought a New House in GTA 6" (3K)
 3-4   "X Has More Subs, Y Gets More Views", "GamerFleet vs BeastBoyShub: Who Is Ahead?" (1-2K; viewers have seen it), "Google Play Arena Day 2: Revenant XSpark Leads" (900)
 1-2   "A GTA 6 Player Drifted a Bike Across a Plaza" (80)
Most ideas are a 4 to 6. Give 8+ only where you would bet your own money.

{ideas}

For each idea, 1-10:
 fans     how many Hindi gaming viewers know and care about this name / game / thing
 curious  is there ONE question you must see answered? A plain report ("X bought a house") = 4 or less. An event with a twist
          ("Went for Breakfast. It Was a Robbery") does NOT give it away: you want to see how that happened.
 payoff   is there a real answer or scene that surprises, not "it depends" or "nobody knows"? When it says what happens in the
          video, the payoff is there to be seen.
 talk     will people argue, tag a friend, take a side?
 show     can it be SHOWN with real gaming videos, stream or match footage?
Return JSON only: {{"ratings": [{{"i": 1, "fans": 6, "curious": 5, "payoff": 5, "talk": 4, "show": 7, "note": "the biggest
weakness, max 12 words"}}]}}"""

ANSWER = """A Short asks its viewer a question and must answer it. Be the viewer who feels cheated.

TITLE: {title}
STORY: {story}
FACTS THAT ARE PROVEN: {facts}
WHOSE CLIPS: {whose}

What is the answer the viewer walks away with, using ONLY the proven facts (a fan channel's caption or a title is not proof)?
payoff: 9-10 = a clear answer that surprises; 7-8 = a clear, satisfying answer; 5-6 = a real but expected answer; 1-3 = "not
confirmed", "nobody knows", "time will tell", "it depends", or the answer is not in the facts.
false_claim: ONLY when title or story tells the viewer something untrue or unproven about a real person or event: he said / did /
posted something that somebody else did, an event that is not in the facts, a wrong number or winner. Background everybody can
look up, a catchy wording or a simplified question is fine: "".
Return JSON only: {{"answer": "one sentence", "payoff": 6, "false_claim": ""}}"""

NOTES = {
    "moment": "\nThis is a MOMENT: the story is what happens in the scenes, start to payoff. No outside facts are needed. {who}",
    "versus": "\nThis is a COMPARISON: beats go side A -> side B -> the number nobody expects -> why -> which side are you on? "
              "Measured numbers are exact on the day they were read: say 'abhi'. Show both sides.",
    "esports": "\nEsports: tell the person or the decisive moment, never a table. Only results from the checked facts or "
               "readable on screen.",
    "trend": "\nA trend: what it is in one line, the strangest thing about it, why everybody plays it. Show the game itself.",
}
WEIGHT = {"fans": 2.0, "curious": 2.5, "payoff": 1.5, "talk": 1.0, "show": 1.0, "heat": 1.5, "fresh": 0.75, "ours": 0.75,
          "hook": 2.0, "proof": 0.75}
LABEL = {"fans": "Fans", "curious": "Curiosity", "payoff": "Payoff", "talk": "Comments", "show": "Can be shown", "heat": "Heat today",
         "fresh": "Fresh", "ours": "Our viewers", "hook": "Hook", "proof": "Proof"}


# ------------------------------------------------------------------------------------------------ measured scores
def _views_score(v: float) -> float:
    """1K -> 2, 10K -> 4, 100K -> 6, 1M -> 8, 10M -> 10"""
    return max(1.0, min(10.0, 2 * math.log10(max(10.0, v)) - 4))


def rate(p: dict) -> float:
    """The overall rating out of 10: the weighted average of every part that is known."""
    k = [x for x in WEIGHT if p.get(x) is not None]
    return round(sum(WEIGHT[x] * float(p[x]) for x in k) / sum(WEIGHT[x] for x in k), 1) if k else 0.0


def our_results(cfg: dict) -> list[dict]:
    """Our own Shorts with real views + the lane they were made in."""
    from difflib import SequenceMatcher

    from .scout import HISTORY, _norm
    from .ytpage import channel_shorts
    h = str(cfg.get("news", {}).get("channel_handle") or "")
    rows = channel_shorts(h) if h else []
    try:
        hist = [x for x in read_json(HISTORY) if x.get("lane")] if HISTORY.exists() else []
    except Exception:  # noqa: BLE001
        hist = []
    for r in rows:
        r["lane"] = next((x["lane"] for x in reversed(hist)
                          if SequenceMatcher(None, _norm(x["title"]), _norm(r["title"])).ratio() > 0.75), None)
    return rows


def ours_score(s: dict, rows: list[dict]) -> float | None:
    """How this name / lane did on OUR channel against our normal Short. None until there are enough of them."""
    if len(rows) < 8:
        return None
    base = max(50.0, st.median(r["views"] for r in rows))
    rx = C._pattern(str((s.get("names") or ["-"])[0]))
    a = [r["views"] for r in rows if re.search(rx, r["title"], re.I)]
    b = [r["views"] for r in rows if r.get("lane") == s["lane"]]
    vals = [st.median(x) / base for x in (a if len(a) >= 2 else [], b if len(b) >= 3 else []) if x]
    return None if not vals else round(max(2.0, min(10.0, 5.5 + 2.5 * math.log2(max(0.2, st.mean(vals))))), 1)


def measured(s: dict, d: dict, refs: dict, ours: list[dict]) -> dict:
    vs = [refs[r] for r in s["refs"] if r in refs]
    nm = str((s.get("names") or [""])[0])
    hot = max([r["day"] for r in d["heat"] if nm and re.search(C.PEOPLE.get(r["name"], re.escape(r["name"])), nm, re.I)] or [0])
    heat = [_views_score(hot)] if hot else []
    heat += [min(10.0, float(v["radar"]) / 10) for v in vs if v.get("radar")]
    heat += [_views_score(v["views"] / max(1.0, (v.get("hours") or 72) / 24)) for v in vs]
    hrs = [v["hours"] for v in vs if v.get("hours") is not None]
    fresh = 6.5 if s["lane"] in ("story", "versus", "trend") else \
        (10 if min(hrs) <= 8 else 8.5 if min(hrs) <= 24 else 6 if min(hrs) <= 48 else 4) if hrs else 5
    return {"heat": round(max(heat), 1) if heat else 3.0, "fresh": fresh, "ours": ours_score(s, ours)}


# ------------------------------------------------------------------------------------------------ the meeting
def _video(x: dict) -> dict:
    """radar / upload row -> the shape creators._clips and secrets.build_idea work with"""
    from .radar import _vid
    return {**x, "id": x.get("id") or _vid(x["url"]), "status": x.get("status") or ("is_live" if x.get("live") else ""),
            "duration": float(x.get("duration") or 600), "live": bool(x.get("live")), "views": int(x.get("views") or 0),
            "channel": x.get("channel") or ""}


def _sources(d: dict, used: set) -> tuple[list[str], dict, dict]:
    from .radar import ADULT
    refs, lines, allr = {}, [], {}
    for tag, rows, n in (("U", d["uploads"], 40), ("G", d["gta"], 24), ("B", d["bgmi"], 24)):
        k = 0
        for x in rows:
            v = _video(x)
            if k >= n or v["id"] in used or ADULT.search(v["title"]) or not C._usable(v) or v["id"] in {o["id"] for o in refs.values()}:
                continue
            k += 1
            refs[f"{tag}{k}"] = v
            b = f", {v['breakout']:.0f}x its normal" if (v.get("breakout") or 0) >= 2 else ""
            lines.append(f"{tag}{k}: {D.human(v['views'])}, {v['hours']:.0f}h{b} | {v['channel'][:24]} | {v['title'][:100]}")
    allr.update(refs)
    for tag, rows, n in (("S", d["shorts"], 60), ("K", d["community"], 40)):
        for k, x in enumerate(rows[:n], 1):
            age = f"{x['hours']:.0f}h" if x.get("hours") is not None else "?"
            allr[f"{tag}{k}"] = x
            lines.append(f"{tag}{k}: {D.human(x['views'])}, {age} | {x.get('channel', 'Short')} | {x['title'][:115]}")
    return lines, refs, allr


def _numbers_text(nums: dict) -> str:
    out = []
    for n, r in nums.items():
        if r.get("subs"):
            ch = r.get("milestone") or (f"{'+' if r['gained'] > 0 else '-'}{D.human(abs(r['gained']))} in {r['days']} days" if r.get("gained") else "")
            out.append(f"{n} {D.human(r['subs'])}" + (f" | {D.human(r['normal'])}" if r.get("normal") else " | ?") + (f" | {ch}" if ch else ""))
    return "; ".join(out)


def _done(cfg: dict) -> list[str]:
    p = Path(cfg["work_dir"]) / "memory" / "daily_offered.json"
    try:
        off = [o["subject"] for o in read_json(p) if time.time() - o["at"] < 5 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        off = []
    return list(dict.fromkeys(off + C._done(cfg)))


def _remember(cfg: dict, subjects: list[str]) -> None:
    p = ensure_dir(Path(cfg["work_dir"]) / "memory") / "daily_offered.json"
    try:
        old = [o for o in read_json(p) if time.time() - o["at"] < 30 * 86400] if p.exists() else []
    except Exception:  # noqa: BLE001
        old = []
    write_json(p, old + [{"subject": s, "at": time.time()} for s in subjects])


def _broke(cfg: dict) -> str:
    try:
        from .outliers import brief
        return "\n".join(x for x in brief(cfg, 14).splitlines()[1:]) or "(no data)"
    except Exception:  # noqa: BLE001
        return "(no data)"


def _to_watch(cfg: dict, refs: dict, stars: set) -> dict:
    """The videos worth reading: the star's newest, then new uploads of creators our viewers know, breakouts first."""
    from .gta import is_famous
    t = [r for r in refs if r[0] == "T"][:4]
    u, per = [], {}
    for r, v in refs.items():                               # two videos per person: ten creators are read, not one three times
        w = str(v.get("who") or v["channel"])
        if r[0] == "U" and (v.get("who") in D.CHANNELS or is_famous(cfg, v["channel"])) and w not in stars and per.get(w, 0) < 2:
            per[w] = per.get(w, 0) + 1
            u.append(r)
    return {r: refs[r] for r in t + u}


def meeting(cfg: dict, d: dict, n: int) -> tuple[list[dict], dict]:
    """(subjects, rated, best first; the videos behind the refs)"""
    from .. import llm
    from .scout import recent_footage
    used = recent_footage(10)
    lines, refs, allr = _sources(d, used)
    ours, done = our_results(cfg), _done(cfg)
    top = sorted(ours, key=lambda x: -x["views"])
    ours_t = "; ".join(f"{x['title'][:70]} ({D.human(x['views'])})" for x in top[:6]) + " | worst: " + \
        "; ".join(f"{x['title'][:60]} ({D.human(x['views'])})" for x in top[-4:]) if len(top) >= 10 else "(no data)"
    r, _ = llm.ask_json(cfg, MEETING.format(
        n=n, cap=max(3, n // 3), lanes="; ".join(f"{k} = {v}" for k, v in LANES.items()), heat=C.heat_text(d["heat"], 20).replace("\n", " "),
        games="; ".join(f"{g['name']} {D.human(g['median'])}" for g in d["games"]) or "?", numbers=_numbers_text(d["numbers"]) or "?",
        broke=_broke(cfg), ours=ours_t, news="; ".join(d["news"][:40]) or "(none)", sources="\n".join(lines), done="; ".join(done[:120]) or "(none)"),
        task="script", key="subjects", max_tokens=9000, step="editor meeting")
    subs = _judge(cfg, _clean(r, refs, allr)[:n], d, allr, ours)
    if subs and n >= 6:                                     # the second draft answers the jury
        try:
            r2, _ = llm.ask_json(cfg, SECOND.format(
                n=max(6, n // 2), first="\n".join(f"- {s['rating']} [{s['lane']}] {s['subject']} - {s.get('note', '')}" for s in subs),
                sources="\n".join(lines), numbers=_numbers_text(d["numbers"]) or "?", done="; ".join(done[:120]) or "(none)",
                lanes=", ".join(LANES)), task="script", key="subjects", max_tokens=6000, step="second draft")
            new = _judge(cfg, _clean(r2, refs, allr), d, allr, ours)
            if new:
                log(f"   second draft: best {new[0]['rating']} (first draft: best {subs[0]['rating']})")
            subs = _unique(new + subs)
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   second draft skipped ({str(e)[:80]})")
    star = star_subjects(cfg, d, refs, allr, ours, done, used)
    who = set((cfg.get("daily") or {}).get("star_slot") or {})
    try:
        from .watch import watch_first
        ev = [s for s in _clean({"subjects": watch_first(cfg, _to_watch(cfg, refs, who), who)}, refs, allr)
              if not any(len(_w(s["subject"]) & _w(x)) >= 4 for x in done)]
        ev = _judge(cfg, ev, d, allr, ours)
        if ev:
            log(f"   best event: {ev[0]['rating']}  {ev[0]['subject'][:80]}")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   watching first skipped ({str(e)[:80]})")
        ev = []
    star = _unique([s for s in ev if s.get("star")] + star)
    return _limit_stats(cfg, _with_star(_unique([s for s in ev if not s.get("star")] + subs), star)), refs


def _w(t: str) -> set:
    from .radar import _words
    return _words(t)


def _unique(subs: list[dict]) -> list[dict]:
    """Best first; the same story in other words is kept once."""
    from .radar import _words
    out = []
    for s in sorted(subs, key=lambda s: -s["rating"]):
        w = _words(s["subject"])
        if all(len(w & _words(o["subject"])) < max(3, 0.5 * min(len(w), len(_words(o["subject"])))) for o in out):
            out.append(s)
    return out


def _clean(r: dict, refs: dict, allr: dict) -> list[dict]:
    from .radar import ADULT
    subs = []
    for s in r.get("subjects") or []:
        if not isinstance(s, dict) or not s.get("subject"):
            continue
        s["lane"] = str(s.get("lane") or "story").lower()
        s["lane"] = s["lane"] if s["lane"] in LANES else "story"
        s["names"] = [C.known_name(str(x)) for x in s.get("names") or [] if str(x).strip()]
        s["subject"] = C.known_name(str(s["subject"]))
        s["keywords"] = [str(x) for x in s.get("keywords") or [] if str(x).strip()] or s["names"][:1]
        s["all_refs"] = [str(z) for z in s.get("refs") or [] if str(z) in allr]
        s["refs"] = [z for z in s["all_refs"] if z in refs]
        if TABOO.search(f"{s['subject']} {s.get('verify', '')}") or ADULT.search(s["subject"]):
            log(f"   not for us: {s['subject'][:70]}")
        elif _used_up(s["subject"]):
            continue
        elif s["keywords"] and (s["lane"] != "moment" or s["refs"]):
            subs.append(s)
    return subs


TIMELY = ("news", "esports", "trend")


def told_already(s: dict) -> str:
    """'' or why we would be late: Shorts about this event that did well days ago. (BGMI 4.7 was made 40 days after the release,
    with a 1.3M Short about it from a month before.) Free: two searches."""
    from .ytpage import WEEK_SHORTS, search_shorts
    topic = str(s.get("topic") or "").strip()
    kw = re.findall(r"[\w.]+", topic.lower())
    if s["lane"] not in TIMELY or not kw or len(" ".join(kw)) < 5:
        return ""
    if s["lane"] == "news" and C.named(topic, s.get("names") or []):
        return ""                                           # "Scout is back" finds his old comebacks; the fact check knows the real date
    seen = {}
    for sp in (WEEK_SHORTS, "EgIQCQ%3D%3D"):                # this week + any time
        for x in search_shorts(topic, sp):
            if all(re.search(rf"(?<!\w){re.escape(w)}", x["title"].lower()) for w in kw):
                seen[x["id"]] = x
    old = [x for x in seen.values() if 72 <= (x["hours"] or 0) <= 90 * 24 and x["views"] >= 10000]
    top = max(old, key=lambda x: x["views"], default=None)
    if top and (len(old) >= 4 or top["views"] >= 300_000):
        return f"told already: {len(old)} Shorts with 10K+ about \"{topic}\", one with {D.human(top['views'])} views {top['hours'] / 24:.0f} days ago"
    return ""


def _judge(cfg: dict, subs: list[dict], d: dict, allr: dict, ours: list[dict]) -> list[dict]:
    """The jury's scores + what we measured -> rating; best first."""
    from .. import llm
    with ThreadPoolExecutor(max_workers=6) as ex:
        late = list(ex.map(told_already, subs))
    for s, why in zip(subs, late):
        if why:
            log(f"   too late: {s['subject'][:60]} ({why})")
    subs = [s for s, why in zip(subs, late) if not why]
    if not subs:
        return []
    j, _ = llm.ask_json(cfg, JURY.format(ideas="\n".join(
        f"{i}. [{s['lane']}] {s['subject']}  (" + (f"what happens in the video: {s['event'][:300]}; " if s.get("event") else "")
        + f"about: {', '.join(s['names'][:3])}; evidence: "
        + "; ".join(allr[z]["title"][:60] for z in s["all_refs"][:2]) + ")" for i, s in enumerate(subs, 1))),
        task="write", key="ratings", max_tokens=4000, step="idea jury")
    for x in j.get("ratings") or []:
        try:
            i = int(x["i"]) - 1
            if i < 0:
                continue
            subs[i]["parts"] = {k: max(1.0, min(10.0, float(x[k]))) for k in ("fans", "curious", "payoff", "talk", "show")}
            subs[i]["note"] = str(x.get("note") or "")
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    for s in subs:
        s.setdefault("parts", {k: 5.0 for k in ("fans", "curious", "payoff", "talk", "show")})
        s["parts"].update(measured({**s, "refs": s["all_refs"]}, d, allr, ours))
        s["rating"] = rate(s["parts"])
        s["kind"] = s["lane"]
    return sorted(subs, key=lambda s: -s["rating"])


# ------------------------------------------------------------------------------------------------ building one idea
from .ytfacts import RECENT  # noqa: E402


def _own_numbers(s: dict, nums: dict) -> list[dict]:
    """Facts we measured ourselves today, for the names in this subject."""
    out, day = [], dt.date.today().strftime("%d %b %Y")
    for n, r in nums.items():
        rx = C.PEOPLE.get(n, re.escape(n))
        if not r.get("subs") or not any(re.search(rx, x, re.I) or x.lower() == n.lower() for x in s["names"]):
            continue
        u = f"https://www.youtube.com/{r['handle']}"
        t = f"{RECENT} {day} - {n}'s channel {r['handle']} has about {D.human(r['subs'])} subscribers ({day})"
        t += f"; the typical (median) view count of its last {r['n']} long uploads and streams is {D.human(r['normal'])}" if r.get("normal") else ""
        t += f"; it {r['milestone']}" if r.get("milestone") else ""
        t += f"; {'+' if r['gained'] > 0 else '-'}{D.human(abs(r['gained']))} subscribers in {r['days']} days" if r.get("gained") else ""
        out.append({"fact": t + ".", "url": u})
    return out[:4]


def _facts_for(nums: dict):
    def f(s: dict, cfg: dict):
        from .. import llm
        own = _own_numbers(s, nums) if s["lane"] in ("versus", "story", "news", "trend") else []
        if s["lane"] == "moment":
            return [], []                                   # the clip is the proof
        try:
            web, unsure = C._facts(s, cfg)
        except llm.CreditsExhausted:
            raise
        except RuntimeError as e:
            if s["lane"] == "versus" and len(own) >= 2 and str(e).startswith("only"):
                return own, []
            raise
        if TABOO.search(s["subject"]):                      # the "true angle" may drift there
            raise RuntimeError("not a subject for us")
        a, _ = llm.ask_json(cfg, ANSWER.format(title=s["subject"], story="(not written yet)", whose="-",
                                               facts="; ".join(x["fact"] for x in web + own)[:5000]),
                            task="write", key="payoff", max_tokens=700, step="answer check")
        try:                                                # before anything is downloaded for a story without an answer
            if float(a.get("payoff")) <= 3:
                raise RuntimeError(f"the facts give no answer: {str(a.get('answer') or '')[:100]}")
        except (TypeError, ValueError):
            pass
        return web + own, unsure
    return f


def _mine_moment(c: dict, s: dict, cfg: dict, media: Path) -> list[dict]:
    """The loudest / most replayed minutes of the video itself; other videos are searched for the subject."""
    from .gta import GAMES, _moments
    v = c["video"]
    if not c.get("main"):
        return C._mine(c, s, cfg, media)
    if s.get("windows"):                                    # watched before: exactly the seconds where it happens
        from .scout import mine_video
        got = mine_video(cfg, {"url": v["url"], "title": v["title"], "views": v["views"], "hours": v.get("hours") or 0}, media,
                         len(s["windows"]), windows=s["windows"])
        if got:
            return got
    g = "bgmi" if re.search(GAMES["bgmi"]["title_re"], v["title"], re.I) else "gta"
    return _moments({**v, "_game": g}, cfg, media)


def build(s: dict, cfg: dict, d: dict, refs: dict, learn: str, media: Path) -> dict | None:
    from .. import llm
    from .gta import is_famous
    cr = {r: {"video": v, "title": v["title"], "window": None} for r, v in refs.items()}
    cl = C._clips(s, cr, 4)
    famous = True
    if s["lane"] == "moment":
        main = refs[s["refs"][0]]
        cl = [{"video": main, "window": None, "main": True}] + [c for c in cl if c["video"]["id"] != main["id"]
                                                               and c["video"]["channel"] == main["channel"]][:1]
        famous = is_famous(cfg, main["channel"]) or bool(main.get("who"))
    who = "" if famous else ("Indian viewers do not know this uploader: never his name in title or hooks, and never 'A GTA 6 Player ...' "
                             "(36-420 views): lead with the THING itself - 'GTA 6 Has a ...', 'This Bike in GTA 6 ...'.")
    prompt = C._idea_prompt({"kind": s["lane"]}).replace("CHECKED FACTS (", NOTES.get(s["lane"], "").replace("{who}", who)
                                                         + (("\nWHAT HAPPENS (read in its transcript; tell this, as far as the scenes show it): "
                                                             + re.sub(r"[{}]", "", s["event"])) if s.get("event") else "")
                                                         + "\n\nCHECKED FACTS (", 1)
    t = X.build_idea(s, cfg, media, learn, cl, 1 if s["lane"] == "moment" else 4,
                     mine=_mine_moment if s["lane"] == "moment" else C._mine,
                     facts_fn=_facts_for(d["numbers"]), prompt=prompt, tag="idea", facts_first=True)
    if not t:
        return None
    nm = s["names"] or [""]
    t.update({"subject": "creator", "creator": nm[0] if famous else "", "creator_famous": famous, "names": nm if famous else nm[1:] or ["GTA 6"],
              "kind": s["lane"], "lane": s["lane"], "star": s.get("star"), "game": "daily", "parts": dict(s["parts"])})
    t["_facts"]["people"] = nm if famous else []
    if _used_up(t["title"]) or TABOO.search(f"{t['title']} {' '.join(t['story'])}"):
        raise RuntimeError("the story drifted to a subject we don't make")
    if s["lane"] != "moment":                               # judged again with what was really found
        a, _ = llm.ask_json(cfg, ANSWER.format(title=t["title"], story=" -> ".join(t["story"]),
                                               facts="; ".join(t["_facts"]["confirmed"])[:5000],
                                               whose=t["_facts"]["confirmed"][0].split("WHOSE VIDEOS:")[-1][:500]),
                            task="script", key="payoff", max_tokens=700, step="answer check")
        try:
            pay = max(1.0, min(10.0, float(a.get("payoff"))))
        except (TypeError, ValueError):
            pay = t["parts"]["payoff"]
        if pay <= 3:
            raise RuntimeError(f"the facts give no answer: {str(a.get('answer') or '')[:100]}")
        if str(a.get("false_claim") or "").strip().lower() not in ("", "none", "no"):
            raise RuntimeError(f"claims more than the facts: {str(a['false_claim'])[:110]}")
        t["parts"]["payoff"], t["answer"] = pay, str(a.get("answer") or "")
    from .hooklab import lab
    lab(t, cfg)
    nf = len(t["_facts"]["confirmed"]) - 1
    t["parts"]["proof"] = 8.0 if s["lane"] == "moment" else min(10.0, 4.0 + nf)
    t["parts"]["show"] = round((t["parts"]["show"] + min(10.0, 5.0 + 1.5 * len(t["_footage"]))) / 2, 1)
    if t.get("hook_score"):
        from .hooklab import CALIBRATE
        t["parts"]["hook"] = round(min(10.0, t["hook_score"] + CALIBRATE), 1)
    t["rating"] = rate(t["parts"])
    t["rank"], t["note"] = t["rating"], s.get("note", "")
    log(f"   RATED {t['rating']}/10  [{s['lane']}] {t['title'][:75]}")
    return t


# ------------------------------------------------------------------------------------------------ the day
def _choose(opts: list[dict], conf: dict) -> list[int]:
    """Which ideas are made (indexes, best first): every 7+ up to the maximum; fillers from 5 when the day is thin."""
    order = sorted(range(len(opts)), key=lambda i: -pull(opts[i]))

    def spread(ix):                                        # one Short per person first, a second one only if room is left
        seen, first, again = set(), [], []
        for i in ix:
            n = str((opts[i].get("names") or [i])[0]).lower()
            (again if n in seen else first).append(i)
            seen.add(n)
        return first + again
    good = spread([i for i in order if opts[i]["rating"] >= conf["min_rating"]])[: conf["make"]]
    # an unknown player's clip fills no day: those got 36-420 views
    fill = spread([i for i in order if i not in good and opts[i]["rating"] >= conf["filler_rating"] and opts[i].get("creator_famous") is not False])
    pick = good + fill[: max(0, conf["fill_to"] - len(good))]
    star = next((i for i in order if opts[i].get("star") and opts[i]["rating"] >= conf["filler_rating"]), None)
    if star is not None:                                    # the star's best idea is always the first Short
        pick = ([star] + [i for i in pick if i != star])[: max(1, len(pick))]
    for i in pick:
        opts[i]["filler"] = i not in good
    return pick


def _status(folder: Path) -> dict:
    """What came out: {file, verdict, average}"""
    mp4 = next(iter(sorted(folder.glob("*.mp4"))), None)
    if not mp4 or (folder / "FAILED.txt").exists():
        return {}
    rv = read_json(folder / "review.json") if (folder / "review.json").exists() else {}
    a = rv.get("average")
    return {"file": mp4.name, "average": a, "why": rv.get("why", ""), "fixes": rv.get("fixes") or [],
            "verdict": "CHECK IT YOURSELF" if a is None else "UPLOAD" if rv.get("verdict") == "UPLOAD" else "GOOD" if a >= 7 else
            "FILLER" if a >= 5 and float((rv.get("scores") or {}).get("accuracy") or 5) >= 5 else "HOLD"}


def _net_failed(folder: Path) -> bool:
    from ..utils import is_net_error
    p = folder / "FAILED.txt"
    return p.exists() and is_net_error(p.read_text(encoding="utf-8", errors="ignore"))


def _state_path(cfg: dict) -> Path:
    return ensure_dir(Path(cfg["work_dir"]) / "memory") / "last_daily.json"


def _unfinished(cfg: dict) -> dict | None:
    p = _state_path(cfg)
    try:
        s = read_json(p) if p.exists() else {}
    except Exception:  # noqa: BLE001
        return None
    if s and s.get("finished") and time.time() - s.get("at", 0) < 48 * 3600:
        lost = [i for i in s.get("tried") or [] if _net_failed(Path(s["dir"]) / f"short_{i + 1:02d}")]
        if lost:                                            # they never had a chance: the internet was gone
            log(f"   {len(lost)} Short(s) of the last run failed only because the internet was gone - making them now")
            s.update({"tried": [i for i in s["tried"] if i not in lost], "finished": False, "voice_wait": True, "reopened": True})
    ok = s and not s.get("finished") and time.time() - s.get("at", 0) < (48 if s.get("voice_wait") else 14) * 3600 and (Path(s["dir"]) / "options.json").exists()
    return s if ok else None


def _report(cfg: dict, batch: Path, opts: list[dict], state: dict, desk: dict) -> Path:
    from .report import write_report
    gone = {t["secret"] for t in opts} | {x["subject"] for x in state["lost"]} | {t.get("from_subject") for t in opts}
    rest = [{"subject": s["subject"], "lane": s["lane"], "rating": s["rating"], "why": "not needed today. Jury: " + (s.get("note") or "-")}
            for s in desk["subjects"] if s["subject"] not in gone]
    return write_report(cfg, batch, opts, {**state, "lost": state["lost"] + rest})


def _worth_retry(folder: Path) -> bool:
    """A technical failure after the script was written (render stuck, download broke) - not a bad story."""
    p = folder / "FAILED.txt"
    return p.exists() and (folder / "script.json").exists() and bool(re.search(
        r"stuck|timed out|Command failed|WinError|download", p.read_text(encoding="utf-8", errors="ignore"), re.I))


def _plenty(opts: list[dict], desk: dict, state: dict, conf: dict) -> bool:
    """Enough ideas to start with? 28 Dec: 88 minutes went into ten ideas for two Shorts. A few good ones are enough - more are
    built later only when a Short fails."""
    todo = desk["subjects"][state.get("built", 0): int(conf["build_max"])]
    if any(s.get("star") for s in todo) and not any(t.get("star") and t["rating"] >= conf["filler_rating"] for t in opts):
        return False                                        # his slot is still empty and there are subjects left for it
    have = {main_name(t) for t in opts if t["rating"] >= conf["filler_rating"]}
    if len(have) == 1 and any(main_name(s) not in have for s in todo):
        return False                                        # a day is about at least two different people
    if sum(t["rating"] >= conf["min_rating"] for t in opts) >= conf["make"]:
        return True
    nxt = desk["subjects"][state.get("built", 0):][:1]
    return sum(t["rating"] >= 6 for t in opts) >= conf["make"] + 1 and (not nxt or nxt[0]["rating"] < conf["min_rating"])


def _build_more(cfg: dict, desk: dict, opts: list[dict], state: dict, conf: dict, enough) -> Exception | None:
    """Facts + clips + hook for the next subjects of the meeting (two at a time) until enough() - appends to opts.
    Returns the plan-limit error when there was one."""
    from .. import llm
    from .gta import _learn
    learn, media, todo = _learn(cfg), Path(cfg["work_dir"]) / "moments", desk["subjects"][: int(conf["build_max"])]

    def one(s):
        name = s["subject"]                                 # the fact check may correct the subject
        try:
            t = build(s, cfg, desk, desk["refs"], learn, media)
            if t:
                t["from_subject"] = name
            return t or "the clips do not show it"
        except llm.CreditsExhausted as e:
            return e
        except Exception as e:  # noqa: BLE001
            log(f"   skip {name[:55]} ({str(e)[:130]})")
            return str(e)[:160]
    with ThreadPoolExecutor(max_workers=2) as ex:
        while state["built"] < len(todo) and not enough():
            pair = todo[state["built"]: state["built"] + 2]
            names = [s["subject"] for s in pair]
            res = list(ex.map(one, pair))
            stop = next((x for x in res if isinstance(x, llm.CreditsExhausted)), None)
            for s, nm, t in zip(pair, names, res):
                if isinstance(t, str):
                    state["lost"].append({"subject": nm, "lane": s["lane"], "rating": s["rating"], "why": t})
                elif isinstance(t, dict):
                    opts.append(t)
                    _remember(cfg, [nm, t["secret"]])
            if stop:
                if all(isinstance(x, llm.CreditsExhausted) for x in res):
                    return stop                              # this pair is built again next time
                state["built"] += 2
                return stop
            state["built"] += 2
    return None


def run(cfg: dict, make: int | None = None, ideas_only: bool = False, fresh: bool = False, engine: str | None = None,
        open_page: bool = True) -> Path | None:
    from .. import llm
    from .gta import save_options
    from .make import OPTIONS_FILE, _attempt, prepare
    from ..utils import keep_awake, time_report, wait_online
    conf = {"make": 4, "fill_to": 3, "min_rating": 7.0, "filler_rating": 5.0, "subjects": 18, "build_max": 14, **(cfg.get("daily") or {})}
    if make:
        conf["make"], conf["fill_to"] = make, min(make, conf["fill_to"])
    t0 = time.time()
    keep_awake()
    from .cleanup import clean_media
    clean_media(cfg)
    old = None if fresh else _unfinished(cfg)
    if old:
        batch = Path(old["dir"])
        opts, state = read_json(batch / OPTIONS_FILE)["options"], old
        log(f"Continuing the daily run of {dt.datetime.fromtimestamp(old['at']):%H:%M} ({len(opts)} ideas ready). New one:  daily --new")
    else:
        batch = ensure_dir(Path(cfg["output_dir"]) / f"{dt.datetime.now().strftime('%Y%m%d_%H%M')}_daily")
        log(f"DAILY RUN with {llm.brain_name(cfg)}")
        d = D.gather(cfg)
        if not d["uploads"] and not d["heat"] and not d["gta"]:
            warn("YouTube gave nothing at all. Check the internet connection, then run the same command again.")
            return None
        subs, refs = meeting(cfg, d, int(conf["subjects"]))
        if not subs:
            warn("The meeting found no subject. Run the same command again in a while.")
            return None
        log("\n   THE MEETING (rating before facts and clips):")
        for i, s in enumerate(subs, 1):
            log(f"   {i:>2}. {s['rating']:>4}  [{s['lane']}] {s['subject'][:80]}")
        write_json(batch / "desk.json", {"numbers": d["numbers"], "refs": refs, "subjects": subs})
        opts = []
        state = {"dir": str(batch), "at": time.time(), "finished": False, "lost": [], "picks": [], "tried": [], "built": 0,
                 "heat": d["heat"][:12], "games": d["games"][:8]}
    desk = read_json(batch / "desk.json") if (batch / "desk.json").exists() else {"numbers": {}, "refs": {}, "subjects": []}
    if not old:
        # enough real 7+ ideas: do not download more (keeps the plan's limit for making the videos)
        stop = _build_more(cfg, desk, opts, state, conf, lambda: _plenty(opts, desk, state, conf))
        opts.sort(key=lambda t: -t["rating"])
        state["picks"] = _choose(opts, conf)
        if opts:
            save_options(cfg, batch, opts, "daily", "rated")
        state["finished"] = not opts and not stop
        write_json(_state_path(cfg), state)
        _report(cfg, batch, opts, state, desk)
        if stop:
            warn(f"STOPPED: {stop}\n   {len(opts)} idea(s) are saved. Run the same command again when your limit is back.")
            return batch
        if not opts:
            warn("No idea survived the fact and clip check today. The reasons are in DAILY.html. Try again in a few hours.")
            return batch
    if ideas_only:
        log(f"\nIdeas only. Make one:  python -m dub_agent --plan pick 1      Make the day:  python -m dub_agent daily\n{batch / 'DAILY.html'}")
        return batch
    # ---- make: the best idea that is left, until enough Shorts are good. A Short that fails or stays weak is replaced
    # by the next idea - and when the list is used up, the next subjects of the meeting are built
    def good_ones():
        return sum(1 for i in range(len(opts)) if _status(batch / f"short_{i + 1:02d}").get("verdict") in ("UPLOAD", "GOOD", "CHECK IT YOURSELF"))

    def usable():                                           # 7+ and the 5-7 ones that keep the channel going on a thin day
        return sum(1 for i in range(len(opts)) if _status(batch / f"short_{i + 1:02d}").get("verdict") in
                   ("UPLOAD", "GOOD", "CHECK IT YOURSELF", "FILLER"))

    def stopped(e):
        state["voice_wait"] = isinstance(e, (llm.VoiceLimit, llm.Offline))
        write_json(_state_path(cfg), state)
        _report(cfg, batch, opts, state, desk)
        warn(f"STOPPED: {e}\n   Nothing is lost. Run the same command again when your limit is back - it continues here.")
        return batch

    def left(minimum):
        made = {n.lower() for i in state["tried"] for n in opts[i].get("names") or []}
        ok = [i for i in dict.fromkeys(state["picks"] + sorted(range(len(opts)), key=lambda i: -pull(opts[i])))
              if i not in state["tried"] and opts[i]["rating"] >= minimum
              and (opts[i].get("creator_famous") is not False or opts[i]["rating"] >= conf["min_rating"])]
        # one good Short per person and day, as long as somebody else is left or can still be built
        posted = {main_name(opts[i]) for i in state["tried"] if _status(batch / f"short_{i + 1:02d}").get("verdict") in
                  ("UPLOAD", "GOOD", "CHECK IT YOURSELF", "FILLER")}
        others = [i for i in ok if main_name(opts[i]) not in posted]
        if others or any(main_name(s) not in posted for s in desk["subjects"][state.get("built", 0): int(conf["build_max"])]):
            ok = others
        # two Shorts about the same person on one day (Dynamo twice, 26 Dec) look like spam: others first
        lanes = [opts[i].get("lane") for i in state["tried"]]
        return sorted(ok, key=lambda i: any(n.lower() in made for n in opts[i].get("names") or [])
                      or (opts[i].get("lane") == "versus" and "versus" in lanes))     # one numbers comparison a day
    results: list = []
    drops = 0
    while good_ones() < conf["make"] and len(state["tried"]) < 2 * conf["make"] + 1:
        if usable() >= conf["make"] and not left(conf["min_rating"]) and (any(opts[k].get("star") for k in state["tried"])
                                                                          or not any(t.get("star") for t in opts)):
            log(f"   {usable()} Short(s) can be posted and no 7+ idea is left - done for today")
            break
        if not wait_online():
            return stopped(llm.Offline("there was no internet connection for an hour"))
        def enough():                                       # a 7+ idea, or a filler while the next subjects are weak anyway
            nxt = desk["subjects"][state.get("built", 0):][:1]
            return bool(left(conf["min_rating"]) or (left(conf["filler_rating"]) and (
                not nxt or nxt[0]["rating"] < conf["min_rating"]) and good_ones() < conf["fill_to"]))
        if not enough():
            n0 = len(opts)
            if state.get("built", 0) < min(len(desk["subjects"]), conf["build_max"]):
                log(f"\n   {good_ones()} good Short(s) so far, more ideas needed - building the next ideas of the meeting...")
                stop = _build_more(cfg, desk, opts, state, conf, enough)
                if len(opts) > n0:
                    save_options(cfg, batch, opts, "daily", "rated")
                if stop:
                    return stopped(stop)
        star_done = sum(1 for k in state["tried"] if opts[k].get("star"))
        star = [] if star_done >= 2 or any(opts[k].get("star") and _status(batch / f"short_{k + 1:02d}").get("verdict") in (
            "UPLOAD", "GOOD", "FILLER", "CHECK IT YOURSELF") for k in state["tried"]) else \
            [k for k in left(conf["filler_rating"]) if opts[k].get("star")]
        todo = star or left(conf["min_rating"]) or (left(conf["filler_rating"]) if good_ones() < conf["fill_to"] else [])
        if not todo:
            break
        i = todo[0]
        t, folder = opts[i], batch / f"short_{i + 1:02d}"
        t["filler"] = t["rating"] < conf["min_rating"]
        if i not in state["picks"]:
            state["picks"].append(i)
        log(f"\n   ===== Short {good_ones() + 1} of {conf['make']}: {t['title']}   (rating {t['rating']}{', filler' if t['filler'] else ''}{', star slot' if t.get('star') else ''})")
        prepare(t, folder)
        try:
            if not _attempt("short", t, folder, cfg, [], 10, engine, None, results) and _worth_retry(folder):
                log("   the render failed, the idea is fine - trying once more...")
                _attempt("short", t, folder, cfg, [], 10, engine, None, results)
        except llm.CreditsExhausted as e:
            return stopped(e)
        if _net_failed(folder) and drops < 3:               # not the idea's fault: the same one again
            drops += 1
            continue
        state["tried"].append(i)
        write_json(_state_path(cfg), state)
        _report(cfg, batch, opts, state, desk)
    state["finished"] = True
    write_json(_state_path(cfg), state)
    page = _report(cfg, batch, opts, state, desk)
    clean_media(cfg)
    log(f"\nTODAY  ({(time.time() - t0) / 60:.0f} min)")
    for i, t in enumerate(opts):
        s = _status(batch / f"short_{i + 1:02d}")
        if s:
            log(f"   {s['verdict']:<8} idea {t['rating']}/10, video {s['average'] or '?'}/10   {t['title']}")
    for rep in (llm.usage_report(), time_report()):
        if rep:
            log(rep)
    log(f"Open this page - videos, titles, descriptions, comments, all in one place:\n   {page}")
    if open_page:
        try:
            import webbrowser
            webbrowser.open(page.resolve().as_uri())
        except Exception:  # noqa: BLE001
            pass
    return batch
