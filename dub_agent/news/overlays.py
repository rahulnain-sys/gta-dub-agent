"""On-screen graphics of a Short, the way the benchmark channel does them (12 Dec 2026 comparison):

  - SECTION PILL: a small dark rounded pill with a yellow 2-4 word label right above the captions, one per beat
    ("GTA 6 WINS GOTY", "ONE WENT TO ZELDA", "LOST: ART DIRECTION", "MY TAKE", "+ FOLLOW")
  - DATA CARDS at the top: a checklist that ticks items one by one ("GTA 6 WON 3/8"), a meter ("MOST WINS IN ONE
    NIGHT"), a scoreboard (standings / prize money) and a versus poll for the last line ("GTA 6 or ZELDA")

All drawn as ASS vector shapes (libass), text widths measured with the real font file so boxes always fit.
"""
from __future__ import annotations

from functools import lru_cache


from ..config import ROOT

FONT_FILES = {"Montserrat Black": "Montserrat-Black.ttf", "Montserrat ExtraBold": "Montserrat-ExtraBold.ttf",
              "Anton": "Anton-Regular.ttf"}


@lru_cache(maxsize=64)
def _pil_font(name: str, size: int):
    from PIL import ImageFont
    f = ROOT / "assets" / "fonts" / FONT_FILES.get(name, "Montserrat-Black.ttf")
    try:
        return ImageFont.truetype(str(f), size)
    except OSError:
        return None


def text_w(text: str, font: str, size: int) -> float:
    f = _pil_font(font, size)
    if f is None:
        return len(text) * size * 0.68
    return float(f.getlength(text))


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(s: str) -> str:
    return str(s).replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def rrect(x: float, y: float, w: float, h: float, r: float) -> str:
    r = max(0.0, min(r, w / 2, h / 2))
    k = r * 0.5523
    x2, y2 = x + w, y + h
    return (f"m {x + r:.0f} {y:.0f} l {x2 - r:.0f} {y:.0f} b {x2 - r + k:.0f} {y:.0f} {x2:.0f} {y + r - k:.0f} {x2:.0f} {y + r:.0f} "
            f"l {x2:.0f} {y2 - r:.0f} b {x2:.0f} {y2 - r + k:.0f} {x2 - r + k:.0f} {y2:.0f} {x2 - r:.0f} {y2:.0f} "
            f"l {x + r:.0f} {y2:.0f} b {x + r - k:.0f} {y2:.0f} {x:.0f} {y2 - r + k:.0f} {x:.0f} {y2 - r:.0f} "
            f"l {x:.0f} {y + r:.0f} b {x:.0f} {y + r - k:.0f} {x + r - k:.0f} {y:.0f} {x + r:.0f} {y:.0f}")


def circle(cx: float, cy: float, r: float) -> str:
    return rrect(cx - r, cy - r, 2 * r, 2 * r, r)


def tick(x: float, y: float, s: float) -> str:
    """A check mark inside a box of size s at (x, y)."""
    return (f"m {x + s * 0.12:.0f} {y + s * 0.52:.0f} l {x + s * 0.26:.0f} {y + s * 0.38:.0f} l {x + s * 0.42:.0f} "
            f"{y + s * 0.56:.0f} l {x + s * 0.78:.0f} {y + s * 0.16:.0f} l {x + s * 0.92:.0f} {y + s * 0.30:.0f} "
            f"l {x + s * 0.42:.0f} {y + s * 0.84:.0f}")


def styles(font: str) -> str:
    """Extra ASS styles used here (added to the Short's style list)."""
    return (f"Style: Pill,{font},40,&H0000E6FF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1\n"
            f"Style: DcT,{font},40,&H0000E6FF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,4,0,0,0,1\n"
            f"Style: DcI,{font},38,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1\n"
            f"Style: DcR,{font},38,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,6,0,0,0,1\n"
            f"Style: DcC,{font},40,&H00101010,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n")


def _shape(layer: int, t0: float, t1: float, shape: str, col: str, alpha: str = "&H00&", extra: str = "") -> str:
    return (f"Dialogue: {layer},{_ts(t0)},{_ts(t1)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c{col}\\1a{alpha}\\bord0\\shad0"
            f"{extra}}}{shape}{{\\p0}}")


