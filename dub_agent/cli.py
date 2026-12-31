"""Command line:  python -m dub_agent <command> ...

  run URL            watch the whole video, then make vertical Shorts (--format shorts), a long 16:9 story
                     episode (--format episode) or both; every story stars your channel's main character
  rerender DIR       re-make one short after you edit its script.json (only changed lines are re-voiced)
  voices             audition every voice of an engine with a sample line
  check              verify ffmpeg, API keys and creators.yaml
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .config import ROOT, load_config, load_creators
from .utils import ensure_dir, env, log, need_binary, parse_time


def _moments(text: str | None):
    if not text:
        return None
    out = []
    for part in text.split(","):
        a, b = part.strip().split("-")
        out.append((parse_time(a), parse_time(b)))
    return out


def cmd_run(a, cfg):
    from .pipeline import run_sources

    if a.layout:
        cfg["video"]["layout"] = a.layout
    if a.game_audio is not None:
        cfg["audio"]["game_audio_volume"] = a.game_audio
    run_sources(
        a.source, cfg, n_shorts=a.shorts, start=parse_time(a.start), end=parse_time(a.end),
        engine=a.engine, style_note=a.style or "", allow_unlisted=a.allow_unlisted,
        manual_moments=_moments(a.moments), creator_handle=a.creator, script_file=a.script,
        fmt=a.format, episode_minutes=a.minutes,
    )


def cmd_make(a, cfg):
    from .news.make import run

    n = cfg["news"]
    run(cfg, n_shorts=a.shorts if a.shorts is not None else int(n["shorts_per_day"]),
        n_long=1 if (a.long or (n.get("long_enabled") and not a.no_long)) else 0, minutes=a.minutes or float(n["long_minutes"]),
        focus=a.focus or n.get("focus", "auto"), topic=a.topic, footage_urls=a.footage, engine=a.engine)


def cmd_shorts(a, cfg):
    from .news.make import run
    n = cfg["news"]
    run(cfg, n_shorts=max(1, a.count or int(n.get("shorts_per_run", 2))), n_long=0,
        focus=a.focus or n.get("focus", "auto"), engine=a.engine, label="shorts")


def cmd_options(a, cfg):
    from .news.make import options
    n = cfg["news"]
    topic = " ".join(a.subject).strip() if a.subject else None
    options(cfg, count=max(3, a.count or int(cfg["news"].get("options_count", 10))), focus=a.focus or n.get("focus", "auto"), topic=topic)


def cmd_secrets(a, cfg):
    from .news.secrets import secrets_options
    secrets_options(cfg, count=max(1, min(15, a.count)))


def cmd_stories(a, cfg):
    from .news.creators import stories_options
    stories_options(cfg, count=max(1, min(12, a.count)), about=" ".join(a.about or []).strip())


def cmd_daily(a, cfg):
    from . import llm
    from .news.daily import run as daily
    if not a.api:                              # never paid API credits by accident
        cfg.setdefault("brain", {})["provider"] = "claude_code"
        if not llm.uses_plan(cfg):
            raise SystemExit("The daily run uses your Claude plan, but Claude Code was not found on this computer.\n"
                             "Check with:  python -m dub_agent --plan check      (or pay per call:  daily --api)")
    daily(cfg, make=a.count, ideas_only=a.ideas, fresh=a.new, engine=a.engine, open_page=not a.no_open)


def cmd_clean(a, cfg):
    from .news.cleanup import clean_media
    clean_media(cfg, quiet=False)


def cmd_heat(a, cfg):
    from .news.creators import show_heat
    show_heat(cfg)


def cmd_radar(a, cfg):
    from .news.radar import show
    show(cfg, a.game, a.hours, a.every)


def cmd_gta(a, cfg):
    from .news.gta import gta_options
    games = ["gta", "bgmi"] if a.game == "all" else [a.game]
    gta_options(cfg, videos=max(1, a.videos or int(cfg["news"].get("gta_videos", 8))), wide=a.wide, games=games,
                hours=a.hours, url=a.url, story=a.story or "")


def cmd_pick(a, cfg):
    from .news.make import pick
    nums, hooks = [], {}
    for x in a.numbers:                       # "2" or "2:B" (idea 2 with hook B)
        n_, _, h = str(x).partition(":")
        if not n_.isdigit():
            raise SystemExit(f"'{x}' is not an option number (e.g. 2 or 2:B)")
        nums.append(int(n_))
        if h:
            hooks[int(n_)] = h.strip().upper()[:1]
    pick(cfg, nums, a.from_dir, a.engine, hooks=hooks)


def cmd_long(a, cfg):
    from .news.make import run
    n = cfg["news"]
    run(cfg, n_shorts=0, n_long=1, minutes=a.minutes or float(n["long_minutes"]),
        focus=a.focus or n.get("focus", "auto"), footage_urls=a.footage, engine=a.engine, label="long")


def cmd_ask(a, cfg):
    from .news.make import run
    n = cfg["news"]
    q = " ".join(a.subject).strip()
    if not q:
        raise SystemExit('Give your topic or question, e.g.  python -m dub_agent ask "BGMI Masters Series 2026 final"')
    want_long = a.format in ("long", "both")
    want_shorts = a.format in ("shorts", "both")
    run(cfg, n_shorts=(a.count or int(n.get("shorts_per_run", 2))) if want_shorts else 0, n_long=1 if want_long else 0,
        minutes=a.minutes or float(n["long_minutes"]), focus="auto", topic=q, footage_urls=a.footage,
        engine=a.engine, label="ask")


def cmd_learn(a, cfg):
    from .news.scout import learning_brief, discover_trending
    if a.scout:
        discover_trending(cfg, a.focus or "auto")
    print(learning_brief(cfg) or "Nothing to learn yet - upload a few videos first (the agent reads their views).")


def cmd_review(a, cfg):
    from .news.video_review import review
    d = Path(a.short_dir)
    mp4 = next((f for f in sorted(d.glob("*.mp4")) if not f.name.startswith("_")), None)
    if not mp4:
        raise SystemExit(f"No video in {d}")
    cfg["anthropic"]["video_review"] = "all"
    review(d, mp4, cfg)


def cmd_fix(a, cfg):
    """Repair a finished Short: pick every shot by looking at the frames, then render + review + repair."""
    from .news import storyboard as SB
    d = Path(a.short_dir)
    if not (d / "topic.json").exists() or not (d / "script.json").exists():
        raise SystemExit(f"{d} is not the folder of a finished Short (e.g. output\\<run>_options\\short_02)")
    if not SB.enabled(cfg):
        raise SystemExit("Run it on your Claude plan:  python -m dub_agent --plan fix ...")
    from .news.make import make_one
    from .utils import read_json
    cfg["_fix"] = True
    make_one(read_json(d / "topic.json"), "short", d, cfg, [], 10, a.engine, None)


def cmd_rerender(a, cfg):
    from .pipeline import produce

    d = Path(a.short_dir)
    if (d / "meta.json").exists() or (d / "topic.json").exists():
        from .news.make import make_one
        from .utils import read_json
        fmt = "long" if d.name.startswith("long") else "short"
        make_one(read_json(d / "topic.json"), fmt, d, cfg, [], float(cfg["news"]["long_minutes"]), a.engine, None)
        return

    if a.layout:
        cfg["video"]["layout"] = a.layout
    produce(Path(a.short_dir), cfg, a.engine)


def cmd_voices(a, cfg):
    from .utils import load_audio, save_wav
    from .voices import make_engine, trim_silence

    eng_name = a.engine or cfg["voice"]["engine"]
    eng = make_engine(eng_name, cfg)
    ecfg = cfg["voice"].get(eng_name, {})
    voices = list(ecfg.get("male_voices") or []) + list(ecfg.get("female_voices") or [])
    if not voices:
        sys.exit(f"No voices configured for {eng_name} in config.yaml")
    out_dir = ensure_dir(Path(cfg["output_dir"]) / f"voice_samples_{eng_name}")
    text = a.text or "Arre bhai, ye gaadi meri hai! Police aa gayi, ab mummy ko kya bolunga?"
    for v in voices:
        out = out_dir / f"{v}.wav"
        log(f"Voice {v}...")
        try:
            eng.synth(text, v, "panicked but funny, fast", "a desi guy in trouble", out)
            save_wav(out, trim_silence(load_audio(out)))
        except Exception as e:  # noqa: BLE001
            log(f"  failed: {str(e)[:150]}")
    log(f"Listen to the samples in: {out_dir}")


def cmd_discover(a, cfg):
    from . import discover

    print(f"Target game right now: {discover.GAME_LABEL[discover.target_game(cfg)]}\n")
    titles, rows = discover.trend_radar(cfg)
    discover.write_outreach(rows, cfg)
    print()
    cands = discover.watchlist_candidates(cfg)
    print(f"\nFresh gameplay from your creators: {len(cands)} (top {cfg['discover']['pick_top']} would be used)")
    print("Every decision with its reason: discover_report.csv")


def cmd_autopilot(a, cfg):
    from . import autopilot

    autopilot.run(cfg, dry_run=a.dry_run, upload=False if a.no_upload else None)


def cmd_auth(a, cfg):
    from .uploader import get_service

    yt = get_service(cfg)
    me = yt.channels().list(part="snippet", mine=True).execute()
    items = me.get("items") or []
    log(f"Connected to YouTube channel: {items[0]['snippet']['title'] if items else '(unknown)'}")


def cmd_upload(a, cfg):
    import datetime as dt

    from .uploader import _tz, upload_dir

    at = None
    if a.at:
        at = dt.datetime.strptime(a.at, "%Y-%m-%d %H:%M").replace(tzinfo=_tz(cfg))
    for d in a.dirs:
        upload_dir(Path(d), cfg, at)


def cmd_schedule(a, cfg):
    from .autopilot import install_windows_task

    install_windows_task(a.every)


def _channel_from_url(url: str) -> dict | None:
    import yt_dlp

    class _Q:
        def debug(self, m): pass
        def info(self, m): pass
        def warning(self, m): pass
        def error(self, m): pass

    try:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "extract_flat": "in_playlist",
                               "playlistend": 1, "logger": _Q()}) as y:
            info = y.extract_info(url, download=False)
    except Exception:  # noqa: BLE001
        return None
    if not info:
        return None
    cid = info.get("channel_id") or (info.get("id") if str(info.get("id", "")).startswith("UC") else "")
    if not cid:
        return None
    handle = info.get("uploader_id") if str(info.get("uploader_id", "")).startswith("@") else ""
    return {"name": info.get("channel") or info.get("uploader") or info.get("title") or cid, "handle": handle,
            "channel_id": cid, "channel_url": info.get("channel_url") or f"https://www.youtube.com/channel/{cid}"}


def _search_channels(name: str) -> list[dict]:
    import yt_dlp

    out, seen = [], set()
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "extract_flat": "in_playlist",
                               "playlistend": 15, "no_warnings": True}) as y:
            res = y.extract_info(f"ytsearch15:{name} gta", download=False) or {}
        for e in res.get("entries") or []:
            cid = (e or {}).get("channel_id")
            if cid and cid not in seen:
                seen.add(cid)
                out.append({"name": e.get("channel") or e.get("uploader") or cid, "channel_id": cid,
                            "channel_url": e.get("channel_url") or f"https://www.youtube.com/channel/{cid}",
                            "example": e.get("title", "")})
    except Exception:  # noqa: BLE001
        pass
    return out[:8]


def cmd_add_creator(a, cfg):
    """Add a creator who gave permission. Accepts a video URL, channel URL, @handle or just the channel name."""
    import yaml

    from .config import ROOT

    raw = a.url.strip()
    entry = None
    if "kick.com" in raw:
        slug = raw.rstrip("/").split("kick.com/")[-1].split("/")[0]
        entry = {"name": a.name or slug, "kick": slug}
    else:
        tries = []
        if raw.startswith("http"):
            tries.append(raw.replace(" ", ""))
        elif raw.startswith("@"):
            tries.append("https://www.youtube.com/" + raw.replace(" ", ""))
        elif raw.startswith("UC") and " " not in raw:
            tries.append(f"https://www.youtube.com/channel/{raw}")
        for t in tries:
            entry = _channel_from_url(t)
            if entry:
                break
        if not entry:
            name = re.sub(r"https?://(www\.)?youtube\.com/", "", raw).lstrip("@").strip() or raw
            log(f"Couldn't open that link directly - searching YouTube for channel '{name}'...")
            found = _search_channels(name)
            if not found:
                sys.exit("No matching channel found. Open one of their videos and copy the URL from the address bar.")
            for i, c in enumerate(found, 1):
                print(f"  {i}. {c['name']}   (e.g. \"{c['example'][:60]}\")   {c['channel_url']}")
            pick = input("Which number is the right channel? (Enter to cancel): ").strip()
            if not pick.isdigit() or not (1 <= int(pick) <= len(found)):
                sys.exit("Cancelled.")
            entry = {k: v for k, v in found[int(pick) - 1].items() if k != "example"}
        if a.name:
            entry["name"] = a.name
    entry["permission"] = a.permission
    entry["status"] = "approved"
    path = ROOT / "creators.yaml"
    data = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}) or {}
    lst = [c for c in (data.get("creators") or []) if c and c.get("name") != "Example Gamer"]
    key = entry.get("channel_id") or entry.get("kick")
    lst = [c for c in lst if (c.get("channel_id") or c.get("kick")) != key]
    lst.append({k: v for k, v in entry.items() if v})
    from .config import save_creators
    save_creators(lst)
    log(f"Added to creators.yaml: {entry.get('name')}  ({entry.get('channel_url') or entry.get('kick')})")


def cmd_models(a, cfg):
    from . import brain
    from . import models as M

    client = brain._client()
    names = M.available(client)
    print("Gemini models your key can use:")
    for n in sorted(names, key=M._version, reverse=True):
        print("  ", n)


def cmd_approve(a, cfg):
    from .config import set_creator_status

    c = set_creator_status(a.channel, "approved", a.note)
    if not c:
        sys.exit(f"No creator matching '{a.channel}' in creators.yaml. Run: python -m dub_agent pending")
    log(f"Approved: {c.get('name')} ({c.get('channel_url', '')}). Their held videos upload on the next autopilot run.")
    if a.upload_now:
        from .config import ROOT
        from .uploader import upload_dir
        for d in sorted((ROOT / "output").glob("*/*")):
            if (d / "AWAITING_PERMISSION.txt").exists():
                upload_dir(d, cfg)


def cmd_reject(a, cfg):
    from .config import set_creator_status

    c = set_creator_status(a.channel, "rejected", a.note or "said no")
    if not c:
        sys.exit(f"No creator matching '{a.channel}'.")
    log(f"Marked rejected: {c.get('name')}. Their footage won't be used or uploaded.")


def cmd_pending(a, cfg):
    from .config import ROOT, creator_status, load_creators

    pend = [c for c in load_creators() if creator_status(c) == "pending"]
    held = {}
    for d in sorted((ROOT / "output").glob("*/*")):
        f = d / "AWAITING_PERMISSION.txt"
        if f.exists():
            for c in pend:
                if c.get("name") and c["name"] in f.read_text(encoding="utf-8"):
                    held.setdefault(c["name"], []).append(str(d))
    if not pend:
        print("No pending creators.")
        return
    me = cfg["upload"].get("channel_name") or "(your channel)"
    print(f"{len(pend)} creator(s) waiting for your WhatsApp OK:\n")
    for c in pend:
        n = len(held.get(c.get("name"), []))
        print(f"- {c.get('name')}   {c.get('channel_url', '')}   videos waiting: {n}")
        print(f"    found via: {c.get('found_video', '')}")
        print(f'    message: Hi {c.get("name")}! Loved your GTA gameplay. I run a Hindi story-dub channel ({me}) - '
              "can I use some of your gameplay footage with full credit + link in every video?")
        print(f'    approve: python -m dub_agent approve "{c.get("name")}" "WhatsApp <date> - OK"\n')


def cmd_check(a, cfg):
    ok = True
    import shutil as _sh
    from . import discover as _d
    log(f"target game: {_d.GAME_LABEL[_d.target_game(cfg)]}")
    log(f"deno (needed by yt-dlp for YouTube): {'OK' if _sh.which('deno') else 'MISSING - winget install DenoLand.Deno --source winget'}")
    import os as _os
    cf = _os.environ.get("DUB_COOKIES_FILE")
    if cf and Path(cf).exists():
        log(f"cookies.txt: {'OK (YouTube cookies found)' if _d.clean_cookies(cf) else 'INVALID (see warning above)'}")
    else:
        log("cookies.txt: not found (recommended - see README 'YouTube bot check')")
    for b in ("ffmpeg", "ffprobe"):
        try:
            need_binary(b)
            log(f"{b}: OK")
        except SystemExit:
            log(f"{b}: MISSING")
            ok = False
    for mod in ("yt_dlp", "google.genai", "yaml", "numpy", "requests", "PIL", "googleapiclient", "google_auth_oauthlib", "anthropic"):
        try:
            __import__(mod)
            log(f"python {mod}: OK")
        except ImportError:
            log(f"python {mod}: MISSING (pip install -r requirements.txt)")
            ok = False
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "SARVAM_API_KEY", "ELEVENLABS_API_KEY"):
        log(f"{k}: {'set' if env(k) else 'not set'}")
    from . import llm
    log(f"Brain for news videos: {llm.brain_name(cfg)}")
    log(f"Claude Code (for --plan): {llm._claude_bin() or 'NOT INSTALLED - https://claude.com/claude-code'}")
    if llm._claude_bin() and a.plan:
        try:
            data, _ = llm.ask_json(cfg, 'Return {"ok": true}', task="fast", key="ok", step="check")
            log("Claude Code: connected - Claude steps will use your plan (no API credits)")
        except BaseException as e:  # noqa: BLE001
            log(f"Claude Code: NOT ready ({str(e)[:200]})")
            ok = False
    if env("ANTHROPIC_API_KEY") and not a.plan:
        try:
            data, _ = llm.ask_json(cfg, 'Return {"ok": true}', task="fast", key="ok", max_tokens=50)
            log(f"Claude: connected ({llm._acfg(cfg)['fast_model']} answered)")
        except BaseException as e:  # noqa: BLE001
            log(f"Claude: could not connect ({str(e)[:160]})")
            ok = False
    if env("GEMINI_API_KEY"):
        try:
            from . import brain
            brain._client()  # logs the models it will use
        except BaseException as e:  # noqa: BLE001
            log(f"Gemini: could not connect ({str(e)[:120]})")
            ok = False
    cr = load_creators()
    log(f"creators.yaml: {len(cr)} creator(s) with permission")
    for c in cr:
        log(f"   - {c.get('name')} {c.get('handle', '')} :: {c.get('permission', '(no note!)')}")
    music = [m for m in Path(cfg["audio"]["music_dir"]).glob("*.*") if m.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")] if Path(cfg["audio"]["music_dir"]).exists() else []
    log(f"background music tracks: {len(music)}")
    log("All good!" if ok else "Fix the MISSING items above.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="dub_agent", description="GTA story-dub agent: discover -> scan -> write -> voice -> render -> schedule")
    p.add_argument("--config", help="path to config.yaml")
    p.add_argument("--plan", action="store_true",
                   help="use Claude Code on your Claude Pro/Max plan for every Claude step (no API credits). "
                        "Without it: the API setup as before")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="make an episode and/or shorts from video URL(s) you choose")
    r.add_argument("source", nargs="+", help="one or more YouTube/Kick URLs (scenes from all are mixed)")
    r.add_argument("--format", choices=["shorts", "episode", "both"], default="shorts",
                   help="shorts = vertical Shorts (default) | episode = one long 16:9 story video | both")
    r.add_argument("--minutes", type=float, help="target length of the episode in minutes (default 10)")
    r.add_argument("--shorts", type=int, help="maximum shorts to make; the AI only makes the good ones (default 6)")
    r.add_argument("--start", help="optional: only scan from this time (by default the WHOLE video is scanned)")
    r.add_argument("--end", help="optional: ... until this time")
    r.add_argument("--engine", choices=["gemini", "sarvam", "elevenlabs", "dummy"])
    r.add_argument("--style", help="extra comedy direction, e.g. 'Bunty is a Delhi auto-wala'")
    r.add_argument("--layout", choices=["crop", "blurfill"])
    r.add_argument("--moments", help="skip AI picking: '75-110,300-340' (seconds or mm:ss)")
    r.add_argument("--script", help="use your own script.json instead of AI writing (needs --moments)")
    r.add_argument("--creator", help="creator handle for local files, e.g. @gamerbhai (must be in creators.yaml)")
    r.add_argument("--game-audio", type=float, help="0-1 volume of original audio (default 0 = muted)")
    r.add_argument("--allow-unlisted", action="store_true", help="skip creators.yaml check (only for your own footage)")
    r.set_defaults(func=cmd_run)

    mk = sub.add_parser("make", help="ONE command: today's hottest topics -> finished long video + Shorts")
    mk.add_argument("--topic", help="choose the long video's topic yourself")
    mk.add_argument("--shorts", type=int, help="how many Shorts (default 4)")
    mk.add_argument("--no-long", action="store_true", help="only Shorts")
    mk.add_argument("--long", action="store_true", help="also make the long video (off by default)")
    mk.add_argument("--minutes", type=float, help="long video length (default 10)")
    mk.add_argument("--focus", choices=["auto", "gaming", "entertainment"])
    mk.add_argument("--footage", nargs="*", help="extra footage URLs for the long video (YouTube/Kick VODs)")
    mk.add_argument("--engine", choices=["gemini", "sarvam", "elevenlabs", "edge", "dummy"])
    mk.set_defaults(func=cmd_make)

    engines = ["gemini", "sarvam", "elevenlabs", "edge", "dummy"]
    so = sub.add_parser("shorts", help="research today's news -> the 2 strongest Shorts (no questions asked)")
    so.add_argument("--count", type=int, help="how many Shorts (default 2)")
    so.add_argument("--focus", choices=["auto", "gaming", "entertainment"])
    so.add_argument("--engine", choices=engines, help="voice engine (default: gemini, falls back to edge)")
    so.set_defaults(func=cmd_shorts)

    rv = sub.add_parser("review", help="Opus watches a finished video and rates it: UPLOAD / FIX FIRST / SKIP")
    rv.add_argument("short_dir")
    rv.set_defaults(func=cmd_review)

    gt = sub.add_parser("gta", help="FOOTAGE FIRST: newest GTA 6 videos of the watch list -> their best moments -> "
                                    "Short ideas written from what is on screen (then: pick N)")
    gt.add_argument("--videos", type=int, help="how many GTA 6 videos to watch (default 8)")
    gt.add_argument("--wide", action="store_true", help="also videos trending on YouTube search")
    gt.add_argument("--game", choices=["gta", "bgmi", "all"], default="gta",
                    help="gta (default) | bgmi = BGMI creator streams, official tournaments, watch parties | all")
    gt.add_argument("--hours", type=float, help="only videos of the last N hours, e.g. 6 (default 24, more on a quiet day)")
    gt.add_argument("--url", nargs="+", help="make ideas from this one video. Several links (YouTube or Kick), each with the minutes "
                    "you want, make ONE Short: \"<link>@9:00-9:10\" \"<link>@28:35-29:20\"")
    gt.add_argument("--story", help="with --url: what the Short should tell, in your words")
    gt.set_defaults(func=cmd_gta)

    fx = sub.add_parser("fix", help="repair a finished Short: re-pick every shot by looking at the frames, render, review, repair")
    fx.add_argument("short_dir", help="e.g. output\\<run>_options\\short_02")
    fx.add_argument("--engine", choices=engines)
    fx.set_defaults(func=cmd_fix)

    st = sub.add_parser("stories", help="news + stories about the Indian gaming creators people watch NOW (then: pick N)")
    st.add_argument("--count", type=int, default=6, help="how many ideas (default 6)")
    st.add_argument("--about", nargs="+", help='only about this creator, e.g. --about "Techno Gamerz"')
    st.set_defaults(func=cmd_stories)

    dy = sub.add_parser("daily", help="THE ONE COMMAND: read everything, rate every idea, make the best 3-4 Shorts, review and repair them, report page")
    dy.add_argument("--count", type=int, choices=range(1, 7), help="how many Shorts at most (default 4)")
    dy.add_argument("--ideas", action="store_true", help="stop after the rated list, make nothing")
    dy.add_argument("--new", action="store_true", help="start a new day instead of continuing an unfinished run")
    dy.add_argument("--api", action="store_true", help="use the paid API instead of the Claude plan")
    dy.add_argument("--no-open", action="store_true", help="do not open the report page")
    dy.add_argument("--engine", choices=engines)
    dy.set_defaults(func=cmd_daily)

    cl = sub.add_parser("clean", help="FREE: delete old downloaded source clips (work/news_media only) - daily does this by itself")
    cl.set_defaults(func=cmd_clean)

    ht = sub.add_parser("heat", help="FREE: which creators / Indian gaming trends get the views today - no Claude calls")
    ht.set_defaults(func=cmd_heat)

    sc = sub.add_parser("secrets", help="GTA 6 secrets / easter eggs / 'can you do this?' ideas from ANY date, each built "
                                        "on 1-3 videos of the same thing + checked facts (then: pick N)")
    sc.add_argument("--count", type=int, default=6, help="how many ideas (default 6)")
    sc.set_defaults(func=cmd_secrets)

    rd = sub.add_parser("radar", help="FREE: what is going viral right now (breakouts, rising topics) - no Claude calls")
    rd.add_argument("--game", choices=["gta", "bgmi"], default="gta")
    rd.add_argument("--hours", type=float, default=24, help="how far back to look (default 24)")
    rd.add_argument("--every", type=int, default=0, help="keep scanning every N minutes and beep on a new breakout")
    rd.set_defaults(func=cmd_radar)

    op = sub.add_parser("options", help="research today's news -> the 10 best checked Short ideas to choose from (nothing rendered)")
    op.add_argument("subject", nargs="*", help='optional: limit the ideas to your subject, e.g. "PMGC 2026"')
    op.add_argument("--count", type=int, help="how many options (default 10)")
    op.add_argument("--focus", choices=["auto", "gaming", "entertainment"])
    op.set_defaults(func=cmd_options)

    pk = sub.add_parser("pick", help="make the Shorts you chose from the last options list, e.g.  pick 2 5")
    pk.add_argument("numbers", nargs="+", help="option numbers as printed by 'options' / 'gta'; 2:B = idea 2 with hook B")
    pk.add_argument("--from", dest="from_dir", help="an older options folder (default: the latest)")
    pk.add_argument("--engine", choices=engines)
    pk.set_defaults(func=cmd_pick)

    lo = sub.add_parser("long", help="research today's trends -> 1 long video (deep dive or weekly roundup)")
    lo.add_argument("--minutes", type=float, help="length (default 10)")
    lo.add_argument("--focus", choices=["auto", "gaming", "entertainment"])
    lo.add_argument("--footage", nargs="*", help="extra footage URLs to use")
    lo.add_argument("--engine", choices=engines)
    lo.set_defaults(func=cmd_long)

    le = sub.add_parser("learn", help="show what the agent learned: our winners/flops, benchmark titles, covered topics")
    le.add_argument("--scout", action="store_true", help="also run the trend scout now (finds + remembers new channels)")
    le.add_argument("--focus", choices=["auto", "gaming", "entertainment"])
    le.set_defaults(func=cmd_learn)

    ak = sub.add_parser("ask", help='your topic/question -> research online -> Shorts and/or long video')
    ak.add_argument("subject", nargs="+", help='e.g. "Why did GodLike lose BGIS 2026?"')
    ak.add_argument("--format", choices=["shorts", "long", "both"], default="shorts")
    ak.add_argument("--count", type=int, help="how many Shorts (default 2)")
    ak.add_argument("--minutes", type=float, help="long video length (default 10)")
    ak.add_argument("--footage", nargs="*", help="footage URLs you want used")
    ak.add_argument("--engine", choices=engines)
    ak.set_defaults(func=cmd_ask)

    rr = sub.add_parser("rerender", help="re-make a short after editing its script.json")
    rr.add_argument("short_dir")
    rr.add_argument("--engine", choices=["gemini", "sarvam", "elevenlabs", "edge", "dummy"])
    rr.add_argument("--layout", choices=["crop", "blurfill"])
    rr.set_defaults(func=cmd_rerender)

    v = sub.add_parser("voices", help="audition voices")
    v.add_argument("--engine", choices=["gemini", "sarvam", "elevenlabs", "dummy"])
    v.add_argument("--text")
    v.set_defaults(func=cmd_voices)

    d = sub.add_parser("discover", help="show trending GTA videos + fresh uploads from your creators")
    d.set_defaults(func=cmd_discover)

    ap = sub.add_parser("autopilot", help="find -> make episode + shorts -> schedule upload (fully automatic)")
    ap.add_argument("--dry-run", action="store_true", help="only show what would be picked")
    ap.add_argument("--no-upload", action="store_true", help="make the videos but don't upload")
    ap.set_defaults(func=cmd_autopilot)

    au = sub.add_parser("auth", help="connect your YouTube channel (one time)")
    au.set_defaults(func=cmd_auth)

    up = sub.add_parser("upload", help="upload finished video folder(s) to YouTube, scheduled")
    up.add_argument("dirs", nargs="+")
    up.add_argument("--at", help='publish time "YYYY-MM-DD HH:MM" (default: next free slot)')
    up.set_defaults(func=cmd_upload)

    sc = sub.add_parser("schedule", help="run autopilot automatically every N hours (Windows Task Scheduler)")
    sc.add_argument("--every", type=int, default=2)
    sc.set_defaults(func=cmd_schedule)

    apv = sub.add_parser("approve", help="mark a creator approved (after their WhatsApp OK) - held videos then upload")
    apv.add_argument("channel", help="channel name, @handle, channel ID or URL")
    apv.add_argument("note", nargs="?", default="", help='how they agreed, e.g. "WhatsApp 19 Nov - OK"')
    apv.add_argument("--upload-now", action="store_true", help="upload their held videos immediately")
    apv.set_defaults(func=cmd_approve)

    rj = sub.add_parser("reject", help="mark a creator who said no (their footage is never used)")
    rj.add_argument("channel")
    rj.add_argument("note", nargs="?", default="")
    rj.set_defaults(func=cmd_reject)

    pe = sub.add_parser("pending", help="list creators waiting for permission + their held videos")
    pe.set_defaults(func=cmd_pending)

    mo = sub.add_parser("models", help="list the Gemini models your API key can use")
    mo.set_defaults(func=cmd_models)

    ac = sub.add_parser("add-creator", help="add a creator who gave permission (YouTube or Kick URL)")
    ac.add_argument("url", help="a video URL, channel URL, @handle, or just the channel name")
    ac.add_argument("permission", help='how they gave permission, e.g. "WhatsApp 16 Nov - OK, credit + link"')
    ac.add_argument("--name")
    ac.set_defaults(func=cmd_add_creator)

    c = sub.add_parser("check", help="check setup")
    c.set_defaults(func=cmd_check)

    a = p.parse_args(argv)
    cfg = load_config(a.config)
    if a.plan:
        cfg.setdefault("brain", {})["provider"] = "claude_code"
    if a.cmd not in ("check", "auth", "discover", "schedule", "add-creator", "models", "approve", "reject", "pending", "radar", "heat", "clean"):
        need_binary("ffmpeg")
        need_binary("ffprobe")
    a.func(a, cfg)


if __name__ == "__main__":
    main()
