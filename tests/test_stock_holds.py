import json
import shutil
import subprocess

import pytest

from scripts import export_site, export_v5, prerender


def scan():
    return {"date": "2027-01-12", "ledger": [
        dict(date="2026-12-30", ticker="X.KQ", lens="swing", index="test", call="Bullish",
             entry_rule="next_close", held_5d="missing <close>", held_since_5d="2027-01-12")
    ]}


def test_stock_estimate_requires_joint_entry_then_local_sessions():
    data = scan()
    row = data["ledger"][0]
    row.pop("held_5d")
    for entry, end in [(None, "2027-01-11"), ("2026-12-23", "2027-01-04")]:
        row["entry_date"] = entry
        stock = export_v5.build_v5(data, {})["stocks"]["X.KQ"]
        assert stock["history"][0]["next_evaluation"] == end
    row["ticker"] = "X.SZ"
    assert not export_v5.build_v5(data, {})["stocks"]["X.SZ"]["history"][0].get("next_evaluation")


def test_hold_in_static_page():
    data = scan()
    track = export_site.build_track(data, False)
    page = prerender.build({"asof": data["date"]}, track)
    assert "2027-01-11" in page and "held since" in page
    for value in ("X.KQ", "2026-12-30", "Swing", "5 day", "missing &lt;close&gt;", "2027-01-12"):
        assert value in page


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node")
def test_stock_history_renders_each_active_hold():
    data = scan()
    data["date"] = "2027-02-05"
    data["ledger"][0].update(held_20d="second reason", held_since_20d="2027-02-01")
    payload = export_v5.build_v5(data, {})
    js = """
    global.window = global;
    global.addEventListener = () => {};
    global.document = {addEventListener() {}};
    global.location = {hash: '#/stock/X.KQ'};
    global.ANSWER = {scoreDate: d => d};
    const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
    global.fetch = async () => ({ok:true, json:async () => data});
    require('./site/v5.js');
    V5.scanDate = data.asof;
    const root = {classList:{add(){},remove(){}},querySelector(){}};
    V5.stock(root, 'X.KQ');
    setImmediate(() => console.log(root.innerHTML));
    """
    page = subprocess.check_output(["node", "-e", js], input=json.dumps(payload), text=True)
    for value in ("5 day", "missing &lt;close&gt;", "2027-01-12", "20 day", "second reason", "2027-02-01"):
        assert value in page
    assert "could not be graded" not in page


def test_overdue_clock_counts_local_sessions():
    data = scan()
    data["date"] = "2027-01-15"
    assert export_site.overdue_ungraded(data) == 0
    data["date"] = "2027-01-19"
    assert export_site.overdue_ungraded(data) == 1
