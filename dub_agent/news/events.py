"""Live-event radar: what big esports events / org streams are happening RIGHT NOW (or finished in the last 48 h).

Why: the agent missed PMGC + PGC Grand Finals (Dec 2026) completely - it only watched creators' RSS feeds and a few
search terms. This module checks the official broadcasters and the big Indian orgs every run (free, no AI):

  - the /streams tab of each channel  -> live now ("watching") + finished broadcasts with views and age
  - event detection from titles       -> "PMGC Grand Finals Day 1", "PGC 2026", "BGIS", "EWC", "watch party" ...

The topic picker gets these as [E] items with a rule: an ongoing major event India cares about MUST appear in the
options. The broadcasts also go to the moment miner, which pulls the most-replayed spots (the clutch, the winning
circle, the trophy lift) as footage.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from ..utils import log, warn

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}

# Handles checked on YouTube, 12 Dec 2026 (all resolve to the right channel).
DEFAULT_EVENT_CHANNELS = {
    # official broadcasters: the tournament itself
    "broadcast": ["@PUBGMOBILEEsports", "@PUBGEsports", "@KRAFTONINDIAESPORTS", "@BattlegroundsMobileIN",
                  "@FreeFireIndiaOfficial", "@FreeFireEsports", "@valorantesports", "@EsportsWorldCup",
                  "@NODWINGaming"],
    # Indian orgs + pro players who stream watch parties / scrims / finals
    "orgs": ["@S8ULGG", "@GodLikeEsportss", "@officialscoutop", "@JONATHANGAMINGYT", "@MortaLyt",
             "@TeamInsaneEsports", "@SnaxGaming", "@Goblin_Official", "@ClutchGodYT", "@SpowerYT",
             "@ReckoningEsports", "@TeamTamilas", "@K9Esports",
             # added 17 Dec 2026 (BGMI creators, teams, watch-party streamers) - not yet checked on YouTube; the
             # hype scan reports any handle it can't read
             "@8bitthug", "@8bitGoldy", "@Jokerkihavelii", "@NeyooYT", "@RevenantEsports", "@TeamSoulOfficial",
             "@OrangutanEsports", "@TeamXSparkOfficial", "@DynamoGaming"],
}

# words that make a stream an EVENT (not a casual stream)
EVENT_WORDS = ("pmgc", "pgc", "pmwc", "pmsl", "pmpl", "bgis", "bgms", "bmps", "bmoc", "bgmi masters", "pic 20",
               "ewc", "esports world cup", "vct", "champions", "masters", "ffws", "free fire world series",
               "grand final", "grand finals", "finals", "final day", "semi final", "semifinal", "playoffs",
               "league stage", "survival stage", "last chance", "lan", "championship", "cup", "major", "worlds",
               "watch party", "watchparty", "showmatch", "invitational", "tournament", "qualifier")
BIG_WORDS = ("grand final", "grand finals", "final day", "finals", "champion", "winner", "trophy")


def _views(text: str) -> int:
    m = re.search(r"([\d.,]+)\s*([KMB]?)", text or "")
    if not m:
        return 0
    try:
        v = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0
    return int(v * {"K": 1e3, "M": 1e6, "B": 1e9}.get(m.group(2), 1))


def _age_hours(text: str) -> float | None:
    """'Streamed 14h ago' / '2 days ago' / '3 weeks ago' -> hours."""
    m = re.search(r"(\d+)\s*(second|sec|s\b|minute|min|m\b|hour|h\b|day|d\b|week|wk|w\b|month|mo|year|y\b)",
                  (text or "").lower())
    if not m:
        return None
    n = float(m.group(1))
    u = m.group(2)
    mult = (1 / 3600 if u.startswith("s") else 1 / 60 if u in ("minute", "min", "m") else 1 if u.startswith("h")
            else 24 if u.startswith("d") else 168 if u.startswith("w") else 720 if u.startswith("mo")
            else 8760 if u.startswith("y") else None)
    return n * mult if mult else None


def _walk(o, key: str):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            yield from _walk(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)


def _texts(o) -> list[str]:
    out = []
    for v in _walk(o, "content"):
        if isinstance(v, str):
            out.append(v)
    for v in _walk(o, "text"):
        if isinstance(v, str):
            out.append(v)
    return out


def parse_streams_page(html: str, handle: str) -> list[dict]:
    """ytInitialData of a channel's /streams (or /videos) tab -> [{id, title, views, hours, live, watching}]."""
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", html, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return []
    out = []
    for lv in _walk(data, "lockupViewModel"):
        if not isinstance(lv, dict):
            continue
        vid = lv.get("contentId") or ""
        meta = (lv.get("metadata") or {}).get("lockupMetadataViewModel") or {}
        title = ((meta.get("title") or {}).get("content") or "").strip()
        if not vid or not title:
            continue
        parts = [p for p in _texts(meta.get("metadata") or {}) if p]
        badges = [t for t in _texts(lv.get("contentImage") or {}) if t]
        joined = " | ".join(parts)
        live = any(t.strip().upper() == "LIVE" for t in badges) or "watching" in joined.lower()
        watching = _views(next((p for p in parts if "watching" in p.lower()), "")) if live else 0
        views = 0 if live else _views(next((p for p in parts if re.match(r"^[\d.,]+\s*[KMB]?(\s*views?)?$", p.strip(), re.I)),
                                            "0"))
        age = None if live else _age_hours(next((p for p in parts if "ago" in p.lower()), ""))
        dur = next((b for b in badges if re.match(r"^\d{1,2}(:\d{2}){1,2}$", b.strip())), "")
        out.append({"id": vid, "title": title, "views": views, "hours": 0.0 if live else age, "live": live,
                    "watching": watching, "length": dur, "channel": handle,
                    "url": f"https://www.youtube.com/watch?v={vid}"})
    # also the classic renderer (older layouts / some regions)
    for vr in _walk(data, "videoRenderer"):
        if not isinstance(vr, dict) or not vr.get("videoId"):
            continue
        title = "".join(r.get("text", "") for r in ((vr.get("title") or {}).get("runs") or []))
        vc = vr.get("viewCountText") or {}
        vct = vc.get("simpleText") or "".join(r.get("text", "") for r in (vc.get("runs") or []))
        live = "watching" in vct.lower()
        out.append({"id": vr["videoId"], "title": title, "views": 0 if live else _views(vct),
                    "hours": 0.0 if live else _age_hours((vr.get("publishedTimeText") or {}).get("simpleText", "")),
                    "live": live, "watching": _views(vct) if live else 0, "length": "", "channel": handle,
                    "url": f"https://www.youtube.com/watch?v={vr['videoId']}"})
    seen, uniq = set(), []
    for x in out:
        if x["id"] not in seen:
            seen.add(x["id"])
            uniq.append(x)
    return uniq


