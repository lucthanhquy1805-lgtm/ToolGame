"""rc12.4 (records_game/m6TSP63T/r235802: elf, 298 s; records_game/mG1RN30H/r235758: prince, 310 s).

1. no party-aware target order (tests/test_rc12_3.py checks targeting has none)
2. elf: a range_walk needs 2 reads in a row of ~2 steps and the minimap must agree; a walk ends that fight and bans
   the monster DRIFT_SKIP_SEC, the hand reach is never cut (r235802: reach_cap 48 -> 30 px, 925 skips)
3. elf: a ring spot is hit by hand (r235802: 8 "no_spell" at 90 px)
4. melee: move_range default 8 (an old saved 5 reads 8 once); stuck on the walk home (r235758 t=118-170: 53 clicks N,
   the crown 6.7 steps N, orcs 50-90 px N of the prince) -> fight the box in the way, no box -> turn 45 / 90 deg,
   then a step back; never gives up; leader_steps logged every 5 s
Run: python tests/test_rc12_4.py
"""
import json
import math
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check, texture  # noqa: E402
from lineage_auto.features.targeting import iso_dist  # noqa: E402
from lineage_auto.config.models import AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import exploration as ex  # noqa: E402
from lineage_auto.features import home_walk as hw  # noqa: E402
from lineage_auto.features.leader import LeaderHome  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.vision import minimap  # noqa: E402
from lineage_auto.vision.drift import drift_steps  # noqa: E402

RG = os.path.join(ROOT, "records_game")
ELF = os.path.join(RG, "m6TSP63T", "r235802")
PRINCE = os.path.join(RG, "mG1RN30H", "r235758")


def img(rec, n):
    return cv2.imread(os.path.join(rec, f"f_{n:05d}.jpg"))


def have(*files):
    if all(os.path.exists(f) for f in files):
        return True
    print(f"skip: {[os.path.relpath(f, ROOT) for f in files if not os.path.exists(f)]} not on this machine")
    return False


def _fight(point, frames, move_range=0, ring=False, cap=4.0):
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.melee_max_sec = move_range, cap
    ctx.account.scan.attack_range_px = 340  # rc13.8: r235802's elf reach, measured
    ctx.frames = list(frames)
    tg = Tg(ctx, point)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    cf.engage_ranged(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR,
                     ring=ring)
    return ctx, cf, tg


def test_crowd_drift_r235802():
    f16, f17 = os.path.join(ELF, "f_00016.jpg"), os.path.join(ELF, "f_00017.jpg")
    if not have(f16, f17):
        return
    a, b = cv2.imread(f16), cv2.imread(f17)
    ground, mm = drift_steps(a, b), minimap.walked_steps(a, b)
    print(f"   f_00016 -> f_00017 (range_walk at t=52.7): ground {ground:.2f} steps, minimap {mm:.2f}")
    check(mm is not None and mm < cb.MM_STILL, "the minimap says nobody walked")
    # the same crowd picture with the play area shifted 3 steps and the minimap left where it is
    shook = a.copy()
    shook[100:700, 300:1200] = a[130:730, 240:1140]
    check(drift_steps(a, shook) >= 2.5, "the ground reads a walk")
    near = (CHAR[0] - 40, CHAR[1] + 40)  # ~57 px, as at t=52.7 / 58.2
    ctx, cf, tg = _fight(near, [a, a, shook, shook, shook, shook])
    check(cf.last_outcome != "range_walk" and not ctx.recorder.kinds("range_walk"),
          f"ground 3 steps, minimap 0: no range_walk ({cf.last_outcome})")
    ctx, cf, tg = _fight(near, [a, a, b, a, b, a, b, a])
    check(not ctx.recorder.kinds("range_walk"), "single reads that come and go: no range_walk")


def test_no_reach_cap():
    walk = [texture()] + [None] * 0
    from test_attack_range import shifted
    base = texture()
    walk = [base] + [shifted(base, 40 * n, -20 * n) for n in range(1, 8)]
    ctx = None
    for x in (240, 210, 180):
        c, cf, tg = _fight((CHAR[0] + x, CHAR[1]), list(walk), move_range=10)
        if ctx is None:
            ctx = c
        check(cf.last_outcome == "range_walk" and tg.blocked == [(CHAR[0] + x, CHAR[1])],
              f"walked at {x} px: that fight ends, that monster banned")
    real = TargetingFeature(c)
    check(not c.recorder.kinds("reach_cap") and not c.state.get("drift_cap_px")
          and real.in_hand_reach((CHAR[0] + 290, CHAR[1]), CHAR),
          "the hand reach is never cut: 290 px still hit (rc13.8: a bow picks within 300 px)")
    check(cb.DRIFT_SKIP_SEC == 10.0, "the walked-to monster is skipped 10 s")


