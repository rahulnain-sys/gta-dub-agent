"""YouTube's own pages read directly (free, no key): the Shorts of a channel WITH view counts, and Shorts search WITH
views and age. yt-dlp's list of a Shorts tab has neither."""
from __future__ import annotations

import json
import re
import urllib.parse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 "
                    "Safari/537.36", "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}
WEEK_SHORTS = "EgQIAxAJ"                 # search filter: Shorts, uploaded this week
_MULT = {"": 1, "k": 1e3, "m": 1e6, "b": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9}
_HOURS = {"second": 0.0, "minute": 1 / 60, "hour": 1, "day": 24, "week": 168, "month": 720, "year": 8760}
_LABEL = re.compile(r"(?P<t>.*), (?P<n>[\d.,]+)\s*(?P<u>\w*) views?(?:, (?P<a>\d+) (?P<au>second|minute|hour|day|week|month|"
                    r"year)s? ago)? - play Short", re.S)


def _walk(o, key):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from _walk(x, key)


def parse(html: str) -> list[dict]:
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return []
    try:
        data = json.loads(m[1])
    except ValueError:
        return []
    out = []
    for s in _walk(data, "shortsLockupViewModel"):
        g = _LABEL.match(str(s.get("accessibilityText") or ""))
        if g:
            out.append({"id": str(s.get("entityId") or "")[-11:], "title": g["t"].strip(),
                        "views": int(float(g["n"].replace(",", "")) * _MULT.get(g["u"].lower(), 1)),
                        "hours": int(g["a"]) * _HOURS[g["au"]] if g["a"] else None})
    return out


def _get(url: str) -> list[dict]:
    try:
        return parse(requests.get(url, headers=UA, timeout=20).text)
    except Exception:  # noqa: BLE001
        return []


def channel_shorts(handle: str) -> list[dict]:
    """The newest ~48 Shorts of a channel, newest first: {id, title, views}."""
    return _get(f"https://www.youtube.com/{handle}/shorts")


def search_shorts(query: str, sp: str = WEEK_SHORTS) -> list[dict]:
    """~20-25 Shorts for a search: {id, title, views, hours}."""
    return _get("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query) + "&sp=" + sp)
