"""rc13.11.39: units + replay of records_game/mG1RN30H/rc131138_1215_1221/20261215_122124_hunt (json only).

  python tests/test_rc13_11_39.py [<record dir>]

Units: the leader ring order (E4), better_lock keeps a ring lock, the walk point keeps off the leader's feet (E3), a pet
skip follows its box (G), summary kill_next_by / follow_s (F).
Replay (the record has no cursor reads for what was not hovered and no game to click in - what CAN be replayed):
  1. approach_stuck / wall_ban on zone monsters, the far picks (> 60 px), abandoned_alive: the record (before) and the new
     order + zone_stuck_ban_sec on the record's own zone pictures (after); t 330.42 / 332.57 / 336.81 / 431.3 / 441.44:
     when the monster next to the wizard is a candidate again and its rank then.
  F. t 286-312: did the wizard walk, or the knight (the crown slides on screen when WE walk)?
  bosung 4. kill -> next pick: was the next one already standing in the zone >= 0.6 s before the kill (markable)?
A record not on this machine: the units only."""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import melee_guard as mg  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402

REC = "records_game/mG1RN30H/rc131138_1215_1221/20261215_122124_hunt"
MARKS = (330.42, 332.57, 336.81, 431.3, 441.44)
FAILS = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def load(path, name):
    return [json.loads(x) for x in open(os.path.join(path, name), encoding="utf-8") if x.strip()]


# ------------------------------------------------------------------------------------------------------------ units
def units():
    sc = ScanSettings()
    check((sc.zone_stuck_ban_sec, sc.leader_avoid_px, sc.leader_ring_px, sc.pet_skip_sec, sc.mark_n, sc.mark_sec)
          == (1.5, 35, 80, 10.0, 2, 0.3), "settings: defaults 1.5 s / 35 / 80 / 10 s / 2 / 0.3 s")
    char = (640, 380)
    far_side = ((500, 300), 30.0)  # 30 px from the leader's feet, 161 px from us
    our_side = ((600, 360), 62.0)  # 62 px from the leader's feet, 45 px from us
    out = ((700, 380), 120.0)
    old = [p for p, _d in mg.order([far_side, our_side, out], char)]
    new = [p for p, _d in mg.order([far_side, our_side, out], char, ring_px=80)]
    check(old[0] == far_side[0] and new == [our_side[0], far_side[0], out[0]],
          f"E4: within the 80 px ring the nearest us first ({new}), before the ring the leader's nearest ({old[0]})")
    check(mg.better_lock(62.0, [far_side], 60, ring_px=80) is None and mg.better_lock(150.0, [far_side], 60, 80) == far_side[0],
          "E4: no leader switch away from a ring lock; a lock outside the ring still switches")

    # E3: the walk point - the monster's far side is the leader's feet: turned round it, off the avoid circle
    from lineage_auto.features import combat as cb
    lead = types.SimpleNamespace(zone_center=lambda w: (500.0, 330.0))
    c = cb.CombatFeature.__new__(cb.CombatFeature)
    c.ctx = types.SimpleNamespace(state={"melee_guard": True}, account=types.SimpleNamespace(scan=sc))
    c.targeting = types.SimpleNamespace(leader=lead, last_monsters=[], on_player=None)
    c._sword_fighter = lambda: True
    mob = (450.0, 300.0)  # its feet (450, 330): the leader's feet 50 px to its right, between it and us
    p = c._walk_point(char, mob, 1280)
    d_lead = math.hypot(p[0] - 500, p[1] - 330)
    check(p is not None and d_lead >= 35 and math.hypot(p[0] - 450, p[1] - 330) <= 60,
          f"E3: the walk point {tuple(round(x) for x in p)} is {d_lead:.0f} px off the leader's feet, next to the monster")
    lead.zone_center = lambda w: None
    p2 = c._walk_point(char, mob, 1280)
    check(math.hypot(p2[0] - 450, p2[1] - 330) <= 31, f"E3: without a leader the old point ({p2})")

    # G: a pet skip follows its box
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc))
    g.tg = types.SimpleNamespace(leader=types.SimpleNamespace(zone_center=lambda w=None: (500.0, 330.0), point=(500, 225)))
    g.skips = [((0.0, 30.0), 1e12, "no_target", 1), ((100.0, 0.0), 1e12, "wall_ban", 0)]
    g._follow_skips([(530, 320), (610, 300)], 1.0)  # the pet walked 30 px right (feet rel (30, 20))
    check(g.skips[0][0] == (30, 20) and g.skips[1][0] == (100.0, 0.0), f"G: the pet's skip moved with it ({g.skips})")
    check(g.skipped((530, 320)) and g._skip_why((530, 320)) == "no_target", "G: the pet stays skipped where it walked")

    ev = [{"t": 1.0, "kind": "state", "to": "follow"}, {"t": 4.0, "kind": "state", "to": "clear"},
          {"t": 5.0, "kind": "kill_next", "ms": 300, "after": "fight"},
          {"t": 9.0, "kind": "kill_next", "ms": 2500, "after": "follow"}]
    m = hunt_metrics.metrics(ev, 10.0)
    check(m["follow_s"] == 3.0 and m["kill_next_by"]["follow"]["p50"] == 2500 and m["kill_next_by"]["fight"]["n"] == 1,
          f"F: summary follow_s {m['follow_s']}, kill_next_by {m['kill_next_by']}")


