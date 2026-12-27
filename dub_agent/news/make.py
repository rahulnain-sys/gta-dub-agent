"""ONE command: today's hottest topics -> research -> footage -> script -> narration -> finished videos (+ upload text).

python -m dub_agent make                       1 long video + 3 Shorts on today's hottest topics
python -m dub_agent make --topic "Jonathan vs GodLike"   choose the long video's topic yourself
python -m dub_agent make --shorts 5 --no-long  only Shorts
"""
from __future__ import annotations

import datetime as dt
import re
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


def _freshness_gate(topic: dict, facts: dict, fmt: str, cfg: dict) -> None:
    """A Short about last June's transfer is worse than no Short. Research says when the newest event of this story
    happened and whether it found the event in the title at all."""
    if fmt != "short" or topic.get("user_subject") or facts.get("gate_ok"):
        return
    n = cfg.get("news", {})
    max_age = float(n.get("max_story_age_days", 7))
    why = ""
    if topic.get("event") and not facts.get("official_standings") and facts.get("day_complete") is not True:
        raise RuntimeError("UNFINISHED EVENT - stopped before writing the script (no Opus cost): no FINAL standings "
                           "of a finished day were found (official broadcast or web) - a mid-day table is not a story. "
                           "Run options again after the day ends.")
    vids = [v for v in topic.get("source_videos") or [] if v.get("hours") is not None]
    fresh_vid = any(float(v["hours"]) <= max_age * 24 for v in vids)
    if fresh_vid:
        return                                  # the creator's own fresh upload is the proof (stream / video story)
    if facts.get("on_topic") is False:
        why = "research found no evidence that the event in this title happened (or found only an older event)"
    ld = str(facts.get("latest_date") or "").strip()
    if not why and ld:
        try:
            age = (dt.date.today() - dt.date.fromisoformat(ld[:10])).days
            if age > max_age:
                why = f"the newest event research found is from {ld} ({age} days old)"
        except ValueError:
            pass
    if why:
        raise RuntimeError(f"STALE / OFF-TOPIC STORY - stopped before writing the script (no Opus cost): {why}. "
                           f"Pick another option. (Override: delete this folder's facts.json, or set news: "
                           f"max_story_age_days higher.)")


