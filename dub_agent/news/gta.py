"""FOOTAGE FIRST: the latest GTA 6 videos -> their most hyped moments -> Shorts ideas told from what is ON SCREEN.

python -m dub_agent gta              ideas from the newest GTA 6 uploads/streams of the watch list
python -m dub_agent gta --wide       + GTA 6 videos trending on YouTube search (viral player clips)
python -m dub_agent pick 2           make idea 2 with its recommended hook
python -m dub_agent pick 2:B         make idea 2 with hook B

How an idea is found (v18):
  1. candidates: the early radar (radar.py) - what is breaking out in the last 24 h on ANY channel, against that
     channel's own normal; one video per channel, never a video we used in the last 10 days
  2. the most hyped moments of each video: YouTube's 'most replayed' spots AND the most exciting minutes found in its
     captions (both - a fresh video has no replay graph yet), 40-60 s each, downloaded at 360p and watched
  3. Claude writes up to 2 ideas per video ONLY from those scenes, with 3 hooks (A/B/C), a hook analysis, cover
     lines, a viral score and a ready ChatGPT thumbnail prompt - guided by our own winners/flops, the benchmark's
     best titles and the OUTLIER Shorts (3x+ their channel's normal views) of the reference channels
Footage = the idea, so the footage check cannot fail at pick. With Claude Code on the Pro plan it costs no credits.
"""
from __future__ import annotations

import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..utils import ensure_dir, log, warn, write_json
from .radar import topics_text

# what each game's ideas are built from (footage first). Add a game here + its creators in config to support it.
GAMES = {
    "gta": {
        "label": "GTA 6", "stars_key": "star_creators",
        # a title that names only GTA 5 / Online / RP is another game ("GTA 6 VS GTA 5" stays)
        "title_re": r"^(?=.*(gta ?-?(6|vi)\b|grand theft auto (6|vi)\b|leonida))|"
                    r"^(?!.*(gta ?-?(5|v|4|iv|3|iii)\b|gta online|grand theft auto (5|v)\b|san andreas|fivem|\brp\b|"
                    r"los santos|sumo)).*(\bgta\b|grand theft|vice city)",
        "generic": "the 2 most exciting, funny or surprising moments of this video - a chase, crash, robbery, stunt, "
                   "fail, secret found, big reaction, a twist - each something a 45-second Short can show from start "
                   "to payoff",
        "lens": "Indian gaming creators (and the biggest global streamers) doing something specific, funny or crazy "
                "in GTA 6: stunts, heists, chases, secrets, fails, reactions.",
        "title": '"<Creator> <did a specific thing> in GTA 6. <Short twist>."',
        "cover_eg": '"STOLEN = MINE?", "6 STAR?"',
        "radar": ["GTA 6", "GTA 6 hindi", "GTA 6 secret", "GTA 6 funny moments", "GTA 6 glitch", "GTA 6 live hindi"],
        "search": ["GTA 6 gameplay", "GTA 6 easter egg", "GTA 6 stunt", "GTA 6 police chase"],
    },
    "bgmi": {
        "label": "BGMI", "stars_key": "bgmi_stars", "events": True,
        "title_re": r"\bbgmi\b|battlegrounds|\bpubg\b|krafton|\bbgis\b|\bbmps\b|\bbmoc\b|\bpmgc\b|\bpmwc\b|"
                    r"\bpmsl\b|google play arena|conqueror|chicken dinner|\bscrims?\b|\b(1|one) ?v(s)? ?[234]\b",
        "generic": "the 2 most exciting moments of this video - a clutch, a 1v3/1v4, a chicken dinner, the final "
                   "circle, a crazy fight, a funny fail, a rage or big emotional reaction, a team celebration or trophy "
                   "- each something a 45-second Short can show from start to payoff",
        "lens": "Indian BGMI creators, pro players and official tournaments: clutches, 1v4s, chicken dinners, funny or "
                "rage moments on stream, watch-party reactions, the decisive moment of a match day. Creator moments "
                "and dramatic Indian-team moments work; a points table or a plain result does NOT (our standings Shorts "
                "got 0.8-1.5K views). For an official broadcast the story is ONE decisive on-screen moment (the clutch, "
                "the final circle, the winners celebrating) and only numbers readable on screen.",
        "title": '"<Creator / Team> <did a specific thing> in BGMI. <Short twist>." (for a tournament: "<Team> '
                 '<did X> in <Event>. <Twist>.")',
        "cover_eg": '"1 VS 4?", "LAST CIRCLE?"',
        "radar": ["BGMI", "BGMI live hindi", "BGMI clutch", "BGMI esports", "PUBG Mobile esports", "BGMI funny moments"],
        "search": ["BGMI tournament highlights", "BGMI news", "BGMI 1v4", "BGMI watch party"],
    },
}