def _fetch(handle: str, tab: str) -> list[dict]:
    url = f"https://www.youtube.com/{handle}/{tab}"
    try:
        r = requests.get(url, headers=UA, timeout=20, cookies={"CONSENT": "YES+1"})
        if r.status_code != 200:
            return []
        return parse_streams_page(r.text, handle)
    except Exception:  # noqa: BLE001
        return []


def is_event(title: str) -> bool:
    t = (title or "").lower()
    return any(w in t for w in EVENT_WORDS)


def event_name(title: str) -> str:
    """'[MAP] 2026 PMGC Grand Finals | Day 1 | PUBG MOBILE ...' -> '2026 PMGC Grand Finals'"""
    t = re.sub(r"^\s*\[[^\]]+\]\s*", "", title or "")
    t = re.split(r"\s+[|•·]\s+|\s+-\s+(?=day|\d)", t, maxsplit=1, flags=re.I)[0]
    return t.strip()[:70]


def scan_events(cfg: dict, max_age_h: float = 48) -> list[dict]:
    """Live + recent event broadcasts from the official broadcasters and big orgs. No AI, ~2 requests per channel."""
    n = cfg.get("news", {})
    if n.get("event_radar", True) is False:
        return []
    chans = n.get("event_channels") or DEFAULT_EVENT_CHANNELS
    jobs = [(g, h) for g, hs in chans.items() for h in hs]
    log(f"Event radar: checking {len(jobs)} esports broadcasters / org channels for live + finished events...")

    def one(gh):
        g, h = gh
        items = _fetch(h, "streams")
        if g == "broadcast":
            items += _fetch(h, "videos")[:8]       # highlight uploads ("Day 1 highlights", "winning moment")
        for x in items:
            x["group"] = g
        return items
    with ThreadPoolExecutor(max_workers=6) as ex:
        rows = [x for lst in ex.map(one, jobs) for x in lst]
    out = []
    for x in rows:
        if not x["live"] and (x["hours"] is None or x["hours"] > max_age_h):
            continue
        ev = is_event(x["title"])
        if x["group"] == "orgs" and not ev and not x["live"]:
            continue                               # an org's casual stream is not an event
        x["event"] = event_name(x["title"]) if ev else ""
        x["big"] = any(w in x["title"].lower() for w in BIG_WORDS)
        hrs = max(1.0, float(x["hours"] or 1.0))
        x["hype"] = (x["watching"] * 6 if x["live"] else x["views"] / hrs ** 0.8) * (1.6 if x["big"] else 1.0)
        out.append(x)
    out.sort(key=lambda x: -x["hype"])
    if out:
        lives = [x for x in out if x["live"]]
        log(f"   {len(out)} event broadcasts ({len(lives)} LIVE now); top: "
            + "; ".join(f"{x['title'][:45]} ({'LIVE ' + str(x['watching'] // 1000) + 'K watching' if x['live'] else str(x['views'] // 1000) + 'K'})"
                        for x in out[:3]))
    else:
        warn("   event radar found nothing (no event live/finished in 48 h, or YouTube blocked the page)")
    return out[:25]


