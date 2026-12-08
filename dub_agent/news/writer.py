"""Narrator script writer: one storyteller voice, beats tied to real scenes, hook first, facts checked."""
from __future__ import annotations

from .topics import STYLE

WPS = 2.6  # Hinglish narration words per second (fast YouTube storyteller pace)


def scene_catalog(footage: list[dict], max_per_video: int = 40) -> str:
    rows = []
    for vi, it in enumerate(footage):
        if not it.get("scenes"):
            continue
        rows.append(f"VIDEO v{vi + 1}: \"{it.get('title', '')[:80]}\" by {it.get('channel', '?')}")
        best = sorted(it["scenes"], key=lambda s: -float(s.get("score", 0)))[:max_per_video]
        for sj, sc in enumerate(sorted(best, key=lambda s: s["start"])):
            sc["_ref"] = f"v{vi + 1}#{sj + 1}"
            rows.append(f"  {sc['_ref']} [{sc['start']:.0f}-{sc['end']:.0f}s, {sc['end'] - sc['start']:.0f}s] "
                        f"{sc.get('category', '')} use={sc.get('score')}: {sc.get('what', '')}")
    return "\n".join(rows) or "(no footage scenes available - use cards)"


WRITER_RULES = """
You are the head writer + video editor of a top Hindi/Hinglish YouTube channel (gaming + entertainment news).
Write the narration for ONE video and choose the footage for every beat.

WRITING RULES:
- Voice: one energetic storyteller, natural spoken Hinglish (Roman script, no Devanagari), like a friend telling a
  crazy story - short sentences, rhythm, suspense, no filler, no robotic news-reader tone, no long pauses.
- Every beat = 1-3 sentences (8-35 words) + the scene shown during it. Match words to visuals ("dekho yahan...").
- "raw": true on a beat = play that scene's ORIGINAL audio (a streamer's reaction/quote) for max 10 seconds with NO
  narration (narration ""). Use 0-3 raw beats in a long video, 0-1 in a Short, only when the original sound is the
  point. Give "raw_seconds" (3-10).
- "card": optional on-screen text for the beat (a number, a name, "CONFIRMED", "SIRF DAWA", a date) - max 5 words.
- If no scene fits, set "scene": null and give a "card" text.
- Never say the names of the YouTube channels the clips come from (unless that person IS the story).
- The LAST beat ends with the comment question AND the subscribe line, e.g.
  "...comment mein batao, aur aisi khabron ke liye Khabar Yaha Waha Ki ko subscribe karo!"
- Facts only from the research. No slurs, no insults, neutral on controversies.

COVER (the first 1.5 seconds of a Short work as its thumbnail - this decides the swipe):
- "cover_text": 3-7 words in caps-style Hinglish/English, the most shocking fact, with the 1-2 key words wrapped in
  *stars* for yellow highlight, e.g. "SPEED NE BOLA NO... *17 GHANTE* BAAD", "*₹25 LAKH* MAHINA?", "BIGG BOSS MEIN *SCOUT*?!"
TITLE: English, the Indian creator's NAME FIRST, a specific concrete action (past tense), then a short twist sentence,
  45-90 characters, ends with 🎮 - e.g. "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery 🎮".
- "cover_tag": 1-2 words badge: BREAKING / VIRAL / EXPOSED / RESULT / CONFIRMED / LEAK / DRAMA

Return JSON only (no description/tags/Devanagari - a second step writes those):
{"title": "...", "thumbnail_text": "2-4 words", "cover_text": "...", "cover_tag": "VIRAL",
  "beats": [{"chapter": "Chapter name (long only)", "narration": "...", "scene": "v1#3", "raw": false, "raw_seconds": 0, "card": null}]}
"""


FINISHER = """You prepare a finished Hindi/Hinglish news video script for voicing and upload. Do NOT change the story.
1) "speak": for EVERY narration line, the SAME words in Devanagari exactly as a Hindi speaker says them, so the
   voice engine pronounces them right. English words phonetically in Devanagari (gaming -> गेमिंग, GTA 6 -> जीटीए सिक्स,
   streamer -> स्ट्रीमर), numbers as spoken words (52 -> बावन, 149 -> एक सौ उनचास, 1 crore -> एक करोड़), names phonetically.
2) "description": the full story retold in 3-4 short English paragraphs with the real names, numbers, dates and quotes
   from the facts (this is what search reads), then one question line for comments. Mark unconfirmed claims as claims.
3) "tags": 12-15 specific search phrases people type (names + game/show + event), no generic words.
4) "hashtags": 3-5 hashtags.
Return JSON only: {"speak": ["...one per line, same order and count..."], "description": "...", "tags": ["..."], "hashtags": ["#..."]}"""


