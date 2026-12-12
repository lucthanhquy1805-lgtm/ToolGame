"""rc13.11.31 (mG1RN30H/rc131130_1212_2120/20261212_231455_hunt, knight prince sword, 301 s: guard 80 % of the time, 0
monsters lured, 40 % standing with monsters on screen, follow clicks up and down, 18 "wall" fights in 0.1 s).

Units on the record's own numbers (frames.jsonl / events.jsonl values copied below); the 7-member party e2e is
tests/test_combat_e2e.py z. Run: python tests/test_rc13_11_31.py"""
import json
import math
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features import targeting as tgm  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.vision import minimap  # noqa: E402
from test_rc13_11_29 import _Rect, _knight, _put_feet, _tg  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131130_1212_2120", "20261212_231455_hunt")
# 231455 f_00057..f_00061 (t 80.3-84.7, guard_on leader_hit 79.6-95.2): the zone / crown / us / members / a member box
FEET, CROWN, CHAR = (759.1, 444.9), (759, 310), (640.0, 380.0)
TEAM = [(681, 443), (721, 416), (721, 563), (761, 396), (881, 461)]  # party_bars.members on f_00057
MEMBER_BOX = (716, 378)  # member_ban t 79.59: the hover at this box read ground, member (721, 416)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _guard_tg(zone=250, stop=140):
    lead, ctx, t = _knight(zone=zone, stop=stop)
    ctx.account.scan.pull_min_gap_px = 40
    _put_feet(lead, t, FEET)
    lead.point = CROWN
    lead.vec = ((CROWN[0] - CHAR[0]) / minimap.SCALE, (CROWN[1] + lead.bar_dy - CHAR[1]) / minimap.SCALE)
    tg = _tg(lead, ctx, char=CHAR)
    tg.clock = lambda: t[0]
    tg._bans, tg._name_bans, tg._blocked = [], [], []
    tg.odo, tg.minimap = minimap.Odometry(), None
    tg._players, tg._team, tg._member_bans = [], list(TEAM), []
    tg._zone_busy_t, tg._band_pts = t[0], []
    lead.real_box = lambda p: tg.skip_why(p, zone=False) in (None, "self")
    lead.fightable = lambda p: tg.skip_why(p) in (None, "self")
    ctx.state["char"] = CHAR
    return lead, ctx, t, tg


# -------------------------------------------------------------------------------------------- 1 protect() filter
def test_protect_filter():
    lead, ctx, t, tg = _guard_tg()
    ctx.state["mobs_seen"] = [MEMBER_BOX]
    check(lead.on_leader(MEMBER_BOX, 1280), "1: the 231455 member box's feet are within 60 px of the leader's (old cause)")
    check(not lead.protect(1280), f"1: a box on a member's body never turns guarding on ({lead.guard_why})")
    old = types.SimpleNamespace(**{k: v for k, v in vars(lead).items()})
    lead2, ctx2, t2 = _knight(zone=250, stop=140)
    _put_feet(lead2, t2, FEET)
    ctx2.state["mobs_seen"] = [MEMBER_BOX]
    check(lead2.protect(1280) and lead2.guard_why == "leader_hit",
          "1: without targeting's filter (rc13.11.30) the same box = guard leader_hit")
    del old
    # F6: the other melee's half
    lead, ctx, t, tg = _guard_tg()
    lead.split = (1.0, 0.0)  # our half = east of the leader's feet
    west = (FEET[0] - 150, FEET[1] - 30)
    ctx.state["mobs_seen"] = [west]
    check(lead.in_guard(west, 1280) and not lead.mine(west, 1280) and not lead.protect(1280),
          "1: a box in the zone on the other melee's half (mine False) does not guard")
    # crown_kept: a fight spot that takes the crown off our screen
    lead, ctx, t, tg = _guard_tg(zone=600)
    lead.point = (759, 40)  # the crown at the top edge: a box far below would push it off our screen
    low = (FEET[0], FEET[1] + 330)
    ctx.state["mobs_seen"] = [low]
    out = tg.skip_why(low)
    check(lead.in_guard(low, 1280) and out == "crown" and not lead.protect(1280),
          f"1: a box crown_kept refuses (skip {out}) does not guard")
    # a real monster in the zone still guards; released guard_idle_release_sec after it is gone
    lead, ctx, t, tg = _guard_tg()
    mob = (FEET[0] - 120, FEET[1] + 10)
    ctx.state["mobs_seen"] = [mob, MEMBER_BOX]
    check(lead.protect(1280) and lead.guard_why == "zone", "1: a real monster in the zone = guard zone")
    ctx.state["mobs_seen"] = [MEMBER_BOX]
    t[0] += 1.0
    check(lead.protect(1280), "1: still guarding 1 s after it left (release 2 s)")
    t[0] += 1.5
    check(not lead.protect(1280), "1: nothing fightable 2.5 s = the zone is clean (guard_off)")
    # the party bar alone guards guard_idle_release_sec at most
    lead, ctx, t, tg = _guard_tg()
    ctx.state["mobs_seen"] = []
    lead.note_leader_hp(100, 0.0)
    t[0] = 0.5
    lead.note_leader_hp(93, 0.5)
    check(lead.protect(1280) and lead.guard_why == "leader_hit", "1: the leader's bar 100 -> 93 = guard leader_hit")
    for i in range(6):
        t[0] += 0.5
        lead.note_leader_hp(93 - i, t[0])  # it keeps falling, nothing on our screen to hit
    check(not lead.protect(1280), "1: the bar keeps falling with nothing fightable: released after 2 s")


