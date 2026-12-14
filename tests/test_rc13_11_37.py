"""rc13.11.37: replay of records_game/mG1RN30H/rc131136_1214_2119 (json only) - every approach_stuck of a drag (17, rule
odometry: "we did not move for 1.5-1.7s") through combat.drag_stall: a feet distance past melee_reach_px = "walk" (ground
clicks to it), within it = "redrag" (t 38.73: feet 55, reach 110) - none is dropped any more.

  python tests/test_rc13_11_37.py [<record dir>]

A record not on this machine is skipped (exit 0)."""
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.features import combat  # noqa: E402

REC = "records_game/mG1RN30H/rc131136_1214_2119"


def main():
    rec = sys.argv[1] if sys.argv[1:] else REC
    path = rec if os.path.isabs(rec) else os.path.join(ROOT, rec)
    if not os.path.exists(os.path.join(path, "events.jsonl")):
        print(f"-- {rec}: not on this machine, skipped")
        return 0
    ev = [json.loads(x) for x in open(os.path.join(path, "events.jsonl"), encoding="utf-8") if x.strip()]
    cases = [e for e in ev if e["kind"] == "approach_stuck" and e.get("mode") == "drag"]
    acts = Counter()
    fails = []
    for e in cases:
        a = combat.drag_stall(e["foot"], e["reach"])
        acts[a] += 1
        print(f"   t {e['t']:7.2f}  feet {e['foot']:4d} px  reach {e['reach']}  still {e['s']:.2f} s  -> {a}")
        if a not in ("walk", "redrag") or (e["s"] < combat.DRAG_STILL_SEC):
            fails.append(e["t"])
    t3873 = next((combat.drag_stall(e["foot"], e["reach"]) for e in cases if abs(e["t"] - 38.73) < 0.05), None)
    print(f"   dropped before: {len(cases)}  after: {len(fails)}  ({dict(acts)})")
    ok = len(cases) == 17 and not fails and t3873 == "redrag" and acts["walk"] == 15
    print(("ok   " if ok else "FAIL ") + f"17 drag approach_stuck -> 15 walk + 2 redrag (t 38.73, 141.77), 0 dropped (t 38.73: {t3873})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
