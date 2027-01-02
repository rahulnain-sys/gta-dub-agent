"""Narrator script writer: one storyteller voice, beats tied to real scenes, hook first, facts checked.

What changed (Dec 2026 review):
- answers that are cut off at the token limit are no longer used as-is: the unfinished last beat is dropped and the
  ending is rebuilt (three of four sample Shorts ended with half a sentence: "Ab twist. Ek dawa ye hai")
- Shorts are shorter and tighter (default 38 s), written to one of several FORMATS so the channel does not look templated
- every beat has a role (hook / setup / proof / twist / take / question) that the editor uses for pacing, sound and graphics
- view counts are evidence, never the story ("12 ghante mein 1.4 crore views" is not a hook)
- the voice text (Devanagari) is checked: left-over Latin letters ("रीveal") are fixed before the voice is recorded
"""
from __future__ import annotations

import re
import time

from .topics import STYLE

WPS = 2.6  # Hinglish narration words per second (fast YouTube storyteller pace, before news.speech_speed)

_END_OK = ".!?…।\"'”’)"
_LATIN = re.compile(r"[A-Za-z]{2,}")
_VIEWS = re.compile(r"\b\d[\d.,]*\s*(k|m|lakh|lac|crore|cr|million|billion|hazaar|hazar)?\+?\s*views?\b", re.I)

ROLES = ("hook", "setup", "proof", "twist", "take", "question")

# name -> (when to use, beat plan). The topic picker suggests one; the writer may switch if another fits better.
FORMATS = {
    "story": ("something happened to a person/team: a decision, a win, a fight, a fail",
              "hook -> setup (what everyone expected) -> proof (what actually happened, with the number/quote) -> "
              "twist (the detail nobody saw coming) -> take -> question"),
    "versus": ("two sides: A vs B, old vs new, claim vs reality, India vs global",
               "hook (name both sides + the stake) -> side A (1 beat) -> side B (1 beat) -> twist (who is actually ahead / "
               "what flips it) -> take -> question (A ya B?)"),
    "three_things": ("a trailer, update, patch or reveal with several details",
                     "hook (the most surprising detail, as a tease) -> detail 1 -> detail 2 -> detail 3 (the best one, "
                     "this is the twist) -> take -> question. Cards count them: '1', '2', '3'"),
    "claim_check": ("a rumour, leak or viral claim",
                    "hook (the claim, as people say it) -> where it came from -> what is actually confirmed -> twist (the "
                    "part that changes the picture) -> take (our verdict: SACH / SIRF DAWA / ADHA SACH) -> question"),
    "timeline": ("an escalation over hours or days",
                 "hook (the end result first) -> then 2-3 dated/timed steps in order (cards show the time) -> twist (where "
                 "it stands right now) -> take -> question"),
}


REF_SCHEME = "stable"


def stable_refs(footage: list[dict]) -> dict:
    """ref -> (video index, scene). EVERY scene of a video, numbered by time: "v1#5" is always the 5th scene of
    video 1, whichever subset a prompt shows. (Before 22 Dec the number was the position among the best N scenes,
    and N differed between the idea writer (30), the script writer (14) and the editor (40): with more than 14
    scenes per video - gta watches 4 moments - the editor cut a different clip than the script meant.)"""
    refs = {}
    for vi, it in enumerate(footage):
        for sj, sc in enumerate(sorted(it.get("scenes") or [], key=lambda s: float(s["start"]))):
            sc["_ref"] = f"v{vi + 1}#{sj + 1}"
            refs[sc["_ref"]] = (vi, sc)
    return refs


def scene_catalog(footage: list[dict], max_per_video: int = 40, min_score: float = 0.0) -> str:
    rows = []
    stable_refs(footage)
    for vi, it in enumerate(footage):
        if not it.get("scenes"):
            continue
        rows.append(f"VIDEO v{vi + 1}: \"{it.get('title', '')[:80]}\" by {it.get('channel', '?')}")
        best = sorted(it["scenes"], key=lambda s: -float(s.get("score", 0)))[:max_per_video]
        for sc in sorted(best, key=lambda s: float(s["start"])):
            if float(sc.get("score", 0) or 0) < min_score or str(sc.get("category", "")).lower() == "junk":
                continue                                  # logos / black frames / end screens are not offered at all
            tags = ("" + (" FACE" if sc.get("face") or sc.get("facecam") else "")
                    + (" FACECAM" if sc.get("facecam") else ""))
            rows.append(f"  {sc['_ref']} [{sc['start']:.0f}-{sc['end']:.0f}s, {sc['end'] - sc['start']:.0f}s] "
                        f"{sc.get('category', '')} use={sc.get('score')}{tags}: {str(sc.get('what', ''))[:160]}")
    return "\n".join(rows) or "(no footage scenes available - use cards)"


