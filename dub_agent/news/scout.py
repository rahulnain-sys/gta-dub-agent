"""Scout + memory: finds what is blowing up on YouTube (any channel), grows its own watch list, remembers what we
already made, and learns from how our uploads (and benchmark channels) actually perform.  All free - no AI calls.

  discover_trending(cfg, focus, terms) -> hype items from YouTube searches sorted by views (today / this week)
  learned_handles(cfg, focus)          -> channels the scout found itself (merged into the hype scan)
  record_made(cfg, topic, fmt, path)   -> history of videos we made
  learning_brief(cfg)                  -> text for the topic picker: what worked, what flopped, what's covered
"""
from __future__ import annotations

import difflib
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config import ROOT
from ..utils import timed, ydl_download
from ..utils import log, read_json, warn, write_json

MEM = ROOT / "work" / "memory"
LEARNED = MEM / "learned_channels.json"
HISTORY = MEM / "history.json"
PERF = MEM / "performance.json"

# broad discovery searches; the scout also adds the hottest names from today's news/digest
DISCOVERY = {
    # the lanes that get views (Dec 2026 data): Indian creators in GTA 6, GTA 6 secrets/glitches/cheats, viral clips
    "gaming": ["GTA 6 hindi", "GTA 6 gameplay hindi", "GTA 6 live hindi", "GTA 6 secret", "GTA 6 easter egg",
               "GTA 6 glitch", "GTA 6 cheat code", "GTA 6 funny moments", "GTA 6 crazy stunt", "GTA 6 money glitch",
               "techno gamerz gta 6", "live insaan gta 6", "BGMI live", "Indian gamer live",
               "streamer funny moments india"],
    "entertainment": ["Bigg Boss", "Roadies", "Splitsvilla", "Shark Tank India", "Khatron Ke Khiladi",
                      "Bollywood trailer", "box office collection", "celebrity viral video india"],
}
SP_TODAY_BY_VIEWS = "CAMSBAgCEAE%3D"   # upload date: today, type: video, sort: view count
SP_WEEK_BY_VIEWS = "CAMSBAgDEAE%3D"    # upload date: this week, type: video, sort: view count


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower()).strip()


# --------------------------------------------------------------------------- trending discovery
def discover_trending(cfg: dict, focus: str = "auto", terms: list[str] | None = None) -> list[dict]:
    from ..discover import _flat
    n = cfg.get("news", {})
    groups = ["gaming"] if focus == "gaming" else ["entertainment"] if focus == "entertainment" else ["gaming", "entertainment"]
    qs = [(g, q) for g in groups for q in (n.get("discovery_queries", {}) or {}).get(g, DISCOVERY[g])]
    qs += [("auto", t) for t in (terms or [])[:10]]
    per = int(n.get("discovery_results", 12))
    log(f"Trend scout: {len(qs)} YouTube searches (today + this week, sorted by views)...")

    def one(gq):
        g, q = gq
        out = []
        # The two searches only tell us "uploaded today" / "uploaded this week". The 12 h / 72 h below are a GUESS
        # used for ranking; they used to be passed on as a fact and one Short opened with "sirf 12 ghante mein
        # 1.4 crore views" for a video whose real age nobody had checked. hours_exact=False keeps them out of scripts.
        for sp, guess, label in ((SP_TODAY_BY_VIEWS, 12.0, "today"), (SP_WEEK_BY_VIEWS, 72.0, "this week")):
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q) + "&sp=" + sp
            found = _flat(url, per)
            for e in found:
                v = int(e.get("view_count") or 0)
                if v < int(n.get("discovery_min_views", 20000)):
                    continue
                ts = e.get("timestamp") or e.get("release_timestamp")
                try:
                    real = max(1.0, (time.time() - float(ts)) / 3600) if ts else None
                except (TypeError, ValueError):
                    real = None
                hours = real or guess
                out.append({"title": e.get("title") or "", "source": f"YouTube search '{q}'", "group": g,
                            "url": f"https://www.youtube.com/watch?v={e['id']}", "views": v, "hours": hours,
                            "hours_exact": bool(real), "age_label": label,
                            "channel": e.get("channel") or e.get("uploader") or "", "channel_id": e.get("channel_id") or "",
                            "channel_url": e.get("channel_url") or e.get("uploader_url") or "",
                            "is_short": "/shorts/" in str(e.get("url") or ""), "hype": v / hours ** 0.8,
                            "duration": e.get("duration")})
            if sp == SP_TODAY_BY_VIEWS and len(found) >= 3:
                break                                 # one request per query when today has enough
        return out
    with ThreadPoolExecutor(max_workers=4) as ex:
        items = [x for lst in ex.map(one, qs) for x in lst]
    seen, uniq = set(), []
    for x in sorted(items, key=lambda x: -x["hype"]):
        k = x["url"]
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    _learn_channels(uniq, cfg)
    if uniq:
        log(f"   {len(uniq)} trending videos; top: " + "; ".join(f"{x['title'][:38]} ({x['views'] // 1000}K)" for x in uniq[:3]))
    else:
        warn("   trend scout found nothing (YouTube blocked the searches? check cookies)")
    return uniq[:40]


