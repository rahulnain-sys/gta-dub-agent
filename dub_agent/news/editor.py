"""Audio-led editor: narration first (few TTS calls, pauses squeezed out), then the footage is cut to the voice.

Long video: 1920x1080, chapter cards, captions, source credits.  Short: 1080x1920, cover, word captions, cards.
Raw beats play the original clip audio (max 10 s) with no narration.

Rebuilt Dec 2026 (see CHANGES in the hand-over document). What is different for Shorts:
- shots are PLANNED first, then HD is fetched for exactly those shots (before: only the first seconds of each beat were
  in HD; the rest fell back to a blurry 360p preview, or - for long streams - to footage from a different moment)
- logos, black frames, credits and YouTube end screens are never shown; a used-up scene hands over to the next best
- black bars baked into trailers are cropped away; the face-on-top layout is used only when a facecam really exists
- the cover is clean (no captions/cards underneath, logo off the face) and a designed thumbnail.jpg is written
- pacing: a new shot every ~3 s with slow zoom / punch-in, a short pause + riser before the twist, subtle sound design
- captions can follow the real voice (news/sync.py, optional) and are hidden under the cover
- no frozen end card: the question + subscribe pill sit on the moving footage, so the Short loops
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

from .. import audio as A
from ..config import ROOT
from ..captions import _esc, _ovr_color, _ts, build_ass
from ..render import _filter_path, make_thumbnail
from ..utils import (env, SAMPLE_RATE, ensure_dir, load_audio, log, media_duration, read_json, run, run_watched, timed, save_wav,
                     slugify, video_encoder_args, video_size, warn, write_json, mark_encoder_bad)
from ..voices import synth_lines
from concurrent.futures import ThreadPoolExecutor
from . import footage as F
from . import overlays as OV
from . import fx as FX
from . import sync as S

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
FPS = 30

STYLE_SHORT = ("high-energy Hindi YouTube storyteller talking to a friend, never a news reader. The FIRST sentence is "
               "the hook: punchy, a little shocked, fast. Then clear and conversational, leaning on names and numbers. "
               "Right before the twist drop the voice for one beat, then hit the twist hard. Finish on a playful, "
               "rising question. A last sentence about subscribing is thrown in lightly, quick and with a smile, never like an advert. Keep it moving, no long pauses")
CONDENSED = ("anton", "bebas", "oswald", "league", "impact")


def _bmp(text) -> str:
    """Text that every caption font can draw (emoji and other astral/symbol characters removed)."""
    return "".join(ch for ch in str(text or "") if ord(ch) < 0x2000 or ch == "₹").strip()


def _profile(cfg: dict, fmt: str) -> dict:
    import copy

    c = copy.deepcopy(cfg)
    n = c.get("news", {})
    if fmt == "long":
        c["video"].update({"width": 1920, "height": 1080})
        c["captions"].update({"size": int(n.get("long_caption_size", 58)), "position_from_bottom": 70,
                              "words_per_chunk": 5, "title_size": 70, "title_margin": 120, "credit_margin": 30,
                              "enabled": bool(n.get("long_captions", True)), "show_credit": False})
    else:
        c["video"].update({"width": 1080, "height": 1920})
        c["captions"].update({"size": int(n.get("short_caption_size", 100)),
                              "position_from_bottom": int(n.get("short_caption_bottom", 590)),
                              "words_per_chunk": int(n.get("short_caption_words", 2)), "title_size": 64,
                              "title_margin": 210, "credit_margin": 120, "enabled": True, "show_credit": False})
        if n.get("caption_font"):
            c["captions"]["font"] = str(n["caption_font"])
    bundled = ROOT / "assets" / "fonts"
    if not c["captions"].get("fonts_dir") and bundled.exists():
        c["captions"]["fonts_dir"] = str(bundled)      # Anton + Montserrat ship with the agent now
    return c


def _squeeze_pauses(src: Path, out: Path, cfg: dict, speed: float = 1.0) -> None:
    """Shorten every pause longer than ~0.35 s to 0.15 s, apply the narration speed and the voice polish."""
    flt = ("silenceremove=start_periods=1:start_threshold=-45dB:stop_periods=-1:stop_duration=0.35:"
           "stop_threshold=-45dB:stop_silence=0.15")
    if abs(speed - 1.0) > 0.01:
        flt += f",atempo={speed:.3f}"
    if cfg.get("news", {}).get("voice_polish", True):
        # broadcast-style clarity: cut rumble, gentle compression, a little presence, no harsh 's'
        flt += (",highpass=f=75,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2,"
                "equalizer=f=3200:t=q:w=1.2:g=2.5,equalizer=f=7500:t=q:w=2:g=-2")
    try:
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", flt, "-ar", str(SAMPLE_RATE), "-ac", "1", str(out)])
    except Exception:  # noqa: BLE001
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ar", str(SAMPLE_RATE), "-ac", "1", str(out)])


def _rrect(x: float, y: float, w: float, h: float, r: float) -> str:
    """ASS drawing path of a rounded rectangle."""
    x2, y2 = x + w, y + h
    return (f"m {x + r:.0f} {y:.0f} l {x2 - r:.0f} {y:.0f} b {x2:.0f} {y:.0f} {x2:.0f} {y:.0f} {x2:.0f} {y + r:.0f} "
            f"l {x2:.0f} {y2 - r:.0f} b {x2:.0f} {y2:.0f} {x2:.0f} {y2:.0f} {x2 - r:.0f} {y2:.0f} "
            f"l {x + r:.0f} {y2:.0f} b {x:.0f} {y2:.0f} {x:.0f} {y2:.0f} {x:.0f} {y2 - r:.0f} "
            f"l {x:.0f} {y + r:.0f} b {x:.0f} {y:.0f} {x:.0f} {y:.0f} {x + r:.0f} {y:.0f}")


def _hl(text: str, colour: str = "&H00E6FF&") -> str:
    """*word* -> highlight colour; the rest white."""
    out = _esc(text)
    return re.sub(r"\*([^*]+)\*", lambda m: "{\\c" + colour + "}" + m.group(1) + "{\\c&HFFFFFF&}", out).replace("*", "")


def _logo_file(cfg: dict):
    from ..config import ROOT
    for c in [cfg.get("news", {}).get("logo"), "assets/brand/logo.png"]:
        if c and (ROOT / c).exists():
            return ROOT / c
    return None


def _pauses(wav: Path) -> list[float]:
    """Middle of every short pause (sentence gap) in a voice take, in seconds."""
    import subprocess
    try:
        err = subprocess.run(["ffmpeg", "-v", "info", "-i", str(wav), "-af", "silencedetect=n=-38dB:d=0.09",
                              "-f", "null", "-"], capture_output=True, text=True, timeout=120).stderr
    except Exception:  # noqa: BLE001
        return []
    out, start = [], None
    for line in err.splitlines():
        if "silence_start:" in line:
            try:
                start = float(line.split("silence_start:")[1].split()[0])
            except ValueError:
                start = None
        elif "silence_end:" in line and start is not None:
            try:
                end = float(line.split("silence_end:")[1].split("|")[0])
                out.append((start + end) / 2)
            except ValueError:
                pass
            start = None
    return out


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _cam_box(cam, sw: int, sh: int):
    """Facecam box [x, y, w, h] (fractions) -> pixel box, or None if it looks wrong."""
    try:
        x, y, w, h = (float(v) for v in cam)
    except Exception:  # noqa: BLE001
        return None
    if not (0.05 <= w <= 0.7 and 0.05 <= h <= 0.7 and 0 <= x <= 1 - w + 0.02 and 0 <= y <= 1 - h + 0.02):
        return None
    return _even(x * sw), _even(y * sh), _even(w * sw), _even(h * sh)


def _stack_filter(sw: int, sh: int, focus_x: float, box) -> str:
    """Streamer layout for Shorts: the person on top, the game below (what the viral clip channels do)."""
    W, H = 1080, 1920
    fx = float(focus_x if focus_x is not None else 0.5)
    cx, cy, cw, ch = box
    up = min(cy, _even(ch * 0.08))              # detected webcam boxes tend to start at the forehead
    cy, ch = cy - up, ch + up
    top_h = 760
    top = (f"crop={min(cw, sw - cx)}:{min(ch, sh - cy)}:{cx}:{cy},"
           f"scale={W}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,"
           f"crop={W}:{top_h}:(iw-{W})/2:(ih-{top_h})*0.12")        # keep the top: eyes and hair were cut off
    bot_h = H - top_h
    gw = min(sw, _even(sh * W / bot_h))
    gx = int(min(max(fx * sw - gw / 2, 0), max(0, sw - gw)))
    if gx < cx + cw and gx + gw > cx:                # his webcam would be in the game half as well: move beside it
        side = [x for x in (cx + cw, cx - gw) if 0 <= x <= sw - gw]
        if side:
            gx = _even(min(side, key=lambda x: abs(x - gx)))
    return (f"split=2[t][g];[t]{top},setsar=1[top];[g]crop={gw}:{sh}:{gx}:0,scale={W}:{bot_h}:flags=lanczos,setsar=1[bot];"
            f"[top][bot]vstack=inputs=2,setsar=1")


def _layout_filter(fmt: str, sw: int, sh: int, focus_x: float, cfg: dict, cam=None) -> tuple[str, bool]:
    """Filter that turns one source frame into the output frame. Returns (filter, is_stacked).

    The face-on-top layout now needs a REAL facecam box. It used to be switched on for any footage whose title
    contained a name from the topic ("Iron Man", "Maatrubhumi"...), which showed trailers twice on one screen."""
    W, H = (1920, 1080) if fmt == "long" else (1080, 1920)
    n = cfg.get("news", {})
    mode = n.get("short_layout", "crop") if fmt == "short" else "fit"
    box = _cam_box(cam, sw, sh) if cam else None
    if fmt == "short" and box and sw / sh > 1.2 and n.get("stack_facecam", True):
        return _stack_filter(sw, sh, focus_x, box), True
    if fmt == "short" and mode == "crop" and sw / sh > 0.7:
        cw = min(sw, int(round(sh * W / H / 2)) * 2)
        x = int(min(max(float(focus_x if focus_x is not None else 0.5) * sw - cw / 2, 0), max(0, sw - cw)))
        return f"crop={cw}:{sh}:{x}:0,scale={W}:{H}:flags=lanczos,setsar=1", False
    # fit with blurred background (handles vertical clips in long videos and wide clips in blurfill shorts)
    return (f"split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2,"
            f"eq=brightness=-0.08[bg];[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"), False


_SIZE: dict = {}
_DUR: dict = {}


def _size(f) -> tuple[int, int]:
    if str(f) not in _SIZE:
        _SIZE[str(f)] = video_size(f)
    return _SIZE[str(f)]


def _dur(f) -> float:
    if str(f) not in _DUR:
        _DUR[str(f)] = media_duration(f)
    return _DUR[str(f)]


def _frame_chain(f, scene: dict, fmt: str, cfg: dict) -> tuple[str, bool]:
    """Everything that happens to a source frame before motion/grade: bar crop + layout. Returns (filter, stacked)."""
    sw, sh = _size(f)
    fx = float(scene.get("focus_x", 0.5) if scene.get("focus_x") is not None else 0.5)
    cam = scene.get("facecam")
    pre = ""
    box = FX.content_box(f, sw, sh, _dur(f)) if cfg.get("news", {}).get("crop_black_bars", True) else None
    cb = scene.get("clean_box")
    if not box and cb and not cam:      # crop away sponsor banners / chat boxes / tickers on the edges
        try:
            x0, y0, w0, h0 = (float(v) for v in cb)
            if 0.45 <= w0 * h0 < 0.97 and w0 > 0.3 and h0 > 0.3:
                box = (int(w0 * sw) // 2 * 2, int(h0 * sh) // 2 * 2, int(x0 * sw), int(y0 * sh))
        except Exception:  # noqa: BLE001
            box = None
    if box:
        w, h, x, y = box
        pre = f"crop={w}:{h}:{x}:{y},"
        fx = min(max((fx * sw - x) / w, 0.0), 1.0)
        if cam:
            try:
                cx, cy, cw, ch = (float(v) for v in cam)
                cam = [(cx * sw - x) / w, (cy * sh - y) / h, cw * sw / w, ch * sh / h]
            except Exception:  # noqa: BLE001
                cam = None
        sw, sh = w, h
    flt, stacked = _layout_filter(fmt, sw, sh, fx, cfg, cam)
    return pre + flt, stacked


def _card_frame(out: Path, fmt: str, footage: list[dict]) -> Path:
    """Background for text cards: a blurred frame from the footage, or a dark gradient."""
    W, H = (1920, 1080) if fmt == "long" else (1080, 1920)
    for it in footage:
        src = it.get("hd") or it.get("proxy")
        if src and Path(src).exists():
            try:
                t = max(1.0, media_duration(src) * 0.3)
                run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.1f}", "-i", str(src), "-frames:v", "1",
                     "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:3,"
                            f"eq=brightness=-0.25", str(out)])
                return out
            except Exception:  # noqa: BLE001
                continue
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"gradients=s={W}x{H}:c0=0x101030:c1=0x401020:d=1",
         "-frames:v", "1", str(out)])
    return out


def _scene_lookup(footage: list[dict], script: dict | None = None, fmt: str = "short") -> dict:
    """ref ("v2#5") -> (video index, scene), with the SAME numbering the script was written with.
    New scripts (ref_scheme "stable"): every scene of a video numbered by time - see writer.stable_refs.
    Older scripts: position among the best N scenes, N = what the writer showed (14 for a Short, 40 for a long
    video). The editor used 40 for both, so a Short whose videos had more than 14 scenes got the wrong clips."""
    from .writer import REF_SCHEME, stable_refs
    if (script or {}).get("ref_scheme") == REF_SCHEME:
        return stable_refs(footage)
    n = 14 if fmt == "short" else 40
    refs = {}
    for vi, it in enumerate(footage):
        for sj, sc in enumerate(sorted(sorted(it.get("scenes") or [], key=lambda s: -float(s.get("score", 0)))[:n],
                                       key=lambda s: s["start"])):
            refs[f"v{vi + 1}#{sj + 1}"] = (vi, sc)
    return refs


# ------------------------------------------------------------------------------------------------ timeline
def _take_layout(idx: list[int], beats: list[dict], sq: Path, dur: float, cfg: dict):
    """Where each beat sits inside one voice take.
    Returns (bounds, safe, words_per_beat, spans_per_beat or None, matched_share).
    bounds[k] = start of beat k (bounds[-1] = dur); safe[k] = the audio may be cut there (it is a real pause)."""
    texts = [(beats[j].get("speak") or beats[j]["narration"]) for j in idx]
    words = [t.split() for t in texts]
    flat = [w for ws in words for w in ws]
    heard = S.heard_words(sq, cfg)
    if heard and flat:
        spans, matched = S.align(flat, heard, dur)
        if matched >= 0.3:
            per, i = [], 0
            for ws in words:
                per.append(spans[i:i + len(ws)])
                i += len(ws)
            bounds, safe = [0.0], [False]
            for k in range(1, len(words)):
                a = per[k - 1][-1][1] if per[k - 1] else bounds[-1]
                b = per[k][0][0] if per[k] else a
                mid = (a + b) / 2 if b >= a else a
                bounds.append(min(max(mid, bounds[-1] + 0.2), dur))
                safe.append(b - a >= 0.05)
            bounds.append(dur)
            safe.append(True)
            return bounds, safe, words, per, matched
    # estimate: share of the take = share of what is actually SPOKEN, every boundary snapped to a real pause
    weights = [max(1, len(t.replace(" ", ""))) for t in texts]
    tot = sum(weights)
    pauses = _pauses(sq)
    bounds, safe, acc = [0.0], [False], 0.0
    for w in weights[:-1]:
        acc += dur * w / tot
        near = [m for m in pauses if abs(m - acc) <= 1.6 and m > bounds[-1] + 0.6]
        if near:
            bounds.append(min(near, key=lambda m: abs(m - acc)))
            safe.append(True)
        else:
            bounds.append(min(max(acc, bounds[-1] + 0.2), dur))
            safe.append(False)
    bounds.append(dur)
    safe.append(True)
    return bounds, safe, words, None, 0.0


# ------------------------------------------------------------------------------------------------ shot plan
def _plan_shots(timeline, beats, footage, refs, cfg, fmt) -> list[dict]:
    """Decide every shot (which scene, from where, how long) BEFORE any HD is fetched."""
    n = cfg.get("news", {})
    max_shot = float(n.get("short_max_shot_seconds", 3.0)) if fmt == "short" else float(n.get("max_shot_seconds", 6.0))
    min_score = float(n.get("min_scene_score", 5))
    pool = [(vi, sc) for vi, it in enumerate(footage) for sc in F.usable_scenes(it, min_score)
            if it.get("hd") or it.get("proxy") or it.get("sections") or it.get("url")]
    uses: dict = {}
    offs: dict = {}

    def K(vi, sc):
        return vi, round(float(sc["start"]), 1)

    def length(sc):
        return max(0.5, float(sc["end"]) - float(sc["start"]))

    def is_face(sc):
        return bool(sc.get("face") or sc.get("facecam") or str(sc.get("category", "")).lower() in ("reaction", "interview"))

    def pick(avoid=(), face=False, same_vi=None, other_vi=None):
        cands = [vs for vs in pool if K(*vs) not in avoid]
        if same_vi is not None:
            cands = [vs for vs in cands if vs[0] == same_vi] or cands
        if other_vi is not None:
            cands = [vs for vs in cands if vs[0] != other_vi] or cands
        if not cands:
            return None
        return min(cands, key=lambda vs: (uses.get(K(*vs), 0),
                                          -(float(vs[1].get("score", 5) or 5) + (2.5 if face and is_face(vs[1]) else 0))))

    shots, prev = [], None
    vary = fmt == "short" and n.get("short_vary_shots", True)
    recent_vi: list = []
    # v13.3: variety comes ONLY from the scenes the writer chose for this beat ("scene" + "scenes"), whose
    # descriptions match the words. v13 picked "any other video" for variety -> a GTA trailer played while the
    # voice talked about Techno's wall jump.

    for bi, (j, s0, e0) in enumerate(timeline):
        b = beats[j]
        span = e0 - s0
        if span <= 0.05:
            continue
        if b.get("shots") and fmt == "short":         # chosen by looking at the frames (storyboard.py): use exactly these
            from .storyboard import plan_from_shots
            shots += plan_from_shots(b, j, s0, e0, footage, max_shot, bi)
            prev = None
            continue
        ref = refs.get(str(b.get("scene")))
        if b.get("raw"):
            shots.append({"beat": j, "start": s0, "dur": span, "vi": ref[0] if ref else None,
                          "scene": ref[1] if ref else None, "t_src": float(ref[1]["start"]) if ref else 0.0,
                          "zoom": None, "raw": True, "first": True})
            prev = K(*ref) if ref else None
            continue
        if ref and ref[1].get("junk"):
            ref = None                      # the script pointed at a logo / black frame / end screen
        if ref and prev and K(*ref) == prev and vary:
            alt = pick(avoid=(prev,), same_vi=ref[0])      # same video, another moment - not a random video
            ref = alt or ref
        if not ref:
            ref = pick(avoid=(prev,) if prev else (), face=b.get("role") in ("hook", "question"))
        alts = []
        for x in b.get("scenes") or []:
            r2 = refs.get(str(x))
            if r2 and not r2[1].get("junk") and K(*r2) != K(*ref) and all(K(*r2) != K(*a_) for a_ in alts):
                alts.append(r2)
        beat_refs = [ref] + alts
        count = max(1, math.ceil(span / max_shot - 1e-6))
        if count > 1 and span / count < 1.1:
            count -= 1
        d = span / count
        pos, cur = s0, ref
        for k in range(count):
            if cur is None:
                shots.append({"beat": j, "start": pos, "dur": d, "vi": None, "scene": None, "t_src": 0.0,
                              "zoom": None, "raw": False, "first": k == 0})
                pos += d
                continue
            vi, sc = cur
            key = K(vi, sc)
            if vary and k > 0 and len(beat_refs) > 1:      # cut between the writer's matching scenes
                cur = beat_refs[k % len(beat_refs)]
                vi, sc = cur
                key = K(vi, sc)
            off = offs.get(key, 0.0)
            if off > 0 and off + d > length(sc) + 0.35:        # this scene is used up -> the next best one
                nxt = pick(avoid=(key,), same_vi=vi)
                if nxt:
                    cur = nxt
                    vi, sc = cur
                    key = K(vi, sc)
                    off = offs.get(key, 0.0)
                if off + d > length(sc) + 0.35:
                    off = 0.0
            offs[key] = off + d
            uses[key] = uses.get(key, 0) + 1
            # zoom: 0 = slow push-in, 1 = punched-in (same scene, new framing), 2 = slow pull-out
            zoom = ((k % 2) if (bi % 2 == 0) else (2 if k % 2 == 0 else 1)) if fmt == "short" else None
            shots.append({"beat": j, "start": pos, "dur": d, "vi": vi, "scene": sc, "t_src": float(sc["start"]) + off,
                          "zoom": zoom, "raw": False, "first": k == 0})
            recent_vi.append(vi)
            prev = key
            pos += d
    return shots


def _resolve_files(shots: list[dict], footage: list[dict], cfg: dict, work: Path, qa: list[str]) -> None:
    """Fetch HD for exactly what the plan uses, then give every shot its file. Falls back to another HD scene
    before it ever uses the blurry preview copy."""
    need: dict[int, list] = {}
    for sh in shots:
        if sh["vi"] is not None:
            need.setdefault(sh["vi"], []).append((max(0.0, sh["t_src"] - 0.5), sh["t_src"] + sh["dur"] + 0.5))
    draft = bool(cfg.get("_draft"))

    def get(vr):
        vi, ranges = vr
        it = footage[vi]
        if not it.get("url") and not it.get("id"):
            return
        if draft and all(F.locate(it, a + 0.5, allow_proxy=True) for a, _b in ranges):
            return                                    # the preview clip is enough to judge the picture
        try:
            F.ensure_hd(it, ranges, cfg, work)
        except Exception as e:  # noqa: BLE001
            warn(f"   HD step failed for {it.get('title', it.get('id', '?'))[:50]}: {str(e)[:100]}")
    with ThreadPoolExecutor(max_workers=3) as ex:     # the videos come from different places: load them side by side
        list(ex.map(get, need.items()))
    min_score = float(cfg.get("news", {}).get("min_scene_score", 5))
    hd_alts = []
    for vi, it in enumerate(footage):
        for sc in F.usable_scenes(it, min_score):
            loc = F.locate(it, float(sc["start"]), need=min(2.0, float(sc["end"]) - float(sc["start"])), allow_proxy=False)
            if loc:
                hd_alts.append((vi, sc))
    low, swapped, ai = 0, 0, 0
    for sh in shots:
        if sh["vi"] is None:
            sh["file"] = None
            continue
        it = footage[sh["vi"]]
        loc = F.locate(it, sh["t_src"], need=sh["dur"], allow_proxy=False)
        if not loc and not sh["raw"] and hd_alts and not sh.get("fixed"):   # the right picture in 360p beats a wrong one in HD
            vi, sc = hd_alts[ai % len(hd_alts)]
            ai += 1
            loc = F.locate(footage[vi], float(sc["start"]), allow_proxy=False)
            if loc:
                sh.update({"vi": vi, "scene": sc, "t_src": float(sc["start"])})
                swapped += 1
        if not loc:
            loc = F.locate(it, sh["t_src"], allow_proxy=True)
            if loc:
                low += 1
        if loc:
            sh["file"], sh["lt"], sh["hd"] = loc
        else:
            sh["file"] = None
    hs = sorted({_size(sh["file"])[1] for sh in shots if sh.get("file")})
    if hs and not draft:
        log("   source picture quality: " + ", ".join(f"{h}p" for h in hs)
            + ("" if hs[-1] > 1080 else "  (the creator uploaded nothing better, or the 4K download failed)"))
    if swapped:
        log(f"   {swapped} shot(s) moved to another HD scene (their own footage was not available in HD)")
    if low and not draft:
        msg = f"{low} shot(s) use the low-resolution preview (HD download failed) - they will look soft"
        warn("   " + msg)
        qa.append(msg)


_ZOOMS = {0: (1.00, 1.06), 1: (1.14, 1.19), 2: (1.07, 1.01)}


def _render_shot(sh: dict, out: Path, fmt: str, cfg: dict, venc: list[str]) -> bool:
    n = cfg.get("news", {})
    W, H = (1920, 1080) if fmt == "long" else (1080, 1920)
    f, d, sc = sh["file"], sh["dur"], sh["scene"]
    fd = _dur(f)
    lt = max(0.0, min(sh["lt"], fd - d - 0.05))
    # never sit on a black / near-black frame - but not for a picture chosen by eye: in a dark scene (under water,
    # night) this jumped up to 3 s ahead and showed something else than the line
    if not sh["raw"] and not sh.get("fixed"):
        for _ in range(3):
            if FX.brightness(f, lt + 0.15) >= 32 or lt + d + 1.2 > fd:
                break
            lt += 1.0
    chain, stacked = _frame_chain(f, sc, fmt, cfg)
    sh["stacked"] = stacked
    if fmt == "short":
        if sh.get("zoom") is not None and not stacked and n.get("motion", True):
            z0, z1 = _ZOOMS[sh["zoom"]]
            z = f"({z0:.3f}+({z1 - z0:.4f})*t/{max(d, 0.2):.3f})"
            chain += (f",scale=w='{W}*{z}':h='{H}*{z}':eval=frame,"
                      f"crop={W}:{H}:x='(in_w-{W})/2':y='(in_h-{H})/2'")
        if n.get("grade", True):
            chain += ",eq=contrast=1.04:saturation=1.10,unsharp=5:5:0.45:5:5:0.0"
        if n.get("lift_dark", True):         # night / underwater clips are unreadable on a phone in daylight
            lum = FX.brightness(f, lt + d / 2)
            if lum < 62:
                chain += f",eq=gamma={1 + 0.75 * (62 - lum) / 62:.2f}"
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{lt:.3f}", "-i", str(f), "-t", f"{d:.3f}", "-an",
         "-filter_complex", f"[0:v]{chain},fps={FPS},format=yuv420p[v]", "-map", "[v]", *venc, str(out)],
        timeout=180)
    return True


# ------------------------------------------------------------------------------------------------ audio
def _final_mix(dialogue: Path, total: float, cfg: dict, out: Path, seed: str = "") -> Path:
    """Narration + ducked music, loudness normalised, with a real limiter (one sample peaked at -0.2 dBTP)."""
    a = cfg["audio"]
    n = cfg.get("news", {})
    music = A.pick_music(cfg, seed)
    inputs = ["-i", str(dialogue)]
    chains = ["[0:a]aformat=sample_rates=48000:channel_layouts=mono,asplit=2[d1][d2]"]
    labels = ["[d1]"]
    if music:
        log(f"Background music: {music.name}")
        inputs += ["-stream_loop", "-1", "-t", f"{total + 2:.2f}", "-i", str(music)]   # finite: never an endless input
        chains.append(f"[1:a]aformat=sample_rates=48000:channel_layouts=mono,volume={n.get('music_volume', a['music_volume'])}[m];"
                      f"[m][d2]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=350[md]")
        labels.append("[md]")
    else:
        chains.append("[d2]anullsink")
        warn("No background music found in assets/music - add 5-10 royalty-free tracks (a music bed lifts retention).")
    chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first,"
                  f"loudnorm=I={a['loudness_lufs']}:TP=-2.5:LRA=11,alimiter=limit=0.79:level=0:attack=3:release=50,"
                  f"aresample=48000[out]")
    log("   mixing audio...")
    run(["ffmpeg", "-y", "-nostdin", "-v", "error", *inputs, "-filter_complex", ";".join(chains),
         "-map", "[out]", "-t", f"{total:.3f}", "-ac", "2", "-ar", "48000", str(out)], timeout=300)
    return out


def _add(track: np.ndarray, s: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(max(0.0, at) * SAMPLE_RATE)
    if i >= len(track) or not len(s):
        return
    j = min(len(track), i + len(s))
    track[i:j] += s[: j - i] * gain


# ------------------------------------------------------------------------------------------------ overlays (Short)
def _cover_size(plain: str, condensed: bool) -> int:
    """Biggest headline size that fits in at most three lines and 560 px of height.
    Letter width as libass draws it (measured): Arial Black-like fonts ~0.50 x size, condensed (Anton) ~0.26 x size."""
    em = 0.26 if condensed else 0.50
    longest = max((len(w) for w in plain.split()), default=1)
    for size in (260, 240, 220, 200, 184, 168, 152, 138, 124, 112, 100, 90, 80):
        per_line = 940 / (em * size)
        lines = math.ceil(len(plain) / (per_line * 0.86))
        if longest <= per_line and lines <= 3 and lines * size * 1.12 <= 560:
            return size
    return 76


def _cap_spans(words: list[str], s0: float, e0: float) -> list[tuple[float, float]]:
    w = S._weights(words)
    tot = sum(w) or 1.0
    out, acc = [], s0
    for x in w:
        d = (e0 - s0) * x / tot
        out.append((acc, acc + d))
        acc += d
    return out


def _clean_word(w: str, upper: bool) -> str:
    w = _bmp(w).strip("\"'“”‘’()[]").rstrip(",.;:")
    return _esc(w.upper() if upper else w)


LOW_CAPTIONS = 420        # px from the bottom: under the chin on a full-screen face, still above YouTube's title


def _ass_short(script: dict, beats: list[dict], timeline, wordt: dict, sw: dict, shots: list[dict], total: float,
               pc: dict, cfg: dict, marks: dict, cover_img: bool = False) -> tuple[str, list[dict]]:
    """The whole on-screen layer of a Short as one ASS file. Returns (text, logo_slots)."""
    n = cfg.get("news", {})
    W, H = 1080, 1920
    c = pc["captions"]
    cap_font = c["font"]
    cover_font = str(n.get("cover_font") or cap_font)
    condensed = any(k in cover_font.lower() for k in CONDENSED)
    acc = _ovr_color(str(n.get("accent", "#FFE600")))           # &HBBGGRR&
    acc2 = _ovr_color(str(n.get("accent2", "#3CFFB4")))
    brand = _ovr_color(str(n.get("brand_color", "#E61A1A")))
    sty = lambda col: "&H00" + col[2:-1]                         # override colour -> style colour  # noqa: E731
    cs = _cover_secs(n, total) if cover_img else min(float(n.get("cover_seconds", 1.3)), max(0.6, total / 4))
    upper = bool(n.get("caption_upper", True))
    cover = _bmp(script.get("cover_text") or script.get("thumbnail_text") or script.get("title", "")).upper()
    plain = cover.replace("*", "")
    csize = _cover_size(plain, condensed)
    tag = _bmp(script.get("cover_tag") or "VIRAL").upper()[:14]

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{cap_font},{c['size']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,{c['outline']},3,2,90,90,{c['position_from_bottom']},1
Style: Cover,{cover_font},{csize},&H00FFFFFF,&H00FFFFFF,&H00000000,&H78000000,-1,0,0,0,100,100,1,0,1,{max(7, csize // 13)},5,8,60,60,0,1
Style: Tag,{cap_font},50,&H00FFFFFF,&H00FFFFFF,{sty(brand)},&H00000000,-1,0,0,0,100,100,2,0,3,16,0,5,60,60,0,1
Style: Chip,{cap_font},42,&H00FFFFFF,&H00FFFFFF,&H30181818,&H00000000,-1,0,0,0,100,100,1,0,3,13,0,8,60,60,0,1
Style: Card,{cap_font},76,&H00101010,&H00FFFFFF,{sty(acc)},&H00000000,-1,0,0,0,100,100,1,0,3,16,0,5,80,80,0,1
Style: Take,{cap_font},46,&H00101010,&H00FFFFFF,{sty(acc2)},&H00000000,-1,0,0,0,100,100,2,0,3,12,0,5,60,60,0,1
Style: Ask,{cap_font},58,&H00101010,&H00FFFFFF,&H00FFFFFF,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,8,130,130,0,1
Style: Btn,{cap_font},50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,2,0,1,0,0,5,0,0,0,1
Style: Fx,{cap_font},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
{OV.styles(cap_font)}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev: list[str] = []
    rect = lambda x, y, w, h: f"m {x} {y} l {x + w} {y} {x + w} {y + h} {x} {y + h}"   # noqa: E731

    # --- progress bar (a thin accent line that fills up: people stay to see it finish)
    if n.get("progress_bar", True):
        ev.append(f"Dialogue: 2,{_ts(0)},{_ts(total)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c{acc}\\bord0\\shad0"
                  f"\\clip(0,0,0,12)\\t(0,{int(total * 1000)},\\clip(0,0,{W},12))}}{rect(0, 0, W, 10)}{{\\p0}}")

    # --- cover: on screen from the very first frame (frame 0 is what YouTube shows before the video plays)
    if cover and not cover_img:          # cover_img = the designed cover picture is overlaid instead (ffmpeg)
        ev.append(f"Dialogue: 3,{_ts(0)},{_ts(cs)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H000000&\\1a&H68&\\bord0\\shad0"
                  f"\\blur45\\fad(0,200)}}{rect(-80, 860, W + 160, 660)}{{\\p0}}")
        ev.append(f"Dialogue: 7,{_ts(0)},{_ts(cs)},Tag,,0,0,0,,{{\\pos({W // 2},868)\\fad(0,180)}}{_esc(tag)}")
        ev.append(f"Dialogue: 7,{_ts(0)},{_ts(cs)},Cover,,0,0,0,,{{\\pos({W // 2},940)\\fad(0,180)"
                  f"\\t(80,200,\\fscx105\\fscy105)\\t(200,330,\\fscx100\\fscy100)}}{_hl(cover, acc)}")

    # --- header chip (replaces the two-line title bar that sat across the picture for the whole video)
    head_txt = _bmp(script.get("thumbnail_text") or "").upper()
    if str(n.get("short_header", "chip")).lower() != "off" and (head_txt or tag):
        ev.append(f"Dialogue: 2,{_ts(cs)},{_ts(total)},Chip,,0,0,0,,{{\\pos({W // 2},136)\\fad(150,0)}}"
                  f"{{\\c{acc}}}{_esc(tag)}{{\\c&HFFFFFF&}}{('  ' + _esc(head_txt)) if head_txt else ''}")

    # --- word captions (hidden under the cover; they follow the real voice when word sync is available)
    wpc = max(1, int(c["words_per_chunk"]))
    t_next = {timeline[i][0]: (timeline[i + 1][1] if i + 1 < len(timeline) else total) for i in range(len(timeline))}
    big = {sh["beat"] for sh in shots if sh.get("bigface") and not sh.get("stacked")}
    beats = [dict(b, captions="low") if j in big else b for j, b in enumerate(beats)]
    stacked_beat: dict = {}
    for sh in shots:
        stacked_beat[sh["beat"]] = stacked_beat.get(sh["beat"], False) or bool(sh.get("stacked"))

    def clear_y(j: int, h: float, default: float) -> float:
        """Where a card of height h covers no face: under the webcam half, or under the chin of a full-screen face."""
        if beats[j].get("captions") == "low":
            return max(790.0, H - LOW_CAPTIONS - int(c["size"]) - 110 - h)
        return 790.0 if stacked_beat.get(j) else default
    for j, s0, e0 in timeline:
        b = beats[j]
        words = [w for w in b["narration"].split() if w]
        if not words or b.get("raw") or b.get("role") == "cta":        # the button says it - not twice
            continue
        spans = S.spread(words, wordt[j], sw.get(j)) if wordt.get(j) else _cap_spans(words, s0, e0)
        hard_end = t_next[j] - 0.02
        emph = {S.key(w) for w in (b.get("emph") or [])}
        mv = LOW_CAPTIONS if b.get("captions") == "low" else 0            # the repair step moves words off a face
        for ci in range(0, len(words), wpc):
            chunk = words[ci: ci + wpc]
            for k in range(len(chunk)):
                wi = ci + k
                ws = spans[wi][0]
                we = spans[wi + 1][0] if wi + 1 < len(words) else min(spans[wi][1] + 0.2, hard_end)
                we = min(max(we, ws + 0.05), ws + 1.4)             # a long pause clears the caption
                if we <= cs + 0.02:
                    continue
                ws = max(ws, cs)
                parts = []
                for m, w in enumerate(chunk):
                    hot = S.key(w) in emph or any(ch.isdigit() for ch in w)
                    txt = _clean_word(w, upper)
                    if not txt:
                        continue
                    if m == k:
                        col, sc_ = (acc2, 122) if hot else (acc, 112)
                        parts.append(f"{{\\c{col}\\fscx{sc_}\\fscy{sc_}}}{txt}{{\\c&HFFFFFF&\\fscx100\\fscy100}}")
                    elif hot:
                        parts.append(f"{{\\c{acc2}}}{txt}{{\\c&HFFFFFF&}}")
                    else:
                        parts.append(txt)
                if not parts:
                    continue
                pop = "" if k else "{\\t(0,80,\\fscx106\\fscy106)\\t(80,160,\\fscx100\\fscy100)}"
                ev.append(f"Dialogue: 4,{_ts(ws)},{_ts(we)},Cap,,0,0,{mv},,{pop}{' '.join(parts)}")

    # --- section pills (one per beat, right above the captions), data cards (top), twist flash
    pill_y = H - int(c["position_from_bottom"]) - int(c["size"]) - 58
    starts = [s0 for _j, s0, _e in timeline] + [total]
    has_vs = False
    for k, (j, s0, e0) in enumerate(timeline):
        b = beats[j]
        nxt = starts[k + 1] if k + 1 < len(starts) else total
        a0 = max(s0, cs + 0.05)
        label = b.get("label") or (b.get("card") if b.get("card") else None)
        if str(label or "").startswith("+ SUBSCRIBE") and n.get("end_subscribe", True):
            label = None                               # the animated button already says it (it was there twice)
        if label and n.get("section_pills", True):
            py = pill_y if b.get("captions") != "low" else H - LOW_CAPTIONS - int(c["size"]) - 58
            ev += OV.pill(_bmp(label), a0, min(nxt - 0.02, total), py, cap_font, W, acc)
            if k > 0:
                marks.setdefault("pop", []).append(a0)
        dc = b.get("data_card")
        if isinstance(dc, dict) and n.get("data_cards", True) and a0 < total - 0.8:
            is_vs = str(dc.get("type", "")).lower() == "versus"
            has_vs = has_vs or is_vs
            # only during its own line, and just long enough to read (it used to stay through the next line, over a
            # picture it had nothing to do with)
            rows = len(dc.get("items") or dc.get("rows") or [1, 2])
            t1 = min(nxt - 0.05, total, a0 + (5.0 if is_vs else min(6.0, 2.6 + 0.7 * rows)))
            for kk in ("rows", "items"):
                if len(dc.get(kk) or []) > 3 and (stacked_beat.get(j) or b.get("captions") == "low"):
                    dc = {**dc, kk: dc[kk][:3]}                 # must end above the words
            ev += OV.data_card({kk: (_bmp(v) if isinstance(v, str) else v) for kk, v in dc.items()}, a0, t1, cap_font, W,
                               top=clear_y(j, OV.card_height(dc), 230), accent=acc)
        elif b.get("role") == "take" and not label and n.get("take_label", "") and s0 >= cs:
            ev.append(f"Dialogue: 5,{_ts(s0)},{_ts(e0)},Take,,0,0,0,,{{\\pos({W // 2},1118)\\fad(120,120)}}"
                      f"{_esc(_bmp(n.get('take_label', '')).upper())}")
        if b.get("role") == "twist" and s0 > cs and n.get("twist_flash", True):
            ev.append(f"Dialogue: 8,{_ts(s0)},{_ts(s0 + 0.14)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&HFFFFFF&\\1a&H60&\\bord0"
                      f"\\shad0\\fad(0,110)}}{rect(0, 0, W, H)}{{\\p0}}")

    # --- the end card on moving footage: the question to answer + one button, together on one panel (no frozen end card
    # = it loops). It appears with the subscribe line; the captions are silent there.
    q = " ".join(_bmp(script.get("comment_question") or "").split())
    last = timeline[-1] if timeline else (0, 0.0, total)
    is_cta = bool(timeline) and beats[last[0]].get("role") == "cta"
    e_start = max(cs + 1.0, last[1] - 0.15) if is_cta else max(cs + 1.5, min(last[1] + 0.25, total - 1.6), total - 2.8)
    if e_start < total - 0.8 and n.get("end_subscribe", True):
        rows: list[str] = []
        if q and n.get("end_question", True) and not has_vs:
            import textwrap
            said = " ".join(_bmp(next((beats[j]["narration"] for j, _a, _b in reversed(timeline)
                                       if beats[j].get("role") != "cta"), "")).split())
            fit = [textwrap.wrap(x, 28) for x in (q, said) if x]
            rows = next((x for x in fit if len(x) <= 3), [])       # a question that does not fit is left out, never cut off
        bw, bh, pad = 560, 124, 40
        pw, ph = 860 if rows else bw + 2 * pad, len(rows) * 66 + bh + 2 * pad + (22 if rows else 0)
        py = clear_y(last[0], ph, 1010.0 if is_cta else 560.0)
        if has_vs and not is_cta:
            py += 230                                          # the poll card is still up: go below it
        px, by = (W - pw) / 2, py + ph - pad - bh
        flip = e_start + min(1.35, (total - e_start) * 0.55)
        ev.append(OV._shape(5, e_start, total, _rrect(px, py, pw, ph, 34), "&H141414&", "&H18&", "\\fad(140,0)"))
        for k, row in enumerate(rows):
            ev.append(f"Dialogue: 6,{_ts(e_start)},{_ts(total)},Btn,,0,0,0,,{{\\pos({W // 2},{py + pad + 30 + k * 66:.0f})\\fs48\\fsp0"
                      f"\\1c&HFFFFFF&\\fad(140,0)}}{_esc(row)}")
        ev.append(OV._shape(6, e_start, flip, _rrect((W - bw) / 2, by, bw, bh, 30), brand, "&H00&", "\\fad(140,0)"))
        ev.append(f"Dialogue: 7,{_ts(e_start)},{_ts(flip)},Btn,,0,0,0,,{{\\pos({W // 2},{by + bh / 2 + 3:.0f})\\fs62\\fad(140,0)}}SUBSCRIBE")
        ev.append(OV._shape(6, flip, total, _rrect((W - bw) / 2, by, bw, bh, 30), "&HFFFFFF&"))
        ev.append(OV._shape(7, flip, total, OV.tick((W - bw) / 2 + 40, by + 40, 46), brand))
        ev.append(f"Dialogue: 7,{_ts(flip)},{_ts(total)},Btn,,0,0,0,,{{\\pos({W // 2 + 34},{by + bh / 2 + 3:.0f})\\fs54\\1c&H141414&}}"
                  f"SUBSCRIBED")
        marks.setdefault("tick", []).append(flip)
    logos = []
    if n.get("logo_watermark", True):
        logos.append({"t0": 0.0, "t1": total, "size": 104, "x": 44, "y": 112})
    return head + "\n".join(ev) + "\n", logos


# ------------------------------------------------------------------------------------------------ overlays (long)
def _fx_long(W: int, H: int, total: float, cfg: dict, font: str):
    """Subscribe reminders and the end card of a LONG video. Returns (styles, events, logo_slots)."""
    n = cfg.get("news", {})
    name = str(n.get("channel_name") or "Khabar Yaha Waha Ki")
    u = H / 1080
    styles = [f"Style: Fx,{font},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
              f"Style: Cover,{font},{int(112 * u)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,"
              f"{int(9 * u)},{int(4 * u)},5,{int(70 * u)},{int(70 * u)},0,1",
              f"Style: Btn,{font},{int(64 * u)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1"]
    ev, logos = [], []
    box = lambda t0, t1, a, fade=(0, 0): (f"Dialogue: 5,{_ts(t0)},{_ts(t1)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H000000&"  # noqa: E731
                                          f"\\1a&H{a}&\\fad({fade[0]},{fade[1]})}}m 0 0 l {W} 0 {W} {H} 0 {H}{{\\p0}}")
    for m in (0.30, 0.65):
        t0 = total * m
        pw, ph = 560 * u, 110 * u
        px, py = (W - pw) / 2, H - 210 * u
        ev.append(f"Dialogue: 6,{_ts(t0)},{_ts(t0 + 2.4)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H0000CC&\\bord0\\fad(150,200)"
                  f"\\t(0,160,\\fscx103\\fscy103)\\t(160,320,\\fscx100\\fscy100)\\t(900,1050,\\fscx103\\fscy103)"
                  f"\\t(1050,1200,\\fscx100\\fscy100)}}{_rrect(px, py, pw, ph, ph / 2)}{{\\p0}}")
        ev.append(f"Dialogue: 7,{_ts(t0)},{_ts(t0 + 2.4)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{py + ph / 2:.0f})\\fs{int(54 * u)}"
                  f"\\fad(150,200)}}SUBSCRIBE KARO")
    es = float(n.get("endcard_seconds", 2.8)) * 1.6
    e0 = max(0.0, total - es)
    cy = H * 0.5
    ev.append(box(e0, total, "50", (250, 0)))
    ev.append(f"Dialogue: 7,{_ts(e0 + 0.2)},{_ts(total)},Cover,,0,0,0,,{{\\pos({W / 2:.0f},{cy + 40 * u:.0f})\\fs{int(70 * u)}"
              f"\\fad(200,0)}}{_esc(name.upper())}")
    bw, bh = 600 * u, 130 * u
    bx, by = (W - bw) / 2, cy + 120 * u
    flip = e0 + 0.35 + max(1.0, es * 0.55)
    ev.append(f"Dialogue: 6,{_ts(e0 + 0.35)},{_ts(flip)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H0000CC&\\bord0\\fad(150,0)"
              f"\\t(0,180,\\fscx104\\fscy104)\\t(180,360,\\fscx100\\fscy100)\\t(500,650,\\fscx103\\fscy103)\\t(650,800,\\fscx100\\fscy100)}}"
              f"{_rrect(bx, by, bw, bh, 24 * u)}{{\\p0}}")
    ev.append(f"Dialogue: 7,{_ts(e0 + 0.35)},{_ts(flip)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{by + bh / 2:.0f})\\fad(150,0)}}SUBSCRIBE")
    ev.append(f"Dialogue: 6,{_ts(flip)},{_ts(total)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H555555&\\bord0}}"
              f"{_rrect(bx, by, bw, bh, 24 * u)}{{\\p0}}")
    ev.append(f"Dialogue: 7,{_ts(flip)},{_ts(total)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{by + bh / 2:.0f})\\1c&HDDDDDD&}}SUBSCRIBED")
    ev.append(f"Dialogue: 7,{_ts(e0 + 0.5)},{_ts(total)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{by + bh + 70 * u:.0f})\\fs{int(40 * u)}"
              f"\\fad(200,0)}}{_esc(str(n.get('channel_tagline') or 'Roz ki gaming + entertainment khabar'))}")
    sz = int(260 * u)
    logos.append({"t0": e0 + 0.15, "t1": total, "size": sz, "x": int(W / 2 - sz / 2), "y": int(cy - 40 * u - sz)})
    return styles, ev, logos


def _ass_long(script, beats, timeline, total, pc, cfg, vdir, credit) -> tuple[Path, list[dict]]:
    cap_lines = [{"speaker": "narrator", "text": beats[j]["narration"], "t0": s0, "t1": e0}
                 for j, s0, e0 in timeline if beats[j]["narration"]]
    ass = build_ass({"characters": [{"id": "narrator"}], "lines": cap_lines, "hook_text": ""},
                    total, pc, vdir / "captions.ass", credit)
    font = pc["captions"]["font"]
    extra_style = (f"Style: Card,{font},90,&H0000E6FF,&H00FFFFFF,&H00000000,&HA0000000,-1,0,0,0,100,100,1,0,3,14,0,5,80,80,0,1")
    chap_style = (f"Style: Chapter,{font},76,&H00FFFFFF,&H00FFFFFF,&H001A1AE6,&H001A1AE6,-1,0,0,0,100,100,1,0,3,20,0,8,80,80,140,1")
    txt = ass.read_text(encoding="utf-8").replace("\n[Events]", f"\n{extra_style}\n{chap_style}\n\n[Events]")
    ev, last_ch = [], None
    for j, s0, e0 in timeline:
        b = beats[j]
        if b.get("card"):
            ev.append(f"Dialogue: 3,{_ts(s0)},{_ts(min(e0, s0 + 3.5))},Card,,0,0,0,,{{\\fad(120,150)}}{_esc(_bmp(b['card']).upper())}")
        if b.get("chapter") and b["chapter"] != last_ch:
            last_ch = b["chapter"]
            ev.append(f"Dialogue: 4,{_ts(s0)},{_ts(s0 + 3.2)},Chapter,,0,0,0,,{{\\fad(150,200)}}{_esc(b['chapter'])}")
    fx_styles, fx_ev, logos = _fx_long(1920, 1080, total, cfg, font)
    txt = txt.replace("\n[Events]", "\n" + "\n".join(fx_styles) + "\n\n[Events]", 1)
    ass.write_text(txt + "\n".join(ev + fx_ev) + "\n", encoding="utf-8")
    return ass, logos


# ------------------------------------------------------------------------------------------------ main
def n_allow_raw(cfg: dict) -> bool:
    return bool(cfg.get("news", {}).get("allow_raw_audio", False))


def _split_cta(beats: list[dict], cta: dict) -> list[dict]:
    """The subscribe line becomes a beat of its own: a pause before it, no captions, its own picture. Works on a copy."""
    from .writer import OLD_CTA, pick_cta
    last = beats[-1] if beats else {}
    tail = last.get("cta_tail")
    if not tail or last.get("raw") or not last["narration"].endswith(tail[0]):
        return beats
    q, sp = last["narration"][: -len(tail[0])].strip(), str(last.get("speak") or "").strip()
    if tail[1] and sp.endswith(tail[1]):
        sp = sp[: -len(tail[1])].strip()
    elif sp:
        return beats                                  # cannot tell where the spoken sign-off starts
    if not q:
        return beats
    pair = (pick_cta(beats, cta) or tail) if tail[0] == OLD_CTA else tail      # older Shorts get the new line as well
    shots = list(last.get("shots") or [])
    end = {**last, "role": "cta", "narration": pair[0], "speak": pair[1], "label": None, "data_card": None, "card": None, "emph": []}
    if shots:
        end["shots"] = shots[-1:] + shots[:-1]
    return beats[:-1] + [{**last, "narration": q, "speak": sp, "label": None}, end]


@timed("rendering")
def produce_news(vdir: Path, cfg: dict, engine: str | None = None) -> Path:
    vdir = Path(vdir)
    meta = read_json(vdir / "meta.json")
    fmt = meta["format"]
    script = read_json(vdir / "script.json")
    footage = read_json(vdir / "footage.json") if (vdir / "footage.json").exists() else []
    facts = read_json(vdir / "facts.json") if (vdir / "facts.json").exists() else {}
    pc = _profile(cfg, fmt)
    W, H = pc["video"]["width"], pc["video"]["height"]
    work = Path(cfg.get("work_dir", "work"))
    tmp = ensure_dir(work / "news_tmp" / f"{vdir.parent.name}_{vdir.name}")
    for old in tmp.glob("shot_*.mp4"):
        old.unlink(missing_ok=True)
    beats = script["beats"]
    if not n_allow_raw(cfg):
        # never the creator's own voice in our Short (18 Dec: a 2-3 s reaction clip played mid-Short) - a raw beat
        # without narration is dropped, one with narration is voiced like every other beat
        beats = [dict(b, raw=False, raw_seconds=0) for b in beats if not (b.get("raw") and not str(b.get("narration") or "").strip())]
        script["beats"] = beats
    if not beats:
        raise RuntimeError("script has no beats")
    for k, b in enumerate(beats):                    # scripts written before roles existed
        b.setdefault("role", "hook" if k == 0 else "question" if k == len(beats) - 1 else "")
        b.setdefault("emph", [])
    for it in footage:
        F.tidy_scenes(it)
    draft = bool(cfg.get("_draft"))          # pictures to judge, not a video to watch: preview clips, no voice, seconds not minutes
    if draft:
        cfg = {**cfg, "news": {**cfg.get("news", {}), "motion": False, "grade": False, "cover_lab": False, "cover_ai": "off",
                               "word_sync": "off", "sfx_volume": 0}}
        engine = "draft"
    n = cfg.get("news", {})
    qa: list[str] = list(script.get("qa") or [])
    if fmt == "short":
        beats = _split_cta(beats, n.get("cta") or {})

    # ---------------- 1) narration: consecutive narrated beats -> chunks -> few TTS calls
    max_chars = int(n.get("short_tts_chunk_chars", 1000)) if fmt == "short" else int(n.get("tts_chunk_chars", 900))
    pieces, cur = [], []
    for i, b in enumerate(beats):
        if b.get("raw"):
            if cur:
                pieces.append({"kind": "narr", "beats": cur})
                cur = []
            pieces.append({"kind": "raw", "beats": [i]})
            continue
        if cur and sum(len(beats[j]["narration"]) for j in cur) + len(b["narration"]) > max_chars:
            pieces.append({"kind": "narr", "beats": cur})
            cur = []
        cur.append(i)
    if cur:
        pieces.append({"kind": "narr", "beats": cur})
    style = (n.get("narrator_style_short") or STYLE_SHORT) if fmt == "short" else \
        n.get("narrator_style", "energetic Hindi YouTube storyteller, steady natural pace, excited and clear, no long pauses")
    lines = [{"speaker": "narrator", "start": 0, "end": 0,
              # the sign-off is a paragraph of its own: the voice takes a breath before it
              "text": " ".join(("\n\n" if beats[j].get("role") == "cta" else "") + (beats[j].get("speak") or beats[j]["narration"])
                               for j in p["beats"]), "style": style}
             for p in pieces if p["kind"] == "narr"]
    vcfg = dict(cfg)
    vcfg["voice"] = dict(cfg["voice"])
    if fmt == "short" and n.get("same_voice", True):
        vcfg["voice"]["only"] = True         # one channel voice for all Shorts (27 Dec: at the daily limit a robot voice took over)
    nv = dict(n.get("narrator_voices") or {})
    cat = "entertainment" if str(script.get("category", "gaming")).lower().startswith("ent") else "gaming"
    nv.update({k: v for k, v in ((n.get("narrator_voices_by_category") or {}).get(cat) or {}).items() if v})
    if any(_DEVANAGARI.search(ln["text"]) for ln in lines):
        # Hindi script -> Hindi voices read it naturally (English voices mangle "unhone" -> "unhon")
        nv["edge"] = nv.get("edge_hindi") or "hi-IN-MadhurNeural|+0Hz"
    for eng, v in nv.items():
        vcfg["voice"][eng] = dict(cfg["voice"].get(eng, {}), narrator_voice=v)
    tts_script = {"characters": [{"id": "narrator", "name": "Narrator", "gender": n.get("narrator_gender", "male"),
                                  "persona": "energetic Hindi YouTube news storyteller",
                                  "voice_type": "lively energetic commentator narrator"}], "lines": lines}
    if lines:
        log(f"Narration: {len(lines)} voice take(s) for {sum(1 for b in beats if not b.get('raw'))} beats")
        engine = engine or n.get("voice_engine") or ("sarvam" if env("SARVAM_API_KEY") else cfg["voice"]["engine"])
        synth_lines(tts_script, engine, vcfg, work / "tts_cache", {"narrator": nv[engine]} if nv.get(engine) else None)
    used_engine = str(tts_script.get("voice_engine") or engine or "")
    speed = float(n.get("short_speech_speed", n.get("speech_speed", 1.0)) if fmt == "short" else n.get("speech_speed", 1.0))
    if used_engine == "edge":
        speed = min(speed, 1.0)              # the Edge voice is already sped up by its own "rate"

    # ---------------- 2) timeline: where every beat (and, with word sync, every word) sits
    refs = _scene_lookup(footage, script, fmt)
    twist_gap = float(n.get("twist_pause", 0.28)) if fmt == "short" else 0.0
    t, li = 0.0, 0
    timeline: list[tuple[int, float, float]] = []
    narr_audio: list[tuple[np.ndarray, float]] = []
    raw_audio = []                                   # (vi, scene, start, dur)
    wordt: dict[int, list] = {}
    sw: dict[int, list] = {}
    marks: dict[str, list[float]] = {}
    sync_share = []
    edge = int(0.005 * SAMPLE_RATE)
    for p in pieces:
        if p["kind"] == "narr":
            ln = lines[li]
            li += 1
            sq = tmp / f"narr_{li:02d}.wav"
            (sq.with_suffix(".words.json")).unlink(missing_ok=True)
            _squeeze_pauses(Path(ln["audio"]), sq, cfg, speed)
            samples = load_audio(sq)
            dur = len(samples) / SAMPLE_RATE
            bounds, safe, words, per, matched = _take_layout(p["beats"], beats, sq, dur, cfg)
            if per is not None:
                sync_share.append(matched)
            seg_t, src0 = t, 0.0                     # global time of the current audio piece / its start in the take
            for k, j in enumerate(p["beats"]):
                gap = twist_gap if beats[j].get("role") == "twist" else \
                    float(n.get("cta_pause", 0.4)) if beats[j].get("role") == "cta" else 0.0
                if gap and k > 0 and safe[k]:
                    a, b_ = int(src0 * SAMPLE_RATE), int(bounds[k] * SAMPLE_RATE)
                    piece = samples[a:b_].copy()
                    if len(piece) > 2 * edge:
                        piece[-edge:] *= np.linspace(1, 0, edge, dtype=np.float32)
                    narr_audio.append((piece, seg_t))
                    seg_t += (bounds[k] - src0) + gap
                    src0 = bounds[k]
                    if beats[j].get("role") == "twist":
                        marks.setdefault("riser", []).append(seg_t)  # the riser ENDS where the twist starts
                    samples[b_: b_ + edge] *= np.linspace(0, 1, len(samples[b_: b_ + edge]), dtype=np.float32)
                off = seg_t - src0
                timeline.append((j, bounds[k] + off, bounds[k + 1] + off))
                if per is not None:
                    wordt[j] = [(a_ + off, b2 + off) for a_, b2 in per[k]]
                    sw[j] = words[k]
            narr_audio.append((samples[int(src0 * SAMPLE_RATE):].copy(), seg_t))
            t = seg_t + (dur - src0) + 0.12
        else:
            j = p["beats"][0]
            d = float(beats[j].get("raw_seconds") or 6)
            ref = refs.get(str(beats[j].get("scene")))
            if ref:
                d = min(d, max(2.0, ref[1]["end"] - ref[1]["start"]), 10.0)
                raw_audio.append((ref[0], ref[1], t, d))
            timeline.append((j, t, t + d))
            t += d + 0.1
    total = t + (float(n.get("short_tail_seconds", 0.3)) if fmt == "short" else 1.5)
    if sync_share:
        log(f"   word sync: captions follow the real voice ({100 * sum(sync_share) / len(sync_share):.0f}% of words matched)")
    elif fmt == "short" and str(n.get("word_sync", "auto")).lower() != "off" and not S.available(cfg):
        qa.append("captions use estimated timing (pip install faster-whisper for exact word sync)")

    # ---------------- 3) shots: plan -> HD for exactly those shots -> cut
    shots = _plan_shots(timeline, beats, footage, refs, cfg, fmt)
    _resolve_files(shots, footage, cfg, work, qa)
    if fmt == "short" and shots:                     # self-check: the benchmark never sits on one picture for long
        per_vid: dict = {}
        for sh in shots:
            if sh.get("vi") is not None:
                per_vid[sh["vi"]] = per_vid.get(sh["vi"], 0.0) + float(sh["dur"])
        top_share = max(per_vid.values()) / max(0.1, sum(per_vid.values())) if per_vid else 1.0
        log(f"   shots: {len(shots)} cuts from {len(per_vid)} source video(s), main source {100 * top_share:.0f}% of the time")
        if len(per_vid) < 2 and not any(footage[v].get("prescanned") for v in per_vid):
            qa.append("all footage comes from ONE video - the benchmark mixes 3-6 sources; add footage URLs "
                      "(ask ... --footage URL) or pick a topic with more coverage")
    try:
        write_json(vdir / "footage.json", footage)
    except Exception:  # noqa: BLE001
        pass
    if not footage or not any(s.get("file") for s in shots):
        warn("No usable footage - building the video from text cards.")
        qa.append("NO FOOTAGE: this video is text cards only - do not upload it as it is")
    seg_files, card_bg = [], None
    fast = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "27"]
    venc = fast if draft else video_encoder_args(cfg, 17)      # shots are re-encoded once more at the end - keep them crisp
    for si, sh in enumerate(shots):
        out = tmp / f"shot_{si:04d}.mp4"
        if sh.get("file"):
            try:
                _render_shot(sh, out, fmt, cfg, venc)
                seg_files.append(out)
                continue
            except Exception as e:  # noqa: BLE001
                if "libx264" not in venc:            # GPU encoder broke: switch to the CPU encoder, not to a card
                    mark_encoder_bad(cfg, venc[1], str(e))
                    venc = video_encoder_args(cfg, 17)
                    try:
                        _render_shot(sh, out, fmt, cfg, venc)
                        seg_files.append(out)
                        continue
                    except Exception as e2:  # noqa: BLE001
                        e = e2
                warn(f"   shot {si} failed ({str(e)[-120:]}) - using a card")
        if card_bg is None:
            card_bg = _card_frame(tmp / "card_bg.png", fmt, footage)
        run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(card_bg), "-t", f"{sh['dur']:.3f}",
             "-vf", f"scale={W}:{H},zoompan=z='min(zoom+0.0008,1.08)':d=1:s={W}x{H}:fps={FPS},format=yuv420p",
             *venc, str(out)])
        seg_files.append(out)
    if not seg_files:
        raise RuntimeError("no shots could be made")
    lst = tmp / "concat.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in seg_files), encoding="utf-8")
    video = tmp / "video.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-c", "copy", video.name], cwd=tmp)

    # ---------------- 3b) the cover (thumbnail.jpg) - also shown as the very first frames of a Short
    logo = _logo_file(cfg)
    cover_png = None
    if fmt == "short":
        cover_png = _short_thumbnail(vdir, video, script, shots, footage, refs, tmp, pc, cfg, logo, total, qa)
    use_cover_img = bool(cover_png) and fmt == "short" and n.get("cover_in_video", True)

    # ---------------- 4) captions / graphics (before the audio: the graphics decide where sounds go)
    creators = meta.get("creators") or []
    credit = ("Clips: " + ", ".join(c.get("name", "") for c in creators[:3] if c.get("name"))) if creators else ""
    ass = vdir / "captions.ass"
    if fmt == "short":
        txt, logo_slots = _ass_short(script, beats, timeline, wordt, sw, shots, total, pc, cfg, marks, use_cover_img)
        ass.write_text(txt, encoding="utf-8")
    else:
        ass, logo_slots = _ass_long(script, beats, timeline, total, pc, cfg, vdir, credit)

    # ---------------- 5) audio: narration + raw clip sound + sound design + ducked music, loudness normalised
    track = np.zeros(int((total + 1) * SAMPLE_RATE), dtype=np.float32)
    for s, st in narr_audio:
        _add(track, s, st)
    peak = float(np.max(np.abs(track))) or 1.0
    track *= 0.85 / peak
    for vi, sc, st, d in raw_audio:
        loc = F.locate(footage[vi], sc["start"], need=d)
        if not loc:
            continue
        rw = tmp / f"raw_{int(st * 10)}.wav"
        try:
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{loc[1]:.3f}", "-i", str(loc[0]), "-t", f"{d:.3f}", "-vn",
                 "-ac", "1", "-ar", str(SAMPLE_RATE), str(rw)])
            s = load_audio(rw)
            pk = float(np.max(np.abs(s))) or 1.0
            s = s * (0.8 / pk)
            fade = int(0.08 * SAMPLE_RATE)
            if len(s) > 2 * fade:
                s[:fade] *= np.linspace(0, 1, fade)
                s[-fade:] *= np.linspace(1, 0, fade)
            _add(track, s, st)
        except Exception as e:  # noqa: BLE001
            warn(f"   raw clip audio failed: {str(e)[:80]}")
    sv = float(n.get("sfx_volume", 0.2)) if fmt == "short" else 0.0
    if sv > 0:
        cs = _cover_secs(n, total) if use_cover_img else min(float(n.get("cover_seconds", 1.3)), max(0.6, total / 4))
        _add(track, FX.sfx("impact", cfg), 0.0, sv * 1.1)                       # the hook lands with a thump
        _add(track, FX.sfx("whoosh", cfg), max(0.0, cs - 0.25), sv * 0.8)       # cover -> story
        for x in marks.get("pop", []):
            _add(track, FX.sfx("pop", cfg), x, sv * 0.9)
        for x in marks.get("riser", []):
            r = FX.sfx("riser", cfg)
            _add(track, r, max(0.0, x - len(r) / SAMPLE_RATE), sv * 0.7)
            _add(track, FX.sfx("impact", cfg), x, sv)
        for x in marks.get("tick", []):
            _add(track, FX.sfx("tick", cfg), x, sv * 0.8)
    dialogue = tmp / "dialogue.wav"
    save_wav(dialogue, track[: int(total * SAMPLE_RATE)])
    mix = _final_mix(dialogue, total, pc, tmp / "mix.wav", seed=str(vdir))

    # ---------------- 6) final render
    title_slug = slugify(script.get("title", "video"), 40)
    out = vdir / f"{title_slug}.mp4"
    for old in vdir.glob("*.mp4"):
        old.unlink(missing_ok=True)
    inputs = ["-i", str(video.resolve()), "-i", str(mix.resolve())]
    fonts_dir = pc["captions"].get("fonts_dir") or ""
    ass_f = f"ass='{_filter_path(ass, vdir)}'"
    if fonts_dir and Path(fonts_dir).exists():       # fonts_dir was ignored for news videos
        ass_f += f":fontsdir='{_filter_path(Path(fonts_dir).resolve(), vdir)}'"
    graph = f"[0:v]tpad=stop_mode=clone:stop_duration=3,{ass_f}[v0]"
    last = "v0"
    if logo and logo_slots:
        inputs += ["-loop", "1", "-t", f"{total + 3:.2f}", "-i", str(logo.resolve())]
        graph += f";[2:v]format=rgba,split={len(logo_slots)}" + "".join(f"[lg{k}]" for k in range(len(logo_slots)))
        for k, sl in enumerate(logo_slots):
            graph += (f";[lg{k}]scale={sl['size']}:{sl['size']},fade=t=in:st={sl['t0']:.2f}:d=0.2:alpha=1[l{k}]"
                      f";[{last}][l{k}]overlay={sl['x']}:{sl['y']}:enable='between(t,{sl['t0']:.2f},{sl['t1']:.2f})'"
                      f":shortest=1[v{k + 1}]")
            last = f"v{k + 1}"
    if use_cover_img:
        cv_s = _cover_secs(n, total)
        idx = len([x for x in inputs if x == "-i"])
        inputs += ["-loop", "1", "-t", f"{cv_s + 0.1:.2f}", "-i", str(Path(cover_png).resolve())]
        graph += (f";[{idx}:v]scale=1080:1920,setsar=1,format=rgba,fade=t=out:st={max(0.0, cv_s - 0.18):.2f}:d=0.18:alpha=1[cvr]"
                  f";[{last}][cvr]overlay=0:0:eof_action=pass:enable='lte(t,{cv_s:.2f})'[vcv]")
        last = "vcv"
    # the simplest graph that gives the same video (no looped inputs, no fades): used when the normal one gets stuck
    plain_in = ["-i", str(video.resolve()), "-i", str(mix.resolve())]
    plain, pl = f"[0:v]tpad=stop_mode=clone:stop_duration=3,{ass_f}[p0]", "p0"
    if logo and logo_slots:
        plain_in += ["-i", str(logo.resolve())]
        sl = logo_slots[0]
        plain += f";[2:v]format=rgba,scale={sl['size']}:{sl['size']}[plg];[p0][plg]overlay={sl['x']}:{sl['y']}[p1]"
        pl = "p1"
    if use_cover_img:
        plain += (f";[{len(plain_in) // 2}:v]scale=1080:1920,setsar=1,format=rgba[pcv];[{pl}][pcv]overlay=0:0:"
                  f"enable='lte(t,{_cover_secs(n, total):.2f})'[p2]")
        plain_in += ["-i", str(Path(cover_png).resolve())]
        pl = "p2"

    def _final(enc_args, simple=False):
        src, g, end = (plain_in, plain, pl) if simple else (inputs, graph, last)
        run_watched(["ffmpeg", "-y", "-nostdin", "-v", "error", *(["-filter_complex_threads", "1"] if simple else []), *src,
                     "-filter_complex", g + f";[{end}]format=yuv420p[vout]",
                     "-map", "[vout]", "-map", "1:a", "-t", f"{total:.3f}", *enc_args,
                     "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out.name], cwd=vdir)
    log("   rendering a quick draft..." if draft else "   rendering the final video...")
    enc = fast if draft else video_encoder_args(cfg, int(n.get('final_crf', 18)))
    try:
        _final(enc)
    except RuntimeError as e:
        soft = "libx264" in enc
        if not soft:
            warn(f"   hardware encoder failed/hung on the final render ({str(e)[:160]}) - retrying with libx264")
            mark_encoder_bad(cfg, enc[1], str(e))
            try:
                _final(video_encoder_args(cfg, int(n.get('final_crf', 18))))
            except RuntimeError as e2:
                soft, e = True, e2
        if soft:
            warn(f"   the render got stuck ({str(e)[:120]}) - third way: a simpler graph")
            _final(video_encoder_args(cfg, int(n.get('final_crf', 18))), simple=True)

    # ---------------- 7) thumbnail (a Short's was made in step 3b)
    if fmt != "short":
        hook_t = timeline[0][1] + 0.5 if timeline else 0.5
        thumb_text = _bmp(script.get("thumbnail_text") or script.get("title", ""))
        make_thumbnail(out, min(hook_t + 2, total - 0.3), thumb_text, vdir / "thumbnail.jpg", pc)
    write_json(vdir / "timeline.json", [{"beat": j, "t0": round(s0, 2), "t1": round(e0, 2),
                                         "role": beats[j].get("role"), "label": beats[j].get("label"),
                                         "narration": beats[j].get("narration", ""),
                                         "scenes": [x for x in [beats[j].get("scene")] + list(beats[j].get("scenes") or []) if x]}
                                        for j, s0, e0 in timeline])
    write_pack(vdir, script, facts, meta, timeline, total, fmt, cfg, qa)
    log(f"Ready: {out}  ({total:.0f}s)")
    return out


def _best_face(footage, cfg, tmp, CV):
    """The creator's sharpest facecam frame, from HD (not the 360p preview: a 100-px face looks cheap next to the
    benchmark's covers), cut out with rembg when installed. Tries up to 8 moments and keeps the sharpest."""
    from PIL import Image
    best = None
    for vi, it in enumerate(footage):
        cams = sorted([sc for sc in (it.get("scenes") or []) if sc.get("facecam") and not sc.get("junk")],
                      key=lambda x: -float(x.get("score") or 0))[:3]
        for sc in cams:
            a, b = float(sc["start"]), float(sc["end"])
            try:
                F.ensure_hd(it, [(a, min(b, a + 6))], cfg, Path(cfg["work_dir"]))
            except Exception:  # noqa: BLE001
                pass
            for k, t in enumerate((a + 0.6, a + (b - a) * 0.5, max(a, b - 0.8))):
                loc = F.locate(it, t, allow_proxy=False) or F.locate(it, t, allow_proxy=True)
                if not loc:
                    continue
                f = tmp / f"cam_{vi}_{int(a)}_{k}.png"
                try:
                    _grab(loc[0], loc[1], f)
                    img = np.asarray(Image.open(f).convert("L"), dtype=np.float32)
                    x, y, w, h = (float(v) for v in sc["facecam"])
                    H_, W_ = img.shape[:2]
                    crop = img[int(y * H_):int((y + h) * H_), int(x * W_):int((x + w) * W_)]
                    if crop.shape[0] < 20 or crop.shape[1] < 20:
                        continue
                    lap = 4 * crop[1:-1, 1:-1] - crop[:-2, 1:-1] - crop[2:, 1:-1] - crop[1:-1, :-2] - crop[1:-1, 2:]
                    sharp = float(lap.var())
                    q = sharp * (1.0 + crop.shape[0] / 400.0) * (1.5 if loc[2] else 1.0)
                    if best is None or q > best[0]:
                        best = (q, f, sc["facecam"])
                except Exception:  # noqa: BLE001
                    continue
    if not best:
        return None
    return CV.face_cutout(best[1], best[2], tmp / "cover_face.png")


