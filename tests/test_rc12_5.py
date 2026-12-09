"""rc12.5 (rc12.4 field records: elf m6TSP63T/20261130_020425 + 020812, prince mG1RN30H/20261130_020417 + 021013).

A. elf, move_range 0 = never a step: the cursor is read again right before every hand click (ground = no click);
   BRAKE_SEC after a click a walk that started is stopped on our own feet (event brake); off the Start spot by
   1 step when idle = one short click back onto it; the real bow reach from the records (tests/bow_range.py);
   a chat "out of arrows" line stops the hand attack.
B. prince: the leader's crown on SCREEN (over its HP bar) when the minimap one hides under our arrow; none seen
   right after a read <= 3 steps = beside us; else the last position + odometry, else move_range around us;
   home clicks as long as the way home, E then W = there; a monster inside move_range on the way = fight first.
Run: python tests/test_rc12_5.py
"""
import glob
import json
import math
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check, shifted, texture  # noqa: E402
import bow_range  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import exploration as ex  # noqa: E402
from lineage_auto.features import leader as ld  # noqa: E402
from lineage_auto.features.leader import LeaderHome  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.vision import minimap, party_minimap, party_screen  # noqa: E402

RG = os.path.join(ROOT, "records_game")
ELF = os.path.join(RG, "m6TSP63T", "20261130_020425_hunt")
PRINCE_A = os.path.join(RG, "mG1RN30H", "20261130_020417_hunt")
PRINCE_B = os.path.join(RG, "mG1RN30H", "20261130_021013_hunt")


def img(rec, n):
    return cv2.imread(os.path.join(rec, f"f_{n:05d}.jpg"))


def have(*files):
    if all(os.path.exists(f) for f in files):
        return True
    print(f"skip: {[os.path.relpath(f, ROOT) for f in files if not os.path.exists(f)]} not on this machine")
    return False