WRITER_RULES = """
You are the head writer + video editor of a top Hindi/Hinglish YouTube channel (gaming + entertainment news).
Write the narration for ONE video and choose the footage for every beat.

STORY RULES (this is what separates a clean, informative Short from filler):
- Tell ONE concrete event in order, like a friend who watched it: goal/setup -> what went wrong or surprising ->
  the trick/turn -> the payoff with a real number, result or quote. Every line adds a NEW concrete detail.
- "X went live", "fans rushed in", "a YouTuber reacted", "the internet is talking" are NOT stories - if the facts
  don't contain a real event with a payoff, write the most concrete version the facts allow and keep it short.
- Never say "claim:" / "dawa" mechanically; hedge naturally once ("reports ke mutabik", "abhi confirm nahi").
- One line of OUR TAKE near the end that is useful to the viewer (who should care / what to do / what happens next).
- TELL WHAT HAPPENS, NOT THE UPLOAD: never narrate a video's title, its upload time, its views, "video ka naam",
  "aaj hi upload hua", "X ghante mein Y views", "episode 12 mein" or the creator's previous episodes. The viewer
  wants the moment itself: what he did, what went wrong, what he said, what it cost. Build the beats from ON SCREEN
  and WHAT IS SAID below; if they don't contain a real moment, say less rather than fill with stats.
- ESPORTS: name the event exactly as the organiser does (see EVENT below, e.g. "Google Play Arena BGMI Pro Grand
  Finals"); tell the FINAL result of the finished day/stage from the official standings - never a mid-day table.
- TODAY'S NEWS ONLY: the video is about the newest development in the facts (see latest_date). Older events in
  "background" get at most ONE line and must say when they happened ("June mein Lolzz GodL chhod chuke the").
  Never present an old event as if it happened now.
- PROMISE = PAYOFF: the title, the cover, the hook line and the FIRST shot are about the same thing. If the title
  is about Lucia's actor winning, beat 1 says it and shows it - not a different angle first.
- SAY IT WITH CONFIDENCE: when sources give different numbers (10 vs 8 awards), use the most official one (the
  organiser, the official broadcast, the published winners list) and state it plainly. NEVER put the doubt on screen
  or in the hook ("10 ya 8?", "abhi confirm nahi kitne") - a Short that doubts itself loses the viewer. If a number
  truly cannot be settled, leave it out and tell the parts that are certain.
- VISUAL VARIETY (the benchmark cuts to a NEW, relevant picture every 2-3 seconds): use scenes from as many
  different videos as fit the words - the event clip for the result, the game trailer for the game, the reaction
  for the reaction. Never two beats in a row on the same scene. The hook shows the PEAK picture (the trophy, the
  winning circle, the face at the moment), not a presenter walking in.

WRITING RULES:
- Voice: one energetic storyteller, natural spoken Hinglish (Roman script, no Devanagari), like a friend telling a
  crazy story - short sentences, rhythm, suspense. No filler, no news-reader tone.
- ONE story only. No second "alag khabar", no side topics, no list of what other websites wrote.
- Never name-drop outlets ("GameSpot ne bhi...", "Economic Times ne...") unless the outlet IS the story. Say the fact.
- Hedge an unconfirmed claim ONCE, in 3 words ("abhi confirm nahi"). Never explain your research process
  ("trailer ke note ke mutabik", "ye khabar ka apna dawa hai") - that is internal, the viewer must never hear it.
- VIEW COUNTS ARE NOT A STORY. Never build the hook, title or cover on "X views in Y hours". A view count may
  appear once, in the middle, as proof that people care. The hook is WHAT HAPPENED.
- Every beat = 1-2 sentences + the footage shown during it. THE PICTURE MUST SHOW WHAT THE WORDS SAY: if the line
  is about Techno jumping a wall, the scene is Techno's gameplay of that jump - never a trailer, a different game, a
  presenter or another creator. Read each scene's description before you use it.
- "scene": the main scene ref for the beat. "scenes": 1-2 MORE refs that show the same thing from another angle
  (the cut every 2-3 s comes from these). Only refs whose description matches the line; [] if nothing else fits -
  then the main scene simply continues. A scene from another video only when it shows exactly what is said.
- "role" of each beat: hook | setup | proof | twist | take | question.
    hook     = first beat. Max 8 words. Name + the shock. Must make the viewer need the next sentence.
    twist    = the one detail nobody expected. Start it with a turn ("Par...", "Ab suno...", "Asli baat ye hai...").
    take     = our own read on it: why it matters, who wins, what it means next - an insight with a reason, said
               as a plain confident statement. NEVER announce it: no "Hamari raay", "Humari raay", "Meri raay",
               "Seedhi baat", "Sach kahun", "My take" - viewers find that irritating. Good: "Aur yahi Soul ki asli
               kamzori hai: late zone mein ek galti, aur 20 points gaye." Bad: "Hamari raay, Soul ko mehnat karni hogi."
    question = last beat: ONE smart question, max 10 words, then nothing else (the channel's fixed sign-off is
               added automatically - do NOT write subscribe/follow/comment karo lines).
               A smart question is about THIS story's open stake - what happens next, or a judgement viewers
               really disagree on - built from the story's own names, answerable in one word, and its answer is
               NOT already in the video. Good: "Kal Soul top 8 mein wapas aayegi ya nahi?", "Techno ka next
               target: police chase ya bank heist?", "Zelda ne art direction sahi jeeta ya GTA 6 ka haq tha?"
               Bad (never): generic or random ("Best start? car mode ya wall jump"), a quiz whose answer we
               just said, "aapko kaisa laga?", "kya aap agree karte ho?", anything not about this story.
- "raw": ALWAYS false, "raw_seconds" 0. The creator's own voice / original audio is NEVER played in our videos:
  every beat is narrated by our voice. To use a creator's quote, say it in our narration ("Techno bole: ...").
- "label": the SECTION LABEL shown in a small dark pill above the captions for the whole beat, like a chapter of
  the story - 2-4 words, CAPS, English or simple Hinglish: "GTA 6 WINS GOTY", "ONE WENT TO ZELDA", "FIRST OUT IN 1998",
  "LOST: ART DIRECTION", "DAY 1 LEADER", "INDIA'S BEST", "THE CLUTCH", "ZONE NE MAARA" (the take beat: what it MEANS, not "MY TAKE"), "+ SUBSCRIBE" (the
  last beat). It adds context the voice doesn't say word for word. Every beat gets one.
- "data_card": a small animated info card at the top of the screen, ONLY when the story has real numbers/lists
  (max 2 per Short, never invented, null otherwise). One of:
    {"type": "checklist", "title": "GTA 6 WON", "items": ["GAME DIRECTION", "NARRATIVE", "SCORE & MUSIC"], "total": 8}
        (items tick in one by one while the beat plays; total = how many in all)
    {"type": "meter", "title": "MOST WINS IN ONE NIGHT", "rows": [{"label": "CLAIR OBSCUR", "value": 9},
        {"label": "GTA 6", "value": 8}]}
    {"type": "scoreboard", "title": "PMGC GRAND FINALS - DAY 1", "rows": [{"label": "TEAM A", "value": "86 PTS"},
        {"label": "TEAM B", "value": "71 PTS"}]}   (max 5 rows - standings, prize money, kills)
    {"type": "versus", "title": "BEST ART DIRECTION?", "a": "GTA 6", "b": "ZELDA"}   (on the QUESTION beat: the
        either/or poll people answer in the comments)
- "emph": 1-3 words from that beat's narration (exact spelling) that should pop on screen: the number, the name,
  the verdict.
- Scenes: only use the refs listed. Prefer FACE scenes for the hook and the question (faces stop the scroll). Never
  use the same scene for two beats in a row. If no scene fits, set "scene": null (the editor picks a strong one).
- Never say the names of the YouTube channels the clips come from (unless that person IS the story).
- Facts only from the research. No slurs, no insults, neutral on controversies. If the research does not support a
  number, leave the number out - never round up, never invent a "record".

COVER / THUMBNAIL (built like the benchmark: a dramatic scene + the subject in giant white letters + a yellow
hook banner + the creator's face when a creator is the story):
- "cover_subject": 1-3 words in giant letters: the GAME when the story happens in a game ("GTA 6", "BGMI") - the
  creator's FACE goes on the cover, so his name doesn't need to; otherwise the event/creator ("PMGC 2026").
- "cover_hook": 1-3 words in the yellow banner that make people NEED to know - a curiosity question or equation,
  never a summary. The benchmark's best covers (100K+ views): "STOLEN = MINE?", "BREAKFAST?", "6 STAR?",
  "66 HOURS / THE END", "MONEY GLITCH STILL WORKS", "8 OUT OF 9", "RED HULK?!". Bad (ours, ~1K views): "VICE CITY
  EXPLORED", "TWO CO-OWNERS!", "15TH OF 16" (a summary or a table rank). Max 18 characters.
- "cover_scene_prompt": ONE vivid English sentence describing a single cinematic picture of the story for an image
  generator, e.g. "a golden trophy standing on a wet neon Vice City street at sunset, with an old 1998 game
  cartridge circled in red at its base" / "a polar bear and a tiger walking through a luxury jewellery store, the
  bear circled in yellow". Show the story's key object; a red/yellow circle around the detail is welcome. No text,
  no logos, no real identifiable people.
- "cover_face": true when the creator/player's own reaction is part of the story (their facecam goes on the cover).
- "cover_text": the same idea as one line (used where only one line fits): "GTA 6 *8 OUT OF 9*".
- "cover_tag": 1-2 words badge: BREAKING / RESULT / CONFIRMED / LEAK / DRAMA / FACT CHECK
- "cover_scene": the ref of the single best real frame for the cover (a clear face or the most striking image).
TITLE: English, the creator's NAME FIRST only when Indian gaming viewers know him (Techno Gamerz, Total Gaming, Mythpat, Scout,
  IShowSpeed, Kai Cenat, MrBeast...); for anyone else lead with the THING ("GTA 6 Has a ..."), never "A GTA 6 Player", and leave the name out, a specific concrete action (past tense), then a short twist sentence,
  45-90 characters, ends with 🎮 - e.g. "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery 🎮".

Return JSON only (no description/tags/Devanagari - a second step writes those):
{"title": "...", "format": "story", "thumbnail_text": "2-4 words", "cover_subject": "GTA 6", "cover_hook": "8 OUT OF 9",
 "cover_scene_prompt": "...", "cover_face": false, "cover_text": "...", "cover_tag": "RESULT", "cover_scene": "v1#3",
 "comment_question": "the either/or question in Hinglish, max 10 words",
 "beats": [{"role": "hook", "chapter": "Chapter name (long only)", "narration": "...", "scene": "v1#3", "raw": false,
            "raw_seconds": 0, "label": "GTA 6 WINS GOTY", "data_card": null, "scenes": ["v1#4"], "emph": ["..."]}]}
"""


