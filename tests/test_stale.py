"""Stale-scan banner text: site/stale.js run through Node, plus the arb U flag link."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parent.parent / "site"


def note(asof, missed, today):
    js = f"const S=require({json.dumps(str(SITE / 'stale.js'))});" \
         f"console.log(JSON.stringify(S.staleNote({json.dumps(asof)},{json.dumps(missed)},{json.dumps(today)})))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_stale_note_cases():
    assert note("2026-11-24", ["2026-11-25", "2026-11-27"], "2026-12-01") == \
        "Latest scan is 2026-11-24, 7 days old. The scan normally runs every weekday, so newer data is delayed. Scans missed on 2026-11-25, 2026-11-27."
    assert note("2026-11-30", ["2026-12-01"], "2026-12-01") == \
        "Latest scan is 2026-11-30, 1 day old. Scan missed on 2026-12-01."
    assert note("2026-11-24", ["2026-11-25"], "2026-12-01").endswith("Scan missed on 2026-11-25.")
    assert "Latest scan is 2026-01-31, 31 days old." in note("2026-01-31", ["2026-02-02"], "2026-03-03")
    assert note("2026-12-28", ["2026-12-29"], "2027-01-02").startswith("Latest scan is 2026-12-28, 5 days old.")
    assert note(None, ["2026-11-25", "2026-11-27"], "2026-12-01") == "Scans missed on 2026-11-25, 2026-11-27."
    assert note("garbage", ["2026-11-25"], "2026-12-01") == "Scan missed on 2026-11-25."


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_lag_and_history_are_independent():
    for missed in (None, [], "bad", {}, [False, "2026-02-29", ["2026-12-01"]]):
        assert note("2026-12-08", missed, "2026-12-12") == ""
        assert note("2026-12-08", missed, "2026-12-13") == lag("2026-12-08", "2026-12-13")
    gaps = ["2026-12-09", None, "2026-12-10", "2099-01-01"]
    delayed = note("2026-12-08", gaps, "2026-12-13")
    assert delayed.count("Latest scan") == 1 and "delayed" in delayed
    recovered = note("2026-12-14", gaps, "2026-12-14")
    assert "delayed" not in recovered
    for message in (delayed, recovered):
        assert message.endswith("Scans missed on 2026-12-09, 2026-12-10.")


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_delayed_watchdog_cannot_contradict_the_visible_scan():
    missed = ["2026-12-09", "2026-12-09", "2026-12-11", "2026-12-12", "2026-12-13"]
    assert note("2026-12-11", missed, "2026-12-14") == (
        "Latest scan is 2026-12-11, 3 days old. Scan missed on 2026-12-09."
    )
    assert note("2026-12-11", missed[2:], "2026-12-14") == ""
    assert note("2026-12-11", missed[2:], "2026-12-16") == lag("2026-12-11", "2026-12-16")


def lag(asof, today):
    js = f"const S=require({json.dumps(str(SITE / 'stale.js'))});" \
         f"console.log(JSON.stringify(S.lagNote({json.dumps(asof)},{json.dumps(today)})))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_lag_note_only_after_a_long_gap():
    assert lag("2026-12-08", "2026-12-09") == ""
    assert lag("2026-12-04", "2026-12-08") == ""  # Friday scan seen on Tuesday: a long weekend
    assert lag("2026-12-08", "2026-12-13") == "Latest scan is 2026-12-08, 5 days old. The scan normally runs every weekday, so newer data is delayed."
    assert lag("2026-12-08", "2027-01-02").startswith("Latest scan is 2026-12-08, 25 days old.")
    assert lag(None, "2026-12-13") == "" and lag("garbage", "2026-12-13") == ""


def test_app_uses_stale_note():
    app = (SITE / "app.js").read_text()
    assert "may be a day behind" not in app
    assert "STALE.staleNote" in app
    idx = (SITE / "index.html").read_text()
    assert idx.index("stale.js?v=5") < idx.index("app.js?v=")


def test_arb_u_flag_links_to_legend():
    js = (SITE / "arb.js").read_text()
    assert 'href="#arb-legend"' in js and 'aria-label="U: uses an unverified input' in js
    assert 'id="arb-legend"' in (SITE / "arb.html").read_text()


def test_stale_banner_today_is_utc():
    app = (SITE / "app.js").read_text()
    line = next(ln for ln in app.splitlines() if "STALE.staleNote" in ln)
    assert "toISOString().slice(0, 10)" in line
    assert "getFullYear" not in line


def test_arb_u_click_scrolls_to_legend_without_hash():
    js = (SITE / "arb.js").read_text()
    assert 'closest(".arb-u")' in js
    assert "preventDefault" in js
    assert "scrollIntoView" in js
    assert "focus(" in js
    assert 'arb.js?v=3' in (SITE / "arb.html").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_dashboard_and_detail_recovery():
    from datetime import date, datetime, timezone
    from scanner.watchdog import build_report

    dates = [date(2026, 12, 8)]
    late = build_report(dates, datetime(2026, 12, 13, 12, tzinfo=timezone.utc))
    dates.append(date(2026, 12, 14))
    recovered = build_report(dates, datetime(2026, 12, 14, 23, tzinfo=timezone.utc))
    harness = Path(__file__).with_name("scan_recovery.cjs")
    subprocess.run(["node", str(harness), json.dumps([late, recovered])], check=True)