def test_replay_reach_r235802():
    if not have(os.path.join(ELF, "frames.jsonl")):
        return
    from test_rc12_3 import _replay
    r, th = _replay(ELF, "elf", attack_range_px=340)  # rc13.8: the reach is the measured px
    from lineage_auto.features.targeting import hand_reach_px
    check(round(hand_reach_px(17, 1280, r.ctx.account.scan)) == 340, "elf reach 17 steps = 340 px")
    kept = dropped = 0
    for f in r.frames:
        for p in f["hits"]:
            if iso_dist(p, th.CHAR) <= 340:  # rc13.10: the reach is isometric
                bad = r.targeting.out_of_range(tuple(p), th.CHAR)
                kept += not bad
                dropped += bad
    windows = r.fights(ranged=True)
    print(f"   boxes <= 340 px: {kept} targets, {dropped} dropped; {len(windows)} fights")
    check(kept > 0 and dropped == 0, "every box <= 340 px is a target")
    check(not r.ctx.recorder.kinds("reach_cap") and not r.ctx.state.get("drift_cap_px"), "replay: 0 reach_cap")


def test_ring_hand():
    spot = (CHAR[0] + 90, CHAR[1])
    ctx, cf, _tg = _fight(spot, [texture()], ring=True, cap=2.0)
    clicks = [x for x in ctx.input.log if x[0] == "hold"]  # rc13.7: hold + drag
    check(cf.last_outcome != "no_spell" and clicks and ctx.recorder.kinds("melee_attack"),
          f"elf, no attack skill, ring spot at 90 px: shot by hand ({cf.last_outcome}, {len(clicks)} holds)")
    ctx, cf, _tg = _fight((CHAR[0] + 500, CHAR[1]), [texture()], cap=2.0)
    check(cf.last_outcome == "no_spell", "a box past the bow (500 px) with no spell is still no_spell")


def test_move_range_default():
    knight = AccountSettings.from_dict({"character_class": "prince", "scan": {"move_range": 5}})
    check(knight.scan.move_range == 8, "prince saved with the old default 5 -> 8")
    again = AccountSettings.from_dict(knight.to_dict())
    check(again.scan.move_range == 8 and again.scan.move_range_rev == 2, "saved again: 8, rev 2")
    chosen = AccountSettings.from_dict({"character_class": "prince", "scan": {"move_range": 5, "move_range_rev": 2}})
    check(chosen.scan.move_range == 5, "a 5 chosen after rc12.4 stays 5")
    check(ScanSettings().move_range == 8 and AccountSettings.from_dict({"character_class": "knight"}).scan.move_range
          == 8, "new melee config: 8")
    elf = AccountSettings.from_dict({"character_class": "elf", "scan": {"move_range": 5}})
    check(elf.scan.move_range == 5, "a ranged class keeps its value")
    from lineage_auto.config.models import MOVE_RANGES
    check(8 in MOVE_RANGES, "8 is in the Hunt tab list")


def _stuck_session(boxes, move_range=8):
    """r235758 t=118: the prince on f_00099 (crown 6.7 steps N), every click walks nowhere."""
    from lineage_auto.runtime.session import AccountSession
    frame = img(PRINCE, 99)
    ctx = Ctx("prince")
    ctx.account.scan.move_range = move_range
    ctx.frames = [frame]
    ctx.state["offset"] = (0.0, 0.0)
    clock = [1000.0]
    lh = LeaderHome(ctx, clock=lambda: clock[0])
    lh.update(frame, 1280)
    lh.mode = "follow"  # rc13.11.23: standing by a seen leader never walks home - this is the not-standing path
    tg = Tg(ctx, (CHAR[0] + 60, CHAR[1]))
    tg.ctx, tg.leader, tg.minimap, tg.next_points = ctx, lh, None, []
    tg.steps_from_home = types.MethodType(TargetingFeature.steps_from_home, tg)
    tg.step_px = types.MethodType(TargetingFeature.step_px, tg)
    tg.ranged = lambda: False
    tg._detect = lambda rect, char, radius, wait=0.0: (frame, list(boxes), [], [], None)
    tg.from_home = types.MethodType(TargetingFeature.from_home, tg)
    tg.out_of_range = lambda p, char=None, keep=False: tg.from_home(p, CHAR) > move_range * tg.step_px()  # rc12.5 guard
    expl = ex.ExplorationFeature(ctx, targeting=tg)
    dirs = []
    click = ctx.input.click_at

    def walk_click(x, y, settle=0.0):
        click(x, y)
        d = ex.direction_index(x - CHAR[0], y - CHAR[1])
        dirs.append(ex.NAMES[d] if d is not None else "-")
        clock[0] += 0.7
        if len(dirs) >= 14:
            ctx.running = False
    ctx.input.click_at = walk_click
    st = types.SimpleNamespace(ctx=ctx, account=ctx.account, targeting=tg, exploration=expl,
                               lure=types.SimpleNamespace(active=False, home=lambda: None))
    ctx.state["go_home"] = True
    AccountSession._walk_home(st, ctx.rect())
    return ctx, tg, dirs, lh


