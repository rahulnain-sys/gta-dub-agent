"""Flagrant-style Shorts cover (thumbnail.jpg + the first frame of the video).

What the benchmark channel's covers have that ours didn't (grid screenshot, 12 Dec 2026):
  1. a cinematic, saturated SCENE that shows the story (a trophy on a Vice City street, a polar bear in a jewellery
     store, a hurricane over the city) - not a random frame of a presenter at a podium
  2. the GAME / subject in huge white heavy italic letters ("GTA 6") with a thick black outline
  3. a short hook in a yellow slanted banner ("RED HULK?!", "8 BANKS ROBBED", "THE BIG ONE")
  4. often the creator's real reaction face cut out at the bottom
  5. sometimes a red/yellow circle around the detail the story is about

How we build it:
  background = AI image (Gemini "Nano Banana" image model, ~4 cents) grounded on a real frame of our footage,
               or - without an image model - the sharpest footage frame, graded hard
  text       = drawn here with the bundled Anton font (exact spelling, never AI-garbled)
  face       = the facecam box of the creator's own stream, background removed with rembg when installed,
               otherwise a framed reaction box
"""
from __future__ import annotations

import base64
import io
import re
from pathlib import Path

import requests

from ..config import ROOT
from ..utils import env, log, warn

W, H = 1080, 1920
FONT_DIR = ROOT / "assets" / "fonts"
_OFF_REASON = ""                     # set once the key has no image quota -> no more calls this run
IMAGE_MODELS = ("gemini-3.1-flash-image", "gemini-3.1-flash-image-preview", "gemini-3-pro-image",
                "gemini-3.1-flash-lite-image", "gemini-2.5-flash-image")


# ------------------------------------------------------------------------------------------- AI background
def ai_background(prompt: str, out: Path, cfg: dict, refs: list[Path] | None = None) -> Path | None:
    """One 9:16 image from Gemini's image model. Returns None when there is no key/quota (caller falls back)."""
    n = cfg.get("news", {})
    if str(n.get("cover_ai", "auto")).lower() in ("off", "false", "0", "no"):
        return None
    global _OFF_REASON
    key = env("GEMINI_API_KEY") or env("GOOGLE_API_KEY")
    if not key or not prompt or _OFF_REASON:
        return None
    models = [m for m in ([n.get("cover_image_model")] if n.get("cover_image_model") else []) + list(IMAGE_MODELS) if m]
    full = (f"{prompt}\n\nStyle: a hyper-detailed, cinematic, high-contrast, very saturated vertical 9:16 YouTube "
            "Shorts thumbnail scene, dramatic golden-hour or neon lighting, sharp focus, rich colour, like a AAA game "
            "key art. Leave the upper-middle third fairly calm (a big headline will be placed there). "
            "ABSOLUTELY NO text, letters, numbers, logos, watermarks or UI anywhere in the image. "
            "Do not depict any real, identifiable person (game characters, silhouettes and people seen from behind "
            "are fine).")
    parts = [{"text": full}]
    for r in (refs or [])[:2]:
        try:
            parts.append({"inline_data": {"mime_type": "image/jpeg",
                                          "data": base64.b64encode(Path(r).read_bytes()).decode()}})
        except OSError:
            continue
    if len(parts) > 1:
        parts[0]["text"] += ("\nThe attached frame(s) are real footage of this story: match the game's look, setting "
                             "and colours, but make a new, more dramatic composition.")
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}}}
    for m in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        try:
            r = requests.post(url, params={"key": key}, json=body, timeout=180)
        except Exception as e:  # noqa: BLE001
            warn(f"   cover image ({m}) failed: {str(e)[:80]}")
            continue
        if r.status_code in (404, 400) and "not found" in r.text.lower():
            continue                                   # model name not available for this key -> next one
        if r.status_code != 200:
            if r.status_code in (401, 403, 429):           # key/quota problem: other models won't do better
                _OFF_REASON = f"HTTP {r.status_code}"
                warn(f"   AI cover image not available on your Gemini key (HTTP {r.status_code}: quota/billing - the "
                     "free tier has no image quota). Using real footage frames for covers for the rest of this run. "
                     "This does NOT stop the run. To silence it: config.yaml -> news: cover_ai: off")
                return None
            warn(f"   cover image ({m}) HTTP {r.status_code}: {r.text[:140]}")
            continue
        try:
            for cand in r.json().get("candidates") or []:
                for p in (cand.get("content") or {}).get("parts") or []:
                    d = p.get("inlineData") or p.get("inline_data")
                    if d and d.get("data"):
                        out.write_bytes(base64.b64decode(d["data"]))
                        log(f"   cover scene generated ({m})")
                        return out
        except ValueError:
            pass
        warn(f"   cover image ({m}) returned no picture")
    return None