IDEA = """You are the idea + hook strategist of "Khabar Yaha Waha Ki", a Hindi voice-over Shorts channel about
{lens} Goal: views AND subscribers.

Below is what is ON SCREEN in the most hyped parts of ONE fresh video ({channel}: "{title}", {views:,} views,
uploaded {hours:.0f}h ago) - scene by scene with timings - plus what is said (Hindi auto-captions are poor).
SCENES:
{cat}
SAID:
{said}

HOW IT IS DOING RIGHT NOW (measured): {momentum}
RISING TOPICS TODAY (phrases several different channels suddenly use in their titles): {rising}

WHAT WORKS (real data):
{learn}

Write up to 2 DIFFERENT Short ideas (different moments of this video), told ONLY from these scenes: who does what,
what goes wrong or surprises, the payoff. Never add anything that is not in the scenes or the transcript (no
invented police chase, money amount or quote). If nothing here is a story (menus, loading, talking head, ads,
generic driving with no event), return "ideas": [] with why_not.
For each idea:
- title: {title_shape} English, 45-90 characters, past tense,
  ends with " 🎮", no view counts. Use the outlier title shapes above when they fit.
  {who}
- hooks: 3 different first spoken lines (Hinglish, max 12 words, the first 2 seconds decide everything):
  A = curiosity gap (a question the viewer must see answered), B = stakes / shock (what was at risk, what went
  wrong), C = {hook_c}. Each with "why" (max 10 words).
- best_hook: "A" | "B" | "C" - the one most likely to stop a fast scroller AND match the first scene.
- story: 4 beats, each a CONCRETE thing visible in the scenes: setup -> what went wrong / surprised -> the turn
  -> payoff (end on an open question that makes people comment and follow for part 2).
- key_refs: the scene refs that show the story, in order (e.g. ["v1#2", "v1#5"]).
- cover: 3 cover text options, 1-3 words each, CAPS, curiosity ({cover_eg}) - "{game}" is added.
- thumbnail_prompt: a ChatGPT image prompt for a 9:16 YouTube Shorts cover of THIS moment: the exact scene
  (place, car, action, lighting) as a dramatic, sharp, high-contrast game screenshot look, big empty space at the
  top for "{game}" + the cover text, no real person's face, no logos.
- viral: 1-10 with "why_viral" (max 15 words): would a {game} fan stop, watch to the end and share it?
  Being EARLY counts: prefer the moment people will talk about in the next 24 hours, and a rising topic when the
  scenes really show it. A moment every channel already posted is worth less. Never mention views, speed or hours.
Return JSON only: {{"ideas": [{{"title": "...", "angle": "one line", "hooks": {{"A": {{"line": "...", "why": "..."}},
"B": {{...}}, "C": {{...}}}}, "best_hook": "A", "story": ["...", "...", "...", "..."], "key_refs": ["v1#2"],
"on_screen": "2 sentences: what these clips really show", "cover": ["...", "...", "..."],
"thumbnail_prompt": "...", "viral": 7, "why_viral": "..."}}], "why_not": ""}}"""


def is_famous(cfg: dict, channel: str) -> bool:
    """Would our Hindi gaming viewers recognise this name in a title? (news: famous_creators)"""
    c = re.sub(r"[^a-z0-9]", "", (channel or "").lower())
    return any(c.startswith(re.sub(r"[^a-z0-9]", "", str(n).lower())) for n in cfg.get("news", {}).get("famous_creators") or [] if c)


def _who_rules(cfg: dict, channel: str, game: str) -> dict:
    """23 Dec: our Shorts titled with small creators' names (GTD, Firegamer, Windah, Deadshot) got 100-260 views; "A GTA 6 Player ..."
    did no better (36, 71, 418 views, 24-26 Dec). Without a known name the THING leads."""
    lab = GAMES[game]["label"]
    if is_famous(cfg, channel):
        return {"title_shape": GAMES[game]["title"], "who": "Our viewers KNOW this creator: put the name first.",
                "hook_c": "creator + surprise (the name + the unexpected thing)"}
    return {"title_shape": f'lead with the thing itself, never "A {lab} Player ...": '
                           f'"{lab}\'s <thing> ...", "You Can <do X> in {lab}. <Catch>."',
            "who": f"Our viewers do NOT know \"{channel}\": keep that name out of the title, the hooks and the cover "
                   "(it is credited in the description).",
            "hook_c": "the strangest detail first (no creator name)"}


