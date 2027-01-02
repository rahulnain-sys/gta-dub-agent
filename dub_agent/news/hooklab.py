"""HOOK LAB: the first second, the title, the cover words and the way it is told.

  lab()       many hooks in eight proven shapes -> judged by four viewers who only want to scroll on -> the winner,
              with the title and cover words that belong to it
  humanize()  the script read aloud once more: how a friend says it, not how a text reads
"""
from __future__ import annotations

import re

from ..utils import log, warn

# Written by hand. Made-up facts on purpose: only the SHAPE is copied.
SHAPES = """1 ULTA (two facts that should not fit together): "Subscribers sabse zyada iske. Trophy zero."
2 NUMBER KA JHATKA (a number that hurts, said flat): "Teen ghante. Ek galti. Poora account khatam."
3 AADHI BAAT (stops one word before the answer): "Aur phir usne wo button dabaya..."
4 SEEDHA TUMSE (the viewer is caught being wrong): "Tum bhi yahi galat samajhte ho na?"
5 RAAZ (someone knows, viewer doesn't): "Uski team ko bhi nahi pata tha."
6 PAKSH LO (the fan must pick a side in one second): "Ya ye legend hai, ya sabse bada fluke."
7 PEHLE ANJAAM (the end first, then how): "Match khatam. Wo ro raha tha. Aur wo jeeta tha."
8 CHHOTI CHEEZ, BADA ASAR (one tiny detail changed everything): "Sirf ek emote ki wajah se.\""""

# The jury is strict: for GTA 6's endless swamp python (a real 113K Short) its best hook got 6.1. So 6 = a hit's hook.
GOOD = 5.8
CALIBRATE = 1.5

WRITE = """You write first lines for "Khabar Yaha Waha Ki", a Hindi voice-over Shorts channel about Indian gaming.
The viewer is 16-24, thumb already moving. You have ONE second of voice and one picture.

STORY: {title}
BEATS: {story}
FACTS (the only things that are true): {facts}
FIRST PICTURE WE CAN SHOW: {screen}
WHO: {who}

Eight shapes that stop a thumb (examples are made up - copy the shape, never the content):
{shapes}

Write 14 hooks, at least one per shape, for THIS story. Rules:
- At most one number, the way it is said in Hindi: "1 crore", "28 lakh", never "2.78 million".
- THE NAME FIRST: when WHO is a person viewers know, his name is among the first three words of at least 10 of the 14 hooks
  ("Jonathan ke do lakh UC khatam...", "GamerFleet ka leader hi jasoos tha."). A fan stops for the name.
- 3 to 9 words, spoken Hinglish, said in under 2.5 seconds. Short sentences. A full stop is a weapon.
- Start inside the story. Never "kya aap jaante ho", "doston", "aaj hum", "ek aisi kahani", "is video mein", "guess karo".
- Specific beats clever: a name, a number, an object. If it could open another video, throw it away.
- It opens a question that the BEATS really answer. Nothing that is not in the facts; no insult, no fake drama.
Then, for each hook, the title and the cover words that belong to it (they add to the hook, never repeat it):
- title: English, 40-85 characters, the known name as the FIRST words (no known name: the thing), what he did + the twist, true,
  ends with " 🎮". Never "A GTA 6 Player ..." / "A BGMI Player ...".
  Use the names people type (Granny, Minecraft, Live Insaan), never a clever substitute ("Blocks").
- cover: two short Hinglish lines at the top of the picture that read as ONE thought: "big" = the situation, 2-4 words, max 22
  characters; "hook" = the twist, 1-3 words, max 16 characters, with ? or ?!. Like "2 lakh UC khatam" + "GOLDEN LOCK?!",
  "Leader hi" + "JASOOS NIKLA?!", "Khud jeeta, phir" + "UNDO?!". No word of line 1 again in line 2, no title repeated.
Return JSON only: {{"hooks": [{{"shape": 1, "line": "...", "title": "...", "big": "...", "hook": "..."}}]}}"""

