"""Audio-led editor: narration first (few TTS calls, pauses squeezed out), then the footage is cut to the voice.

Long video: 1920x1080, chapter cards, captions, source credits.  Short: 1080x1920, title bar, big word captions.
Raw beats play the original clip audio (max 10 s) with no narration.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

from .. import audio as A
from ..captions import _esc, _ts, build_ass
from ..render import _filter_path, make_thumbnail
from ..utils import (SAMPLE_RATE, ensure_dir, load_audio, log, media_duration, read_json, run, save_wav,
                     slugify, video_encoder_args, video_size, warn, write_json)
from ..voices import synth_lines
from .footage import locate

FPS = 30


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
        c["captions"].update({"size": int(n.get("short_caption_size", 96)), "position_from_bottom": 620,
                              "words_per_chunk": 2, "title_size": 64, "title_margin": 210, "credit_margin": 120,
                              "enabled": True, "show_credit": False})
    return c


def _squeeze_pauses(src: Path, out: Path, cfg: dict) -> None:
    """Shorten every pause longer than ~0.35 s to 0.15 s and apply the narration speed."""
    speed = float(cfg.get("news", {}).get("speech_speed", 1.0))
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


def _hl(text: str) -> str:
    """*word* -> yellow highlight; the rest white."""
    out = _esc(text)
    return re.sub(r"\*([^*]+)\*", lambda m: "{\\c&H0000E6FF&}" + m.group(1) + "{\\c&H00FFFFFF&}", out)


def _fx(fmt: str, W: int, H: int, total: float, script: dict, cfg: dict, font: str):
    """Animated cover (Shorts), subscribe reminders and the end card. Returns (styles, events, logo_slots)."""
    n = cfg.get("news", {})
    name = str(n.get("channel_name") or "Khabar Yaha Waha Ki")
    u = W / 1080 if fmt == "short" else H / 1080        # scale unit
    styles = [f"Style: Fx,{font},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
              f"Style: Cover,{font},{int(112 * u)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,"
              f"{int(9 * u)},{int(4 * u)},5,{int(70 * u)},{int(70 * u)},0,1",
              f"Style: Btn,{font},{int(64 * u)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,0,0,5,0,0,0,1"]
    ev, logos = [], []
    box = lambda t0, t1, a, fade=(0, 0): (f"Dialogue: 5,{_ts(t0)},{_ts(t1)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H000000&"
                                          f"\\1a&H{a}&\\fad({fade[0]},{fade[1]})}}m 0 0 l {W} 0 {W} {H} 0 {H}{{\\p0}}")
    # 1) COVER - the first frame decides the swipe (and is the Short's thumbnail)
    if fmt == "short":
        cs = float(n.get("cover_seconds", 1.6))
        cover = str(script.get("cover_text") or script.get("thumbnail_text") or script.get("title", ""))
        cover = "".join(ch for ch in cover if ord(ch) < 0x2000).strip()
        tag = "".join(ch for ch in str(script.get("cover_tag") or "VIRAL") if ord(ch) < 0x2000).strip().upper()[:14]
        ev.append(box(0, cs, "70", (0, 220)))
        tw = 46 * len(tag) * u + 80 * u
        ev.append(f"Dialogue: 6,{_ts(0.05)},{_ts(cs)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H1A1AE6&\\bord0\\fad(0,200)"
                  f"\\t(0,150,\\fscx104\\fscy104)\\t(150,260,\\fscx100\\fscy100)}}{_rrect((W - tw) / 2, 560 * u, tw, 96 * u, 20 * u)}{{\\p0}}")
        ev.append(f"Dialogue: 7,{_ts(0.05)},{_ts(cs)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{608 * u:.0f})\\fs{int(58 * u)}\\fad(0,200)}}{_esc(tag)}")
        ev.append(f"Dialogue: 7,{_ts(0.12)},{_ts(cs)},Cover,,0,0,0,,{{\\pos({W / 2:.0f},{900 * u:.0f})\\fscx60\\fscy60"
                  f"\\t(0,170,\\fscx112\\fscy112)\\t(170,300,\\fscx100\\fscy100)\\fad(0,220)}}{_hl(cover.upper())}")
        logos.append({"t0": 0.0, "t1": cs, "size": int(150 * u), "x": int(W / 2 - 75 * u), "y": int(330 * u)})
    # 2) SUBSCRIBE reminder pill (middle of a Short; at 30% and 65% of a long video)
    marks = [0.45] if fmt == "short" else [0.30, 0.65]
    for m in marks:
        t0 = total * m
        if fmt == "short" and t0 < float(n.get("cover_seconds", 1.6)) + 3:
            continue
        pw, ph = 560 * u, 110 * u
        px, py = (W - pw) / 2, (H * 0.74 if fmt == "short" else H - 210 * u)
        ev.append(f"Dialogue: 6,{_ts(t0)},{_ts(t0 + 2.4)},Fx,,0,0,0,,{{\\an7\\pos(0,0)\\p1\\1c&H0000CC&\\bord0\\fad(150,200)"
                  f"\\t(0,160,\\fscx103\\fscy103)\\t(160,320,\\fscx100\\fscy100)\\t(900,1050,\\fscx103\\fscy103)"
                  f"\\t(1050,1200,\\fscx100\\fscy100)}}{_rrect(px, py, pw, ph, ph / 2)}{{\\p0}}")
        ev.append(f"Dialogue: 7,{_ts(t0)},{_ts(t0 + 2.4)},Btn,,0,0,0,,{{\\pos({W / 2:.0f},{py + ph / 2:.0f})\\fs{int(54 * u)}"
                  f"\\fad(150,200)}}SUBSCRIBE KARO")
    # 3) END CARD - logo, name, SUBSCRIBE -> SUBSCRIBED
    es = float(n.get("endcard_seconds", 2.8)) * (1.0 if fmt == "short" else 1.6)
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
              f"\\fad(200,0)}}Roz ki gaming + entertainment khabar")
    sz = int(260 * u)
    logos.append({"t0": e0 + 0.15, "t1": total, "size": sz, "x": int(W / 2 - sz / 2), "y": int(cy - 40 * u - sz)})
    return styles, ev, logos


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


def _stack_filter(sw: int, sh: int, focus_x: float, cam) -> str:
    """Streamer layout for Shorts: the person on top, the game below (what the viral clip channels do)."""
    W, H = 1080, 1920
    fx = float(focus_x if focus_x is not None else 0.5)
    box = _cam_box(cam, sw, sh) if cam else None
    if box:
        cx, cy, cw, ch = box
        top_h = 760
        top = (f"crop={min(cw, sw - cx)}:{min(ch, sh - cy)}:{cx}:{cy},"
               f"scale={W}:{top_h}:force_original_aspect_ratio=increase,crop={W}:{top_h}")
    else:                                   # no facecam box: show the whole stream frame (face included) on top
        top_h = _even(W * sh / sw)
        top = f"scale={W}:{top_h}"
    bot_h = H - top_h
    gw = min(sw, _even(sh * W / bot_h))
    gx = int(min(max(fx * sw - gw / 2, 0), max(0, sw - gw)))
    return (f"split=2[t][g];[t]{top},setsar=1[top];[g]crop={gw}:{sh}:{gx}:0,scale={W}:{bot_h},setsar=1[bot];"
            f"[top][bot]vstack=inputs=2,setsar=1")


def _luma(f, t: float) -> float:
    """Average brightness (0-255) of one frame - used to never open on a black/dark frame."""
    try:
        import subprocess
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(f), "-frames:v", "1",
                              "-vf", "scale=32:32,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, timeout=30).stdout
        return float(np.frombuffer(raw, dtype=np.uint8).mean()) if raw else 128.0
    except Exception:  # noqa: BLE001
        return 128.0


def _layout_filter(fmt: str, sw: int, sh: int, focus_x: float, cfg: dict, cam=None, stack: bool = False) -> str:
    W, H = (1920, 1080) if fmt == "long" else (1080, 1920)
    mode = cfg.get("news", {}).get("short_layout", "crop") if fmt == "short" else "fit"
    if fmt == "short" and sw / sh > 1.2 and (stack or _cam_box(cam, sw, sh) if cam else stack):
        return _stack_filter(sw, sh, focus_x, cam)
    if fmt == "short" and mode == "crop" and sw / sh > 0.7:
        cw = int(round(sh * W / H / 2)) * 2
        x = int(min(max(float(focus_x if focus_x is not None else 0.5) * sw - cw / 2, 0), max(0, sw - cw)))
        return f"crop={cw}:{sh}:{x}:0,scale={W}:{H},setsar=1"
    # fit with blurred background (handles vertical clips in long videos and wide clips in blurfill shorts)
    return (f"split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2,"
            f"eq=brightness=-0.08[bg];[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")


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


def _scene_lookup(footage: list[dict]) -> dict:
    refs = {}
    for vi, it in enumerate(footage):
        for sj, sc in enumerate(sorted(sorted(it.get("scenes") or [], key=lambda s: -float(s.get("score", 0)))[:40],
                                       key=lambda s: s["start"])):
            refs[f"v{vi + 1}#{sj + 1}"] = (vi, sc)
    return refs


def produce_news(vdir: Path, cfg: dict, engine: str | None = None) -> Path:
    vdir = Path(vdir)
    meta = read_json(vdir / "meta.json")
    fmt = meta["format"]
    script = read_json(vdir / "script.json")
    footage = read_json(vdir / "footage.json") if (vdir / "footage.json").exists() else []
    facts = read_json(vdir / "facts.json") if (vdir / "facts.json").exists() else {}
    pc = _profile(cfg, fmt)
    W, H = pc["video"]["width"], pc["video"]["height"]
    tmp = ensure_dir(Path(cfg.get("work_dir", "work")) / "news_tmp" / f"{vdir.parent.name}_{vdir.name}")
    beats = script["beats"]
    if not beats:
        raise RuntimeError("script has no beats")
    topic = read_json(vdir / "topic.json") if (vdir / "topic.json").exists() else {}
    people = [str(x).lower() for x in [topic.get("creator")] + list(topic.get("names") or []) if x and len(str(x)) > 2]
    creator_vid = {vi for vi, it in enumerate(footage)
                   if any(p in (str(it.get("channel", "")) + " " + str(it.get("title", ""))).lower() for p in people)}

    # ---------------- 1) narration: consecutive narrated beats -> chunks -> few TTS calls
    max_chars = int(cfg.get("news", {}).get("tts_chunk_chars", 900 if fmt == "long" else 2000))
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
    n = cfg.get("news", {})
    lines = [{"speaker": "narrator", "start": 0, "end": 0,
              "text": " ".join((beats[j].get("speak") or beats[j]["narration"]) for j in p["beats"]),
              "style": n.get("narrator_style", "energetic Hindi YouTube storyteller, steady natural pace, "
                                               "excited and clear, no long pauses")}
             for p in pieces if p["kind"] == "narr"]
    vcfg = dict(cfg)
    vcfg["voice"] = dict(cfg["voice"])
    nv = dict(n.get("narrator_voices") or {})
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
        engine = engine or n.get("voice_engine") or cfg["voice"]["engine"]
        synth_lines(tts_script, engine, vcfg, Path(cfg["work_dir"]) / "tts_cache",
                    {"narrator": nv[engine]} if nv.get(engine) else None)

    # ---------------- 2) timeline (beats get times from their share of words in the take)
    refs = _scene_lookup(footage)
    t = 0.0
    li = 0
    timeline = []    # (beat_index, start, end)
    narr_audio = []  # (wav, start)
    raw_audio = []   # (vi, scene, start, dur)
    for p in pieces:
        if p["kind"] == "narr":
            ln = lines[li]
            li += 1
            sq = tmp / f"narr_{li:02d}.wav"
            _squeeze_pauses(Path(ln["audio"]), sq, cfg)
            dur = media_duration(sq)
            narr_audio.append((sq, t))
            # share of the take = share of what is actually SPOKEN (Devanagari, numbers written out),
            # then every beat boundary is snapped to the real pause between sentences in the audio
            weights = [max(1, len((beats[j].get("speak") or beats[j]["narration"]).replace(" ", "")))
                       for j in p["beats"]]
            tot = sum(weights)
            pauses = _pauses(sq)
            bounds, acc = [0.0], 0.0
            for w in weights[:-1]:
                acc += dur * w / tot
                near = [m for m in pauses if abs(m - acc) <= 1.6 and m > bounds[-1] + 0.6]
                bounds.append(min(near, key=lambda m: abs(m - acc)) if near else acc)
            bounds.append(dur)
            for k, j in enumerate(p["beats"]):
                timeline.append((j, t + bounds[k], t + bounds[k + 1]))
            t += dur + 0.12
        else:
            j = p["beats"][0]
            d = float(beats[j].get("raw_seconds") or 6)
            ref = refs.get(str(beats[j].get("scene")))
            if ref:
                d = min(d, max(2.0, ref[1]["end"] - ref[1]["start"]), 10.0)
                raw_audio.append((ref[0], ref[1], t, d))
            timeline.append((j, t, t + d))
            t += d + 0.1
    total = t + (0.6 if fmt == "short" else 1.5)

    # ---------------- 3) shots: cut footage to the voice (new shot every few seconds)
    max_shot = float(n.get("max_shot_seconds", 4.5 if fmt == "short" else 6.0))
    used: dict = {}
    vid_scenes = {vi: [sc for (v, sc) in refs.values() if v == vi] for vi in range(len(footage))}
    card_bg = None
    shots = []

    def _covered(vi, sc):
        it = footage[vi]
        if it.get("sections"):
            return any(s["start"] <= sc["start"] < s["end"] for s in it["sections"])
        if it.get("hd") or it.get("proxy"):
            return True
        return any(s["start"] <= sc["start"] < s["end"] for s in it.get("lowres_sections") or [])

    spare = [r for r in refs.values() if _covered(*r)]
    spare.sort(key=lambda r: -float(r[1].get("score", 5) or 5))
    spare_i = 0
    for j, s0, e0 in timeline:
        b = beats[j]
        ref = refs.get(str(b.get("scene")))
        if not ref and not b.get("raw") and spare:
            ref = spare[spare_i % len(spare)]   # no matching scene -> best unused footage, never a blank card
            spare_i += 1
        span = e0 - s0
        k = 0
        pos = s0
        while pos < e0 - 0.05:
            d = min(max_shot, e0 - pos)
            if e0 - (pos + d) < 1.0:
                d = e0 - pos
            src = None
            if ref:
                vi, sc = ref
                pool = sorted(vid_scenes.get(vi) or [sc], key=lambda x: x["start"])
                pick = sc if k == 0 else pool[(pool.index(sc) + k) % len(pool)] if sc in pool else sc
                key = (vi, round(pick["start"], 1))
                off = used.get(key, 0.0)
                st = pick["start"] + off
                if b.get("raw"):
                    st = pick["start"]
                used[key] = off + d
                loc = locate(footage[vi], st)
                if loc and Path(loc[0]).exists():
                    src = (loc[0], loc[1], pick.get("focus_x", 0.5), pick.get("facecam"), vi in creator_vid)
            shots.append({"beat": j, "start": pos, "dur": d, "src": src})
            pos += d
            k += 1
        if span <= 0:
            continue
    if not footage or not any(s["src"] for s in shots):
        warn("No usable footage - building the video from text cards.")
    W_, H_ = W, H
    seg_files = []
    venc = video_encoder_args(cfg, 17)      # shots are re-encoded once more at the end - keep them crisp
    for si, sh in enumerate(shots):
        out = tmp / f"shot_{si:04d}.mp4"
        if sh["src"]:
            f, lt, fx, cam, stack = sh["src"]
            try:
                fd = media_duration(f)
                lt = max(0.0, min(lt, fd - sh["dur"] - 0.05))
                if si < 2:                      # the first second decides the swipe: skip dark/black frames
                    for _ in range(5):
                        if _luma(f, lt + 0.2) >= 45 or lt + sh["dur"] + 1.5 > fd:
                            break
                        lt += 1.5
                sw, shh = video_size(f)
                flt = _layout_filter(fmt, sw, shh, fx, cfg, cam=cam, stack=stack)
                run(["ffmpeg", "-y", "-v", "error", "-ss", f"{lt:.3f}", "-i", str(f), "-t", f"{sh['dur']:.3f}", "-an",
                     "-filter_complex", f"[0:v]{flt},fps={FPS},format=yuv420p[v]", "-map", "[v]", *venc, str(out)])
                seg_files.append(out)
                continue
            except Exception as e:  # noqa: BLE001
                warn(f"   shot {si} failed ({str(e)[:80]}) - using a card")
        if card_bg is None:
            card_bg = _card_frame(tmp / "card_bg.png", fmt, footage)
        run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(card_bg), "-t", f"{sh['dur']:.3f}",
             "-vf", f"scale={W_}:{H_},zoompan=z='min(zoom+0.0008,1.08)':d=1:s={W_}x{H_}:fps={FPS},format=yuv420p",
             *venc, str(out)])
        seg_files.append(out)
    # tail
    tail = tmp / "shot_tail.mp4"
    last = seg_files[-1]
    run(["ffmpeg", "-y", "-v", "error", "-sseof", "-0.2", "-i", str(last), "-frames:v", "1", str(tmp / "tail.png")])
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(tmp / "tail.png"), "-t", f"{max(0.3, total - t):.2f}",
         "-vf", f"fps={FPS},format=yuv420p", *venc, str(tail)])
    seg_files.append(tail)
    lst = tmp / "concat.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in seg_files), encoding="utf-8")
    video = tmp / "video.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-c", "copy", video.name], cwd=tmp)

    # ---------------- 4) audio: narration + raw clip sound + ducked music, loudness normalised
    track = np.zeros(int((total + 1) * SAMPLE_RATE), dtype=np.float32)
    for wav, st in narr_audio:
        s = load_audio(wav)
        i = int(st * SAMPLE_RATE)
        track[i:i + len(s)] += s[: len(track) - i]
    peak = float(np.max(np.abs(track))) or 1.0
    track *= 0.85 / peak
    for vi, sc, st, d in raw_audio:
        loc = locate(footage[vi], sc["start"])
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
            i = int(st * SAMPLE_RATE)
            track[i:i + len(s)] += s[: len(track) - i]
        except Exception as e:  # noqa: BLE001
            warn(f"   raw clip audio failed: {str(e)[:80]}")
    dialogue = tmp / "dialogue.wav"
    save_wav(dialogue, track[: int(total * SAMPLE_RATE)])
    mix = A.final_mix(dialogue, None, total, pc, tmp / "mix.wav", seed=str(vdir))

    # ---------------- 5) captions, title bar, cards, chapter titles, credits
    cap_lines = [{"speaker": "narrator", "text": beats[j]["narration"], "t0": s0, "t1": e0}
                 for j, s0, e0 in timeline if beats[j]["narration"]]
    creators = meta.get("creators") or []
    credit = ("Clips: " + ", ".join(c.get("name", "") for c in creators[:3] if c.get("name"))) if creators else ""
    if fmt == "short":   # title bar on the seam between face (top) and game (bottom), never over the face
        pc["captions"]["title_margin"] = int(cfg.get("news", {}).get("short_title_margin", 640))
    ass = build_ass({"characters": [{"id": "narrator"}], "lines": cap_lines,
                     "hook_text": "".join(ch for ch in script.get("title", "") if ord(ch) < 0x2000).strip() if fmt == "short" else ""},
                    total, pc, vdir / "captions.ass", credit)
    extra_style = (f"Style: Card,{pc['captions']['font']},{90 if fmt == 'long' else 84},&H0000E6FF,&H00FFFFFF,"
                   f"&H00000000,&HA0000000,-1,0,0,0,100,100,1,0,3,14,0,5,80,80,0,1")
    chap_style = (f"Style: Chapter,{pc['captions']['font']},{76 if fmt == 'long' else 64},&H00FFFFFF,&H00FFFFFF,"
                  f"&H001A1AE6,&H001A1AE6,-1,0,0,0,100,100,1,0,3,20,0,8,80,80,{140 if fmt == 'long' else 360},1")
    txt = ass.read_text(encoding="utf-8").replace("\n[Events]", f"\n{extra_style}\n{chap_style}\n\n[Events]")
    ev = []
    last_ch = None
    for j, s0, e0 in timeline:
        b = beats[j]
        if b.get("card"):
            ev.append(f"Dialogue: 3,{_ts(s0)},{_ts(min(e0, s0 + 3.5))},Card,,0,0,0,,{{\\fad(120,150)}}{_esc(str(b['card']).upper())}")
        if fmt == "long" and b.get("chapter") and b["chapter"] != last_ch:
            last_ch = b["chapter"]
            ev.append(f"Dialogue: 4,{_ts(s0)},{_ts(s0 + 3.2)},Chapter,,0,0,0,,{{\\fad(150,200)}}{_esc(b['chapter'])}")
    W_, H_ = (1920, 1080) if fmt == "long" else (1080, 1920)
    fx_styles, fx_ev, logo_slots = _fx(fmt, W_, H_, total, script, cfg, pc["captions"]["font"])
    txt = txt.replace("\n[Events]", "\n" + "\n".join(fx_styles) + "\n\n[Events]", 1)
    if fmt == "short":   # title bar from the end of the cover to the end card
        cs = float(cfg.get("news", {}).get("cover_seconds", 1.6))
        es = float(cfg.get("news", {}).get("endcard_seconds", 2.8))
        txt = re.sub(r"Dialogue: 2,[^,]*,[^,]*(,Title,)",
                     lambda m: f"Dialogue: 2,{_ts(cs)},{_ts(max(cs + 1, total - es))}" + m.group(1), txt)
    ass.write_text(txt + "\n".join(ev + fx_ev) + "\n", encoding="utf-8")

    # ---------------- 6) final render
    title_slug = slugify(script.get("title", "video"), 40)
    out = vdir / f"{title_slug}.mp4"
    for old in vdir.glob("*.mp4"):
        old.unlink(missing_ok=True)
    logo = _logo_file(cfg)
    inputs = ["-i", str(video.resolve()), "-i", str(mix.resolve())]
    graph = f"[0:v]ass='{_filter_path(ass, vdir)}'[v0]"
    last = "v0"
    if logo and logo_slots:
        inputs += ["-loop", "1", "-i", str(logo.resolve())]
        graph += f";[2:v]format=rgba,split={len(logo_slots)}" + "".join(f"[lg{k}]" for k in range(len(logo_slots)))
        for k, sl in enumerate(logo_slots):
            graph += (f";[lg{k}]scale={sl['size']}:{sl['size']},fade=t=in:st={sl['t0']:.2f}:d=0.2:alpha=1[l{k}]"
                      f";[{last}][l{k}]overlay={sl['x']}:{sl['y']}:enable='between(t,{sl['t0']:.2f},{sl['t1']:.2f})'"
                      f":shortest=1[v{k + 1}]")
            last = f"v{k + 1}"
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", f"[{last}]", "-map", "1:a",
         "-t", f"{total:.3f}", *video_encoder_args(cfg, int(cfg.get('news', {}).get('final_crf', 18))),
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out.name], cwd=vdir)
    if fmt == "short":      # the animated cover IS the thumbnail: save that frame for the upload
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{min(1.0, total / 3):.2f}", "-i", out.name, "-frames:v", "1",
             "-q:v", "2", "thumbnail.jpg"], cwd=vdir)
    else:
        hook_t = timeline[0][1] + 0.5 if timeline else 0.5
        thumb_text = "".join(ch for ch in (script.get("thumbnail_text") or script.get("title", "")) if ord(ch) < 0x2000)
        make_thumbnail(out, min(hook_t + 2, total - 0.3), thumb_text, vdir / "thumbnail.jpg", pc)
    write_pack(vdir, script, facts, meta, timeline, total, fmt, cfg)
    log(f"Ready: {out}  ({total:.0f}s)")
    return out


def write_pack(vdir: Path, script: dict, facts: dict, meta: dict, timeline, total: float, fmt: str, cfg: dict) -> None:
    beats = script["beats"]
    n = cfg.get("news", {})
    cat = "Entertainment" if str(script.get("category", "gaming")).lower().startswith("ent") else "Gaming"
    extra = n.get("extra_hashtags_entertainment" if cat == "Entertainment" else "extra_hashtags_gaming") \
        or n.get("extra_hashtags", [])
    tags = []                                   # hashtags (3-5 in the description)
    for t in list(script.get("hashtags") or [])[:4] + list(extra):
        t = "#" + str(t).lstrip("#").replace(" ", "")
        if fmt == "long" and t.lower() == "#shorts":
            continue
        if cat == "Entertainment" and t.lower() in ("#gamingnews", "#gaming", "#gta6"):
            continue
        if t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    tags = tags[:6]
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
    srcs = "\n".join(f"- {s.get('title', '')[:90]}: {s.get('url', '')}" for s in (facts.get("sources") or [])[:8])
    credits = "\n".join(f"- {c.get('name', '')}: {c.get('video_url') or c.get('channel_url', '')}"
                        for c in meta.get("creators") or [])
    confirmed = "\n".join(f"✔ {x}" for x in (facts.get("confirmed") or [])[:4])
    claimed = "\n".join(f"? {x}" for x in (facts.get("claimed") or [])[:3])
    parts = [script.get("description", ""), ""]
    if confirmed or claimed:
        parts += ["Kya confirm hai / kya sirf dawa hai:", confirmed, claimed, ""]
    if chapters:
        parts += ["Chapters:", chapters, ""]
    if srcs:
        parts += ["Sources:", srcs, ""]
    if credits:
        parts += ["Footage credits:", credits, ""]
    parts += ["Voice-over is AI-generated. Facts checked against the sources above."]
    footer = str(n.get("channel_footer") or "").strip()
    if footer:
        parts += ["", footer]
    parts += ["", " ".join(tags)]
    desc = "\n".join(parts)
    title = script.get("title", "")[:95]
    ig = "\n".join([title, "", script.get("description", ""), "",
                    ("Credits: " + ", ".join(c.get("name", "") for c in meta.get("creators") or [])) if meta.get("creators") else "",
                    "", " ".join(tags[:15])])
    (vdir / "upload.txt").write_text(
        f"=== YOUTUBE ({'LONG VIDEO' if fmt == 'long' else 'SHORT'}) ===\nTITLE:\n{title}\n\nCATEGORY: {cat}\n\n"
        f"DESCRIPTION (paste into an EMPTY box - story must be the first line):\n{desc}\n\n"
        f"TAGS (paste into Show more -> Tags):\n{', '.join(kw)}\n\n"
        f"PINNED COMMENT (post it right after publishing, then Pin):\n"
        f"{(script.get('description') or '').strip().splitlines()[-1] if (script.get('description') or '').strip() else 'Aapki kya raay hai?'}"
        f" 👇\nAisi khabrein roz chahiye? Subscribe karo + 🔔 bell dabao!\n\n=== INSTAGRAM REELS ===\n{ig}\n\n"
        f"=== CHECK BEFORE POSTING ===\n[ ] Watched the whole video  [ ] Facts match the sources  "
        f"[ ] Footage channels approved in creators.yaml\nLength: {total:.0f}s\n", encoding="utf-8")
    write_json(vdir / "upload.json", {"title": title, "description": desc, "tags": kw, "hashtags": tags,
                                      "category": cat, "duration": total})
    write_json(vdir / "moment.json", {"format": "episode" if fmt == "long" else "short",
                                      "creators": meta.get("creators") or [], "concept": script.get("description", "")})
