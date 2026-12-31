"""The ten foreign-calendar paths of scripts/audit_calendar.py publish no wrong grade and never wait unheld."""
from scripts import audit_calendar


def test_no_wrong_grade_and_no_unheld_wait():
    table = audit_calendar.run()
    assert len(table) == 10
    assert {k: (r["wrong"], r["waiting"]) for k, r in table.items()} == {k: (0, 0) for k in table}
    assert table["shenzhen_no_calendar"]["final"] == "UUU" and "Shenzhen" in table["shenzhen_no_calendar"]["reason"]
    assert table["tokyo_lost_session"]["final"] == "UUU"
    assert table["tokyo_calendar_end"]["final"][-1] == "U"
    assert audit_calendar.half_day_marks() == {"F.HK": True, "G.L": False, "AAPL": False}
