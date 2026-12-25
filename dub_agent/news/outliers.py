"""Outlier ideas: the Shorts that did FAR better than their own channel's normal (views >= 2.5x the channel median).
Their title / hook SHAPE is what the idea writer copies ("<Creator> did X in GTA 6. Twist."), never the topic.

Free: one flat read of each reference channel's Shorts tab with yt-dlp, cached for 12 hours.
"""
from __future__ import annotations

import statistics
import time
from pathlib import Path

from .ytpage import channel_shorts
from ..utils import log, read_json, warn, write_json

# narrator channels about Indian gaming creators (checked 25 Dec 2026)
DEFAULT_REFERENCE = ["@FlagrantGamingHindi", "@MinX-Plainer", "@UnseenTheorist", "@TopNotchbgmi02", "@uniquemic"]


def scan(cfg: dict, per_channel: int = 60, max_age_h: float = 12) -> list[dict]:
    n = cfg.get("news", {})
    cache = Path(cfg["work_dir"]) / "memory" / "outliers.json"
    if cache.exists():
        c = read_json(cache)
        if time.time() - float(c.get("at", 0)) < max_age_h * 3600 and c.get("rows"):
            return c["rows"]
    from ..discover import _flat
    chans = list(n.get("outlier_channels") or n.get("benchmark_channels") or []) + DEFAULT_REFERENCE
    rows = []
    for h in dict.fromkeys(chans):
        ents = [{"id": x["id"], "title": x["title"], "view_count": x["views"]} for x in channel_shorts(h)] \
            or _flat(f"https://www.youtube.com/{h}/shorts", per_channel)
        if ents and sum(1 for e in ents if e.get("view_count")) < len(ents) // 2:
            from .scout import _channel_feed      # free RSS: views of the latest ~15 uploads, never bot-blocked
            rss = {e.get("id"): int(e.get("views") or 0) for e in _channel_feed(h)}
            ents = [dict(e, view_count=rss.get(e["id"]) or e.get("view_count")) for e in ents]
            if sum(1 for e in ents if e.get("view_count")) < len(ents) // 2:
                ents = _with_views(ents)          # read each Short (parallel); needs working cookies
        views = [int(e.get("view_count") or 0) for e in ents if e.get("view_count")]
        if len(views) < 6:
            warn(f"   outliers: could not read the Shorts of {h}")
            continue
        med = max(1.0, statistics.median(views))
        for e in ents:
            v = int(e.get("view_count") or 0)
            if v >= float(n.get("outlier_x", 2.5)) * med and v >= int(n.get("outlier_min_views", 10000)):
                rows.append({"channel": h, "title": e.get("title") or "", "views": v, "x": round(v / med, 1)})
    rows.sort(key=lambda r: -r["x"])
    cache.parent.mkdir(parents=True, exist_ok=True)
    write_json(cache, {"at": time.time(), "rows": rows})
    if rows:
        log(f"   outliers: {len(rows)} Shorts did 2.5x+ their channel's normal; top: "
            + "; ".join(f"{r['title'][:40]} ({r['x']}x)" for r in rows[:3]))
    return rows


class _Quiet:
    def debug(self, *_a):
        pass

    warning = info = error = debug


def _with_views(ents: list[dict]) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor

    import yt_dlp

    from ..discover import cookie_opts

    def one(e):
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
                                   "logger": _Quiet(), **cookie_opts()}) as y:
                i = y.extract_info(f"https://www.youtube.com/shorts/{e['id']}", download=False, process=False) or {}
            return dict(e, view_count=i.get("view_count"), title=e.get("title") or i.get("title"))
        except Exception:  # noqa: BLE001
            return e
    with ThreadPoolExecutor(max_workers=8) as ex:
        return list(ex.map(one, ents))


def brief(cfg: dict, k: int = 15) -> str:
    try:
        rows = scan(cfg)
    except Exception as e:  # noqa: BLE001
        warn(f"   outlier scan skipped ({str(e)[:80]})")
        return ""
    if not rows:
        return ""
    return ("OUTLIER SHORTS (2.5x+ their channel's normal views - copy the title/hook SHAPE, never the topic):\n"
            + "\n".join(f"  {r['x']}x  {r['views']:,}  \"{r['title']}\"" for r in rows[:k]))
