"""VIEWS AND SUBSCRIBERS COME FROM YOUTUBE ITSELF - never from a wiki, an article or a tracker.

The Live Insaan Short (26 Dec) said his Granny videos have 13 million views, because a wiki page said so. YouTube shows
65 million. Now every creator in a story is measured first: his own channel page (subscribers) and his COMPLETE list of
videos + streams (views), so "his biggest Granny video" really is the biggest. These numbers beat every website, and
at the end code - not opinion - compares every "X million views / subscribers" in the script with them.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from ..utils import ensure_dir, log, read_json, warn, write_json

_UNIT = {"k": 1e3, "thousand": 1e3, "hazaar": 1e3, "hazar": 1e3, "lakh": 1e5, "lakhs": 1e5, "m": 1e6, "mn": 1e6, "million": 1e6,
         "millions": 1e6, "crore": 1e7, "crores": 1e7, "cr": 1e7, "b": 1e9, "billion": 1e9}
_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*\+?\s*(k|thousand|hazaa?r|lakhs?|mn|m|millions?|crores?|cr|b|billion)\b", re.I)
_VIEW = re.compile(r"\bviews?\b|\bview\b|\bsubs?\b|subscriber|\bfollowers?\b|log(on)? ne dekha", re.I)
_SUB = re.compile(r"\bsubs?\b|subscriber", re.I)
_STOP = set("""with from this that have what when where which their there about into over game games gameplay video videos live
part episode channel gaming youtube india indian hindi every only more most first last best then than they your
million views subs subscribers short shorts why how did does built build made make stream streams""".split())


def _list(handle: str, tab: str) -> list[dict]:
    from ..discover import _ydl
    try:
        with _ydl({"extract_flat": "in_playlist", "playlistend": 5000, "sleep_interval_requests": 0}) as y:
            i = y.extract_info(f"https://www.youtube.com/{handle}/{tab}", download=False) or {}
    except Exception:  # noqa: BLE001  (no such tab)
        return []
    return [{"id": e["id"], "title": e.get("title") or "", "views": int(e.get("view_count") or 0), "tab": tab}
            for e in i.get("entries") or [] if e and e.get("id") and e.get("view_count")]


def channel(cfg: dict, name: str, handle: str) -> dict | None:
    """{name, handle, subs, videos: [all, most viewed first]} - read once a day per channel."""
    from .desk import header_subs
    from .ytpage import UA
    p = ensure_dir(Path(cfg["work_dir"]) / "memory" / "channels") / f"{re.sub(r'[^A-Za-z0-9_-]', '', handle)}.json"
    try:
        if p.exists() and time.time() - read_json(p)["t"] < 20 * 3600:
            return read_json(p)
    except Exception:  # noqa: BLE001
        pass
    with ThreadPoolExecutor(max_workers=3) as ex:
        a, b = ex.submit(_list, handle, "videos"), ex.submit(_list, handle, "streams")
        try:
            subs = header_subs(requests.get(f"https://www.youtube.com/{handle}", headers=UA, timeout=20).text)
        except Exception:  # noqa: BLE001
            subs = None
        vids = sorted({v["id"]: v for v in a.result() + b.result()}.values(), key=lambda v: -v["views"])
    if not subs and not vids:
        return None
    r = {"t": time.time(), "name": name, "handle": handle, "subs": subs, "videos": vids}
    write_json(p, r)
    return r


def _names(text: str, cfg: dict) -> dict:
    """Which creators we know a channel of are in this story."""
    from .creators import PEOPLE
    from .desk import CHANNELS
    ch = {**CHANNELS, **(cfg.get("news", {}).get("desk_channels") or {})}
    out = {n: h for n, h in ch.items() if re.search(rf"\b{re.escape(n)}\b", text, re.I)}
    for n, h in ch.items():
        rx = PEOPLE.get(n)
        if n not in out and rx and re.search(rx, text, re.I) and n not in ("IShowSpeed", "S8UL", "GodLike"):
            out[n] = h
    return dict(list(out.items())[:5])


def measure(cfg: dict, text: str) -> dict:
    """{"facts": [sentences], "numbers": [{value, kind, what}], "sources": [...]} for every creator named in `text`."""
    from .desk import human
    names = _names(text, cfg)
    if not names:
        return {"facts": [], "numbers": [], "sources": []}
    with ThreadPoolExecutor(max_workers=3) as ex:
        chans = [c for c in ex.map(lambda kv: channel(cfg, *kv), names.items()) if c]
    words = {w for w in re.findall(r"[a-z][a-z0-9']{3,}", text.lower())} - _STOP - {w for n in names for w in n.lower().split()}
    facts, nums, srcs, day = [], [], [], dt.date.today().strftime("%d %b %Y")
    for c in chans:
        bits = []
        if c["subs"]:
            bits.append(f"{human(c['subs'])} subscribers")
            nums.append({"value": c["subs"], "kind": "subs", "what": f"{c['name']} subscribers"})
        v = c["videos"]
        if v:
            bits.append(f"most viewed video of all: \"{v[0]['title'][:80]}\" ({human(v[0]['views'])} views)")
        nums += [{"value": x["views"], "kind": "views", "what": f"{c['name']}: {x['title'][:60]}", "id": x["id"]} for x in v]
        for w in sorted(words):                        # what the story is about: Granny, Minecraft, BGMI ...
            hit = [x for x in v if re.search(rf"\b{re.escape(w)}", x["title"], re.I)]
            if len(hit) >= 3:
                bits.append(f"\"{w}\" videos and streams: {len(hit)}, the most viewed: "
                            + "; ".join(f"\"{x['title'][:60]}\" ({human(x['views'])})" for x in hit[:3])
                            + f", all together {human(sum(x['views'] for x in hit))} views")
        if bits:
            facts.append(f"MEASURED ON YOUTUBE {day} - {c['name']} ({c['handle']}): " + "; ".join(bits[:7]))
            srcs.append({"title": f"YouTube: {c['name']} (measured {day})", "url": f"https://www.youtube.com/{c['handle']}/videos"})
            nums += [{"value": sum(x["views"] for x in v if re.search(rf"\b{re.escape(w)}", x["title"], re.I)), "kind": "views",
                      "what": f"{c['name']}: all {w} videos"} for w in words
                     if sum(1 for x in v if re.search(rf"\b{re.escape(w)}", x["title"], re.I)) >= 3]
    return {"facts": facts, "numbers": nums, "sources": srcs, "words": sorted(words)}


RECENT = "MEASURED ON YOUTUBE (latest uploads)"          # desk.py: subscribers + typical views, also our own reading


def about_views(text: str) -> bool:
    return bool(_NUM.search(text) and _VIEW.search(text))


def merge(facts: dict, m: dict) -> int:
    """Measured facts first; what a website says about views / subscribers of a channel goes out."""
    if not m["facts"]:
        return 0
    old = list(facts.get("confirmed") or [])
    keep = [x for x in old if str(x).startswith(RECENT)]        # 28 Dec: these were thrown out as "a website's numbers",
    # so "3x the views" had no proof any more and title, hook and script were rewritten without it
    keep += [x for x in old if not str(x).startswith("MEASURED ON YOUTUBE") and not about_views(str(x))]
    n = sum(1 for x in old if about_views(str(x)) and not str(x).startswith("MEASURED ON YOUTUBE"))
    facts["confirmed"] = m["facts"] + keep
    for k in ("claimed", "numbers", "background"):
        facts[k] = [x for x in facts.get(k) or [] if not about_views(str(x))]
    have = {s.get("url") for s in facts.get("sources") or []}
    facts["sources"] = [s for s in m["sources"] if s["url"] not in have] + list(facts.get("sources") or [])
    return n


def claims(text: str) -> list[tuple[str, float, str]]:
    """[(as written, value, "views" | "subs")] - numbers said about views or subscribers."""
    out = []
    for g in _NUM.finditer(text or ""):
        near = text[max(0, g.start() - 45): g.end() + 45]
        if _VIEW.search(near):
            after = text[g.end(): g.end() + 22]
            kind = "subs" if _SUB.search(after) else "views" if re.search(r"\bviews?\b", after, re.I) else \
                "subs" if _SUB.search(near) else "views"
            out.append((g[0].strip(), float(g[1].replace(",", "")) * _UNIT[g[2].lower()], kind))
    return out


def wrong(script: dict, m: dict) -> list[dict]:
    """Every views / subscribers number in the script that YouTube does not show. "65 million" fits 65.4M, "13" does not
    fit 65. A number that belongs to a small video but is told as "the biggest" is wrong too."""
    if not m["numbers"]:
        return []
    top = re.compile(r"sabse (bad|zyada)|biggest|most viewed|top hit|bade hits?|record|highest", re.I)
    rows = [(f"line {i}", b.get("narration") or "", b) for i, b in enumerate(script.get("beats") or [], 1)]
    rows += [(k, str(script.get(k) or ""), None) for k in ("title", "cover_hook", "cover_text", "cover_subject", "description")]
    rows += [(f"card {i}", " ".join(str(v) for v in _flat(b["data_card"])), None)
             for i, b in enumerate(script.get("beats") or [], 1) if isinstance(b.get("data_card"), dict)]
    out = []
    for where, text, _b in rows:
        for said, val, kind in claims(text):
            pool = [x for x in m["numbers"] if x["kind"] == kind]
            if kind == "views" and top.search(text):
                w = [x for x in m.get("words") or [] if re.search(rf"\b{re.escape(x)}", text, re.I)]
                one = [x for x in pool if ": all " not in x["what"]]
                named = [x for x in one if any(re.search(rf"\b{re.escape(k)}", x["what"], re.I) for k in w)] or one
                pool = sorted(named, key=lambda x: -x["value"])[:3] + [x for x in pool if ": all " in x["what"]]
            if pool and not any(0.9 * x["value"] <= val <= 1.02 * x["value"] for x in pool):
                out.append({"where": where, "said": said, "text": text[:200]})
    return out


def _flat(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from _flat(v)
    elif isinstance(o, list):
        for v in o:
            yield from _flat(v)
    elif o is not None:
        yield o


def guard(script: dict, facts: dict, cfg: dict, note: bool = False) -> int:
    """Measure the creators this script names (cached for a day) and correct every number YouTube does not show."""
    from .. import llm
    try:
        text = " ".join([str(script.get("title") or "")] + [b.get("narration") or "" for b in script.get("beats") or []])
        m = measure(cfg, text)
        if not m["facts"]:
            return 0
        merge(facts, m)
        for x in facts.get("confirmed") or []:
            if str(x).startswith(RECENT):
                m["numbers"] += [{"value": float(g[1].replace(",", "")) * _UNIT[g[2].lower()], "what": "latest uploads", "kind":
                                  "subs" if _SUB.match(str(x)[g.end():].lstrip()) else "views"} for g in _NUM.finditer(str(x))]
        n, bad = correct(script, m, cfg)
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   YouTube numbers could not be checked ({str(e)[:80]})")
        return 0
    if bad:
        script.setdefault("qa", []).append("these view / subscriber numbers do not match YouTube: "
                                           + "; ".join(f"{b['where']} {b['said']}" for b in bad))
    elif n:
        log(f"   YouTube numbers: {n} line(s) corrected from the channel's own page")
    return n


FIX = """These lines of a Hindi gaming Short state views or subscribers that YouTube itself does not show. Correct them with the
measured numbers; if the measured numbers don't fit the point of the line, say it without a number. Same length, natural
spoken Hinglish, digits as in "65 million" or "6.5 crore", the story must still make sense. "Sabse bada" only for the real biggest one. Never more than one number in a line.