def _fight(point, frames, cursor, cap=3.0):
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.melee_max_sec = 0, cap
    ctx.frames = list(frames)
    tg = Tg(ctx, point)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(cursor)
    cf.engage_ranged(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    clicks = [x for x in ctx.input.log if x[0] == "hold"]  # rc13.7: the hand attack is a hold + drag
    return ctx, cf, tg, clicks


def test_no_click_off_the_sword():
    """A1: the hover saw the sword, the read right before the click sees the ground (the monster died) -> no click."""
    if not have(os.path.join(ELF, "f_00001.jpg")):
        return
    reads = iter(["sword", "ground"] * 200)
    _ctx, cf, _tg, clicks = _fight((CHAR[0] + 150, CHAR[1]), [img(ELF, 1)], lambda: next(reads))
    print(f"   {len(clicks)} clicks, skipped {cf._skipped}")
    check(not clicks and cf._skipped.get("sword_gone"), "the sword gone before the click: 0 clicks on the ground")
    _ctx, cf, _tg, clicks = _fight((CHAR[0] + 150, CHAR[1]), [img(ELF, 1)], lambda: "sword", cap=1.5)
    check(clicks, "the sword still there: the hand attack clicks")


def test_brake_020425():
    """A2: the real walk of 020425 f_00008 -> f_00009 (7.5 steps on the ground, 7.2 on the minimap) right after a
    click is braked: a click on our own feet, the monster skipped, event brake; standing frames never brake."""
    if not have(os.path.join(ELF, "f_00009.jpg")):
        return
    still, walked = img(ELF, 8), img(ELF, 9)
    point = (CHAR[0] + 200, CHAR[1])
    ctx, cf, tg, clicks = _fight(point, [still, walked], lambda: "sword")  # grabs: before, after the click
    brakes = ctx.recorder.kinds("brake")
    print(f"   outcome {cf.last_outcome}, brake {brakes}, clicks {[c[1:] for c in clicks]}")
    feet = ctx.rect().to_screen(*CHAR)
    check(cf.last_outcome == "brake" and brakes and brakes[0]["mm"] >= cb.BRAKE_STEPS,
          "a walk started by the click -> brake (minimap)")
    feet_clicks = [x[1:3] for x in ctx.input.log if x[0] == "click"]
    check(len(clicks) == 1 and feet_clicks == [tuple(feet)] and ("release",) in ctx.input.log
          and tg.blocked == [point], "one hold, let go, one click on our own feet; the monster is skipped")
    ctx, cf, tg, clicks = _fight(point, [img(ELF, 1), img(ELF, 2)], lambda: "sword", cap=2.0)
    check(cf.last_outcome != "brake" and not ctx.recorder.kinds("brake"), "standing still (f_00001 -> 02): no brake")


def test_anchor_return():
    """A3: move_range 0, idle, the odometry 3 steps E of the Start spot twice -> one click 3 steps W, no farther."""
    ctx = Ctx("elf")
    ctx.account.scan.move_range = 0
    tg = types.SimpleNamespace(odo=types.SimpleNamespace(pos=(0.0, 0.0), epoch=0), minimap=None,
                               steps_from_home=lambda: 0.0, reach_in_use=lambda r: 0)
    e = ex.ExplorationFeature(ctx, targeting=tg)
    e._start, e._epoch = (0.0, 0.0), 0
    tex = texture()  # rc12.6: the ground must agree - the picture taken on the spot, then 3 steps (120 px) off
    e._spot_frame, ctx.frames = tex, [shifted(tex, 120, 0)]
    ctx.sleep = lambda t: True
    rect = ctx.rect()
    e.wander(rect, CHAR)
    step_mm = minimap.STEP_MM
    tg.odo.pos = (3 * step_mm, 0.0)  # 3 steps E of the start
    e.wander(rect, CHAR)
    check(not [x for x in ctx.input.log if x[0] == "click"], "one read off the spot: no click yet")
    e.wander(rect, CHAR)
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    want = rect.to_screen(CHAR[0] - round(3 * ctx.step_px(rect)), CHAR[1])
    print(f"   click {clicks}, want ~{want}, wander {ctx.recorder.kinds('wander')}")
    check(len(clicks) == 1 and abs(clicks[0][1] - want[0]) <= 2 and abs(clicks[0][2] - want[1]) <= 2,
          "two reads 3 steps off -> one click exactly 3 steps back")
    tg.odo.pos = (0.2 * step_mm, 0.0)
    ctx.input.log.clear()
    e.wander(rect, CHAR)
    e.wander(rect, CHAR)
    check(not ctx.input.log, "within 1 step of the spot: no click")


def test_bow_reach_table():
    """A4: walks are not about distance - kills without a walk up to 332 px, walks from 32 px."""
    if not have(os.path.join(ELF, "events.jsonl")):
        return
    rows, far_kill, x = bow_range.main([])
    check(x is None and far_kill >= 290, f"no band where every fight walked (farthest kill {far_kill} px): "
                                         f"the 17-step reach stays")


def test_no_arrows_line():
    """A5: a chat line that matches data/chat/no_arrows.png -> out_of_arrows, no hand reach."""
    from lineage_auto.vision import name_reader as nr
    tg = TargetingFeature.__new__(TargetingFeature)
    ctx = Ctx("elf")
    tg.ctx = ctx
    watch = types.SimpleNamespace(update=lambda f: [], readable=True, magic_fail=0, no_arrows=1,
                                  pop_buff_gone=lambda: [], fail_reason="")
    tg.kill_watch, tg.chat_kills, tg.clock = watch, [], lambda: 0.0
    tg.see_home = lambda frame, char: None
    tg.see(object(), CHAR)
    check(ctx.state.get("out_of_arrows") and ctx.recorder.kinds("out_of_arrows"), "the line -> out_of_arrows")
    check(hasattr(nr.KillWatcher, "NO_ARROWS"), "KillWatcher loads data/chat/no_arrows.png when it is there")


def _leader(cls="prince", move_range=8):
    ctx = Ctx(cls)
    ctx.account.scan.move_range = move_range
    ctx.account.scan.home_mode = "leader"
    clock = [1000.0]
    return ctx, clock, LeaderHome(ctx, clock=lambda: clock[0])


def test_screen_crown():
    """B1: the crown over the leader's bar on screen; the minimap one read null on these frames in the field."""
    if not have(os.path.join(PRINCE_A, "f_00089.jpg"), os.path.join(PRINCE_B, "f_00113.jpg")):
        return
    for rec, n in ((PRINCE_A, 89), (PRINCE_B, 113), (PRINCE_B, 151), (PRINCE_B, 156)):
        frame = img(rec, n)
        ctx, _clock, lh = _leader()
        lh.update(frame, 1280, char=CHAR)
        print(f"   {os.path.basename(rec)} f_{n:05d}: minimap {party_minimap.read(frame)}, screen "
              f"{party_screen.find(frame, CHAR)} -> {lh.steps():.1f} steps ({lh.src})")
        want = "screen" if party_screen.find(frame, CHAR) is not None else "minimap"  # rc13.11.23: the screen first
        check(lh.vec is not None and lh.src == want, f"f_{n:05d}: the leader read ({want})")
    ctx, _clock, lh = _leader()
    lh.update(img(PRINCE_B, 113), 1280, char=CHAR)
    # the sprites overlap on screen, but 93 frames where both read the crown fix the wizard's bar 137 px over its
    # position (screen - minimap 137 px at every height from -332 to +88): the wizard stands ~3.7 steps S
    check(3.0 <= lh.steps() <= 4.5, "021013 f_00113: the wizard ~3.7 steps S (its sprite overlaps ours)")


def test_screen_vs_minimap():
    """B1: where both read the crown >= 5 steps out, they agree (the leader's bar height learned)."""
    if not have(os.path.join(PRINCE_A, "f_00001.jpg")):
        return
    ctx, _clock, lh = _leader()
    diffs = []
    for f in sorted(glob.glob(os.path.join(PRINCE_A, "f_*.jpg")))[::4]:
        frame = cv2.imread(f)
        mm, scr = party_minimap.read(frame), party_screen.vec(frame, CHAR, lh.bar_dy)
        lh.update(frame, 1280, char=CHAR)
        if mm is not None and scr is not None and lh.steps(mm) >= ld.LEARN_MIN:
            diffs.append(lh.steps((mm[0] - scr[0], mm[1] - scr[1])))
    diffs.sort()
    print(f"   {len(diffs)} pairs, screen vs minimap {[round(x, 2) for x in diffs]} steps, bar_dy {lh.bar_dy}")
    # the off ones (f_00013 / 61 / 81, 1-1.3 steps) are minimap reads on its coarse grid (16.0, 0.5, -8.0)
    check(diffs and diffs[len(diffs) // 2] <= 0.2 and sum(x <= 0.6 for x in diffs) >= 0.85 * len(diffs)
          and diffs[-1] <= 1.5, "screen and minimap agree (median <= 0.2 step, 85 % within 0.6, all within 1.5)")


def test_near_snap_and_odometry():
    """B1/B2: crown hidden right after a read <= 3 steps = beside us; far: last position + odometry; nothing ->
    lost after LOST_SEC, offset 0 = move_range around ourselves."""
    if not have(os.path.join(PRINCE_B, "f_00113.jpg")):
        return
    blank = img(PRINCE_B, 113).copy()
    blank[:] = 90  # no crown anywhere
    ctx, clock, lh = _leader()
    odo = types.SimpleNamespace(pos=(0.0, 0.0), epoch=0)
    lh.update(img(PRINCE_B, 4), 1280, char=CHAR, odo=odo)  # the wizard 1.9 steps N
    clock[0] += 5
    lh.update(blank, 1280, char=CHAR, odo=odo)
    check(lh.src == "beside" and lh.steps() == 0.0 and not ctx.state["leader_lost"], "hidden near us -> 0 steps")
    ctx, clock, lh = _leader()
    lh.update(img(PRINCE_A, 89), 1280, char=CHAR, odo=odo)  # 7 steps NW
    far = lh.steps()
    odo.pos = (-6.0, 0.0)  # we walked ~2.6 steps W since
    lh.update(blank, 1280, char=CHAR, odo=odo)
    print(f"   leader {far:.1f} steps, after 2.6 steps W unseen: {lh.steps():.1f} ({lh.src})")
    check(lh.src == "odometry" and lh.steps() < far and not ctx.state["leader_lost"],
          "unseen far away: the last position + odometry, not lost")
    ctx, clock, lh = _leader()
    lh.update(img(PRINCE_A, 89), 1280, char=CHAR)
    clock[0] += ld.LOST_SEC + 1
    lh.update(blank, 1280, char=CHAR)
    check(ctx.state["leader_lost"] and ctx.offset() == (0.0, 0.0), "nothing known: lost, move_range around us")


def test_idle_020417():
    """B2/B4: 020417 t=60-124 idled 26 s of 32 s, leader_steps null. Now the crown is read on screen on every frame:
    the wizard stands 6-7 steps W of the prince and the 250-300 px orcs are 15-20 steps from it (outside the
    guard's move_range 8). So every beat either has a target inside move_range or walks home (> 4 steps off) -
    never stands still."""
    rows = os.path.join(PRINCE_A, "frames.jsonl")
    if not have(rows):
        return
    ctx, clock, lh = _leader()
    tg = TargetingFeature(ctx)
    tg.leader, tg.char = lh, CHAR
    frames = known = targets = walks = 0
    for r in map(json.loads, open(rows, encoding="utf-8")):
        if not (60 <= r["t"] <= 124):
            continue
        clock[0] = 1000 + r["t"]
        lh.update(cv2.imread(os.path.join(PRINCE_A, r["file"])), 1280, char=CHAR)
        frames += 1
        known += lh.vec is not None
        if any(not tg.out_of_range(tuple(p), CHAR) for p in r["hits"]):
            targets += 1
        elif tg.steps_from_home() > ex.GO_HOME_START:
            walks += 1
    print(f"   t=60-124: {frames} frames, leader known on {known}, a target on {targets}, walk home on {walks}")
    check(known == frames, "the leader is known on every frame (was null from t=64)")
    # rc13.11.23: standing by the leader is no idle any more - nothing past the hand reach is walked to
    check(ld.standing(tg), f"the guard stands by the seen leader: no walk home ({walks} frames were past 4 steps)")


def test_walk_home_no_shuffle():
    """B3: the leader beside us on screen -> no click; E then W -> stop; a home click is as long as the way."""
    if not have(os.path.join(PRINCE_B, "f_00002.jpg")):
        return
    from lineage_auto.runtime.session import AccountSession
    ctx, clock, lh = _leader()
    tg = Tg(ctx, (CHAR[0] + 60, CHAR[1]))
    tg.ctx, tg.leader, tg.minimap, tg.next_points, tg.last_monsters = ctx, lh, None, [], []
    tg.steps_from_home = types.MethodType(TargetingFeature.steps_from_home, tg)
    tg.step_px = types.MethodType(TargetingFeature.step_px, tg)
    tg.ranged = lambda: False
    tg._detect = lambda rect, char, radius, wait=0.0: (None, [], [], [], None)
    for n in (2, 4):
        frame = img(PRINCE_B, n)
        lh.update(frame, 1280, char=CHAR)
        print(f"   021013 f_{n:05d}: minimap {lh.steps(party_minimap.read(frame)):.1f} steps, now {lh.steps():.1f} "
              f"({lh.src})")
    ctx.frames = [img(PRINCE_B, 4)]
    ctx.sleep = lambda t: True
    expl = ex.ExplorationFeature(ctx, targeting=tg)
    st = types.SimpleNamespace(ctx=ctx, account=ctx.account, targeting=tg, exploration=expl,
                               lure=types.SimpleNamespace(active=False, home=lambda: None))
    ctx.state["go_home"] = True
    AccountSession._walk_home(st, ctx.rect())
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    # rc13.11.23: f_00004's screen read (1.9 N) is 4 steps off f_00002's (3.5 E) with no odometry = a leader_jump; standing
    # by the leader nothing walks anyway
    check(not clicks, "f_00004: standing by the leader -> no click")
    lh.mode = "follow"  # the rest is the walk-home code (the solo path now): not standing
    # the old shuffle (021013 t=4.8-19, f_00002: the wizard 3.5 steps E on the minimap AND on screen): a 160 px
    # click (7 steps) walked past it, the crown read 3.5 steps W, a click back... -> now E then W = stop
    ctx.state["offset"] = (-160.0, 0.0)  # 7 steps E (021013 started at 11.6)
    ctx.state["go_home"] = True
    lh.seen, lh._seen_t = True, clock[0]
    lh.update = lambda *a, **k: None  # the offset is driven by hand below
    lh.vec, lh.steps, lh._near = (8.0, 0.0), (lambda vec=None: 3.5), 0
    ctx.input.log.clear()
    flip = {"n": 0}
    real = expl.walk_home

    def walk_home(rect, char, idx=None):
        ok = real(rect, char, idx)
        flip["n"] += 1
        ctx.state["offset"] = (80.0 if flip["n"] % 2 else -80.0, 0.0)
        return ok
    expl.walk_home = walk_home
    AccountSession._walk_home(st, ctx.rect())
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    xs = [c[1] - ctx.rect().to_screen(*CHAR)[0] for c in clicks]
    print(f"   E/W crown: clicks dx {xs}")
    check(len(clicks) == 1 and xs[0] > 0, "E then W = there: one click E, then it stops (021013 clicked 15 s)")
    step = ctx.step_px(ctx.rect())
    check(abs(abs(xs[0]) - (160 - ex.HOME_STOP_STEPS * step)) <= ex.JITTER_PX + 1,
          f"the click goes {abs(xs[0])} px = the way home less {ex.HOME_STOP_STEPS} step")


TESTS = [test_no_click_off_the_sword, test_brake_020425, test_anchor_return, test_bow_reach_table,
         test_no_arrows_line, test_screen_crown, test_screen_vs_minimap, test_near_snap_and_odometry,
         test_idle_020417, test_walk_home_no_shuffle]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"== {fn.__name__}")
        fn()
    print("rc12.5 tests OK")