# ----------------------------------------------------------------------------------------------------------- replay
def _frame_at(fr, t):
    return max((f for f in fr if f["t"] <= t and (f.get("zone") or {}).get("c")), key=lambda f: f["t"], default=None)


def _mobs(f):
    z = f["zone"]
    return mg.zone_mobs(f["hits"], z["c"], z["r"], f["char"])


def _rel(f, p):
    z = f["zone"]
    return (p[0] - z["c"][0], p[1] + z.get("foot_dy", 30) - z["c"][1])


def replay(ev, fr):
    sc = ScanSettings()
    stuck = [e for e in ev if e["kind"] == "approach_stuck"]
    ends = {round(e["t"], 2): e for e in ev if e["kind"] == "fight_end"}
    # 1a. approach_stuck / wall_ban on zone monsters (the lock's feet in the zone of the picture before)
    zone_stuck = []
    for e in stuck:
        end = next((x for x in ev if x["kind"] == "fight_end" and x["t"] >= e["t"]), None)
        f = _frame_at(fr, e["t"])
        if end and f and end.get("anchor"):
            rel = _rel(f, end["anchor"])
            zone_stuck.append((e["t"], rel, math.hypot(*rel) <= f["zone"]["r"], e.get("mode")))
    n_zone = sum(1 for x in zone_stuck if x[2])
    print(f"   approach_stuck: {len(stuck)} ({n_zone} on a zone monster), modes "
          f"{sorted({x[3] for x in zone_stuck})}; wall_ban skip {ScanSettings().wall_ban_sec} s -> "
          f"{sc.zone_stuck_ban_sec} s for a zone monster")

    # 1b. far picks: the record's own (check_record 5) and the new order on the picture before each pick, with the
    # record's skips (hover_miss / corpse / no_target as read) and wall_ban only while zone_stuck_ban_sec runs
    picks = [e for e in ev if e["kind"] == "target_pick"]
    before = [e for e in picks if e.get("leader_dist", -1) >= 0
              and e["leader_dist"] - e.get("leader_nearest", 0) > sc.leader_switch_px]
    after = []
    for e in picks:
        f = _frame_at(fr, e["t"])
        if f is None:
            continue
        mobs = _mobs(f)
        if not mobs:
            continue
        banned = [x[1] for x in zone_stuck if x[0] <= e["t"] < x[0] + sc.zone_stuck_ban_sec]
        read = [x for x in e.get("skipped") or () if x["why"] in ("hover_miss", "corpse", "no_target")]
        free = [(p, d) for p, d in mobs
                if not any(math.hypot(_rel(f, p)[0] - b[0], _rel(f, p)[1] - b[1]) <= mg.SKIP_PX for b in banned)
                and not any(abs(d - x["lead"]) <= 10 for x in read)]
        if not free:
            continue
        head = mg.order(free, f["char"], ring_px=sc.leader_ring_px)[0][1]
        alive = min(d for _p, d in free)
        if head > sc.leader_ring_px and head - alive > sc.leader_switch_px:
            after.append((e["t"], round(head), round(alive)))
    print(f"   picks > {sc.leader_switch_px} px farther from the leader than the nearest: before {len(before)}, "
          f"after (new order on the record's pictures) {len(after)} {after[:5]}")
    check(len(before) == 10 and len(after) < len(before), "1: far picks fewer with the ring order + the short zone skip")

    # 1c. abandoned_alive and the 5 marks: when is the monster next to the wizard a candidate again
    ab = [e for e in ev if e["kind"] == "abandoned_alive"]
    print(f"   abandoned_alive before: {len(ab)} ({sorted({e['outcome'] for e in ab})}), rel {[e['rel'] for e in ab]}")
    back = []
    for t in MARKS:
        e = next(x for x in picks if abs(x["t"] - t) < 0.05)
        near = min((x for x in e["skipped"] if x["why"] == "wall_ban"), key=lambda x: x["lead"], default=None)
        st = max((x for x in zone_stuck if x[0] <= t), key=lambda x: x[0], default=None)
        if near is None or st is None:
            back.append((t, None, "no wall_ban skip"))
            continue
        again = st[0] + sc.zone_stuck_ban_sec
        later = [f for f in fr if (f.get("zone") or {}).get("c") and again <= f["t"] <= again + 3.0]
        seen = None
        for f in later:
            mobs = _mobs(f)
            hit = [(p, d) for p, d in mobs if math.hypot(_rel(f, p)[0] - st[1][0], _rel(f, p)[1] - st[1][1]) <= 60]
            if hit:
                rank = [p for p, _d in mg.order(mobs, f["char"], ring_px=sc.leader_ring_px)].index(hit[0][0]) + 1
                seen = (round(f["t"] - st[0], 2), rank, round(hit[0][1]))
                break
        back.append((t, round(st[0], 2), seen))
        print(f"   pick t {t}: left {near['lead']} px from the leader (stuck t {st[0]:.2f}); a candidate again at "
              f"+{sc.zone_stuck_ban_sec} s (before +{ScanSettings().wall_ban_sec} s); first picture after: "
              f"{'+%.2f s, rank %d, %d px from the leader' % seen if seen else 'not in the pictures'}")
    ok = [b for b in back if b[2] and b[2][1] == 1]
    print(f"   of the 5: {len(ok)} are the head of the new order in the first picture after the skip "
          f"(pictures ~1/s, so +{sc.zone_stuck_ban_sec} s .. the next picture)")
    check(all(b[1] is not None for b in back), "1: each of the 5 picks followed a zone approach_stuck")
    return dict(stuck=len(stuck), zone_stuck=n_zone, far_before=len(before), far_after=len(after), abandoned=len(ab))


