"""Prerender the Today shell into site/index.html from site/data/summary.json and track.json only.

Two blocks are filled between markers: the freshness badge (<!--prerender-badge:...-->) and the Today view
inside #app (<!--prerender:...-->). Every number, name and date comes from the data files. A field that is
missing is omitted, never guessed. Run by scripts/export_site.py after each scan; also runnable alone:
    python3 scripts/prerender.py
"""
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner import record

SITE = Path(__file__).resolve().parent.parent / "site"
HZ = (("mispricing", "Mispricing"), ("swing", "Swing"), ("short_term", "Short-term"))
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ICON_CLOCK = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>'


def esc(x):
    return html.escape(str(x), quote=True)


def parse(s):
    try:
        return dt.date.fromisoformat(s) if isinstance(s, str) else None
    except ValueError:
        return None


def long_date(s, weekday=True):
    d = parse(s)
    if not d:
        return ""
    core = f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    return f"{DAYS[d.weekday()]} {core}" if weekday else core


def n(v):
    return f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else None


def g(v):
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def badge(summary, today=None):
    """The static freshness badge: the date only. A built page cannot age, so Fresh or Stale is added by app.js showBadge()."""
    asof = summary.get("asof")
    label = long_date(asof)
    if not label:
        return ""
    return (f'<p id="asofbadge" class="asofbadge" role="status" data-asof="{esc(asof)}">{ICON_CLOCK}'
            f'<span>Daily scan · Data as of <time datetime="{esc(asof)}">{esc(label)}</time></span></p>')


def kpis(summary):
    f = summary.get("funnel") or {}
    m = f.get("mispricing") or {}
    out = []
    uni, passed = m.get("universe"), m.get("passed_checks")
    if n(uni):
        out.append(("Universe", n(uni), "stocks from the index lists"))
    if n(passed):
        out.append(("Passed", n(passed), "data checks"))
    drop = {k: v for k, v in (summary.get("dropped") or {}).items() if isinstance(v, int) and v > 0}
    if isinstance(uni, int) and isinstance(passed, int) and uni >= passed:
        reasons = ", ".join(f"{v:,} {k}" for k, v in sorted(drop.items(), key=lambda kv: -kv[1]))
        out.append(("Dropped", n(uni - passed), reasons or "no reason split in the data"))
    idx = (f.get("baskets") or {}).get("index_levels")
    if n(idx):
        out.append(("Indexes", n(idx), "scanned"))
    return out


def stale_notes(summary):
    out = []
    inc = summary.get("incomplete")
    note = inc.get("note") if isinstance(inc, dict) else None
    if isinstance(note, str) and note:
        out.append(f'<p class="note incnote" role="status">{esc(note)}</p>')
    for x in summary.get("dropped_baskets") or []:  # word for word the sentence of dropNote() in site/app.js
        uni = (((summary.get("funnel") or {}).get("mispricing")) or {}).get("universe")
        count = f"{uni:,} stock{'' if uni == 1 else 's'}" if n(uni) else "count unknown"
        out.append(f'<p class="note dropnote" role="status">{esc(x.get("name"))} had no usable stocks on '
                   f'{esc(x.get("date"))}, this scan ran without it ({count} in the scan).</p>')
    for x in summary.get("universe_fallbacks") or []:
        if not x.get("stale") or not x.get("name"):
            continue
        since = long_date(x.get("asof"), weekday=False)
        count = n(x.get("count"))
        out.append(
            f'<p class="note fbnote stale-note" role="status"><b>Stale:</b> {esc(x["name"])} used a saved list'
            + (f" from {esc(since)}" if since else "") + (f" ({count} stocks)" if count else "")
            + " because the live list was unavailable.</p>")
    return "".join(out)


def table(summary, key, name, asof_label):
    rows = ((summary.get("horizons") or {}).get(key) or {}).get("top_bull") or []
    body = []
    for r in rows[:10]:
        t, sc = r.get("ticker"), g(r.get("score"))
        if not t or sc is None:
            continue
        cells = [f'<td class="tk"><a href="#/stock/{esc(t)}">{esc(t)}</a></td>', f'<td class="num">{sc}</td>',
                 f"<td>{esc(r.get('name') or '')}</td>", f"<td>{esc(r.get('index') or '')}</td>",
                 '<td><span class="pos">&#9650; Bullish</span></td>']
        body.append("<tr>" + "".join(cells) + "</tr>")
    if not body:
        return ""
    head = '<tr><th>Ticker</th><th class="num">Score</th><th>Name</th><th>Index</th><th>Direction</th></tr>'
    return (f'<section class="pr-setups"><h2>{name}: top bullish setups</h2>'
            + (f'<p class="label">As of {esc(asof_label)}</p>' if asof_label else "")
            + f'<div class="tw" tabindex="0" role="region" aria-label="{name} top bullish setups"><table><thead>{head}</thead>'
            f"<tbody>\n{chr(10).join(body)}\n</tbody></table></div></section>")


