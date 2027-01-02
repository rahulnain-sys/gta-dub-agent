"""THE NEWS DESK: everything the daily system reads before it has one idea. Free: no Claude call, no download.

  heat        which creators / Indian trends get the Shorts views this week              (creators.py)
  uploads     newest videos + streams of ~35 creators, and how each does against that channel's normal
  gta, bgmi   what is breaking out today + official tournament broadcasts                (radar.py, events.py)
  community   what the gaming-news channels post (Kiwos YT, TalkEsport, GamingNews15K ...): LEADS, not facts, no footage
  games       which games' Shorts are taking off in Hindi
  numbers     subscribers + normal views of every creator, read from their own channel page and remembered every day,
              so "crossed 46 million" or "gets 3x his rival's views" is our own measurement, not a rumour
"""
from __future__ import annotations

import json
import re
import statistics as st
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from ..utils import ensure_dir, log, read_json, warn, write_json
from .ytpage import UA, _walk, channel_shorts, search_shorts

# name -> channel (all opened and checked on 25 Dec 2026)
CHANNELS = {
    "Techno Gamerz": "@TechnoGamerzOfficial", "Total Gaming": "@TotalGaming093", "CarryMinati": "@CarryMinati",
    "CarryisLive": "@CarryisLive", "Mythpat": "@Mythpat", "Triggered Insaan": "@triggeredinsaan",
    "Live Insaan": "@liveinsaan", "Fukra Insaan": "@FukraInsaan", "GamerFleet": "@GamerFleet",
    "BeastBoyShub": "@BeastBoyShub", "Scout": "@officialscoutop", "Jonathan": "@JONATHANGAMINGYT",
    "Dynamo": "@DynamoGaming", "Mortal": "@MortaLyt", "Snax": "@SnaxGaming", "8bit Thug": "@8bitthug",
    "Destro": "@Destro13_bgmi", "SPower": "@SPowerGaming", "Joker Ki Haveli": "@Jokerkihavelii",
    "Shreeman Legend": "@shreemanlegendliveofficial", "Gyan Gaming": "@GyanGaming", "Desi Gamers": "@DesiGamers_",
    "Casetoo": "@thecasetoopapa", "Yes Smarty Pie": "@YesSmartyPie", "RakaZone": "@RakaZoneGaming",
    "Payal Gaming": "@PAYALGAMING", "Tonde Gamer": "@TondeGamer", "Dattrax": "@DattraxPlays", "S8UL": "@S8ULGG", "GodLike": "@GodLikeEsportss",
    # outside India, watched in India
    "MrBeast Gaming": "@MrBeastGaming", "IShowSpeed": "@IShowSpeed", "Kai Cenat": "@KaiCenatLive",
}
GLOBAL = ("MrBeast Gaming", "IShowSpeed", "Kai Cenat")
COMMUNITY = ["@Kiwos_YT", "@TalkEsport", "@GamingNews15K", "@TopNotchbgmi02", "@SunGEsports", "@eSportshub_004",
             "@TheGamingKaand", "@RutuBGMINews", "@UnseenTheorist", "@MinX-Plainer", "@uniquemic", "@FlagrantGamingHindi"]
GAMES = {"Minecraft": "minecraft hindi", "Free Fire": "free fire hindi", "GTA 5 RP": "gta 5 rp hindi",
         "Roblox": "roblox hindi", "Granny / horror": "horror game hindi granny", "Sheru Bhai": "sheru bhai game",
         "Indian Bikes Driving 3D": "indian bikes driving 3d", "Indian open-world games": "indian open world game",
         "Valorant": "valorant india hindi", "eFootball / FC Mobile": "fc mobile hindi", "Clash Royale": "clash royale hindi",
         "GTA 6": "gta 6 hindi", "BGMI": "bgmi hindi"}