def _learn_channels(items: list[dict], cfg: dict) -> None:
    """Channels that keep showing up with big numbers join the watch list automatically."""
    try:
        data = read_json(LEARNED) if LEARNED.exists() else {}
    except Exception:  # noqa: BLE001
        data = {}
    now = time.time()
    for x in items[:60]:
        cid = x.get("channel_id")
        if not cid or x["views"] < int(cfg.get("news", {}).get("learn_min_views", 100000)):
            continue
        c = data.setdefault(cid, {"name": x.get("channel", ""), "hits": 0, "group": x.get("group"), "first": now})
        c["hits"] += 1
        c["last"] = now
        c["best_views"] = max(int(c.get("best_views", 0)), x["views"])
    # forget channels not seen for 30 days
    data = {k: v for k, v in data.items() if now - float(v.get("last", now)) < 30 * 86400}
    MEM.mkdir(parents=True, exist_ok=True)
    write_json(LEARNED, data)


def learned_handles(cfg: dict, focus: str = "auto") -> list[tuple[str, str]]:
    """(group, channel_id) of the channels the scout found itself - best first."""
    if not LEARNED.exists():
        return []
    try:
        data = read_json(LEARNED)
    except Exception:  # noqa: BLE001
        return []
    lim = int(cfg.get("news", {}).get("learned_watch_max", 40))
    rows = sorted(data.items(), key=lambda kv: (-int(kv[1].get("hits", 0)), -int(kv[1].get("best_views", 0))))
    out = []
    for cid, v in rows:
        g = v.get("group") if v.get("group") in ("gaming", "entertainment") else "gaming"
        if focus in ("gaming", "entertainment") and g != focus:
            continue
        out.append((g, cid))
    return out[:lim]


# --------------------------------------------------------------------------- memory of what we made
def record_made(cfg: dict, topic: dict, fmt: str, path: Path, script: dict | None = None) -> None:
    try:
        hist = read_json(HISTORY) if HISTORY.exists() else []
    except Exception:  # noqa: BLE001
        hist = []
    hist.append({"title": (script or {}).get("title") or topic.get("title", ""), "topic": topic.get("title", ""),
                 "names": topic.get("names", [])[:6], "category": topic.get("category", ""), "subject": topic.get("subject", ""),
                 "lane": topic.get("lane"), "rating": topic.get("rating"),
                 "fmt": fmt, "made": time.time(), "folder": str(path.parent),
                 "footage": list(topic.get("_footage_used") or [])[:8]})
    MEM.mkdir(parents=True, exist_ok=True)
    write_json(HISTORY, hist[-400:])


def recent_footage(days: float = 10) -> set:
    """Video ids our Shorts used in the last `days` - a new Short must not show the same clips again."""
    if not HISTORY.exists():
        return set()
    try:
        hist = read_json(HISTORY)
    except Exception:  # noqa: BLE001
        return set()
    cut = time.time() - days * 86400
    return {v for h in hist if h.get("made", 0) >= cut for v in (h.get("footage") or [])}


def recent_titles(days: float = 14) -> list[str]:
    if not HISTORY.exists():
        return []
    try:
        hist = read_json(HISTORY)
    except Exception:  # noqa: BLE001
        return []
    cut = time.time() - days * 86400
    return [h["title"] for h in hist if h.get("made", 0) >= cut]


# --------------------------------------------------------------------------- learning from real views
def _channel_feed(handle: str) -> list[dict]:
    from ..discover import _channel_id, _rss
    try:
        cid = handle if re.fullmatch(r"UC[0-9A-Za-z_-]{22}", handle) else _channel_id({"handle": handle})
        return (_rss(cid) or []) if cid else []
    except Exception:  # noqa: BLE001
        return []