def _cover_secs(n: dict, total: float) -> float:
    return min(float(n.get("cover_image_seconds", 0.7)), max(0.4, total / 6))


def _grab(f, t: float, out: Path, chain: str = "") -> Path:
    args = ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(f), "-frames:v", "1"]
    if chain:
        args += ["-filter_complex", f"[0:v]{chain}[v]", "-map", "[v]"]
    run(args + [str(out)])
    return out


def _short_thumbnail(vdir, video, script, shots, footage, refs, tmp, pc, cfg, logo, total, qa):
    """thumbnail.jpg like the benchmark: a dramatic scene (AI image grounded on our footage, or the sharpest real
    frame) + the subject in giant letters + a yellow hook banner + the creator's face when the story is about them.
    Returns the path (it is also laid over the first frames of the Short), or None."""
    from . import cover as CV
    n = cfg.get("news", {})
    subject, hook = CV.split_cover(script)
    bg = tmp / "thumb_bg.png"
    made = False
    cand = []
    # the frame that SHOWS the story (the stolen car, the diner robbery) - what the benchmark's covers are built on
    facts_p = vdir / "facts.json"
    fc_ = (read_json(facts_p).get("footage_check") or {}) if facts_p.exists() else {}
    # key_refs only when written with the same numbering as this script (older checks used their own)
    keys = fc_.get("key_refs") if fc_.get("ref_scheme") == script.get("ref_scheme") else None
    cs_ = script.get("cover_shot")
    if isinstance(cs_, dict) and 1 <= int(cs_.get("v", 0)) <= len(footage):        # picked by eye in the storyboard
        vi_, t_ = int(cs_["v"]) - 1, float(cs_["t"])
        host = next((c for c in footage[vi_].get("scenes") or [] if float(c["start"]) <= t_ < float(c["end"])), {})
        try:
            if not cfg.get("_draft"):
                F.ensure_hd(footage[vi_], [(max(0.0, t_ - 0.5), t_ + 1.5)], cfg, Path(cfg["work_dir"]))
        except Exception:  # noqa: BLE001
            pass
        cand.append((vi_, {**host, "start": t_, "end": t_ + 1.0, "focus_x": cs_.get("x", 0.5), "junk": False}))
    for r_ in [script.get("cover_scene")] + list(keys or []):
        ref = refs.get(str(r_))
        if ref and not ref[1].get("junk") and not ref[1].get("facecam") and ref not in cand:
            cand.append(ref)
    cand += [(sh["vi"], sh["scene"]) for sh in shots if sh.get("file") and sh.get("first") and sh.get("vi") is not None][:3]
    for vi, sc in cand:
        try:
            loc = F.locate(footage[vi], float(sc["start"]), allow_proxy=True)
            if not loc:
                continue
            f, lt, _hd = loc
            length = max(0.5, min(float(sc["end"]) - float(sc["start"]), 8.0, _dur(f) - lt - 0.1))
            chain, _ = _frame_chain(f, sc, "short", cfg)
            tb = FX.best_frame_time(f, lt, lt + length, 6)
            _grab(f, tb, bg, chain)
            made = True
            break
        except Exception:  # noqa: BLE001
            continue
    if not made:
        _grab(video, min(1.2, total - 0.2), bg)
    # 1) the scene: AI picture grounded on 1-2 real frames, else the real frame
    scene = bg
    prompt = str(script.get("cover_scene_prompt") or "").strip()
    if prompt and not cfg.get("_draft"):
        refs_img = [bg]
        try:
            from PIL import Image
            Image.open(bg).convert("RGB").save(tmp / "cover_ref.jpg", quality=85)
            refs_img = [tmp / "cover_ref.jpg"]
        except Exception:  # noqa: BLE001
            pass
        # a repair round reuses the picture unless the cover idea changed (every AI picture costs ~4 cents)
        sig, sig_f = f"{prompt}|{script.get('cover_shot')}", tmp / "cover_ai.txt"
        if (tmp / "cover_ai.png").exists() and sig_f.exists() and sig_f.read_text(encoding="utf-8") == sig:
            ai = tmp / "cover_ai.png"
        else:
            ai = CV.ai_background(prompt, tmp / "cover_ai.png", cfg, refs_img)
            if ai:
                sig_f.write_text(sig, encoding="utf-8")
        if ai:
            scene = ai
        else:
            qa.append("cover uses a real footage frame (no AI cover image: set GEMINI_API_KEY with image access, "
                      "or news.cover_ai: off to silence this)")
    # 2) the creator's face, when the story is about them and a facecam was detected
    face = None
    if script.get("cover_face", True) and n.get("cover_face", True) and not cfg.get("_draft"):
        face = _best_face(footage, cfg, tmp, CV)
    try:
        if script.get("storyboard") and n.get("cover_lab", True):
            return _cover_lab(vdir, script, footage, cand, scene, bg, face, subject, hook, tmp, cfg, logo, CV)
        out = CV.compose(scene, subject, hook, vdir / "thumbnail.jpg", face, logo,
                         accent=_rgb(str(n.get("accent", "#FFE600"))))
        return out
    except Exception as e:  # noqa: BLE001
        warn(f"   designed cover failed ({str(e)[:100]}) - using the older layout")
        qa.append("thumbnail.jpg uses the older layout (designed cover failed)")
    try:
        cover = _bmp(script.get("cover_text") or script.get("thumbnail_text") or script.get("title", ""))
        FX.make_short_thumbnail(bg, cover, _bmp(script.get("cover_tag") or ""), vdir / "thumbnail.jpg", pc, logo,
                                accent=_rgb(str(n.get("accent", "#FFE600"))))
    except Exception:  # noqa: BLE001
        run(["ffmpeg", "-y", "-v", "error", "-i", str(bg), "-q:v", "2", str(vdir / "thumbnail.jpg")])
    return None


