"""Real word timing for captions (new file, Dec 2026) - OPTIONAL.

Before: captions were spread over each beat by counting letters, so words drifted ahead of / behind the voice.
Now, when the free `faster-whisper` package is installed (pip install faster-whisper), the finished narration is
listened to once, every spoken word gets its real start/end time, and the script's words are matched to them.
Without the package (or if anything fails) the editor silently uses the old estimate - nothing breaks.

config.yaml -> news: word_sync: auto | off      whisper_model: small   (base = faster, medium = more exact)
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from ..utils import timed, log, read_json, warn, write_json

_MODEL = {"m": None, "name": None, "failed": False}
_STRIP = re.compile(r"[़ा-ॏऀ-ः॑-ॗ‌‍]")   # matras, nukta, bindus, joiners
_PUNCT = re.compile(r"[^\wऀ-ॿ]+", re.UNICODE)


def key(word: str) -> str:
    """Sound key used for matching: lower-case, no punctuation, Devanagari vowel signs removed
    (so रिवील / रीवील, है / हैं count as the same word)."""
    w = _PUNCT.sub("", str(word).lower())
    return _STRIP.sub("", w) or w


def available(cfg: dict) -> bool:
    if str((cfg.get("news") or {}).get("word_sync", "auto")).lower() in ("off", "false", "no", "0"):
        return False
    if _MODEL["failed"]:
        return False
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


@timed("listening to audio")
def heard_words(wav, cfg: dict) -> list[tuple[str, float, float]] | None:
    """[(word, start, end)] spoken in the wav, or None when listening is not possible. Cached next to the wav."""
    wav = Path(wav)
    cache = wav.with_suffix(".words.json")
    if cache.exists():
        try:
            return [tuple(x) for x in read_json(cache)]
        except Exception:  # noqa: BLE001
            pass
    if not available(cfg):
        return None
    n = cfg.get("news") or {}
    name = str(n.get("whisper_model", "small"))
    try:
        from faster_whisper import WhisperModel
        if _MODEL["m"] is None or _MODEL["name"] != name:
            log(f"   word sync: loading the '{name}' listening model (first run downloads it once)...")
            _MODEL["m"] = WhisperModel(name, device=str(n.get("whisper_device", "cpu")),
                                       compute_type=str(n.get("whisper_compute", "int8")))
            _MODEL["name"] = name
        segs, _info = _MODEL["m"].transcribe(_pcm16k(wav), language=str(n.get("whisper_language", "hi")),
                                             word_timestamps=True, vad_filter=False, beam_size=3,
                                             condition_on_previous_text=False)
        out = []
        for sg in segs:
            for w in sg.words or []:
                tok = str(w.word).strip()
                if tok:
                    out.append((tok, float(w.start), float(w.end)))
    except Exception as e:  # noqa: BLE001
        _MODEL["failed"] = True
        warn(f"   word sync unavailable ({str(e)[:100]}) - captions use the estimated timing")
        return None
    try:
        write_json(cache, [list(x) for x in out])
    except Exception:  # noqa: BLE001
        pass
    return out


def _weights(words: list[str]) -> list[float]:
    # digits are written short but spoken long ("149" = "ek sau unchaas")
    return [(4.5 * sum(c.isdigit() for c in w) + 2) if any(c.isdigit() for c in w) else len(w) + 1.5 for w in words]


def align(script_words: list[str], heard: list[tuple[str, float, float]], dur: float) -> tuple[list[tuple[float, float]], float]:
    """Give every script word a (start, end). Returns (spans, matched_share 0-1).

    Words the listener heard exactly are anchors; the words in between are spread over the time between their
    anchors by length. No anchors at all -> spread over the whole take."""
    n = len(script_words)
    if not n:
        return [], 0.0
    spans: list[tuple[float, float] | None] = [None] * n
    if heard:
        a, b = [key(w) for w in script_words], [key(h[0]) for h in heard]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        for blk in sm.get_matching_blocks():
            for k in range(blk.size):
                if a[blk.a + k]:
                    _, s0, e0 = heard[blk.b + k]
                    spans[blk.a + k] = (float(s0), max(float(e0), float(s0) + 0.04))
    matched = sum(1 for s_ in spans if s_) / n
    wts = _weights(script_words)
    i = 0
    while i < n:
        if spans[i]:
            i += 1
            continue
        j = i
        while j < n and not spans[j]:
            j += 1
        t0 = spans[i - 1][1] if i > 0 else (min(heard[0][1], dur) if heard and matched else 0.0)
        t1 = spans[j][0] if j < n else (min(max(heard[-1][2], t0), dur) if heard and matched else dur)
        if i == 0 and heard and matched:
            t0 = min(t0, t1)
        t1 = max(t1, t0)
        tot = sum(wts[i:j]) or 1.0
        acc = t0
        for k in range(i, j):
            d = (t1 - t0) * wts[k] / tot
            spans[k] = (acc, acc + d)
            acc += d
        i = j
    out, last = [], 0.0
    for s0, e0 in spans:                       # keep it monotonic and inside the take
        s0 = min(max(s0, last), dur)
        e0 = min(max(e0, s0 + 0.03), max(dur, s0 + 0.03))
        out.append((s0, e0))
        last = s0
    return out, matched


def _group(words: list[str], carrier_n: int) -> list[int] | None:
    """How many voiced words each caption word stands for. Same count -> one each. More voiced words than caption
    words -> the extra ones belong to the numbers ("14.4" is spoken as four words). Otherwise None (unknown)."""
    n = len(words)
    surplus = carrier_n - n
    if surplus == 0:
        return [1] * n
    digit_idx = [i for i, w in enumerate(words) if any(c.isdigit() for c in w)]
    if surplus < 0 or not digit_idx:
        return None
    size = [sum(c.isdigit() for c in words[i]) + (1 if "." in words[i].strip(".") else 0) for i in digit_idx]
    counts, rem, tot = [1] * n, surplus, sum(size)
    for k, i in enumerate(digit_idx):
        add = rem if k == len(digit_idx) - 1 else max(0, min(rem, round(surplus * size[k] / tot)))
        counts[i] += add
        rem -= add
    return counts


def spread(words: list[str], carrier: list[tuple[float, float]], carrier_words: list[str] | None = None) -> list[tuple[float, float]]:
    """Time spans for caption `words` (Roman text) from the spans of the words that were actually voiced
    (`carrier`, usually the Devanagari voice text of the same sentence). The two texts say the same thing with a
    different number of words, so position is mapped by share of length - pauses inside the sentence are kept."""
    if not words:
        return []
    if not carrier:
        return [(0.0, 0.0)] * len(words)
    groups = _group(words, len(carrier))
    if groups:                                   # word-for-word (numbers take several spoken words): exact
        out, i = [], 0
        for g in groups:
            out.append((carrier[i][0], max(carrier[i + g - 1][1], carrier[i][0] + 0.03)))
            i += g
        return out
    cw = _weights(carrier_words) if carrier_words and len(carrier_words) == len(carrier) else [1.0] * len(carrier)
    ctot = sum(cw) or 1.0
    edges = [0.0]
    for w in cw:
        edges.append(edges[-1] + w / ctot)

    def at(f: float, end: bool) -> float:
        f = min(max(f, 0.0), 1.0)
        for i in range(len(carrier)):
            lo, hi = edges[i], edges[i + 1]
            if f < hi or i == len(carrier) - 1:
                if end and abs(f - lo) < 1e-9 and i > 0:          # a word ending exactly at a boundary ends with the
                    return carrier[i - 1][1]                       # previous voiced word, not after the pause
                s0, e0 = carrier[i]
                return s0 + (e0 - s0) * ((f - lo) / (hi - lo) if hi > lo else 0.0)
        return carrier[-1][1]

    ww = _weights(words)
    wtot = sum(ww) or 1.0
    out, acc = [], 0.0
    for w in ww:
        f0, f1 = acc / wtot, (acc + w) / wtot
        s0, e0 = at(f0, False), at(f1, True)
        out.append((s0, max(e0, s0 + 0.03)))
        acc += w
    return out


def _pcm16k(path):
    """Audio as a 16 kHz mono float array, read with ffmpeg - faster-whisper's own reader (PyAV) breaks with newer
    PyAV versions ("open() got an unexpected keyword argument 'metadata_errors'")."""
    import subprocess

    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "16000",
                          "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


@timed("listening to audio")
def transcribe(path, cfg: dict, start: float = 0.0, length: float | None = None, offset: float = 0.0,
               max_chars: int = 1500) -> str:
    """What is SAID in a source clip (creator's own words), as '[mm:ss] text' lines with times in the ORIGINAL video
    (offset = where this file starts in the original). '' when faster-whisper is not installed or it fails.
    Used so scripts tell what really happened and can quote it - the way the big channels do."""
    if not available(cfg) or not cfg.get("news", {}).get("transcribe_sources", True):
        return ""
    path = Path(path)
    cache = path.with_suffix(f".said_{int(start)}_{int(length or 0)}.json")
    if cache.exists():
        try:
            return str(read_json(cache).get("text", ""))
        except Exception:  # noqa: BLE001
            pass
    n = cfg.get("news") or {}
    name = str(n.get("whisper_model", "small"))
    try:
        import subprocess
        import tempfile
        from faster_whisper import WhisperModel
        if _MODEL["m"] is None or _MODEL["name"] != name:
            log(f"   loading the '{name}' listening model (first run downloads it once)...")
            _MODEL["m"] = WhisperModel(name, device=str(n.get("whisper_device", "cpu")),
                                       compute_type=str(n.get("whisper_compute", "int8")))
            _MODEL["name"] = name
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "a.wav"
            cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-i", str(path)]
            if length:
                cmd += ["-t", f"{length:.2f}"]
            subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True, timeout=600)
            segs, _info = _MODEL["m"].transcribe(_pcm16k(wav), language=None, vad_filter=True, beam_size=3,
                                                 condition_on_previous_text=False)
            lines = []
            for sg in segs:
                t = offset + start + float(sg.start)
                txt = str(sg.text).strip()
                if txt:
                    lines.append(f"[{int(t) // 60}:{int(t) % 60:02d}] {txt}")
        text = "\n".join(lines)[:max_chars]
    except Exception as e:  # noqa: BLE001
        warn(f"   could not transcribe the source clip ({str(e)[:80]})")
        return ""
    try:
        write_json(cache, {"text": text})
    except Exception:  # noqa: BLE001
        pass
    return text