def test_stuck_mob_block_r235758():
    if not have(os.path.join(PRINCE, "f_00099.jpg"), os.path.join(PRINCE, "frames.jsonl")):
        return
    rows = {json.loads(line)["file"]: json.loads(line) for line in open(os.path.join(PRINCE, "frames.jsonl"),
                                                                       encoding="utf-8")}
    hits = rows["f_00099.jpg"]["hits"]
    near = sorted(round(math.hypot(p[0] - CHAR[0], p[1] - CHAR[1])) for p in hits)[:3]
    print(f"   f_00099: nearest boxes {near} px (the crown N), f_00100: "
          f"{sorted(round(math.hypot(p[0] - CHAR[0], p[1] - CHAR[1])) for p in rows['f_00100.jpg']['hits'])[:3]} px")
    ctx, tg, dirs, lh = _stuck_session(hits)
    fights = ctx.recorder.kinds("home_fight")
    print(f"   move_range 8: clicks {dirs}, home_fight {fights}")
    check(not dirs and fights and fights[0]["why"] == "in_range" and fights[0]["point"][1] < CHAR[1],
          "rc12.5 move_range 8: the orc N of us is inside 8 steps of the crown -> fought before any click")
    # move_range 2: those orcs are out of range of the crown - the rc12.4 unstick finds them as blockers
    ctx, tg, dirs, lh = _stuck_session(hits, move_range=2)
    fights = ctx.recorder.kinds("home_fight")
    print(f"   clicks {dirs}, home_fight {fights}")
    check(abs(lh.steps() - 6.7) < 0.6, f"the crown {lh.steps():.1f} steps away, as in the record")
    check(dirs == ["N"] * hw.STUCK_CLICKS and fights and fights[0]["why"] == "mob_block",
          f"{hw.STUCK_CLICKS} clicks N without a move -> mob_block")
    p = fights[0]["point"]
    check(tg.next_points == [tuple(p)] and p[1] < CHAR[1] and math.hypot(p[0] - CHAR[0], p[1] - CHAR[1]) <= 70,
          f"the orc N of us ({p}) is hovered first")
    check(ctx.state.get("go_home") and ctx.state.get("home_fight"), "the walk goes on after that fight")
    real = TargetingFeature(ctx)
    real.char = CHAR
    check(not real.out_of_range(tuple(p), CHAR), "the blocker is fought wherever the crown is (home_fight)")
    check(ctx.recorder.kinds("go_home_stuck"), "go_home_stuck logged with its cause")


def test_stuck_obstacle_r235758():
    if not have(os.path.join(PRINCE, "f_00099.jpg")):
        return
    ctx, tg, dirs, _lh = _stuck_session([])
    print(f"   clicks {dirs}")
    want = ["N"] * 3 + ["NE", "NE", "NW", "NW", "E", "E", "W", "W", "S"]
    check(dirs[:len(want)] == want, f"no box: N x3, then +-45, +-90 deg 2 clicks each, then a step back: {dirs}")
    check(len(dirs) >= 14 and not ctx.recorder.kinds("home_fight"), "never gives up (stopped by the test)")
    warn = ctx.recorder.kinds("go_home_stuck")
    check(warn and warn[0]["cause"] == "obstacle", f"go_home_stuck obstacle ({len(warn)} in 10 s of clicks)")


def test_turn_that_moves():
    """b) a turn that moves is walked one click more, then straight home again."""
    u = hw.Unstick(clock=lambda: 0.0)
    base = texture()
    from test_attack_range import shifted
    seq = []
    frames = [base, base, base, base, shifted(base, 40, 20), shifted(base, 80, 40), shifted(base, 80, 40)]
    for fr in frames:
        kind, idx = u.step(6.0, fr, 6, [], CHAR, seen=False)
        seq.append(ex.NAMES[idx])
    check(seq == ["N", "N", "N", "NE", "NE", "N", "N"], f"turn NE moved -> one more, then N: {seq}")


def test_leader_steps_log():
    if not have(os.path.join(PRINCE, "f_00099.jpg")):
        return
    ctx = Ctx("prince")
    ctx.account.scan.move_range = 8
    clock = [0.0]
    lh = LeaderHome(ctx, clock=lambda: clock[0])
    frame = img(PRINCE, 99)
    for _ in range(12):
        lh.update(frame, 1280)
        clock[0] += 1.0
    logs = ctx.recorder.kinds("leader_steps")
    check(len(logs) == 3 and all(abs(e["steps"] - 6.7) < 0.6 for e in logs), f"leader_steps every 5 s: {logs}")
    check(len(ctx.recorder.kinds("leader_seen")) == 1, "leader_seen only when the crown (re)appears")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"== {name}")
            fn()
    print("rc12.4 tests OK")


if __name__ == "__main__":
    main()