def part_f(ev, fr):
    """t 286-312: the crown on screen against what WE did."""
    seq = [(round(e["t"], 2), e["kind"], e.get("why") or e.get("end") or "") for e in ev
           if 286 <= e["t"] <= 312 and e["kind"] in ("pull_out", "lure_reach", "pull_back", "pull_home", "state")]
    crowns = [(f["t"], tuple(f["zone"]["crown"])) for f in fr if 286 <= f["t"] <= 312 and (f.get("zone") or {}).get("crown")]
    out = next(e for e in ev if e["kind"] == "pull_out" and 290 < e["t"] < 295)
    still = [c for t, c in crowns if 299 <= t <= 305.5]
    moved_still = max(math.hypot(a[0] - b[0], a[1] - b[1]) for a in still for b in still)
    slide = crowns[0][1][0] - min(c[0] for _t, c in crowns)
    print(f"   {seq}")
    print(f"   pull_out t {out['t']} toward {out['target']} ({out['dist']} px, to the RIGHT); the crown slid {slide:.0f} px "
          f"LEFT on screen while we walked out, then stood still {moved_still:.0f} px over t 299-305.5 (we stood: no "
          f"lure_reach in 12.7 s), slid back right on the walk back")
    check(moved_still <= 5 and slide >= 300, "F: the crown moved only with our own walk - the wizard did not walk; "
                                             "leader_steps 15.8-18.7 = the knight 400 px out on its trip")
    # H: the out walk's odometry = the crown's slide on screen (the wizard stood); out_stuck once it slid <= OUT_STUCK_PX
    # for scan.pull_out_stuck_sec (the record's pictures are ~1/s: the turn comes at the first picture past it)
    back = next(e for e in ev if e["kind"] == "pull_back" and e["t"] > out["t"])
    ref, turn, seen = None, None, None
    for t, cr in crowns:
        if not out["t"] <= t <= back["t"]:
            continue
        if ref is None or math.hypot(cr[0] - ref[1][0], cr[1] - ref[1][1]) > mg.OUT_STUCK_PX:
            ref = (t, cr)
        elif t - ref[0] >= ScanSettings().pull_out_stuck_sec:
            # the bot reads every READ_SEC: it turns pull_out_stuck_sec after the first still picture; t = the picture
            # of the record that shows it still that long
            turn, seen = round(ref[0] + ScanSettings().pull_out_stuck_sec, 2), t
            break
    print(f"   H: the walk out stood from t {ref[0] if ref else None}; out_stuck at t {turn} (still in the record's "
          f"picture t {seen if turn else None}; the record turned back at "
          f"{back['t']} why {back['why']}, home {next(e['t'] for e in ev if e['kind'] == 'pull_home' and e['t'] > out['t'])})")
    check(turn is not None and 299.5 <= turn <= 301.5, f"H: the trip of t {out['t']} turns back at about t 300.5 ({turn})")


