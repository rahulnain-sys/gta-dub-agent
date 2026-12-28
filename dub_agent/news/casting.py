"""CASTING: every thing the script names gets its own footage.

25 Dec, the Triggered Insaan Short: the voice said "Granny" and "Minecraft", the picture showed the same night drive
for 20 seconds - clips had been fetched for the PERSON, never for each game he played. Now, after the script and before
the storyboard, every line is read for what it names (a game, a rival, an event, an object); what no clip shows is
searched on YouTube, downloaded and added. So a line about Granny is told over Granny.

`repeats()` is the hard check behind it: the same moment, or a picture that looks the same, may not come back in
another line, and one video may not carry the whole Short.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import log, warn

CAST = """You are the footage producer of a Hindi gaming Short. Read the script line by line: what must the viewer SEE at
that moment? A line that names a game is told over THAT game; a line that names a person shows that person; a line about
a match shows that match; two things compared = both are shown.

STORY: {title}
SCRIPT:
{lines}

CLIPS WE ALREADY HAVE (video: title - what is on screen):
{have}

List only what the script NEEDS and the clips do NOT show - each named game, person, team, event, object once. Order by
importance, max {n}. Also list 1-2 extra looks when most clips look alike (same room, same game, same clothes).
"query": words that find it on YouTube (4-6 words; for a game he played: his name + the game). "query2": a broader
second try (for a game: the game + gameplay). "must": ONE lower-case word that must be in the video's title. "owner":
the channel it should come from, or "".
Return JSON only: {{"needs": [{{"lines": [3], "thing": "Live Insaan playing Granny", "query": "live insaan granny",
"query2": "granny horror game gameplay", "must": "granny", "owner": "Live Insaan"}}]}}"""


def _have(items: list[dict]) -> str:
    out = []
    for v, it in enumerate(items, 1):
        what = "; ".join(str(s.get("what") or "")[:70] for s in (it.get("scenes") or [])[:6] if not s.get("junk"))
        out.append(f"v{v}: \"{str(it.get('title', ''))[:80]}\" by {it.get('channel', '')} - {what[:360]}")
    return "\n".join(out) or "(nothing)"


def _find(need: dict, used: set) -> dict | None:
    """The best video for one need: the owner's own upload first, then the most watched one that is really about it."""
    from .creators import _usable
    from .secrets import SP_ANY, _search, is_original
    must = re.sub(r"[^a-z0-9\u0900-\u097f ]", "", str(need.get("must") or "").lower()).strip()
    own = re.sub(r"[^a-z0-9]", "", str(need.get("owner") or "").lower())
    for q in (need.get("query"), need.get("query2")):
        if not q:
            continue
        c = [v for v in _search([(str(q), SP_ANY)], 14) if _usable(v) and is_original(v) and v["id"] not in used
             and (not must or must in v["title"].lower())]
        if c:
            return min(c, key=lambda v: (bool(own) and own not in re.sub(r"[^a-z0-9]", "", v["channel"].lower()),
                                         bool(re.search(r"react|trailer|lyrics|song", v["title"], re.I)), -v["views"]))
    return None


def _get(need: dict, v: dict, cfg: dict, media: Path) -> dict | None:
    from .scout import locate_story, mine_video
    x = {"url": v["url"], "title": v["title"], "views": v["views"], "hours": v.get("hours") or 0}
    win = []
    try:
        r = locate_story(cfg, v["url"], v["title"], f"{need['thing']} - the clearest, most exciting moment where it is SEEN")
        win = [[m["start"], min(m["end"], m["start"] + 24)] for m in r.get("moments") or []][:1]
    except Exception as e:  # noqa: BLE001
        from ..llm import CreditsExhausted
        from .scout import VideoBlocked
        if isinstance(e, (CreditsExhausted, VideoBlocked)):
            raise
    if not win:
        a = max(20.0, v["duration"] * 0.35)              # no captions: the middle of the video, never intro / outro
        win = [[a, min(v["duration"] - 5, a + 22)]]
    moms = mine_video(cfg, x, media, 1, windows=win)
    if not moms:
        return None
    m = moms[0]
    return {"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"], "duration": m["duration"],
            "scenes": m["scenes"], "prescanned": True, "cast_for": need["thing"],
            "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]}


def cast(script: dict, items: list[dict], cfg: dict, media: Path) -> int:
    """Add footage for everything the script names and no clip shows. New videos go to the END of the list, so the
    scene numbers the script already uses stay valid. Returns how many were added."""
    from .. import llm
    n = int(cfg.get("news", {}).get("cast_max", 7))
    if n <= 0:
        return 0
    lines = "\n".join(f"{i}. {b['narration']}" for i, b in enumerate(script["beats"], 1))
    try:
        r, _ = llm.ask_json(cfg, CAST.format(title=script.get("title", ""), lines=lines, have=_have(items), n=n),
                            task="write", key="needs", max_tokens=2500, step="casting")
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   casting skipped ({str(e)[:80]})")
        return 0
    needs = [x for x in r.get("needs") or [] if isinstance(x, dict) and x.get("thing") and x.get("query")][:n]
    if not needs:
        log("   casting: the clips already show everything the script names")
        return 0
    used, picks = {it["id"] for it in items}, []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for need, v in zip(needs, ex.map(lambda x: _find(x, set(used)), needs)):
            if v and v["id"] not in used:
                used.add(v["id"])
                picks.append((need, v))
            else:
                log(f"      no footage found for: {need['thing'][:60]}")

    def one(p):
        try:
            return _get(p[0], p[1], cfg, media)
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"      {p[0]['thing'][:45]}: no clip ({str(e)[:60]})")
            return None
    with ThreadPoolExecutor(max_workers=2) as ex:
        got = [g for g in ex.map(one, picks) if g]
    items += got
    if got:
        log("   casting: added footage for " + "; ".join(g["cast_for"][:40] for g in got))
    return len(got)