_MULT = {"": 1, "k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9, "lakh": 1e5, "crore": 1e7}


def own_handles() -> set:
    """Handles that belong to the creators, teams and organisers themselves."""
    from ..config import DEFAULTS
    n = DEFAULTS["news"]
    return {h.lower() for h in [*CHANNELS.values(), *n["star_creators"], *n["bgmi_stars"], "@UjjwalGamer"]}


def header_subs(html: str) -> int | None:
    """Subscribers from the channel's OWN header. (The page also shows other channels' counts: never use those.)"""
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return None
    try:
        head = json.loads(m[1]).get("header") or {}
    except ValueError:
        return None
    for rows in _walk(head, "metadataRows"):
        g = re.search(r"([\d.,]+)\s*([A-Za-z]*) subscribers", json.dumps(rows))
        if g and g[2].lower() in _MULT:
            return int(round(float(g[1].replace(",", "")) * _MULT[g[2].lower()]))
    return None


def human(n: float) -> str:
    return f"{n / 1e6:.2f}".rstrip("0").rstrip(".") + "M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1000 else str(int(n))


def _snap_path(cfg: dict) -> Path:
    return ensure_dir(Path(cfg["work_dir"]) / "memory") / "channel_numbers.json"


def numbers(cfg: dict) -> tuple[dict, list[dict]]:
    """({name: {handle, subs, normal, best, gained, days, milestone}}, [their uploads of the last 72 h])."""
    from .radar import breakout
    from .scout import _channel_feed
    chans = {**CHANNELS, **(cfg.get("news", {}).get("desk_channels") or {})}
    now = time.time()

    def one(kv):
        n, h = kv
        try:
            subs = header_subs(requests.get(f"https://www.youtube.com/{h}", headers=UA, timeout=20).text)
        except Exception:  # noqa: BLE001
            subs = None
        return n, h, subs, _channel_feed(h)
    p = _snap_path(cfg)
    try:
        hist = read_json(p) if p.exists() else {}
    except Exception:  # noqa: BLE001
        hist = {}
    out, ups = {}, []
    with ThreadPoolExecutor(max_workers=10) as ex:
        for n, h, subs, feed in ex.map(one, chans.items()):
            vids = [e for e in feed if e.get("timestamp") and not e.get("is_short")]
            old_enough = [int(e["views"] or 0) for e in vids if now - e["timestamp"] > 48 * 3600]
            r = {"handle": h, "subs": subs, "normal": int(st.median(old_enough)) if len(old_enough) >= 3 else None,
                 "n": len(old_enough), "best": None, "gained": None, "days": None, "milestone": ""}
            if vids:
                b = max(vids, key=lambda e: int(e["views"] or 0))
                r["best"] = {"title": b["title"], "views": int(b["views"] or 0)}
            if subs:
                rows = [x for x in hist.get(n) or [] if x["subs"]]
                if rows:
                    first = min(rows, key=lambda x: abs((now - x["t"]) / 86400 - 30))         # the reading ~30 days ago
                    d = (now - first["t"]) / 86400
                    if d >= 3 and subs != first["subs"]:
                        r["gained"], r["days"] = subs - first["subs"], round(d)
                    step = 1e6 if subs >= 1e6 else 1e5
                    last = max(rows, key=lambda x: x["t"])
                    if subs // step > last["subs"] // step and (now - last["t"]) < 10 * 86400:
                        r["milestone"] = f"crossed {human(subs // step * step)} subscribers since {round((now - last['t']) / 86400)} day(s) ago"
                if not rows or now - rows[-1]["t"] > 20 * 3600:
                    rows.append({"t": now, "subs": subs})
                hist[n] = rows[-120:]
            out[n] = r
            for e in vids:
                a = (now - e["timestamp"]) / 3600
                if a <= 72:
                    v = int(e["views"] or 0)
                    ups.append({"id": e["id"], "title": e["title"], "channel": e.get("channel") or n, "who": n, "views": v,
                                "url": f"https://www.youtube.com/watch?v={e['id']}", "duration": 600.0, "hours": max(0.3, a),
                                "live": False, "status": "", "own": True, "breakout": breakout(v, a, feed, e["id"], now)})
    write_json(p, hist)
    ups.sort(key=lambda x: -(x["views"] / max(3.0, x["hours"]) ** 0.7) * min(4.0, max(0.5, x["breakout"] or 1.0)))
    return out, ups


def community(cfg: dict, max_h: float = 72) -> list[dict]:
    """What the news channels of the scene posted lately (Shorts with views, plus videos). Leads only."""
    from .scout import _channel_feed
    hs = list(cfg.get("news", {}).get("community_channels") or COMMUNITY)
    now = time.time()

    def one(h):
        views = {x["id"]: x["views"] for x in channel_shorts(h)}
        rows = [{"title": e["title"], "channel": h, "hours": (now - e["timestamp"]) / 3600,
                 "views": max(int(e["views"] or 0), views.get(e["id"], 0))} for e in _channel_feed(h) if e.get("timestamp")]
        return [r for r in rows if r["hours"] <= max_h] if rows else \
            [{"title": x["title"], "channel": h, "hours": None, "views": x["views"]} for x in channel_shorts(h)[:6]]
    with ThreadPoolExecutor(max_workers=8) as ex:
        out = [x for lst in ex.map(one, hs) for x in lst]
    return sorted(out, key=lambda x: -x["views"] / max(4.0, x["hours"] or 96) ** 0.7)


def games(cfg: dict) -> list[dict]:
    """Shorts of this week per game -> which game is hot in Hindi."""
    g = {**GAMES, **(cfg.get("news", {}).get("desk_games") or {})}
    out = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for n, r in zip(g, ex.map(search_shorts, g.values())):
            v = sorted((x["views"] for x in r), reverse=True)
            if len(v) >= 4:
                d = [x["views"] for x in r if (x["hours"] if x["hours"] is not None else 999) <= 24]
                out.append({"name": n, "median": int(st.median(v)), "day": sum(d), "top": max(r, key=lambda x: x["views"])["title"][:80]})
    return sorted(out, key=lambda x: -x["median"])


def gather(cfg: dict) -> dict:
    """Everything at once. A source that fails is reported and left out; the day goes on."""
    from . import radar as R
    from .creators import heat
    from .topics import _gnews

    def safe(name, f, empty):
        try:
            return f()
        except Exception as e:  # noqa: BLE001
            warn(f"   {name}: not available ({str(e)[:70]})")
            return empty
    t0 = time.time()
    log("News desk: creators, streams, GTA 6, BGMI, tournaments, community channels, trending games, channel numbers...")
    h = float(cfg.get("news", {}).get("fresh_hours", 24))
    with ThreadPoolExecutor(max_workers=6) as ex:
        f = {"heat": ex.submit(safe, "heat", lambda: heat(cfg), ([], [])),
             "num": ex.submit(safe, "channel numbers", lambda: numbers(cfg), ({}, [])),
             "com": ex.submit(safe, "community", lambda: community(cfg), []),
             "games": ex.submit(safe, "trending games", lambda: games(cfg), []),
             "gta": ex.submit(safe, "GTA radar", lambda: R.scan(cfg, "gta", h), {"videos": [], "topics": []})}
        # the two radars share one memory file, so they run one after the other
        f["gta"].result()
        f["bgmi"] = ex.submit(safe, "BGMI radar", lambda: R.scan(cfg, "bgmi", 48), {"videos": [], "topics": []})
        r = {k: v.result() for k, v in f.items()}
        rows, shorts = r["heat"]
        news = safe("headlines", lambda: list(dict.fromkeys(
            x["title"] for lst in ex.map(lambda n: _gnews(f"\"{n}\" gaming", 3), [x["name"] for x in rows[:10]] + ["BGMI", "Indian gaming YouTuber"])
            for x in lst[:6])), [])
    nums, ups = r["num"]
    d = {"heat": rows, "shorts": shorts, "numbers": nums, "uploads": ups, "community": r["com"], "games": r["games"],
         "gta": r["gta"]["videos"], "gta_topics": r["gta"].get("topics") or [], "bgmi": r["bgmi"]["videos"],
         "bgmi_topics": r["bgmi"].get("topics") or [], "news": news}
    log(f"   {len(rows)} names, {len(shorts)} Shorts, {len(ups)} creator uploads, {len(d['gta'])} GTA + {len(d['bgmi'])} BGMI "
        f"videos, {len(d['community'])} community posts, {len(d['games'])} games, {sum(1 for x in nums.values() if x['subs'])} "
        f"channels measured, {len(news)} headlines  ({time.time() - t0:.0f}s, free)")
    return d