FINISHER = """You prepare a finished Hindi/Hinglish news video script for voicing and upload. Do NOT change the story.
1) "speak": for EVERY narration line, the SAME words in Devanagari exactly as a Hindi speaker says them, so the
   voice engine pronounces them right. EVERY word in Devanagari - no Latin letters at all, not even inside a word
   (subscribers -> सब्सक्राइबर्स, views -> व्यूज़, reveal -> रिवील, gaming -> गेमिंग, GTA 6 -> जीटीए सिक्स, streamer -> स्ट्रीमर, EA -> ईए, OTT -> ओटीटी).
   Numbers as spoken words (52 -> बावन, 149 -> एक सौ उनचास, 1 crore -> एक करोड़, 14.4 million -> चौदह दशमलव चार मिलियन).
   Add commas where a speaker breathes; put "..." before a twist word for a tiny pause.
   Return it as a list of objects {"i": <line number>, "t": "<Devanagari>"} - one for every line number.
2) "description": written for viewers and for search, NOT a research log - in clean ENGLISH, like this example:
   "Kai Cenat set himself a GTA 6 challenge: hit all eight major banks in one run, aim for $1.2 million, and don't
   get caught. / The first bank went wrong straight away... / Then he found the trick... / All eight banks done.
   Then came the count: $356,000, another $178,000... in his words, "almost a millionaire.""
   3-4 short paragraphs that retell the story IN ORDER with the real names, numbers, dates and one short quote if
   there is one; then one line starting "My take:" that is useful to the viewer. Unconfirmed things are hedged
   naturally in the sentence ("reportedly", "according to X") - never a "Claim:" label. Never mention headlines,
   search results, sources reviewed, transcripts or "our research". State the confirmed number plainly; never write
   that outlets disagree or that a count "is still unresolved" - that belongs in our notes, not the description.
3) "comment_question": one either/or question in Hinglish (max 12 words) for the pinned comment.
4) "tags": 12-15 specific search phrases people type (names + game/show + event), no generic words, no channel name.
5) "hashtags": 3-5 hashtags, most specific first (names, the game/show). No #gta6 unless the story is about GTA 6.
Return JSON only: {"speak": [{"i": 1, "t": "..."}], "description": "...", "comment_question": "...",
"tags": ["..."], "hashtags": ["#..."]}"""


