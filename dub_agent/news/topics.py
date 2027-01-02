"""Hot-topic finder: what is the internet talking about RIGHT NOW in gaming + entertainment (India + global).

Sources (all free, no keys): publisher RSS feeds, Google News RSS searches, Reddit 'hot', and the YouTube trend radar.
Gemini then picks today's long-video topic and Shorts topics, with channel-style angles.
"""
from __future__ import annotations

import calendar
import email.utils
import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import requests

from ..utils import log, warn

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0 Safari/537.36"}

DEFAULT_FEEDS = {
    "gaming_global": ["https://feeds.ign.com/ign/all", "https://www.gamespot.com/feeds/mashup/",
                      "https://www.pcgamer.com/rss/", "https://www.dexerto.com/feed/",
                      "https://www.eurogamer.net/feed", "https://kotaku.com/rss"],
    "gaming_india": ["https://www.talkesport.com/feed/", "https://sportsdigest.in/feed/",
                     "https://www.insidesport.in/feed/", "https://afkgaming.com/rss",
                     "https://www.sportskeeda.com/feed/esports", "https://www.revsportz.in/feed/"],
    "esports_global": ["https://esportsinsider.com/feed", "https://www.dotesports.com/feed",
                       "https://www.hltv.org/rss/news", "https://www.vlr.gg/rss"],
    "entertainment_global": ["https://variety.com/feed/", "https://www.hollywoodreporter.com/feed/",
                             "https://deadline.com/feed/"],
    "entertainment_india": ["https://www.koimoi.com/feed/", "https://www.bollywoodhungama.com/rss/news.xml",
                            "https://www.filmibeat.com/rss/feeds/bollywood-fb.xml"],
}
DEFAULT_GNEWS = [
    # Indian esports + mobile gaming
    "BGMI tournament", "BGIS BGMS BMPS BGMI esports", "PUBG Mobile PMGC PMWC", "S8UL GodLike Soul Team XSpark esports",
    "Indian esports team wins", "Free Fire India esports", "Valorant India team", "Krafton India update",
    # global esports + games
    "esports world cup", "Valorant Champions Tour", "CS2 major", "League of Legends Worlds", "new game trailer",
    "game release date announced", "GTA 6", "PlayStation Xbox Nintendo news", "Indian gaming YouTuber streamer",
    "IShowSpeed Kai Cenat stream",
    # entertainment
    "Bigg Boss latest episode", "Roadies", "Splitsvilla", "Khatron Ke Khiladi", "Shark Tank India",
    "Indian Idol", "reality show contestant viral",
    "Bollywood box office", "upcoming Bollywood movie trailer", "Netflix Prime Video India release",
    "Hollywood trailer", "South Indian movie box office", "celebrity viral video India"]
DEFAULT_REDDIT = ["gaming", "Games", "IndianGaming", "BGMI", "PUBGMobile", "esports", "ValorantCompetitive",
                  "LivestreamFail", "GTA6", "bollywood", "BollyBlindsNGossip", "BiggBoss", "movies", "television"]

# Channels whose newest videos/streams are checked for hype every run (free: YouTube RSS, no AI).
# Edit in config.yaml -> news: watch_channels.  Handles checked on YouTube, Dec 2026.
DEFAULT_WATCH = {
    "gaming": ["@TechnoGamerzOfficial", "@TotalGaming093", "@Mythpat", "@liveinsaan", "@GamerFleet", "@BeastBoyShub",
               "@thecasetoopapa", "@triggeredinsaan", "@TheRawKneeGames", "@DesiGamers_", "@theRachitroo",
               "@FukraInsaan", "@AntaryamiGaming", "@ChapatiHindustaniGamer", "@shreemanlegendliveofficial",
               "@Jokerkihavelii", "@RONGAMING72", "@CarryisLive", "@officialscoutop", "@MortaLyt", "@JONATHANGAMINGYT",
               "@PAYALGAMING", "@GyanGaming", "@DynamoGaming", "@SnaxGaming", "@8bitthug",
               "@S8ULGG", "@GodLikeEsportss", "@KRAFTONINDIAESPORTS", "@PUBGMOBILEEsports", "@PUBGEsports",
               "@goblinbgmi", "@clutchgod960", "@SPowerGaming", "@NODWINGaming",
               # GTA VI's most-watched creators worldwide (Streams Charts, launch window) - big moments + footage
               "@IShowSpeed", "@TypicalGamer", "@KaiCenatLive", "@WindahBasudara", "@LOUDCoringa", "@DjMaRiiO",
               "@IlloJuan_",
               # biggest dedicated GTA channels: secrets, stunts, walkthroughs, patch breakdowns
               "@NoughtPointFourLIVE", "@SpeirsTheAmazingHD", "@GTASeriesVideos", "@OneSpotGaming", "@DarkViperAU", "@TGG_",
               "@Shirrako", "@BenGun", "@Dimucc",
               # BGMI: official channels, creators, teams, watch-party streamers
               "@BattlegroundsMobile_IN", "@S8ULSID", "@soulregaltos9810", "@8bitGoldygg", "@NEYOOGAMINGYT", "@RevenantEsports",
               "@Orangutan_TV", "@TeamXSparkBGMI", "@Hastarlive"],
    "entertainment": ["@jiohotstarreality", "@colorstv", "@MTVIndiaa", "@SharkTankIndia"],
}


GTA_RE = re.compile(r"\bgta\b|gta ?(6|vi|v|5)\b|grand theft|vice city|leonida|los santos", re.I)
GAME_RE = re.compile(GTA_RE.pattern + r"|minecraft|fortnite|bgmi|pubg|free ?fire|valorant|call of duty|\bcod\b|"
                     r"warzone|roblox|fifa|ea fc|elden ring|red dead|rdr ?2|gameplay|walkthrough|speedrun|"
                     r"part \d+|ending|boss|mission|\bmods?\b|cheats?\b|glitch", re.I)


