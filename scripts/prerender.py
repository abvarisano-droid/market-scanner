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

SITE = Path(__file__).resolve().parent.parent / "site"
STALE_AFTER_DAYS = 4  # same rule as site/answer.js badge(): a long weekend is 4
HZ = (("mispricing", "Mispricing"), ("swing", "Swing"), ("short_term", "Short-term"))
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ICON_OK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>'
ICON_WARN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4l9 16H3z"/><path d="M12 10v5M12 17.5v.5"/></svg>'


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
    """The persistent freshness badge. Words carry the state (Fresh or Stale), never colour alone."""
    asof = summary.get("asof")
    label = long_date(asof)
    if not label:
        return ""
    today = today or dt.date.today()
    age = (today - parse(asof)).days
    stale = age > STALE_AFTER_DAYS
    word = f"Stale, {age} days old" if stale else "Fresh"
    return (f'<p id="asofbadge" class="asofbadge{" stale" if stale else ""}" role="status" data-asof="{esc(asof)}">'
            f'{ICON_WARN if stale else ICON_OK}<span>Data as of <time datetime="{esc(asof)}">{esc(label)}</time> &middot; {word}</span></p>')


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
        cells = [f'<td class="tk"><a href="#/stock/{esc(t)}">{esc(t)}</a></td>', f"<td>{esc(r.get('name') or '')}</td>",
                 f"<td>{esc(r.get('index') or '')}</td>", f'<td class="num">{sc}</td>',
                 '<td><span class="pos">&#9650; Bullish</span></td>']
        body.append("<tr>" + "".join(cells) + "</tr>")
    if not body:
        return ""
    head = "<tr><th>Ticker</th><th>Name</th><th>Index</th><th>Score</th><th>Direction</th></tr>"
    return (f'<section class="pr-setups"><h2>{name}: top bullish setups</h2>'
            + (f'<p class="label">As of {esc(asof_label)}</p>' if asof_label else "")
            + f'<div class="tw" tabindex="0" role="region" aria-label="{name} top bullish setups"><table><thead>{head}</thead>'
            f"<tbody>{''.join(body)}</tbody></table></div></section>")


def track_snapshot(track):
    out = []
    logged = n(track.get("calls_logged"))
    since = long_date(track.get("first_logged"), weekday=False)
    if logged:
        out.append(f"{logged} calls logged" + (f" since {esc(since)}" if since else "") + ".")
    for key, name in HZ:
        w = (((track.get("by_lens") or {}).get(key) or {}).get("windows") or {}).get("20") or {}
        graded, hit, exc = n(w.get("graded")), g(w.get("hit_rate_pct")), w.get("avg_excess_pct")
        if graded and hit is not None and w.get("graded"):
            line = f"{name}, 20 trading days: {hit}% hit rate over {graded} graded calls"
            if isinstance(exc, (int, float)):
                line += f", average excess {exc:+g}% vs the S&amp;P 500"
            out.append(line + ".")
    if not out:
        return ""
    note = track.get("note")
    return ('<section class="pr-track"><h2>Track record</h2><ul>' + "".join(f"<li>{x}</li>" for x in out) + "</ul>"
            + (f'<p class="note">{esc(note)}</p>' if note else "")
            + '<p><a class="btn" href="#/track">See the full track record</a></p></section>')


def build(summary, track, today=None):
    """HTML for the Today view, or "" when the data has no usable as-of date."""
    label = long_date(summary.get("asof"))
    if not label:
        return ""
    f = summary.get("funnel") or {}
    m = f.get("mispricing") or {}
    parts = [f'<section class="pr" data-prerender><h1>Today</h1><p class="pr-asof">Data as of {esc(label)}</p>']
    uni, passed = n(m.get("universe")), n(m.get("passed_checks"))
    if uni and passed:
        parts.append(f'<p class="answerline">On {esc(label)} the scan covered {uni} stocks and {passed} passed the data checks.</p>')
    parts.append(stale_notes(summary))
    k = kpis(summary)
    if k:
        parts.append('<dl class="metrics" aria-label="Scan at a glance">' + "".join(
            f'<div><dt>{a}</dt><dd><span class="mv">{b}</span><span class="mc">{esc(c)}</span></dd></div>' for a, b, c in k) + "</dl>")
    for key, name in HZ:
        parts.append(table(summary, key, name, label))
    parts.append(track_snapshot(track or {}))
    parts.append('<noscript><p class="note">The interactive scan, lookup and charts need JavaScript. '
                 "The figures above are the latest saved scan.</p></noscript></section>")
    return "".join(parts)


def _swap(text, name, new):
    pat = re.compile(rf"(<!--{name}:start-->).*?(<!--{name}:end-->)", re.S)
    if not pat.search(text):
        raise ValueError(f"markers {name} not found in index.html")
    return pat.sub(lambda m: m.group(1) + new + m.group(2), text, count=1)


def fill(page, summary, track, today=None):
    if not build(summary, track):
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