# ------------------------------------------------------------------------------------------------ section pill
def pill(label: str, t0: float, t1: float, cy: float, font: str, W: int = 1080, accent: str = "&H00E6FF&") -> list[str]:
    label = _esc(label.upper())[:28]
    if not label or t1 - t0 < 0.3:
        return []
    size = 40
    tw = text_w(label, font, size) + len(label) * 1.0
    w, h = tw + 56, 66
    x, y = (W - w) / 2, cy - h / 2
    fade = "\\fad(110,90)"
    col = "&H0F0F0F&"
    txt_col = accent
    if label.startswith("+"):                        # "+ FOLLOW": a brand-red pill, white text (the benchmark's ending)
        col, txt_col = "&H5A2BE6&", "&HFFFFFF&"
    return [_shape(5, t0, t1, rrect(x, y, w, h, 16), col, "&H28&", fade),
            f"Dialogue: 6,{_ts(t0)},{_ts(t1)},Pill,,0,0,0,,{{\\pos({W / 2:.0f},{cy:.0f})\\1c{txt_col}{fade}}}{label}"]


# ------------------------------------------------------------------------------------------------ data cards
def _fit(text: str, font: str, size: int, room: float, least: int = 26) -> tuple[str, int]:
    """The whole text in the room it has: smaller letters first, only then "..."  (labels were cut at 20 letters)."""
    while size > least and text_w(text, font, size) > room:
        size -= 2
    while len(text) > 4 and text_w(text, font, size) > room:
        text = text[:-2].rstrip(" .") + "."
    return text, size


ROW = 76                  # one line of a card; readable on a phone