# ------------------------------------------------------------------------------------------- 2 leader "moving"
def _moving(seq, dt=0.25, epoch=1):
    lead, ctx, t = _knight()
    got = []
    for i, (x, y) in enumerate(seq):
        t[0] = i * dt
        lead.world = (epoch, (x / minimap.SCALE, y / minimap.SCALE))  # screen px at 1280 -> minimap px
        got.append(lead._moving_now(t[0]))
    return got


def test_moving():
    # 231455 follow_click t 64.9-68.9: lead x 799, y 390 / 350 / 415 / 425 / 355 / 405 (the leader standing)
    ys = [390, 350, 415, 425, 355, 405, 390, 350, 415]
    check(not any(_moving([(799, y) for y in ys], dt=0.8)), "2: the 64.9-68.9 s up / down reads: never moving")
    jump = [(0, 0)] * 4 + [(13 * 23, 0)] + [(0, 0)] * 6  # leader_jump 13.5 steps (t 77.4) and back
    check(not any(_moving(jump)), "2: one read 13 steps off and back: never moving")
    walk = [(i * 20, 0) for i in range(12)]  # 80 px / s one way
    got = _moving(walk)
    check(got[-1] and not any(got[:4]), f"2: 80 px/s one way = moving once 1 s of it is seen ({got})")
    zig = [(0, 0), (70, 0), (0, 0), (70, 0), (0, 0), (70, 0), (0, 0), (70, 0), (0, 0)]
    check(not any(_moving(zig)), "2: back and forth 70 px is no walk")


def test_trip_leader_left():
    """A pull trip turns back for the leader only past pull_abort_leader_steps for 1 s (our own walk out taken out)."""
    class Env:
        def __init__(self):
            self.t, self.crown = 0.0, (640.0, 258.0)

        def clock(self):
            return self.t

        def view(self):
            return (1280, 960)

        def leader_moving(self):
            return True  # the old odometry answer while WE walk - must not end the trip any more
    env = Env()
    trip = pull_trip.Trip(env, 100, 10, 3, 8.0, 50, 60.0, lure=True, leader_abort_steps=4.0)
    left = []
    for i in range(12):  # we walk 30 px / read to the right: the standing leader's crown slides left by as much
        env.t = i * 0.25
        trip.out_vec = (30.0 * i, 0.0)
        left.append(trip._leader_left((env.crown[0] - 30.0 * i, env.crown[1]), env.t))
    check(not any(left), "2: our own walk out never reads as the leader leaving")
    for i in range(8):  # the leader walks 40 px / read away while we stand
        env.t = 3.0 + i * 0.25
        left.append(trip._leader_left((env.crown[0] - 330 + 40 * i, env.crown[1]), env.t))
    check(left[-1] and not any(left[12:15]), f"2: the leader 4+ steps off for 1 s = back ({left[12:]})")


# ---------------------------------------------------------------------------------------- 3 follow dead zone
def test_follow_dead_zone():
    lead, ctx, t = _knight(zone=250, stop=140)
    lead.self_leader = False
    ctx.account.scan.home_mode = "leader"
    for px in (159, 162, 163, 165, 161, 161):  # 231455 follow_click px (stop 140)
        lead.vec, lead.src = (px / minimap.SCALE, 0.0), "screen"
        t[0] += 0.8
        check(not lead.want_follow(1280, t[0]), f"3: {px} px with stop 140 + slack 40: no follow")
    lead.vec = (200 / minimap.SCALE, 0.0)
    check(lead.want_follow(1280, t[0]), "3: 200 px (> 180): follow")
    # the median of leader_smooth_reads reads: the 64.9-68.9 y wobble shrinks
    lead, ctx, t = _knight()
    lead.mode = "follow"  # rc13.11.26 took the newest read while following
    raw = [390, 350, 415, 425, 355, 405]
    still = types.SimpleNamespace(epoch=1, pos=(0.0, 0.0))  # 231455 had the minimap: odometry, we stood
    out = []
    for y in raw:
        t[0] += 0.5
        v = lead._filter((159 / minimap.SCALE, (y - 380) / minimap.SCALE), "screen", still, t[0])
        out.append(v[1] * minimap.SCALE + 380)
    spread = max(out[2:]) - min(out[2:])
    check(spread < max(raw) - min(raw) - 20, f"3: median of 3 while following: y spread {spread:.0f} < raw "
                                               f"{max(raw) - min(raw)} px")


def test_follow_reclick_source():
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "session.py"), encoding="utf-8").read()
    check("follow_reclick_px" in src and 'fw["goal"]' in src, "3: the follow walk keeps its last goal (follow_reclick_px)")