def _speak_list(sp, n: int) -> list[str] | None:
    """Accept [{"i": 1, "t": ".."}] (new, robust) or a plain list of n strings (old). None if it can't be lined up."""
    if not isinstance(sp, list) or not sp:
        return None
    if all(isinstance(x, dict) for x in sp):
        out = [""] * n
        for x in sp:
            try:
                i = int(x.get("i")) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < n:
                out[i] = str(x.get("t") or x.get("text") or "").strip()
        return out
    if len(sp) == n:
        return [str(x or "").strip() for x in sp]
    return None


def _fix_latin(beats: list[dict], cfg: dict) -> None:
    """Voice text must be pure Devanagari: 'रीveal' makes the Hindi voice stumble. One small call fixes the leftovers."""
    from .. import llm
    from ..utils import warn
    bad = [k for k, b in enumerate(beats) if b.get("speak") and _LATIN.search(b["speak"])]
    if not bad:
        return
    prompt = ("These Hindi voice lines still contain Latin letters. Rewrite each one fully in Devanagari exactly as it is "
              "spoken (English words phonetically, numbers as words). Change nothing else.\n"
              + "\n".join(f"{n + 1}. {beats[k]['speak']}" for n, k in enumerate(bad))
              + '\nReturn JSON only: {"speak": [{"i": 1, "t": "..."}]}')
    try:
        r, _ = llm.ask_json(cfg, prompt, task="fast", key="speak", max_tokens=2500, step="finish (Haiku)")
        fixed = _speak_list(r.get("speak"), len(bad)) or []
    except Exception as e:  # noqa: BLE001
        warn(f"   could not clean Latin letters from the voice text ({str(e)[:60]})")
        return
    for n, k in enumerate(bad):
        if n < len(fixed) and fixed[n] and not _LATIN.search(fixed[n]):
            beats[k]["speak"] = fixed[n]
    left = sum(1 for k in bad if _LATIN.search(beats[k]["speak"]))
    if left:
        warn(f"   {left} voice line(s) still contain Latin letters - check the pronunciation of this video")


def _drifted(narr: str, speak: str) -> bool:
    """True when the Devanagari voice line clearly says something other than the Roman caption line
    (Haiku shortened, skipped or rewrote it). Numbers count as several spoken words, so only gross gaps count."""
    rw = [w for w in re.findall(r"[A-Za-z]+|\d+", narr or "")]
    if len(rw) < 4 or not speak:
        return False
    digits = sum(len(w) for w in rw if w.isdigit())
    words = sum(1 for w in rw if not w.isdigit())
    sw = len(speak.split())
    low, high = 0.7 * words, 1.6 * words + 2.5 * digits + 3
    return sw < low or sw > high


def _fix_drift(beats: list[dict], cfg: dict) -> None:
    """Voice must say exactly what the subtitle says. Lines whose Devanagari drifted are rewritten word for word."""
    from .. import llm
    from ..utils import log, warn
    bad = [k for k, b in enumerate(beats) if b.get("narration") and _drifted(b["narration"], b.get("speak", ""))]
    if not bad:
        return
    prompt = ("Write each Hinglish line below in Devanagari WORD FOR WORD, exactly as it is spoken: same words, same "
              "order, nothing added, nothing dropped, nothing summarised. English words phonetically, numbers as "
              "spoken words.\n" + "\n".join(f"{n + 1}. {beats[k]['narration']}" for n, k in enumerate(bad))
              + '\nReturn JSON only: {"speak": [{"i": 1, "t": "..."}]}')
    try:
        r, _ = llm.ask_json(cfg, prompt, task="fast", key="speak", max_tokens=2500, step="finish (Haiku)")
        fixed = _speak_list(r.get("speak"), len(bad)) or []
    except Exception as e:  # noqa: BLE001
        warn(f"   could not re-check the voice text ({str(e)[:60]})")
        return
    done = 0
    for n, k in enumerate(bad):
        if n < len(fixed) and fixed[n] and not _drifted(beats[k]["narration"], fixed[n]):
            beats[k]["speak"] = fixed[n]
            done += 1
    log(f"   voice text: {done}/{len(bad)} line(s) re-written word for word to match the subtitles")


def finish_script(data: dict, facts: dict, cfg: dict) -> dict:
    """Cheap step (Haiku): Devanagari voice text for every line + description + tags + hashtags."""
    from .. import llm
    from ..utils import warn
    def _body(b):                          # the fixed sign-off is not re-translated (its Hindi is in the config)
        t = b.get("cta_tail")
        return b["narration"][: -len(t[0])].strip() if t and t[1] and b["narration"].endswith(t[0]) else b["narration"]
    lines = [_body(b) or "-" for b in data["beats"]]
    prompt = ("TITLE: " + str(data.get("title", "")) + "\nFACTS: " + str(facts.get("summary", "")) + " | "
              + "; ".join(facts.get("confirmed", [])[:10]) + " | claims: " + "; ".join(facts.get("claimed", [])[:5])
              + "\nNARRATION LINES (" + str(len(lines)) + "):\n" + "\n".join(f"{k + 1}. {ln}" for k, ln in enumerate(lines)))
    try:
        r, _ = llm.ask_json(cfg, prompt, task="fast", key="speak", max_tokens=7000, system=FINISHER, step="finish (Haiku)")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   finishing step failed ({str(e)[:80]}) - voice will read the Roman text")
        return data
    sp = _speak_list(r.get("speak"), len(lines))
    if sp:
        missing = 0
        for b, s_ in zip(data["beats"], sp):
            if b["narration"] and not b.get("speak"):
                s_ = _ANNOUNCE.sub("", s_ or "").strip()
                t = b.get("cta_tail")
                if t and t[1] and b["narration"].endswith(t[0]):
                    s_ = ((s_ or "").strip() + " " + t[1]).strip() if _body(b) else t[1]
                b["speak"] = s_
                missing += 0 if s_ else 1
        if missing:
            warn(f"   {missing} line(s) got no Devanagari voice text - the voice reads those in Roman")
        _fix_drift(data["beats"], cfg)
        _fix_latin(data["beats"], cfg)
    else:
        warn("   Devanagari lines didn't line up - voice reads the Roman text")
    for k in ("description", "tags", "hashtags", "comment_question"):
        if r.get(k):
            data[k] = r[k]
    return data