def is_gta_title(t: str) -> bool:
    return bool(GTA_RE.search(t or ""))


def is_game_title(t: str) -> bool:
    """An upload / stream of a GAME (not an IRL vlog, just-chatting, reaction or travel stream)."""
    return bool(GAME_RE.search(t or ""))


def _ts(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return email.utils.parsedate_to_datetime(text).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        return calendar.timegm(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def parse_feed(xml_bytes: bytes, source: str, group: str) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return out
    strip = lambda t: re.sub(r"<[^>]+>", " ", t or "").strip()  # noqa: E731
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        def get(*names):
            for name in names:
                for c in it:
                    if c.tag.split("}")[-1] == name:
                        return c
            return None
        t_el = get("title")
        title = (t_el.text if t_el is not None else "") or ""
        link_el = get("link")
        link = (link_el.text or link_el.get("href") or "") if link_el is not None else ""
        date_el = get("pubDate", "published", "updated")
        desc_el = get("description", "summary")
        src_el = get("source")
        out.append({"title": strip(title), "url": link.strip(), "published": _ts(date_el.text if date_el is not None else None),
                    "summary": strip(desc_el.text if desc_el is not None else "")[:300],
                    "source": (src_el.text if src_el is not None and src_el.text else source), "group": group})
    return out


def _get(url: str) -> bytes | None:
    try:
        r = requests.get(url, headers=UA, timeout=15)
        return r.content if r.ok else None
    except Exception:  # noqa: BLE001
        return None


def _feed(job):
    url, group = job
    data = _get(url)
    return parse_feed(data, urllib.parse.urlparse(url).netloc.replace("www.", ""), group) if data else []


def _gnews(q: str, days: int = 2) -> list[dict]:
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{days}d") + "&hl=en-IN&gl=IN&ceid=IN:en")
    data = _get(url)
    return parse_feed(data, "Google News", f"gnews:{q}") if data else []


def _reddit(sub: str) -> list[dict]:
    try:
        r = requests.get(f"https://www.reddit.com/r/{sub}/hot.json?limit=25",
                         headers={"User-Agent": "story-agent/1.0 (research)"}, timeout=15)
        if not r.ok:
            return []
        items = r.json().get("data", {}).get("children", [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for c in items:
        d = c.get("data", {})
        if d.get("stickied"):
            continue
        out.append({"title": d.get("title", ""), "url": "https://www.reddit.com" + d.get("permalink", ""),
                    "published": d.get("created_utc"), "summary": (d.get("selftext") or "")[:200],
                    "source": f"r/{sub}", "group": f"reddit:{sub}", "score": d.get("score", 0),
                    "comments": d.get("num_comments", 0)})
    return out


def gather_headlines(cfg: dict) -> list[dict]:
    n = cfg.get("news", {})
    feeds = n.get("feeds") or DEFAULT_FEEDS
    jobs = [(u, g) for g, urls in feeds.items() for u in urls]
    max_age = float(n.get("headline_max_age_hours", 48)) * 3600
    log(f"Hot-topic finder: {len(jobs)} news feeds, {len(n.get('google_news') or DEFAULT_GNEWS)} Google News searches, "
        f"{len(n.get('reddit') or DEFAULT_REDDIT)} subreddits...")
    with ThreadPoolExecutor(max_workers=10) as ex:
        res = list(ex.map(_feed, jobs))
        res += list(ex.map(_gnews, n.get("google_news") or DEFAULT_GNEWS))
        res += list(ex.map(_reddit, n.get("reddit") or DEFAULT_REDDIT))
    now = time.time()
    seen, items = set(), []
    for lst in res:
        for it in lst:
            key = re.sub(r"\W+", " ", it["title"].lower()).strip()[:80]
            if not key or key in seen:
                continue
            if it.get("published") and now - it["published"] > max_age:
                continue
            seen.add(key)
            items.append(it)
    ok_sources = sum(1 for r in res if r)
    log(f"   {len(items)} fresh headlines from {ok_sources} sources")
    if not items:
        warn("No headlines could be fetched (no internet, or all feeds blocked).")
    return items


# ------------------------------------------------------------------ hype scan (free)

def scan_hype(cfg: dict, focus: str = "auto", keep_all: bool = False) -> list[dict]:
    """Newest uploads + streams of the watch channels, ranked by views per hour (what is blowing up right now)."""
    from ..discover import _channel_id, _rss
    w = cfg.get("news", {}).get("watch_channels") or DEFAULT_WATCH
    groups = ["gaming"] if focus == "gaming" else ["entertainment"] if focus == "entertainment" else list(w)
    handles = [(g, h) for g in groups for h in (w.get(g) or [])]
    from .scout import learned_handles
    known = set(h for _, h in handles)
    learned = [(g, c) for g, c in learned_handles(cfg, focus) if c not in known]
    handles += learned
    if not handles:
        return []
    log(f"Hype scan: newest videos/streams of {len(handles)} channels "
        f"({len(handles) - len(learned)} watch list + {len(learned)} found by the scout)...")

    def one(gh):
        g, h = gh
        try:
            cid = h if re.fullmatch(r"UC[0-9A-Za-z_-]{22}", h) else _channel_id({"handle": h})
            feed = _rss(cid) if cid else None
        except Exception:  # noqa: BLE001
            feed = None
        if feed is None:
            missing.append(h)
        out = []
        for e in feed or []:
            if not e.get("timestamp"):
                continue
            hours = max(1.0, (time.time() - e["timestamp"]) / 3600)
            if hours > 96:
                continue
            # the channel name is what ties a creator story to the creator's OWN upload (it was missing before
            # v16, so GamerFleet / Techno Gamerz stories never got their source video and failed at pick)
            out.append({"title": e["title"], "source": f"YouTube {h}", "group": g, "url": f"https://www.youtube.com/watch?v={e['id']}",
                        "channel": e.get("channel") or h.lstrip("@"), "handle": h,
                        "views": e.get("views", 0), "hours": hours, "hours_exact": True, "is_short": e.get("is_short"),
                        "hype": e.get("views", 0) / hours ** 0.8, "published": e["timestamp"]})
        return out
    missing: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        items = [x for lst in ex.map(one, handles) for x in lst]
    if missing:
        warn(f"   {len(missing)} channel(s) could not be read (wrong handle? fix in config news: watch_channels): "
             + ", ".join(sorted(missing)[:15]))
    items.sort(key=lambda x: -x["hype"])
    stars = {s.lower() for s in cfg.get("news", {}).get("star_creators") or []}
    game_only = {s.lower() for s in cfg.get("news", {}).get("game_only_stars") or []}
    keep, per = [], {}
    for x in items:                            # each star creator's 2 newest long uploads survive the top-30 cut
        h = str(x.get("handle", "")).lower()
        if h in game_only and not is_game_title(x.get("title", "")):
            continue                           # IShowSpeed / Kai Cenat IRL stream: not a star upload
        if h in stars and not x.get("is_short") and per.get(h, 0) < 2:
            per[h] = per.get(h, 0) + 1
            x["star"] = True
            keep.append(x)
    log(f"   {len(items)} recent uploads; hottest: " + "; ".join(f"{x['title'][:40]} ({x['views'] // 1000}K in {x['hours']:.0f}h)"
                                                          for x in items[:3]))
    if keep_all:
        return items
    top = items[:30]
    return top + [x for x in keep if x not in top]


def trend_digest(cfg: dict, focus: str, subject: str | None, headlines: list[dict], hype: list[dict],
                 events: list[dict] | None = None) -> dict:
    """ONE cheap research pass (Haiku + up to 3 web searches) for the whole run.
    Returns a compact digest the topic picker and every Short reuse - instead of 4 searches per Short."""
    from .. import llm
    if llm.provider(cfg) != "anthropic":
        return {"stories": []}
    a = llm._acfg(cfg)
    n = int(a.get("digest_searches", 1)) + (1 if events else 0)      # one extra search for today's results
    what = (f"the user's subject: \"{subject}\"" if subject else
            {"gaming": "Indian + global gaming, esports (BGMI, PUBG, Free Fire, Valorant, EWC), Indian creators/streamers",
             "entertainment": "Indian entertainment: Bollywood, OTT, reality shows (Bigg Boss, Roadies, Splitsvilla, Shark Tank)",
             }.get(focus, "Indian + global gaming/esports/creators AND Indian entertainment (Bollywood, OTT, reality shows like Bigg Boss/Roadies)"))
    top = "\n".join(f"- {h['title']} ({h['source']})" for h in headlines[:40])
    hot = "\n".join(f"- {x['title']} ({x['source']}, {hype_age(x)})" for x in hype[:15])
    evs = "\n".join(f"- {e['name']} ({'LIVE NOW' if e['live'] else 'finished/played in the last 48 h'})"
                    for e in (events or [])[:5])
    prompt = f"""Today is {time.strftime('%d %B %Y')}. Use up to {n} web searches to find what is HOT in the last 48 hours in
{what}. Prefer results, announcements, controversies, viral moments, milestones - things with a face or a visual.
Headlines we already have (don't search for these again unless one needs a fact check):
{top or '(none)'}
Blowing up on YouTube right now:
{hot or '(none)'}
ESPORTS EVENTS LIVE / JUST PLAYED (use one search for the latest FINAL RESULT of the biggest one - standings at the
END of the last finished day, who won it, the Indian team's final position + points, prize pool, MVP. Search the
official site or Liquipedia first (e.g. "PMGC 2026 grand finals day 1 overall standings liquipedia"); never take a
position from a mid-day or preview article):
{evs or '(none)'}
Return JSON: {{"stories": [{{"headline": "...", "date": "YYYY-MM-DD of THIS development (when it happened)",
"category": "gaming|entertainment", "facts": ["short fact with number/date", "..."],
"claims": ["unconfirmed claim"], "people": ["names"], "sources": [{{"title": "...", "url": "..."}}]}}]}}
Give 10-14 stories, most interesting first, max 4 facts each (short). ONLY developments of the last 7 days - an older
event (a June transfer, last month's result) is not a story today, even if an article about it ranks high; if you
mention old background, put its month in the fact ("left GodLike in June 2026"). Facts must come from what you found; mark
rumours as claims. The YouTube view numbers above are only a sign of interest: do NOT turn them into "facts" or
"records" (no "X views in Y hours", no "broke the record") unless a news outlet you found reports exactly that.
A YouTube search page or an RSS feed address is not a source - give article URLs only."""
    try:
        data, srcs = llm.ask_json(cfg, prompt, task="fast", web=n > 0, max_searches=max(1, n), key="stories",
                                  max_tokens=9000, step="research digest")
        data["stories"] = [st for st in (data.get("stories") or []) if isinstance(st, dict) and st.get("headline")]
        log(f"   research digest: {len(data.get('stories') or [])} stories, {len(srcs)} sources")
        return data
    except Exception as e:  # noqa: BLE001
        warn(f"Research digest failed ({str(e)[:120]}) - picking from headlines only")
        return {"stories": []}


def hype_age(x: dict) -> str:
    """How a hyped video is described to the AI. The age is only printed when it was really measured: search results
    carry no upload time, and the old constant "12h" ended up in videos as a made-up fact."""
    v = int(x.get("views") or 0)
    if x.get("hours_exact", True) and x.get("hours"):
        return f"{v:,} views, uploaded {float(x['hours']):.0f}h ago"
    return f"{v:,} views, uploaded {x.get('age_label') or 'recently'} (exact time NOT known - never quote hours for it)"


# ------------------------------------------------------------------ topic picker

STYLE = """
CHANNEL: Khabar Yaha Waha Ki - Hindi voice-over Shorts about INDIAN GAMING CREATORS and the games they play
(GTA 6 right now, BGMI/PUBG, Free Fire, Minecraft...), plus Indian esports drama. One niche, done better than anyone.

PROVEN BY REAL DATA (Dec 2026):
Benchmark channel (same format, 5.6K subs) - its last 30 Shorts:
  842K "Ajjubhai Made GTA 6 Speak Hindi 🎮"
  743K "Techno Gamerz Got 100 Million GTA 6 Views in 10 Days 🎮"
  130K "GamerFleet Played GTA 6 for 66 Hours Until He Beat It 🎮"
  103K "Techno Gamerz Stole a Car in GTA 6, Then Registered It in His Name 🎮"
   84K "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery 🎮"
   48K "Mythpat Found a Rare Vice City Car in GTA 6. It Didn't Last 🎮"
   46K "GTA 6 Hid the Ninja Turtles in a Sewer 🎮"        37K "GTA 6's New Patch Killed These Glitches. One Money Glitch Still Works 🎮"
   27K "Live Insaan Wanted 6-Star Police in GTA 6. He Got This Far 🎮"
   22K "Kai Cenat Robbed All 8 Big Banks in GTA 6 in One Run. Then He Counted the Cash 🎮"
  Its weakest: 3.8K-9K = game trivia with no creator (album charts, radio ads, award nominations).
UPDATE 17 Dec 2026 (views after 1-2 weeks):
  Benchmark: 186K "Techno Gamerz Stole a Car in GTA 6, Then Registered It in His Name" | 165K "GamerFleet Played GTA 6
  for 66 Hours" | 102K "Techno Gamerz Went for Breakfast in GTA 6. It Was a Robbery" | 38K "GTA 6's New Patch Killed
  These Glitches. One Money Glitch Still Works" | 36K "Live Insaan Wanted 6-Star Police" | 33K "Casetoo Used GTA 6
  Cheats to Blow Up a Line of Fire Trucks" | 27K "A GTA 6 Player Rode Outside a Plane to Reach Los Santos" | 25-27K
  GTA 6 secrets (portal to old Vice City, creepiest room code, secret labs under the sea).
  OURS: 17.6K "Techno Gamerz Explored Vice City in GTA 6, Episode 11" (creator + GTA 6 works even for us) | 3.2K
  "Techno Gamerz Bought His First House" | esports RESULTS (Revenant/GodLike/Soul standings, BGMI finals points):
  0.8-1.5K every time | Bigg Boss / Scout 1.1-2.7K | movies/OTT/trailers 40-1.2K.
  => ~9 of 10 Shorts should be lanes 1-3 below. Esports results and entertainment only when truly huge.
OUR channel so far (27 subs): best 2.7-2.8K = Indian creator moments (Scout in Bigg Boss, Techno Gamerz in GTA 6,
  Sheru bhai, PMGC watch party). WORST 85-570 = Hollywood/OTT trailers (Soldier Boy 336, Simpsons 570),
  foreign streamers with no action (Ninja quit 85, Kai Cenat review 218), patch notes (BGMI 4.7 148), "X views in
  Y hours" trailer stats.

FORMAT SCORE by lane (use it for "format" in the scorecard - it is what the data says):
  creator moment in GTA 6/the game of the moment 9-10 | game secret / glitch / cheat 8 | viral player stunt clip 7 |
  biggest game news with a twist 6 | esports result / standings 3 (only a dramatic Indian-team moment scores 6) |
  reality show / movies / OTT 2.
THE WINNING FORMATS (use these, in this order):
  1) CREATOR MOMENT - an Indian creator did something specific/funny/crazy in a game:
     "<Creator> <did specific thing> in <Game>. <Twist sentence>"  - footage = his own stream/video at that moment.
  2) GAME SECRET - "<Game> Hid <famous thing> in <place>" / "<Game>'s Creepiest Room Needs a Code" - gameplay footage.
  3) PATCH/GLITCH THAT MATTERS - "<Game>'s New Patch Killed X. One Y Still Works".
  4) CREATOR RECORD - marathon hours, record views, money earned, by a BIG Indian creator.
  5) ESPORTS RESULT / DRAMA - a big event (PMGC, PGC, BGIS, BMPS, EWC, VCT, FFWS) result, an Indian team's run,
     the clutch that decided it, the trophy lift, prize money, a rivalry, exit, transfer - with names and numbers.
     The benchmark covered "How GodLike Won BMPS 2026 From Dead Last" and "Jonathan vs GodLike"; when PMGC/PGC finals
     are on, a Short about them on the SAME DAY beats any evergreen topic.
  6) BIG GAME NEWS WITH A TWIST - only the biggest (GTA 6 GOTY, a release date, a ban/unban) told as one surprising
     fact: benchmark "GTA 6 Won Game of the Year. One Award Went to a 1998 Game" (posted ~10 h after the show).
  Gaming creators crossing into reality shows (Scout/streamer in Bigg Boss) count as CREATOR MOMENT.
NEVER (on this channel): Hollywood/Bollywood trailers, OTT/series news, celebrity gossip with no gaming creator,
  patch notes without a visual, view-count stats about trailers, foreign creators doing nothing visual.

TITLES: English, 45-90 characters, the creator's NAME FIRST only when Indian gaming viewers know him (Techno Gamerz, Total Gaming, Mythpat, Scout,
  IShowSpeed, Kai Cenat, MrBeast...); for anyone else lead with the THING ("GTA 6 Has a ...", "This Car in GTA 6 ..."), never "A GTA 6 Player", and leave the name out, a specific concrete action, then a short
  twist sentence ("It Was a Robbery.", "It Didn't Last.", "He Got This Far."). Past tense. Ends with 🎮.
  No Hinglish in titles, no "X lakh views in Y hours" unless the number itself is historic.
LONG VIDEO (8-12 min): the week's biggest Indian creator + game stories as a countdown/roundup, or one deep
  creator/esports controversy timeline ("What's Confirmed, What's Only Claimed").
Neutral and factual on controversies: separate confirmed facts from claims. Never invent facts.
SPEED: the benchmark posts within hours of the event. A story we cover a day late is worth half - FRESH matters.

VIEW COUNTS ARE NOT A STORY:
- "X got N views in H hours" is never the title, the hook, the cover or the angle. Everyone can see a view counter.
  Views only tell US that people care - the video must be about WHAT HAPPENED: who did what, what was revealed,
  who won, who said what, what changed. For a trailer/update: the single most surprising thing IN it.
- Never call something a "record" or "fastest" unless a news outlet in the research says so.
- OUR TAKE: every video carries one line of our own read on the story (why it matters / what happens next). A video
  that only repeats what a clip or an article says is not worth making.
"""


EDITOR_RULES = """
EDITORIAL DECISION RULES - be strict, a weak pick wastes a day of uploads:
Score every candidate 0-10 on each:
  FORMAT - matches a WINNING FORMAT above (creator moment / game secret / patch-glitch / creator record / esports drama)
  HYPE   - proof people care RIGHT NOW (views per hour, several outlets, a trending video, comments)
  FRESH  - last 24 h = 10, 48 h = 6, older = 0 unless there is a new development today
  VISUAL - can we show a face / a moment / a trophy / a trailer shot in the first second? (hype videos = yes)
  INDIA  - does an Indian Hindi-speaking audience care? (Indian creators, teams, shows, India release/price)
  NOVEL  - not in ALREADY MADE, not a story everyone covered days ago, a new angle
  CLEAR  - can it be told in 40 s with a payoff (a number, a twist, a reveal)?
  STORY  - is there an actual event with a payoff (decision, result, reveal, conflict)? "a video has many views" = 0
Only pick a topic if TOTAL (format..clear, 7 scores) >= 50, FORMAT, FRESH, VISUAL and NOVEL are all >= 5, and
STORY >= 6. A MOMENT (M) from an Indian creator's video is usually the strongest pick - prefer them.
A BIG creator's new GTA 6 episode IS worth a Short (ours got 17.6K) - but tell ONE specific thing that happens in it
(a theft, a fail, a reveal, a record), not "he explored". "X went live" / "X tried Y" with nothing specific: reject.
LIVE EVENTS (E): only a FINISHED day/stage is a story - the result of a day that is still being played is not
(mid-day tables change every match). Name the event exactly as the organiser does in its broadcast title (e.g.
"Google Play Arena BGMI Pro Grand Finals", not "BGMI finals"). Our standings/result Shorts got 0.8-1.5K views, so
an event candidate only when it has a dramatic moment (an Indian team's comeback, a famous player's clutch, the trophy
lift) - never a points table. At most ONE event candidate per list.
Prefer one strong story over two weak ones.
Use OUR CHANNEL results: do more of what WORKED, avoid what FLOPPED. Learn title style from the benchmark.
TITLE CHECK before you output: English, a famous creator's name or the surprising thing first, specific action, short twist sentence, 45-90 characters,
no view counts, no clickbait lie, ends with 🎮 - like the benchmark titles above.
VARIETY: inside the winning formats, mix different formats and title shapes across the Shorts - five videos built
the same way make the channel look machine-made (and YouTube does not monetise templated channels).
"""


_STOP = {"the", "and", "his", "her", "was", "did", "not", "with", "from", "that", "this", "gta", "game", "video",
         "new", "got", "has", "had", "for", "after", "then", "they", "one", "who", "how", "why"}


def _words(t: str) -> set:
    return {w for w in re.findall(r"[a-z0-9$]+", (t or "").lower()) if len(w) > 2 and w not in _STOP}


def match_source(t: dict, hype: list[dict], k: int = 2) -> list[dict]:
    """The creator's upload this story is about. Only for a CREATOR story (t["creator"] names a person/channel) and
    only videos from that creator's channel that share at least 2 words with the story title (then the newest).
    v14 also matched on topic names like "GTA 6" - so a Beebom news story got some random GTA 6 stream as its
    'source' and then failed because the story wasn't in it."""
    who = str(t.get("creator") or "").lower().strip()
    if len(who) < 4:
        return []
    who_w = _words(who)
    words = _words(t.get("title", "")) - who_w
    def chan(h):
        return f"{h.get('channel', '')} {h.get('handle', '')}".lower()
    cands = [h for h in hype if who in chan(h) or who.replace(" ", "") in chan(h).replace(" ", "") or
             (who_w and who_w <= _words(chan(h)))]

    def score(h):
        return (len(words & _words(h.get("title", ""))), -float(h.get("hours") or 999))
    cands.sort(key=score, reverse=True)
    return [h for h in cands if score(h)[0] >= 2][:k]


def pick_topics(headlines: list[dict], cfg: dict, n_shorts: int, n_long: int, focus: str = "auto",
                manual_topic: str | None = None, hype: list[dict] | None = None, digest: dict | None = None,
                brief: str = "", moments: list[dict] | None = None, events: list[dict] | None = None) -> dict:
    """Choose today's topics. manual_topic = the user's own question/topic (ask mode): everything is built on it."""
    from .. import llm

    lines = []
    for i, h in enumerate(sorted(headlines, key=lambda h: -(h.get("score") or 0) - (h.get("published") or 0) / 1e9)[:80]):
        age = f"{(time.time() - h['published']) / 3600:.0f}h ago" if h.get("published") else ""
        pop = f" ({h['score']} upvotes)" if h.get("score") else ""
        lines.append(f"[{i}] {h['source']} {age}{pop}: {h['title']}")
    focus_rule = {"gaming": "ONLY gaming topics (games, esports, streamers, creators).",
                  "entertainment": "ONLY entertainment topics (movies, series, OTT, actors, music artists, celebrities).",
                  "auto": "Mostly gaming and esports, plus the 1-2 biggest entertainment stories."}
    if manual_topic:
        manual = (f"\nTHE USER CHOSE THE SUBJECT: \"{manual_topic}\"\nEvery topic must be about this subject. Research it, "
                  f"then split it into {n_shorts + 2} DIFFERENT Shorts angles (different moments/facts/people inside "
                  f"it) and {n_long} long video covering it fully. Headlines are only background.\n")
    else:
        manual = ""
    hype = hype or []
    digest = digest or {}
    web_rule = ""
    moments = moments or []
    mom_txt = "\n".join(f"[M{i}] {m['creator']} - \"{m['title']}\" ({m['views']:,} views in {m['hours']:.0f}h) - "
                        f"most-replayed moment at {int(m['start']) // 60}:{int(m['start']) % 60:02d}: {m['what']}"
                        + (f" | they say: {m['said'][:260]}" if m.get('said') else "")
                        for i, m in enumerate(moments))
    hype_txt = "\n".join(f"[Y{i}] {x['source']}: \"{x['title']}\" - {hype_age(x)}"
                         f"{' (Short)' if x.get('is_short') else ''}" for i, x in enumerate(hype))
    dig_txt = "\n".join(f"[D{i}] ({st.get('category', '')}, {st.get('date') or 'date ?'}) {st.get('headline', '')} | facts: {'; '.join((st.get('facts') or [])[:4])}"
                        f"{' | claims: ' + '; '.join((st.get('claims') or [])[:2]) if st.get('claims') else ''}"
                        for i, st in enumerate(digest.get("stories") or []))
    events = events or []
    from .events import events_text
    ev_txt = events_text(events)
    orig_rule = ("""
  ORIGINAL FOOTAGE ONLY: every Short MUST be built on ONE original upload in which the story happens on screen - a
  creator's/channel's own video or stream (a Y id), a most-replayed moment (an M id) or a finished official broadcast
  (an E id) - and that id MUST be FIRST in based_on. The video will be scanned: if the story is not on screen in it,
  the idea is thrown away. A story that only exists in headlines / news sites / the digest (a website guide, sales
  data, "players found...", an article) has no original footage: put it in "rejected", never in "shorts".
  Build the idea from WHAT IS ON SCREEN (an M moment's description / what they say), not from the video's title:
  "GamerFleet Hit Day 100. Then Came the Elections" was thrown away because the clips show walking and fighting,
  not an election. Prefer M moments of the big Indian creators (Techno Gamerz, GamerFleet, Ajjubhai/Total Gaming,
  Mythpat, Live Insaan, Casetoo...) - that is where every 100K+ benchmark Short came from.
  PRIORITY: GTA 6 moments first (Indian creators, then IShowSpeed / Kai Cenat / Typical Gamer PLAYING a game -
  never their IRL streams), then BGMI (creator streams, watch parties, tournament drama), then the rest."""
                 if cfg.get("news", {}).get("original_only", True) and not manual_topic else "")
    prompt = f"""
Today is {time.strftime('%A %d %B %Y')}.
You run content strategy for a fast-growing Hindi/Hinglish YouTube channel about gaming + entertainment news.
Pick the topics with the HIGHEST viewer interest right now (trending, results, controversy, surprising, big names).
Pick {n_long} long-video topic(s) and {n_shorts + 2} Shorts candidates, all different, best first.
Focus: {focus_rule.get(focus, focus_rule['auto'])}{manual}{web_rule}
(Channel style and editorial rules are in your instructions.)
{("WHAT WE LEARNED FROM REAL VIEWS:" + chr(10) + brief) if brief else ""}
For each topic give:
- category: "gaming" or "entertainment" (a gaming video must stay 100% gaming - no movie/celebrity footage in it)
- title: in the channel style (English or Hinglish, as in the examples)
- angle: one line on the story we tell
- hook: the first spoken line (Hinglish), must stop the scroll
- subject: "creator", "visual", "drama", "result" (match/tournament outcome), "reveal" (trailer/update) or "spec"
- format: how the Short is built - "story" (something happened to someone), "versus" (two sides), "three_things"
  (a trailer/update with several details), "claim_check" (a rumour: sach ya dawa?), "timeline" (an escalation)
- creator: the streamer/YouTuber/org whose OWN stream or video is the best footage (exact channel name), or ""
- opening_shot: the exact visual for the first second
- score: 1-10 predicted views (big names, drama, results and visual moments high; specs 1-2)
- names: key people/teams/games/movies (used to search footage)
- footage_queries: 3-5 YouTube searches that find REAL footage of this exact story (the creator's stream/VOD,
  the tournament broadcast/highlights, the official trailer, interviews). Specific: names + event + game/movie.
- the candidate's title, story and based_on must describe the SAME development: never title one event (Apex's new
  roster) while the facts you point to are about an older one (a player leaving another team months ago)
- based_on: the ids it comes from, e.g. ["M1"], ["E0", "D3"], ["D3", "Y5"] (M = moment, E = live/finished esports
  event, D = research digest, Y = YouTube hype list, number = headline){orig_rule}
- stories: (long ROUNDUP only) list of 4-6 {{"headline": "...", "footage_queries": ["..."]}}
- why_now: why this is hot today
- story: 4 short CONCRETE beats from the facts/moment: setup, what went wrong or surprised, the turn, the payoff
  (a number, result, quote). If you cannot fill 4 concrete beats, the topic has no story - put it in "rejected".
  Example: ["Kai set a goal: all 8 banks, $1.2M, no arrest", "Bank 1 failed: armored truck alerted",
  "Trick: split Jason and Lucia, change clothes", "Counted ~$700-800K - 'almost a millionaire'"]
- scorecard: {{"format": 0, "hype": 0, "fresh": 0, "visual": 0, "india": 0, "novel": 0, "clear": 0, "story": 0, "total": 0}}
  (total = format..clear added up, 7 scores)
Keep every field short (angle and why_now max 25 words). Write "rejected" (max 4, one line each) BEFORE "shorts".
Return JSON only: {{"long": [{{...}}], "rejected": [{{"title": "...", "reason": "why not"}}], "shorts": [{{...}}]}}

ESPORTS EVENTS LIVE NOW / PLAYED IN THE LAST 48 H (official broadcasts + Indian orgs; at least one candidate if any):
{ev_txt or "(none today)"}

MOMENTS - the most-replayed parts of today's hottest Indian creator videos (what viewers rewatch = the best Shorts;
the clip is already downloaded and logged, so the footage is guaranteed):
{mom_txt or "(none today)"}

RESEARCH DIGEST (fresh web research, facts checked):
{dig_txt or "(none)"}

BLOWING UP ON YOUTUBE RIGHT NOW (creators, esports orgs, reality shows - views per hour = hype):
{hype_txt or "(none)"}
A hyped video here is often the best Short: tell its story and use that video as the footage.

TODAY'S HEADLINES:
{chr(10).join(lines) if lines else "(none fetched)"}
"""
    info: dict = {}
    # was max_tokens=6000: the sample run used exactly 6000 = the list was cut off (5 topics instead of 6, the last
    # one without a scorecard, "rejected" lost)
    data, _src = llm.ask_json(cfg, prompt, task="write", web=False, key="shorts", max_tokens=16000 if n_shorts > 4 else 12000,
                              system=STYLE + "\n" + EDITOR_RULES, step="topic picker", info=info)
    data.setdefault("long", [])
    data.setdefault("shorts", [])
    data["long"] = [t for t in data["long"] if isinstance(t, dict) and t.get("title")]
    data["shorts"] = [t for t in data["shorts"] if isinstance(t, dict) and t.get("title")]
    if info.get("truncated") and data["shorts"]:
        warn("   topic list was cut off - dropping the last (unfinished) candidate")
        data["shorts"].pop()
    # a candidate without a hook or a scorecard is an unfinished answer, not a topic
    data["shorts"] = [t for t in data["shorts"] if t.get("hook") and isinstance(t.get("scorecard"), dict)] or data["shorts"]
    for t in data["long"] + data["shorts"]:
        t["category"] = "entertainment" if str(t.get("category", "")).lower().startswith("ent") else "gaming"
        if not isinstance(t.get("footage_queries"), list) or not t["footage_queries"]:
            t["footage_queries"] = [t.get("title", "")]
        if not isinstance(t.get("names"), list):
            t["names"] = []
        t["format"] = str(t.get("format") or "story").lower().replace(" ", "_")
        for st in t.get("stories") or []:      # roundup: footage for every story
            t["footage_queries"] += [q for q in (st.get("footage_queries") or [])[:2] if q not in t["footage_queries"]]
    stories = digest.get("stories") or []
    original_only = bool(cfg.get("news", {}).get("original_only", True))
    for t in data["long"] + data["shorts"]:     # carry the digest facts + hyped source video into each topic
        ids = [str(x).strip().upper() for x in (t.get("based_on") or [])]
        t["digest"] = [stories[int(x[1:])] for x in ids if x.startswith("D") and x[1:].isdigit() and int(x[1:]) < len(stories)]
        t["footage_urls"] = [hype[int(x[1:])]["url"] for x in ids
                             if x.startswith("Y") and x[1:].isdigit() and int(x[1:]) < len(hype)]
        evs = [events[int(x[1:])] for x in ids if x.startswith("E") and x[1:].isdigit() and int(x[1:]) < len(events)]
        ev_src = []
        if evs and str(t.get("subject", "")).lower() != "result":
            # an E broadcast that is NOT a match result (a patch show, a lore animation from the same official
            # channel) is just an original upload: no standings needed, the matching broadcast is the source
            vods = [v for v in (evs[0].get("vods") or []) if not v.get("live")]
            tw = _words(t.get("title", "") + " " + " ".join(map(str, t.get("story") or [])))
            vods.sort(key=lambda v: -len(tw & _words(v.get("title", ""))))
            ev_src = [dict(v, channel=v.get("channel", "")) for v in vods[:1]]
            evs = []
        if evs:
            t["event"] = evs[0]["name"]
            fin = [v for v in (evs[0].get("vods") or []) if not v.get("live")]
            t["event_vods"] = fin                            # only FINISHED broadcasts: their standings = the truth
            t["event_live_only"] = not fin                   # a day in progress is not a story yet
            if fin:
                t["event_title"] = sorted(fin, key=lambda v: ("[map]" in v["title"].lower(), float(v.get("hours") or 0)))[0]["title"]
            t["footage_queries"] = list(dict.fromkeys(t["footage_queries"] + [f"{evs[0]['name']} highlights"]))
        mom = [moments[int(x[1:])] for x in ids if x.startswith("M") and x[1:].isdigit() and int(x[1:]) < len(moments)]
        if mom:
            t["moment"] = mom[0]
            t["footage_urls"] = [mom[0]["url"]] + [u for u in t["footage_urls"] if u != mom[0]["url"]]
        # the creator's own upload IS the evidence for a creator story (news sites rarely write about a stream)
        src = [hype[int(x[1:])] for x in ids if x.startswith("Y") and x[1:].isdigit() and int(x[1:]) < len(hype)]
        t["footage_urls"] += [h["url"] for h in src if h["url"] not in t["footage_urls"]]
        cr = str(t.get("creator") or "").lower().strip()
        crn = cr.replace(" ", "")
        # a Y video is the story's PROOF when it is the creator's own upload; with original_only (v16) the Y video
        # the idea was built on is its source whatever the channel - options then SCAN it and drop the idea if
        # the story is not on screen, so a wrong pairing costs ~1 cent at options time, never a failed pick
        own = [h for h in src if crn and len(crn) > 3 and crn in f"{h.get('channel', '')}{h.get('handle', '')}".lower().replace(" ", "")]
        # a named creator's story needs THEIR upload (17 Dec: a Techno Gamerz idea was paired with a Dattrax video
        # and only the scan caught it); another channel's video is the source only when no creator is named
        src = own or (src if original_only and len(crn) <= 3 else [])
        if not src and len(cr) > 3:
            src = match_source(t, hype)
            t["footage_urls"] += [h["url"] for h in src if h["url"] not in t["footage_urls"]]
        if mom:
            src = [mom[0]] + src
        src = ev_src + [h for h in src if h.get("url") not in {e.get("url") for e in ev_src}]
        t["source_videos"] = [{"title": h.get("title", ""), "channel": h.get("channel", ""), "url": h.get("url", ""),
                               "views": h.get("views"), "hours": h.get("hours")} for h in src[:3]]
    data["long"] = data["long"][:n_long]
    def _view_count_title(t):
        import re as _re
        return bool(_re.search(r"\b\d[\d.,]*\s*(k|m|lakh|lac|crore|cr|million)?\+?\s*views?\b",
                               str(t.get("title", "")) + " " + str(t.get("hook", "")), _re.I))

    def total(t):
        sc = t.get("scorecard") or {}
        try:
            return float(sc.get("total") or sum(float(sc.get(k) or 0) for k in ("format", "hype", "fresh", "visual", "india", "novel", "clear")))
        except (TypeError, ValueError):
            return float(t.get("score") or 5) * 6
    routine = re.compile(r"\b(episode|ep\.?|part|day)\s*#?\d+\b.*|\b(explored|explores|exploring|plays|played|"
                         r"playing|streamed|streams|tried|tries|started|starts|went live|live stream)\b", re.I)

    def _routine(t):                            # "Techno Gamerz Explored Vice City in GTA 6, Episode 11"
        tt = str(t.get("title") or "")
        return bool(re.search(r"\b(episode|ep\.?)\s*\d+", tt, re.I)) and bool(routine.search(tt)) and not t.get("event")

    def passes(t):
        sc = t.get("scorecard") or {}
        try:
            return (total(t) >= 50 and all(float(sc.get(k, 5)) >= 5 for k in ("format", "fresh", "visual", "novel"))
                    and float(sc.get("story", 6)) >= 6 and not _view_count_title(t)
                    and len([b for b in (t.get("story") or []) if len(str(b)) > 12]) >= 3)
        except (TypeError, ValueError):
            return True
    cands = [t for t in data["shorts"] if str(t.get("subject", "")).lower() != "spec"] or data["shorts"]
    if original_only and not manual_topic:      # no original upload / broadcast = no footage of the story = no idea
        no_src = [t for t in cands if not (t.get("source_videos") or t.get("event_vods") or t.get("moment"))]
        for t in no_src:
            log(f"   no original video: {str(t.get('title', ''))[:60]} - dropped (news-only story)")
        cands = [t for t in cands if t not in no_src]
    strong = [t for t in cands if passes(t)]
    shorts = strong + [t for t in cands if t not in strong]      # weak ones only as last-resort spares
    dropped_live = [t for t in shorts if t.get("event_live_only")]
    if dropped_live:
        log(f"   dropped {len(dropped_live)} idea(s) about an event day that is still LIVE (results not final)")
    shorts = [t for t in shorts if not t.get("event_live_only")]
    strong = [t for t in strong if not t.get("event_live_only")]
    shorts.sort(key=lambda t: (t not in strong, -total(t)))
    # (v13 forced an esports slot into every run; our esports-result Shorts got 0.8-1.5K views vs 3-17K for creator
    # stories, so events now compete on score like everything else)
    for r in (data.get("rejected") or [])[:6]:
        log(f"   rejected: {str(r.get('title', ''))[:60]} - {str(r.get('reason', ''))[:70]}")
    for t in shorts:
        cr = str(t.get("creator") or "").strip()
        if cr and cr not in t["names"]:
            t["names"].insert(0, cr)
    data["shorts"] = shorts                     # caller takes n_shorts; the rest are reserves if one fails
    return data


def save(obj, path) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
