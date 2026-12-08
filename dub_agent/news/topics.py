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
    "gaming": ["@S8ULGG", "@GodLikeEsportss", "@Team.ApexGaming", "@TotalGaming093", "@TechnoGamerzOfficial",
               "@CarryisLive", "@Mythpat", "@PAYALGAMING", "@JONATHANGAMINGYT", "@officialscoutop", "@MortaLyt",
               "@8bitthug", "@DynamoGaming", "@GyanGaming", "@SnaxGaming"],
    "entertainment": ["@jiohotstarreality", "@colorstv", "@MTVIndiaa", "@SharkTankIndia"],
}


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


def _gnews(q: str) -> list[dict]:
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:2d") + "&hl=en-IN&gl=IN&ceid=IN:en")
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

def scan_hype(cfg: dict, focus: str = "auto") -> list[dict]:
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
        out = []
        for e in feed or []:
            if not e.get("timestamp"):
                continue
            hours = max(1.0, (time.time() - e["timestamp"]) / 3600)
            if hours > 96:
                continue
            out.append({"title": e["title"], "source": f"YouTube {h}", "group": g, "url": f"https://www.youtube.com/watch?v={e['id']}",
                        "views": e.get("views", 0), "hours": hours, "hours_exact": True, "is_short": e.get("is_short"),
                        "hype": e.get("views", 0) / hours ** 0.8, "published": e["timestamp"]})
        return out
    with ThreadPoolExecutor(max_workers=6) as ex:
        items = [x for lst in ex.map(one, handles) for x in lst]
    items.sort(key=lambda x: -x["hype"])
    log(f"   {len(items)} recent uploads; hottest: " + "; ".join(f"{x['title'][:40]} ({x['views'] // 1000}K in {x['hours']:.0f}h)"
                                                          for x in items[:3]))
    return items[:30]


