"""STORYBOARD: choose the pictures by LOOKING at them, before the voice is recorded - and repair a finished Short.

Until v22 the script writer picked scenes from one-line text descriptions and nobody looked at the pictures until the
video was finished; the review then listed what was wrong and left it to you. Now:

  1. before the voice   Opus sees real frames of every downloaded clip (one every ~2 s, labelled with video + second)
                        next to the script. For every line it gives the exact seconds that SHOW the words. A line no
                        frame can show is rewritten to what the frames do show - or the missing moment is looked up
                        in the source video, downloaded and offered to it once more.
  2. after the render   the review watches the Short. Below 8/10 (or anything under 7) its problems go back through
                        step 1, the Short is rendered again and reviewed again until 1-2 minor points are left (at most
                        news: review_fix_rounds times). The repair can change pictures, words, cards, labels and
                        caption position, cut a line, and download new footage.
                        The best version is the one you get.
The editor uses beat["shots"] exactly: no "next best scene" by itself any more.
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json

BOARD = """You are the picture editor of a Hindi gaming Shorts channel. Below are frames from the clips we have (label =
video + second in that video) and the script. A Short fails when the viewer hears one thing and sees another.

STORY: {title}
FACTS WE MAY SAY: {facts}
SCRIPT (i. [role] ~seconds | words | current card):
{lines}
{problems}
For EVERY line choose the exact shots. Rules:
- Each shot SHOWS what is said at that moment. Look at the frames, not at what a clip should contain. Generic filler
  (people walking, a car, the player standing around) is wrong unless the line is about it.
- "t" to "to" = the seconds where that picture really is on screen (consecutive frames tell you how long it lasts).
  Together the shots of a line should cover its seconds; 1.5-3 s each, so a 6 s line needs 2-4 shots.
- The strongest picture of the story opens the Short (line 1) and is the cover. Reveal shots land on reveal words.
- A line that names a game, person, team or thing shows THAT game, person, team or thing - never another one while the
  voice names it. Two things compared = cut between both.
- Use as many different videos as fit; two lines in a row never look alike (same room, same game view, same clothes).
- Heads whole: no shot where the face is cut off at the eyes or forehead.
- Do not use the same moment in two lines. Only the last line (question + subscribe) may return to the best pictures.
- All shots must look like the same thing: no clip that shows another creature / place / person / game than the story.
- Avoid black or unreadable frames, menus, burned-in subtitles, webcam-only frames, and body shots of bystanders.
- "x" = where the subject is, 0 (left) to 1 (right): the Short is a narrow vertical cut around that point.
- "cam" = the streamer's webcam in THAT frame as [left, top, width, height], each 0 to 1 of the whole frame (look at the exact
  frame: it moves between scenes); null when there is no webcam or his face fills the picture. The Short puts this box on top,
  so it must hold his whole head, without banners or chat.
- "face": true when a person's face fills most of that picture (no webcam box): words and cards are then moved under the chin.
- No screenshots of profiles, posts, tweets, chats, comment sections, menus or inventories, unless the line is about exactly
  that; old follower numbers on them contradict ours.
- If NO frame shows a line's words: {no_frame}
- At most one number in a line, said the Indian way (1 crore, 28 lakh).
- "narration": only when the line must change: simple spoken Hinglish, same length or shorter, true to the facts and
  frames, never announcing itself. Otherwise "". A claim that is neither in the facts nor visible has to go.
  Never write subscribe/follow lines (they are added automatically).
- "card": "keep", or "drop" when it adds nothing, repeats the words, or hides the picture that matters in that line, or a
  NEW card when a number needs to be seen (max 2 in the Short, numbers only from the facts):
  {{"type": "meter", "title": "MOST VIEWED", "rows": [{{"label": "GRANNY", "value": 65}}, {{"label": "MINECRAFT", "value": 21}}]}}
  or {{"type": "scoreboard", "title": "...", "rows": [{{"label": "...", "value": "65M"}}]}} or
  {{"type": "versus", "title": "...", "a": "...", "b": "...", "sep": "or" when the viewer chooses, "vs" when two sides face each other}}
