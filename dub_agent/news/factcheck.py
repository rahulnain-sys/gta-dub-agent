"""Fact check of the finished script against OFFICIAL sources first (v13.1).

Why: a PMGC Short said "Team Soul finished Day 1 at #11" - the official result was #9. The research digest had
taken the number from an early/mid-day article. Ranks, points, prize money and award counts are exactly what an
esports audience knows by heart, so one wrong number kills the channel's trust.

Order of trust (what the user asked for):
  1. OFFICIAL  - the organiser / publisher / broadcaster's own site, Liquipedia results tables, Wikipedia results
  2. BIG OUTLETS + big creators - AFK Gaming, Sportskeeda, Dexerto, IGN ... and what the creator says on stream
  3. otherwise the number is not said at all (the line is rewritten without it)

Every claim with a number, a rank, a score, a prize or a count in the narration, the section labels, the data
cards, the title and the cover is checked. Wrong ones are corrected in place; the voice text of a changed line is
re-written by the finishing step afterwards.
"""
from __future__ import annotations

import json
import re

from ..utils import log, warn

OFFICIAL = {
    "esports": ["liquipedia.net", "pubgmobile.com", "pubg.com", "krafton.com", "battlegroundsmobileindia.com",
                "esportsworldcup.com", "valorantesports.com", "lolesports.com", "ff.garena.com", "garena.com",
                "nodwingaming.com", "en.wikipedia.org"],
    "gaming": ["rockstargames.com", "thegameawards.com", "playstation.com", "xbox.com", "nintendo.com",
               "store.steampowered.com", "ea.com", "ubisoft.com", "krafton.com", "battlegroundsmobileindia.com",
               "en.wikipedia.org", "liquipedia.net"],
    "entertainment": ["jiohotstar.com", "colorstv.com", "sonyliv.com", "netflix.com", "en.wikipedia.org"],
}
BIG_OUTLETS = ["afkgaming.com", "sportskeeda.com", "revsportz.in", "talkesport.com", "esportsinsider.com",
               "dexerto.com", "ign.com", "gamespot.com", "pcgamer.com", "theverge.com", "polygon.com",
               "indianexpress.com", "hindustantimes.com", "ndtv.com", "timesofindia.indiatimes.com", "news18.com",
               "insidesport.in", "esportsgg.in"]

NUM = re.compile(r"\d|#|\b(first|second|third|top|last|no\.?\s*\d|pehl[aei]|dusr[aei]|teesr[aei]|"
                 r"lakh|crore|million|record|champion|winner|won|jeet)", re.I)

RULES = """You are the fact checker of a Hindi gaming/esports news channel. A wrong rank, score, prize or count is
the worst mistake we can make. Search ONLY the allowed sites. Check every claim below that contains a number, rank,
position, points, kills, prize, count, date or a winner, against the FINAL, most recent official result (not a
mid-day or preview article: if a day/match is over, use the end-of-day standings).
For each claim decide: ok (a source confirms it), wrong (a source gives a different value - give the correct one),
or unverified (nothing found on the allowed sites).
Then write fixes ONLY for wrong claims, and - when told FINAL PASS - also for unverified ones: rewrite that line so
it no longer states the unverified number (keep it natural Hinglish, about the same length, keep the story flow).
A fix replaces the whole field. Keep labels 2-4 words CAPS; keep data_card JSON shape; keep cover_hook 2-4 words.
Return JSON only:
{"checks": [{"where": "beat 3" | "title" | "cover_hook" | "cover_text" | "label 3" | "card 3",
             "claim": "...", "verdict": "ok|wrong|unverified", "correct": "the right value or ''",
             "source": "https://... or ''"}],
 "fixes": {"beats": [{"i": 3, "narration": "...", "label": "...", "data_card": {...}}],
           "title": "", "cover_hook": "", "cover_text": ""},
 "verified_facts": ["short fact with its number (site)"]}
Leave a fix field out (or "") when it does not change."""


def _claims(script: dict) -> list[str]:
    out = []
    for k in ("title", "cover_subject", "cover_hook", "cover_text"):
        v = str(script.get(k) or "")
        if v and NUM.search(v):
            out.append(f"{k}: {v}")
    for i, b in enumerate(script.get("beats") or [], 1):
        if b.get("narration") and NUM.search(b["narration"]):
            out.append(f"beat {i}: {b['narration']}")
        if b.get("label") and NUM.search(str(b["label"])):
            out.append(f"label {i}: {b['label']}")
        if isinstance(b.get("data_card"), dict):
            out.append(f"card {i}: {json.dumps(b['data_card'], ensure_ascii=False)}")
    return out


def _kind(topic: dict) -> str:
    t = " ".join(str(topic.get(k) or "") for k in ("title", "subject", "event", "category")).lower()
    if topic.get("event") or any(w in t for w in ("pmgc", "pgc", "bgis", "bmps", "bgms", "ewc", "vct", "ffws",
                                                  "esports", "tournament", "finals", "result", "standings")):
        return "esports"
    return "entertainment" if str(topic.get("category")) == "entertainment" else "gaming"