def _learn(cfg: dict) -> str:
    """Our winners/flops + the benchmark's best titles + the outlier Shorts (computed once per run)."""
    parts = []
    try:
        from .scout import learning_brief
        parts.append(learning_brief(cfg))
    except Exception as e:  # noqa: BLE001
        warn(f"   learning brief skipped ({str(e)[:60]})")
    try:
        from .outliers import brief
        parts.append(brief(cfg))
    except Exception as e:  # noqa: BLE001
        warn(f"   outlier brief skipped ({str(e)[:60]})")
    return "\n".join(p for p in parts if p)[:6000] or "(no data yet)"


def _candidates(cfg: dict, n: int, wide: bool = False, game: str = "gta", hours: float | None = None) -> tuple[list, list]:
    """(videos to watch, rising topics). The radar ranks what is breaking out NOW; only the last 24 h count (or
    --hours). On a quiet day the window grows to 48 / 72 h, and the log says so."""
    from . import radar as R
    from .scout import recent_footage
    g, nc = GAMES[game], cfg.get("news", {})
    used = recent_footage(float(nc.get("footage_reuse_days", 10)))
    game_only = {h.lower() for h in nc.get("game_only_stars") or []}
    first = float(hours or nc.get("fresh_hours", 24))
    windows = [first] if hours else sorted({first, 48.0, float(nc.get(f"{game}_max_hours", 72))} - {
        h for h in (48.0,) if h < first})
    r = R.scan(cfg, game, max(windows), wide)
    out: list[dict] = []
    for w in windows:
        out, seen = [], set()
        for x in r["videos"]:                  # best radar score first, one video per channel
            ch = str(x.get("channel_id") or x.get("handle") or x.get("channel")).lower()
            if x["hours"] > w or R._vid(x["url"]) in used or ch in seen:
                continue
            seen.add(ch)
            out.append(x)
        if len(out) >= min(n, 4):
            break
        if w != windows[-1]:
            log(f"   only {len(out)} usable {g['label']} video(s) in the last {w:.0f}h - looking further back")
    for x in out[:n]:
        x["_game"] = game
        x["star"] = bool(x.get("star")) and str(x.get("handle", "")).lower() not in game_only
        log(f"   watch [{x['radar']:.0f}/100] {x.get('channel', '')}: {x['title'][:50]}  ({x['tag']})")
    return out[:n], r["topics"]


_AT = re.compile(r"^(\S+?)@(\d[\d:.]*-\d[\d:.]*(?:,\d[\d:.]*-\d[\d:.]*)*)$")


def parse_clip(arg: str) -> tuple[str, list[list[float]]]:
    """"https://...@9:00-9:10,1:02:05-1:02:30" -> (link, [[540, 550], [3725, 3750]]). Without @ the link alone."""
    def sec(t: str) -> float:
        n = 0.0
        for part in t.split(":"):
            n = n * 60 + float(part)
        return n
    arg = arg.strip()
    m = _AT.match(arg)
    if not m:
        if re.search(r"@[\d:.,-]*$", arg):
            raise SystemExit(f"These minutes are not readable: {arg}\n  Write them like this: \"<link>@9:00-9:10\"")
        return arg, []
    out = []
    for w in m.group(2).split(","):
        try:
            a, b = (sec(t) for t in w.split("-"))
        except ValueError:
            raise SystemExit(f"These minutes are not readable: {w}  (write 9:00-9:10)") from None
        if not a < b or b - a > 180:
            raise SystemExit(f"{w}: the end must come after the start, and one piece may be at most 3 minutes long")
        while b - a > 50:                                   # one look of the AI covers about 45 s
            out.append([a, a + 45])
            a += 45
        out.append([a, b])
    return m.group(1), out


