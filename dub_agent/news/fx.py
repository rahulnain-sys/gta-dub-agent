"""Picture + sound helpers for the news Shorts editor (new file, Dec 2026).

- content_box()            finds black bars baked into a trailer so they can be cropped away
- best_frame_time()        picks the sharpest, best-lit frame of a scene (for the cover / thumbnail)
- make_short_thumbnail()   designs a real 1080x1920 thumbnail (was: a darkened video frame with overlapping text)
- sfx()                    whoosh / impact / pop / riser, synthesised with numpy - no asset files needed
                           (a file with the same name in assets/sfx overrides the built-in sound)
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np

from ..utils import SAMPLE_RATE, load_audio, warn

_BOX_CACHE: dict = {}


# --------------------------------------------------------------------------- black bars
def content_box(path, sw: int, sh: int, dur: float | None = None) -> tuple[int, int, int, int] | None:
    """(w, h, x, y) of the real picture when the file has baked-in black bars (2.39:1 trailers inside 16:9), else None.

    Three short samples are measured and the LARGEST box wins, so a dark scene can never make us crop real picture."""
    p = Path(path)
    try:
        key = (str(p), p.stat().st_size, int(p.stat().st_mtime))
    except OSError:
        return None
    if key in _BOX_CACHE:
        return _BOX_CACHE[key]
    if dur is None:
        try:
            from ..utils import media_duration
            dur = media_duration(p)
        except Exception:  # noqa: BLE001
            dur = 30.0
    boxes = []
    for frac in (0.22, 0.5, 0.78):
        t = max(0.0, min(dur - 2.5, dur * frac))
        try:
            err = subprocess.run(["ffmpeg", "-v", "info", "-ss", f"{t:.2f}", "-i", str(p), "-t", "2", "-an",
                                  "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                                 capture_output=True, text=True, errors="replace", timeout=90).stderr
        except Exception:  # noqa: BLE001
            continue
        m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", err)
        if m:
            boxes.append(tuple(int(v) for v in m[-1]))
    box = None
    if boxes:
        w, h, x, y = max(boxes, key=lambda b: b[0] * b[1])
        w, h = min(w, sw - x), min(h, sh - y)
        big_enough = w >= sw * 0.5 and h >= sh * 0.5
        has_bars = w * h <= sw * sh * 0.94 and (sh - h >= sh * 0.06 or sw - w >= sw * 0.06)
        if big_enough and has_bars:
            box = (w - w % 2, h - h % 2, x, y)
    if box is None or box[1] > sh * 0.94 or abs((sh - box[1] - box[3]) - box[3]) > sh * 0.03:
        lb = _letterbox(p, sw, sh, dur)          # subtitles printed INSIDE a bar fool cropdetect
        if lb:
            x, w = (box[2], box[0]) if box else (0, sw)
            box = (w - w % 2, lb[1] - lb[1] % 2, x, lb[0])
    _BOX_CACHE[key] = box
    return box


def _letterbox(path, sw: int, sh: int, dur: float) -> tuple[int, int] | None:
    """(y, height) of the picture between equal black bars at top and bottom, even with subtitles in a bar. A row is
    bar when at least 40 % of it is pure black in EVERY sample - a dark sea or night sky is never pure black."""
    h, w, black = 180, 160, None
    for k in range(8):
        t = max(0.0, min(dur - 0.2, dur * (k + 0.5) / 8))
        try:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf",
                                  f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"],
                                 capture_output=True, timeout=60).stdout
        except Exception:  # noqa: BLE001
            continue
        if len(raw) < w * h:
            continue
        g = np.frombuffer(raw[: w * h], np.uint8).reshape(h, w)
        lvl = np.percentile(g, 40, axis=1)
        black = lvl if black is None else np.maximum(black, lvl)
    if black is None:
        return None
    bar = black <= 3
    top = int(np.argmin(bar)) if bar[0] else 0
    bot = int(np.argmin(bar[::-1])) if bar[-1] else 0
    if min(top, bot) < h * 0.05 or abs(top - bot) > 5 or top + bot > h * 0.5:
        return None
    y = int(round((max(top, bot) + 0.5) * sh / h))
    return y + y % 2, sh - 2 * (y + y % 2)


# --------------------------------------------------------------------------- frame quality
def _gray(path, t: float, vf: str = "") -> np.ndarray | None:
    chain = (vf + "," if vf else "") + "scale=160:90,format=gray"
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(path), "-frames:v", "1",
                              "-vf", chain, "-f", "rawvideo", "-"], capture_output=True, timeout=40).stdout
    except Exception:  # noqa: BLE001
        return None
    if len(raw) != 160 * 90:
        return None
    return np.frombuffer(raw, dtype=np.uint8).reshape(90, 160).astype(np.float32)


def frame_quality(path, t: float, vf: str = "") -> tuple[float, float]:
    """(score, brightness) of one frame. Score rewards sharp, well-lit, contrasty frames; black frames score ~0."""
    g = _gray(path, t, vf)
    if g is None:
        return 0.0, 0.0
    bright = float(g.mean())
    contrast = float(g.std())
    lap = g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    sharp = float(lap.var())
    light = 1.0 if 70 <= bright <= 185 else max(0.05, 1 - abs(bright - 128) / 128)
    return (min(sharp, 2500.0) ** 0.5) * (0.4 + min(contrast, 70.0) / 70.0) * light, bright


def brightness(path, t: float) -> float:
    g = _gray(path, t)
    return float(g.mean()) if g is not None else 128.0


def best_frame_time(path, t0: float, t1: float, n: int = 6, vf: str = "") -> float:
    """Time (in the file) of the best-looking frame between t0 and t1."""
    if t1 - t0 < 0.4:
        return t0
    times = [t0 + (t1 - t0) * (k + 0.5) / n for k in range(n)]
    scored = [(frame_quality(path, t, vf)[0], t) for t in times]
    return max(scored)[1]


# --------------------------------------------------------------------------- fonts + thumbnail
_FONT_HINTS = ("anton", "bebas", "montserrat-black", "montserrat-extrabold", "poppins-black", "poppins-extrabold",
               "poppins-bold", "oswald-bold", "leaguegothic", "impact", "ariblk", "arial black")


def pick_font(cfg: dict, size: int, want: str = ""):
    """Heavy display font for covers/thumbnails: your fonts_dir first, then Windows/mac/Linux system fonts."""
    from PIL import ImageFont

    cands: list[Path] = []
    fd = (cfg.get("captions") or {}).get("fonts_dir")
    pools = [Path(fd)] if fd and Path(fd).exists() else []
    pools += [Path(x) for x in ("C:/Windows/Fonts", "/Library/Fonts", "/System/Library/Fonts/Supplemental",
                                "/usr/share/fonts", str(Path.home() / ".fonts"),
                                str(Path.home() / "AppData/Local/Microsoft/Windows/Fonts")) if Path(x).exists()]
    files: list[Path] = []
    for pool in pools:
        try:
            files += [f for f in pool.rglob("*") if f.suffix.lower() in (".ttf", ".otf")]
        except OSError:
            continue
    hints = ([want.lower().replace(" ", "")] if want else []) + list(_FONT_HINTS)
    for h in hints:
        hh = h.replace(" ", "").replace("-", "")
        cands += [f for f in files if hh in f.stem.lower().replace(" ", "").replace("-", "").replace("_", "")
                  and "italic" not in f.stem.lower()]
    cands += [Path(x) for x in ("C:/Windows/Fonts/ariblk.ttf", "C:/Windows/Fonts/impact.ttf",
                                "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                                "/Library/Fonts/Arial Bold.ttf")]
    for f in cands:
        if f.exists():
            try:
                return ImageFont.truetype(str(f), size)
            except OSError:
                continue
    return ImageFont.load_default()


def split_highlight(text: str) -> list[tuple[str, bool]]:
    """'SPEED NE BOLA *NO*' -> [(SPEED, False), (NE, False), (BOLA, False), (NO, True)] (one entry per word)."""
    out = []
    for k, part in enumerate(re.split(r"\*", text or "")):
        for w in part.split():
            out.append((w, k % 2 == 1))
    return out


def _has_glyph(font, ch: str) -> bool:
    """False when the font draws its 'missing character' box for ch."""
    try:
        a, b = font.getmask(ch), font.getmask("\uffff")
        return not (a.size == b.size and bytes(a) == bytes(b))
    except Exception:  # noqa: BLE001
        return True


def _wrap(words, font, draw, max_w: int, stroke: int):
    lines, cur, cur_w = [], [], 0
    space = draw.textlength(" ", font=font)
    for w, hl in words:
        ww = draw.textlength(w, font=font)
        if cur and cur_w + space + ww > max_w:
            lines.append(cur)
            cur, cur_w = [], 0
        cur.append((w, hl, ww))
        cur_w += (space if len(cur) > 1 else 0) + ww
    if cur:
        lines.append(cur)
    return lines


def make_short_thumbnail(bg, cover_text: str, tag: str, out, cfg: dict, logo=None, accent=(255, 230, 0)) -> Path:
    """1080x1920 thumbnail: bright background frame, bottom gradient, big 2-3 line headline with highlighted key
    words, tag badge, small logo. Text stays inside the area YouTube shows on the channel grid (centre 4:5)."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    W, H = 1080, 1920
    img = Image.open(bg).convert("RGB")
    if img.size != (W, H):
        r = max(W / img.width, H / img.height)
        img = img.resize((int(img.width * r + 0.5), int(img.height * r + 0.5)), Image.LANCZOS)
        x, y = (img.width - W) // 2, (img.height - H) // 2
        img = img.crop((x, y, x + W, y + H))
    img = ImageEnhance.Color(img).enhance(1.22)
    img = ImageEnhance.Contrast(img).enhance(1.10)
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=3))
    # bottom gradient so the headline always reads, whatever the frame
    grad = Image.new("L", (1, H), 0)
    for y in range(H):
        a = 0 if y < 820 else min(1.0, (y - 820) / 620) ** 1.25
        grad.putpixel((0, y), int(232 * a))
    img.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), grad.resize((W, H)))
    draw = ImageDraw.Draw(img)

    words = split_highlight((cover_text or "").upper())
    want = str((cfg.get("news") or {}).get("cover_font") or "")
    font, lines, stroke = None, [], 10
    if words:
        for size in (200, 184, 168, 152, 138, 124, 112, 100, 90):
            font = pick_font(cfg, size, want)
            stroke = max(6, size // 16)
            if any(ch == "₹" for w, _ in words for ch in w) and not _has_glyph(font, "₹"):
                words = [(w.replace("₹", "Rs "), h) for w, h in words]
            lines = _wrap(words, font, draw, W - 150, stroke)
            widest = max(sum(x[2] for x in ln) + draw.textlength(" ", font=font) * (len(ln) - 1) for ln in lines)
            if len(lines) <= 3 and widest <= W - 150:
                break
    bottom = 1560                                   # keep clear of the Shorts title/channel overlay
    if lines and font is not None:
        asc, desc = font.getmetrics()
        lh = int((asc + desc) * 0.94)
        y = bottom - lh * len(lines)
        top_of_text = y
        space = draw.textlength(" ", font=font)
        for ln in lines:
            lw = sum(x[2] for x in ln) + space * (len(ln) - 1)
            x = (W - lw) / 2
            for w, hl, ww in ln:
                draw.text((x + 5, y + 7), w, font=font, fill=(0, 0, 0), stroke_width=stroke, stroke_fill=(0, 0, 0))
                draw.text((x, y), w, font=font, fill=accent if hl else (255, 255, 255),
                          stroke_width=stroke, stroke_fill=(0, 0, 0))
                x += ww + space
            y += lh
    else:
        top_of_text = bottom
    tag = "".join(ch for ch in (tag or "").upper() if ord(ch) < 0x2000).strip()[:14]
    if tag:
        tf = pick_font(cfg, 62, want)
        tw = draw.textlength(tag, font=tf)
        bw, bh = tw + 76, 100
        bx, by = (W - bw) / 2, top_of_text - bh - 34
        draw.rounded_rectangle((bx + 4, by + 6, bx + bw + 4, by + bh + 6), radius=22, fill=(0, 0, 0))
        draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=22, fill=(230, 26, 26))
        tb = draw.textbbox((0, 0), tag, font=tf)
        draw.text((bx + (bw - tw) / 2, by + (bh - (tb[3] - tb[1])) / 2 - tb[1]), tag, font=tf, fill=(255, 255, 255))
    if logo and Path(logo).exists():
        try:
            lg = Image.open(logo).convert("RGBA").resize((132, 132), Image.LANCZOS)
            img.paste(lg, (56, 200), lg)
        except Exception as e:  # noqa: BLE001
            warn(f"   logo not placed on the thumbnail ({str(e)[:60]})")
    out = Path(out)
    img.save(out, quality=93)
    return out