def trend_digest(cfg: dict, focus: str, subject: str | None, headlines: list[dict], hype: list[dict]) -> dict:
    """ONE cheap research pass (Haiku + up to 3 web searches) for the whole run.
    Returns a compact digest the topic picker and every Short reuse - instead of 4 searches per Short."""
    from .. import llm
    if llm.provider(cfg) != "anthropic":
        return {"stories": []}
    a = llm._acfg(cfg)
    n = int(a.get("digest_searches", 1))
    what = (f"the user's subject: \"{subject}\"" if subject else
            {"gaming": "Indian + global gaming, esports (BGMI, PUBG, Free Fire, Valorant, EWC), Indian creators/streamers",
             "entertainment": "Indian entertainment: Bollywood, OTT, reality shows (Bigg Boss, Roadies, Splitsvilla, Shark Tank)",
             }.get(focus, "Indian + global gaming/esports/creators AND Indian entertainment (Bollywood, OTT, reality shows like Bigg Boss/Roadies)"))
    top = "\n".join(f"- {h['title']} ({h['source']})" for h in headlines[:40])
    hot = "\n".join(f"- {x['title']} ({x['source']}, {hype_age(x)})" for x in hype[:15])
    prompt = f"""Today is {time.strftime('%d %B %Y')}. Use up to {n} web searches to find what is HOT in the last 48 hours in
{what}. Prefer results, announcements, controversies, viral moments, milestones - things with a face or a visual.
Headlines we already have (don't search for these again unless one needs a fact check):
{top or '(none)'}
Blowing up on YouTube right now:
{hot or '(none)'}
Return JSON: {{"stories": [{{"headline": "...", "category": "gaming|entertainment", "facts": ["short fact with number/date", "..."],
"claims": ["unconfirmed claim"], "people": ["names"], "sources": [{{"title": "...", "url": "..."}}]}}]}}
Give 10-14 stories, most interesting first, max 4 facts each (short). Facts must come from what you found; mark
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
CHANNEL: Khabar Yaha Waha Ki - Hindi/Hinglish gaming + entertainment NEWS with regular updates (like the big Indian
gaming-news channels). Cover the WHOLE scene, not one game:
- Indian esports: BGMI / PUBG Mobile tournaments (BGIS, BMPS, BGMS, PMGC, PMWC, EWC), Free Fire, Valorant India,
  orgs (S8UL, GodLike, Soul, Team XSpark, Orangutan, Revenant, Global Esports, Gods Reign...), roster moves,
  transfers, wins, prize money, player achievements, controversies, bans.
- Global esports: Esports World Cup, Valorant Champions/Masters, CS2 Majors, LoL Worlds, Dota TI, foreign orgs
  (Sentinels, Fnatic, T1, Team Liquid, Falcons...), Indian players abroad.
- Creators/streamers: Indian (CarryMinati, Techno Gamerz, Scout, Mortal, Jonathan, Mythpat, Payal...) and global
  (IShowSpeed, Kai Cenat, MrBeast, xQc...) viral moments, milestones, drama.
- Games: big launches and updates (GTA 6 is ONE of many), trailers, release dates, India pricing, bans/unbans,
  BGMI/PUBG updates and events, upcoming games.
- Entertainment: Bollywood/South/Hollywood box office, trailers, OTT releases, actors/artists' viral news.
Never let one game take more than 1 of every 3 Shorts unless the user asked for that game.

SHORTS (30-45 s): ONE story told as a mini story with a face or a visual you can SHOW. Curiosity-gap titles:
  "IShowSpeed Said No GTA 6 Marathon. 17 Hours Later... 🎮", "Scout Begged Bigg Boss for 15 Minutes of GTA 6 🎮",
  "BMIC 2026: 4th Stays Home, 12th Goes to PMGC 🎮", "GodLike Owner Claims Jonathan Wanted Rs 25 Lakh a Month 🎮".
  End gaming titles with 🎮, entertainment titles with 🎬.
LONG VIDEO (8-12 min): either a deep dive ("<Name>: The Truth (<keywords>)", "<A> vs <B>: The Full Timeline
  (What's Confirmed, What's Only Claimed)", "The Real Story Behind <X>") or a news ROUNDUP of the week's 4-6 biggest
  stories ("Indian Esports This Week: <3 hooks>", "Gaming News Roundup: <3 hooks>") - pick whichever has the most
  interest today. Indian angle preferred.
Neutral and factual on controversies: separate confirmed facts from claims. Never invent facts.

WHAT ACTUALLY GETS VIEWS (measured on a comparable channel, 42 Shorts):
- 1.29M / 428K / 204K / 201K / 138K views: a NAMED CREATOR doing something surprising, a FUNNY/WEIRD visual players
  found, esports DRAMA or RESULTS with named players/teams (BMIC qualification 204K, Scout -> Bigg Boss 201K).
- 32 / 49 / 193 views: dry SPECS and stats (file size, FPS, pre-orders, review scores). NEVER as Shorts.
- If you can't picture the 1-second opening shot (a face, a trophy lift, a clutch play, a trailer moment), skip it.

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
  HYPE   - proof people care RIGHT NOW (views per hour, several outlets, a trending video, comments)
  FRESH  - last 24 h = 10, 48 h = 6, older = 0 unless there is a new development today
  VISUAL - can we show a face / a moment / a trophy / a trailer shot in the first second? (hype videos = yes)
  INDIA  - does an Indian Hindi-speaking audience care? (Indian creators, teams, shows, India release/price)
  NOVEL  - not in ALREADY MADE, not a story everyone covered days ago, a new angle
  CLEAR  - can it be told in 40 s with a payoff (a number, a twist, a reveal)?
  STORY  - is there an actual event with a payoff (decision, result, reveal, conflict)? "a video has many views" = 0
Only pick a topic if TOTAL (first six) >= 40, FRESH, VISUAL and NOVEL are all >= 5, and STORY >= 6.
Prefer one strong story over two weak ones.
Use OUR CHANNEL results: do more of what WORKED, avoid what FLOPPED. Learn title style from the benchmark.
TITLE + HOOK CHECK before you output: a real name in the first 3 words, a curiosity gap about the EVENT (what
happened / who / how), max 60 characters, no view counts, no clickbait lie, ends with 🎮 (gaming) or 🎬 (entertainment).
VARIETY: give the Shorts different "format" values and different title shapes - five videos built the same way make
the channel look machine-made (and YouTube does not monetise templated channels).
"""