# ------------------------------------------------------------------------------------------- face cut-out
def face_cutout(frame: Path, box, out: Path) -> tuple[Path, bool] | None:
    """Crop the facecam box; remove its background with rembg when installed. Returns (png, is_cutout)."""
    from PIL import Image
    try:
        img = Image.open(frame).convert("RGB")
        x, y, w, h = (float(v) for v in box)
        X, Y, Wd, Ht = int(x * img.width), int(y * img.height), int(w * img.width), int(h * img.height)
        if Wd < 60 or Ht < 60:
            return None
        crop = img.crop((X, Y, X + Wd, Y + Ht))
    except Exception:  # noqa: BLE001
        return None
    try:
        from rembg import remove                       # optional: pip install rembg onnxruntime
        cut = remove(crop)
        a = cut.getchannel("A")
        if sum(1 for v in a.getdata() if v > 128) > 0.12 * a.width * a.height:
            cut.save(out)
            return out, True
    except Exception:  # noqa: BLE001
        pass
    crop.save(out)
    return out, False


# ------------------------------------------------------------------------------------------- drawing
def _font(name: str, size: int):
    from PIL import ImageFont
    for f in (FONT_DIR / name, Path("C:/Windows/Fonts/impact.ttf"), Path("C:/Windows/Fonts/ariblk.ttf")):
        if f.exists():
            try:
                return ImageFont.truetype(str(f), size)
            except OSError:
                continue
    from .fx import pick_font
    return pick_font({}, size)


def _fit(img, W_: int, H_: int):
    from PIL import Image
    r = max(W_ / img.width, H_ / img.height)
    img = img.resize((int(img.width * r + 0.5), int(img.height * r + 0.5)), Image.LANCZOS)
    x, y = (img.width - W_) // 2, (img.height - H_) // 2
    return img.crop((x, y, x + W_, y + H_))