def _cover_lab(vdir, script, footage, cand, scene, bg, face, subject, hook, tmp, cfg, logo, CV) -> Path:
    """Up to 6 finished covers (AI scene / real frames, with and without the face, different words) -> the one that
    wins at phone size. A repair round keeps the winner unless the cover picture or words changed."""
    acc = _rgb(str(cfg.get("news", {}).get("accent", "#FFE600")))
    out, won, sig_f = vdir / "thumbnail.jpg", tmp / "cover_won.jpg", tmp / "cover_won.txt"
    opts = [c for c in script.get("cover_options") or [] if isinstance(c, dict) and c.get("hook")]
    sig = f"{script.get('cover_shot')}|{subject}|{hook}|{opts}|{cfg.get('news', {}).get('cover_style', 'clean')}"
    if won.exists() and sig_f.exists() and sig_f.read_text(encoding="utf-8") == sig:
        out.write_bytes(won.read_bytes())
        return out
    # (picture, cut-out face, headline height). On real frames the person's face is in the upper half: the headline goes
    # below it - across the eyes it kills the cover (Triggered Insaan Short, 25 Dec)
    LOW = 1190
    bgs = [(scene, face, None)]
    if scene != bg:
        bgs += [(bg, None, LOW)]
    else:
        bgs += [(scene, None, LOW)]
    for k, (vi, sc) in enumerate(cand[1:4]):                        # other strong real frames
        try:
            loc = F.locate(footage[vi], float(sc["start"]) + 0.3, allow_proxy=True)
            if loc:
                f2 = tmp / f"cover_bg{k}.png"
                _grab(loc[0], loc[1], f2, _frame_chain(loc[0], sc, "short", cfg)[0])
                bgs.append((f2, None, LOW))
        except Exception:  # noqa: BLE001
            continue
    words = [(subject, hook)] + [(c.get("big") or subject, c["hook"]) for c in opts]
    made = []
    if cfg.get("news", {}).get("cover_style", "clean") == "clean":
        # the picture under the words (safe) and full screen; the real face above the scene; then other strong real frames
        plan = [(bgs[0][0], None, True, 0), (bgs[0][0], None, False, 0), (bg, face, True, 0)]
        plan += [(b_, None, True, 0) for b_, _f, _c in bgs[1:] if b_ != bgs[0][0]][:2] + [(bgs[0][0], None, True, 1)]
        plan = [p for k, p in enumerate(plan) if p not in plan[:k] and (k != 2 or face) and p[3] < len(words)]
        for b_, fc, push, w in plan[:6]:
            try:
                made.append(CV.clean(b_, *words[w], tmp / f"cover_v{len(made)}.jpg", logo, acc, push, fc))
            except Exception as e:  # noqa: BLE001
                warn(f"   a cover variant failed ({str(e)[:60]})")
        bgs = [] if made else bgs
    for k, (b_, fc, cen) in enumerate(bgs[:4]):
        for su, ho in ([words[0]] if k > 1 else words[:2]):
            try:
                made.append(CV.compose(b_, su, ho, tmp / f"cover_v{len(made)}.jpg", fc, logo, accent=acc, center=cen))
            except Exception as e:  # noqa: BLE001
                warn(f"   a cover variant failed ({str(e)[:60]})")
    if not made:
        raise RuntimeError("no cover variant could be made")
    best = made[CV.pick_by_eye(made[:6], str(script.get("title", "")), cfg)]
    out.write_bytes(Path(best).read_bytes())
    won.write_bytes(Path(best).read_bytes())
    sig_f.write_text(sig, encoding="utf-8")
    return out


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 255, 230, 0