# --------------------------------------------------------------------------- sound effects (synthesised)
def _fade(x: np.ndarray, a: float = 0.004, r: float = 0.02) -> np.ndarray:
    na, nr = int(a * SAMPLE_RATE), int(r * SAMPLE_RATE)
    if x.size > na + nr + 2:
        x[:na] *= np.linspace(0, 1, na, dtype=np.float32)
        x[-nr:] *= np.linspace(1, 0, nr, dtype=np.float32)
    return x


def _lowpass_sweep(noise: np.ndarray, f0: float, f1: float) -> np.ndarray:
    """One-pole low-pass whose cutoff glides from f0 to f1 (gives noise the 'whoosh' movement)."""
    n = noise.size
    fc = np.geomspace(f0, f1, n)
    a = 1 - np.exp(-2 * np.pi * fc / SAMPLE_RATE)
    out = np.empty(n, dtype=np.float32)
    y = 0.0
    for i in range(n):
        y += a[i] * (noise[i] - y)
        out[i] = y
    return out


def _synth(name: str) -> np.ndarray:
    sr = SAMPLE_RATE
    rng = np.random.default_rng(sum(ord(c) for c in name) + 2026)   # same sound every run
    if name == "whoosh":
        n = int(0.38 * sr)
        x = _lowpass_sweep(rng.standard_normal(n).astype(np.float32), 300, 5200)
        env = np.sin(np.linspace(0, np.pi, n)) ** 2.2
        x = x * env
    elif name == "impact":
        n = int(0.42 * sr)
        t = np.arange(n) / sr
        body = np.sin(2 * np.pi * (48 + 60 * np.exp(-t * 26)) * t) * np.exp(-t * 9)
        click = _lowpass_sweep(rng.standard_normal(n).astype(np.float32), 2600, 300) * np.exp(-t * 60) * 0.7
        x = body + click
    elif name == "pop":
        n = int(0.09 * sr)
        t = np.arange(n) / sr
        x = np.sin(2 * np.pi * (520 + 2600 * t) * t) * np.exp(-t * 38)
    elif name == "riser":
        n = int(0.75 * sr)
        t = np.arange(n) / sr
        tone = np.sin(2 * np.pi * (180 * t + (1400 - 180) / (2 * 0.75) * t * t)) * 0.45
        air = _lowpass_sweep(rng.standard_normal(n).astype(np.float32), 500, 7000) * 0.9
        x = (tone + air) * (t / 0.75) ** 2.4
    elif name == "tick":
        n = int(0.03 * sr)
        t = np.arange(n) / sr
        x = np.sin(2 * np.pi * 1900 * t) * np.exp(-t * 160)
    else:
        return np.zeros(1, dtype=np.float32)
    x = np.asarray(x, dtype=np.float32)
    peak = float(np.max(np.abs(x))) or 1.0
    return _fade((x / peak).astype(np.float32))


_SFX_CACHE: dict = {}


def sfx(name: str, cfg: dict) -> np.ndarray:
    """Mono float32 sound at SAMPLE_RATE, peak 1.0. assets/sfx/<name>.(mp3|wav...) wins over the built-in one."""
    if name in _SFX_CACHE:
        return _SFX_CACHE[name]
    x = None
    try:
        from ..audio import _find_file
        f = _find_file((cfg.get("audio") or {}).get("sfx_dir", "assets/sfx"), name)
        if f:
            x = load_audio(f)
            peak = float(np.max(np.abs(x))) or 1.0
            x = (x / peak).astype(np.float32)[: int(2.0 * SAMPLE_RATE)]
    except Exception:  # noqa: BLE001
        x = None
    if x is None or not x.size:
        x = _synth(name)
    _SFX_CACHE[name] = x
    return x
