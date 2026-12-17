"""Fact research with Gemini + Google Search grounding (free tier): confirmed vs claimed, timeline, sources."""
from __future__ import annotations

import time

from ..utils import log, warn


def clean_sources(srcs: list[dict]) -> list[dict]:
    """Drop things that are not sources: YouTube search pages, bare feed/home addresses, duplicates."""
    import re
    out, seen = [], set()
    for s_ in srcs or []:
        u = str((s_ or {}).get("url") or "").strip()
        if not u.startswith("http") or u in seen:
            continue
        low = u.lower()
        path = re.sub(r"^https?://[^/]+", "", low).strip("/")
        if "youtube.com/results" in low or "google.com/search" in low or not path \
                or re.search(r"/(feeds?|rss)(/|\.xml|\?|$)", low) or re.match(r"^https?://feeds?\.", low):
            continue
        seen.add(u)
        out.append({"title": str(s_.get("title") or u)[:140], "url": u})
    return out


def _src_block(topic: dict) -> str:
    vids = topic.get("source_videos") or []
    if not vids:
        return ""
    lines = "\n".join(f"- \"{v.get('title', '')}\" by {v.get('channel', '')}, {v.get('url', '')}, "
                      f"{v.get('views') or '?'} views, uploaded ~{v.get('hours') if v.get('hours') is not None else '?'} h ago"
                      for v in vids)
    return ("PRIMARY EVIDENCE - the creator's own YouTube upload(s) this story is about:\n" + lines +
            "\nA creator's own upload is proof that it happened (news sites rarely write about streams). If the title "
            "describes what this upload is about, on_topic = true and latest_date = the upload date. Use the web search "
            "for extra context only.")