def finish_script(data: dict, facts: dict, cfg: dict) -> dict:
    """Cheap step (Haiku): Devanagari voice text for every line + description + tags + hashtags."""
    from .. import llm
    lines = [b["narration"] for b in data["beats"]]
    prompt = ("TITLE: " + str(data.get("title", "")) + "\nFACTS: " + str(facts.get("summary", "")) + " | "
              + "; ".join(facts.get("confirmed", [])[:10]) + " | claims: " + "; ".join(facts.get("claimed", [])[:5])
              + "\nSOURCES: " + ", ".join(s_.get("url", "") for s_ in facts.get("sources", [])[:6])
              + "\nNARRATION LINES (" + str(len(lines)) + "):\n" + "\n".join(f"{k + 1}. {ln}" for k, ln in enumerate(lines)))
    try:
        r, _ = llm.ask_json(cfg, prompt, task="fast", key="speak", max_tokens=5000, system=FINISHER, step="finish (Haiku)")
    except Exception as e:  # noqa: BLE001
        from ..utils import warn
        warn(f"   finishing step failed ({str(e)[:80]}) - voice will read the Roman text")
        return data
    sp = r.get("speak") or []
    if isinstance(sp, list) and len(sp) == len(lines):
        for b, s_ in zip(data["beats"], sp):
            if b["narration"] and not b.get("speak"):
                b["speak"] = str(s_ or "").strip()
    else:
        from ..utils import warn
        warn(f"   Devanagari lines didn't line up ({len(sp)} vs {len(lines)}) - voice reads the Roman text")
    for k in ("description", "tags", "hashtags"):
        if r.get(k):
            data[k] = r[k]
    return data



def write_script(topic: dict, facts: dict, footage: list[dict], fmt: str, cfg: dict, minutes: float = 10,
                 extra: str = "") -> dict:
    n = cfg.get("news", {})
    if fmt == "short":
        secs = float(n.get("short_seconds", 50))
        length = (f"A YouTube SHORT of {secs - 8:.0f}-{secs + 8:.0f} seconds = {int((secs - 8) * WPS)}-{int((secs + 8) * WPS)} "
                  "spoken words in total (NOT less - a 25-second Short is too thin). Story arc in 5-8 beats:\n"
                  "  1) HOOK (max 2 s, max 8 words) naming the person/thing + the shock\n"
                  "  2) SETUP: what was expected / what they said before\n"
                  "  3) PROOF: what actually happened, with the number/time/quote (show it on screen)\n"
                  "  4) TWIST: the detail nobody expected\n"
                  "  5) QUESTION to the viewer + subscribe line.\n"
                  "Beat 1's scene must be the strongest visual (the creator's face/stream or the in-game moment), "
                  "never a logo, a dark frame or a generic trailer shot. Use \"card\" for time jumps and numbers "
                  "the viewer should see (e.g. \"17 HOURS LATER\", \"₹25 LAKH/MONTH?\").")
    else:
        length = (f"A LONG video of about {minutes:.0f} minutes = about {int(minutes * 60 * WPS)} spoken words in total, "
                  "in 4-7 chapters. The first 30-50 seconds are a COLD OPEN that teases the most shocking part and "
                  "promises the payoff ('...par asli kahani isse kahin badi hai'). Then the story in order "
                  "(background -> what happened -> reactions -> what's confirmed vs only claimed -> what next). "
                  "Remind viewers to subscribe once in the middle and at the end.")
        if topic.get("stories"):
            length += ("\nThis is a NEWS ROUNDUP: one chapter per story below (biggest first), each 60-120 s with its own "
                       "mini hook, what happened, and why it matters; quick cold open teasing the top 3:\n" +
                       "\n".join(f"  - {st.get('headline', '')}" for st in topic["stories"]))
    gaming_rule = ("This is a GAMING video: every visual must be gaming footage (streams, gameplay, esports, official "
                   "game trailers, creator vlogs). No movie/celebrity footage." if topic.get("category") == "gaming" else
                   "This is an ENTERTAINMENT video (movies/series/reality shows/stars/music).")
    facts_txt = "\n".join([f"SUMMARY: {facts.get('summary', '')}",
                           "CONFIRMED: " + "; ".join(facts.get("confirmed", [])[:12]),
                           "CLAIMED (not confirmed): " + "; ".join(facts.get("claimed", [])[:8]),
                           "TIMELINE: " + "; ".join(f"{t.get('when', '')}: {t.get('what', '')}"
                                                     for t in facts.get("timeline", [])[:12]),
                           "NUMBERS: " + "; ".join(facts.get("numbers", [])[:8]),
                           "PEOPLE: " + "; ".join(facts.get("people", [])[:10])])
    prompt = (extra + "\n" if extra else "") + f"""TOPIC: {topic.get('title')}
ANGLE: {topic.get('angle', '')}
HOOK IDEA: {topic.get('hook', '')}
COVER IDEA: {topic.get('opening_shot', '')}
{length}
{gaming_rule}

VERIFIED RESEARCH (use only these facts; label claims as claims - "dawa kiya gaya", "abhi confirm nahi hai"):
{facts_txt}

FOOTAGE SCENES you can show (pick the scene that matches what the narration says at that moment):
{scene_catalog(footage, 14 if fmt == "short" else 40)}
"""
    from .. import llm
    task = str(cfg.get("anthropic", {}).get("short_script_task", "write")) if fmt == "short" else "write"
    data, _ = llm.ask_json(cfg, prompt, task=task, key="beats", max_tokens=2500 if fmt == "short" else 9000,
                           system=WRITER_RULES + "\n" + STYLE, step=f"script ({fmt})")
    beats = []
    for b in data.get("beats") or []:
        narr = str(b.get("narration") or "").strip()
        raw = bool(b.get("raw"))
        if not narr and not raw:
            continue
        beats.append({"chapter": b.get("chapter") or "", "narration": narr,
                      "speak": str(b.get("speak") or "").strip(), "scene": b.get("scene"),
                      "raw": raw, "raw_seconds": min(10.0, max(2.0, float(b.get("raw_seconds") or 6))) if raw else 0,
                      "card": b.get("card")})
    cta = n.get("cta", {})
    if beats and "subscribe" not in " ".join(b["narration"].lower() for b in beats[-2:]):
        beats.append({"chapter": beats[-1]["chapter"], "narration": cta.get("roman", ""), "speak": cta.get("speak", ""),
                      "scene": beats[-1]["scene"], "raw": False, "raw_seconds": 0, "card": None})
    data["beats"] = beats
    if beats:
        data = finish_script(data, facts, cfg)
    data.setdefault("title", topic.get("title", ""))
    data.setdefault("thumbnail_text", "")
    data.setdefault("cover_text", data.get("thumbnail_text") or topic.get("title", ""))
    data.setdefault("cover_tag", "VIRAL")
    data.setdefault("description", topic.get("angle", ""))
    data.setdefault("hashtags", [])
    data["tags"] = [str(t).strip().lstrip("#") for t in (data.get("tags") or []) if str(t).strip()][:15]
    data["category"] = topic.get("category", "gaming")
    return data


