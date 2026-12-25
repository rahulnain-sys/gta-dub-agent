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
- 3 to 9 words, spoken Hinglish, said in under 2.5 seconds. Short sentences. A full stop is a weapon.
- Start inside the story. Never "kya aap jaante ho", "doston", "aaj hum", "ek aisi kahani", "is video mein", "guess karo".
- Specific beats clever: a name, a number, an object. If it could open another video, throw it away.
- It opens a question that the BEATS really answer. Nothing that is not in the facts; no insult, no fake drama.
Then, for each hook, the title and the cover words that belong to it (they add to the hook, never repeat it):
- title: English, 40-80 characters, name or thing first, a gap that needs the video, true, ends with " 🎮".
  Use the names people type (Granny, Minecraft, Live Insaan), never a clever substitute ("Blocks").
- cover: two parts: "big" = 1-2 words everybody reads at thumb size (the name or the thing), "hook" = 1-3 words in the
  banner, a question or a contradiction ("0 TROPHIES?", "GALTI KISKI?"), max 16 characters.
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

HUMAN = """Read this Hindi voice-over ALOUD, as a 21-year-old telling a friend about it on a bike ride. Fix every line that
no person would say. The story, the order, the names and all numbers stay exactly the same.

{lines}

FACTS (nothing else may be claimed): {facts}

What gives a machine away - remove it:
- every line equally long; neat lists of three; "na sirf... balki"; "aur yahi wajah hai"; "ek naya mod"; "itihaas rach diya"
- announcing ("ab suno", "asli baat ye hai") more than once in the whole video
- describing the screen; textbook Hindi (atirikt, prapt, dwara); English marketing words (epic, insane, game-changer)
- a moral at the end
What a person does: one very short line ("Bas.", "Aur wahi hua."), one half-finished thought, one small honest reaction,
words like "yaar", "matlab", "dekho" at most ONCE each, a pause before the number that matters.
Line 1 is the chosen hook: keep it word for word. The last line stays one question. Total length: the same or shorter.
Only return lines you changed.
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
                                              "an unknown player: say 'ek player', never his name"),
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
    w = best[0]
    t["hook"], t["hook_score"], t["hook_locked"] = _txt(w["line"]), w["score"], True
    t["hooks"] = {k: {"line": _txt(h["line"]), "why": f"{h['score']}/10 - {h.get('says', '')}"} for k, h in zip("ABC", best)}
    t["best_hook"] = "A"
    if 20 <= len(_txt(w.get("title"))) <= 95:
        t["title"] = _txt(w["title"])
    t["cover_options"] = [{"big": _txt(h.get("big")).upper()[:16], "hook": _txt(h.get("hook")).upper()[:20]}
                          for h in best[:4] if _txt(h.get("hook"))]
    if t["cover_options"]:
        t["cover_lines"] = [c["hook"] for c in t["cover_options"]][:3]
    log(f"   hook lab: {len(hs)} hooks, winner {w['score']}/10: {t['hook']}")
    return t


def humanize(script: dict, facts: dict, cfg: dict) -> int:
    """Rewrite the lines no person would say. Numbers must survive. Returns how many lines changed."""
    from .. import llm
    from .storyboard import _body
    from .writer import _sign_off, finish_script
    beats = script["beats"]
    try:
        r, _ = llm.ask_json(cfg, HUMAN.format(lines="\n".join(f"{i}. {_body(b)}" for i, b in enumerate(beats, 1)),
                                              facts="; ".join(str(x) for x in (facts.get("confirmed") or [])[:14])[:3000]),
                            task="script", key="lines", max_tokens=2500, step="humanizer")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   humanizer skipped ({str(e)[:80]})")
        return 0
    n = 0
    for x in r.get("lines") or []:
        try:
            i = int(x["i"]) - 1
            b, new = beats[i], _txt(x["text"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        old = _body(b)
        if i < 1 or len(new) < 4 or new == old or len(new.split()) > len(old.split()) * 1.25 + 2:
            continue
        if sorted(re.findall(r"\d+", old)) != sorted(re.findall(r"\d+", new)):
            continue                                       # a number got lost or invented
        b["narration"], b["speak"] = new, ""
        b.pop("cta_tail", None)
        b["emph"] = [w for w in b.get("emph") or [] if str(w).lower() in new.lower()]
        n += 1
    if n:
        _sign_off(beats, (cfg.get("news", {}).get("cta") or {}))
        finish_script(script, facts, cfg)
    log(f"   humanizer: {n} line(s) now sound like a person")
    return n