def _finished(text: str) -> bool:
    t = (text or "").strip()
    return bool(t) and t[-1] in _END_OK


def clean_beats(raw_beats: list, truncated: bool = False, allow_raw: bool = False) -> tuple[list[dict], bool]:
    """Normalise the model's beats. Returns (beats, dropped_unfinished_tail).

    The LAST beat is dropped when the answer was cut off at the token limit, or when it plainly stops
    mid-sentence (no closing punctuation)."""
    beats = []
    for b in raw_beats or []:
        if not isinstance(b, dict):
            continue
        narr = re.sub(r"\s+", " ", str(b.get("narration") or "")).strip()
        raw = bool(b.get("raw")) and allow_raw
        if not narr:
            continue                  # a raw (creator-voice) beat has no narration: never used unless allowed
        role = str(b.get("role") or "").strip().lower()
        try:
            rs = min(10.0, max(2.0, float(b.get("raw_seconds") or 4))) if raw else 0
        except (TypeError, ValueError):
            rs = 4.0 if raw else 0
        card = b.get("card")
        card = re.sub(r"\s+", " ", str(card)).strip()[:40] if card not in (None, "", "null") else None
        label = re.sub(r"\s+", " ", str(b.get("label") or "")).strip().upper()[:28] or None
        if label in ("MY TAKE", "HAMARI RAAY", "OUR TAKE"):
            label = None                           # the take gets a content label, never a "this is my opinion" tag
        narr = _ANNOUNCE.sub("", narr).strip()
        if narr and narr[0].islower():
            narr = narr[0].upper() + narr[1:]
        extra = [str(x) for x in (b.get("scenes") or []) if str(x).strip()][:3] if isinstance(b.get("scenes"), list) else []
        dc = b.get("data_card") if isinstance(b.get("data_card"), dict) else None
        if dc and str(dc.get("type", "")).lower() not in ("checklist", "meter", "scoreboard", "versus"):
            dc = None
        emph = [str(w).strip() for w in (b.get("emph") or []) if str(w).strip()][:3] if isinstance(b.get("emph"), list) else []
        beats.append({"role": role if role in ROLES else "", "chapter": b.get("chapter") or "", "narration": narr,
                      "speak": str(b.get("speak") or "").strip(), "scene": b.get("scene") or None,
                      "raw": raw, "raw_seconds": rs, "card": card, "emph": emph, "label": label, "data_card": dc,
                      "scenes": extra})
    dropped = False
    while beats and not beats[-1]["raw"]:
        if truncated or not _finished(beats[-1]["narration"]):
            beats.pop()
            dropped = True
            truncated = False          # only the very last beat is suspect because of the token limit
            continue
        break
    if beats:
        if not beats[0]["role"]:
            beats[0]["role"] = "hook"
        for b in beats[1:]:
            if b["role"] == "hook":
                b["role"] = "setup"
    return beats, dropped


_ANNOUNCE = re.compile(r"^\s*(hamari|humari|hamaari|humaari|meri|apni)\s+raay\s*(ye\s+hai|yeh\s+hai|hai)?\s*[,:\-–—.]*\s*"
                       r"|^\s*(seedhi|sidhi)\s+baat\s*[,:\-–—.]*\s*|^\s*sach\s+kahun\s+to\s*[,:\-–—.]*\s*"
                       r"|^\s*my\s+take\s*[,:\-–—.]*\s*|^\s*(हमारी|मेरी|हमारी)\s+राय\s*(ये|यह)?\s*(है)?\s*[,:\-–—।]*\s*"
                       r"|^\s*सीधी\s+बात\s*[,:\-–—।]*\s*", re.I)
_COMMENT = re.compile(r"\s*(comment|comments)\s+(karo|kar\s*do|mein\s+batao|me\s+batao|kariye)[.!]*", re.I)
_CTA_SENT = re.compile(r"[^.!?]*\b(subscribe|subscribed|follow|bell|sabsakraib|सब्सक्राइब|फॉलो)\b[^.!?]*[.!?]?", re.I)


OLD_CTA = "Gaming aur entertainment ki har badi khabar ke liye, subscribe karo Khabar Yaha Waha Ki!"


def cta_lines(cta: dict) -> list[list[str]]:
    """[[roman, devanagari]] - the sign-offs of the config (an own "roman" / "speak" pair still works)."""
    out = [[str(x[0]).strip(), str(x[1]).strip()] for x in cta.get("lines") or [] if isinstance(x, (list, tuple)) and len(x) == 2]
    own = str(cta.get("roman") or "").strip()
    return [[own, str(cta.get("speak") or "").strip()]] if own and own != OLD_CTA else out


def pick_cta(beats: list[dict], cta: dict) -> list[str] | None:
    """Always the same one for the same Short (its first line decides), different ones across Shorts."""
    import zlib
    ls = cta_lines(cta)
    return ls[zlib.crc32(str(beats[0].get("narration") or "").encode()) % len(ls)] if ls and beats else None


