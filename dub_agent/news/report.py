"""DAILY.html: the day on one page (a local file, nothing is uploaded). Watch, copy, publish."""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

from ..utils import read_json

CSS = """
:root{--bg:#101114;--card:#1a1c21;--line:#2c2f37;--ink:#f3f2ee;--dim:#a3a6ae;--hot:#ffe600;--ok:#3cffb4;--warn:#ffb03c;--bad:#ff6b5e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:1160px;margin:0 auto;padding:36px 20px 80px}h1{font-size:32px;line-height:1.15;margin:0 0 4px;letter-spacing:-.02em}
h2{font-size:20px;margin:52px 0 14px}p{margin:0}.dim{color:var(--dim)}
.short{display:grid;grid-template-columns:270px minmax(0,1fr);gap:26px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px;margin-top:20px}
.short video,.short .none{width:270px;aspect-ratio:9/16;border-radius:10px;background:#000;display:block}
.none{display:grid;place-items:center;color:var(--dim);padding:20px;text-align:center}
.short h3{font-size:21px;line-height:1.3;margin:0 0 8px;overflow-wrap:anywhere}
.tag{display:inline-block;font-weight:700;font-size:13px;border-radius:6px;padding:3px 9px;color:#101114;background:var(--dim);margin:0 6px 10px 0}
.UPLOAD{background:var(--ok)}.GOOD{background:var(--hot)}.FILLER,.CHECK{background:var(--warn)}.HOLD,.FAILED{background:var(--bad)}
.hook{font-size:17px;margin:0 0 14px}.two{display:grid;grid-template-columns:minmax(0,1fr) 116px;gap:18px;align-items:start}
.two img{width:116px;border-radius:8px;display:block}
.bars{display:grid;grid-template-columns:repeat(auto-fill,minmax(205px,1fr));gap:6px 20px;margin:0 0 16px;font-size:14px}
.bar{display:grid;grid-template-columns:98px 1fr 28px;gap:8px;align-items:center}.bar i{height:6px;border-radius:3px;background:var(--line);overflow:hidden;display:block}
.bar b{display:block;height:100%;background:var(--hot)}.bar span:last-child{text-align:right;font-variant-numeric:tabular-nums}
button{font:600 14px/1 inherit;font-family:inherit;color:var(--ink);background:transparent;border:1px solid #565a66;border-radius:8px;padding:11px 14px;margin:0 6px 8px 0;cursor:pointer}
button:hover{border-color:var(--hot)}button:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid var(--hot);outline-offset:2px}
button.done{background:var(--ok);border-color:var(--ok);color:#101114}
details{margin-top:8px;font-size:15px}summary{cursor:pointer;color:var(--dim)}details ul{margin:8px 0 0;padding-left:20px}a{color:var(--hot);overflow-wrap:anywhere}
.scroll{overflow-x:auto;border:1px solid var(--line);border-radius:12px}table{border-collapse:collapse;width:100%;min-width:700px;font-size:15px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--dim);font-weight:600}tr:last-child td{border:0}
td.n{font-variant-numeric:tabular-nums;font-weight:700}code{background:#000;border-radius:5px;padding:2px 6px;font-size:14px}
@media(max-width:760px){.two{grid-template-columns:minmax(0,1fr)}.two a{display:none}.short{grid-template-columns:minmax(0,1fr);padding:16px}.short video,.short .none{width:100%;max-width:320px;margin:0 auto}}
"""
JS = """document.addEventListener('click',e=>{const b=e.target.closest('button[data-t]');if(!b)return;
const t=document.getElementById(b.dataset.t).value,o=b.textContent,ok=()=>{b.textContent='Copied';b.classList.add('done');
setTimeout(()=>{b.textContent=o;b.classList.remove('done')},1400)};
const old=()=>{const a=document.getElementById(b.dataset.t);a.hidden=false;a.select();document.execCommand('copy');a.hidden=true;ok()};
navigator.clipboard&&window.isSecureContext?navigator.clipboard.writeText(t).then(ok,old):old()});"""


def _e(x) -> str:
    return html.escape(str(x or ""), quote=True)