def part_marks(ev, fr):
    """bosung 4: kill -> next drag; was the next one in the zone >= 0.6 s before the kill?"""
    kills = [e for e in ev if e["kind"] == "fight_end" and e["outcome"] in ("corpse_cursor", "exp_tick", "chat_kill")]
    drags = [e for e in ev if e["kind"] == "drag_chat" and e.get("why") == "first"]
    n = markable = 0
    ms_mark, ms_other = [], []
    for k in kills:
        d = next((x for x in drags if x["t"] > k["t"]), None)
        if d is None or d["t"] - k["t"] > 10:
            continue
        fd = _frame_at(fr, d["t"])
        f0 = max((f for f in fr if (f.get("zone") or {}).get("c") and k["t"] - 2.0 <= f["t"] <= k["t"] - 0.6),
                 key=lambda f: f["t"], default=None)
        if fd is None or f0 is None:
            continue
        n += 1
        rel = _rel(fd, d["target"])
        was = any(math.hypot(_rel(f0, p)[0] - rel[0], _rel(f0, p)[1] - rel[1]) <= 60 for p, _d in _mobs(f0))
        markable += was
        (ms_mark if was else ms_other).append(round(1000 * (d["t"] - k["t"])))
    p90 = lambda v: sorted(v)[int(0.9 * (len(v) - 1))] if v else None  # noqa: E731
    print(f"   kills with a next drag: {n}; the next one stood in the zone >= 0.6 s before the kill: {markable} "
          f"(kill -> drag p90 {p90(ms_mark)} ms; the others p90 {p90(ms_other)} ms)")
    check(n > 0, "bosung 4: counted")
    return dict(kills=n, markable=markable)


def main():
    units()
    rec = sys.argv[1] if sys.argv[1:] else REC
    path = rec if os.path.isabs(rec) else os.path.join(ROOT, rec)
    if os.path.exists(os.path.join(path, "events.jsonl")):
        ev, fr = load(path, "events.jsonl"), load(path, "frames.jsonl")
        print("-- 1. approach_stuck / far picks / abandoned_alive")
        replay(ev, fr)
        print("-- F. t 286-312")
        part_f(ev, fr)
        print("-- bosung 4")
        part_marks(ev, fr)
    else:
        print(f"-- {rec}: not on this machine, skipped")
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