JUDGE = """You are four real viewers of Hindi gaming Shorts, not marketers. You are bored, on the bus, scrolling. You have
seen a thousand "shocking" videos and you are hard to impress:
 AMAN, 16, Patna: Free Fire, Sheru Bhai, Techno Gamerz. Leaves in one second when he doesn't get it at once.
 RIYA, 19, Pune: watches Triggered Insaan and Mythpat for the people. Hates fake drama.
 KABIR, 22, Delhi: BGMI esports, knows every roster, comments when something is wrong or unfair.
 OLD FAN, 24, Jaipur: watched everything in 2020, stops for stories he half remembers.

STORY the video really tells: {title} - {story}
Each opening = the first spoken line + the cover words + the title they see. A title or cover that is confusing, uses a
word nobody types, or needs a second read pulls the score down.
An opening that makes the viewer expect something the story does not contain gets 2 at most, however good it sounds.
Use the whole scale: 7 = this viewer would really stop and watch to the end; the best of a list can be a 4 or a 9.

For every opening, each viewer says honestly: did my thumb stop (0-10)? do I NEED the answer (0-10)? Average over all
four. Most openings deserve 3-6; 8 means you would send it to a friend. Punish: anything you have heard before, anything
unclear in one second, anything the story doesn't pay off, anything that sounds written by a machine.
{hooks}
Return JSON only: {{"votes": [{{"i": 1, "stop": 5.5, "need": 6, "says": "the most honest reaction, max 10 words"}}]}}"""

PACK = """Title and cover for ONE finished Hindi gaming Short. They are seen BEFORE anything is heard, by somebody who knows nothing
about the story, at the size of a stamp, for half a second.

STORY: {story}
FACTS (nothing else may be claimed): {facts}
WHO: {who}        FIRST SPOKEN LINE: {line}

What is the ONE thing in this story a fan tells his friend? Title and cover are about exactly that - the main event, never a side
detail - and say enough to understand WHAT happened, but leave the "how / why / and then?" open.

TITLE: English, past tense, 45-90 characters, known name first, TWO short sentences: what he did or wanted + the twist, with the concrete
thing or number. These got 14K-128K views on channels as small as ours (copy the shape, not the content):
 "Jonathan Spent 2 Lakh UC. The Golden X-Suit Was Still Locked" | "GamerFleet Followed His Minecraft Village Leader. He Was The Hackers'
 Spy" | "CarryMinati Won At Chess On MrBeast's Set By Accident. Then He Asked To Undo It" | "Dattrax Spent $100,000 On A Wrecked
 Bugatti In GTA 6. Then He Saw Its Price"
 Not: "... but Is Still Short", "... Panicked Over ...", a summary, "insane", "shocking". Ends with " 🎮".
COVER: two Hinglish lines read as one thought. "big" (max 24 characters) = the situation with its concrete thing; "hook" (max 15
characters) = the twist, ends with ?! or ?. The cover words of those Shorts: "2 lakh UC khatam / GOLDEN LOCK?!", "Leader hi / JASOOS
NIKLA?!", "Khud jeeta, phir / UNDO?!", "Chalte truck se / LAMBORGHINI CHORI". TEST each: does a stranger know what it is about? "Staff
ke baad / PUBLIC BHI?!" fails. Everyday words, correct Hinglish, nothing the story does not show.

Write 8 different pairs. Then read them again as a bored 17-year-old and score each honestly, 1-10: would I tap it, and do I get it?
Return JSON only: {{"packs": [{{"title": "...", "big": "...", "hook": "...", "score": 6}}]}}"""