def _from_url(url: str, game: str) -> dict:
    """Ideas from ONE video the user (or the radar) names."""
    import time

    from ..discover import _ydl
    from ..kick import is_kick, read_info
    if is_kick(url):
        i = read_info(url)
    else:
        with _ydl({"noplaylist": True}) as y:
            i = y.extract_info(url, download=False) or {}
    if not i.get("id"):
        raise SystemExit(f"YouTube did not give this video: {url}  (check the link and cookies.txt)")
    ts = i.get("timestamp") or i.get("release_timestamp")
    h = max(0.3, (time.time() - ts) / 3600) if ts else 24.0
    v = int(i.get("view_count") or 0)
    return {"title": i.get("title") or "", "channel": i.get("channel") or "", "handle": i.get("uploader_id") or "",
            "channel_id": i.get("channel_id") or "", "url": (f"https://www.youtube.com/watch?v={i['id']}" if "youtu" in url
                                                      else i.get("webpage_url") or url), "views": v,
            "hours": h, "hours_exact": bool(ts), "group": "gaming", "_game": game, "radar": 50.0,
            "speed": v / max(1.0, h), "tag": f"{h:.0f}h old | {v / max(1.0, h) / 1000:.1f}K views/h"}


def loud_peaks(path, k: int = 3, gap: float = 90.0) -> list[tuple[float, float]]:
    """The k seconds where the sound jumps most above its surroundings (shouting, crash, crowd) as (t, jump in dB).
    Works on a video of any age: no replay graph, no captions needed."""
    import subprocess

    import numpy as np
    sr, lv, rest = 4000, [], b""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    try:
        while True:
            buf = p.stdout.read(sr * 2 * 60)
            if not buf:
                break
            buf = rest + buf
            n = len(buf) // (sr * 2)
            rest = buf[n * sr * 2:]
            if n:
                a = np.frombuffer(buf[: n * sr * 2], dtype="<i2").astype(np.float32).reshape(n, sr)
                lv.append(np.sqrt((a ** 2).mean(axis=1)) + 1.0)
    finally:
        p.stdout.close()
        p.wait()
    if not lv:
        return []
    db = 20 * np.log10(np.concatenate(lv))
    if len(db) < 60:
        return []
    sm = np.convolve(db, np.ones(4) / 4, "same")                 # a burst of ~4 s, not one click
    w = min(len(db) // 2 * 2 + 1, 241)                           # its surroundings: +-2 minutes
    pad = np.pad(sm, w // 2, mode="edge")
    base = np.convolve(pad, np.ones(w) / w, "valid")
    jump = (sm - base)[: len(sm)]
    lo, hi = int(len(db) * 0.03), int(len(db) * 0.97)            # not the intro / outro music
    out: list[tuple[float, float]] = []
    for t in np.argsort(-jump):
        if len(out) >= k or jump[t] < 3:
            break
        if lo <= t <= hi and all(abs(t - o[0]) >= gap for o in out):
            out.append((float(t), round(float(jump[t]), 1)))
    return out


def _loud_windows(x: dict, media: Path, k: int) -> list[list[float]]:
    """Download only the smallest audio track (a few MB) and return windows around its loudest moments."""
    from ..discover import cookie_opts
    from ..utils import ydl_download
    vid = x["url"].split("v=")[-1][:11]
    media.mkdir(parents=True, exist_ok=True)
    have = [f for f in media.glob(f"{vid}_audio.*") if f.suffix != ".part"]
    if not have:
        ydl_download(x["url"], {"quiet": True, "no_warnings": True, "noplaylist": True, "format": "wa/w",
                                "outtmpl": str(media / f"{vid}_audio.%(ext)s"), **cookie_opts()}, 150, "audio download")
        have = [f for f in media.glob(f"{vid}_audio.*") if f.suffix != ".part"]
    peaks = loud_peaks(have[0], k) if have else []
    if peaks:
        log("   loudest moments of " + x["title"][:35] + ": "
            + ", ".join(f"{int(t) // 60}:{int(t) % 60:02d} (+{d:.0f} dB)" for t, d in peaks))
    return [[max(0.0, t - 22), t + 16] for t, _ in peaks]        # what led to it + the reaction


def _moments(x: dict, cfg: dict, media: Path) -> list[dict]:
    """The most hyped parts: 'most replayed' spots + the most exciting minutes in the captions + the loudest
    moments (a video a few hours old often has no replay graph and no captions yet) - never overlapping."""
    from .. import llm
    from .scout import VideoBlocked, locate_story, mine_video
    k = int(cfg.get("news", {}).get("gta_moments_per_video", 4))
    ev = bool(x.get("event"))                 # tournament broadcast: ads / caster desk / countdown are junk
    moms = mine_video(cfg, x, media, max(1, k - 2), event=ev)        # replay graph (empty for a very fresh video)

    def add(win):
        nonlocal moms
        new = []
        for a, b in win:
            if all(b < m["start"] - 5 or a > m["end"] + 5 for m in moms) and all(b < c - 5 or a > d + 5 for c, d in new):
                new.append([a, b])
        new = new[: k - len(moms)]
        if new:
            moms += mine_video(cfg, x, media, len(new), windows=new, event=ev)
    if len(moms) < k:
        try:
            r = locate_story(cfg, x["url"], x["title"], GAMES[x.get("_game", "gta")]["generic"])
            add([[m["start"], m["end"]] for m in r.get("moments") or []])
        except (VideoBlocked, llm.CreditsExhausted):
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   captions skipped ({str(e)[:60]})")
    if len(moms) < k:
        try:
            add(_loud_windows(x, media, k - len(moms) + 1))
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   loudness check skipped ({str(e)[:60]})")
    if not moms:
        moms = mine_video(cfg, x, media, 3, sample_if_no_heatmap=True, event=ev)
    return moms


def _one(x: dict, cfg: dict, media: Path, learn: str, topics: list | None = None) -> list[dict]:
    """Most hyped moments of one video -> scenes -> up to 2 ideas written from them."""
    from .. import llm
    from .make import _merge_same_video
    from .scout import VideoBlocked
    from .writer import scene_catalog
    who = f"{x.get('channel', '')}: {x['title'][:50]}"
    try:
        moms = _moments(x, cfg, media)
    except VideoBlocked as e:
        log(f"   skip {who} (blocked: {str(e)[:60]})")
        return []
    except Exception as e:  # noqa: BLE001
        log(f"   skip {who} ({str(e)[:80]})")
        return []
    if not moms:
        log(f"   skip {who} (no clip could be made)")
        return []
    items = _merge_same_video([{"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"],
                                "duration": m["duration"], "scenes": m["scenes"], "prescanned": True,
                                "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]}
                               for m in moms])
    said = "\n".join(m.get("said") or "" for m in moms)[:2400]
    try:
        g = GAMES[x.get("_game", "gta")]
        r, _ = llm.ask_json(cfg, IDEA.format(lens=g["lens"], cover_eg=g["cover_eg"],
                                             **_who_rules(cfg, x.get("channel", ""), x.get("_game", "gta")),
                                             game=g["label"], channel=x.get("channel", ""), title=x["title"],
                                             views=int(x.get("views") or 0), hours=float(x.get("hours") or 0),
                                             cat=scene_catalog(items, 30, 0.0)[:12000], said=said or "(none)",
                                             learn=learn, momentum=x.get("tag") or "unknown",
                                             rising=topics_text(topics or [])),
                            task="write", key="ideas", max_tokens=5000, step="idea from footage")
    except Exception as e:  # noqa: BLE001
        if isinstance(e, llm.CreditsExhausted):
            raise
        log(f"   skip {who} (idea call failed: {str(e)[:60]})")
        return []
    ideas = [i for i in (r.get("ideas") or []) if isinstance(i, dict) and i.get("title")
             and len([b for b in i.get("story") or [] if b]) >= 3][:2]
    if not ideas:
        log(f"   skip {who} (no story on screen: {str(r.get('why_not') or '')[:80]})")
        return []
    src = {"title": x["title"], "channel": x.get("channel", ""), "url": x["url"], "views": x.get("views"),
           "hours": x.get("hours")}
    out = []
    for i in ideas:
        t = make_topic(i, items, moms, said, [src], x.get("_game", "gta"), float(x.get("radar") or 0), x.get("tag", ""),
                       famous=is_famous(cfg, x.get("channel", "")))
        t["why_now"] = f"{int(x.get('views') or 0):,} views, uploaded {float(x.get('hours') or 0):.0f}h ago"
        t["scorecard"]["india"] = 9 if x.get("star") else 6
        log(f"   OK   {t['title'][:70]}  (viral {t['scorecard']['story']}/10)  <- {who}")
        out.append(t)
    return out


CHOSEN = """

THE EDITOR CHOSE THESE CLIPS, and this overrides what is said above about one video: the scenes come from {n} videos, v1 to v{n}, in the
order of the story:
{vids}
Write exactly ONE idea that tells them as one story, in this order, with every video in it (key_refs from each of them).
WHAT HAPPENS IN THEM, from the editor, who has watched them in full size: {story}
The scene list was made from small pictures: it often cannot read the kill feed, says "a player" and misses who that is. So take names,
teams, day, weapon and result from the editor, and build the story on that. Only where a scene clearly shows something else, leave
that point out and name it in "missing". Add nothing that neither the editor nor the scenes nor the words said give you. The
transcripts are machine-made and garble names; the editor's spelling is right. on_screen: say it with these names.
Real people: neutral, no side taken, no insult of our own. A remark is quoted as it was said, with who said it and where; if he said he
did not know who it was, that belongs in the story. A joke stays a joke. Never "exposed", "destroyed him", "beef", "war".
The title names the people the story is about (2 at most), not the uploader of the clips.
Add to the idea: "names": ["the people the story is about, most important first"], "missing": "" or what is not supported."""


def _captions_at(url: str, windows: list) -> str:
    """What YouTube's captions say in these seconds (better with names than our own small listening model)."""
    if "youtu" not in url:
        return ""
    try:
        from .watch import read_video
        r = read_video(url, 400000)
    except Exception:  # noqa: BLE001
        return ""
    out = []
    for ln in (r or {}).get("tx", "").splitlines():
        m = re.match(r"\[(\d+):(\d+)\] (.*)", ln)
        if m:
            t = int(m.group(1)) * 60 + int(m.group(2))
            if any(a - 14 <= t <= b for a, b in windows):
                out.append(m.group(3))
    return " ".join(out)[:900]


def _chosen(cfg: dict, clips: list[tuple[str, list]], game: str, story: str, media: Path, learn: str) -> list[dict]:
    """ONE Short from exactly these minutes of these videos (YouTube or Kick), in this order."""
    from .. import llm
    from .make import _merge_same_video
    from .scout import mine_video
    from .writer import scene_catalog
    items, moms, srcs, saids, lost = [], [], [], [], []
    for link, win in clips:
        try:
            x = dict(_from_url(link, game), _note=story)
            got = mine_video(cfg, x, media, len(win), windows=win) if win else _moments(x, cfg, media)
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"   {link}: {str(e)[:140]}")
            got = []
        if not got:
            lost.append(link)
            continue
        cap = _captions_at(x["url"], win) if win else ""
        moms += got
        srcs.append(x)
        saids.append((cap + " | " if cap else "") + " ".join(m.get("said") or "" for m in got)[:900])
        items += [{"id": m["id"], "url": m["url"], "title": m["title"], "channel": m["creator"], "duration": m["duration"],
                   "scenes": m["scenes"], "prescanned": True,
                   "lowres_sections": [{"start": m["start"], "end": m["end"], "file": m.get("clip", "")}]} for m in got]
        log(f"   {x['channel']}: {x['title'][:50]} - {len(got)} piece(s) watched")
    if lost:                                                # a story with a hole in it is worse than no story
        raise SystemExit("No idea made, because these clips could not be loaded:\n  " + "\n  ".join(lost))
    items = _merge_same_video(items)
    by = {it["id"]: k for k, it in enumerate(items, 1)}
    order = list(dict.fromkeys(m["id"] for m in moms))
    g, titles = GAMES[game], " + ".join(x["title"][:60] for x in srcs)
    vids = "\n".join(f"  v{by[i]}: {next(it for it in items if it['id'] == i)['channel']} - "
                     f"{next(it for it in items if it['id'] == i)['title'][:80]}" for i in order)
    said = "\n".join(f"v{by[m]}: {s}" for m, s in zip([next(z["id"] for z in moms if z["url"] == x["url"]) for x in srcs], saids))
    rules = {"title_shape": f'"<Name> <did a specific thing>. <Short twist>." about {g["label"]};', "who": "Our viewers know these players.",
             "hook_c": "name + surprise"}
    p = IDEA.format(lens=g["lens"], cover_eg=g["cover_eg"], **rules, game=g["label"], channel="several videos", title=titles,
                    views=sum(int(x.get("views") or 0) for x in srcs), hours=min(float(x.get("hours") or 0) for x in srcs),
                    cat=scene_catalog(items, 40, 0.0)[:14000], said=said or "(none)", learn=learn, momentum="chosen by the editor",
                    rising=topics_text([])) + CHOSEN.format(n=len(items), vids=vids, story=story or "(nothing given)")
    r, _ = llm.ask_json(cfg, p, task="write", key="ideas", max_tokens=5000, step="idea from footage")
    ideas = [i for i in (r.get("ideas") or []) if isinstance(i, dict) and i.get("title")
             and len([b for b in i.get("story") or [] if b]) >= 3][:1]
    if not ideas:
        log(f"   no story in these clips: {str(r.get('why_not') or '')[:200]}")
        return []
    i = ideas[0]
    names = [str(n) for n in i.get("names") or [] if n][:4] or [srcs[0]["channel"]]
    t = make_topic(i, items, moms, said, [{k: x.get(k) for k in ("title", "channel", "url", "views", "hours")} for x in srcs], game,
                   50.0, "chosen by you", famous=True)
    t.update({"creator": names[0], "names": names + [g["label"]], "why_now": f"{len(srcs)} video(s) you chose"})
    f = t["_facts"]
    f["people"] = names
    f["sources"] = [{"title": f"{x['channel']}: {x['title']}", "url": x["url"]} for x in srcs]
    f["confirmed"] = ["On screen in the clips: " + str(i.get("on_screen") or "")] + (
        ["Seen in the clips by the editor: " + story] if story else []) + [f"Said in the clips (machine transcript) {s}"
                                                                                  for s in said.splitlines() if len(s) > 8]
    unused = [f"v{k}" for k in by.values() if not any(str(z).startswith(f"v{k}#") for z in t["key_refs"])]
    if unused:
        warn("   not in the story: " + ", ".join(unused))
    if i.get("missing"):
        warn("   left out, the clips do not carry it: " + str(i["missing"])[:300])
    return [t]


def make_topic(i: dict, items: list[dict], moms: list[dict], said: str, srcs: list[dict], game: str, radar: float,
               momentum: str, famous: bool) -> dict:
    """One idea (Claude's JSON) + its scanned clips -> the topic dict that `pick` turns into a Short."""
    x, label = srcs[0], GAMES[game]["label"]
    refs = [str(z) for z in i.get("key_refs") or []]
    at = min(float(s["start"]) for it in items[:1] for s in it["lowres_sections"])
    hooks = i.get("hooks") if isinstance(i.get("hooks"), dict) else {}
    best = str(i.get("best_hook") or "A").upper()[:1]
    hook = str((hooks.get(best) or {}).get("line") or next((h.get("line") for h in hooks.values()
                                                             if isinstance(h, dict) and h.get("line")), ""))
    vir = int(i.get("viral") or 6)
    on = str(i.get("on_screen") or "")
    who = f"{x['channel']}: {x['title'][:50]}"
    return {"title": str(i["title"]), "hook": hook, "hooks": hooks, "best_hook": best,
            "angle": str(i.get("angle") or ""), "story": [str(b) for b in i["story"]][:5], "format": "story",
            "subject": "creator", "category": "gaming", "creator": x["channel"], "creator_famous": famous,
            "names": [x["channel"], label], "game": game, "footage_queries": [x["title"]],
            "footage_urls": [v["url"] for v in srcs], "source_videos": srcs, "key_refs": refs,
            "cover_lines": [str(c) for c in i.get("cover") or []][:3],
            "thumbnail_prompt": str(i.get("thumbnail_prompt") or ""), "why_viral": str(i.get("why_viral") or ""),
            "scorecard": {"format": 9, "fresh": 9, "story": vir, "india": 6, "visual": 8, "total": 50 + vir},
            "footage_first": True,
            # what to make first: a great moment AND a video that is breaking out right now
            "rank": round(6 * vir + 0.4 * radar, 1), "momentum": momentum, "radar": radar,
            "moment": dict(moms[0], said=said), "_footage": items,
            "_footage_check": {"shows_story": True, "key_moment_visible": True, "key_refs": refs, "ref_scheme": "stable",
                               "story_from_footage": on},
            "_facts": {"summary": on, "confirmed": [f"On screen in {x['channel']}'s video \"{x['title']}\": " + on],
                       "claimed": [], "timeline": [], "numbers": [], "people": [x["channel"]], "open_questions": [],
                       "said": said, "in_video": on, "gate_ok": True,
                       "sources": [{"title": f"{x['channel']}: {x['title']}", "url": x["url"]}],
                       "note": "footage first: the story is what the clips show - no web research"},
            "verified": {"status": "scanned", "video": who[:70], "at": f"{int(at) // 60}:{int(at) % 60:02d}"}}


def gta_options(cfg: dict, videos: int = 8, wide: bool = False, games: list[str] | None = None,
                hours: float | None = None, url: str | list[str] | None = None, story: str = "") -> Path:
    """games: ["gta"] (default), ["bgmi"] or both - `videos` videos are watched PER game: the ones breaking out in
    the last 24 h (or `hours`). url = make ideas from this one video; several, or with minutes ("<link>@9:00-9:10") = one
    Short from exactly those pieces, `story` = what it should tell."""
    from .. import llm
    games = [g for g in (games or ["gta"]) if g in GAMES] or ["gta"]
    labels = " + ".join(GAMES[g]["label"] for g in games)
    clips = [parse_clip(u) for u in ([url] if isinstance(url, str) else url or [])]
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    batch = ensure_dir(Path(cfg["output_dir"]) / f"{stamp}_options")
    if len(clips) > 1 or story or any(w for _u, w in clips):
        if not clips:
            raise SystemExit("--story needs the clips too: --url \"<link>@9:00-9:10\" \"<link>@28:35-29:20\"")
        log(f"One Short from the {len(clips)} video(s) you chose ({llm.brain_name(cfg)})")
        opts = _chosen(cfg, clips, games[0], story, Path(cfg["work_dir"]) / "moments", _learn(cfg))
        return save_options(cfg, batch, opts, games[0], labels)
    log(f"Footage first: the {labels} videos breaking out now -> their most hyped moments -> Shorts ideas "
        f"({llm.brain_name(cfg)})")
    topics: dict = {}
    if clips:
        cands = [_from_url(clips[0][0], games[0])]
    else:
        cands = []
        for g in games:
            c, topics[g] = _candidates(cfg, videos, wide, g, hours)
            cands += c
    if not cands:
        warn(f"No fresh {labels} upload found. Try again with --wide, or later.")
        return batch
    learn = _learn(cfg)
    media = Path(cfg["work_dir"]) / "moments"
    with ThreadPoolExecutor(max_workers=2) as ex:
        found = [t for lst in ex.map(lambda x: _one(x, cfg, media, learn, topics.get(x["_game"])), cands) for t in lst]
    return save_options(cfg, batch, sorted(found, key=lambda t: -t["rank"]), "+".join(games), labels)


def save_options(cfg: dict, batch: Path, opts: list[dict], focus: str, labels: str) -> Path:
    """Save the list for `pick` and print it."""
    from .make import OPTIONS_FILE, _finish_batch
    stamp = batch.name[:13]
    write_json(batch / OPTIONS_FILE, {"made": stamp, "focus": focus, "options": opts, "headlines": []})
    write_json(ensure_dir(Path(cfg["work_dir"]) / "memory") / "last_options.json", {"dir": str(batch)})
    lines = [f"\n{len(opts)} {labels} Short idea(s) - each written from clips already downloaded and watched:"]
    for i, t in enumerate(opts, 1):
        v = t["verified"]
        lines += [f"\n{i:>2}. [{GAMES[t['game']]['label'] if t.get('game', 'gta') in GAMES else str(t.get('kind') or 'story').upper()}] {t['title']}   [viral {t['scorecard']['story']}/10: {t.get('why_viral', '')[:70]}]",
                  (f"    CLIPS: {len(t['_footage'])} video(s) by {v['video']}  |  {len(t['_facts']['confirmed']) - 1} "
                   f"checked facts  |  {t['why_now']}" if t.get("secret") else
                   f"    NOW: {t.get('momentum') or '-'}\n    from {v['video']} @ {v['at']}  ({t['why_now']})"),
                  f"    ON SCREEN: {t['_footage_check']['story_from_footage'][:220]}",
                  "    story: " + " -> ".join(str(b)[:45] for b in t["story"][:4])]
        for k in ("A", "B", "C"):
            h = (t.get("hooks") or {}).get(k) or {}
            if h.get("line"):
                lines.append(f"    hook {k}{' *' if k == t.get('best_hook') else '  '} {h['line']}  ({h.get('why', '')})")
        if t.get("cover_lines"):
            lines.append("    cover: " + " | ".join(t["cover_lines"]))
    lines.append("\n* = recommended hook.  Make one:   python -m dub_agent pick 1     another hook:   "
                 "python -m dub_agent pick 1:B")
    txt = "\n".join(lines)
    (batch / "OPTIONS.txt").write_text(txt, encoding="utf-8")
    print(txt)
    _finish_batch(batch, [], videos=False)
    return batch
