"""Compare two replays (replay.py): every row x window that reads differently between the old and the new code.
Usage: compare.py OLD.json NEW.json"""
import json, sys
from collections import Counter

old, new = (json.load(open(p)) for p in sys.argv[1:3])
W = ("5d", "20d", "60d")
COST = 2 * 15 / 10000.0  # scanner/record.ROUND_TRIP_COST: the page regrades every stored excess (tracker.regrade)
def grade(d, h):
    if d.get(f"ungradable_{h}"):
        return ("could not be graded", d[f"ungradable_{h}"])
    if d.get(f"hit_{h}") is None:
        return None
    a = d.get(f"alpha_{h}")
    return (bool(d[f"hit_{h}"]) if a is None else a > COST, None if a is None else round(a, 10))
def published(d, h):
    return d.get(f"hit_{h}") is not None or bool(d.get(f"ungradable_{h}"))
kinds, lines = Counter(), []
pub_changed = pcrx = 0
for o, n in zip(old, new):
    assert o["date"] == n["date"]
    om = {tuple(r["key"]): r for r in o["rows"]}
    for r in n["rows"]:
        k = tuple(r["key"]); ro = om[k]
        for h in W:
            go, gn = grade(ro["new"], h), grade(r["new"], h)
            was = published(r["prior"], h)
            if was and gn != grade(r["prior"], h):
                pub_changed += 1
                lines.append(f"PUBLISHED GRADE CHANGED {n['date']} {k} {h}: published {grade(r['prior'], h)} new {gn}")
            if go == gn:
                continue
            if was and gn is not None and go is None:
                kind = "published the night before: old code erases it, new code keeps it"
            elif was and gn is not None and go[0] != gn[0]:
                kind = "published the night before: old code turns hit into miss or back, new code keeps it"
            elif was:
                kind = "published the night before: old code moves the excess return only (same hit), new code keeps it"
            elif gn is None and r["new"].get(f"held_{h}"):
                kind = "not yet published: new code holds it (" + r["new"][f"held_{h}"].split(" on ")[0] + ")"
            elif gn is None:
                kind = "not yet published: new code gives no grade tonight"
            elif go is None:
                kind = "not yet published: new code grades it, old code did not"
            else:
                kind = "not yet published: both grade it, differently"
            kinds[kind] += 1
            pcrx += k[1] == "PCRX"
            lines.append(f"{n['date']} {k[0]} {k[1]} {k[2]} {h}: old {go} new {gn} [{kind}]")
        if r["new"].get("entry_date") != ro["new"].get("entry_date"):
            kinds["entry date differs"] += 1
            lines.append(f"{n['date']} {k} entry: old {ro['new'].get('entry_date')} new {r['new'].get('entry_date')}")
drift = [abs(go[1] - gn[1]) for o, n in zip(old, new) for ro, r in zip(o["rows"], n["rows"]) for h in W
         if published(r["prior"], h) and (go := grade(ro["new"], h)) and (gn := grade(r["new"], h)) and go[1] is not None and gn[1] is not None and go[0] == gn[0]]
print("nights:", len(new))
if drift:
    drift.sort()
    print(f"same-hit excess moves: n={len(drift)}, median {drift[len(drift)//2]:.6f}, max {drift[-1]:.6f} (excess as a share)")
print("published windows whose grade the new code changes:", pub_changed)
print("differing row x window, PCRX among them:", pcrx)
for k, v in kinds.most_common():
    print(f"  {v:5d}  {k}")
print()
print("\n".join(lines))