def _sign_off(beats: list[dict], cta: dict) -> None:
    """The last line always ends with the channel's own sign-off (config news.cta), never the writer's improvised
    'subscribe karo'. Any subscribe/follow sentence the writer added is removed first."""
    last = next((b for b in reversed(beats) if b.get("narration") and not b.get("raw")), None)
    if last is None:
        return
    pair = pick_cta(beats, cta)
    if not pair:
        return
    roman = pair[0]
    if last["narration"].lower().endswith(roman.lower()) and last.get("cta_tail"):
        return
    q = _COMMENT.sub("", _CTA_SENT.sub("", last["narration"])).strip()
    q = re.sub(r"\s+", " ", q).strip(" ,")
    if q and q[-1] not in ".!?":
        q += "?"
    last["narration"] = (q + " " + roman).strip()
    last["speak"] = ""                     # the finishing step writes the question's Hindi; the sign-off's is fixed
    last["cta_tail"] = [roman, pair[1]]
    last["label"] = "+ SUBSCRIBE"


def _has_cta(beats: list[dict]) -> bool:
    tail = " ".join(b["narration"].lower() for b in beats[-2:])
    return "subscribe" in tail or "follow" in tail


def _length_brief(fmt: str, topic: dict, cfg: dict, minutes: float) -> tuple[str, int]:
    n = cfg.get("news", {})
    if fmt == "short":
        secs = float(n.get("short_seconds", 38))
        lo, hi = max(20.0, secs - 8), secs + 8
        f = str(topic.get("format") or "story").lower()
        plan = FORMATS.get(f, FORMATS["story"])[1]
        others = "\n".join(f"    {k}: {v[0]}" for k, v in FORMATS.items())
        return (f"A YouTube SHORT of {lo:.0f}-{hi:.0f} seconds = {int(lo * WPS)}-{int(hi * WPS)} spoken words IN TOTAL. "
                f"Not longer: every extra second costs viewers. 5-7 beats, max 22 words per beat (hook max 8).\n"
                f"FORMAT suggested by the editor: \"{f}\" = {plan}.\n"
                f"  Switch to another format only if it clearly fits better (say which in \"format\"):\n{others}\n"
                "The hook's scene must be the strongest visual (a face / the creator's stream / the in-game moment), "
                "never a logo, a dark frame or a title card. The last line should hand back to the first line's "
                "idea so the Short loops naturally."), 8000      # a cap, not a cost: 2500 cut off every sample script
    length = (f"A LONG video of about {minutes:.0f} minutes = about {int(minutes * 60 * WPS)} spoken words in total, "
              "in 4-7 chapters. The first 30-50 seconds are a COLD OPEN that teases the most shocking part and "
              "promises the payoff ('...par asli kahani isse kahin badi hai'). Then the story in order "
              "(background -> what happened -> reactions -> what's confirmed vs only claimed -> what next). "
              "Remind viewers to subscribe once in the middle and at the end. Roles: use hook for the first beat, "
              "twist/take where they fit, question for the last; leave role \"\" elsewhere.")
    if topic.get("stories"):
        length += ("\nThis is a NEWS ROUNDUP: one chapter per story below (biggest first), each 60-120 s with its own "
                   "mini hook, what happened, and why it matters; quick cold open teasing the top 3:\n" +
                   "\n".join(f"  - {st.get('headline', '')}" for st in topic["stories"]))
    return length, 16000


CREATOR_STORY = """CREATOR STORY (this is about a PERSON, not a game clip): keep the question or contrast of the TOPIC title;
cover_subject = his short name, cover_face true. Order: the surprising thing -> how it began -> what changed (date,
number) -> the turn -> the answer. Every fact comes from VERIFIED RESEARCH. A claim gets its owner ("team ke mutabik").
Real people: neutral and respectful, no insult, no gossip about family, looks or relationships, both sides of a dispute.
The pictures show him playing, streaming or at an event: never say "is clip mein"."""

HUMAN = """VOICE (humanized, like a friend telling it - not a news anchor): short spoken Hinglish sentences, one idea
each; react like a fan ("bhai", "socho", "aur tabhi"); cause and effect with "lekin" / "toh" / "aur phir"; no
filler ("doston", "aaj hum dekhenge", "is video mein"); never describe the screen ("is clip mein dikh raha hai") -
tell what HAPPENS; end on a question tied to this story that people want to answer in the comments.
NUMBERS, like people say them: at most 3 in the whole Short, each one because it surprises. Indian counting, rounded:
10.1 million -> "1 crore", 2.78 million -> "28 lakh", 949K -> "9 lakh se zyada". Never two decimals, never two numbers in one
sentence. All other numbers become a comparison ("uske aadhe subscribers", "teen guna views") or go on a card."""


