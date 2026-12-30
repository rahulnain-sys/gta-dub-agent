"""work/news_media holds the source clips downloaded from YouTube (4K, large). Nothing removed them: 100 GB by 30 Dec 2026.

Now, before and after every daily run and with `python -m dub_agent clean`:
  - clips older than `news: media_keep_days` (3) go;
  - is the folder still bigger than `news: media_max_gb` (25), the oldest go until it fits - never those of the last 12 hours.
ONLY video files directly inside work/news_media. Everything else (output, memory, ideas in work/moments) is never touched. A
clip that is needed again is downloaded again.
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..utils import log, warn

VIDEO = {".mp4", ".mkv", ".webm", ".m4a", ".part", ".ytdl", ".temp", ".wav"}
GB = 1024 ** 3


def _files(folder: Path) -> list[tuple[float, int, Path]]:
    """[(last time it was written or created, size, file)], oldest first."""
    out = []
    for p in folder.iterdir():
        try:
            if p.is_symlink() or not p.is_file() or p.suffix.lower() not in VIDEO:
                continue
            s = p.stat()
        except OSError:
            continue
        out.append((max(s.st_mtime, s.st_ctime), s.st_size, p))      # yt-dlp may stamp a file with its upload date
    return sorted(out, key=lambda x: x[0])


def clean_media(cfg: dict, quiet: bool = True) -> float:
    """Returns the GB that were freed. Never raises: a cache that cannot be cleaned must not stop a run."""
    n = cfg.get("news", {})
    days, cap = float(n.get("media_keep_days", 3)), float(n.get("media_max_gb", 25))
    folder = Path(cfg.get("work_dir", "work")) / "news_media"
    freed = 0
    try:
        if folder.is_symlink() or not folder.is_dir():
            files = []
        else:
            files = _files(folder)
        now, left = time.time(), sum(f[1] for f in files)
        for t, size, p in files:
            age = (now - t) / 3600
            old = days > 0 and age > days * 24
            if not old and not (cap > 0 and left > cap * GB and age > 12):
                continue
            try:
                p.unlink()
            except OSError:                                  # still open somewhere: next time
                continue
            left -= size
            freed += size
        if freed or not quiet:
            log(f"   clip cache: {freed / GB:.1f} GB deleted, {left / GB:.1f} GB kept ({folder})")
        free = shutil.disk_usage(folder if folder.is_dir() else Path(cfg.get("work_dir", "work")).resolve().anchor or ".").free
        if free < 10 * GB:
            warn(f"Only {free / GB:.1f} GB free on this disk. Downloads and renders fail when it is full: delete videos you have "
                 "already uploaded from the output folder, or set news: footage_height: 1440 in config.yaml (smaller clips).")
    except Exception as e:  # noqa: BLE001
        warn(f"   clip cache not cleaned ({str(e)[:80]})")
    return freed / GB