# ------------------------------------------------------------------------------------------------ 4 the band
def test_band():
    lead, ctx, t, tg = _guard_tg()
    ang = math.radians(200)
    foot = (FEET[0] + 275 * math.cos(ang), FEET[1] + 275 * math.sin(ang))
    mob = (foot[0], foot[1] - lm.MOB_FOOT_DY)  # 275 px from the leader's feet (t 79.4-83.6: 267-285 px)
    check(tg.out_of_range(mob, CHAR) and tg.last_range_why == "zone", "4: 275 px, just busy: out of range (zone)")
    t[0] += 1.6  # band_wait_sec 1.5 with nothing in the zone
    check(not tg.out_of_range(mob, CHAR) and tg.is_band(mob), "4: idle 1.6 s: the 250-290 band is fought")
    far = (FEET[0] + 300 * math.cos(ang), FEET[1] + 300 * math.sin(ang) - lm.MOB_FOOT_DY)
    check(tg.out_of_range(far, CHAR) and tg.last_range_why == "zone", "4: 300 px (> 290) stays a pull target")
    tg.note_zone_busy()
    check(tg.out_of_range(mob, CHAR), "4: a zone target again: the band waits")
    tg.band_lock = False
    check(tg.out_of_range(mob, CHAR, keep=True), "4: a zone lock that ran into the band is out (fled on time)")
    tg.band_lock = True
    check(not tg.out_of_range(mob, CHAR, keep=True), "4: a band lock is kept (no 'fled' at once)")


# ------------------------------------------------------------------------------------------- 5 pull_blocked
def test_pull_blocked():
    rec = types.SimpleNamespace(evs=[], event=lambda k, **d: rec.evs.append((k, d)), count=lambda *a, **k: None)
    lead = types.SimpleNamespace(moving=False, mode="stand", protect=lambda w: True)
    tg = types.SimpleNamespace(tank=lambda: True, leader=lead, leader_body=lambda: (640.0, 395.0))
    me = types.SimpleNamespace(targeting=tg, account=types.SimpleNamespace(scan=ScanSettings(melee_pull=True)),
                               ctx=types.SimpleNamespace(state={}, recorder=rec), _pull_clean_t=0.0)
    for i in range(3):
        sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=100.0 + i)
    lead.moving = True
    sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=104.0)
    whys = [d["why"] for k, d in rec.evs if k == "pull_blocked"]
    check("guard" in whys and "leader_moving" in whys, f"5: pull_blocked carries the reason ({whys})")
    check(whys.count("guard") == 1, "5: one event per reason per 5 s")
    evs = [{"t": 1.0, "kind": "pull_blocked", "why": "guard", "s": 4.5},
           {"t": 6.0, "kind": "pull_blocked", "why": "guard", "s": 5.0},
           {"t": 7.0, "kind": "pull_blocked", "why": "leader_moving", "s": 1.0}]
    bl = hunt_metrics.metrics(evs, 10.0)["pull_trips"].get("blocked")
    check(bl == {"guard": 9.5, "leader_moving": 1.0}, f"5: summary pull_trips.blocked {bl}")


# ------------------------------------------------------------------------- 5 / 6 / 7 the rest, on the record
def test_record_bits():
    from lineage_auto.vision import party_bars
    import cv2
    f = os.path.join(REC, "f_00050.jpg")
    if os.path.exists(f):
        rows = [party_bars.row_class(cv2.imread(f), r) for r in range(8)]
        check(rows == ["prince", "wizard", "elf", "elf", "elf", "wizard", "elf", "knight"],
              f"7: f_00050 class icons (row 7 = the knight picture) {rows}")
    else:
        print(f"skip 7: {f} not on this machine")
    lead, ctx, t = _knight()
    ctx.state["team"] = [(FEET[0] - 60, FEET[1])]
    check(lead._members_in_zone(1280) == [], "7: party_melee unread = 0: no zone split before the first panel read")
    ev = os.path.join(REC, "events.jsonl")
    if os.path.exists(ev):
        evs = [json.loads(line) for line in open(ev, encoding="utf-8")]
        m = hunt_metrics.metrics(evs, 301.0)
        check("idle_with_boxes_by_why" in m and "band_fights" in m, f"6: summary idle_with_boxes_by_why "
                                                                     f"{m['idle_with_boxes_by_why']}")
    lead, ctx, t, tg = _guard_tg()
    whys = {tg.skip_why(MEMBER_BOX), tg.skip_why((FEET[0] + 400, FEET[1]))}
    check(whys == {"member", "zone"}, f"6: sub reasons member / zone ({whys})")
    tg.ban((500, 500), ttl=3.0)
    t[0] += 2.0
    b1 = tg.is_banned((500, 500))
    t[0] += 1.5
    check(b1 and not tg.is_banned((500, 500)), "5: a wall ban lasts wall_ban_sec 3 s")


def main():
    for fn in (test_protect_filter, test_moving, test_trip_leader_left, test_follow_dead_zone,
               test_follow_reclick_source, test_band, test_pull_blocked, test_record_bits):
        fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
