"""rc13.11.35 A: the CLEAR / PULL decision of features/melee_guard on the frames of real hunts (frames.jsonl: zone.c,
zone.r, char, hits, hp). No game, no pictures.

  python tests/test_rc13_11_35_replay.py [<record dir> ...]

Every frame with a monster in the circle (zone.r round zone.c, feet = box centre + foot_dy, boxes within 45 px of char
dropped) must decide FIGHT on a monster of the zone nearest the leader's feet (rc13.11.36; within 20 px of that: the
nearest to us) - never PULL / STAND. Every frame with no monster in the circle after >= pull_clean_sec clean must allow PULL.
Prints wrong / frames per record; the run fails unless it is 0 everywhere. A record not on this machine is skipped
(the first one is required)."""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.features import melee_guard  # noqa: E402

RECS = ["records_game/mG1RN30H/rc131134_1214_1948/20261214_194817_hunt",
        "records_game/mG1RN30H/rc131133_1213_2144/20261213_232611_hunt",
        "records_game/mG1RN30H/rc131132_1213_1429/20261213_161941_hunt"]
SELF_W, SELF_UP, SELF_DOWN = 30.0, 70.0, 15.0  # rc13.11.38: our body, an ellipse (was a 45 px circle: hid the next tiles)
TIE = 20.0  # melee_guard.TIE_PX
CLEAN = 1.0


def expected_zone(fr):
    """The circle, written apart from melee_guard.zone_mobs (check_record.py still leaves out a 45 px circle round us)."""
    z = fr["zone"]
    c, r, dy, ch = z["c"], z["r"], z.get("foot_dy", 30.0), fr.get("char") or [640, 380]
    out = []
    for h in fr.get("hits") or ():
        sx, sy = h[0] - ch[0], h[1] - (ch[1] + (SELF_DOWN - SELF_UP) / 2)
        if (sx / SELF_W) ** 2 + (sy / ((SELF_UP + SELF_DOWN) / 2)) ** 2 <= 1.0:
            continue
        if math.hypot(h[0] - c[0], h[1] + dy - c[1]) <= r:
            out.append(tuple(h))
    return out


def replay(path):
    frames = [json.loads(x) for x in open(os.path.join(path, "frames.jsonl"), encoding="utf-8") if x.strip()]
    frames = [f for f in frames if (f.get("zone") or {}).get("c") and f.get("char")]
    wrong, n, fights, pulls = [], 0, 0, 0
    clean_t = None
    for fr in frames:
        z, ch, t = fr["zone"], fr["char"], fr["t"]
        mobs = melee_guard.zone_mobs(fr.get("hits"), z["c"], z["r"], ch, z.get("foot_dy", 30.0) / melee_guard.MOB_FOOT_DY)
        want = expected_zone(fr)
        n += 1
        if sorted(p for p, _d in mobs) != sorted(want):
            wrong.append((fr["file"], "zone", want, [p for p, _d in mobs]))
            continue
        clean_t = None if want else (clean_t if clean_t is not None else t)
        dy = z.get("foot_dy", 30.0)
        what, box = melee_guard.decide(mobs, ch, None if clean_t is None else t - clean_t, True, CLEAN)
        if want:
            fights += 1
            lead = {p: math.hypot(p[0] - z["c"][0], p[1] + dy - z["c"][1]) for p in want}
            head = min(lead.values())
            best = min((p for p in want if lead[p] <= head + TIE), key=lambda p: math.hypot(p[0] - ch[0], p[1] - ch[1]))
            if what != "fight" or box != best:
                wrong.append((fr["file"], what, box, best))
        elif clean_t is not None and t - clean_t >= CLEAN:
            pulls += 1
            if what != "pull":
                wrong.append((fr["file"], what, None, "pull"))
    return n, fights, pulls, wrong


def main():
    recs = sys.argv[1:] or RECS
    bad = 0
    for i, rec in enumerate(recs):
        path = rec if os.path.isabs(rec) else os.path.join(ROOT, rec)
        if not os.path.exists(os.path.join(path, "frames.jsonl")):
            print(f"-- {rec}: not on this machine, skipped")
            bad += i == 0 and not sys.argv[1:]
            continue
        n, fights, pulls, wrong = replay(path)
        print(f"-- {rec}: {len(wrong)} wrong / {n} frames (zone monster -> fight: {fights}, clean >= {CLEAN}s -> pull: "
              f"{pulls})")
        for w in wrong[:5]:
            print("    ", w)
        bad += bool(wrong)
    print("OK" if not bad else "FAIL")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