def write_script(topic: dict, facts: dict, footage: list[dict], fmt: str, cfg: dict, minutes: float = 10,
                 extra: str = "") -> dict:
    from .. import llm
    from ..utils import log, warn
    n = cfg.get("news", {})
    length, max_tokens = _length_brief(fmt, topic, cfg, minutes)
    gaming_rule = ("This is a GAMING video: every visual must be gaming footage (streams, gameplay, esports, official "
                   "game trailers, creator vlogs). No movie/celebrity footage." if topic.get("category") == "gaming" else
                   "This is an ENTERTAINMENT video (movies/series/reality shows/stars/music).")
    facts_txt = "\n".join([(f"EVENT (official name, from the broadcast): {topic.get('event_title')}" if topic.get("event_title") else "EVENT: -"),
                           f"ON SCREEN (what the footage actually shows): {facts.get('on_screen') or '-'}",
                           f"IN THE VIDEO (from its own captions): {facts.get('in_video') or '-'}",
                           f"LATEST EVENT DATE: {facts.get('latest_date', '?')} (today: {time.strftime('%Y-%m-%d')})",
                           "BACKGROUND (old - max one line, always with its month): "
                           + "; ".join(str(x) for x in (facts.get("background") or [])[:5]),
                           f"SUMMARY: {facts.get('summary', '')}",
                           "CONFIRMED: " + "; ".join(facts.get("confirmed", [])[:12]),
                           "CLAIMED (not confirmed): " + "; ".join(facts.get("claimed", [])[:8]),
                           "TIMELINE: " + "; ".join(f"{t.get('when', '')}: {t.get('what', '')}"
                                                     for t in facts.get("timeline", [])[:12]),
                           "NUMBERS: " + "; ".join(facts.get("numbers", [])[:8]),
                           "PEOPLE: " + "; ".join(facts.get("people", [])[:10])])
    min_score = float(n.get("min_scene_score", 5))
    prompt = (extra + "\n" if extra else "") + f"""TOPIC: {topic.get('title')}
ANGLE: {topic.get('angle', '')}
STORY BEATS (the spine - tell these in order): {" -> ".join(str(b) for b in (topic.get("story") or []))}
{("HOOK (CHOSEN - the first beat says exactly this line; you may only fix its Hinglish): " if topic.get("footage_first") else "HOOK IDEA: ") + str(topic.get('hook', ''))}
{"TITLE + HOOK RULE: do not name the source YouTuber (viewers don't know him) and never title it 'A GTA 6 Player ...' - lead with the thing itself." if topic.get("creator_famous") is False else ""}
{CREATOR_STORY if topic.get("kind") and topic.get("kind") not in ("moment", "trend") else ""}
COVER IDEA: {topic.get('opening_shot', '') or " | ".join(topic.get("cover_lines") or [])}
{("KEY SCENES that show the story, in this order (the hook shows the first one): " + ", ".join(topic.get("key_refs") or [])) if topic.get("key_refs") else ""}
{HUMAN if topic.get("footage_first") else ""}
{length}
{gaming_rule}

VERIFIED RESEARCH (use only these facts; label claims as claims - "dawa hai", "abhi confirm nahi"):
{facts_txt}

{("WHAT IS SAID IN THE MAIN SOURCE VIDEO (auto-transcript, may have small errors) - build the story from these real"
  " events in order, use their concrete details, and quote one short line if it is strong:" + chr(10) + facts["said"])
 if facts.get("said") else ""}

FOOTAGE SCENES you can show (pick the scene that matches what the narration says at that moment):
{scene_catalog(footage, (30 if topic.get("footage_first") else 14) if fmt == "short" else 40, min_score)}
"""
    an = cfg.get("anthropic", {})
    task = str(an.get("short_script_task", "script") if fmt == "short" else an.get("long_script_task", "script"))
    info: dict = {}
    data, _ = llm.ask_json(cfg, prompt, task=task, key="beats", max_tokens=max_tokens,
                           system=WRITER_RULES + "\n" + STYLE, step=f"script ({fmt})", info=info)
    beats, dropped = clean_beats(data.get("beats"), bool(info.get("truncated")),
                                 bool(cfg.get("news", {}).get("allow_raw_audio", False)))
    if dropped:
        warn("   the script's last line was unfinished - removed it and rebuilt the ending")
    cta = n.get("cta", {})
    has_question = bool(beats) and ("?" in beats[-1]["narration"] or (len(beats) > 1 and "?" in beats[-2]["narration"]
                                                                       and beats[-1]["role"] == "question"))
    # add a question line ONLY when the script has none (v13.1 added a 2nd question when the writer's line had no
    # 'subscribe' in it -> "Soul upar jaayegi ya neeche?" asked twice)
    if beats and (dropped or not (has_question or _has_cta(beats))):
        q = str(data.get("comment_question") or "").strip()
        q = q if (q and _finished(q)) else str(cta.get("question_roman") or "Aapki kya raay hai?")
        tail = q
        # the question has no Devanagari yet -> let the finishing step write it (speak "") unless it is the stock CTA
        speak = "" if q != str(cta.get("question_roman") or "Aapki kya raay hai?") else \
            str(cta.get("question_speak") or "आपकी क्या राय है?").strip()
        prev = next((b["scene"] for b in beats if b["role"] == "hook" and b["scene"]), beats[-1]["scene"])
        beats.append({"role": "question", "chapter": beats[-1]["chapter"], "narration": tail, "speak": speak,
                      "scene": prev, "raw": False, "raw_seconds": 0, "card": None, "emph": [], "label": "+ SUBSCRIBE",
                      "data_card": None})
    if beats and beats[-1]["role"] != "question" and not beats[-1]["raw"]:
        beats[-1]["role"] = "question"
    if beats and cta_lines(cta) and n.get("fixed_signoff", True):
        _sign_off(beats, cta)
    data["beats"] = beats
    if beats:
        data = finish_script(data, facts, cfg)
    data.setdefault("title", topic.get("title", ""))
    data.setdefault("thumbnail_text", "")
    data.setdefault("cover_text", data.get("thumbnail_text") or topic.get("title", ""))
    data.setdefault("cover_tag", "VIRAL")
    data.setdefault("description", topic.get("angle", ""))
    data.setdefault("hashtags", [])
    data["format"] = str(data.get("format") or topic.get("format") or "story").lower()
    data["tags"] = [str(t).strip().lstrip("#") for t in (data.get("tags") or []) if str(t).strip()][:15]
    data["category"] = topic.get("category", "gaming")
    data["ref_scheme"] = REF_SCHEME              # the editor reads "v1#5" with the same numbering
    if fmt == "short":
        log(f"   script: {len(beats)} beats, format '{data['format']}', roles: "
            + " > ".join(b["role"] or "-" for b in beats))
    return data


def trim_to(script: dict, max_seconds: float, wps: float) -> dict:
    """Too long even after a rewrite: drop middle beats (never the hook, the twist, our take or the question)."""
    beats = script.get("beats") or []

    def secs():
        return sum(len(b["narration"].split()) for b in beats) / wps + sum(float(b.get("raw_seconds") or 0) for b in beats)

    order = ["", "setup", "proof"]            # what goes first
    while secs() > max_seconds and len(beats) > 4:
        cand = [k for k, b in enumerate(beats) if 0 < k < len(beats) - 1 and b["role"] in order and not b["raw"]]
        if not cand:
            break
        k = max(cand, key=lambda k: (order.index(beats[k]["role"]) == 0, k))   # un-roled first, then the latest setup/proof
        beats.pop(k)
    script["beats"] = beats
    return script