def update_performance(cfg: dict) -> dict:
    """Read our channel's public feed (views per upload) + benchmark channels. Free, a few seconds."""
    n = cfg.get("news", {})
    own = str(n.get("channel_handle") or "@KhabarYahaWahaKi")
    bench = list(n.get("benchmark_channels") or ["@FlagrantGamingHindi"])
    now = time.time()

    def rows(feed):
        out = []
        for e in feed:
            if not e.get("timestamp"):
                continue
            h = max(1.0, (now - e["timestamp"]) / 3600)
            out.append({"title": e["title"], "views": int(e.get("views", 0)), "hours": round(h, 1),
                        "vph": round(int(e.get("views", 0)) / h, 1), "short": bool(e.get("is_short"))})
        return out
    perf = {"updated": now, "own": rows(_channel_feed(own)), "bench": []}
    for b in bench:
        perf["bench"] += [dict(r, channel=b) for r in rows(_channel_feed(b))]
    # attach what we know about our own videos (subject, category) from history
    try:
        hist = read_json(HISTORY) if HISTORY.exists() else []
    except Exception:  # noqa: BLE001
        hist = []
    titles = [_norm(h.get("title", "")) for h in hist]
    for r in perf["own"]:
        m = difflib.get_close_matches(_norm(r["title"]), titles, n=1, cutoff=0.6)
        if m:
            h = hist[titles.index(m[0])]
            r.update({"subject": h.get("subject", ""), "category": h.get("category", "")})
    MEM.mkdir(parents=True, exist_ok=True)
    write_json(PERF, perf)
    if perf["own"]:
        best = max(perf["own"], key=lambda r: r["views"])
        log(f"Learning: {len(perf['own'])} of our uploads read (best: {best['title'][:40]} - {best['views']:,} views), "
            f"{len(perf['bench'])} benchmark uploads")
    return perf


def learning_brief(cfg: dict) -> str:
    """What the topic picker should learn from. Plain text, short."""
    try:
        perf = update_performance(cfg)
    except Exception as e:  # noqa: BLE001
        warn(f"Learning step skipped ({str(e)[:80]})")
        perf = {"own": [], "bench": []}
    lines = []
    own = [r for r in perf["own"] if r["hours"] >= 12]          # give a video 12 h before judging it
    if len(own) >= 3:
        own.sort(key=lambda r: -r["vph"])
        lines.append("OUR CHANNEL - what WORKED (views per hour):")
        lines += [f"  + {r['title']} - {r['views']:,} views in {r['hours']:.0f}h" + (f" [{r.get('subject')}]" if r.get("subject") else "")
                  for r in own[:5]]
        lines.append("OUR CHANNEL - what FLOPPED (avoid these kinds of topics/titles):")
        lines += [f"  - {r['title']} - {r['views']:,} views in {r['hours']:.0f}h" for r in own[-4:]]
    bench = sorted([r for r in perf["bench"] if r["hours"] <= 24 * 10], key=lambda r: -r["vph"])
    if bench:
        lines.append("BENCHMARK CHANNEL(S) - their best recent titles (copy the STYLE, never the topic list blindly):")
        lines += [f"  * {r['title']} - {r['views']:,} views in {r['hours']:.0f}h" for r in bench[:6]]
        if len(bench) >= 8:
            lines.append("  Their worst recent titles:")
            lines += [f"  x {r['title']} - {r['views']:,} views" for r in bench[-3:]]
    rec = recent_titles(14)
    if rec:
        lines.append("ALREADY MADE in the last 14 days (do NOT repeat unless there is a big NEW development):")
        lines += [f"  = {t}" for t in rec[-30:]]
    return "\n".join(lines)


# --------------------------------------------------------------------------- moment mining (what Flagrant does)
def _peaks(heatmap: list[dict], dur: float, k: int = 3) -> list[tuple[float, float, float]]:
    """Top 'most replayed' spots, at least 90 s apart, skipping the first/last 3% (intros/outros)."""
    pts = [(float(h.get("start_time", 0)), float(h.get("end_time", 0)), float(h.get("value", 0))) for h in heatmap or []]
    pts = [p for p in pts if dur * 0.03 < p[0] < dur * 0.97]
    out = []
    for s, e, v in sorted(pts, key=lambda p: -p[2]):
        if v < 0.35:
            break
        if all(abs(s - o[0]) >= 90 for o in out):
            out.append((s, e, v))
        if len(out) >= k:
            break
    return out


