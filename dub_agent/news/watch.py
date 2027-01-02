"""WATCH FIRST: what really HAPPENS in the creators' newest videos - before the meeting decides anything.

Until v31 the meeting only saw titles ("I EXPLORED VICE CITY"), so ideas about videos were vague, the jury gave them a 6, and
what survived every check were tables: "X has more subs, Y has more views". The Shorts that break out are events: "Techno
Gamerz Stole a Car in GTA 6, Then Registered It in His Name" (314K), "Went for Breakfast. It Was a Robbery" (107K).

For ~14 videos: YouTube's own captions + the most replayed seconds (free, no download) -> Claude finds the events in them,
with the exact seconds. The Short is then cut from exactly those seconds.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, timed, warn, write_json

EVENTS = """You find stories for the biggest Hindi gaming Shorts channel. Below is the auto-transcript of ONE video by {channel}:
"{title}" ({mins} min). It is machine-made: names and English game words come out wrong or in Devanagari; read for meaning.
MOST REPLAYED seconds (where viewers went back): {heat}
CHAPTERS: {chapters}

Find up to {n} EVENTS a 17-year-old would retell to a friend in one breath: he does something concrete -> something nobody expected
happens -> how it ends. Shapes that got 100K-600K views (made for other videos, copy the shape, not the content):
 "Techno Gamerz Stole a Car in GTA 6, Then Registered It in His Name" | "Techno Gamerz Went for Breakfast in GTA 6. It Was a
 Robbery" | "Jonathan Spent 2 Lakh UC. The Golden X-Suit Was Still Locked" | "GamerFleet Followed His Village Leader. He Was the
 Hackers' Spy" | "CarryMinati Won at Chess by Accident. Then He Asked to Undo It" | "CarryMinati Met a Red Hulk in GTA 6. It Did Not Go Well" | "Destro Turned Off Jonathan's Kill Message"
Good: a plan that backfires, a strange find, a mistake with a price, a trick that works, a joke that becomes real, a rage or
panic with a reason, a teammate's betrayal, a last-second win.
Not an event: "he explores", "he buys things", "he talks to viewers", an intro, a sponsor, giveaways, a summary of the video.
FIRST look for the scene the video is named after: it is usually the strongest, and the twist is inside it (how it went wrong, what
it cost, who was watching). Then the surprises the title does not mention.
Only what the transcript really carries. If you are guessing, leave it out; an empty list is a good answer.

For each: "did", "turn", "end" (one short sentence each); "windows": 1-3 pieces [start, end] in seconds, 15-45 s each, in story order,
together setup + turn + end; "title": English, 40-80 characters, name first, the event with its twist, no "exposed", nothing the
transcript does not carry; "strong": 1-10, honest (most are a 4 to 6); "sure": true only when the words clearly say it.
Return JSON only: {{"events": [{{"did": "...", "turn": "...", "end": "...", "windows": [[120, 150], [310, 345]], "title": "...",
"strong": 6, "sure": true}}]}}

TRANSCRIPT ([mm:ss] lines):
{tx}"""


def read_video(url: str, budget: int = 42000) -> dict | None:
    """{title, channel, duration, heat, chapters, tx} from YouTube's own captions, or None when there are none."""
    import yt_dlp

    from ..discover import cookie_opts
    from .scout import _captions, _peaks
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "ignore_no_formats_error": True,
                           **cookie_opts()}) as y:
        info = y.extract_info(url, download=False)
        lines = _captions(info, y)
        for k in range(2):                                 # YouTube refuses caption files for a moment when many are read
            if lines or not (info.get("automatic_captions") or info.get("subtitles")):
                break
            time.sleep(4 + 6 * k)
            lines = _captions(info, y)
    if not lines or info.get("live_status") in ("is_live", "is_upcoming"):
        return None
    chunks, cur, t0 = [], [], None
    for t, txt in lines:
        t0 = t if t0 is None else t0
        cur.append(txt)
        if t - t0 >= 15:
            chunks.append((t0, " ".join(cur)[:240]))
            cur, t0 = [], None
    if cur:
        chunks.append((t0 or 0.0, " ".join(cur)[:240]))
    dur = float(info.get("duration") or 0)
    heat = [(a, b) for a, b, _v in _peaks(info.get("heatmap") or [], dur, 5)]
    total = sum(len(c[1]) + 9 for c in chunks)
    if total > budget:                                      # a long stream: everything around the replayed parts, the rest thinned
        near = [c for c in chunks if any(a - 90 <= c[0] <= b + 90 for a, b in heat)]
        rest = [c for c in chunks if c not in near]
        room = max(5000, budget - sum(len(c[1]) + 9 for c in near))
        step = max(1, round(sum(len(c[1]) + 9 for c in rest) / room + 0.49))
        chunks = sorted(near + rest[::step])
    return {"title": info.get("title") or "", "channel": info.get("channel") or "", "duration": dur, "heat": heat,
            "chapters": "; ".join(f"{int(c.get('start_time') or 0)}s {c.get('title', '')}" for c in (info.get("chapters") or [])[:25]) or "none",
            "tx": "\n".join(f"[{int(t) // 60:02d}:{int(t) % 60:02d}] {c}" for t, c in chunks)[:budget]}


