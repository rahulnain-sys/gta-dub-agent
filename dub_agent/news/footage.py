"""Footage finder: real clips for each story (streams, VODs, gameplay, trailers, interviews), scanned scene by scene.

- YouTube search per topic query (plus any URLs you pass with --footage, incl. Kick VODs).
- Channels found are added to creators.yaml as status: pending (you approve the ones you keep).
- Long streams are not scanned end to end: only the loudest / most action-packed windows are (saves Gemini quota).
- HD is downloaded only for the parts the script actually uses.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import timed, ydl_download
from ..utils import ensure_dir, log, media_duration, read_json, run, warn, write_json

GAMING_WORDS = ("gta", "game", "gaming", "gameplay", "stream", "bgmi", "pubg", "valorant", "minecraft", "fortnite",
                "free fire", "esports", "playstation", "xbox", "nintendo", "steam", "rockstar", "call of duty", "cod",
                "roblox", "speedrun", "twitch", "kick", "live", "scrims", "lan")
ENT_WORDS = ("trailer", "teaser", "movie", "film", "song", "interview", "box office", "series", "netflix", "prime video",
             "bollywood", "hollywood", "actor", "actress", "premiere", "red carpet", "concert", "music video")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (t or "").lower())).strip()


def video_id(url: str) -> str:
    """Stable id for a footage URL: the 11-character YouTube id when there is one, else a safe slug of the URL."""
    m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([0-9A-Za-z_-]{11})", url or "")
    if m:
        return m.group(1)
    slug = re.sub(r"^https?://(www\.)?", "", (url or "").strip())
    return re.sub(r"\W+", "_", slug).strip("_")[-48:] or "video"


def search_footage(topic: dict, cfg: dict, n_pick: int, extra_urls: list[str] | None = None) -> list[dict]:
    from .. import discover as D

    n = cfg.get("news", {})
    depth = int(n.get("footage_search_depth", 12))
    queries = list(topic.get("footage_queries") or [])[:5] or [topic.get("title", "")]
    with ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(lambda q: D._flat(f"ytsearch{depth}:{q}", depth), queries))
    names = [_norm(x) for x in (topic.get("names") or []) if len(_norm(x)) > 2]
    creator = _norm(topic.get("creator") or "")
    gaming = topic.get("category") == "gaming"
    min_s, max_s = float(n.get("footage_min_seconds", 20)), float(n.get("footage_max_hours", 6)) * 3600
    seen, cands = set(), []
    exclude = set(topic.get("_exclude_ids") or [])          # videos our recent Shorts already used
    ev = _norm(topic.get("event") or "")
    generic = {"2026", "2025", "grand", "final", "finals", "day", "stage", "the", "and", "pro", "series", "league",
               "championship", "global", "cup", "official", "live", "esports"}
    ev_words = [w for w in ev.split() if len(w) > 2 and w not in generic]
    promo = ("trailer", "teaser", "promo", "commercial", " ad ", "advert", "launch video", "out now", "official video",
             "music video", "anthem", "reveal", "pre-registration", "pre registration")
    for qi, lst in enumerate(results):
        for rank, e in enumerate(lst):
            vid = e.get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            if vid in exclude:
                continue
            title = e.get("title") or ""
            tl = f" {title.lower()} "
            if ev_words:                 # an esports result: only the event's own match footage, no ads/promos
                if any(p_ in tl for p_ in promo) or not any(w in _norm(title) for w in ev_words):
                    continue
            t = _norm(title + " " + (e.get("channel") or ""))
            dur = e.get("duration") or 0
            if dur and not (min_s <= dur <= max_s):
                continue
            if (e.get("live_status") or "") in ("is_live", "is_upcoming"):
                continue
            name_hits = sum(1 for nm in names if nm and nm in t)
            if names and name_hits == 0:
                continue
            if gaming and not any(w in t for w in GAMING_WORDS) and name_hits < 2:
                continue            # gaming videos stay gaming
            if not gaming and any(w in t for w in ("gameplay", "walkthrough")):
                continue
            views = int(e.get("view_count") or 0)
            score = name_hits * 3 + (1.5 if rank < 3 else 0) + min(views, 5_000_000) / 1_000_000 - qi * 0.2
            ch = _norm(e.get("channel") or e.get("uploader") or "")
            if creator and len(creator) > 2 and (creator in ch or ch and ch in creator):
                score += 8              # the creator's OWN stream/VOD: face + the real moment
            elif creator and any(w in t for w in ("clip", "stream", "live", "vod", "highlights")):
                score += 1.5            # clip channels re-posting the stream
            cands.append({"id": vid, "url": e.get("url") if str(e.get("url", "")).startswith("http")
                          else f"https://www.youtube.com/watch?v={vid}", "title": title,
                          "channel": e.get("channel") or e.get("uploader") or "", "channel_id": e.get("channel_id") or "",
                          "channel_url": e.get("channel_url") or e.get("uploader_url") or "", "duration": dur,
                          "views": views, "score": score})
    cands.sort(key=lambda c: c["score"], reverse=True)
    # Story videos handed over by the topic picker / --footage come first. They used to be added with a broken id
    # ("ttps_www_youtube_com_watch_v_...") and no title/channel, so the SAME video was then found again by the search:
    # downloaded twice, scanned twice (double AI cost), listed twice for the writer, and - because the copy had no
    # channel - missing from the credits and from the creators.yaml permission check.
    picks, have = [], set()
    for u in list(dict.fromkeys(extra_urls or []))[: max(1, n_pick)]:
        vid = video_id(u)
        if vid in have:
            continue
        hit = next((c for c in cands if c["id"] == vid), None)
        if not hit:
            hit = {"id": vid, "url": u, "title": u, "channel": "", "channel_id": "", "channel_url": "",
                   "duration": 0, "views": 0, "score": 99}
            full = D._full(u) if "youtu" in u else None
            if full:
                rec = D._record(full)
                hit.update({"title": rec["title"] or u, "channel": rec["channel"], "channel_id": rec["channel_id"],
                            "channel_url": rec["channel_url"], "duration": rec["duration"], "views": rec["views"]})
        hit = dict(hit, score=99, story_video=True)
        picks.append(hit)
        have.add(vid)
    for c in cands:
        if len(picks) >= max(n_pick, 1):
            break
        if c["id"] not in have:
            picks.append(c)
            have.add(c["id"])
    for p_ in picks:        # search results of collab uploads come without a channel id: needed for credits + permission
        if not (p_.get("channel_id") or p_.get("channel_url")) and "youtu" in p_["url"] and not p_.get("_looked_up"):
            p_["_looked_up"] = True
            full = D._full(p_["url"])
            if full:
                rec = D._record(full)
                p_.update({k: rec[k] for k in ("channel_id", "channel_url") if rec.get(k)})
                p_["channel"] = p_.get("channel") or rec["channel"]
                p_["duration"] = p_.get("duration") or rec["duration"]
    D.report_youtube_errors("footage search")
    if n.get("auto_add_creators", True) and picks:
        from ..config import add_pending_creators
        added = add_pending_creators([{"channel": p["channel"], "channel_id": p["channel_id"],
                                       "channel_url": p["channel_url"], "title": p["title"]} for p in picks
                                      if p.get("channel_id") or p.get("channel_url")])
        if added:
            log(f"   added {len(added)} footage channel(s) to creators.yaml as pending")
    log(f"   footage for '{topic.get('title', '')[:50]}': " + "; ".join(f"{p['channel']}: {p['title'][:40]}" for p in picks))
    return picks


# ------------------------------------------------------------------ preview + scene log

_AI_OFF = {"off": False}


def _note_ai_error(e: Exception) -> None:
    m = str(e)
    if ("429" in m or "RESOURCE_EXHAUSTED" in m) and "All Gemini models failed" in m:
        if not _AI_OFF["off"]:
            warn("   Gemini limit reached for video scanning - using the free local scene finder for the rest of this run")
        _AI_OFF["off"] = True


def local_scenes(proxy, media, item: dict, dur: float) -> list[dict]:
    """No-AI scene log: the loudest / busiest moments (or evenly spaced ones), 8 s each."""
    from ..analysis import excitement
    picks = []
    try:
        hot = excitement(proxy, media / f"{item['id']}_hot.json", dur)
        for h in sorted(hot, key=lambda h: -h["score"]):
            t0 = max(0.0, min(dur - 8, h["t"] - 2))
            if all(abs(t0 - p) >= 10 for p in picks):
                picks.append(t0)
            if len(picks) >= 12:
                break
    except Exception as e:  # noqa: BLE001
        warn(f"   local scene finder failed: {str(e)[:80]}")
    if len(picks) < 4:
        start, end = dur * 0.04, dur * 0.96   # skip intros/outros
        picks += [start + (end - start) * k / 8 for k in range(8)]
    title = item.get("title", "")
    return [{"start": round(t, 2), "end": round(min(dur, t + 8), 2), "score": 6, "focus_x": 0.5,
             "category": "moment", "what": f"moment from '{title[:60]}' ({item.get('channel', '')})",
             "auto": True} for t in sorted(set(round(p, 1) for p in picks)) if t + 3 < dur]


# always useless, whatever score the scan gave them
_JUNK_HARD = ("black screen", "black frame", "end screen", "endscreen", "end card", "watch more", "subscribe button",
              "loading screen", "music by", "a film by", "title card", "closing credits", "end credits")
# useless unless the scan scored the scene as a strong visual
_JUNK_SOFT = ("logo", "credits", "disclaimer", "rating card", "blank", "sponsor")


def tidy_scenes(item: dict) -> dict:
    """Mark the scenes that must never be shown on their own: black frames, logos, credits and YouTube end screens.

    One sample Short showed a blue "WATCH MORE / SUBSCRIBE" end screen for ~20 seconds and another cut to a black
    frame and a studio logo, because every logged scene was treated as usable. Marking (junk=True) instead of
    deleting keeps the scene numbering of scripts that are already written."""
    dur = float(item.get("duration") or 0)
    scenes = item.get("scenes") or []
    tail = min(22.0, dur * 0.09) if 0 < dur <= 20 * 60 else 0.0      # uploads end with an end screen; streams don't
    for sc in scenes:
        what = str(sc.get("what", "")).lower()
        cat = str(sc.get("category", "")).lower()
        score = float(sc.get("score", 5) or 0)
        junk = cat in ("junk", "endscreen", "logo", "credits", "black") or score <= 2.5 \
            or any(w in what for w in _JUNK_HARD) or (score <= 5 and any(w in what for w in _JUNK_SOFT))
        if tail and not sc.get("auto") and float(sc.get("start", 0)) >= dur - tail:
            junk = True
        if dur and float(sc.get("start", 0)) >= dur - 0.5:
            junk = True                     # a time past the end of the video (old scene logs): never usable
        if junk:
            sc["junk"] = True
        else:
            sc.pop("junk", None)
    return item


def usable_scenes(item: dict, min_score: float = 5.0) -> list[dict]:
    """Scenes the editor may choose by itself (best first). Falls back to weaker ones rather than to nothing."""
    scenes = [s for s in (item.get("scenes") or []) if not s.get("junk")]
    good = [s for s in scenes if float(s.get("score", 5) or 0) >= min_score]
    return sorted(good or scenes, key=lambda s: -float(s.get("score", 5) or 0))


def prepare_and_scan(item: dict, cfg: dict, work: Path, topic: dict) -> dict:
    """Small preview download -> scene log (Gemini). Long streams: only the hottest windows are scanned."""
    from .. import brain, llm
    from ..analysis import excitement
    from ..download import chunk_proxy, cut_segment, fetch_proxy, make_proxy

    media = ensure_dir(work / "news_media")
    if item.get("prescanned") and item.get("scenes"):
        return item                                   # a mined moment: already scanned
    max_h = float(cfg.get("news", {}).get("footage_max_hours", 6))
    if float(item.get("duration") or 0) > max_h * 3600:
        warn(f"   skipped {item.get('title', item['url'])[:50]} - a {float(item['duration']) / 3600:.0f} h broadcast is "
             f"too long to download (its best moments come from the moment miner instead)")
        item["scenes"] = []
        return item
    # "_v2": scene logs made before Dec 2026 have wrong times (m:ss labels misread) and must not be reused
    cache = media / f"{item['id']}_scenes_v2.json"
    if cache.exists():
        cached = read_json(cache)
        if cached.get("scenes"):
            item.update(cached)
            return tidy_scenes(item)
    lo = fetch_proxy(item["url"], media, item["id"])
    if not lo:
        import time
        time.sleep(15)          # short network/DNS drop -> one more try
        lo = fetch_proxy(item["url"], media, item["id"])
    if not lo:
        warn(f"   could not download preview of {item['url']}")
        item["scenes"] = []
        return item
    proxy = make_proxy(lo, media)
    dur = media_duration(proxy)
    item["duration"] = dur
    note = (f"This footage is for a NEWS video about: {topic.get('title')} - {topic.get('angle', '')}. "
            "In 'what', describe who is on screen (streamer face-cam reactions count - they are wanted here), "
            "what happens, and any on-screen text. Score = how useful the scene is for THIS story.")
    max_full = float(cfg.get("news", {}).get("scan_full_if_under_min", 25)) * 60
    scenes = []
    if _AI_OFF["off"]:
        pass                    # Gemini daily limit already hit this run -> local scene finder only
    elif dur <= max_full:
        for path, off, length in chunk_proxy(proxy, media, 20 * 60):
            try:
                scenes += llm.scan_video(path, off, length, cfg, note)
            except Exception as e:  # noqa: BLE001
                _note_ai_error(e)
                warn(f"   scan failed: {str(e)[:120]}")
    else:
        hot = excitement(proxy, media / f"{item['id']}_hot.json", dur)
        wins = []
        for h in sorted(hot, key=lambda h: -h["score"])[: int(cfg.get("news", {}).get("stream_windows", 6))]:
            s0 = max(0.0, h["t"] - 45)
            if any(abs(s0 - w) < 90 for w in wins):
                continue
            wins.append(s0)
        if not wins:
            wins = [dur * f for f in (0.1, 0.3, 0.5, 0.7)]
        log(f"   long video ({dur / 60:.0f} min): scanning {len(wins)} high-energy windows only")
        for k, s0 in enumerate(sorted(wins)):
            clip = media / f"{item['id']}_win{k}.mp4"
            cut_segment(proxy, clip, s0, min(dur, s0 + 120), proxy_height=None)
            try:
                scenes += llm.scan_video(clip, s0, min(120, dur - s0), cfg, note)
            except Exception as e:  # noqa: BLE001
                _note_ai_error(e)
                warn(f"   window scan failed: {str(e)[:120]}")
            if _AI_OFF["off"]:
                clip.unlink(missing_ok=True)
                break
            clip.unlink(missing_ok=True)
    if not scenes:
        scenes = local_scenes(proxy, media, item, dur)
        log(f"   AI scan gave nothing - picked {len(scenes)} moment(s) from loudness/motion instead")
    scenes.sort(key=lambda s: s["start"])
    item["scenes"] = scenes
    item["proxy"] = str(proxy)
    tidy_scenes(item)
    write_json(cache, {"scenes": scenes, "duration": dur, "proxy": str(proxy)})
    log(f"   {item['channel'] or item['id']}: {len(scenes)} scene(s) logged")
    return item


# ------------------------------------------------------------------ HD only for what is used

_VIDEO_EXT = (".mp4", ".mkv", ".webm")


def _merge(ranges: list[tuple[float, float]], dur: float, pad: float = 1.5, join: float = 6.0) -> list[list[float]]:
    out: list[list[float]] = []
    for a, b in sorted(ranges):
        a, b = float(int(max(0.0, a - pad))), float(int(min(dur or b + pad, b + pad)) + 1)
        if out and a <= out[-1][1] + join:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _covered(item: dict, a: float, b: float) -> bool:
    return any(s_["start"] <= a + 0.05 and b - 0.05 <= s_["end"] for s_ in item.get("sections") or [])


def _section_file(media: Path, vid: str, start: float) -> Path | None:
    """The file yt-dlp wrote for a section. Matched by the NUMBER in its name: the old prefix match ("_sec_14*")
    also matched "_sec_140.0.mp4" and "_sec_1400.0.mp4"."""
    best, gap = None, 0.75
    for p_ in media.glob(f"{vid}_sec_*"):
        if p_.suffix.lower() not in _VIDEO_EXT:
            continue
        m = re.search(r"_sec_(-?\d+(?:\.\d+)?)$", p_.stem)
        if m and abs(float(m.group(1)) - start) < gap:
            best, gap = p_, abs(float(m.group(1)) - start)
    return best


def ensure_hd(item: dict, ranges: list[tuple[float, float]], cfg: dict, work: Path) -> bool:
    """Footage in the best quality YouTube has (up to news: footage_height, 4K) for every range the edit uses.

    Why 4K for a 1080x1920 Short: only a small part of the wide picture is used. A full-screen 9:16 crop of a 1080p
    video is 608 px wide and gets blown up 1.8x, a facecam about 2.5-3x. If the 4K download fails, the same ranges are
    fetched in 1080p as before, so a shot never loses its own scene because of the higher quality."""
    if not ranges:
        return True
    want = int(cfg.get("news", {}).get("footage_height", 2160))
    if want > 1080 and int(item.get("hd_h") or 0) < want:
        before = {k: item.get(k) for k in ("hd", "sections")}
        item["hd"], item["sections"] = None, []            # older 1080p files don't count as "already there"
        if _fetch(item, ranges, cfg, work, want):
            item["hd_h"] = want
            return True
        item.update(before)
        warn(f"   best-quality download failed for '{str(item.get('title', item.get('id')))[:40]}' - using 1080p")
        want = 1080
    return _fetch(item, ranges, cfg, work, want)


@timed("video downloads + cutting")
def _fetch(item: dict, ranges: list[tuple[float, float]], cfg: dict, work: Path, h: int) -> bool:
    """Short videos: the whole file once (item["hd"]). Longer ones: only the ranges, as section files
    (item["sections"], each {start, end, file}); a later call adds the ranges that are still missing."""
    media = ensure_dir(work / "news_media")
    name = item["id"] if h <= 1080 else f"{item['id']}_q{h}"
    whole = 15 * 60 if h <= 1080 else 90                   # a whole 4K video is gigabytes: cut out the ranges
    full = media / f"{name}_hd.mp4"
    if item.get("hd") and Path(item["hd"]).exists():
        return True
    if full.exists():
        item["hd"] = str(full)
        return True
    dur = float(item.get("duration") or 0)
    if dur > whole and all(_covered(item, max(0.0, a), min(dur, b)) for a, b in ranges) \
            and all(Path(s_.get("file", "")).exists() for s_ in item.get("sections") or []):
        return True                                   # everything needed is already on disk
    import yt_dlp

    from ..discover import cookie_opts

    if h <= 1080:
        fmt = f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}]/bv*[height<={h}]+ba/b"
    else:
        # picture only (the creator's sound is never used), any codec, no HDR (it would come out washed-out)
        fmt = f"bv[height<={h}][dynamic_range=SDR]/bv*[height<={h}][dynamic_range=SDR]/bv*[height<={h}]"
    base = {"quiet": True, "noplaylist": True, "merge_output_format": "mp4", "socket_timeout": 30, "retries": 5,
            "format": fmt, **cookie_opts()}
    from ..kick import is_kick
    try:
        if dur > whole or is_kick(item["url"]):           # a Kick recording is hours long: NEVER the whole file (23 GB)
            from yt_dlp.utils import download_range_func
            item["sections"] = [s_ for s_ in item.get("sections") or [] if Path(s_.get("file", "")).exists()]
            todo = [m for m in _merge(ranges, dur) if not _covered(item, m[0], m[1])]
            if todo:
                opts = dict(base, outtmpl=str(media / f"{name}_sec_%(section_start)s.%(ext)s"),
                            download_ranges=download_range_func(None, [tuple(m) for m in todo]),
                            force_keyframes_at_cuts=True,
                            # YouTube's 4K is .webm, which can't hold H.264: -f matroska overrides the container.
                            # An exact cut has to re-encode: near-lossless (ffmpeg's default threw detail away here)
                            external_downloader_args={"ffmpeg_o": ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "13",
                                                                   "-pix_fmt", "yuv420p"]
                                                      + (["-r", "30", "-f", "matroska"] if h > 1080 else [])})
                from ..kick import cut
                if is_kick(item["url"]):
                    for a, b in todo:
                        cut(item["url"], a, b, media / f"{name}_sec_{a}.mp4", h)
                else:
                    ydl_download(item["url"], opts, 300 if h <= 1080 else 600, "HD sections download")
                for a, b in todo:
                    f = _section_file(media, name, a)
                    if f:
                        try:
                            b = min(b, a + media_duration(f))      # what really arrived
                        except Exception:  # noqa: BLE001
                            pass
                        item["sections"].append({"start": a, "end": b, "file": str(f)})
                item["sections"].sort(key=lambda s_: s_["start"])
            return all(_covered(item, max(0.0, a), min(dur, b)) for a, b in ranges)
        opts = dict(base, outtmpl=str(media / f"{name}_hd.%(ext)s"))
        ydl_download(item["url"], opts, 360, "HD download")
        if not full.exists():
            alt = next((p_ for p_ in media.glob(f"{name}_hd.*") if p_.suffix.lower() in _VIDEO_EXT), None)
            if alt and alt.suffix != ".mp4":
                run(["ffmpeg", "-y", "-v", "error", "-i", str(alt), "-c", "copy", str(full)])
            elif alt:
                full = alt
        if full.exists():
            item["hd"] = str(full)
            return True
        return False
    except Exception as e:  # noqa: BLE001
        warn(f"   HD download failed for {item['url']}: {str(e)[:150]}")
        return False


def download_hd(item: dict, ranges: list[tuple[float, float]], cfg: dict, work: Path) -> Path | None:
    """Kept for older callers: returns the HD file (or the first section file)."""
    ensure_hd(item, ranges, cfg, work)
    if item.get("hd"):
        return Path(item["hd"])
    return Path(item["sections"][0]["file"]) if item.get("sections") else None


def locate(item: dict, t: float, need: float = 0.0, allow_proxy: bool = True) -> tuple[str, float, bool] | None:
    """Map an original-video time to (file, local time, is_hd).

    Returns None when HD sections exist but do not contain t (the old code silently returned the START of the
    nearest section instead = footage from a completely different moment) and the preview copy may not be used."""
    for s_ in item.get("sections") or []:
        if s_["start"] - 0.05 <= t and t + need <= s_["end"] + 0.25 and Path(s_["file"]).exists():
            return s_["file"], max(0.0, t - s_["start"]), True
    if item.get("hd") and Path(item["hd"]).exists():
        return item["hd"], t, True
    if allow_proxy and item.get("proxy") and Path(item["proxy"]).exists():
        return item["proxy"], t, False
    for s_ in item.get("lowres_sections") or []:      # mined moment clip (360p) if the HD download failed
        if s_["start"] - 0.05 <= t and t + need <= s_["end"] + 0.25 and Path(s_["file"]).exists():
            return s_["file"], max(0.0, t - s_["start"]), False
    return None
