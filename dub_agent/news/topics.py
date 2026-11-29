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
    "Bollywood box office", "upcoming Bollywood movie trailer", "Netflix Prime Video India release",
    "Hollywood trailer", "South Indian movie box office", "celebrity viral video India"]
DEFAULT_REDDIT = ["gaming", "Games", "IndianGaming", "BGMI", "PUBGMobile", "esports", "ValorantCompetitive",
                  "LivestreamFail", "GTA6", "bollywood", "BollyBlindsNGossip", "movies", "television"]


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


# ------------------------------------------------------------------ Gemini picks the topics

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

SHORTS (40-60 s): ONE story told as a mini story with a face or a visual you can SHOW. Curiosity-gap titles:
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
"""


def pick_topics(headlines: list[dict], cfg: dict, n_shorts: int, n_long: int, focus: str = "auto",
                manual_topic: str | None = None) -> dict:
    """Choose today's topics. manual_topic = the user's own question/topic (ask mode): everything is built on it."""
    from .. import llm

    lines = []
    for i, h in enumerate(sorted(headlines, key=lambda h: -(h.get("score") or 0) - (h.get("published") or 0) / 1e9)[:220]):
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
    web = llm.provider(cfg) == "anthropic"
    web_rule = ("\nFIRST search the web (Google-News style queries, today's date) to see what is trending RIGHT NOW in "
                "Indian + global gaming, esports and entertainment - results, announcements, viral moments of the last "
                "48 hours that the headlines may miss. Then decide.\n" if web and not manual_topic else
                "\nFIRST search the web for the latest on the user's subject.\n" if web else "")
    prompt = f"""
Today is {time.strftime('%A %d %B %Y')}.
You run content strategy for a fast-growing Hindi/Hinglish YouTube channel about gaming + entertainment news.
Pick the topics with the HIGHEST viewer interest right now (trending, results, controversy, surprising, big names).
Pick {n_long} long-video topic(s) and {n_shorts + 3} Shorts candidates, all different, best first.
Focus: {focus_rule.get(focus, focus_rule['auto'])}{manual}{web_rule}
{STYLE}
For each topic give:
- category: "gaming" or "entertainment" (a gaming video must stay 100% gaming - no movie/celebrity footage in it)
- title: in the channel style (English or Hinglish, as in the examples)
- angle: one line on the story we tell
- hook: the first spoken line (Hinglish), must stop the scroll
- subject: "creator", "visual", "drama", "result" (match/tournament outcome), "reveal" (trailer/update) or "spec"
- creator: the streamer/YouTuber/org whose OWN stream or video is the best footage (exact channel name), or ""
- opening_shot: the exact visual for the first second
- score: 1-10 predicted views (big names, drama, results and visual moments high; specs 1-2)
- names: key people/teams/games/movies (used to search footage)
- footage_queries: 3-5 YouTube searches that find REAL footage of this exact story (the creator's stream/VOD,
  the tournament broadcast/highlights, the official trailer, interviews). Specific: names + event + game/movie.
- research_query: what to search on the web to verify facts
- stories: (long ROUNDUP only) list of 4-6 {{"headline": "...", "footage_queries": ["..."]}}
- why_now: why this is hot today
Return JSON only: {{"long": [{{...}}], "shorts": [{{...}}]}}

TODAY'S HEADLINES:
{chr(10).join(lines) if lines else "(none fetched - use the web/what you know is trending, and say so in why_now)"}
"""
    data, _src = llm.ask_json(cfg, prompt, task="write", web=web,
                              max_searches=int(llm._acfg(cfg).get("max_searches_topics", 4)), key="shorts",
                              max_tokens=12000)
    data.setdefault("long", [])
    data.setdefault("shorts", [])
    for t in data["long"] + data["shorts"]:
        t["category"] = "entertainment" if str(t.get("category", "")).lower().startswith("ent") else "gaming"
        t.setdefault("footage_queries", [t.get("title", "")])
        t.setdefault("names", [])
        for st in t.get("stories") or []:      # roundup: footage for every story
            t["footage_queries"] += [q for q in (st.get("footage_queries") or [])[:2] if q not in t["footage_queries"]]
    data["long"] = data["long"][:n_long]
    shorts = [t for t in data["shorts"] if str(t.get("subject", "")).lower() != "spec"] or data["shorts"]
    shorts.sort(key=lambda t: -float(t.get("score") or 5))
    for t in shorts:
        cr = str(t.get("creator") or "").strip()
        if cr and cr not in t["names"]:
            t["names"].insert(0, cr)
    data["shorts"] = shorts                     # caller takes n_shorts; the rest are reserves if one fails
    return data


def save(obj, path) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