def group_events(items: list[dict]) -> list[dict]:
    """Broadcast rows -> one entry per event: name, status, best broadcast URLs (most viewed first)."""
    evs: dict[str, dict] = {}
    for x in items:
        key = re.sub(r"\b(day|map)\s*\d+\b|\[[^\]]+\]", "", (x.get("event") or x["title"]).lower())
        key = re.sub(r"[^a-z0-9]+", " ", key).strip()[:40] or x["id"]
        e = evs.setdefault(key, {"name": x.get("event") or x["title"][:60], "live": False, "views": 0, "watching": 0,
                                 "urls": [], "titles": [], "channels": [], "hours": 999.0, "big": False})
        e["live"] = e["live"] or x["live"]
        e["finished"] = e.get("finished", False) or not x["live"]
        e["views"] += int(x.get("views") or 0)
        e["watching"] += int(x.get("watching") or 0)
        e["urls"].append(x["url"])
        e.setdefault("vods", []).append({"url": x["url"], "title": x["title"], "live": bool(x["live"]),
                                         "hours": float(x.get("hours") or 0.0), "channel": x["channel"]})
        e["titles"].append(x["title"])
        if x["channel"] not in e["channels"]:
            e["channels"].append(x["channel"])
        e["hours"] = min(e["hours"], float(x.get("hours") or 0.0))
        e["big"] = e["big"] or x.get("big", False)
    lst = sorted(evs.values(), key=lambda e: -(e["watching"] * 6 + e["views"]) * (1.5 if e["big"] else 1))
    return lst[:10]


def as_hype(items: list[dict]) -> list[dict]:
    """Event rows in the hype-list shape the moment miner + picker already understand."""
    out = []
    for x in items:
        if x["live"]:
            continue                               # a live stream has no 'most replayed' graph yet
        out.append({"title": x["title"], "source": f"event broadcast {x['channel']}", "group": "gaming",
                    "url": x["url"], "views": int(x["views"]), "hours": float(x["hours"] or 12.0),
                    "hours_exact": False, "age_label": f"{x['hours']:.0f}h ago" if x.get("hours") else "today",
                    "channel": x["channel"], "channel_id": "", "channel_url": f"https://www.youtube.com/{x['channel']}",
                    "is_short": False, "hype": x["hype"], "event": x.get("event") or x["title"][:60],
                    "duration": None})
    return out


def events_text(events: list[dict]) -> str:
    lines = []
    for i, e in enumerate(events):
        fin = [v for v in e.get("vods") or [] if not v.get("live")]
        if not fin:
            st = (f"LIVE NOW ({e['watching']:,} watching) - the day is NOT finished: no candidate about its results yet")
        else:
            last = min(fin, key=lambda v: float(v.get("hours") or 0))
            st = (f"last FINISHED broadcast: \"{last['title'][:70]}\" (~{float(last.get('hours') or 0):.0f}h ago)"
                  + (" - another day is LIVE now (its results are not final)" if e["live"] else ""))
        lines.append(f"[E{i}] {e['name']} - {st} - on {', '.join(e['channels'][:3])} - e.g. \"{e['titles'][0][:80]}\"")
    return "\n".join(lines)


def today() -> str:
    return time.strftime("%d %B %Y")