CRITIC = """You are the toughest packaging editor of a viral Hindi gaming/entertainment Shorts channel.
Judge this Short's packaging. A viewer decides in 1 second from the COVER and the first spoken line, and in search
from the TITLE. Score 1-10 each: title, cover_text, hook.
TITLE formula that wins on this niche (benchmark: 842K "Ajjubhai Made GTA 6 Speak Hindi 🎮", 103K "Techno Gamerz Stole a
Car in GTA 6, Then Registered It in His Name 🎮", 84K "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery 🎮"):
English, the Indian creator's NAME FIRST, a specific concrete action in past tense, then a short twist sentence,
45-90 characters, ends with 🎮. No Hinglish, no view-count stats, no vague "shocking".
COVER: max 7 words, key words in *stars*. HOOK: max 8 spoken Hinglish words that make you NEED the next sentence.
No lies beyond the facts.
If any score is below 8, rewrite that part (keep facts identical). The hook rewrite must come with "hook_speak":
the same words in Devanagari as spoken (numbers as words).
Return JSON only: {"scores": {"title": 0, "cover_text": 0, "hook": 0}, "title": "...", "cover_text": "...",
"cover_tag": "...", "hook": "...", "hook_speak": "...", "why": "one line"}"""


def review_packaging(script: dict, topic: dict, cfg: dict) -> dict:
    """One small call: sharpen title / cover / hook before the voice is recorded."""
    from .. import llm
    if not cfg.get("news", {}).get("packaging_review", True) or not script.get("beats"):
        return script
    first = script["beats"][0]
    prompt = (f"FACTS ANGLE: {topic.get('angle', '')}\nTITLE: {script.get('title', '')}\nCOVER: {script.get('cover_text', '')}"
              f"\nCOVER TAG: {script.get('cover_tag', '')}\nHOOK (first spoken line): {first.get('narration', '')}\n"
              f"SECOND LINE: {script['beats'][1]['narration'] if len(script['beats']) > 1 else ''}\nCATEGORY: {topic.get('category')}")
    try:
        r, _ = llm.ask_json(cfg, prompt, task=str(cfg.get("anthropic", {}).get("review_task", "fast")), key="scores",
                            max_tokens=600, system=CRITIC, step="packaging review")
    except Exception as e:  # noqa: BLE001
        from ..utils import warn
        warn(f"   packaging review skipped ({str(e)[:80]})")
        return script
    sc = r.get("scores") or {}
    from ..utils import log
    log(f"   packaging review: title {sc.get('title')}/10, cover {sc.get('cover_text')}/10, hook {sc.get('hook')}/10"
        + (f" - {str(r.get('why', ''))[:80]}" if r.get("why") else ""))
    def low(k):
        try:
            return float(sc.get(k, 10)) < 8
        except (TypeError, ValueError):
            return False
    if low("title") and r.get("title"):
        script["title"] = str(r["title"]).strip()
    if low("cover_text") and r.get("cover_text"):
        script["cover_text"] = str(r["cover_text"]).strip()
        script["cover_tag"] = str(r.get("cover_tag") or script.get("cover_tag", "")).strip()
    if low("hook") and r.get("hook") and r.get("hook_speak"):
        first["narration"] = str(r["hook"]).strip()
        first["speak"] = str(r["hook_speak"]).strip()
    script["packaging_scores"] = sc
    return script