def _events(cfg: dict, v: dict) -> list[dict]:
    from .. import llm
    from .scout import _BLOCK_WORDS
    memo = ensure_dir(Path(cfg["work_dir"]) / "memory" / "events") / f"{re.sub(r'[^A-Za-z0-9_-]', '', str(v['id']))}.json"
    if memo.exists():                                       # a video does not change: read it once
        try:
            v["_read"] = True
            return read_json(memo)
        except Exception:  # noqa: BLE001
            pass
    try:
        r = read_video(v["url"])
    except Exception as e:  # noqa: BLE001
        why = "YouTube wants a sign-in (refresh cookies.txt)" if any(w in str(e).lower() for w in _BLOCK_WORDS) else str(e)[:60]
        log(f"      not read: {v['title'][:45]} ({why})")
        return []
    if not r:
        return []
    v["_read"] = True
    d, _ = llm.ask_json(cfg, EVENTS.format(channel=r["channel"], title=r["title"], mins=int(r["duration"] // 60), n=3, tx=r["tx"],
                                           heat=", ".join(f"{a:.0f}-{b:.0f}" for a, b in r["heat"]) or "unknown", chapters=r["chapters"][:1500]),
                        task="write", key="events", max_tokens=2500, step="watching videos")
    out = []
    for e in d.get("events") or []:
        if not isinstance(e, dict) or not e.get("title") or not e.get("turn") or e.get("sure") is False:
            continue
        win = []
        for w in e.get("windows") or []:
            try:
                a, b = float(w[0]), float(w[1])
            except (TypeError, ValueError, IndexError):
                continue
            if 0 <= a < b and a < r["duration"] - 5:
                win.append([a, min(b, a + 50, r["duration"])])
        try:
            strong = float(e.get("strong") or 0)
        except (TypeError, ValueError):
            strong = 0.0
        if win and strong >= 5:
            out.append({"title": " ".join(str(e["title"]).split()), "strong": strong, "windows": win[:3],
                        "event": " -> ".join(" ".join(str(e.get(k) or "").split()) for k in ("did", "turn", "end") if e.get(k))})
    out = sorted(out, key=lambda e: -e["strong"])[:2]
    write_json(memo, out)
    return out


@timed("watching videos for events")
def watch_first(cfg: dict, refs: dict, star: set | None = None) -> list[dict]:
    """Subjects (lane "moment") built on events that really happen in these videos. refs: {ref: video}, best first."""
    from .. import llm
    n = int((cfg.get("daily") or {}).get("watch_first", 14))
    picks = list(refs.items())[:n]
    if not picks:
        return []
    log(f"Watching first: what happens in {len(picks)} new videos of the creators (captions, nothing is downloaded)...")

    def one(rv):
        ref, v = rv
        try:
            return [(ref, v, e) for e in _events(cfg, v)]
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"      {v['title'][:40]}: {str(e)[:70]}")
            return []
    with ThreadPoolExecutor(max_workers=3) as ex:
        found = [x for lst in ex.map(one, picks) for x in lst]
    out = []
    for ref, v, e in found:
        who = str(v.get("who") or v["channel"])
        out.append({"subject": re.sub(r"\s*🎮\s*$", "", e["title"]), "lane": "moment", "topic": "", "names": [who], "refs": [ref],
                    "verify": "", "search": v["title"][:60], "search2": "", "keywords": [who], "why": e["event"][:120],
                    "event": e["event"], "windows": e["windows"], **({"star": who} if star and who in star else {})})
    log(f"   {sum(1 for _r, v in picks if v.pop('_read', False))} of {len(picks)} had captions; {len(out)} event(s) found: " + "; ".join(s["subject"][:60] for s in out[:4]))
    return out