- "captions": "low" when the line's shots are a big full-screen face (the words normally sit on the chin), else "normal".
- "label": a new 2-4 word section label in CAPS, or "" to keep it.
- "cut": true removes a line that has no fitting picture, repeats another line or says nothing (never the first or last).
Return JSON only: {{"beats": [{{"i": 1, "match": 1-10, "narration": "", "card": "keep", "captions": "normal", "label": "", "cut": false,
"shots": [{{"v": 1, "t": 123.0, "to": 125.5, "x": 0.5, "cam": [0.7, 0.05, 0.28, 0.35], "face": false, "shows": "max 8 words"}}]}}],
"cover": {{"v": 1, "t": 123.0, "x": 0.5}}, "missing": [{{"i": 4, "v": 1, "what": "the exact moment to look for", "query": "", "must": ""}}]}}
"match" = how well your shots show the words, honestly."""

FETCH = ('list the moment in "missing" (max 3, only things the source video very probably shows, "v" = the video to look '
         'in) and give the closest shots for now; leave the narration as it is. When it is another game, person or video than '
         'the ones we have, add "query" (4-6 words that find it on YouTube) and "must" (one lower-case word its title '
         'contains): it is downloaded for you.')
NO_FETCH = ('rewrite the line so that it says what the frames do show (missing stays []). Never leave a line that '
            'talks about something the viewer cannot see.')


# ---------------------------------------------------------------------------------------------- the pictures we have
def sections(item: dict) -> list[dict]:
    """[{start, end, file, offset}] - where this video can be shown. offset = video time of the file's first frame."""
    out = [{"start": float(s["start"]), "end": float(s["end"]), "file": s["file"], "offset": float(s["start"])}
           for s in item.get("lowres_sections") or [] if s.get("file") and Path(s["file"]).exists()]
    whole = next((item[k] for k in ("proxy", "hd") if item.get(k) and Path(item[k]).exists()), None)
    if not out and whole:                      # a whole preview copy: only around the logged scenes
        for sc in item.get("scenes") or []:
            if not sc.get("junk"):
                out.append({"start": float(sc["start"]), "end": float(sc["end"]), "file": whole, "offset": 0.0})
    return sorted(out, key=lambda s: s["start"])


