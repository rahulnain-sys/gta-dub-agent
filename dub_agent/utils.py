"""Shared helpers: logging, ffmpeg/ffprobe wrappers, time parsing, audio I/O."""
from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 48000  # internal mixing rate (mono float32)


def log(msg: str) -> None:
    print(f"[dub] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[dub] WARNING: {msg}", flush=True)


def need_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        sys.exit(f"'{name}' was not found on PATH. Install it first (see README).")
    return path


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process AND its children. On Windows a plain kill() can leave ffmpeg stuck inside the GPU driver
    while Python waits forever for its output pipes (that was the 1-hour 'stuck' run) - taskkill /T /F does not."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        else:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(timeout=15)
    except Exception:  # noqa: BLE001
        pass


def run(cmd: list[str], cwd: str | Path | None = None, quiet: bool = True,
        timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run a command; raise with stderr tail on failure (or when it runs longer than timeout seconds).
    Output goes to temp files, not pipes: a killed child can never leave us waiting on a pipe."""
    import tempfile
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        proc = subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, stdout=fo, stderr=fe,
                                stdin=subprocess.DEVNULL)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise RuntimeError(f"Command timed out after {timeout:.0f}s: {' '.join(map(str, cmd[:6]))} ...") from None
        except KeyboardInterrupt:
            _kill_tree(proc)                # Ctrl+C stops ffmpeg too (no hidden ffmpeg left holding the encoder)
            raise
        fo.seek(0)
        fe.seek(0)
        out = fo.read().decode("utf-8", "replace")
        err = fe.read().decode("utf-8", "replace")
    res = subprocess.CompletedProcess(cmd, rc, out, err)
    if rc != 0:
        tail = "\n".join(err.strip().splitlines()[-25:])
        raise RuntimeError(f"Command failed ({rc}): {' '.join(map(str, cmd[:6]))} ...\n{tail}")
    if not quiet and out:
        print(out)
    return res


def run_watched(cmd: list[str], cwd: str | Path | None = None, stall: float = 120.0) -> None:
    """An ffmpeg render that is judged by its PROGRESS, not by a clock: killed when no new frame came for `stall` seconds.
    (A fixed 20-minute limit cost 20 minutes per hang - and failed good renders when the computer had been asleep.)"""
    import tempfile
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryFile() as fe:
        prog = Path(td) / "progress.txt"
        cmd = [str(c) for c in cmd]
        proc = subprocess.Popen([cmd[0], "-progress", str(prog), "-stats_period", "1", *cmd[1:]], cwd=str(cwd) if cwd else None,
                                stdout=subprocess.DEVNULL, stderr=fe, stdin=subprocess.DEVNULL)
        seen, quiet, last = None, 0.0, time.monotonic()
        try:
            while True:
                try:
                    rc = proc.wait(timeout=1.0)
                    break
                except subprocess.TimeoutExpired:
                    pass
                now = time.monotonic()
                step, last = min(now - last, 5.0), now          # a sleeping computer counts as 5 s, not as an hour
                try:
                    fr = re.findall(r"^frame=\s*(\d+)", prog.read_text(errors="replace")[-4000:], re.M)
                except OSError:
                    fr = []
                cur = fr[-1] if fr else None
                quiet = 0.0 if cur != seen else quiet + step
                seen = cur
                if quiet > stall:
                    raise RuntimeError(f"render stuck: no new frame for {stall:.0f}s (at frame {seen or 0})")
        except BaseException:
            _kill_tree(proc)
            raise
        if rc != 0:
            fe.seek(0)
            raise RuntimeError(f"Command failed ({rc}): ffmpeg render\n" + fe.read().decode("utf-8", "replace")[-1500:])


# ------------------------------------------------------------------------- where does the time go?
_CLOCK: dict = {}
_CLOCK_LOCK = threading.Lock()
_CLOCK_TL = threading.local()


def timed(name: str):
    """Decorator: adds up the time spent in this kind of work, without what other timed work inside it takes."""
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            stack = getattr(_CLOCK_TL, "s", None)
            if stack is None:
                stack = _CLOCK_TL.s = []
            stack.append(0.0)
            t0 = time.monotonic()
            try:
                return fn(*a, **k)
            finally:
                full = time.monotonic() - t0
                own = full - stack.pop()
                if stack:
                    stack[-1] += full
                with _CLOCK_LOCK:
                    c = _CLOCK.setdefault(name, [0.0, 0])
                    c[0] += own
                    c[1] += 1
        return inner
    return deco


def time_report() -> str:
    rows = sorted(_CLOCK.items(), key=lambda kv: -kv[1][0])
    return "Where the time went: " + ", ".join(f"{n} {s / 60:.0f} min ({c}x)" for n, (s, c) in rows if s >= 20) if rows else ""


_NET = re.compile(r"ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENETUNREACH|getaddrinfo|name resolution|NameResolution|"
                  r"can.t reach the API|network is unreachable|connection (aborted|reset|refused|error)|unable to connect|"
                  r"fetch failed|Errno 11001|max retries exceeded|check your internet", re.I)
NET_WAIT_MIN = 60.0


def is_net_error(text) -> bool:
    return bool(_NET.search(str(text)))


def online() -> bool:
    for u in ("https://www.youtube.com/generate_204", "https://www.google.com/generate_204"):
        try:
            import requests
            if requests.get(u, timeout=8).status_code < 500:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def wait_online(minutes: float | None = None) -> bool:
    """True as soon as the internet works (at once when it does). Waits up to an hour: a drop at 19:29 on 28 Dec made four
    Shorts fail in 15 minutes, one after the other."""
    if online():
        return True
    end, k = time.monotonic() + 60 * (NET_WAIT_MIN if minutes is None else minutes), 0
    warn("The internet connection is gone. Waiting for it - nothing is lost...")
    while time.monotonic() < end:
        time.sleep(15)
        if online():
            log("   the internet is back - going on")
            return True
        k += 1
        if k % 20 == 0:
            log("   still no internet...")
    return False


def keep_awake(on: bool = True) -> None:
    """Windows: no automatic sleep while a long run is working (the screen may still go dark). Other systems: nothing."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
        except Exception:  # noqa: BLE001
            pass


def ffprobe_json(path: str | Path) -> dict:
    proc = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    return json.loads(proc.stdout)


def media_duration(path: str | Path) -> float:
    info = ffprobe_json(path)
    return float(info["format"]["duration"])


def video_size(path: str | Path) -> tuple[int, int]:
    info = ffprobe_json(path)
    for s in info["streams"]:
        if s.get("codec_type") == "video":
            return int(s["width"]), int(s["height"])
    raise RuntimeError(f"No video stream in {path}")


def has_audio(path: str | Path) -> bool:
    info = ffprobe_json(path)
    return any(s.get("codec_type") == "audio" for s in info["streams"])


def parse_time(value: str | float | int | None) -> float | None:
    """Accept seconds or HH:MM:SS(.ms) / MM:SS."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    value = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return float(value)
    parts = [float(p) for p in value.split(":")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def fmt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def slugify(text: str, max_len: int = 40) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return (text[:max_len].strip("-")) or "short"


def text_hash(*parts: str) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- audio I/O

def load_audio(path: str | Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Decode any audio file to mono float32 at `sr` using ffmpeg."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Could not decode audio {path}: {proc.stderr.decode(errors='replace')[-400:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def save_wav(path: str | Path, samples: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    samples = np.clip(samples, -1.0, 1.0)
    pcm = (samples * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def save_pcm16_as_wav(path: str | Path, pcm_bytes: bytes, sr: int = 24000, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm_bytes)


def trim_silence(samples: np.ndarray, sr: int = SAMPLE_RATE, threshold_db: float = -42.0, pad: float = 0.04) -> np.ndarray:
    """Remove leading/trailing silence that TTS engines often add."""
    if samples.size == 0:
        return samples
    thr = 10 ** (threshold_db / 20)
    idx = np.where(np.abs(samples) > thr)[0]
    if idx.size == 0:
        return samples
    p = int(pad * sr)
    return samples[max(0, idx[0] - p): min(samples.size, idx[-1] + p)]


def change_tempo(path_in: str | Path, path_out: str | Path, factor: float) -> None:
    """Speed speech up/down without changing pitch (ffmpeg atempo, chained for >2x)."""
    filters = []
    f = factor
    while f > 2.0:
        filters.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        filters.append("atempo=0.5")
        f /= 0.5
    filters.append(f"atempo={f:.4f}")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(path_in), "-filter:a", ",".join(filters), str(path_out)])


def read_json(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str | Path, data) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def env(name: str) -> str | None:
    val = os.environ.get(name)
    return val.strip() if val else None


# ---------------------------------------------------------------- video encoder (hardware if available)

_ENCODER_CACHE: dict = {}

ENCODER_ARGS = {
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "{q}", "-b:v", "0"],
    "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "{q}", "-look_ahead", "0"],
    "h264_amf": ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", "{q}", "-qp_p", "{q}"],
    "libx264": ["-c:v", "libx264", "-preset", "{preset}", "-crf", "{q}"],
}


_BAD_FILE = Path(__file__).resolve().parent.parent / "work" / "memory" / "encoder_bad.json"


def mark_encoder_bad(cfg: dict, name: str, why: str = "") -> None:
    """A hardware encoder failed/hung on a real render: use libx264 for the rest of this run AND the next 7 days
    (no more 15-minute waits for a GPU encoder that is broken on this laptop)."""
    import time as _t
    if name == "libx264":
        return
    try:
        _BAD_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(_BAD_FILE.read_text(encoding="utf-8")) if _BAD_FILE.exists() else {}
        data[name] = {"when": _t.time(), "why": why[:200]}
        _BAD_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    cfg.setdefault("performance", {})["encoder"] = "libx264"
    warn(f"{name} is unreliable on this computer - using libx264 (CPU) for the next 7 days. "
         f"To try the GPU again earlier: delete {_BAD_FILE}")


def _recently_bad(name: str) -> bool:
    import time as _t
    try:
        data = json.loads(_BAD_FILE.read_text(encoding="utf-8")) if _BAD_FILE.exists() else {}
        return _t.time() - float(data.get(name, {}).get("when", 0)) < 7 * 86400
    except Exception:  # noqa: BLE001
        return False


def _encoder_works(name: str) -> bool:
    """A REAL test: 2 s of 1080x1920 with an overlay, like our renders - a 256x256 test passed on a laptop whose
    Intel encoder then failed on the actual video."""
    if _recently_bad(name):
        return False
    try:
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2",
             "-f", "lavfi", "-i", "color=c=red@0.5:s=200x200:d=2", "-filter_complex",
             "[0:v][1:v]overlay=40:40,format=yuv420p[v]", "-map", "[v]",
             *[a.replace("{q}", "23").replace("{preset}", "veryfast") for a in ENCODER_ARGS[name]], "-f", "null", "-"],
            timeout=40)
        return True
    except Exception:  # noqa: BLE001
        return False


def video_encoder_args(cfg: dict, quality: int | None = None) -> list[str]:
    """Pick NVIDIA/Intel/AMD hardware encoding when available (3-10x faster), else libx264."""
    want = (cfg.get("performance", {}) or {}).get("encoder", "auto")
    if want not in _ENCODER_CACHE:
        chosen = "libx264"
        if want == "auto":
            for name in ("h264_nvenc", "h264_qsv", "h264_amf"):
                if _encoder_works(name):
                    chosen = name
                    break
        elif want in ENCODER_ARGS and (want == "libx264" or _encoder_works(want)):
            chosen = want
        _ENCODER_CACHE[want] = chosen
        log(f"Video encoder: {chosen}")
    name = _ENCODER_CACHE[want]
    q = int(quality if quality is not None else cfg["video"].get("crf", 20))
    preset = cfg["video"].get("preset", "veryfast")
    return [a.replace("{q}", str(q if name == "libx264" else q + 1)).replace("{preset}", preset)
            for a in ENCODER_ARGS[name]] + ["-pix_fmt", "yuv420p"]


# ------------------------------------------------------------------ downloads that can never hang the run
def _ydl_worker(url: str, opts: dict) -> None:
    import yt_dlp
    with yt_dlp.YoutubeDL(opts) as y:
        y.download([url])


def ydl_download(url: str, opts: dict, seconds: float = 300, what: str = "download") -> None:
    """yt-dlp download in its own process with a hard time limit. When YouTube's player changes and yt-dlp can't
    solve its 'n challenge', downloads crawl at a few KB/s for hours - this stops after `seconds` instead.
    Raises RuntimeError on time-out or failure (callers already handle download errors)."""
    for k in range(3):
        try:
            return _ydl_once(url, opts, seconds, what)
        except RuntimeError:
            if k == 2 or online() or not wait_online():       # the video's own problem - or no internet for an hour
                raise


def _ydl_once(url: str, opts: dict, seconds: float, what: str) -> None:
    import multiprocessing as mp
    opts = dict(opts)
    opts.setdefault("throttledratelimit", 100_000)    # re-extract when YouTube throttles below ~100 KB/s
    p = mp.Process(target=_ydl_worker, args=(url, opts), daemon=True)
    p.start()
    p.join(seconds)
    if p.is_alive():
        p.terminate()
        p.join(10)
        if p.is_alive() and os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        raise RuntimeError(f"{what} took longer than {seconds:.0f}s (YouTube throttling? update yt-dlp: "
                           f"python -m pip install -U \"yt-dlp[default]\") - skipped")
    if p.exitcode != 0:
        raise RuntimeError(f"{what} failed (yt-dlp exit code {p.exitcode})")