HUMAN = """Read this Hindi voice-over ALOUD, as a 21-year-old telling a friend about it on a bike ride. Rewrite every line that
no person would say. The story, its order, the names and its point stay the same; the wording may change completely.

{lines}

FACTS (nothing else may be claimed): {facts}

1. NUMBERS are the first thing that gives a machine away. A friend uses at most 3 in the whole story, one per sentence:
   - Indian counting, rounded, written in digits: 10.1 million -> 1 crore, 2.78 million -> 28 lakh, 457 million -> 45 crore,
     949 thousand -> 9 lakh se zyada. Never decimals of a million, never "thousand", never the exact figure.
   - The rest becomes a feeling or a comparison: "uske aadhe bhi nahi", "teen guna", "itne mein toh...". Or it goes.
   Machine: "Dynamo ke 453 BGMI videos aur streams, total 132 million views. Aur Jonathan? Sirf 199 videos, 457 million views."
   Friend:  "Dynamo ne BGMI pe jaan laga di, saadhe chaar sau videos. Jonathan ne aadhe bhi nahi daale... aur views teen guna."
2. RHYTHM: lines of different length. One very short line ("Bas.", "Aur wahi hua."), one half-finished thought, a pause before the
   surprise. No neat lists of three.
3. WORDS: the ones people say. Out: "na sirf... balki", "aur yahi wajah hai", "ek naya mod", "itihaas rach diya", "sach bolun?",
   "asli khel", "dekho" at every start, textbook Hindi (atirikt, prapt, dwara), English marketing words (epic, insane).
   "yaar", "matlab", "bhai": at most ONCE each in the whole Short.
4. One small honest reaction of the teller. No moral, no describing the screen, no announcing ("ab suno").
Line 1 is the chosen hook: keep it word for word. The last line stays one short question a fan wants to answer.
Total length: the same or shorter. Only return lines you changed.
Return JSON only: {{"lines": [{{"i": 2, "text": "..."}}]}}"""


