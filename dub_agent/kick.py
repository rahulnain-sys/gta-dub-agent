"""Pieces of a Kick stream recording. yt-dlp finds the recording, but hands the whole playlist (thousands of pieces for a 6-hour
stream) to ffmpeg to cut from, and that fails. Here only the ~10-second pieces inside the wanted range are loaded, then cut."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

_LISTS: dict = {}
_INFO: dict = {}


def is_kick(url: str) -> bool:
    return "kick.com/" in (url or "")


def _get(url: str, seconds: float = 40):
    import requests
    err: Exception | None = None
    for k in range(4):
        try:
            r = requests.get(url, timeout=seconds)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(1 + 2 * k)
    raise RuntimeError(f"Kick did not send the video ({str(err)[:120]})")


def read_info(url: str) -> dict:
    """The recording's data. Kick now and then refuses a request (403) and takes the same one a few seconds later;
    it refuses more when asked often, so the answer is kept for 20 minutes."""
    import yt_dlp
    have = _INFO.get(url)
    if have and time.time() - have[0] < 1200:
        return dict(have[1])
    for k in range(4):
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}) as y:
                info = y.extract_info(url, download=False) or {}
            _INFO[url] = (time.time(), info)
            return dict(info)
        except Exception as e:  # noqa: BLE001
            if k == 3 or "403" not in str(e):
                raise
            time.sleep(6 + 8 * k)
    return {}


def pieces(url: str, height: int) -> list[tuple[float, float, str]]:
    """[(start, length, link)] of the best quality up to `height` (links expire: read again after 20 minutes)."""
    have = _LISTS.get((url, height))
    if have and time.time() - have[0] < 1200:
        return have[1]
    info = read_info(url)
    f = sorted((f for f in info.get("formats") or [] if f.get("url") and f.get("height")), key=lambda f: f["height"])
    if not f:
        raise RuntimeError("Kick lists no video for this link (removed, or still live?)")
    best = ([x for x in f if x["height"] <= height] or f[:1])[-1]
    out, t, d = [], 0.0, 0.0
    for ln in _get(best["url"]).text.splitlines():
        if ln.startswith("#EXTINF:"):
            d = float(ln[8:].split(",")[0])
        elif ln and not ln.startswith("#"):
            out.append((t, d, urljoin(best["url"], ln)))
            t += d
    _LISTS[(url, height)] = (time.time(), out)
    return out


def cut(url: str, start: float, end: float, out: Path, height: int, crf: int = 16) -> Path:
    """Exactly start..end of the recording as an .mp4 (its sound is kept: it is only listened to, never used in a Short)."""
    from .utils import run
    want = [p for p in pieces(url, height) if p[0] + p[1] > start and p[0] < end]
    if not want:
        raise RuntimeError("these minutes are not in the Kick recording")
    with ThreadPoolExecutor(4) as ex:
        data = list(ex.map(lambda p: _get(p[2]).content, want))
    raw, tmp = out.with_suffix(".part.ts"), out.with_suffix(".part.mp4")
    try:
        with open(raw, "wb") as fh:
            for d in data:
                fh.write(d)
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, start - want[0][0]):.3f}", "-i", str(raw), "-t", f"{end - start:.3f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp)])
        tmp.replace(out)
    finally:
        raw.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return out