def _short(k: int, i: int, t: dict, folder: Path, slot: str) -> str:
    from .daily import LABEL, _status
    s = _status(folder)
    failed = (folder / "FAILED.txt").exists()
    up = read_json(folder / "upload.json") if (folder / "upload.json").exists() else {}
    name = folder.name
    verdict = s.get("verdict") or ("FAILED" if failed else "WAITING")
    tags = f'<span class="tag {verdict.split()[0]}">{verdict}{" " + str(s["average"]) + "/10" if s.get("average") else ""}</span>' \
           f'<span class="tag">Idea {t["rating"]}/10</span>' + ('<span class="tag CHECK">Filler idea</span>' if t.get("filler") else "")
    media = f'<video controls preload="metadata" src="{_e(name)}/{_e(s["file"])}"' + \
        (f' poster="{name}/thumbnail.jpg"' if (folder / "thumbnail.jpg").exists() else "") + "></video>" if s else \
        f'<div class="none">{"This one failed. The reason is on the right." if failed else "Not made yet. Run the daily command again to continue."}</div>'
    bars = "".join(f'<div class="bar"><span>{LABEL[p]}</span><i><b style="width:{10 * float(v):.0f}%"></b></i><span>{float(v):g}</span></div>'
                   for p, v in t["parts"].items() if v is not None and p in LABEL)
    copy = ""
    if up:
        items = [("Title", up.get("title", "")), ("Description", up.get("description", "")), ("Tags", ", ".join(up.get("tags") or [])),
                 ("Pinned comment", str(up.get("pinned_comment", "")) + " 👇")]
        copy = "".join(f'<textarea hidden id="c{k}_{j}">{_e(v)}</textarea><button data-t="c{k}_{j}">Copy {n.lower()}</button>'
                       for j, (n, v) in enumerate(items))
    why = f'<p class="dim">{_e((folder / "FAILED.txt").read_text(encoding="utf-8", errors="ignore")[:400])}</p>' if failed else ""
    if s.get("verdict") == "FILLER":
        why = f'<p>OK to post on a day without a better one. Weak point: {_e(s["why"])}</p>'
    if s.get("verdict") == "HOLD":
        why = f'<p>Do not upload as it is: {_e(s["why"])}</p>'
    f = t.get("_facts") or {}
    src = "".join(f'<li><a href="{_e(x.get("url"))}">{_e(str(x.get("title"))[:90])}</a></li>' for x in (f.get("sources") or [])[:12]
                  if str(x.get("url", "")).startswith("http"))
    facts = "".join(f"<li>{_e(x)}</li>" for x in (f.get("confirmed") or [])[:12])
    rest = "".join(f"<li>{_e(x)}</li>" for x in s.get("fixes") or [])
    cover = f'<a href="{name}/thumbnail.jpg"><img src="{name}/thumbnail.jpg" alt="Cover"></a>' if (folder / "thumbnail.jpg").exists() else ""
    when = f'<p class="dim" style="margin-bottom:12px">Post at {_e(slot)}</p>' if slot and verdict in ("UPLOAD", "GOOD", "CHECK IT YOURSELF", "FILLER") else ""
    return f"""<section class="short">{media}<div>{tags}<h3>{_e(up.get("title") or t["title"])}</h3>{when}
<div class="two"><div><p class="hook">“{_e(t.get("hook"))}”</p><div class="bars">{bars}</div></div>{cover}</div>{copy}{why}
<details><summary>Facts and sources ({len(f.get("confirmed") or [])})</summary><ul>{facts}</ul><ul>{src}</ul></details>
{f'<details><summary>What the review would still improve</summary><ul>{rest}</ul></details>' if rest else ""}
<details><summary>Other hooks</summary><ul>{"".join(f"<li>{_e(h.get('line'))} <span class='dim'>({_e(h.get('why'))})</span></li>" for h in (t.get("hooks") or {}).values() if isinstance(h, dict))}</ul></details>
</div></section>"""


def _when(k: int, slots: list[str]) -> str:
    """The same times every day: the 3rd Short of two slots is tomorrow's first."""
    day = ("today", "tomorrow")[k // len(slots)] if k // len(slots) < 2 else f"in {k // len(slots)} days"
    return f"{slots[k % len(slots)]} {day}"


def write_report(cfg: dict, batch: Path, opts: list[dict], state: dict) -> Path:
    slots = list((cfg.get("daily") or {}).get("post_times") or ["11:30", "17:30"])
    shown = list(dict.fromkeys(state.get("picks") or []))
    shown += [i for i in state.get("tried") or [] if i not in shown]
    cards, k = [], 0
    from .daily import _status
    for i in shown:
        ok = _status(batch / f"short_{i + 1:02d}").get("verdict") in ("UPLOAD", "GOOD", "CHECK IT YOURSELF", "FILLER")
        cards.append(_short(i, i, opts[i], batch / f"short_{i + 1:02d}", _when(k, slots) if ok else ""))
        k += ok
    rows = "".join(f'<tr><td class="n">{t["rating"]}</td><td>{_e(t["title"])}</td><td>{_e(t.get("lane"))}</td><td>'
                   + ("made or planned today" if i in shown else f"ready: <code>python -m dub_agent --plan pick {i + 1}</code>")
                   + "</td></tr>" for i, t in enumerate(opts))
    rows += "".join(f'<tr class="dim"><td class="n">{x["rating"]}</td><td>{_e(x["subject"])}</td><td>{_e(x["lane"])}</td><td>{_e(x["why"])}</td></tr>'
                    for x in state.get("lost") or [])
    heat = "".join(f'<tr><td>{_e(h["name"])}</td><td class="n">{h["day"] // 1000}K</td><td class="n">{h["week"] // 1000}K</td><td class="dim">{_e(h["top"])}</td></tr>'
                   for h in state.get("heat") or [])
    made = dt.datetime.fromtimestamp(state["at"])
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Khabar Yaha Waha Ki, {made:%d %b}</title><style>{CSS}</style></head><body><main>
<h1>{made:%A, %d %B}</h1><p class="dim">{k} Short{"" if k == 1 else "s"} ready, {len(opts) + len(state.get("lost") or [])} ideas rated. Watch each one before you upload it.</p>
{"".join(cards) or '<p style="margin-top:24px">No Short today. The table shows why each idea was dropped.</p>'}
<h2>Every idea, best first</h2><div class="scroll"><table><tr><th>Rating</th><th>Idea</th><th>Lane</th><th>What happened</th></tr>{rows}</table></div>
<h2>Hot in Indian gaming</h2><div class="scroll"><table><tr><th>Who / what</th><th>24 hours</th><th>This week</th><th>Biggest Short (a claim, not a fact)</th></tr>{heat}</table></div>
</main><script>{JS}</script></body></html>"""
    p = batch / "DAILY.html"
    p.write_text(page, encoding="utf-8")
    return p