def _text_layer(text: str, font, fill, stroke: int, max_w: int, shear: float = 0.17):
    """Text on a transparent layer: black outline + hard drop shadow, slanted like italic, trimmed."""
    from PIL import Image, ImageDraw
    d0 = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bb = d0.textbbox((0, 0), text, font=font, stroke_width=stroke)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad = stroke * 3 + int(th * shear) + 20
    lay = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    ox, oy = pad - bb[0], pad - bb[1]
    sh = max(6, stroke)
    d.text((ox + sh, oy + sh), text, font=font, fill=(0, 0, 0, 255), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    d.text((ox, oy), text, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    if shear:
        lay = lay.transform(lay.size, Image.AFFINE, (1, shear, -shear * lay.height / 2, 0, 1, 0), Image.BICUBIC)
    lay = lay.crop(lay.getbbox())
    if lay.width > max_w:
        lay = lay.resize((max_w, int(lay.height * max_w / lay.width)), Image.LANCZOS)
    return lay


def _banner(text: str, font_name: str, max_w: int, fill=(255, 230, 0)):
    """Yellow slanted banner with black italic text (the benchmark's hook strip)."""
    from PIL import Image, ImageDraw
    size = 130
    while size > 50:
        f = _font(font_name, size)
        d0 = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        bb = d0.textbbox((0, 0), text, font=f)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if tw + 120 <= max_w:
            break
        size -= 6
    padx, pady = 46, 26
    bw, bh = tw + padx * 2, th + pady * 2
    lay = Image.new("RGBA", (bw + 40, bh + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    sk = int(bh * 0.22)
    poly = [(sk + 14, 10), (bw + 14, 10), (bw - sk + 14, bh + 10), (14, bh + 10)]
    d.polygon([(x + 10, y + 12) for x, y in poly], fill=(0, 0, 0, 200))                  # shadow
    d.polygon(poly, fill=(*fill, 255), outline=(0, 0, 0, 255), width=7)
    tl = Image.new("RGBA", (tw + 40, th + 40), (0, 0, 0, 0))
    ImageDraw.Draw(tl).text((20 - bb[0], 20 - bb[1]), text, font=f, fill=(12, 12, 12, 255))
    tl = tl.transform(tl.size, Image.AFFINE, (1, 0.17, -0.17 * tl.height / 2, 0, 1, 0), Image.BICUBIC)
    lay.alpha_composite(tl, (14 + padx - 20, 10 + pady - 20))
    return lay


def grade(img):
    from PIL import ImageEnhance, ImageFilter
    img = ImageEnhance.Color(img).enhance(1.35)
    img = ImageEnhance.Contrast(img).enhance(1.15)
    return img.filter(ImageFilter.UnsharpMask(radius=2, percent=80, threshold=3))


def compose(bg: Path, subject: str, hook: str, out: Path, face: tuple[Path, bool] | None = None,
            logo: Path | None = None, accent=(255, 230, 0), center: int | None = None) -> Path:
    """The finished 1080x1920 cover."""
    from PIL import Image, ImageDraw, ImageFilter
    img = grade(_fit(Image.open(bg).convert("RGB"), W, H)).convert("RGBA")
    has_face = bool(face)
    cy = center or (720 if has_face else 700)              # centre of the headline block
    # soft dark halo behind the headline so it reads on any picture
    halo = Image.new("L", (W, H), 0)
    ImageDraw.Draw(halo).ellipse((-200, cy - 380, W + 200, cy + 360), fill=120)
    halo = halo.filter(ImageFilter.GaussianBlur(120))
    img = Image.composite(Image.new("RGBA", (W, H), (0, 0, 0, 255)), img, halo)
    # bottom fade (Shorts UI sits there)
    fade = Image.new("L", (1, H), 0)
    for y in range(H):
        fade.putpixel((0, y), int(200 * max(0.0, (y - 1450) / 470) ** 1.4) if y > 1450 else 0)
    img = Image.composite(Image.new("RGBA", (W, H), (0, 0, 0, 255)), img, fade.resize((W, H)))
    # face first (the headline may overlap its top edge, as on the benchmark covers)
    if face:
        fp, cut = face
        try:
            fi = Image.open(fp).convert("RGBA")
            from PIL import ImageFilter as _F
            if cut:                                   # the benchmark's look: a BIG face, bottom half, cut out
                fi = fi.crop(fi.getbbox() or (0, 0, fi.width, fi.height))
                th = 1000
                fi = fi.resize((int(fi.width * th / fi.height), th), Image.LANCZOS)
                if fi.width > 1080:
                    fi = fi.resize((1080, int(fi.height * 1080 / fi.width)), Image.LANCZOS)
                fi = fi.filter(_F.UnsharpMask(radius=2, percent=90, threshold=2))
                img.alpha_composite(fi, ((W - fi.width) // 2, H - fi.height))
            else:
                bw = 900
                fi = fi.resize((bw, int(fi.height * bw / fi.width)), Image.LANCZOS)
                fi = fi.filter(_F.UnsharpMask(radius=2, percent=90, threshold=2))
                if fi.height > 760:
                    fi = fi.crop((0, 0, bw, 760))
                frame = Image.new("RGBA", (fi.width + 24, fi.height + 24), (*accent, 255))
                frame.alpha_composite(fi, (12, 12))
                frame = frame.rotate(-2.5, expand=True, resample=Image.BICUBIC)
                img.alpha_composite(frame, ((W - frame.width) // 2, H - frame.height - 300))
        except Exception as e:  # noqa: BLE001
            warn(f"   face not placed on the cover ({str(e)[:60]})")
    # headline: subject (white, huge) + hook banner (yellow)
    subject = re.sub(r"\s+", " ", (subject or "").upper()).strip()
    hook = re.sub(r"\s+", " ", (hook or "").upper()).strip()
    blocks = []
    title_w = 900
    if subject:
        size = 300 if len(subject) <= 7 else 250 if len(subject) <= 10 else 200 if len(subject) <= 14 else 160
        lay = _text_layer(subject, _font("Anton-Regular.ttf", size), (255, 255, 255, 255), max(9, size // 22), 980)
        k = min(960 / lay.width, 400 / lay.height)          # fill the width like the benchmark ("GTA 6" ~85 %)
        lay = lay.resize((int(lay.width * k), int(lay.height * k)), Image.LANCZOS)
        title_w = lay.width
        blocks.append(lay)
    if hook:
        ban = _banner(hook, "Anton-Regular.ttf", 1020, accent)
        want = min(1020, max(int(title_w * 0.95), 640))
        if ban.width < want:
            want = min(want, int(ban.width * 250 / ban.height))
            ban = ban.resize((want, int(ban.height * want / ban.width)), Image.LANCZOS)
        blocks.append(ban)
    total_h = sum(b.height for b in blocks) - (40 if len(blocks) == 2 else 0)
    y = int(cy - total_h / 2)
    for k, b in enumerate(blocks):
        img.alpha_composite(b, ((W - b.width) // 2, y))
        y += b.height - 40
    if logo and Path(logo).exists():
        try:
            lg = Image.open(logo).convert("RGBA").resize((118, 118), Image.LANCZOS)
            img.alpha_composite(lg, (52, 170))
        except Exception:  # noqa: BLE001
            pass
    img.convert("RGB").save(out, quality=93)
    return out


TEXT_END = 430                       # the two lines end here; pushed pictures begin just above


def clean(bg: Path, top: str, punch: str, out: Path, logo: Path | None = None, accent=(255, 230, 0), push: bool = True,
          face: tuple[Path, bool] | None = None) -> Path:
    """The picture is the cover; two short lines stand above it and never on a face.
    2 Jan 2027: The Gaming Kaand changed to this kind of cover (and to one-moment stories) and its typical Short went from 1.9K to
    6K views; ours had giant words across the middle of the picture, on top of the face or the action.
    push = the picture starts under the words (always safe). face (facecam crop) = face under the words, the scene below it."""
    from PIL import Image, ImageDraw, ImageFilter, ImageStat
    src = Image.open(bg).convert("RGB")
    light = ImageStat.Stat(src.convert("L")).mean[0]
    if light < 95:                                          # night scenes vanish at thumb size
        g = max(0.62, light / 95)
        src = src.point([int(255 * (v / 255) ** g + 0.5) for v in range(256)] * 3)
    y0 = TEXT_END - 70 if push or face else 0
    img = Image.new("RGB", (W, H), (12, 12, 16))
    if y0:                                                  # behind the words: the same picture, soft and dark
        img.paste(_fit(src, W, H).filter(ImageFilter.GaussianBlur(50)).point(lambda v: int(v * 0.45)), (0, 0))
    if face:
        f = Image.open(face[0]).convert("RGB")
        fh = min(int(W * f.height / f.width), 800)
        f = _fit(f, W, fh).filter(ImageFilter.UnsharpMask(radius=2, percent=90, threshold=2))
        img.paste(grade(_fit(src, W, H - y0 - fh - 8)), (0, y0 + fh + 8))
        ImageDraw.Draw(img).rectangle((0, y0 + fh, W, y0 + fh + 8), fill=(255, 255, 255))
        img.paste(f, (0, y0))
    elif y0:                                                # keep the upper part (heads), lose some floor
        r = W / src.width
        p = src.resize((W, int(src.height * r + 0.5)), Image.LANCZOS) if src.height * r >= H - y0 else _fit(src, W, H - y0)
        img.paste(grade(p.crop((0, 0, W, H - y0))), (0, y0))
    else:
        img.paste(grade(_fit(src, W, H)), (0, 0))
    # dark fade behind the words, running out just below them; a light one where the Shorts buttons are
    fade = Image.new("L", (1, H), 0)
    end = 420 if y0 else 560
    for y in range(H):
        a = 205 if y < 250 else 205 * max(0.0, 1 - (y - 250) / (end - 250)) if y < end else 170 * max(0.0, (y - 1560) / 360) if y > 1560 else 0
        fade.putpixel((0, y), int(a))
    img.paste((0, 0, 0), (0, 0, W, H), fade.resize((W, H)))
    d = ImageDraw.Draw(img)

    def fit(text, big, small, room):
        for size in range(big, small - 1, -4):
            f = _font("Montserrat-Black.ttf", size)
            if d.textlength(text, font=f) <= room:
                break
        return f, d.textbbox((0, 0), text, font=f)
    top, punch = re.sub(r"\s+", " ", top or "").strip(), re.sub(r"\s+", " ", punch or "").strip().upper()
    y = 166
    if top:
        f, b = fit(top, 92, 48, 960)
        x = (W - (b[2] - b[0])) / 2 - b[0]
        d.text((x + 4, y - b[1] + 5), top, font=f, fill=(0, 0, 0), stroke_width=7, stroke_fill=(0, 0, 0))
        d.text((x, y - b[1]), top, font=f, fill=(255, 255, 255), stroke_width=5, stroke_fill=(0, 0, 0))
        y += b[3] - b[1] + 26
    if punch:
        f, b = fit(punch, 104, 52, 900)
        tw, th = b[2] - b[0], b[3] - b[1]
        x0, x1, h = (W - tw) / 2 - 34, (W + tw) / 2 + 34, th + 46
        d.rounded_rectangle((x0 + 5, y + 8, x1 + 5, y + h + 8), radius=20, fill=(0, 0, 0))
        d.rounded_rectangle((x0, y, x1, y + h), radius=20, fill=accent)
        d.text((x0 + 34 - b[0], y + 23 - b[1]), punch, font=f, fill=(12, 12, 12))
    if logo and Path(logo).exists():
        try:
            lg = Image.open(logo).convert("RGBA").resize((92, 92), Image.LANCZOS)
            img.paste(lg, (36, 48), lg)
        except Exception:  # noqa: BLE001
            pass
    img.save(out, quality=94)
    return out


def pick_by_eye(variants: list[Path], title: str, cfg: dict) -> int:
    """Claude looks at all cover variants at thumb size, next to each other, and picks the one people tap."""
    from PIL import Image, ImageDraw, ImageFont

    from .. import llm
    if len(variants) < 2:
        return 0
    w, h = 270, 480
    sh = Image.new("RGB", (w * len(variants), h + 40), (15, 15, 15))
    try:
        font = ImageFont.load_default(size=28)
    except Exception:  # noqa: BLE001  (old Pillow)
        font = None
    for k, p in enumerate(variants):
        sh.paste(Image.open(p).convert("RGB").resize((w, h)), (k * w, 40))
        ImageDraw.Draw(sh).text((k * w + 120, 4), str(k + 1), fill=(255, 230, 0), font=font)
    b = io.BytesIO()
    sh.save(b, "JPEG", quality=90)
    try:
        r, _ = llm.ask_json(cfg, f"""These are {len(variants)} covers for one Hindi gaming Short, at phone size: "{title}".
You scroll the Shorts grid of a channel. Which ONE do you tap? Look for: one clear subject, a face with strong emotion or
one strange object, words read in half a second, high contrast, a question you want answered.
Reject (score under 4): the same person pasted twice, text over eyes, mouth, head or the thing the story is about, a cut-off face, an unreadable or empty dark
picture, a picture that has nothing to do with the title, a misspelt or cut word.
Return JSON only: {{"scores": [1-10 for each cover, in order], "best": 1, "why": "max 12 words"}}""",
                            task="script", images=[b.getvalue()], key="best", max_tokens=600, step="cover jury")
        k = int(r["best"]) - 1
        sc = r.get("scores") or []
        if 0 <= k < len(variants):
            log(f"   cover jury: variant {k + 1} of {len(variants)}"
                + (f" ({sc[k]}/10)" if k < len(sc) else "") + f" - {str(r.get('why', ''))[:70]}")
            return k
    except llm.CreditsExhausted:
        raise
    except Exception as e:  # noqa: BLE001
        warn(f"   cover jury skipped ({str(e)[:80]})")
    return 0


def split_cover(script: dict) -> tuple[str, str]:
    """(subject, hook) from the script; old scripts only have cover_text -> best guess."""
    subj = str(script.get("cover_subject") or "").strip()
    hook = str(script.get("cover_hook") or "").strip()
    if subj or hook:
        return subj, hook
    ct = str(script.get("cover_text") or script.get("thumbnail_text") or "").replace("*", "").strip()
    words = ct.split()
    if len(words) <= 2:
        return ct, ""
    return " ".join(words[:2]), " ".join(words[2:6])


def to_jpeg(path: Path) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.open(path).convert("RGB").save(b, "JPEG", quality=88)
    return b.getvalue()