def thumbnail_prompt(script: dict, fmt: str = "short") -> str:
    """A ready-to-paste prompt for a free image tool (Gemini app / ChatGPT / Bing Image Creator / Ideogram)."""
    from .cover import split_cover
    subject, hook = split_cover(script)
    scene = str(script.get("cover_scene_prompt") or script.get("title") or "").strip().rstrip(".")
    ratio = "9:16 vertical (1080x1920)" if fmt == "short" else "16:9 (1280x720)"
    return ("THUMBNAIL PROMPT (paste into Gemini / ChatGPT / Bing Image Creator / Ideogram; attach a clear frame of "
            "the game or the creator if you want it to match - optional):\n"
            f"Create a {ratio} YouTube {'Shorts ' if fmt == 'short' else ''}thumbnail in the style of top gaming news "
            f"channels. Scene: {scene}. Hyper-detailed, cinematic, very saturated colours, dramatic lighting, sharp focus, "
            "AAA game key-art look. "
            f"In the upper-middle, the words \"{subject.upper()}\" in huge bold white italic condensed letters with a thick "
            "black outline and drop shadow" + (f", and directly under it a bright yellow slanted banner with the words "
                                               f"\"{hook.upper()}\" in bold black italic letters" if hook else "")
            + ". Spell the words exactly, no other text, no logos, no watermarks. Keep the bottom fifth simple "
            "(the Shorts buttons cover it). Do not make it look like a real person unless I attached their photo.")