EVENT_NOTE = (" This is an ESPORTS BROADCAST: mark as junk (junk=true, score 0) any advertisement / sponsor commercial /"
              " product promo / countdown or 'starting soon' screen / caster desk with no match on screen. High scores"
              " only for real match action: fights, knock/kill feed, the circle, chicken dinner / booyah, team"
              " celebration, trophy, standings table.")


@timed("finding + scanning clips")
def mine_video(cfg: dict, x: dict, media: Path, k: int = 2, sample_if_no_heatmap: bool = False,
               event: bool = False, info: dict | None = None, windows: list | None = None) -> list[dict]:
    """Moments of ONE video: its 'most replayed' spots (or, when YouTube has no graph yet - a fresh upload -
    k evenly spaced samples), each downloaded as a 360p clip, transcribed and described by Claude Haiku."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    from .. import llm
    from ..discover import cookie_opts
    media.mkdir(parents=True, exist_ok=True)
    if info is None:
        try:
            from ..kick import is_kick, read_info
            if is_kick(x["url"]):
                info = read_info(x["url"])
            else:
                with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "noplaylist": True, **cookie_opts()}) as y:
                    info = y.extract_info(x["url"], download=False)
        except Exception as e:  # noqa: BLE001
            if any(w in str(e).lower() for w in _BLOCK_WORDS):
                raise VideoBlocked("YouTube asks to sign in / confirm age for this video - refresh cookies.txt") from None
            raise
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise VideoBlocked("still live / not started - it can be cut when the stream has ended")
    dur = float(info.get("duration") or 0)
    if windows:                       # the minutes where the story happens (found in the video's captions)
        peaks = [(float(a), float(b), 1.0) for a, b in windows]
    else:
        peaks = _peaks(info.get("heatmap") or [], dur, k)
    sampled = False
    if not peaks and sample_if_no_heatmap and dur > 60:
        lo, hi = (0.35, 0.95) if event else (0.08, 0.92)       # an esports day: matches are in the later part
        peaks = [(dur * (lo + (hi - lo) * (i + 0.5) / k), dur * (lo + (hi - lo) * (i + 0.5) / k) + 20, 0.0)
                 for i in range(k)]
        sampled = True
    out = []
    chapters = "; ".join(f"{int(c.get('start_time', 0)) // 60}m {c.get('title', '')}" for c in (info.get("chapters") or [])[:12])
    for s, e, v in peaks:
        a, b = (max(0.0, s - 3), min(dur, e + 5)) if windows else (max(0.0, s - 12), min(dur, max(e, s) + 25))
        clip = media / f"{info['id']}_m{int(a)}.mp4"
        if not clip.exists():
            opts = {"quiet": True, "noplaylist": True, "format": "bv*[height<=360]+ba/b[height<=360]/b",
                    "merge_output_format": "mp4", "outtmpl": str(media / f"{info['id']}_m{int(a)}.%(ext)s"),
                    "download_ranges": download_range_func(None, [(a, b)]), "force_keyframes_at_cuts": True,
                    **cookie_opts()}
            try:
                from ..kick import cut, is_kick
                if is_kick(x["url"]):
                    cut(x["url"], a, b, clip, 360, 23)
                else:
                    ydl_download(x["url"], opts, 120, "moment download")
            except Exception as e2:  # noqa: BLE001
                warn(f"   moment download failed ({str(e2)[:60]})")
                continue
        if not clip.exists():
            continue
        note = (f"This is {'a sample' if sampled else 'the MOST REPLAYED part'} of '{info.get('title', '')}' by "
                f"{info.get('channel', '')}. Chapters: {chapters or 'n/a'}. Describe exactly what happens (who does "
                "what, what is funny/surprising/emotional, what objects/cars/places are on screen), so a writer can "
                "tell it as a 45-second story." + (EVENT_NOTE if event else ""))
        if x.get("_note"):                       # small pictures hide the names in the kill feed
            note += ("\nThe editor watched this video and says what happens in it (use these names where the picture fits, and only "
                     "there): " + str(x["_note"])[:700])
        from .sync import transcribe
        said = transcribe(clip, cfg, 0.0, None, offset=a, max_chars=900)
        if said:
            note += "\nWhat is said in this part (auto-transcript): " + said[:600]
        scenes = llm.scan_video(clip, a, b - a, cfg, note)
        if not scenes:
            continue
        out.append({"clip": str(clip), "title": info.get("title", ""), "creator": info.get("channel", ""),
                    "url": x["url"], "views": x.get("views", 0), "hours": x.get("hours", 0), "replay": round(v, 2),
                    "start": a, "end": b, "duration": dur, "id": info["id"], "sampled": sampled,
                    "what": " / ".join(str(sc.get("what", "")) for sc in scenes[:4]), "said": said,
                    "scenes": [dict(sc) for sc in scenes]})
    return out


def mine_moments(cfg: dict, hype: list[dict], work: Path) -> list[dict]:
    """For the hottest Indian-creator videos/streams: read YouTube's 'most replayed' graph, download only those
    20-45 s spots (360p) and let Claude Haiku describe what happens. Each moment = a ready Short candidate."""
    n = cfg.get("news", {})
    want = int(n.get("moment_videos", 5))
    if want <= 0:
        return []
    pool = [x for x in hype if x.get("group") == "gaming" and not x.get("is_short") and x.get("hours", 99) <= 72]
    # star creators first (newest upload of each), like the benchmark: its 100K+ Shorts are all one specific moment
    # from Techno Gamerz / GamerFleet / Ajjubhai / Mythpat... - an official brand channel's patch show is not that
    stars, seen_c = [], set()
    from .topics import is_gta_title
    rank = {s.lower(): i for i, s in enumerate(n.get("star_creators") or [])}
    # GTA 6 first (any star), then the rest (BGMI...) - each group in star_creators order, newest first
    for x in sorted((x for x in pool if x.get("star")),
                    key=lambda x: (not is_gta_title(x.get("title", "")),
                                   rank.get(str(x.get("handle", "")).lower(), 99), float(x.get("hours") or 99))):
        if x.get("handle") not in seen_c:
            seen_c.add(x.get("handle"))
            stars.append(x)
    pool = (stars + [x for x in pool if x not in stars])[: want * 2]
    if not pool:
        return []
    media = work / "moments"
    log(f"Moment miner: checking 'most replayed' spots in {min(len(pool), want)} hot creator videos...")
    moments, checked, seen_ids = [], 0, set()
    for x in pool:
        if checked >= want:
            break
        vid = x["url"].split("v=")[-1][:11]
        if vid in seen_ids:
            continue
        seen_ids.add(vid)
        checked += 1
        try:
            moments += mine_video(cfg, x, media, int(n.get("moments_per_video", 2)), event=bool(x.get("event")))
        except Exception as e:  # noqa: BLE001
            warn(f"   could not read {x['url']} ({str(e)[:60]})")
    if moments:
        log(f"   {len(moments)} moments found: " + "; ".join(f"{m['creator']}: {m['what'][:50]}" for m in moments[:3]))
    return moments


# ------------------------------------------------------------------------- find the story INSIDE the video
class VideoBlocked(RuntimeError):
    """The video can't be downloaded (age-restricted without valid cookies, private, members-only)."""