def track_snapshot(track):
    """The record in one short line per view. Ranges, average excess and ungraded calls stand on the track page (site/app.js)."""
    out = []
    for key, name in HZ:
        w = (((track.get("by_lens") or {}).get(key) or {}).get("windows") or {}).get("20") or {}
        hits, bets = n(w.get("hits")), n(w.get("graded"))
        graded, misses = w.get("hit_rate_pct"), w.get("hit_rate_if_misses_pct")
        count = w.get("ungradable", 0)
        if not (hits and bets and n(count)) or any(v is not None and g(v) is None for v in (graded, misses)):
            continue
        rate, note = record.rate_display(graded, misses, count)
        if note:
            sample = f" {hits} of {bets} graded bets beat the S&amp;P 500 after costs." if w.get("graded") else ""
            out.append(f"{name} calls, 20 trading days: {rate} <small>{note}</small>.{sample}")
        elif graded is not None and w.get("graded"):
            out.append(f"{name} calls, 20 trading days: {hits} of {bets} beat the S&amp;P 500 after costs, {rate}.")
    if not out:
        return ""
    return ('<section class="pr-track"><h2>Track record</h2><ul>' + "".join(f"<li>{x}</li>" for x in out) + "</ul>"
            '<p>Too early to tell skill from luck. <a href="#/track">How we count</a></p></section>')


def build(summary, track, today=None):
    """HTML for the Today view, or "" when the data has no usable as-of date."""
    label = long_date(summary.get("asof"))
    if not label:
        return ""
    f = summary.get("funnel") or {}
    m = f.get("mispricing") or {}
    parts = ['<section class="pr" data-prerender><h1>Today</h1>']
    uni, passed = n(m.get("universe")), n(m.get("passed_checks"))
    if uni and passed:
        parts.append(f'<p class="answerline">{passed} of {uni} stocks passed the data checks.</p>')
    else:
        parts.append(f'<p class="pr-asof">Data as of {esc(label)}</p>')
    shown = [x for x in summary.get("universe_fallbacks") or [] if x.get("stale") and x.get("name")]
    snapshot = json.dumps(shown, ensure_ascii=False, separators=(",", ":"))
    parts.append(f'<div data-scan-notes="{esc(snapshot)}">' + stale_notes(summary) + "</div>")
    k = kpis(summary)
    if k:
        parts.append('<dl class="metrics" aria-label="Scan at a glance">' + "".join(
            f'<div><dt>{a}</dt><dd><span class="mv">{b}</span><span class="mc">{esc(c)}</span></dd></div>' for a, b, c in k) + "</dl>")
    # empty on purpose: terminal.css reserves the height, terminal.js fills it after load
    parts.append('<div class="tmhost" id="tmhost"></div>')
    for key, name in HZ:
        parts.append(table(summary, key, name, label))
    parts.append(track_snapshot(track or {}))
    holds = []
    for h in (track or {}).get("held") or []:
        since = f' since {esc(h["since"])}' if h.get("since") else ""
        expected = f' Expected close {esc(h["expected"])}.' if h.get("expected") else ""
        holds.append(f'<li>{esc(h["ticker"])} {esc(dict(HZ).get(h["lens"], h["lens"]))} '
                     f'call of {esc(h["date"])}, {esc(h["window"])} day window held{since}. '
                     f'{esc(h["reason"])}.{expected}</li>')
    if holds:
        parts.append('<noscript><h2>Calls on hold</h2><ul>' + "\n".join(holds) + '</ul></noscript>')
    parts.append('<noscript><p class="note">The interactive scan, lookup and charts need JavaScript. '
                 "The figures above are the latest saved scan.</p></noscript></section>")
    return "\n".join(p for p in parts if p)


def _swap(text, name, new):
    """Marker lines and the content each sit on their own lines, so a daily change is a small merge."""
    pat = re.compile(rf"^<!--{name}:start-->\n.*?\n<!--{name}:end-->$", re.S | re.M)
    if not pat.search(text):
        raise ValueError(f"markers {name} not found on their own lines in index.html")
    return pat.sub(lambda m: f"<!--{name}:start-->\n{new}\n<!--{name}:end-->", text, count=1)


def fill(page, summary, track, today=None):
    if summary.get("sample") or not build(summary, track):
        return page
    page = _swap(page, "prerender-badge", badge(summary, today))
    return _swap(page, "prerender", build(summary, track))


def run(site_dir=SITE, today=None):
    site = Path(site_dir)
    summary = json.loads((site / "data" / "summary.json").read_text())
    tpath = site / "data" / "track.json"
    track = json.loads(tpath.read_text()) if tpath.exists() else {}
    page = (site / "index.html").read_text()
    new = fill(page, summary, track, today)
    if new != page:
        (site / "index.html").write_text(new)
    return new != page


if __name__ == "__main__":
    print("index.html updated" if run() else "index.html already current")
    sys.exit(0)