def view_count_angle(script: dict) -> bool:
    """True when the packaging is built on a view count ("14 Million Views in 12 Hours")."""
    first = (script.get("beats") or [{}])[0].get("narration", "")
    return any(_VIEWS.search(str(x or "")) for x in (script.get("title"), script.get("cover_text"), first))


CRITIC = """You are the toughest packaging editor of a viral Hindi gaming/entertainment Shorts channel.
Judge this Short's packaging. A viewer decides in 1 second from the COVER and the first spoken line, and in search
from the TITLE. Score 1-10 each: title, cover_text, hook.
TITLE formula that wins on this niche (benchmark: 842K "Ajjubhai Made GTA 6 Speak Hindi 🎮", 103K "Techno Gamerz Stole a
Car in GTA 6, Then Registered It in His Name 🎮", 84K "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery 🎮"):
English, the creator's NAME FIRST only when Indian gaming viewers know him (Techno Gamerz, Total Gaming, Mythpat, Scout,
  IShowSpeed, Kai Cenat, MrBeast...); for anyone else lead with the THING ("GTA 6 Has a ..."), never "A GTA 6 Player", and leave the name out, a specific concrete action in past tense, then a short twist sentence,
45-90 characters, ends with 🎮 (🎬 for entertainment). No Hinglish, no vague "shocking".
COVER: a big SUBJECT (the game, e.g. "GTA 6" - the creator's face is on the cover) + a yellow HOOK banner of 1-3
words that is a curiosity question/equation, not a summary ("STOLEN = MINE?", "BREAKFAST?", "6 STAR?", "8 OUT OF 9");
a summary hook ("VICE CITY EXPLORED", "15TH OF 16") scores 4 at most; cover_text = the same as one line with key
words in *stars*. HOOK: max 8 spoken Hinglish words that make you NEED the next sentence.
A title, cover or hook built on a VIEW COUNT ("14 Million Views in 12 Hours", "72 Lakh Views") scores 3 at most:
rewrite it around the event itself, using only the facts given. Nothing beyond the facts.
If any score is below 8, rewrite that part (keep facts identical). A hook rewrite must come with "hook_speak": the
same words in Devanagari as spoken (numbers as words, no Latin letters).
Also check PROMISE = PAYOFF: title, cover and hook must be about the same event. A hook or cover that shows doubt
("10 ya 8?", "confirm nahi") scores 4 at most.
Return compact JSON only: {"scores": {"title": 0, "cover_text": 0, "hook": 0}, "title": "...", "cover_text": "...",
"cover_subject": "...", "cover_hook": "...", "cover_tag": "...", "hook": "...", "hook_speak": "...", "why": "max 12 words"}"""


def review_packaging(script: dict, topic: dict, cfg: dict, facts: dict | None = None) -> dict:
    """One small call: sharpen title / cover / hook before the voice is recorded."""
    from .. import llm
    from ..utils import log, warn
    if not cfg.get("news", {}).get("packaging_review", True) or not script.get("beats"):
        return script
    first = script["beats"][0]
    facts = facts or {}
    prompt = (f"STORY: {topic.get('angle', '')}\nFACTS: {'; '.join((facts.get('confirmed') or [])[:6])}"
              + ("\nThe source YouTuber is NOT known to our viewers: no YouTuber's name in title, cover or hook."
                 if topic.get("creator_famous") is False else "")
              + f"\nTITLE: {script.get('title', '')}\nCOVER: {script.get('cover_text', '')}"
              f"\nCOVER SUBJECT: {script.get('cover_subject', '')} | COVER HOOK BANNER: {script.get('cover_hook', '')}"
              f"\nCOVER TAG: {script.get('cover_tag', '')}\nHOOK (first spoken line): {first.get('narration', '')}\n"
              f"SECOND LINE: {script['beats'][1]['narration'] if len(script['beats']) > 1 else ''}\nCATEGORY: {topic.get('category')}"
              + ("\nNOTE: this packaging is built on a view count - rewrite title, cover and hook around what happened."
                 if view_count_angle(script) else ""))
    try:
        # was max_tokens=600: the Devanagari hook alone overflowed it, the JSON was cut and the review was skipped
        # on every single Short
        r, _ = llm.ask_json(cfg, prompt, task=str(cfg.get("anthropic", {}).get("title_task", "script")), key="scores",
                            max_tokens=2000, system=CRITIC, step="title + cover (Opus)")
    except Exception as e:  # noqa: BLE001
        warn(f"   packaging review skipped ({str(e)[:80]})")
        return script
    sc = r.get("scores") or {}
    log(f"   packaging review: title {sc.get('title')}/10, cover {sc.get('cover_text')}/10, hook {sc.get('hook')}/10"
        + (f" - {str(r.get('why', ''))[:80]}" if r.get("why") else ""))

    def low(k):
        try:
            return float(sc.get(k, 10)) < 8
        except (TypeError, ValueError):
            return False
    if low("title") and 8 <= len(str(r.get("title") or "").strip()) <= 100:
        script["title"] = str(r["title"]).strip()
    if low("cover_text") and r.get("cover_text"):
        script["cover_text"] = str(r["cover_text"]).strip()
        script["cover_tag"] = str(r.get("cover_tag") or script.get("cover_tag", "")).strip()
        for k in ("cover_subject", "cover_hook"):
            if 1 <= len(str(r.get(k) or "").split()) <= 4:
                script[k] = str(r[k]).strip()
    hook, hs = str(r.get("hook") or "").strip(), str(r.get("hook_speak") or "").strip()
    if topic.get("hook_locked"):
        hook = ""                                          # chosen by the hook lab's jury
    if low("hook") and hook and hs and _finished(hook) and not _LATIN.search(hs):
        first["narration"], first["speak"] = hook, hs
    script["packaging_scores"] = sc
    return script