def pick_topics(headlines: list[dict], cfg: dict, n_shorts: int, n_long: int, focus: str = "auto",
                manual_topic: str | None = None, hype: list[dict] | None = None, digest: dict | None = None,
                brief: str = "") -> dict:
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
    hype_txt = "\n".join(f"[Y{i}] {x['source']}: \"{x['title']}\" - {hype_age(x)}"
                         f"{' (Short)' if x.get('is_short') else ''}" for i, x in enumerate(hype))
    dig_txt = "\n".join(f"[D{i}] ({st.get('category', '')}) {st.get('headline', '')} | facts: {'; '.join((st.get('facts') or [])[:4])}"
                        f"{' | claims: ' + '; '.join((st.get('claims') or [])[:2]) if st.get('claims') else ''}"
                        for i, st in enumerate(digest.get("stories") or []))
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
- based_on: the ids it comes from, e.g. ["D3", "Y5", "12"] (D = research digest, Y = YouTube hype list, number = headline)
- stories: (long ROUNDUP only) list of 4-6 {{"headline": "...", "footage_queries": ["..."]}}
- why_now: why this is hot today
- scorecard: {{"hype": 0, "fresh": 0, "visual": 0, "india": 0, "novel": 0, "clear": 0, "story": 0, "total": 0}}
  (total = the first six added up)
Keep every field short (angle and why_now max 25 words). Write "rejected" (max 4, one line each) BEFORE "shorts".
Return JSON only: {{"long": [{{...}}], "rejected": [{{"title": "...", "reason": "why not"}}], "shorts": [{{...}}]}}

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
    data, _src = llm.ask_json(cfg, prompt, task="write", web=False, key="shorts", max_tokens=12000,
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
    for t in data["long"] + data["shorts"]:     # carry the digest facts + hyped source video into each topic
        ids = [str(x).strip().upper() for x in (t.get("based_on") or [])]
        t["digest"] = [stories[int(x[1:])] for x in ids if x.startswith("D") and x[1:].isdigit() and int(x[1:]) < len(stories)]
        t["footage_urls"] = [hype[int(x[1:])]["url"] for x in ids
                             if x.startswith("Y") and x[1:].isdigit() and int(x[1:]) < len(hype)]
    data["long"] = data["long"][:n_long]
    def _view_count_title(t):
        import re as _re
        return bool(_re.search(r"\b\d[\d.,]*\s*(k|m|lakh|lac|crore|cr|million)?\+?\s*views?\b",
                               str(t.get("title", "")) + " " + str(t.get("hook", "")), _re.I))

    def total(t):
        sc = t.get("scorecard") or {}
        try:
            return float(sc.get("total") or sum(float(sc.get(k) or 0) for k in ("hype", "fresh", "visual", "india", "novel", "clear")))
        except (TypeError, ValueError):
            return float(t.get("score") or 5) * 6
    def passes(t):
        sc = t.get("scorecard") or {}
        try:
            return (total(t) >= 40 and all(float(sc.get(k, 5)) >= 5 for k in ("fresh", "visual", "novel"))
                    and float(sc.get("story", 6)) >= 6 and not _view_count_title(t))
        except (TypeError, ValueError):
            return True
    cands = [t for t in data["shorts"] if str(t.get("subject", "")).lower() != "spec"] or data["shorts"]
    strong = [t for t in cands if passes(t)]
    shorts = strong + [t for t in cands if t not in strong]      # weak ones only as last-resort spares
    shorts.sort(key=lambda t: (t not in strong, -total(t)))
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
