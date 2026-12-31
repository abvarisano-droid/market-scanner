import sys, subprocess, json
sys.path.insert(0, sys.argv[1])
from datetime import date, datetime, timezone
from scanner import watchdog as w
D = date(2026, 12, 30)
class R:
    def __init__(s, rc, out=""): s.returncode, s.stdout, s.stderr = rc, out, ""
def jq(answer):  # what gh would print after applying the --jq filter to `answer`
    p = subprocess.run(["jq", "-r", "map(select(.isCrossRepository == false)) | .[0].number // empty"], input=answer, capture_output=True, text=True)
    return R(p.returncode and 1, p.stdout)
def fake(*answers):
    seq = list(answers); calls = []
    def run(cmd, **k):
        calls.append(cmd[:2])
        if cmd[0] == "git": return R(0, "abc\trefs/heads/bot/daily-scan-2026-12-30\n")
        a = seq.pop(0)
        if isinstance(a, BaseException): raise a
        return a
    return run, calls
cases = {
 "own PR open": [jq('[{"number":5,"isCrossRepository":false}]')],
 "fork PR only": [jq('[{"number":9,"isCrossRepository":true}]')],
 "fork first, own second": [jq('[{"number":9,"isCrossRepository":true},{"number":5,"isCrossRepository":false}]')],
 "empty answer []": [jq('[]')],
 "empty stdout rc0": [R(0, "")],
 "field missing (old gh)": [jq('[{"number":5}]')],
 "broken JSON (gh rc1) twice": [R(1), R(1)],
 "rate limit then ok": [R(1, ""), jq('[{"number":5,"isCrossRepository":false}]')],
 "rate limit twice": [R(1), R(1)],
 "timeout twice": [subprocess.TimeoutExpired("gh", 30), subprocess.TimeoutExpired("gh", 30)],
}
for name, a in cases.items():
    run, calls = fake(*a)
    print(f"{name:28s} -> {w.scan_branch_state(D, run=run):9s} gh calls={sum(c[0]=='gh' for c in calls)}")
now = datetime(2026, 12, 31, 3, 47, tzinfo=timezone.utc)
print("market date at backup cron 03:47 UTC Thu:", w.market_date(now))
print("need_scan, S already on main:", w.need_scan([D], now, branch_exists=lambda d: False))
print("need_scan, S missing, branch pending:", w.need_scan([date(2026,12,29)], now, branch_exists=lambda d: True))
print("need_scan, S missing, lookup failed:", w.need_scan([date(2026,12,29)], now, branch_exists=lambda d: False))
