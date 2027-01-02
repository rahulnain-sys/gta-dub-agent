"""EARLY RADAR: what is going viral in a game RIGHT NOW, and what is about to. Free - no Claude calls.

python -m dub_agent radar                      GTA 6: breakouts of the last 24 h + rising topics
python -m dub_agent radar --game bgmi --hours 6
python -m dub_agent radar --every 30           keep watching, beep when something NEW breaks out

Signals (all measured, nothing guessed by an AI):
  breakout   how the video does against ITS OWN channel's normal at the same age ("4.2x"). 50K views in 3 h is a
             quiet day for Techno Gamerz and an explosion for a 20K channel - raw views can't tell them apart.
  speed      views per hour; from the second scan on, the views really gained since the last scan
  topic      a phrase 3+ DIFFERENT channels put in today's titles, more often than in older titles
  early      under 6 h old: few others can have made the Short yet
  covered    a reference channel (Flagrant...) already posted about it
Sources: YouTube search "uploaded today" / "last hour" by views (any channel, with real upload ages) + the feeds of
the watch list. The age model behind "breakout" is approximate: read it as weak / normal / strong, not as a number.
"""
from __future__ import annotations

import math
import re
import statistics
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json

SP_TODAY_VIEWS = "CAMSBAgCEAE%3D"      # videos uploaded today, most viewed first
SP_HOUR_VIEWS = "CAMSBAgBEAE%3D"       # videos uploaded in the last hour, most viewed first
EARLY_H = 6.0
STOP = set("""the and for with from this that his her you your our out new now what who why how when was are but not all
 one two get got gets can will just into than then its has had have day part episode live stream gameplay game games
 gaming video videos shorts short full hindi india indian funny moments best every only official walkthrough ultra ps5
 pro xbox mode play playing played player players first last more most next no guide location locations update
 giveaway custom room free road hai aur mein kya liye nahi yeh bhai tha ka ki ke ko se par rtx fps 4k 60fps 1080p
 dlss hdr commentary series today vs grand theft auto gta gta6 gtavi vi bgmi pubg mobile battlegrounds rockstar yt
 insane crazy epic secret secrets glitch glitches clutch rank push conqueror intense solo squad duo team scrims classic
 kills update top tips tricks everything things way find found make made need want really finally ever still again join
 viral trending shortsfeed youtube reaction it's i'm don't here there they them she him about after before over
 """.split())


def _vid(url: str) -> str:
    return url.split("v=")[-1][:11]


def _words(title: str) -> set:
    t = re.sub(r"#\S+", " ", (title or "").lower()).replace("\u2019", "'")        # hashtags are spam, not a topic
    return {w for w in re.findall(r"[a-z][a-z']{2,}|[\u0900-\u097f]{3,}", t) if w not in STOP}


def _phrases(title: str) -> set:
    """Two meaningful words in a row ("billionaire cult"). Single words ("money", "story") said nothing."""
    out = set()
    for part in re.split(r"[^\w' ]+", re.sub(r"#\S+", " ", (title or "").lower()).replace("\u2019", "'")):
        ws = part.split()
        out |= {f"{a} {b}" for a, b in zip(ws, ws[1:]) if a != b and _words(a) and _words(b)}
    return out


# a livestream title that only says "I am live": lots of views, no story to tell
_PLAIN_LIVE = re.compile(r"\b(rank ?push|conqueror|custom|giveaway|road to|scrims?|tdm|team ?code|classic|is live|"
                         r"live with|bgmi live|live bgmi|hdr|\d+ ?fps|gameplay|chill)\b", re.I)


def _foreign(title: str) -> bool:
    """Mostly in a script our Hindi audience can't read (Japanese, Korean, Cyrillic, Arabic, Thai...)."""
    al = [c for c in title if c.isalpha()]
    return bool(al) and sum(1 for c in al if not (c < "\u0250" or "\u0900" <= c <= "\u097f")) > 0.4 * len(al)


def _age_share(h: float) -> float:
    """Roughly how much of its first-week views a video has at age h (3 h ~ 20 %, 24 h ~ 46 %, 7 days = 100 %)."""
    return min(1.0, (max(h, 0.5) / 168.0) ** 0.4)