def _gather_footage(topic: dict, fmt: str, cfg: dict, work: Path, footage_urls: list[str] | None,
                    search: bool = True) -> list[dict]:
    """Footage that SHOWS the story:
      creator story -> moments of THAT upload only (its most-replayed spots, or samples when it is too fresh for
                       the graph) - never an older episode
      esports result -> the official finished broadcast's moments first, then only the event's own highlights
      anything else  -> search, minus every video our Shorts used in the last 10 days"""
    from .scout import mine_video, recent_footage
    n = cfg.get("news", {})
    n_pick = int(n.get("videos_per_long" if fmt == "long" else "videos_per_short", 3 if fmt == "long" else 2))
    used = recent_footage(float(n.get("footage_reuse_days", 10)))
    mo = topic.get("moment")
    story: list[dict] = []
    src = None
    if not mo and topic.get("source_videos"):
        src, ev = topic["source_videos"][0], False
    elif not mo and topic.get("event_vods"):
        best = sorted(topic["event_vods"], key=lambda v: ("[map]" in v["title"].lower(), float(v.get("hours") or 0)))[0]
        src, ev = {"url": best["url"], "title": best["title"], "channel": best.get("channel", "")}, True
    if src:
        from .scout import VideoBlocked, locate_story
        vf = topic.get("verified") or {}
        if not ev and not vf.get("windows") and vf.get("status") not in ("blocked",):
            try:                          # find the minutes where the story happens, from the video's captions
                r = locate_story(cfg, src["url"], src.get("title", ""),
                                 f"{topic.get('title', '')} - " + " -> ".join(map(str, topic.get("story") or [])))
                if r["found"]:
                    vf = {"status": "found", "windows": [[m["start"], m["end"]] for m in r["moments"]],
                          "what_happens": r["what_happens"]}
                elif r["found"] is False and _title_overlap(topic, src.get("title", "")) < 3:
                    raise RuntimeError("STORY NOT IN THE VIDEO - stopped before the script (no Opus cost): "
                                       f"{r.get('why_not') or r.get('what_happens') or 'the captions do not contain it'}")
            except VideoBlocked as e:
                vf = {"status": "blocked", "why": str(e)}
        if vf.get("status") == "blocked":
            raise RuntimeError("VIDEO BLOCKED - stopped before the script (no Opus cost): " + vf.get("why", "") +
                               ". Fix once: export a fresh cookies.txt (README -> cookies), then pick again.")
        if vf.get("what_happens"):
            topic["_what_happens"] = vf["what_happens"]
        log(f"   story footage: {'the located minutes' if vf.get('windows') else 'moments'} of "
            f"{src.get('title', src['url'])[:70]}")
        try:
            moms = mine_video(cfg, {"url": src["url"], "views": src.get("views"), "hours": src.get("hours")},
                              work / "moments", 3, sample_if_no_heatmap=True, event=ev, windows=vf.get("windows"))
        except VideoBlocked as e:
            raise RuntimeError("VIDEO BLOCKED - stopped before the script (no Opus cost): " + str(e)) from None
        except Exception as e:  # noqa: BLE001
            warn(f"   could not mine the story video ({str(e)[:80]})")
            moms = []
        if not moms and not ev:
            raise RuntimeError("could not get any clip of the story's own video - stopped before the script "
                               "(another creator video would not show this story)")
        if moms and not topic.get("moment"):
            topic["moment"] = dict(moms[0], said="\n".join(m.get("said") or "" for m in moms)[:1800])
        for m in moms:
            story.append({"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"],
                          "duration": m["duration"], "scenes": m["scenes"], "prescanned": True,
                          "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]})
        story = _merge_same_video(story)
    if mo:
        story.insert(0, {"id": mo["id"], "url": mo["url"], "title": mo["title"], "channel": mo["creator"],
                         "duration": mo["duration"], "scenes": mo["scenes"], "prescanned": True,
                         "lowres_sections": [{"start": mo["start"], "end": mo["end"], "file": mo.get("clip", "")}]})
    own = {it["id"] for it in story}
    creator_story = bool(topic.get("source_videos")) and not topic.get("event")
    want = 0 if (creator_story and story) else max(0, n_pick - len(story))
    if not story:
        want = max(want, 1)
    if not search:                            # options / original_only: the story's own video or nothing
        if not story:
            raise RuntimeError("no clip of the original video could be made")
        want = 0
    items = []
    if want:
        topic["_exclude_ids"] = sorted((used - own))
        urls = [u for u in (list(footage_urls or []) + list(topic.get("footage_urls") or []))
                if F.video_id(u) not in own and F.video_id(u) not in used]
        items = F.search_footage(topic, cfg, want, urls or None)
        with ThreadPoolExecutor(max_workers=2) as ex:
            items = list(ex.map(lambda it: F.prepare_and_scan(it, cfg, work, topic), items))
    items = story + [it for it in items if it.get("scenes")]
    log(f"   footage: {len(story)} from the story's own video, {len(items) - len(story)} from search"
        + (f" ({len(used)} recently used videos excluded)" if used else ""))
    return items


def _merge_same_video(items: list[dict]) -> list[dict]:
    """Several moments of one video -> one footage item with all their scenes and sections."""
    out: dict = {}
    for it in items:
        o = out.setdefault(it["id"], dict(it, scenes=[], lowres_sections=[]))
        o["scenes"] += it["scenes"]
        o["lowres_sections"] += it["lowres_sections"]
    for o in out.values():
        o["scenes"].sort(key=lambda sc: float(sc.get("start") or 0))
        o["lowres_sections"].sort(key=lambda x: float(x["start"]))
    return list(out.values())


def make_one(topic: dict, fmt: str, tdir: Path, cfg: dict, headlines: list[dict], minutes: float,
             engine: str | None, footage_urls: list[str] | None) -> Path:
    work = Path(cfg["work_dir"])
    from .video_review import snapshot
    snap = snapshot()                          # to report what THIS video cost
    topic["_fmt"] = fmt
    write_json(tdir / "topic.json", topic)
    log(f"\n=== {('LONG' if fmt == 'long' else 'SHORT')}: {topic.get('title')}  [{topic.get('category')}]")
    # 1) research
    facts = read_json(tdir / "facts.json") if (tdir / "facts.json").exists() else research(topic, cfg, headlines)
    if topic.get("_official_standings") and not facts.get("official_standings"):
        facts["official_standings"] = topic["_official_standings"]     # read when the options were made
        facts.setdefault("confirmed", []).insert(
            0, "OFFICIAL STANDINGS from the organiser's broadcast: " + facts["official_standings"].replace("\n", "; "))
    if topic.get("event_vods") and "official_standings" not in facts:
        from .factcheck import official_standings      # the organiser's own standings screen beats every website
        facts["official_standings"] = official_standings(topic, cfg)
        if facts["official_standings"]:
            facts.setdefault("confirmed", []).insert(
                0, "OFFICIAL STANDINGS from the organiser's broadcast: " + facts["official_standings"].replace("\n", "; "))
        write_json(tdir / "facts.json", facts)
    from .storyboard import enabled as _plan
    if fmt == "short" and _plan(cfg) and not (tdir / "script.json").exists():
        from . import ytfacts as YF
        try:                                   # what a website says about views / subscribers is replaced by YouTube's own
            out_ = YF.merge(facts, YF.measure(cfg, " ".join(map(str, [topic.get("title")] + (topic.get("story") or [])
                                                                + (topic.get("names") or [])))))
            if out_:
                log(f"   {out_} view/subscriber number(s) from websites replaced by YouTube's own")
        except Exception as e:  # noqa: BLE001
            warn(f"   YouTube numbers not read ({str(e)[:60]})")
    write_json(tdir / "facts.json", facts)
    _freshness_gate(topic, facts, fmt, cfg)       # stop BEFORE paying for the script if the story is old / not real
    # 2) footage + scene logs
    items = read_json(tdir / "footage.json") if (tdir / "footage.json").exists() else []
    if items and not any(it.get("scenes") for it in items):
        items = [F.prepare_and_scan(it, cfg, work, topic) for it in items]   # earlier run logged nothing -> redo
    if not items and topic.get("_footage"):
        items = topic["_footage"]             # scanned + checked when the options were made: no new search
        write_json(tdir / "footage.json", items)
    if not items:
        strict = bool(cfg.get("news", {}).get("original_only", True)) and fmt == "short" and not topic.get("user_subject")
        items = _gather_footage(topic, fmt, cfg, work, footage_urls, search=not strict)
        write_json(tdir / "footage.json", items)
    topic["_footage_used"] = [it.get("id") or F.video_id(it["url"]) for it in items]
    if topic.get("_what_happens") and not facts.get("in_video"):
        facts["in_video"] = topic["_what_happens"]          # what really happens, from the video's own captions
        write_json(tdir / "facts.json", facts)
    # 2b) does the footage SHOW the story? (Haiku, ~0.2 cents) - stop before the Opus script if not
    if fmt == "short" and not (tdir / "script.json").exists() and not topic.get("user_subject"):
        from .factcheck import footage_check
        fc0 = facts.get("footage_check") or topic.get("_footage_check") or footage_check(topic, items, facts, cfg)
        facts["footage_check"] = fc0
        write_json(tdir / "facts.json", facts)
        if fc0.get("shows_story") is False:
            raise RuntimeError("FOOTAGE DOES NOT SHOW THE STORY - stopped before writing the script (no Opus cost): "
                               f"{fc0.get('missing') or 'no matching scenes'}. Pick another option.")
        if fc0.get("story_from_footage"):
            facts["on_screen"] = fc0["story_from_footage"]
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
            if topic.get("hook_locked"):                  # hook lab: title, hook and cover words were already judged
                co = (topic.get("cover_options") or [{}])[0]
                script["title"], script["cover_options"] = topic["title"], topic.get("cover_options") or []
                script["cover_subject"] = co.get("big") or script.get("cover_subject")
                script["cover_hook"] = co.get("hook") or script.get("cover_hook")
            else:
                script = review_packaging(script, topic, cfg, facts)
            if view_count_angle(script):
                notes.append("title/cover/hook is still built on a VIEW COUNT - rewrite it around what happened")
            if any(b.get("speak") and _LATIN.search(b["speak"]) for b in script["beats"]):
                notes.append("the Hindi voice text still has Latin letters - listen for mispronounced words")
            if not any(b.get("role") == "take" for b in script["beats"]):
                notes.append("no 'our take' line in this script - add one line of your own view if you can")
        # numbers / ranks / prizes checked against OFFICIAL sources first, then big outlets + the creator's words
        from .factcheck import check as fact_check
        fc = fact_check(script, topic, facts, cfg)
        # the last read before anything is voiced: duplicates, contradictions, flow (Sonnet, ~1 cent)
        from .factcheck import final_review
        fr = final_review(script, topic, facts, cfg, items,
                          (30 if topic.get("footage_first") else 14) if fmt == "short" else 40)
        if fc["changed"] or fr["changed"]:
            from .writer import finish_script
            script = finish_script(script, facts, cfg)          # new Hindi voice text for the changed lines
            secs = _spoken_seconds(script, wps)
        if fr.get("issues"):
            facts["final_review"] = fr["issues"]
        if fr.get("left"):
            notes.append("final review could not fix: " + "; ".join(fr["left"]))
        if fc["checks"]:
            facts["fact_check"] = fc["checks"]
            write_json(tdir / "facts.json", facts)
        if fc["wrong"]:
            notes.append(f"fact check corrected {fc['wrong']} wrong number(s)/rank(s) from official sources - see "
                         f"facts.json -> fact_check")
        if fc["unverified"]:
            notes.append(f"{fc['unverified']} number(s) could not be verified anywhere and were taken out")
        if not (facts.get("confirmed") or []):
            notes.append("research returned NO confirmed facts - check every claim in this video by hand")
        from .storyboard import enabled as _plan_mode
        if fmt == "short" and _plan_mode(cfg) and cfg.get("news", {}).get("humanizer", True):
            from .hooklab import humanize
            humanize(script, facts, cfg)
            script["humanized"] = True
            from .ytfacts import guard
            if guard(script, facts, cfg):
                from .writer import finish_script
                script = finish_script(script, facts, cfg)
            write_json(tdir / "facts.json", facts)
            secs = _spoken_seconds(script, wps)
        script["qa"] = notes
        log(f"   script length: ~{secs:.0f}s spoken")
        write_json(tdir / "script.json", script)
    # 3b) the picture editor LOOKS at the clips and picks the exact seconds for every line, before the voice is paid
    from . import storyboard as SB
    board = fmt == "short" and SB.enabled(cfg)
    if board and (not script.get("storyboard") or cfg.get("_fix")):
        script.pop("draft_ok", None)
        if cfg.get("_fix") and not script.get("humanized") and cfg.get("news", {}).get("humanizer", True):
            from .hooklab import humanize                    # Shorts made before v28 get person's words as well
            humanize(script, facts, cfg)
            script["humanized"] = True
        rv0 = read_json(tdir / "review.json") if cfg.get("_fix") and (tdir / "review.json").exists() else {}
        if not script.get("cast"):
            from .casting import cast
            log("   casting: does every game / person the script names have its own footage?")
            cast(script, items, cfg, work / "moments")
            script["cast"] = True
            write_json(tdir / "script.json", script)
            write_json(tdir / "footage.json", items)
        log("   storyboard: choosing every shot from the real frames...")
        if SB.build(script, items, facts, cfg, SB.as_problems(rv0)):
            write_json(tdir / "script.json", script)
            write_json(tdir / "facts.json", facts)
    # 4) HD is fetched inside the editor now: it plans every shot first and downloads exactly those parts
    write_json(tdir / "footage.json", items)
    write_json(tdir / "meta.json", {"mode": "news", "format": fmt, "creators": _creators(items),
                                    "made": dt.datetime.now().isoformat(timespec="seconds")})
    # 5) narration + edit + render, 6) Opus watches the finished Short; what it finds is repaired automatically
    from . import video_review as VR
    if board:
        out = SB.produce_checked(tdir, cfg, engine, facts)
    else:
        out = produce_news(tdir, cfg, engine)
        try:
            VR.review(tdir, out, cfg)
        except Exception as e:  # noqa: BLE001
            warn(f"   video review skipped ({str(e)[:100]})")
    line = VR.cost_line(snap)
    log("   " + line)
    for f in ("REVIEW.txt", "upload.txt"):
        p_ = tdir / f
        if p_.exists():
            p_.write_text(line + "\n" + p_.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        from .scout import record_made
        record_made(cfg, topic, fmt, out, read_json(tdir / "script.json") if (tdir / "script.json").exists() else None)
    except Exception:  # noqa: BLE001
        pass
    return out


def _check_ytdlp_age(days: int = 10) -> None:
    """YouTube changes its player every few weeks; an old yt-dlp then can't solve the 'n challenge' and downloads
    crawl or fail (Dec 2026: 'a.addOnDisposeCallback is not a function'). Warn before the run wastes time."""
    try:
        import yt_dlp.version as V
        y, m, d = (int(x) for x in V.__version__.split(".")[:3])
        age = (dt.date.today() - dt.date(y, m, d)).days
        if age > days:
            warn(f"yt-dlp is {age} days old ({V.__version__}). If downloads fail or crawl, update it:  "
                 f"python -m pip install -U \"yt-dlp[default]\" yt-dlp-ejs")
    except Exception:  # noqa: BLE001
        pass


def _research_and_pick(cfg: dict, batch: Path, n_shorts: int, n_long: int, focus: str, topic: str | None) -> tuple[dict, list]:
    """Everything before the videos: feeds, event radar, trend scout, moment miner, digest, learning, topic picker."""
    _check_ytdlp_age()
    headlines = gather_headlines(cfg) if not topic else []
    if topic:
        log("Ask mode: researching your subject (today's feeds skipped)")
    write_json(batch / "headlines.json", headlines)
    from .topics import scan_hype, trend_digest
    from .scout import discover_trending, learning_brief
    from . import events as E
    ev_rows, events = [], []
    if not topic and focus != "entertainment":
        try:
            ev_rows = E.scan_events(cfg)
            events = E.group_events(ev_rows)
        except Exception as e:  # noqa: BLE001
            warn(f"Event radar skipped ({str(e)[:100]})")
    write_json(batch / "events.json", events)
    if not topic:
        hype = E.as_hype(ev_rows) + scan_hype(cfg, focus) + discover_trending(cfg, focus, [e["name"] for e in events[:3]])
        seen = set()
        hype = [x for x in sorted(hype, key=lambda x: -x["hype"]) if not (x["url"] in seen or seen.add(x["url"]))]
        hype = hype[:45] + [x for x in hype[45:] if x.get("star")]      # star creators' uploads always stay
    else:
        hype = discover_trending(cfg, "auto", [topic])[:15]
    moments = []
    if not topic and focus != "entertainment":
        from .scout import mine_moments
        try:
            # event broadcasts first: their most-replayed spots ARE the clutch / the winning circle / the trophy
            pool = [x for x in hype if x.get("event")] + [x for x in hype if not x.get("event")]
            moments = mine_moments(cfg, pool, Path(cfg["work_dir"]))
        except Exception as e:  # noqa: BLE001
            warn(f"Moment miner skipped ({str(e)[:100]})")
    write_json(batch / "moments.json", moments)
    digest = trend_digest(cfg, focus, topic, headlines, hype, events)
    brief = learning_brief(cfg)
    write_json(batch / "brief.txt.json", {"brief": brief})
    write_json(batch / "hype.json", hype)
    write_json(batch / "digest.json", digest)
    log("Choosing topics...")
    plan = pick_topics(headlines, cfg, n_shorts, n_long, focus, topic, hype=hype, digest=digest, brief=brief,
                       moments=moments, events=events)
    if topic:                                  # your own subject: evergreen is fine, no freshness gate
        for t in plan["shorts"] + plan["long"]:
            t["user_subject"] = True
    write_json(batch / "plan.json", plan)
    return plan, headlines


def _finish_batch(batch: Path, results: list[Path], videos: bool = True) -> None:
    from .. import llm
    if videos:
        log(f"\nDone. {len(results)} video(s) in {batch}")
    for r in results:
        log(f"   OK      {r.parent.name}/{r.name}")
    for f in sorted(batch.glob("*/FAILED.txt")):
        log(f"   FAILED  {f.parent.name}  (see FAILED.txt)")
    rep = llm.usage_report()
    if rep:
        log(rep)
        llm.save_usage(batch / "cost.json")
    if videos:
        log("Watch them, then upload by hand using each folder's upload.txt (title, description, tags, IG caption).")


def _attempt(fmt, t, d, cfg, headlines, minutes, engine, footage_urls, results) -> bool:
    ensure_dir(d)
    try:
        r = make_one(t, fmt, d, cfg, headlines, minutes, engine, footage_urls if fmt == "long" else None)
        (d / "FAILED.txt").unlink(missing_ok=True)
        results.append(r)
        return True
    except Exception as e:  # noqa: BLE001
        from ..llm import CreditsExhausted
        if isinstance(e, CreditsExhausted):
            (d / "FAILED.txt").write_text(f"Not finished: {e}\nAdd credits, then:  python -m dub_agent pick ...\n",
                                          encoding="utf-8")
            raise
        stopped = any(w in str(e) for w in ("stopped before", "STALE", "UNFINISHED", "BLOCKED"))
        hint = ("This idea was stopped on purpose (it would have made a bad Short). Pick another option."
                if stopped else f"Retry this one:  python -m dub_agent rerender \"{d}\"")
        (d / "FAILED.txt").write_text(f"Not finished: {e}\n{hint}\n",
                                      encoding="utf-8")
        warn(f"{d.name} FAILED: {str(e)[:200]}")
        return False


def run(cfg: dict, n_shorts: int = 2, n_long: int = 0, minutes: float = 10, focus: str = "auto",
        topic: str | None = None, footage_urls: list[str] | None = None, engine: str | None = None,
        label: str = "daily") -> list[Path]:
    """Research -> pick topics -> make n_long long video(s) + n_shorts Shorts. topic = the user's own subject (ask)."""
    from .. import llm
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_{label}")
    log(f"Brain: {llm.brain_name(cfg)}"
        + (f"  |  your subject: {topic}" if topic else ""))
    plan, headlines = _research_and_pick(cfg, batch, n_shorts, n_long, focus, topic)
    for t in plan["long"]:
        log(f"   LONG : {t.get('title')}  - {str(t.get('why_now', ''))[:90]}")
    for k, t in enumerate(plan["shorts"]):
        log(f"   {'SHORT' if k < n_shorts else 'spare'}: {t.get('title')}  - {str(t.get('why_now', ''))[:80]}")
    results: list[Path] = []
    for i, t in enumerate(plan["long"]):
        _attempt("long", t, batch / f"long_{i + 1:02d}", cfg, headlines, minutes, engine, footage_urls, results)
    made, k = 0, 0
    for t in plan["shorts"]:                    # keep going through the spares until we have n_shorts
        if made >= n_shorts:
            break
        k += 1
        if k > n_shorts:
            log(f"   using a spare topic to reach {n_shorts} Shorts")
        try:
            made += _attempt("short", t, batch / f"short_{k:02d}", cfg, headlines, minutes, engine, None, results)
        except RuntimeError as e:
            warn(f"STOPPED: {e}")
            break
    _finish_batch(batch, results)
    return results


# ------------------------------------------------------------------ options -> you choose -> make
OPTIONS_FILE = "options.json"


def _score(t: dict) -> float:
    sc = t.get("scorecard") or {}
    try:
        return float(sc.get("total") or sum(float(sc.get(k) or 0) for k in ("format", "hype", "fresh", "visual", "india",
                                                                             "novel", "clear")))
    except (TypeError, ValueError):
        return 0.0


_GENERIC = {"gta", "the", "and", "game", "games", "video", "new", "with", "from", "this", "that", "his", "her",
            "after", "then", "they", "was", "has", "had", "for", "how", "why", "what", "you", "your", "out", "now",
            "2026", "gameplay", "hindi", "live", "part", "episode", "day", "one", "got", "gets", "its"}


def _kw(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9$]+", (text or "").lower()) if len(w) > 2 and w not in _GENERIC}


def _title_overlap(t: dict, title: str) -> int:
    return len(_kw(t.get("title", "")) & _kw(title))


def _probe_footage(t: dict, cfg: dict) -> None:
    """News / secret / glitch ideas: search YouTube (free, titles only) for footage of exactly this story. An idea
    with no video whose title shares 2+ key words with it can't be shown, so it doesn't belong in the options."""
    try:
        found = F.search_footage(t, cfg, 6, None)
    except Exception as e:  # noqa: BLE001
        t["verified"] = {"status": "error", "why": str(e)[:100]}
        return
    keys = _kw(t.get("title", "")) | _kw(" ".join(map(str, t.get("story") or [])))
    scored = sorted(((len(keys & _kw(it.get("title", ""))), it) for it in found), key=lambda x: -x[0])
    good = [it for sc, it in scored if sc >= 2]
    if good:
        t["footage_urls"] = list(dict.fromkeys([it["url"] for it in good] + list(t.get("footage_urls") or [])))
        t["verified"] = {"status": "footage", "videos": [it.get("title", "")[:60] for it in good[:3]]}
    else:
        t["verified"] = {"status": "not_found", "why": "no YouTube video shows this exact story"}


def _deep_check(t: dict, cfg: dict) -> None:
    """v16, original_only: do NOW, before you choose, exactly what pick would do - take the story's minutes from
    the ORIGINAL upload / stream / broadcast (located in its captions, or its most-replayed spots), download and
    scan them, then let Haiku judge whether the story is on screen. Only a pass is listed, and pick reuses these
    clips, so a listed idea can no longer fail on 'footage does not show the story'. ~1-2 cents per idea."""
    from .factcheck import footage_check
    n = cfg.get("news", {})
    max_h = float(n.get("max_story_age_days", 7)) * 24
    title = str(t.get("title", ""))[:55]
    had_moment = bool(t.get("moment"))
    try:
        vids = [v for v in t.get("source_videos") or [] if v.get("hours") is not None]
        if t.get("source_videos") and not t.get("event") and vids and all(float(v["hours"]) > max_h for v in vids):
            raise RuntimeError("the original video is older than the freshness limit")
        if t.get("event"):
            from .factcheck import official_standings
            st = official_standings(t, cfg)
            if not st:
                raise RuntimeError("no FINAL standings on the official broadcast yet")
            t["_official_standings"] = st
        items = _gather_footage(t, "short", cfg, Path(cfg["work_dir"]), None, search=False)
        said = (t.get("moment") or {}).get("said") or t.get("_what_happens") or ""
        fc = footage_check(t, items, {"said": said}, cfg)
        if fc.get("shows_story") is False:
            raise RuntimeError("the scanned clips do not show it: " + str(fc.get("missing") or "")[:140])
        if fc.get("key_moment_visible") is False:
            raise RuntimeError("the moment the title promises is not on screen: " + str(fc.get("missing") or "")[:140])
        t["_footage"], t["_footage_check"] = items, fc
        if not had_moment:
            t["_mined_moment"] = True             # moment now holds the scanned clip - not a 'most replayed' moment
        src = items[0] if items else {}
        sec = min((float(x["start"]) for x in src.get("lowres_sections") or []), default=0.0)
        t["verified"] = {"status": "scanned", "video": f"{src.get('channel', '')}: {src.get('title', '')}"[:70],
                         "at": f"{int(sec) // 60}:{int(sec) % 60:02d}"}
        log(f"   OK   {title}  <- {t['verified']['video']} @ {t['verified']['at']}")
    except Exception as e:  # noqa: BLE001
        from ..llm import CreditsExhausted
        if isinstance(e, CreditsExhausted):
            raise
        why = re.sub(r" - stopped before[^:]*:\s*", ": ", str(e))
        t["verified"] = {"status": "blocked" if "BLOCKED" in str(e) else "not_found", "why": why[:200]}
        log(f"   DROP {title}  ({why[:120]})")


def verify_options(opts: list[dict], cfg: dict) -> list[dict]:
    """Before you choose: for every idea built on a creator's video, read that video's own captions (free download
    of text, ~0.2 cents of Haiku) and find the minute where the story happens. Ideas whose story is NOT in the
    video, or whose video YouTube won't give us (age-restricted with expired cookies), go to the bottom, marked.
    Without this, 3 of 3 picks on 16 Dec failed only after their research and scans were paid for."""
    from .scout import VideoBlocked, locate_story
    if not cfg.get("news", {}).get("verify_options", True):
        return opts
    if cfg.get("news", {}).get("original_only", True):
        log(f"Scanning the original video of each idea ({len(opts)}) - only ideas whose story is ON SCREEN are listed...")
        with ThreadPoolExecutor(max_workers=2) as ex:
            list(ex.map(lambda t: _deep_check(t, cfg), [t for t in opts if not t.get("user_subject")]))
        for t in opts:
            if t.get("user_subject"):
                t["verified"] = t.get("verified") or {"status": "no_captions"}
        return opts
    log(f"Checking each idea against its video's captions ({sum(1 for t in opts if t.get('source_videos'))} to check)...")
    for t in opts:
        if t.get("event"):
            continue
        if not t.get("source_videos"):
            _probe_footage(t, cfg)           # a news / secret / glitch story: is there footage of exactly this?
            continue
        sv = t["source_videos"][0]
        story = f"{t.get('title', '')} - " + " -> ".join(map(str, t.get("story") or []))
        try:
            r = locate_story(cfg, sv["url"], sv.get("title", ""), story)
        except VideoBlocked as e:
            t["verified"] = {"status": "blocked", "why": str(e)}
            continue
        except Exception as e:  # noqa: BLE001
            t["verified"] = {"status": "error", "why": str(e)[:120]}
            continue
        if r["found"] is False and _title_overlap(t, sv.get("title", "")) >= 3:
            r["found"] = None                 # the video's own title clearly matches: transcript too weak to overrule
        if r["found"] is None:
            t["verified"] = {"status": "no_captions"}
        elif r["found"]:
            m0 = r["moments"][0]
            t["verified"] = {"status": "found", "at": f"{int(m0['start']) // 60}:{int(m0['start']) % 60:02d}",
                             "windows": [[m["start"], m["end"]] for m in r["moments"]],
                             "what_happens": r["what_happens"]}
        else:
            t["verified"] = {"status": "not_found", "why": r.get("why_not") or r.get("what_happens", "")}
    rank = {"found": 0, "footage": 0, None: 1, "no_captions": 1, "error": 1, "not_found": 3, "blocked": 3}
    opts.sort(key=lambda t: rank.get((t.get("verified") or {}).get("status"), 1))
    return opts


def options(cfg: dict, count: int = 10, focus: str = "auto", topic: str | None = None) -> Path:
    """Research everything, then show `count` rated Short ideas. Nothing is voiced or rendered. With original_only
    (default) each idea's original video is scanned first (~1-2 cents per idea, ~20-35 cents for a full list).
    You choose:   python -m dub_agent pick 2 5"""
    from .. import llm
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_options")
    log(f"Brain: {llm.brain_name(cfg)} - finding {count} options")
    plan, headlines = _research_and_pick(cfg, batch, count, 0, focus, topic)    # ~count+2 candidates
    checked = verify_options(plan["shorts"][:count + 4], cfg)
    good = [t for t in checked if (t.get("verified") or {}).get("status") not in ("not_found", "blocked")]
    bad = [t for t in checked if t not in good]
    if bad:
        log(f"   {len(bad)} idea(s) dropped after checking their video: "
            + "; ".join(f"{t.get('title', '')[:50]} ({(t.get('verified') or {}).get('status')})" for t in bad))
    opts = good[:count]                       # an idea that failed its check is never shown
    if len(opts) < count:
        log(f"   only {len(opts)} idea(s) passed the checks today")
    write_json(batch / OPTIONS_FILE, {"made": stamp, "focus": focus, "options": opts, "headlines": headlines})
    write_json(Path(cfg["work_dir"]) / "memory" / "last_options.json", {"dir": str(batch)})
    lines = [f"\n{'#':>2}  {'SCORE':>5}  {'FMT':<4} {'FRESH':>5} {'STORY':>5} {'INDIA':>5} {'VIS':>3}  TITLE / why now"]
    for i, t in enumerate(opts, 1):
        sc = t.get("scorecard") or {}
        v = t.get("verified") or {}
        tag = (" [EVENT]" if t.get("event") else " [MOMENT]" if t.get("moment") and not t.get("_mined_moment") else "") + (
            f"  [SCANNED: {v.get('video', '')} @ {v['at']}]" if v.get("status") == "scanned" else
            f"  [FOUND IN VIDEO at {v['at']}]" if v.get("status") == "found" else
            f"  [FOOTAGE: {len(v.get('videos') or [])} matching video(s)]" if v.get("status") == "footage" else
            "  [NOT IN THE VIDEO - skip]" if v.get("status") == "not_found" else
            "  [BLOCKED: age-restricted - refresh cookies]" if v.get("status") == "blocked" else
            "  [unchecked: no captions yet]" if v.get("status") == "no_captions" else "")
        lines.append(f"{i:>2}  {_score(t):>5.0f}  {str(sc.get('format', '-')):<4} {str(sc.get('fresh', '-')):>5} "
                     f"{str(sc.get('story', '-')):>5} {str(sc.get('india', '-')):>5} {str(sc.get('visual', '-')):>3}  "
                     f"{t.get('title', '')}{tag}")
        lines.append(f"{'':>17}{str(t.get('why_now', ''))[:110]}")
        if t.get("story"):
            lines.append(f"{'':>17}story: " + " -> ".join(str(b)[:40] for b in t["story"][:4]))
        seen = str((t.get("_footage_check") or {}).get("story_from_footage") or "")
        if seen:
            lines.append(f"{'':>17}ON SCREEN: {seen[:200]}")
    lines.append("\nScore = 7 scores out of 70 (50+ = strong). [SCANNED] = the original video was downloaded and the "
                 "story was seen on screen; pick uses exactly those clips. "
                 "Make your two:   python -m dub_agent pick 1 3")
    txt = "\n".join(lines)
    (batch / "OPTIONS.txt").write_text(txt, encoding="utf-8")
    print(txt)
    _finish_batch(batch, [], videos=False)
    return batch


def prepare(t: dict, d_: Path) -> None:
    """The idea's folder before the Short is made: checked facts + the ChatGPT cover prompt."""
    if t.get("thumbnail_prompt"):
        ensure_dir(d_)
        (d_ / "THUMBNAIL_chatgpt.txt").write_text(
            "Paste into ChatGPT (image), attach the creator's facecam frame if you want his face on it:\n\n"
            + t["thumbnail_prompt"] + "\n\nVertical 9:16, 1080x1920. Leave the top third clear for the text: "
            + f"\"{(t.get('cover_options') or [{}])[0].get('big') or 'GTA 6'}\" + " + (t.get("cover_lines") or ["?"])[0] + "\n\nOther cover lines: "
            + " | ".join(t.get("cover_lines") or []) + "\n", encoding="utf-8")
    if t.get("_facts") and not (d_ / "facts.json").exists():
        write_json(ensure_dir(d_) / "facts.json", t["_facts"])   # footage-first: the facts ARE the clips


def pick(cfg: dict, numbers: list[int], from_dir: str | None = None, engine: str | None = None,
         hooks: dict | None = None) -> list[Path]:
    """Make the Shorts you chose from the last `options` list (numbers as printed)."""
    src = Path(from_dir) if from_dir else None
    if not src:
        last = Path(cfg["work_dir"]) / "memory" / "last_options.json"
        if not last.exists():
            raise SystemExit("No options list yet. Run first:   python -m dub_agent options")
        src = Path(read_json(last)["dir"])
    data = read_json(src / OPTIONS_FILE)
    opts = data["options"]
    bad = [n for n in numbers if not 1 <= n <= len(opts)]
    if bad:
        raise SystemExit(f"Option number(s) {bad} not in the list (1-{len(opts)}). See {src / 'OPTIONS.txt'}")
    age_h = (dt.datetime.now() - dt.datetime.strptime(data["made"], "%Y%m%d_%H%M")).total_seconds() / 3600
    if age_h > 12 and data.get("focus") not in ("secrets", "daily"):
        warn(f"These options are {age_h:.0f} hours old - news moves fast. Consider:  python -m dub_agent options")
    hype = read_json(src / "hype.json") if (src / "hype.json").exists() else []
    results: list[Path] = []
    for n_ in numbers:
        t = opts[n_ - 1]
        cr = str(t.get("creator") or "").lower().strip()
        if t.get("source_videos") and not t.get("moment") and not t.get("_footage") and not (
                len(cr) > 3 and any(cr in str(v.get("channel", "")).lower() for v in t["source_videos"])):
            t.pop("source_videos", None)          # options before v15.1 tied news stories to random GTA 6 videos
            t.pop("verified", None)
            d0 = src / f"short_{n_:02d}"
            for f in ("facts.json", "footage.json", "FAILED.txt"):
                (d0 / f).unlink(missing_ok=True)
        if "source_videos" not in t and hype:      # options made before v13.8: find the creator's upload again
            from .topics import match_source
            hit = match_source(t, hype)
            t["source_videos"] = [{"title": h.get("title", ""), "channel": h.get("channel", ""), "url": h["url"],
                                   "views": h.get("views"), "hours": h.get("hours")} for h in hit]
            t["footage_urls"] = list(dict.fromkeys((t.get("footage_urls") or []) + [h["url"] for h in hit]))
        d_ = src / f"short_{n_:02d}"
        fl = d_ / "FAILED.txt"
        if fl.exists() and "STALE" in fl.read_text(encoding="utf-8", errors="ignore"):
            (d_ / "facts.json").unlink(missing_ok=True)          # research again, now with the creator's upload as proof
        hk = (hooks or {}).get(n_)
        if hk and (t.get("hooks") or {}).get(hk, {}).get("line"):
            t["hook"], t["best_hook"] = t["hooks"][hk]["line"], hk
            (d_ / "script.json").unlink(missing_ok=True)          # a new hook = a new script
            log(f"   option {n_}: hook {hk} - {t['hook']}")
        prepare(t, d_)
        log(f"   making option {n_}: {t.get('title')}")
        try:
            _attempt("short", t, src / f"short_{n_:02d}", cfg, data.get("headlines") or [], 10, engine, None, results)
        except RuntimeError as e:             # credits ran out: the next picks would fail the same way
            warn(f"STOPPED: {e}. Nothing more was attempted; pick the rest again after adding credits.")
            break
    _finish_batch(src, results)
    return results