def research(topic: dict, cfg: dict, headlines: list[dict] | None = None) -> dict:
    from google.genai import types

    from .. import brain
    from .. import models as M

    from .. import llm as _llm
    client = brain._client() if _llm.provider(cfg) != "anthropic" else None
    related = ""
    if headlines:
        words = [w.lower() for w in (topic.get("names") or []) if len(w) > 2]
        hits = [h for h in headlines if any(w in h["title"].lower() for w in words)][:12]
        related = "\n".join(f"- {h['source']}: {h['title']} ({h.get('url', '')})" for h in hits)
    prompt = f"""
Research this story for a Hindi YouTube news video. Search the web NOW for the latest information.
Today is {time.strftime('%d %B %Y')}.
Story: {topic.get('title')} - {topic.get('angle', '')}
Why it is news now: {topic.get('why_now', '')}
The video is about THIS development only. Find facts about it (it should be from the last few days). Older events
(a transfer months ago, last season's result) go under "background" with their month/year - never under confirmed
as if they were today's news. Then judge honestly: did you find evidence that the development in the title really
happened, recently? ("on_topic": false when what you found is about a different/older event or nothing confirms it.)
{_src_block(topic)}
Search for: {topic.get('research_query') or topic.get('title')}
Related headlines we saw today:
{related or '(none)'}

Separate CONFIRMED facts (reported by reliable outlets / official statements / on-stream evidence) from CLAIMS
(rumours, allegations, one-sided statements). Never invent. If something is unclear, say so.
A YouTube view count is not a news fact: do not write "N views in H hours" or "record" under confirmed unless an
outlet reports it. A fact you only saw in a headline goes under claimed. Keep every item under 25 words.
CONFLICTING NUMBERS (e.g. "10 trophies" vs "8 awards"): settle them. The organiser's own page / the official
broadcast / the published winners list / Wikipedia's results table wins - put THAT number under confirmed with its
source, and the other one under claimed as "wrong count reported by X". Never leave a headline number unresolved.
For esports results give the exact FINAL standings/points/prize of the finished day/match from the official
tournament page (pubgmobile.com, pubg.com, battlegroundsmobileindia.com, krafton.com, esportsworldcup.com) or
Liquipedia's results table - never a mid-day or preview article. Search those sites first; a big outlet (AFK Gaming,
Sportskeeda, Dexerto, IGN) only when the official page has nothing. Name the site for every number.
Sources must be article/official page URLs (no YouTube search pages, no RSS feed addresses).
Return JSON only (no markdown):
{{"latest_date": "YYYY-MM-DD of the newest event in this story you found evidence for", "on_topic": true,
  "day_complete": "esports only: true if the standings you found are the FINAL table of a finished day/stage, false
                   if they are live / mid-day / 'after match N' of a day still being played, null if not esports",
  "background": ["older event (month year)"],
  "summary": "3-4 sentences", "confirmed": ["fact (outlet, date)"], "claimed": ["claim (who claims it)"],
  "timeline": [{{"when": "date/time", "what": "event"}}], "numbers": ["key stat"],
  "people": ["name - who they are"], "open_questions": ["..."],
  "sources": [{{"title": "...", "url": "https://..."}}]}}
"""
    from .. import llm
    if llm.provider(cfg) == "anthropic":
        try:
            a = llm._acfg(cfg)
            short = topic.get("_fmt") == "short"
            n = int(a.get("short_searches", 1) if short else a.get("long_searches", 3))
            if short:
                n = max(n, 1)          # always one search for THIS story (0 let a stale digest fact through)
            known = ""
            for st in topic.get("digest") or []:
                known += (f"\nALREADY VERIFIED (from today's research): {st.get('headline', '')}: "
                          + "; ".join(st.get("facts") or []) + " | sources: "
                          + ", ".join(x.get("url", "") for x in (st.get("sources") or [])[:3]))
            if known:
                known += "\nOnly search for what is still missing; reuse the facts above.\n"
            web_note = (f"\nToday is {time.strftime('%d %B %Y')}. Use up to {n} search(es); prefer official sources, "
                        "esports org/tournament pages, and major outlets." if n else
                        "\nNo web search this time: organise ONLY the verified facts and headlines above; anything else "
                        "goes under claimed or open_questions.")
            # was max_tokens=3000: the sample run averaged 2,870 per call = right at the limit (cut-off lists)
            data, srcs = llm.ask_json(cfg, prompt + known + web_note,
                                      task=cfg.get("anthropic", {}).get("research_task", "fast"), web=n > 0,
                                      max_searches=max(1, n), key="confirmed", max_tokens=6000,
                                      step="research (short)" if short else "research (long)")
            for k in ("confirmed", "claimed", "numbers", "people", "timeline", "open_questions"):
                if not isinstance(data.get(k), list):
                    data[k] = []
            seen, uniq = set(), []
            dsrc = [x for st in topic.get("digest") or [] for x in (st.get("sources") or [])]
            for s_ in list(data.get("sources") or []) + srcs + dsrc:
                u = (s_ or {}).get("url")
                if u and u not in seen:
                    seen.add(u)
                    uniq.append(s_)
            data["sources"] = clean_sources(uniq)[:10]
            log(f"   research: {len(data.get('confirmed', []))} confirmed, {len(data.get('claimed', []))} claims, "
                f"{len(data['sources'])} sources")
            return data
        except llm.CreditsExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            warn(f"Web research failed ({str(e)[:120]}) - script will use today's headlines only.")
            return {"summary": topic.get("angle", ""), "confirmed": [], "claimed": [], "timeline": [], "numbers": [],
                    "people": [], "open_questions": [], "sources": [], "note": "no web research - headlines only"}
    last = None
    for mdl in M.candidates(client, "text", [cfg["brain"].get("model", "auto")]):
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=mdl, contents=prompt,
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())],
                                                       temperature=0.3))
                data = brain.as_obj(brain._extract_json(resp.text or ""), "confirmed")
                srcs = list(data.get("sources") or [])
                try:
                    gm = resp.candidates[0].grounding_metadata
                    for ch in (gm.grounding_chunks or []):
                        if getattr(ch, "web", None) and ch.web.uri:
                            srcs.append({"title": ch.web.title or ch.web.uri, "url": ch.web.uri})
                except Exception:  # noqa: BLE001
                    pass
                seen, uniq = set(), []
                for s_ in srcs:
                    u = s_.get("url")
                    if u and u not in seen:
                        seen.add(u)
                        uniq.append(s_)
                data["sources"] = clean_sources(uniq)[:10]
                log(f"   research: {len(data.get('confirmed', []))} confirmed, {len(data.get('claimed', []))} claims, "
                    f"{len(data['sources'])} sources")
                return data
            except Exception as e:  # noqa: BLE001
                last = e
                msg = str(e)
                if M.is_gone_error(msg):
                    M.mark_bad(mdl)
                    break
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    break
                if attempt < 2:
                    time.sleep(5)
                    continue
                break
    warn(f"Web research unavailable ({str(last)[:120]}) - script will use today's headlines only.")
    return {"summary": topic.get("angle", ""), "confirmed": [], "claimed": [],
            "timeline": [], "numbers": [], "people": [], "open_questions": [],
            "sources": [{"title": h.get("title", ""), "url": h.get("url", "")} for h in (headlines or [])[:0]],
            "note": "no web research - headlines only"}