def write_pack(vdir: Path, script: dict, facts: dict, meta: dict, timeline, total: float, fmt: str, cfg: dict,
               qa: list[str] | None = None) -> None:
    from .research import clean_sources
    beats = script["beats"]
    n = cfg.get("news", {})
    cat = "Entertainment" if str(script.get("category", "gaming")).lower().startswith("ent") else "Gaming"
    extra = n.get("extra_hashtags_entertainment" if cat == "Entertainment" else "extra_hashtags_gaming") \
        or n.get("extra_hashtags", [])
    about = (str(script.get("title", "")) + " " + " ".join(str(t) for t in script.get("tags") or [])).lower()
    tags = []                                   # hashtags (3-5 in the description), most specific first
    for t in list(script.get("hashtags") or [])[:4] + list(extra):
        t = "#" + re.sub(r"[^\w]", "", str(t).lstrip("#"), flags=re.UNICODE)
        low = t.lower()
        if len(t) < 3 or (fmt == "long" and low == "#shorts"):
            continue
        if cat == "Entertainment" and low in ("#gamingnews", "#gaming", "#gta6"):
            continue
        if low in ("#gta6", "#gtavi", "#gta5", "#gtasix") and "gta" not in about:
            continue                            # "#gta6" was stamped on every gaming Short, even Marvel's Iron Man
        if low not in [x.lower() for x in tags]:
            tags.append(t)
    keep_shorts = [x for x in tags if x.lower() == "#shorts"] if fmt == "short" else []
    tags = [x for x in tags if x.lower() != "#shorts"][:5] + keep_shorts
    kw = []                                     # YouTube tags field: specific search phrases
    for t in list(script.get("tags") or []):
        t = str(t).strip().replace("#", "")[:60]
        if t and t.lower() not in [x.lower() for x in kw]:
            kw.append(t)
    while sum(len(x) + 1 for x in kw) > 480:
        kw.pop()
    chapters = ""
    if fmt == "long":
        rows, last = [], None
        for j, s0, _ in timeline:
            ch = beats[j].get("chapter")
            if ch and ch != last:
                last = ch
                m, s = divmod(int(s0), 60)
                rows.append(f"{m}:{s:02d} {ch}")
        if rows and not rows[0].startswith("0:00"):
            rows[0] = "0:00 " + rows[0].split(" ", 1)[1]
        chapters = "\n".join(rows)
    srcs = "\n".join(f"- {s.get('title', '')[:90]}: {s.get('url', '')}" for s in clean_sources(facts.get("sources") or [])[:8])
    credits = "\n".join(f"- {c.get('name', '')}: {c.get('video_url') or c.get('channel_url', '')}"
                        for c in meta.get("creators") or [])
    confirmed = "\n".join(f"✔ {x}" for x in (facts.get("confirmed") or [])[:4])
    claimed = "\n".join(f"? {x}" for x in (facts.get("claimed") or [])[:3])
    parts = [script.get("description", ""), ""]
    if (confirmed or claimed) and fmt == "long":       # Shorts: the story paragraphs already say it cleanly
        parts += ["What's confirmed / what's only claimed:", confirmed, claimed, ""]
    if chapters:
        parts += ["Chapters:", chapters, ""]
    if srcs:
        parts += ["Sources:", srcs, ""]
    if credits:
        parts += ["Gameplay / clips:", credits, "Clips used for commentary and news reporting.", ""]
    parts += ["Voice-over is AI-generated. Facts checked against the sources above."]
    footer = str(n.get("channel_footer") or "").strip()
    if footer:
        parts += ["", footer]
    parts += ["", " ".join(tags)]
    desc = "\n".join(p_ for p_ in parts if p_ is not None)
    title = script.get("title", "")[:95]
    question = str(script.get("comment_question") or "").strip() or \
        ((script.get("description") or "").strip().splitlines()[-1] if (script.get("description") or "").strip()
         else "Aapki kya raay hai?")
    ig = "\n".join([title, "", script.get("description", ""), "",
                    ("Credits: " + ", ".join(c.get("name", "") for c in meta.get("creators") or [])) if meta.get("creators") else "",
                    "", " ".join(tags[:15])])
    qa = [q for q in dict.fromkeys(qa or []) if q]
    auto = ("AUTO-CHECK (the agent flagged these - look at them first):\n" + "\n".join(f"  ! {q}" for q in qa) + "\n\n") if qa else \
        "AUTO-CHECK: nothing flagged.\n\n"
    thumb_note = ("THUMBNAIL: thumbnail.jpg (1080x1920). YouTube Studio -> Content -> Shorts -> pencil -> Thumbnail -> "
                  "Upload file. If your channel has no upload button yet, pick the first frame in the YouTube app.\n\n"
                  if fmt == "short" else "")
    thumb_note += thumbnail_prompt(script, fmt) + "\n\n"
    (vdir / "upload.txt").write_text(
        f"=== YOUTUBE ({'LONG VIDEO' if fmt == 'long' else 'SHORT'}) ===\nTITLE:\n{title}\n\nCATEGORY: {cat}\n\n"
        f"DESCRIPTION (paste into an EMPTY box - story must be the first line):\n{desc}\n\n"
        f"TAGS (paste into Show more -> Tags):\n{', '.join(kw)}\n\n"
        f"PINNED COMMENT (post it right after publishing, then Pin):\n{question} 👇\n"
        f"Aisi khabrein roz chahiye? Subscribe karo + 🔔 bell dabao!\n\n{thumb_note}=== INSTAGRAM REELS ===\n{ig}\n\n"
        f"=== CHECK BEFORE POSTING ===\n{auto}[ ] Watched the whole video  [ ] Facts match the sources  "
        f"[ ] Footage channels approved in creators.yaml\nLength: {total:.0f}s\n", encoding="utf-8")
    write_json(vdir / "upload.json", {"title": title, "description": desc, "tags": kw, "hashtags": tags,
                                      "category": cat, "category_id": "24" if cat == "Entertainment" else "20",
                                      "duration": total, "pinned_comment": question, "qa": qa})
    write_json(vdir / "moment.json", {"format": "episode" if fmt == "long" else "short",
                                      "creators": meta.get("creators") or [], "concept": script.get("description", "")})