def frame_sheets(items: list[dict], limit: int = 144) -> list[bytes]:
    from PIL import Image, ImageDraw, ImageFont

    from ..llm import _frame
    try:
        font = ImageFont.load_default(size=24)
    except Exception:  # noqa: BLE001  (old Pillow)
        font = None
    secs = [(v, s) for v, it in enumerate(items, 1) for s in sections(it)]
    total = sum(s["end"] - s["start"] for _, s in secs)
    if not total:
        return []
    step = max(1.5, total / limit)
    tiles = []
    for v, s in secs:
        for k in range(max(1, int((s["end"] - s["start"]) / step))):
            t = s["start"] + (k + 0.5) * step
            f = _frame(Path(s["file"]), t - s["offset"])
            if not f:
                continue
            im = f if isinstance(f, Image.Image) else Image.open(io.BytesIO(f))
            im = im.convert("RGB").resize((426, 240))
            d = ImageDraw.Draw(im)
            lab = f"v{v} {t:.1f}s"
            d.rectangle((0, 0, 14 * len(lab), 32), fill=(0, 0, 0))
            d.text((5, 2), lab, fill=(255, 255, 0), font=font)
            tiles.append(im)
    sheets = []
    for i in range(0, len(tiles), 12):
        sh = Image.new("RGB", (3 * 426, 4 * 240))
        for j, im in enumerate(tiles[i:i + 12]):
            sh.paste(im, ((j % 3) * 426, (j // 3) * 240))
        b = io.BytesIO()
        sh.save(b, "JPEG", quality=84)
        sheets.append(b.getvalue())
    return sheets


def _cam(b) -> list[float] | None:
    """A believable webcam box (or None = there is none in this shot)."""
    try:
        x, y, w, h = (float(v) for v in b)
    except (TypeError, ValueError):
        return None
    x, y = max(0.0, x), max(0.0, y)
    w, h = min(w, 1 - x), min(h, 1 - y)
    return [round(v, 3) for v in (x, y, w, h)] if 0.08 <= w <= 0.6 and 0.1 <= h <= 0.8 else None


def valid_shot(items: list[dict], s: dict) -> dict | None:
    """A shot must lie inside a clip we really have; anything else would show a random picture or nothing."""
    try:
        v, t, to = int(str(s["v"]).lstrip("v")), float(s["t"]), float(s.get("to") or float(s["t"]) + 2.5)
        x = min(1.0, max(0.0, float(s.get("x") if s.get("x") is not None else 0.5)))
    except (KeyError, TypeError, ValueError):
        return None
    if not 1 <= v <= len(items):
        return None
    for c in sections(items[v - 1]):
        if c["start"] - 1.0 <= t < c["end"] - 0.6:
            t = max(t, c["start"])
            to = min(max(to, t + 1.2), c["end"], t + 12)
            out = {"v": v, "t": round(t, 2), "to": round(to, 2), "x": round(x, 2), "shows": str(s.get("shows") or "")[:80]}
            if "cam" in s:
                out["cam"] = _cam(s["cam"])
            if s.get("face") is True and not out.get("cam"):
                out["face"] = True
            return out
    return None


# ---------------------------------------------------------------------------------------------- choosing
def _body(b: dict) -> str:
    t = (b.get("cta_tail") or [""])[0]
    return b["narration"][: -len(t)].strip() if t and b["narration"].endswith(t) else b["narration"]


def _ask(script: dict, items: list[dict], facts: dict, cfg: dict, problems: str, can_fetch: bool) -> dict | None:
    from .. import llm
    from .writer import WPS
    n = cfg.get("news", {})
    sheets = frame_sheets(items, int(n.get("storyboard_frames", 144)))
    if not sheets:
        return None
    wps = WPS * float(n.get("short_speech_speed", n.get("speech_speed", 1.0)))
    lines = "\n".join(f"{i}. [{b.get('role') or '-'}] ~{len(b['narration'].split()) / wps:.0f}s | {_body(b)}"
                      + (" (+ our fixed subscribe line)" if b.get("cta_tail") else "")
                      + f" | card: {(b.get('data_card') or {}).get('title') or '-'}" for i, b in enumerate(script["beats"], 1))
    r, _ = llm.ask_json(cfg, BOARD.format(title=script.get("title", ""), lines=lines, problems=problems,
                                          facts="; ".join(str(x) for x in (facts.get("confirmed") or [])[:16])[:3500] or "(none)",
                                          no_frame=FETCH if can_fetch else NO_FETCH),
                        task=str(n.get("storyboard_task", "script")), images=sheets, key="beats", max_tokens=7000,
                        step="storyboard")
    return r


def _card_ok(card: dict, facts: dict) -> bool:
    """A new card may only show numbers that are in the facts."""
    import re
    typ, rows = str(card.get("type") or "").lower(), card.get("rows") or []
    if typ == "versus":
        return bool(card.get("a") and card.get("b"))
    if typ not in ("meter", "scoreboard") or not 1 <= len(rows) <= 5 or not all(isinstance(x, dict) and x.get("label") for x in rows):
        return False
    from .hooklab import _numbers_ok
    known = " ".join(str(x) for x in facts.get("confirmed") or [])
    digits = set(re.findall(r"\d+", known))

    def ok(x):                                             # "25.7 crore", "25.7" under "VIEWS (CRORE)" and "257M" are the same
        v = str(x.get("value") if x.get("value") is not None else "")
        if not re.search(r"\d", v):
            return False
        unit = re.search(r"\b(crore|lakh|million|cr)\b", f"{card.get('title', '')} {x['label']}", re.I)
        return all(n in digits for n in re.findall(r"\d+", v)) or _numbers_ok(v, known) or \
            bool(unit and _numbers_ok(f"{v} {unit[1]}", known))
    return all(ok(x) for x in rows)


def _apply(script: dict, items: list[dict], r: dict, cfg: dict, facts: dict | None = None) -> int:
    """Put the chosen shots / new lines into the script. Returns how many lines got new words."""
    from .writer import _sign_off
    changed, all_shots, cuts, facts = 0, [], [], facts or {}
    beats = script["beats"]
    for f in r.get("beats") or []:
        try:
            b = beats[int(f["i"]) - 1] if int(f["i"]) >= 1 else None
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if b is None:
            continue
        shots = [s for s in (valid_shot(items, s) for s in f.get("shots") or [] if isinstance(s, dict)) if s]
        if shots:
            b["shots"] = shots
            all_shots += shots
        b["match"] = f.get("match")
        card = f.get("card")
        if isinstance(card, dict):
            if _card_ok(card, facts):
                b["data_card"] = card
        elif str(card or "").lower() == "drop":
            b["data_card"] = None
        if f.get("captions") in ("low", "normal"):
            b["captions"] = f["captions"]
        lab = " ".join(str(f.get("label") or "").split()).upper()
        if 2 < len(lab) <= 28 and not str(b.get("label") or "").startswith("+ SUBSCRIBE"):
            b["label"] = lab
        if f.get("cut") is True:
            cuts.append(b)
        new = " ".join(str(f.get("narration") or "").split())
        if len(new) > 8 and new != _body(b):
            from .hooklab import indian
            b["narration"], b["speak"] = indian(new), ""          # the finishing step writes the Hindi voice text again
            b.pop("cta_tail", None)
            b["emph"] = [w for w in b.get("emph") or [] if str(w).lower() in new.lower()]
            changed += 1
    for b in cuts[:1]:                                        # keep hook + ending, and a Short of at least ~20 s
        words = sum(len(x["narration"].split()) for x in beats if x is not b)
        if b is not beats[0] and b is not beats[-1] and len(beats) > 4 and words >= 55:
            beats.remove(b)
            log(f"   cut a line that could not be shown: {b['narration'][:60]}")
            changed += 1
    for b in beats:                                       # never fall back to an unseen scene
        if not b.get("shots") and all_shots:
            b["shots"] = all_shots[:3]
    c = valid_shot(items, r["cover"]) if isinstance(r.get("cover"), dict) else None
    if c or (beats and beats[0].get("shots")):
        script["cover_shot"] = c or beats[0]["shots"][0]
    if changed:
        _sign_off(beats, (cfg.get("news", {}).get("cta") or {}))
    script["storyboard"] = True
    return changed


def _fetch_missing(missing: list, items: list[dict], cfg: dict, work: Path) -> int:
    """Go back to the source videos for the moments the script talks about but no clip shows."""
    from .. import llm
    from .scout import locate_story, mine_video
    got = 0
    for m in [m for m in missing if isinstance(m, dict) and m.get("what")][:3]:
        try:
            first = int(str(m.get("v") or 1).lstrip("v")) - 1
        except ValueError:
            first = 0
        if str(m.get("query") or "").strip():              # another game / person / video: find a new one
            from .casting import _find, _get
            need = {"thing": str(m["what"]), "query": m["query"], "query2": "", "must": m.get("must") or "", "owner": ""}
            try:
                v = _find(need, {it["id"] for it in items})
                new = _get(need, v, cfg, work / "moments") if v else None
            except llm.CreditsExhausted:
                raise
            except Exception as e:  # noqa: BLE001
                new = None
                warn(f"      '{str(m['query'])[:40]}': no clip ({str(e)[:60]})")
            if new:
                items.append(new)                          # at the end: the old scene numbers stay valid
                log(f"      new footage: {new['title'][:60]}")
                got += 1
                continue
        order = sorted(range(len(items)), key=lambda k: k != first)[:2]
        for k in order:
            it = items[k]
            if not it.get("url"):
                continue
            try:
                r = locate_story(cfg, it["url"], it.get("title", ""), f"{m['what']} (the moment it is SEEN on screen)")
                win = [[max(0.0, w["start"]), min(w["end"], w["start"] + 30)] for w in r.get("moments") or []
                       if all(w["start"] > s["end"] or w["end"] < s["start"] for s in sections(it))][:1]
                new = mine_video(cfg, {"url": it["url"]}, work / "moments", 1, windows=win) if win else []
            except llm.CreditsExhausted:
                raise
            except Exception as e:  # noqa: BLE001
                warn(f"      looking for '{str(m['what'])[:40]}' failed ({str(e)[:60]})")
                continue
            if new:
                it.setdefault("lowres_sections", []).extend(
                    {"start": x["start"], "end": x["end"], "file": x.get("clip", "")} for x in new)
                it.setdefault("scenes", []).extend(sc for x in new for sc in x["scenes"])
                log(f"      fetched a missing moment: {str(m['what'])[:60]}")
                got += 1
                break
    return got


def _locked(r: dict, on: bool) -> dict:
    for f in (r.get("beats") or []) if on else []:
        if isinstance(f, dict):
            f["narration"], f["cut"] = "", False
    return r


def build(script: dict, items: list[dict], facts: dict, cfg: dict, problems: str = "", fetch: bool = True,
          lock_words: bool = False) -> bool:
    """Choose every shot by looking at the frames (problems = what a review found). Changes script + items in place."""
    from .. import llm
    from .writer import finish_script, stable_refs
    try:
        if lock_words:                             # the voice is recorded: only pictures, cards and positions may change
            problems += "\nTHE VOICE IS FINAL: narration must stay \"\" and cut false in every line.\n"
        r = _ask(script, items, facts, cfg, problems, fetch)
        if not r or not r.get("beats"):
            return False
        if fetch and r.get("missing"):
            # new scenes shift the "v1#5" numbers: translate the script's refs (see v18.2)
            legacy = script.get("ref_scheme") != "stable"
            old = {} if legacy else stable_refs(items)
            if _fetch_missing(r["missing"], items, cfg, Path(cfg["work_dir"])) and not legacy:
                stable_refs(items)
                new = {ref: sc["_ref"] for ref, (_v, sc) in old.items()}
                for b in script["beats"]:
                    b["scene"] = new.get(str(b.get("scene")), b.get("scene"))
                    b["scenes"] = [new.get(str(x), x) for x in b.get("scenes") or []]
                script["cover_scene"] = new.get(str(script.get("cover_scene")), script.get("cover_scene"))
                facts.get("footage_check", {}).pop("key_refs", None)
            r = _ask(script, items, facts, cfg, problems, False) or r
        n = _apply(script, items, _locked(r, lock_words), cfg, facts)
        from .casting import blank_shots, drop_repeats, repeats
        rep = blank_shots(script, items) + repeats(script, items)
        if rep:                                    # checked by code, not by opinion: pictures come back
            log(f"   {len(rep)} repeated or empty picture(s) found - choosing again: {rep[0]}")
            r2 = _ask(script, items, facts, cfg, problems + "\nREPEATS AND EMPTY PICTURES FOUND IN YOUR LAST CHOICE - replace every one with a "
                      "different picture that also fits the words:\n" + "\n".join("- " + x for x in rep) + "\n", False)
            if r2 and r2.get("beats"):
                for f in r2["beats"]:                  # one line cut per round at most (the numbers have shifted)
                    if isinstance(f, dict):
                        f["cut"] = False
                n += _apply(script, items, _locked(r2, lock_words), cfg, facts)
            blank_shots(script, items, drop=True)
            drop_repeats(script, items)
        from .ytfacts import guard
        n += 0 if lock_words else guard(script, facts, cfg)             # a rewritten line may not bring a wrong number back
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   storyboard skipped ({str(e)[:100]})")
        return False
    if n:
        finish_script(script, facts, cfg)
    ms = [float(b["match"]) for b in script["beats"] if str(b.get("match") or "").replace(".", "", 1).isdigit()]
    log(f"   storyboard: {sum(len(b.get('shots') or []) for b in script['beats'])} shots chosen from the real frames, "
        f"{n} line(s) rewritten to fit the pictures" + (f", weakest line {min(ms):.0f}/10" if ms else ""))
    return True


# ---------------------------------------------------------------------------------------------- repairing
KEEP = ("script.json", "footage.json", "thumbnail.jpg", "upload.txt", "REVIEW.txt", "review.json", "timeline.json",
        "captions.ass", "facts.json")


def as_problems(rv: dict) -> str:
    rows = [f"- line {x.get('line')}: {x.get('problem')} (now shows: {x.get('shows')})" for x in rv.get("lines") or []
            if isinstance(x, dict) and x.get("problem")]
    rows += [f"- {f}" for f in (rv.get("fixes") or [])[:12]]
    sc = rv.get("scores") or {}
    return ("\nTHE FINISHED SHORT WAS REVIEWED (" + ", ".join(f"{k} {v}" for k, v in sc.items()) + "). FIX EVERY POINT that "
            "pictures, words or cards can fix, and keep what works:\n" + "\n".join(rows) + "\n") if rows else ""


def _value(rv: dict | None) -> tuple:
    if not rv:
        return (0, 0.0)
    s = [float(v) for v in (rv.get("scores") or {}).values() if str(v).replace(".", "", 1).isdigit()]
    return (1 if rv.get("verdict") == "UPLOAD" else 0, float(rv.get("average") or (sum(s) / len(s) if s else 0)))


def _review(tdir: Path, out: Path, cfg: dict) -> dict | None:
    from .. import llm
    from . import video_review as VR
    try:
        return VR.review(tdir, out, cfg)
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   video review skipped ({str(e)[:100]})")
        return None


def _keep(tdir: Path, out: Path, name: str) -> Path:
    d = ensure_dir(tdir / "_versions" / name)
    for f in [out] + [tdir / x for x in KEEP]:
        if f.exists():
            shutil.copy2(f, d / f.name)
    return d


def draft_rounds(tdir: Path, cfg: dict, facts: dict) -> str:
    """Draft -> review -> repair -> draft again until only 1-2 minor points are left. Drafts are made from the small preview
    clips without a voice, so a round costs a minute or two - not a 4K download, a 4K render and a voice recording.
    Every round starts from the BEST version so far; a round that made it worse is thrown away and the next one is told
    what did not work. Stops at news: review_fix_rounds, or when 2 rounds in a row bring nothing. Returns "5.4 -> 7.9"."""
    from .. import llm
    from .editor import produce_news
    rounds = int(cfg.get("news", {}).get("review_fix_rounds", 5))
    cfg = {**cfg, "_draft": True}
    versions, k, stall, failed = [], 0, 0, ""
    (tdir / "review.json").unlink(missing_ok=True)          # an older review is not "the last round"
    while True:
        try:
            out = produce_news(tdir, cfg, None)
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   draft {k + 1} could not be made ({str(e)[:100]})")
            break
        rv = _review(tdir, out, cfg)
        d = _keep(tdir, out, f"v{k + 1}")
        before = max((v[0] for v in versions), default=None)
        versions.append((_value(rv), d, rv))
        if not rv or rv.get("verdict") == "UPLOAD" or k >= rounds or not read_json(tdir / "script.json").get("storyboard"):
            break
        if before is not None:
            better = versions[-1][0] > (before[0], before[1] + 0.05)
            stall = 0 if better else stall + 1
            failed = "" if better else "\nTHE LAST REPAIR DID NOT HELP (it was thrown away). It ended with: " + "; ".join(
                str(f) for f in (rv.get("fixes") or [])[:5]) + "\nDo something bigger now: other videos (\"missing\" with a query), "\
                "a different way to say the weak lines, or cut them.\n"
            if stall >= 2:
                log("   two repairs in a row brought nothing - stopping here")
                break
        best = max(range(len(versions)), key=lambda i: (versions[i][0], i))
        now = read_json(tdir / "footage.json")
        _restore(tdir, versions[best][1])
        _keep_new_footage(tdir, now)
        rb = versions[best][2]
        k += 1
        log(f"   best so far {versions[best][0][1]:.1f}/10, {rb.get('major', '?')} major + {rb.get('minor', '?')} minor point(s) left - "
            f"repairing (round {k} of at most {rounds})...")
        script, items = read_json(tdir / "script.json"), read_json(tdir / "footage.json")
        if not build(script, items, facts, cfg, as_problems(rb) + failed, fetch=True):
            break
        write_json(tdir / "script.json", script)
        write_json(tdir / "footage.json", items)
        write_json(tdir / "facts.json", facts)
    if versions:
        _restore(tdir, versions[max(range(len(versions)), key=lambda i: (versions[i][0], i))][1])
    for old in tdir.glob("*.mp4"):
        old.unlink(missing_ok=True)
    return " -> ".join(f"{v[0][1]:.1f}" for v in versions if v[2])


def _keep_new_footage(tdir: Path, now: list[dict]) -> None:
    """A round that is thrown away keeps the clips it found (they were downloaded again and again before). New videos are at
    the END of the list, so the video numbers of the better version stay right."""
    old = read_json(tdir / "footage.json")
    if [i["id"] for i in now[: len(old)]] != [i["id"] for i in old]:
        return
    for a, b in zip(old, now):
        have = {round(float(s["start"]), 1) for s in a.get("lowres_sections") or []}
        a.setdefault("lowres_sections", []).extend(s for s in b.get("lowres_sections") or [] if round(float(s["start"]), 1) not in have)
    write_json(tdir / "footage.json", old + now[len(old):])


def _restore(tdir: Path, d: Path) -> None:
    for x in ("script.json", "footage.json", "review.json", "facts.json"):
        if (d / x).exists():
            shutil.copy2(d / x, tdir / x)


def produce_checked(tdir: Path, cfg: dict, engine: str | None, facts: dict) -> Path:
    """Repair on drafts, then ONE real video: 4K sources and the channel voice, each fetched / recorded once. If the final
    review still finds something a viewer would notice, the pictures (never the words) are repaired once more.
    When the voice is at its daily limit VoiceLimit goes up: the drafts are done, the next run only makes the final."""
    from .editor import produce_news
    script = read_json(tdir / "script.json")
    if not script.get("draft_ok"):
        hist = draft_rounds(tdir, cfg, facts)
        script = read_json(tdir / "script.json")
        script["draft_ok"], script["draft_history"] = True, hist
        write_json(tdir / "script.json", script)
        log(f"   drafts: {hist or 'none'} - now the real video: 4K pictures and the channel voice, once")
    finals: list = []
    for k in range(2):
        try:
            out = produce_news(tdir, cfg, engine)
        except Exception as e:  # noqa: BLE001
            if not finals:
                raise
            warn(f"   the repaired version could not be made ({str(e)[:100]}) - keeping the first one")
            break
        rv = _review(tdir, out, cfg)
        finals.append((_value(rv), _keep(tdir, out, f"final{k + 1}"), out.name, rv))
        if k or not rv or rv.get("verdict") == "UPLOAD" or finals[-1][0][1] >= 7 or not rv.get("major") or not script.get("storyboard"):
            break
        log(f"   {rv['major']} major point(s) left in the final - repairing its pictures once (same voice)...")
        script, items = read_json(tdir / "script.json"), read_json(tdir / "footage.json")
        if not build(script, items, facts, cfg, as_problems(rv), fetch=True, lock_words=True):
            break
        write_json(tdir / "script.json", script)
        write_json(tdir / "footage.json", items)
    best = max(range(len(finals)), key=lambda i: (finals[i][0], i))
    d, name = finals[best][1], finals[best][2]
    for old in tdir.glob("*.mp4"):
        old.unlink(missing_ok=True)
    for f in d.iterdir():
        shutil.copy2(f, tdir / f.name)
    hist = " | final ".join(x for x in (script.get("draft_history") or "", " -> ".join(f"{v[0][1]:.1f}" for v in finals if v[3])) if x)
    if hist:
        note = f"AUTO-REPAIR: {hist} /10" + ("" if finals[best][0][0] else "  (still not a pass - read the fixes below)")
        log("   " + note)
        for x in ("REVIEW.txt", "upload.txt"):
            p = tdir / x
            if p.exists():
                p.write_text(note + "\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    shutil.rmtree(tdir / "_versions", ignore_errors=True)
    return tdir / name


def enabled(cfg: dict) -> bool:
    """auto = on the Claude plan (no API credits). true = also with the paid API (~5-10 cents per look)."""
    from .. import llm
    v = str(cfg.get("news", {}).get("storyboard", "auto")).lower()
    return v in ("true", "on", "yes", "1") or (v == "auto" and llm.uses_plan(cfg))


def plan_from_shots(b: dict, j: int, s0: float, e0: float, items: list[dict], max_shot: float, bi: int) -> list[dict]:
    """The editor's shot list for one line, only from the storyboard's shots (cycling through them if needed)."""
    left = [dict(s, at=s["t"]) for s in b["shots"]]
    cuts, todo, k, idle = [], e0 - s0, 0, 0
    while todo > 0.05 and len(cuts) < 40:
        s = left[k % len(left)]
        k += 1
        take = min(s["to"] - s["at"], max_shot, todo)
        if take < 0.9 and todo >= 0.9:                    # this picture is used up -> the next one of this line
            idle += 1
            if idle >= len(left):                         # all used up: start over (other zoom), never a random scene
                for x in left:
                    x["at"], idle = x["t"], 0
            continue
        idle = 0
        if todo < 0.9 and cuts:                           # a tiny rest belongs to the last picture
            cuts[-1][2] += todo
            break
        if 0 < todo - take < 0.9 and take >= 1.8:
            take = todo - 0.9
        cuts.append([s, s["at"], take])
        s["at"] += take
        todo -= take
    out, pos = [], s0
    for i, (s, at, d) in enumerate(cuts):
        vi = s["v"] - 1
        host = next((c for c in items[vi].get("scenes") or [] if float(c["start"]) <= s["t"] < float(c["end"])), {})
        if "cam" in s:                                    # where the webcam is in this very shot, seen by eye
            host = {**host, "facecam": s["cam"]}
        out.append({"beat": j, "start": pos, "dur": d, "vi": vi, "t_src": at, "raw": False, "first": i == 0, "bigface": bool(s.get("face")),
                    "scene": {**host, "start": s["t"], "end": max(s["to"], at + d), "focus_x": s["x"], "junk": False,
                              "score": host.get("score", 7)},
                    "zoom": (i % 2) if bi % 2 == 0 else (2 if i % 2 == 0 else 1), "fixed": True})
        pos += d
    return out