# ------------------------------------------------------------------------------------------------ no repeats
def _look(items: list[dict], s: dict):
    """The picture in the middle of a shot as a small normalised brightness map (compare with a dot product)."""
    import numpy as np

    from .fx import _gray
    from .storyboard import sections
    t = (s["t"] + s["to"]) / 2
    for c in sections(items[s["v"] - 1]):
        if c["start"] <= t <= c["end"]:
            g = _gray(c["file"], max(0.0, t - c["offset"]))
            if g is None:
                return None
            g = np.log1p(g[:80, :160].reshape(10, 8, 20, 8).mean(axis=(1, 3)).ravel())
            g = g - g.mean()
            return g / (float(np.linalg.norm(g)) + 1e-6)
    return None


ALIKE = 0.87        # measured on the Triggered Insaan Short: same scene 0.87-0.99, different scenes up to 0.86


def repeats(script: dict, items: list[dict], look: bool = True) -> list[str]:
    """What a viewer would notice: the same moment twice, the same-looking picture in two lines, one video everywhere.
    The last line (question + subscribe) may return to the best picture."""
    out, seen, per, total = [], [], {}, 0.0
    beats = script["beats"]
    for i, b in enumerate(beats, 1):
        last = i == len(beats)
        for s in b.get("shots") or []:
            d = s["to"] - s["t"]
            per[s["v"]] = per.get(s["v"], 0.0) + d
            total += d
            h = _look(items, s) if look else None
            for (j, o, oh) in seen:
                if j == i or last:
                    continue
                same = o["v"] == s["v"] and min(o["to"], s["to"]) - max(o["t"], s["t"]) > 0.5
                alike = h is not None and oh is not None and float(h @ oh) >= ALIKE
                if same or alike:
                    out.append(f"line {i} shows the {'same moment' if same else 'same-looking picture'} as line {j} "
                               f"(v{s['v']} {s['t']:.0f}s)")
                    break
            seen.append((i, s, h))
    if len(items) >= 3 and total:
        v, d = max(per.items(), key=lambda kv: kv[1])
        if d / total > 0.5:
            out.append(f"v{v} is on screen {100 * d / total:.0f}% of the time - use the other videos more")
    return out[:10]


def blank_shots(script: dict, items: list[dict], drop: bool = False) -> list[str]:
    """Pictures nobody wants to look at: almost black, almost white, one flat colour (also when only the game half is).
    A shot that is good for at least 1.2 s is cut down to that part; the rest is reported (drop=True: removed when the
    line has another picture)."""
    import numpy as np

    from .fx import _gray
    from .storyboard import sections

    def good(s, t):
        it = items[s["v"] - 1]
        for c in sections(it):
            if c["start"] <= t <= c["end"]:
                g = _gray(c["file"], max(0.0, t - c["offset"]))
                if g is None:
                    return True
                host = next((x for x in it.get("scenes") or [] if float(x["start"]) <= t < float(x["end"])), {})
                g = np.array(g)
                cam = host.get("facecam")
                if cam and float(cam[2]) * float(cam[3]) < 0.4:          # judge the game without the bright webcam
                    x, y, w, h = (float(v) for v in cam)
                    m = np.ones(g.shape, bool)
                    m[int(y * 90):int((y + h) * 90) + 1, int(x * 160):int((x + w) * 160) + 1] = False
                    g = g[m]
                return 12 < float(g.mean()) < 232 and float(g.std()) > 7
        return True
    todo = [(i, s) for i, b in enumerate(script["beats"], 1) for s in b.get("shots") or []]

    def check(x):
        i, s = x
        ts = list(np.arange(s["t"] + 0.1, s["to"], 0.5)) or [s["t"]]
        ok = [good(s, t) for t in ts]
        if all(ok):
            return None
        best, run = (0, 0), 0
        for k, o in enumerate(ok + [False]):
            if o:
                run += 1
            else:
                best, run = max(best, (run, k - run)), 0
        if not best[0]:
            return i, s
        a, b = ts[best[1]] - 0.1, ts[best[1]] - 0.1 + best[0] * 0.5
        if min(b, s["to"]) - a >= 1.2:
            s["t"], s["to"] = round(float(a), 2), round(float(min(b, s["to"])), 2)
            return None
        return i, s
    with ThreadPoolExecutor(max_workers=6) as ex:
        bad = [x for x in ex.map(check, todo) if x]
    if drop:
        for i, s in bad:
            sh = script["beats"][i - 1]["shots"]
            if len(sh) > 1 and s in sh:
                sh.remove(s)
    return [f"line {i}: v{s['v']} at {s['t']:.0f}s is an almost empty picture (black, white or one colour)" for i, s in bad]


def drop_repeats(script: dict, items: list[dict] | None = None) -> int:
    """Last resort after the re-ask: a line that has other shots loses the repeated moment."""
    seen, n = [], 0
    for i, b in enumerate(script["beats"], 1):
        if i == len(script["beats"]):
            break
        keep = []
        for s in b.get("shots") or []:
            h = _look(items, s) if items else None
            dup = any(o["v"] == s["v"] and min(o["to"], s["to"]) - max(o["t"], s["t"]) > 0.5
                      or (h is not None and oh is not None and float(h @ oh) >= ALIKE) for o, oh in seen)
            if not dup:
                keep.append((s, h))
        if keep and len(keep) < len(b.get("shots") or []):
            n += len(b["shots"]) - len(keep)
            b["shots"] = [s for s, _h in keep]
        seen += keep or [(s, None) for s in b.get("shots") or []]
    return n