def data_card(dc: dict, t0: float, t1: float, font: str, W: int = 1080, top: float = 200,
              accent: str = "&H00E6FF&", green: str = "&H6CD84A&") -> list[str]:
    """Events for one data card shown t0..t1 at the top of the frame."""
    typ = str(dc.get("type", "")).lower()
    title = _esc(str(dc.get("title") or "").upper())[:60]
    ev: list[str] = []
    if t1 - t0 < 0.8:
        return ev
    pop = "\\fad(140,120)"
    bx, bw = 60.0, W - 120.0
    pad = 34
    title, ts = _fit(title, font, 46, bw - 2 * pad)
    if typ == "versus":
        a, _s1 = _fit(_esc(str(dc.get("a") or "").upper()), font, 40, 360, 30)
        b, _s2 = _fit(_esc(str(dc.get("b") or "").upper()), font, 40, 360, 30)
        if not (a and b):
            return ev
        aw, bw2 = text_w(a, font, 40) + 60, text_w(b, font, 40) + 60
        sep = "VS" if str(dc.get("sep") or "").lower() == "vs" else "or"      # "or" = a question to the viewer
        ow = text_w(sep, font, 30) + 30
        inner = aw + bw2 + ow
        title, ts = _fit(title, font, 38, W - 200)
        bw = max(inner, text_w(title, font, ts) + 20) + 2 * pad
        bx = (W - bw) / 2
        h = 200
        ev.append(_shape(3, t0, t1, rrect(bx, top, bw, h, 22), "&H141414&", "&H20&", pop))
        ev.append(f"Dialogue: 4,{_ts(t0)},{_ts(t1)},DcT,,0,0,0,,{{\\an5\\pos({W / 2:.0f},{top + 52:.0f})\\fs{ts}{pop}}}{title}")
        x0 = (W - inner) / 2
        y0 = top + 98
        ev.append(_shape(4, t0 + 0.15, t1, rrect(x0, y0, aw, 70, 14), accent, "&H00&", pop))
        ev.append(f"Dialogue: 5,{_ts(t0 + 0.15)},{_ts(t1)},DcC,,0,0,0,,{{\\pos({x0 + aw / 2:.0f},{y0 + 36:.0f}){pop}}}{a}")
        ev.append(f"Dialogue: 5,{_ts(t0 + 0.15)},{_ts(t1)},DcI,,0,0,0,,{{\\an5\\pos({x0 + aw + ow / 2:.0f},{y0 + 36:.0f})"
                  f"\\fs30{pop}}}{sep}")
        xb = x0 + aw + ow
        ev.append(_shape(4, t0 + 0.3, t1, rrect(xb, y0, bw2, 70, 14), green, "&H00&", pop))
        ev.append(f"Dialogue: 5,{_ts(t0 + 0.3)},{_ts(t1)},DcC,,0,0,0,,{{\\pos({xb + bw2 / 2:.0f},{y0 + 36:.0f}){pop}}}{b}")
        return ev

    if typ == "checklist":
        items = [_esc(str(x).upper())[:44] for x in (dc.get("items") or []) if str(x).strip()][:6]
        if not items:
            return ev
        try:
            total = int(dc.get("total") or len(items))
        except (TypeError, ValueError):
            total = len(items)
        row = ROW
        h = 96 + row * len(items) + 16
        ev.append(_shape(3, t0, t1, rrect(bx, top, bw, h, 22), "&H141414&", "&H20&", pop))
        ev.append(f"Dialogue: 4,{_ts(t0)},{_ts(t1)},DcT,,0,0,0,,{{\\pos({bx + pad:.0f},{top + 46:.0f})\\fs{ts}{pop}}}{title}")
        step = min(0.9, max(0.35, (t1 - t0 - 0.6) / max(1, len(items))))
        for k, it in enumerate(items):
            ta = t0 + 0.3 + k * step
            if ta >= t1 - 0.2:
                ta = t1 - 0.2
            y = top + 96 + k * row
            ev.append(_shape(4, ta, t1, rrect(bx + pad, y + 6, 38, 38, 8), green, "&H00&", "\\fad(90,0)"))
            ev.append(_shape(5, ta, t1, tick(bx + pad + 4, y + 10, 30), "&HFFFFFF&", "&H00&", "\\fad(90,0)"))
            it, fs = _fit(it, font, 44, bw - 2 * pad - 60)
            ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(t1)},DcI,,0,0,0,,{{\\pos({bx + pad + 56:.0f},{y + 26:.0f})\\fs{fs}\\fad(90,0)}}{it}")
            nt = min(t1, t0 + 0.3 + (k + 1) * step) if k + 1 < len(items) else t1
            ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(nt)},DcR,,0,0,0,,{{\\pos({bx + bw - pad:.0f},{top + 46:.0f})\\1c{accent}}}"
                      f"{k + 1} / {total}")
        return ev

    if typ in ("meter", "scoreboard"):
        rows = [r for r in (dc.get("rows") or []) if isinstance(r, dict) and str(r.get("label") or "").strip()][:5]
        if not rows:
            return ev
        row = ROW
        h = 96 + row * len(rows) + 14
        ev.append(_shape(3, t0, t1, rrect(bx, top, bw, h, 22), "&H141414&", "&H20&", pop))
        ev.append(f"Dialogue: 4,{_ts(t0)},{_ts(t1)},DcT,,0,0,0,,{{\\pos({bx + pad:.0f},{top + 46:.0f})\\fs{ts}{pop}}}{title}")
        vals = []
        for r in rows:
            try:
                vals.append(float(str(r.get("value")).split()[0].replace(",", "")))
            except (TypeError, ValueError, IndexError):
                vals.append(None)
        vmax = max([v for v in vals if v] or [1.0])
        for k, r in enumerate(rows):
            ta = t0 + 0.25 + k * 0.18
            y = top + 98 + k * row
            wide = typ == "meter" and vals[k] is not None and not (vals[k] <= 12 and float(vals[k]).is_integer())
            lab, fs = _fit(_esc(str(r.get("label")).upper()), font, 44, bw * (0.42 if wide else 0.62))
            val = _esc(str(r.get("value") if r.get("value") is not None else ""))[:12]
            ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(t1)},DcI,,0,0,0,,{{\\pos({bx + pad:.0f},{y + 24:.0f})\\fs{fs}\\fad(100,0)}}{lab}")
            if typ == "meter" and vals[k] is not None and vals[k] <= 12 and float(vals[k]).is_integer():
                n = int(vals[k])                         # dots, like the benchmark ("●●●●●●●●● 9")
                x = bx + bw - pad - 40 - n * 30
                for d in range(n):
                    ev.append(_shape(4, ta + d * 0.05, t1, circle(x + d * 30 + 11, y + 24, 11),
                                     accent if k == 0 else "&HFFFFFF&", "&H00&", "\\fad(60,0)"))
                ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(t1)},DcR,,0,0,0,,{{\\pos({bx + bw - pad:.0f},{y + 24:.0f})"
                          f"\\fs44\\1c{accent}\\fad(100,0)}}{val}")
            elif typ == "meter" and vals[k] is not None:
                full = bw * 0.32
                x = bx + bw - pad - 160 - full
                frac = max(0.04, vals[k] / vmax)
                ev.append(_shape(4, ta, t1, rrect(x, y + 10, full * frac, 28, 10), accent if k == 0 else "&HFFFFFF&",
                                 "&H00&", f"\\clip({x:.0f},0,{x:.0f},1920)\\t(0,400,\\clip({x:.0f},0,{x + full:.0f},1920))"))
                ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(t1)},DcR,,0,0,0,,{{\\pos({bx + bw - pad:.0f},{y + 24:.0f})"
                          f"\\fs44\\1c{accent}\\fad(100,0)}}{val}")
            else:
                ev.append(f"Dialogue: 4,{_ts(ta)},{_ts(t1)},DcR,,0,0,0,,{{\\pos({bx + bw - pad:.0f},{y + 24:.0f})"
                          f"\\fs44\\1c{accent}\\fad(100,0)}}{val}")
        return ev
    return ev


def card_height(dc: dict) -> float:
    typ = str(dc.get("type", "")).lower()
    if typ == "versus":
        return 200
    n = len(dc.get("items") or dc.get("rows") or [])
    return 96 + ROW * max(1, n) + 16