def _txt(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def _vote(hs: list[dict], t: dict, story: str, cfg: dict) -> None:
    from .. import llm
    v, _ = llm.ask_json(cfg, JUDGE.format(title=t.get("title", ""), story=story, hooks="\n".join(
        f"{i}. [voice] {_txt(h['line'])}  [cover] {_txt(h.get('big'))} / {_txt(h.get('hook'))}  [title] {_txt(h.get('title'))}"
        for i, h in enumerate(hs, 1))), task="write", key="votes", max_tokens=3500, step="hook jury")
    for x in v.get("votes") or []:
        try:
            h = hs[int(x["i"]) - 1] if int(x["i"]) >= 1 else {}
            h["score"], h["says"] = round(0.6 * float(x["stop"]) + 0.4 * float(x["need"]), 1), _txt(x.get("says"))
        except (KeyError, TypeError, ValueError, IndexError):
            continue


ANON = re.compile(r"^\W*(an?|one|this|ek)\s+((gta|bgmi|minecraft|free ?fire)\b[\w ]{0,6}?\s*)?(player|gamer|youtuber|streamer)\b", re.I)


def _cut(text: str, n: int) -> str:
    """At most n characters, whole words."""
    out = ""
    for w in _txt(text).split():
        if len(out) + len(w) + bool(out) > n:
            break
        out += (" " if out else "") + w
    return out or _txt(text)[:n]


def _winner(hs: list[dict], names: list) -> dict:
    """The best hook; one that starts with the name wins unless another is clearly (1.5) better."""
    from .creators import named
    best = hs[0]
    mine = next((h for h in hs if named(h["line"], names, 4)), None) if names else None
    return mine if mine and mine["score"] >= best["score"] - 1.5 else best


def _title(old: str, hs: list[dict], names: list) -> str:
    """Name first, no "A GTA 6 Player": the winner's own title when it obeys, else the idea's, else the next best hook's."""
    from .creators import known_name, named

    def ok(x):
        return 20 <= len(x) <= 95 and not ANON.search(x) and (not names or named(x, names, 4))
    cands = [known_name(_txt(x)) for x in [hs[0].get("title"), old] + [h.get("title") for h in hs[1:6]]]
    return next((x for x in cands if ok(x)), None) or next((x for x in cands if 20 <= len(x) <= 95 and not ANON.search(x)), old)


def _package(t: dict, story: str, facts: str, people: list, cfg: dict) -> list[dict]:
    """Titles and cover words about the story's main event, best first. [] when the step fails: the hook's own stay."""
    from .. import llm
    from .creators import known_name, named
    try:
        r, _ = llm.ask_json(cfg, PACK.format(story=story, facts=facts, line=t["hook"], who=", ".join(people) or "nobody viewers know: lead "
                                             "with the thing itself, never 'A GTA 6 Player'"),
                            task="script", key="packs", max_tokens=2500, step="title + cover")
        out = [p for p in r.get("packs") or [] if isinstance(p, dict) and _txt(p.get("title")) and _txt(p.get("hook")) and _txt(p.get("big"))
               and len(_txt(p["big"])) <= 30 and len(_txt(p["hook"])) <= 20 and not ANON.search(_txt(p["title"]))
               and (not people or named(known_name(_txt(p["title"])), people, 4))]
        return sorted(out, key=lambda p: -float(p.get("score") or 0))
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   title + cover step skipped ({str(e)[:70]})")
        return []


def lab(t: dict, cfg: dict) -> dict:
    """Put the winning hook / title / cover words into the topic (in place). Falls back to what was there."""
    from .. import llm
    facts = "; ".join(str(x) for x in (t.get("_facts") or {}).get("confirmed") or [])[:3000]
    story = " -> ".join(t.get("story") or [])
    hs: list = []
    try:
        r, _ = llm.ask_json(cfg, WRITE.format(title=t.get("title", ""), story=story, facts=facts, shapes=SHAPES,
                                              screen=(t.get("_footage_check") or {}).get("story_from_footage", ""),
                                              who=", ".join(t.get("names") or []) if t.get("creator_famous", True) else
                                              "an unknown player: never his name; lead with the thing itself"),
                            task="script", key="hooks", max_tokens=5000, step="hook lab")
        hs = [h for h in r.get("hooks") or [] if isinstance(h, dict) and 2 <= len(_txt(h.get("line")).split()) <= 12]
        for k in ("A", "B", "C"):                          # the first idea's hooks compete too
            o = (t.get("hooks") or {}).get(k) or {}
            if o.get("line"):
                hs.append({"line": o["line"], "title": t["title"], "big": "", "hook": (t.get("cover_lines") or [""])[0]})
        if not hs:
            return t
        _vote(hs, t, story, cfg)
        top = sorted([h for h in hs if h.get("score") is not None], key=lambda h: -h["score"])
        if top and top[0]["score"] < GOOD:                    # not good enough: the viewers' own words go back to the writer
            fb = "\n".join(f"- {h['score']}/10 \"{h['line']}\" -> {h.get('says', '')}" for h in top[:8])
            r2, _ = llm.ask_json(cfg, WRITE.format(title=t.get("title", ""), story=story, facts=facts, shapes=SHAPES,
                                                   screen=(t.get("_footage_check") or {}).get("story_from_footage", ""),
                                                   who=", ".join(t.get("names") or []))
                                 + "\n\nSECOND TRY. Real viewers scrolled past your first ones:\n" + fb + "\nWrite 10 new hooks that "
                                 "answer these complaints: more specific, more surprising, still true. No small variations.",
                                 task="script", key="hooks", max_tokens=4000, step="hook lab 2")
            new = [h for h in r2.get("hooks") or [] if isinstance(h, dict) and 2 <= len(_txt(h.get("line")).split()) <= 12]
            if new:
                _vote(new, t, story, cfg)
                hs += new
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   hook lab: {str(e)[:80]}")
    best = sorted([h for h in hs if h.get("score") is not None], key=lambda h: -h["score"])
    if not best:
        return t
    people = (t.get("names") or []) if t.get("creator_famous", True) else []
    w = _winner(best, people)
    best = [w] + [h for h in best if h is not w]
    t["hook"], t["hook_score"], t["hook_locked"] = _txt(w["line"]), w["score"], True
    t["hooks"] = {k: {"line": _txt(h["line"]), "why": f"{h['score']}/10 - {h.get('says', '')}"} for k, h in zip("ABC", best)}
    t["best_hook"] = "A"
    pack = _package(t, story, facts, people, cfg)
    t["title"] = _title(t["title"], pack or best, people)
    t["cover_options"] = [{"big": _cut(h.get("big"), 26), "hook": _cut(h.get("hook"), 20).upper()}
                          for h in (pack or best)[:4] if _txt(h.get("hook"))]
    if t["cover_options"]:
        t["cover_lines"] = [c["hook"] for c in t["cover_options"]][:3]
    log(f"   hook lab: {len(hs)} hooks, winner {w['score']}/10: {t['hook']}\n      title: {t['title']}   cover: "
        + " / ".join((t["cover_options"] or [{"big": "-", "hook": "-"}])[0].values()))
    return t


def _values(text: str) -> list[float]:
    """Every number in a text as a value: "28 lakh" and "2.78 million" are the same thing."""
    from .ytfacts import _UNIT
    return [float(g[1].replace(",", "").rstrip(".")) * _UNIT.get((g[2] or "").lower(), 1.0) for g in re.finditer(
        r"(\d[\d,]*(?:\.\d+)?)(?:\s*(k|thousand|hazaa?r|lakhs?|mn|m|millions?|crores?|cr|b|billion)\b)?", text, re.I)]


def indian(text: str) -> str:
    """"10.1 million" / "2.78M" / "949 thousand" -> "1 crore" / "28 lakh" / "9.5 lakh": how numbers are said in Hindi.
    Rounded, never up by more than 2 % (the numbers are checked against YouTube)."""
    from .ytfacts import _UNIT

    def conv(g):
        v = float(g[1].replace(",", "")) * _UNIT[g[2].lower()]
        for size, word in ((1e7, "crore"), (1e5, "lakh"), (1e3, "hazaar")):
            if v >= size:
                x = v / size
                step = 1.0 if x >= 10 else 0.1
                r = round(x / step) * step
                if r > x * 1.02:
                    r = int(x / step + 1e-9) * step
                return f"{r:.1f}".rstrip("0").rstrip(".") + " " + word
        return g[0]
    return re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*(thousand|k|millions?|mn|m|billion|b)\b", conv, text, flags=re.I)


def _stiff(i: int, text: str) -> str:
    """What still sounds like a table read aloud, or ''."""
    if re.search(r"\d+\.\d+\s*(million|m|billion|k)\b|\bthousand\b", text, re.I):
        return "a decimal of a million / 'thousand'"
    return "two or more numbers in one line" if i and len(re.findall(r"\d[\d.,]*", text)) > 1 else ""


def _numbers_ok(new: str, known: str) -> bool:
    """A line may lose numbers or round them the Indian way, but not bring a new one."""
    have = _values(known)
    return all(any(abs(v - h) <= 0.08 * max(h, 1e-9) for h in have) for v in _values(new))


def humanize(script: dict, facts: dict, cfg: dict, again: str = "") -> int:
    """Rewrite the lines no person would say. Numbers must survive. Returns how many lines changed."""
    from .. import llm
    from .storyboard import _body
    from .writer import _sign_off, finish_script
    beats = script["beats"]
    try:
        r, _ = llm.ask_json(cfg, HUMAN.format(lines="\n".join(f"{i}. {_body(b)}" for i, b in enumerate(beats, 1)),
                                              facts="; ".join(str(x) for x in (facts.get("confirmed") or [])[:14])[:3000]) + again,
                            task="script", key="lines", max_tokens=2500, step="humanizer")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   humanizer skipped ({str(e)[:80]})")
        return 0
    n = 0
    known = " ".join(str(x) for x in facts.get("confirmed") or []) + " " + " ".join(_body(b) for b in beats)
    for x in r.get("lines") or []:
        try:
            i = int(x["i"]) - 1
            b, new = beats[i], _txt(x["text"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        old = _body(b)
        if i < 1 or len(new) < 4 or new == old or len(new.split()) > len(old.split()) * 1.25 + 2:
            continue
        if not _numbers_ok(new, known + " " + old):
            log(f"      humanizer: line {i + 1} kept (a number in the new wording is not in the facts)")
            continue
        b["narration"], b["speak"] = new, ""
        b.pop("cta_tail", None)
        b["emph"] = [w for w in b.get("emph") or [] if str(w).lower() in new.lower()]
        n += 1
    left = [(i, w) for i, b in enumerate(beats) for w in [_stiff(i, _body(b))] if w]
    if left and not again:
        return n + humanize(script, facts, cfg, "\nYOUR LAST VERSION STILL HAS: " + "; ".join(f"line {i + 1}: {w}" for i, w in left)
                            + ". Fix exactly these lines (say it without the figure, or as a comparison).\n")
    for b in beats:                                        # whatever is left is at least said the Indian way
        if not b.get("raw") and indian(_body(b)) != _body(b):
            b["narration"], b["speak"] = indian(_body(b)), ""
            b.pop("cta_tail", None)
            n += 1
    if n or again:
        _sign_off(beats, (cfg.get("news", {}).get("cta") or {}))
        finish_script(script, facts, cfg)
    log(f"   humanizer: {n} line(s) now sound like a person")
    return n