MEASURED: {facts}

WHOLE SCRIPT: {script}

WRONG: {bad}
Return JSON only: {{"fixes": [{{"where": "line 3", "text": "the whole corrected line / field"}}]}}"""


def correct(script: dict, m: dict, cfg: dict) -> tuple[int, list[dict]]:
    """Fix what is wrong, check again. (lines changed, what is still wrong)"""
    from .. import llm
    bad, n = wrong(script, m), 0
    for _ in range(2):
        if not bad:
            break
        for b in bad:
            log(f"     YouTube says otherwise: {b['where']} says {b['said']}")
        try:
            r, _s = llm.ask_json(cfg, FIX.format(facts=" | ".join(m["facts"])[:5000], bad="; ".join(
                f"{b['where']}: \"{b['text']}\" ({b['said']} is wrong)" for b in bad),
                script=" / ".join(f"{i}. {b['narration']}" for i, b in enumerate(script["beats"], 1))),
                task="write", key="fixes", max_tokens=2000, step="youtube numbers")
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   number correction skipped ({str(e)[:80]})")
            break
        for f in r.get("fixes") or []:
            w, t = str(f.get("where") or "").lower().strip(), str(f.get("text") or "").strip()
            g = re.fullmatch(r"(line|card) (\d+)", w)
            if g and 1 <= int(g[2]) <= len(script["beats"]):
                b = script["beats"][int(g[2]) - 1]
                if g[1] == "card":
                    b["data_card"] = None                # a card with a wrong number is dropped, not guessed
                    n += 1
                elif t:
                    b["narration"], b["speak"] = t, ""
                    b.pop("cta_tail", None)
                    n += 1
            elif w in ("title", "cover_hook", "cover_text", "cover_subject", "description") and t:
                script[w] = t
                n += 1
        bad = wrong(script, m)
    return n, bad