# ---------------------------------------------------------------------------------------------------- sources
def search_fresh(queries: list[str], per: int = 20) -> list[dict]:
    """Videos uploaded today / in the last hour, by views, with their REAL (hour-accurate) upload age."""
    from ..discover import _ydl

    def one(job):
        q, sp = job
        try:
            with _ydl({"extract_flat": "in_playlist", "playlistend": per, "sleep_interval_requests": 0,
                       "extractor_args": {"youtubetab": {"approximate_date": [""]}}}) as y:
                i = y.extract_info("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
                                   + "&sp=" + sp, download=False) or {}
            return [e for e in i.get("entries") or [] if e and e.get("id")]
        except Exception:  # noqa: BLE001
            return []
    jobs = [(q, sp) for q in queries for sp in (SP_TODAY_VIEWS, SP_HOUR_VIEWS)]
    now, out = time.time(), {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for ents in ex.map(one, jobs):
            for e in ents:
                live = e.get("live_status") in ("is_live", "is_upcoming")
                if e["id"] in out or not (e.get("timestamp") or live):
                    continue
                dur = float(e.get("duration") or 0)
                out[e["id"]] = {
                    "title": e.get("title") or "", "channel": e.get("channel") or "", "handle": e.get("channel_id") or "",
                    "channel_id": e.get("channel_id") or "", "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "views": int(e.get("view_count") or 0), "live": live, "group": "gaming", "source": "YouTube search",
                    "hours": max(0.3, (now - float(e["timestamp"])) / 3600) if e.get("timestamp") else 0.0,
                    "streamed": e.get("live_status") == "was_live", "hours_exact": False, "age_label": "today", "duration": dur,
                    "is_short": "/shorts/" in str(e.get("url") or "") or (not live and 0 < dur < 180)}
    return list(out.values())


def watch_feeds(cfg: dict, game_handles: list[str]) -> dict:
    """{handle: [feed entries]} of the gaming watch list + channels the scout learned (free RSS, exact times)."""
    from .scout import _channel_feed, learned_handles
    from .topics import DEFAULT_WATCH
    w = (cfg.get("news", {}).get("watch_channels") or DEFAULT_WATCH).get("gaming") or []
    hs = list(dict.fromkeys(list(game_handles) + list(w) + [c for _, c in learned_handles(cfg, "gaming")]))
    with ThreadPoolExecutor(max_workers=8) as ex:
        feeds = dict(zip(hs, ex.map(lambda h: _channel_feed(h) or _channel_feed(h), hs)))      # one retry
    dead = [h for h, f in feeds.items() if not f]
    if dead:
        warn(f"   {len(dead)} channel(s) could not be read: " + ", ".join(dead[:12]))
    return feeds


# ---------------------------------------------------------------------------------------------------- signals
def breakout(views: int, hours: float, feed: list[dict], own_id: str, now: float) -> float | None:
    """views vs the channel's normal for a video of this age. None when the channel has too little history."""
    base = []
    for e in feed or []:
        if e.get("id") == own_id or e.get("is_short") or not e.get("timestamp") or not e.get("views"):
            continue
        age = (now - e["timestamp"]) / 3600
        if 12 <= age <= 24 * 120:
            base.append(e["views"] / _age_share(age))
    if len(base) < 4:
        return None
    # 5000 = floor: 5K views on a 200-view channel is not "25x viral"
    return round((views / _age_share(hours)) / max(5000.0, statistics.median(base)), 1)


# sexual titles around GTA 6 trend as well: never a topic or a source for us (viewers are 16+, the channel would be limited)
ADULT = re.compile(r"topless|\bnudes?\b|\bnaked\b|\bnsfw\b|\b18\s?\+|\bsex|strip ?club|\bporn|\bboobs?\b|uncensored", re.I)


def rising_topics(today: list[dict], older_titles: list[str], k: int = 8) -> list[dict]:
    """Two-word phrases 3+ different channels use today, at least twice as often as in older titles."""
    chans: dict = {}
    for x in today:
        if ADULT.search(x["title"]):
            continue
        for w in _phrases(x["title"]):
            chans.setdefault(w, set()).add(x.get("channel_id") or x.get("channel"))
    n_today = max(1, len({x.get("channel_id") or x.get("channel") for x in today}))
    old = [_phrases(t) for t in older_titles]
    out = []
    for w, c in chans.items():
        if len(c) < 3:
            continue
        lift = (len(c) / n_today) / ((sum(1 for o in old if w in o) + 1) / (len(old) + 20))
        if lift >= 2:
            out.append({"word": w, "channels": len(c), "lift": round(lift, 1)})
    out.sort(key=lambda r: -(r["channels"] * math.log2(1 + r["lift"])))
    return out[:k]


def score(x: dict) -> float:
    """0-100: is this going viral, and are we early?"""
    b = x.get("breakout")
    s = 40 * min(1.0, max(0.0, math.log2(max(b, 0.25)) + 1) / 4.3) if b is not None else 12     # 0.5x=0 .. 10x=40
    s += 25 * min(1.0, max(0.0, math.log10(max(x["speed"], 1)) - 2.5) / 2.5)                     # 300/h=0 .. 100K/h=25
    s += 20 * max(0.0, 1 - float(x["hours"]) / 30)                                               # the fresher the better
    s += min(10, 4 * len(x.get("topics") or []))
    s += 8 if x.get("star") else 0
    s += 5 if re.search(r"[\u0900-\u097f]|\b(hindi|indian?|desi|bhai)\b|\U0001f1ee\U0001f1f3", x["title"].lower()) else 0
    s -= 20 if _foreign(x["title"]) else 0
    s -= 18 if x.get("plain") and not x.get("star") else 0
    s -= 10 if x["views"] < 10000 else 0
    s -= 12 if x.get("covered") else 0
    return round(max(0.0, min(100.0, s)), 1)


def tag(x: dict) -> str:
    """'EARLY 3h old | 4.2x its channel's normal | 21K views/h | topic: tank'"""
    p = [("EARLY " if x["hours"] <= EARLY_H else "") + f"{x['hours']:.0f}h old"]
    if x.get("breakout") is not None:
        p.append(f"{x['breakout']}x its channel's normal")
    p.append(f"{x['speed'] / 1000:.1f}K views/h" + (" (measured)" if x.get("measured") else ""))
    if x.get("topics"):
        p.append("topic: " + ", ".join(x["topics"][:3]))
    if x.get("plain"):
        p.append("plain livestream title")
    if x.get("covered"):
        p.append(f"already covered: \"{x['covered'][:45]}\"")
    return " | ".join(p)


# ---------------------------------------------------------------------------------------------------- the scan
def scan(cfg: dict, game: str = "gta", hours: float = 24, wide: bool = False) -> dict:
    """{"videos": [best first], "live": [...], "topics": [...]} - videos of the game uploaded within `hours`."""
    from .gta import GAMES
    from .scout import _channel_feed
    g, nc, now = GAMES[game], cfg.get("news", {}), time.time()
    title_re = re.compile(g["title_re"], re.I)
    stars = [h for h in nc.get(g["stars_key"]) or []]
    log(f"Radar ({g['label']}): searching what was uploaded in the last {hours:.0f}h + reading the watch list...")
    queries = g["radar"] + (g["search"] if wide else [])
    with ThreadPoolExecutor(max_workers=3) as ex:
        f1, f2 = ex.submit(search_fresh, queries), ex.submit(watch_feeds, cfg, stars)
        f3 = ex.submit(_events, cfg) if g.get("events") else None
        found, feeds, extra = f1.result(), f2.result(), f3.result() if f3 else []
    star_l = {h.lower() for h in stars}
    by_id = {_vid(x["url"]): x for x in found if title_re.search(x["title"])}
    older = []
    for h, feed in feeds.items():
        for e in feed or []:
            if not e.get("timestamp") or not title_re.search(e.get("title") or ""):
                continue
            age = (now - e["timestamp"]) / 3600
            if age > 24:
                older.append(e["title"])
            if age > hours:
                continue
            old = by_id.get(e["id"]) or {}
            if old.get("live"):
                continue
            by_id[e["id"]] = dict(old, title=e["title"], channel=e.get("channel") or h, handle=h, source="watch list",
                                  url=f"https://www.youtube.com/watch?v={e['id']}", hours=max(0.3, age),
                                  views=max(int(e.get("views") or 0), int(old.get("views") or 0)), hours_exact=True,
                                  is_short=bool(e.get("is_short") or old.get("is_short")), group="gaming",
                                  live=False, star=h.lower() in star_l, _feed=feed)
    for x in extra:                            # finished tournament broadcasts (event radar)
        if x.get("hours") is not None and not x.get("live") and title_re.search(x.get("title", "")):
            by_id.setdefault(_vid(x["url"]), dict(x, hours=max(0.3, float(x["hours"])), group="gaming"))
    allv = list(by_id.values())
    live = sorted([x for x in allv if x.get("live")], key=lambda x: -x["views"])
    vids = [x for x in allv if not x.get("live") and not x.get("is_short") and x["hours"] <= hours and x["views"] >= 300]
    # the channel's normal: feeds of discovered channels are read only for the most viewed ones (free, 1 request each)
    vids.sort(key=lambda x: -x["views"] / max(1.0, x["hours"]) ** 0.8)
    need = [x for x in vids if "_feed" not in x and x.get("channel_id")][: int(nc.get("radar_channels", 40))]
    with ThreadPoolExecutor(max_workers=8) as ex:
        for x, f in zip(need, ex.map(lambda x: _channel_feed(x["channel_id"]), need)):
            x["_feed"] = f
    topics = [t for t in rising_topics([x for x in allv if x["hours"] <= 24 or x.get("live")], older, 40)
              if t["word"] not in " ".join(queries).lower()][:8]        # words we searched for are not "rising"
    tw = {t["word"] for t in topics}
    covered = _covered(cfg, now)
    snap_p = ensure_dir(Path(cfg["work_dir"]) / "memory") / "radar_views.json"
    try:
        snap = read_json(snap_p) if snap_p.exists() else {}
    except Exception:  # noqa: BLE001
        snap = {}
    for x in vids:
        i = _vid(x["url"])
        # "streamed 1 h ago" counts from the END: the views were collected during the stream too
        pace_h = x["hours"] + (float(x.get("duration") or 0) / 3600 if x.get("streamed") and not x.get("hours_exact") else 0)
        x["speed"] = x["views"] / max(1.0, pace_h)
        x["plain"] = bool((x.get("streamed") or re.search(r"\blive\b", x["title"], re.I)) and not x.get("event")
                          and _PLAIN_LIVE.search(x["title"]))
        s0 = snap.get(i)
        if s0 and now - s0["t"] >= 600 and x["views"] > s0["v"]:
            x["speed"], x["measured"] = (x["views"] - s0["v"]) / ((now - s0["t"]) / 3600), True
        x["breakout"] = breakout(x["views"], pace_h, x.pop("_feed", None) or [], i, now)
        x["topics"] = sorted(_phrases(x["title"]) & tw)
        x["covered"] = next((c for c in covered if len(_words(c) & _words(x["title"])) >= 3), "")
        x["radar"] = score(x)
        x["tag"] = tag(x)
        if not s0 or now - s0["t"] >= 600:
            snap[i] = {"t": now, "v": x["views"]}
    for x in allv:
        x.pop("_feed", None)
    write_json(snap_p, {k: v for k, v in snap.items() if now - v["t"] < 3 * 86400})
    vids.sort(key=lambda x: -x["radar"])
    early = sum(1 for x in vids if x["hours"] <= EARLY_H)
    log(f"   {len(vids)} {g['label']} videos in the last {hours:.0f}h ({early} under {EARLY_H:.0f}h old), {len(live)} live now"
        + ("; rising: " + ", ".join(f"{t['word']} ({t['channels']} channels)" for t in topics[:5]) if topics else ""))
    return {"videos": vids, "live": live, "topics": topics}


def _events(cfg: dict) -> list[dict]:
    """Official tournament broadcasts + org watch parties of the last 48 h."""
    try:
        from .events import scan_events
        return [dict(x, handle=x.get("channel"), event=True) for x in scan_events(cfg)]
    except Exception as e:  # noqa: BLE001
        warn(f"   event radar skipped ({str(e)[:60]})")
        return []


def _covered(cfg: dict, now: float) -> list[str]:
    """Titles the reference channels posted in the last 5 days (we would be late on those)."""
    from .scout import _channel_feed
    out = []
    for h in cfg.get("news", {}).get("outlier_channels") or []:
        out += [e["title"] for e in _channel_feed(h) if e.get("timestamp") and now - e["timestamp"] < 5 * 86400]
    return out


def topics_text(topics: list[dict]) -> str:
    return ", ".join(f"{t['word']} ({t['channels']} channels today, {t['lift']}x more than usual)" for t in topics) or "none"


def show(cfg: dict, game: str = "gta", hours: float = 24, every: int = 0, top: int = 12) -> None:
    from .gta import GAMES
    seen: set = set()
    first = True
    while True:
        r = scan(cfg, game, hours)
        hot = [x for x in r["videos"] if x["radar"] >= float(cfg.get("news", {}).get("radar_alert_score", 60))]
        rows = r["videos"][:top] if first else [x for x in hot if _vid(x["url"]) not in seen]
        if first or rows:
            print(f"\n{time.strftime('%H:%M')}  {GAMES[game]['label']} radar - "
                  + ("the strongest right now" if first else "NEW BREAKOUT") + ":" + ("" if first else "\a"))
            for i, x in enumerate(rows, 1):
                print(f"{i:>2}. [{x['radar']:.0f}/100] {x['title'][:80]}\n      {x['channel']} | {x['views']:,} views | "
                      f"{x['tag']}\n      {x['url']}")
            if first and r["topics"]:
                print("\nRising topics: " + topics_text(r["topics"]))
            if first and r["live"]:
                print("Live now (can be cut when the stream ends): "
                      + "; ".join(f"{x['channel']}: {x['title'][:45]}" for x in r["live"][:4]))
            if rows:
                print(f"\nMake ideas from one of them:   python -m dub_agent --plan gta --game {game} --url \"{rows[0]['url']}\"")
        else:
            log("   nothing new breaking out")
        seen |= {_vid(x["url"]) for x in (r["videos"][:top] if first else rows)}
        first = False
        if not every:
            return
        log(f"next scan in {every} min (Ctrl+C to stop)")
        try:
            time.sleep(every * 60)
        except KeyboardInterrupt:
            return