_BLOCK_WORDS = ("confirm your age", "sign in to confirm", "age-restricted", "members-only", "private video",
                "video unavailable", "join this channel")


def _captions(info: dict, ydl) -> list[tuple[float, str]]:
    """YouTube's own captions of the video as [(seconds, text)] - free, no download of the video."""
    import json as _json
    pools = [info.get("subtitles") or {}, info.get("automatic_captions") or {}]
    order = []
    for pool in pools:
        keys = list(pool)
        order += [k for k in keys if k.endswith("-orig")] + [k for k in keys if k in ("hi", "en", "en-IN", "hi-IN")]
    for lang in dict.fromkeys(order):
        fmts = (pools[0].get(lang) or pools[1].get(lang) or [])
        f = next((x for x in fmts if x.get("ext") == "json3"), None)
        if not f:
            continue
        try:
            data = _json.loads(ydl.urlopen(f["url"]).read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            continue
        out = []
        for ev in data.get("events") or []:
            txt = "".join(sg.get("utf8", "") for sg in ev.get("segs") or []).strip()
            if txt and txt != "\n":
                out.append((ev.get("tStartMs", 0) / 1000.0, txt.replace("\n", " ")))
        if out:
            return out
    return []


LOCATE = """Below is the auto-transcript of a YouTube video by {channel}: "{title}" ({mins} min), as [mm:ss] lines.
It is YouTube's AUTOMATIC transcript: Hindi/Hinglish gameplay talk is transcribed badly (names and English game words
come out wrong or in Devanagari, a lot of what happens on screen is never said). So also use the description and
chapters, and judge by MEANING (a "taxi" story may be said as "taxi", "टैक्सी", "gaadi", "cab"). Say not-found only
when you are sure the video is about something else.
DESCRIPTION: {desc}
CHAPTERS: {chapters}
A Short is planned with this story: {story}
Find WHERE in the video this story actually happens. Return the 1-3 best moments (start/end in seconds, each 20-60 s)
that show it, and say honestly if the story is not in this video (e.g. the title promises something the video
does not contain, or it happens in a different video).
Return JSON only: {{"found": true, "sure": true, "moments": [{{"start": 0, "end": 0, "what": "what happens there (max 15 words)"}}],
"what_happens": "2 sentences: what really happens in the video about this story", "not_found_reason": ""}}
TRANSCRIPT:
{tx}"""


@timed("finding + scanning clips")
def locate_story(cfg: dict, url: str, title: str, story: str, budget: int = 40000) -> dict:
    """Read the video's own captions (no download, ~0.2 cents of Haiku) and find the minutes where the story
    happens. Raises VideoBlocked when YouTube refuses the video (age-restricted with dead cookies etc.).
    Returns {"found": bool|None, "moments": [...], "what_happens": str, "info": {...}} - found None = no captions."""
    import yt_dlp

    from .. import llm
    from ..discover import cookie_opts
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "noplaylist": True, **cookie_opts()}) as y:
            info = y.extract_info(url, download=False)
            lines = _captions(info, y)
    except Exception as e:  # noqa: BLE001
        msg = str(e).lower()
        if any(w in msg for w in _BLOCK_WORDS):
            raise VideoBlocked("YouTube asks to sign in / confirm age for this video - refresh cookies.txt "
                               "(see README: cookies) or skip it") from None
        raise
    small = {"id": info.get("id"), "title": info.get("title"), "channel": info.get("channel"),
             "duration": info.get("duration"), "heatmap": info.get("heatmap")}
    if not lines:
        return {"found": None, "moments": [], "what_happens": "", "info": small}
    # 20-second chunks; long streams are thinned evenly so the whole video is covered within the budget
    chunks, cur, t0 = [], [], None
    for t, txt in lines:
        if t0 is None:
            t0 = t
        cur.append(txt)
        if t - t0 >= 20:
            chunks.append((t0, " ".join(cur)[:220]))
            cur, t0 = [], None
    if cur:
        chunks.append((t0 or 0.0, " ".join(cur)[:220]))
    total = sum(len(c[1]) + 9 for c in chunks)
    if total > budget:
        step = total / budget
        chunks = [c for i, c in enumerate(chunks) if int(i % max(1, round(step))) == 0]
    tx = "\n".join(f"[{int(t) // 60:02d}:{int(t) % 60:02d}] {c}" for t, c in chunks)[:budget]
    dur = float(info.get("duration") or 0)
    try:
        chap = "; ".join(f"{int(c.get('start_time', 0)) // 60}:{int(c.get('start_time', 0)) % 60:02d} {c.get('title', '')}"
                         for c in (info.get("chapters") or [])[:25]) or "none"
        r, _ = llm.ask_json(cfg, LOCATE.format(channel=info.get("channel", ""), title=info.get("title", ""),
                                               mins=int(dur // 60), story=story, tx=tx, chapters=chap,
                                               desc=str(info.get("description") or "")[:1200]),
                            task="fast", key="found", max_tokens=2400, step="story locator")
    except Exception as e:  # noqa: BLE001
        warn(f"   story locator failed ({str(e)[:80]})")
        return {"found": None, "moments": [], "what_happens": "", "info": small}
    moms = []
    for m in r.get("moments") or []:
        try:
            a, b = float(m["start"]), float(m["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= a < b <= dur + 5:
            moms.append({"start": a, "end": min(b, a + 60), "what": str(m.get("what", ""))[:120]})
    found = bool(r.get("found")) and bool(moms)
    if not found and r.get("sure") is False:
        found = None                        # the transcript was too poor to decide -> let the footage check judge
    return {"found": found, "moments": moms[:3],
            "what_happens": str(r.get("what_happens") or ""), "why_not": str(r.get("not_found_reason") or ""),
            "info": small}
