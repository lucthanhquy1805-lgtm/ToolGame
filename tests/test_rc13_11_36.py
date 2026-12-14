"""rc13.11.36: the three replays on the real hunt records_game/mG1RN30H/rc131135_1214_2000/20261214_215233_hunt (json
only, no game, no pictures).

  python tests/test_rc13_11_36.py [<record dir>]

1. BACK (prompt_rc13_11_36): frames t 322.6-338.9 (the trip that walked home 16.3 s past 1-4 zone monsters) through
   melee_guard.back_end - the first frame with a monster in the circle while we stand in it (t ~324, 165 px) must
   end the trip ("zone_fight").
2. LEFT ALIVE (bosung): every non-kill fight_end whose anchor still has a box within 40 px in the frame ~2 s later
   (abandoned_alive, before) - then the same endings under the rc13.11.36 guard rules (after): cap only at the hard
   cap, approach_stuck only after approach_stuck_sec (+ DRAG_START_SEC for a drag) without our own move, no_sword_lock
   never, gone only after lock_lost_sec without a box. A "lock lost while walking" carries no lost time: it is still
   counted as left when the whole fight lasted lock_lost_sec or more (an upper bound, so "after" may be too high).
   Required: the 5 "hard cap 8s" and every approach_stuck with its box 0-16 px later are kept.
3. ORDER (bosung2): every guard target_pick with >= 2 monsters in the zone of the frame before it - the picked box
   (matched by its distance to us) against the one nearest the leader's feet: wrong = > 30 px farther (before); the
   new melee_guard.order head against the nearest (after, 20 px tie allowed) must be 0 wrong.
A record not on this machine is skipped (exit 0)."""
import bisect
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat, melee_guard  # noqa: E402

REC = "records_game/mG1RN30H/rc131135_1214_2000/20261214_215233_hunt"
FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def load(path, name):
    return [json.loads(x) for x in open(os.path.join(path, name), encoding="utf-8") if x.strip()]


def mobs_of(fr):
    z = fr["zone"]
    return melee_guard.zone_mobs(fr.get("hits"), z["c"], z["r"], fr["char"], z.get("foot_dy", 30.0) / melee_guard.MOB_FOOT_DY)


def back(frames):
    seg = [f for f in frames if 322.6 <= f["t"] <= 338.9 and (f.get("zone") or {}).get("c")]
    first = None
    for fr in seg:
        z, ch = fr["zone"], fr["char"]
        mobs = mobs_of(fr)
        d = math.hypot(ch[0] - z["c"][0], ch[1] - z["c"][1])
        end = melee_guard.back_end(mobs, ch, z["c"], z["r"])
        print(f"   t {fr['t']:7.2f}  zone monsters {len(mobs)}  us {d:4.0f} px from the leader's feet  -> {end or 'walk on'}")
        if end and first is None:
            first = (fr["t"], round(d))
    check(first is not None and first[0] <= 325.0 and first[1] <= 250,
          f"1. BACK: the trip ends for the zone fight at the first frame in the zone ({first})")
    return first


def left_alive(events, frames):
    sc = ScanSettings()
    lost, stuck, cap = sc.lock_lost_sec, sc.approach_stuck_sec, sc.melee_hard_cap_sec
    ts = [f["t"] for f in frames]
    before, after, need = [], [], []
    for e in events:
        if e["kind"] != "fight_end" or e["outcome"] in combat.KILL_OUTCOMES or not e.get("anchor"):
            continue
        i = bisect.bisect_left(ts, e["t"] + 2.0)
        fr = min((frames[j] for j in (i - 1, i) if 0 <= j < len(frames)), key=lambda f: abs(f["t"] - e["t"] - 2.0),
                 default=None)
        a = e["anchor"]
        near = (min((math.hypot(h[0] - a[0], h[1] - a[1]) for h in fr.get("hits") or ()), default=999)
                if fr is not None and abs(fr["t"] - e["t"] - 2.0) <= 1.2 else 999)  # frames are ~1 Hz
        out, s, detail = e["outcome"], e.get("seconds") or 0.0, e.get("detail") or ""
        m = re.search(r"for ([\d.]+)s|box gone ([\d.]+)s", detail)
        held = float(next(g for g in m.groups() if g)) if m else None
        drag = "walked" not in detail
        if out == "cap":
            still = s >= cap
        elif out == "approach_stuck":
            still = held is not None and held >= stuck + (combat.DRAG_START_SEC if drag else 0.0)
        elif out == "no_sword_lock":
            still = False
        elif out == "gone":
            still = (held if held is not None else s) >= lost
        else:
            still = True
        if out == "cap" or (out == "approach_stuck" and near <= 16):
            need.append((e["t"], out, still))  # the rule, whatever the frame shows
        if near > melee_guard.ABANDON_PX:
            continue
        before.append((e["t"], out, round(near)))
        if still:
            after.append((e["t"], out, round(near)))
    print(f"   before: {len(before)} left alive (box within {melee_guard.ABANDON_PX} px 2 s later): "
          f"{sorted({o for _t, o, _n in before})}")
    for x in before:
        print("     ", x, "-> still left" if x in after else "-> kept")
    print(f"   after: {len(after)} {after}")
    caps = [x for x in need if x[1] == "cap"]
    check(len(caps) == 5 and not any(x[2] for x in caps), f"2. the 5 'hard cap 8s' fights are kept ({caps})")
    stucks = [x for x in need if x[1] == "approach_stuck"]
    check(stucks and not any(x[2] for x in stucks), f"2. every approach_stuck with its box 0-16 px later is kept "
                                                    f"({len(stucks)})")
    return len(before), len(after)


def order(events, frames):
    ts = [f["t"] for f in frames]
    n = wrong_before = wrong_after = 0
    for e in events:
        if e["kind"] != "target_pick" or e.get("via") != "guard":
            continue
        i = bisect.bisect_right(ts, e["t"]) - 1
        if i < 0 or not (frames[i].get("zone") or {}).get("c"):
            continue
        fr = frames[i]
        mobs = mobs_of(fr)
        if len(mobs) < 2:
            continue
        n += 1
        ch = fr["char"]
        best = min(d for _p, d in mobs)
        picked = min(mobs, key=lambda m: abs(math.hypot(m[0][0] - ch[0], m[0][1] - ch[1]) - e["dist"]))
        wrong_before += picked[1] > best + 30
        head = melee_guard.order(mobs, ch)[0]
        wrong_after += head[1] > best + melee_guard.TIE_PX
    print(f"   {n} picks with >= 2 monsters in the zone: wrong (> 30 px farther from the leader than the nearest) "
          f"before {wrong_before}, after {wrong_after}")
    check(wrong_after == 0, f"3. ORDER: melee_guard.order takes the one nearest the leader ({wrong_after} wrong of {n})")
    return n, wrong_before, wrong_after


def main():
    rec = sys.argv[1] if sys.argv[1:] else REC
    path = rec if os.path.isabs(rec) else os.path.join(ROOT, rec)
    if not os.path.exists(os.path.join(path, "frames.jsonl")):
        print(f"-- {rec}: not on this machine, skipped")
        return 0
    events = load(path, "events.jsonl")
    frames = [f for f in load(path, "frames.jsonl") if f.get("char")]
    print("-- 1. BACK t 322.6-338.9")
    back(frames)
    print("-- 2. LEFT ALIVE")
    left_alive(events, [f for f in frames if f.get("hits") is not None])
    print("-- 3. ORDER")
    order(events, [f for f in frames if f.get("zone")])
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
