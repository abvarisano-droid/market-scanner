"""String-level checks on the lookup() function in site/app.js (no browser)."""
from pathlib import Path

APP_JS = (Path(__file__).resolve().parent.parent / "site" / "app.js").read_text(encoding="utf-8")

START = "function lookup(sym) {"
END = "function scrollRegion("


def lookup_body():
    start = APP_JS.index(START)
    end = APP_JS.index(END, start)
    return APP_JS[start:end]


def listener_segment(body, event):
    marker = f'addEventListener("{event}"'
    idx = body.index(marker)
    return body[idx:body.index("});", idx) + 3]


def test_submit_path_shows_type_a_ticker_hint():
    body = lookup_body()
    submit = listener_segment(body, "submit")
    assert "trim()" in submit
    assert "'<p class=\"note\">Type a ticker first.</p>'" in submit


def test_input_path_does_not_show_hint():
    body = lookup_body()
    assert "Type a ticker first." not in listener_segment(body, "input")


def test_sparkline_has_explanatory_note():
    body = lookup_body()
    assert "Last 60 closes. The full 3-year chart and price tiles are drawn only for tickers the scan has called." in body
    assert "V5.chartBox(v)" in body


def test_missing_price_history_message():
    body = lookup_body()
    assert "No price history for this ticker in the latest scan." in body
    assert "r.spark.length >= 2" in body
