"""ONE command: today's hottest topics -> research -> footage -> script -> narration -> finished videos (+ upload text).

python -m dub_agent make                       1 long video + 3 Shorts on today's hottest topics
python -m dub_agent make --topic "Jonathan vs GodLike"   choose the long video's topic yourself
python -m dub_agent make --shorts 5 --no-long  only Shorts
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, read_json, warn, write_json
from . import footage as F
from .editor import produce_news
from .research import research
from .topics import gather_headlines, pick_topics
from .writer import WPS, write_script


def _creators(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for it in items:
        key = it.get("channel_id") or it.get("channel_url") or it.get("channel")
        if key and key not in seen and it.get("scenes"):
            seen.add(key)
            out.append({"name": it.get("channel", ""), "channel_id": it.get("channel_id", ""),
                        "channel_url": it.get("channel_url", ""), "video_url": it.get("url", "")})
    return out


def _source_said(topic: dict, items: list[dict], cfg: dict) -> str:
    """Transcript of the main source around its best scenes (moments come with theirs)."""
    if topic.get("moment", {}).get("said"):
        return topic["moment"]["said"]
    try:
        from .sync import transcribe
        for it in items[:1]:
            src = it.get("proxy") or it.get("hd")
            if not src or not Path(src).exists() or not it.get("scenes"):
                continue
            best = max(it["scenes"], key=lambda s: float(s.get("score") or 0))
            a = max(0.0, float(best["start"]) - 40)
            return transcribe(src, cfg, a, 160, max_chars=1400)
    except Exception:  # noqa: BLE001
        pass
    return ""


def _spoken_seconds(script: dict, wps: float) -> float:
    words = sum(len(str(b.get("narration") or "").split()) for b in script.get("beats") or [])
    raw = sum(float(b.get("raw_seconds") or 0) for b in script.get("beats") or [] if b.get("raw"))
    return words / wps + raw


def make_one(topic: dict, fmt: str, tdir: Path, cfg: dict, headlines: list[dict], minutes: float,
             engine: str | None, footage_urls: list[str] | None) -> Path:
    work = Path(cfg["work_dir"])
    topic["_fmt"] = fmt
    write_json(tdir / "topic.json", topic)
    log(f"\n=== {('LONG' if fmt == 'long' else 'SHORT')}: {topic.get('title')}  [{topic.get('category')}]")
    # 1) research
    facts = read_json(tdir / "facts.json") if (tdir / "facts.json").exists() else research(topic, cfg, headlines)
    write_json(tdir / "facts.json", facts)
    # 2) footage + scene logs
    items = read_json(tdir / "footage.json") if (tdir / "footage.json").exists() else []
    if items and not any(it.get("scenes") for it in items):
        items = [F.prepare_and_scan(it, cfg, work, topic) for it in items]   # earlier run logged nothing -> redo
    if not items:
        n_pick = int(cfg.get("news", {}).get("videos_per_long" if fmt == "long" else "videos_per_short",
                                             3 if fmt == "long" else 2))
        urls = list(footage_urls or []) + [u for u in topic.get("footage_urls") or [] if u not in (footage_urls or [])]
        mo = topic.get("moment")
        if mo:   # the most-replayed spot of the creator's own video = the main footage, already scanned
            urls = [u for u in urls if u != mo["url"]]
        items = F.search_footage(topic, cfg, n_pick - (1 if mo else 0), urls or None) if (not mo or n_pick > 1) else []
        if mo:
            items.insert(0, {"id": mo["id"], "url": mo["url"], "title": mo["title"], "channel": mo["creator"],
                             "duration": mo["duration"], "scenes": mo["scenes"], "prescanned": True,
                             "lowres_sections": [{"start": mo["start"], "end": mo["end"], "file": mo.get("clip", "")}]})
        with ThreadPoolExecutor(max_workers=2) as ex:
            items = list(ex.map(lambda it: F.prepare_and_scan(it, cfg, work, topic), items))
        items = [it for it in items if it.get("scenes")]
        write_json(tdir / "footage.json", items)
    # 3) script
    if (tdir / "script.json").exists():
        script = read_json(tdir / "script.json")
    else:
        n = cfg.get("news", {})
        notes: list[str] = []
        if fmt == "long":
            target_s, speed = minutes * 60, float(n.get("speech_speed", 1.0))
            min_s, max_s = float(n.get("long_min_seconds", 360)), target_s * 1.5
        else:
            target_s = float(n.get("short_seconds", 38))
            speed = float(n.get("short_speech_speed", n.get("speech_speed", 1.0)))
            min_s, max_s = max(18.0, target_s - 13), float(n.get("short_max_seconds", target_s + 12))
        wps = WPS * speed
        if not facts.get("said"):          # what the creator actually says in the main clip = the real story
            facts["said"] = _source_said(topic, items, cfg)
            write_json(tdir / "facts.json", facts)
        script = write_script(topic, facts, items, fmt, cfg, minutes)
        secs = _spoken_seconds(script, wps)
        if secs < min_s:
            warn(f"   script is only ~{secs:.0f}s (need {min_s:.0f}s+) - asking for a fuller version")
            script = write_script(topic, facts, items, fmt, cfg, minutes, extra=(
                f"IMPORTANT: your previous draft was only ~{secs:.0f} seconds. This one MUST be about "
                f"{target_s:.0f} seconds ({int(target_s * wps)} spoken words). Add the background, the proof, "
                f"reactions and what is confirmed vs claimed."))
            secs = _spoken_seconds(script, wps)
        elif secs > max_s and fmt == "short":
            warn(f"   script is ~{secs:.0f}s (max {max_s:.0f}s) - asking for a tighter version")
            script = write_script(topic, facts, items, fmt, cfg, minutes, extra=(
                f"IMPORTANT: your previous draft was ~{secs:.0f} seconds - too long, viewers swipe away. This one MUST "
                f"be {target_s:.0f} seconds or less ({int(target_s * wps)} spoken words MAXIMUM). One story, no side "
                f"facts, max 6 beats."))
            secs = _spoken_seconds(script, wps)
            if secs > max_s:
                from .writer import trim_to
                script = trim_to(script, max_s, wps)
                notes.append(f"script was too long ({secs:.0f}s) - middle beats were removed automatically, "
                             f"check that the story still makes sense")
                secs = _spoken_seconds(script, wps)
        if secs < min_s:
            raise RuntimeError(f"script too short ({secs:.0f}s, need {min_s:.0f}s) - not making a thin video. "
                               f"Try again later (Gemini quota) or pick a bigger topic with --topic.")
        if fmt == "short":
            from .writer import _LATIN, review_packaging, view_count_angle
            script = review_packaging(script, topic, cfg, facts)
            if view_count_angle(script):
                notes.append("title/cover/hook is still built on a VIEW COUNT - rewrite it around what happened")
            if any(b.get("speak") and _LATIN.search(b["speak"]) for b in script["beats"]):
                notes.append("the Hindi voice text still has Latin letters - listen for mispronounced words")
            if not any(b.get("role") == "take" for b in script["beats"]):
                notes.append("no 'our take' line in this script - add one line of your own view if you can")
        if not (facts.get("confirmed") or []):
            notes.append("research returned NO confirmed facts - check every claim in this video by hand")
        script["qa"] = notes
        log(f"   script length: ~{secs:.0f}s spoken")
        write_json(tdir / "script.json", script)
    # 4) HD is fetched inside the editor now: it plans every shot first and downloads exactly those parts
    write_json(tdir / "footage.json", items)
    write_json(tdir / "meta.json", {"mode": "news", "format": fmt, "creators": _creators(items),
                                    "made": dt.datetime.now().isoformat(timespec="seconds")})
    # 5) narration + edit + render
    out = produce_news(tdir, cfg, engine)
    try:
        from .scout import record_made
        record_made(cfg, topic, fmt, out, read_json(tdir / "script.json") if (tdir / "script.json").exists() else None)
    except Exception:  # noqa: BLE001
        pass
    return out


def run(cfg: dict, n_shorts: int = 4, n_long: int = 0, minutes: float = 10, focus: str = "auto",
        topic: str | None = None, footage_urls: list[str] | None = None, engine: str | None = None,
        label: str = "daily") -> list[Path]:
    """Research -> pick topics -> make n_long long video(s) + n_shorts Shorts. topic = the user's own subject (ask)."""
    from .. import llm
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_{label}")
    log(f"Brain: {'Claude (Anthropic API)' if llm.provider(cfg) == 'anthropic' else 'Gemini'}"
        + (f"  |  your subject: {topic}" if topic else ""))
    headlines = gather_headlines(cfg) if not topic else []
    if topic:
        log("Ask mode: researching your subject (today's feeds skipped)")
    write_json(batch / "headlines.json", headlines)
    from .topics import scan_hype, trend_digest
    from .scout import discover_trending, learning_brief
    if not topic:
        hype = scan_hype(cfg, focus) + discover_trending(cfg, focus)
        seen = set()
        hype = [x for x in sorted(hype, key=lambda x: -x["hype"]) if not (x["url"] in seen or seen.add(x["url"]))][:40]
    else:
        hype = discover_trending(cfg, "auto", [topic])[:15]
    moments = []
    if not topic and focus != "entertainment":
        from .scout import mine_moments
        try:
            moments = mine_moments(cfg, hype, Path(cfg["work_dir"]))
        except Exception as e:  # noqa: BLE001
            warn(f"Moment miner skipped ({str(e)[:100]})")
    write_json(batch / "moments.json", moments)
    digest = trend_digest(cfg, focus, topic, headlines, hype)
    brief = learning_brief(cfg)
    write_json(batch / "brief.txt.json", {"brief": brief})
    write_json(batch / "hype.json", hype)
    write_json(batch / "digest.json", digest)
    log("Choosing topics...")
    plan = pick_topics(headlines, cfg, n_shorts, n_long, focus, topic, hype=hype, digest=digest, brief=brief,
                       moments=moments)
    write_json(batch / "plan.json", plan)
    for t in plan["long"]:
        log(f"   LONG : {t.get('title')}  - {str(t.get('why_now', ''))[:90]}")
    for k, t in enumerate(plan["shorts"]):
        log(f"   {'SHORT' if k < n_shorts else 'spare'}: {t.get('title')}  - {str(t.get('why_now', ''))[:80]}")
    results = []

    def attempt(fmt, t, d):
        ensure_dir(d)
        try:
            r = make_one(t, fmt, d, cfg, headlines, minutes, engine, footage_urls if fmt == "long" else None)
            (d / "FAILED.txt").unlink(missing_ok=True)
            results.append(r)
            return True
        except Exception as e:  # noqa: BLE001
            (d / "FAILED.txt").write_text(f"Not finished: {e}\nRetry this one:  python -m dub_agent rerender \"{d}\"\n",
                                          encoding="utf-8")
            warn(f"{d.name} FAILED: {str(e)[:200]}")
            return False

    for i, t in enumerate(plan["long"]):
        attempt("long", t, batch / f"long_{i + 1:02d}")
    made, k = 0, 0
    for t in plan["shorts"]:                    # keep going through the spares until we have n_shorts
        if made >= n_shorts:
            break
        k += 1
        if k > n_shorts:
            log(f"   using a spare topic to reach {n_shorts} Shorts")
        made += attempt("short", t, batch / f"short_{k:02d}")
    log(f"\nDone. {len(results)} video(s) in {batch}")
    for r in results:
        log(f"   OK      {r.parent.name}/{r.name}")
    for f in sorted(batch.glob("*/FAILED.txt")):
        log(f"   FAILED  {f.parent.name}  (see FAILED.txt)")
    rep = llm.usage_report()
    if rep:
        log(rep)
        llm.save_usage(batch / "cost.json")
    log("Watch them, then upload by hand using each folder's upload.txt (title, description, tags, IG caption).")
    return results