def _apply(script: dict, fixes: dict) -> list[int]:
    changed = []
    beats = script.get("beats") or []
    for f in (fixes or {}).get("beats") or []:
        try:
            i = int(f.get("i")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(beats):
            continue
        b = beats[i]
        if str(f.get("narration") or "").strip() and f["narration"].strip() != b["narration"]:
            b["narration"] = f["narration"].strip()
            b["speak"] = ""                     # the finishing step re-writes the Hindi voice text for this line
            changed.append(i)
        if str(f.get("label") or "").strip():
            b["label"] = str(f["label"]).strip().upper()[:28]
        if isinstance(f.get("data_card"), dict) and f["data_card"].get("type"):
            b["data_card"] = f["data_card"]
        elif f.get("data_card") is None and "data_card" in f:
            b["data_card"] = None
    for k in ("title", "cover_hook", "cover_text"):
        v = str((fixes or {}).get(k) or "").strip()
        if v:
            script[k] = v
    return changed


def check(script: dict, topic: dict, facts: dict, cfg: dict) -> dict:
    """Checks and corrects the script in place. Returns {"wrong": n, "unverified": n, "changed": [...], "log": [...]}."""
    from .. import llm
    res = {"wrong": 0, "unverified": 0, "changed": [], "checks": []}
    n = cfg.get("news", {})
    if not n.get("fact_check", True) or llm.provider(cfg) != "anthropic":
        return res
    claims = _claims(script)
    if not claims:
        return res
    kind = _kind(topic)
    official = list(dict.fromkeys((n.get("official_domains") or {}).get(kind, []) + OFFICIAL[kind]))[:20]
    outlets = list(dict.fromkeys((n.get("trusted_outlets") or []) + BIG_OUTLETS))[:20]
    a = cfg.get("anthropic", {})
    searches = int(a.get("factcheck_searches", 3))
    said = str(facts.get("said") or "")[:2500]
    base = (f"STORY: {topic.get('title', '')}\nEVENT: {topic.get('event', '')}\n"
            f"CLAIMS TO CHECK:\n" + "\n".join(f"- {c}" for c in claims))
    log(f"   fact check: {len(claims)} claim(s) with numbers/ranks -> official sites first ({kind})")
    passes = [("official", official, False, ""), ("big outlets + the creator's own words", outlets, True,
               (f"\nWHAT THE CREATOR / CASTER SAYS IN THE SOURCE VIDEO (evidence too - a creator talking about his "
                f"own team's result counts, a guess does not):\n{said}" if said else ""))]
    pending = claims
    for name, domains, final, extra in passes:
        prompt = (base.replace("\n".join(f"- {c}" for c in claims), "\n".join(f"- {c}" for c in pending))
                  + f"\nALLOWED SITES ({name}): {', '.join(domains)}" + extra
                  + ("\nFINAL PASS: also fix every claim you still cannot verify." if final else ""))
        try:
            r, src = llm.ask_json(cfg, prompt, task=str(a.get("factcheck_task", "fast")), web=True,
                                  max_searches=searches, key="checks", max_tokens=6000, system=RULES,
                                  step="fact check", domains=domains)
        except Exception as e:  # noqa: BLE001
            warn(f"   fact check ({name}) failed: {str(e)[:100]}")
            if final:
                break
            continue
        checks = [c for c in (r.get("checks") or []) if isinstance(c, dict)]
        res["checks"] += [dict(c, tier=name) for c in checks]
        res["changed"] += _apply(script, r.get("fixes") or {})
        vf = [str(x) for x in (r.get("verified_facts") or []) if str(x).strip()]
        if vf:
            facts.setdefault("confirmed", [])
            facts["confirmed"] = [f"VERIFIED ({name}): {x}" for x in vf] + facts["confirmed"]
            for s_ in src[:4]:
                if s_.get("url") and all(s_["url"] != x.get("url") for x in facts.setdefault("sources", [])):
                    facts["sources"].insert(0, s_)
        wrong = [c for c in checks if str(c.get("verdict")).lower() == "wrong"]
        res["wrong"] += len(wrong)
        for c in wrong:
            log(f"     FIXED ({name}): {str(c.get('claim'))[:70]} -> {str(c.get('correct'))[:50]}")
        unv = [c for c in checks if str(c.get("verdict")).lower() == "unverified"]
        if not unv:
            break
        if final:
            res["unverified"] = len(unv)
            for c in unv:
                log(f"     not verifiable, number removed: {str(c.get('claim'))[:80]}")
            break
        keys = {str(c.get("where", "")).lower() for c in unv}
        pending = [c for c in claims if c.split(":")[0].lower() in keys] or [str(c.get("claim")) for c in unv]
    res["changed"] = sorted(set(res["changed"]))
    return res
