"""rc13.11.29 / rc13.11.30 (user: "melee leans to PROTECTING the leader: the zone is a radius from the LEADER, with no
error; a monster in the zone or the leader hit switches the stop distance off; pull only when the zone is clean; the
one you hit must die") + the addendum F-F6 (every hand class kills its lock first, rescue, intercept, guard side,
leader HP per minute, the zone drawn on record pictures, two melee split the zone).

E1-E7 + F-F6 units here; E8 / E9 / F / F2 run the real session in tests/test_combat_e2e.py (v w x y).
Run: python tests/test_rc13_11_29.py"""
import inspect
import math
import os
import random
import re
import sys
import types

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.features import combat as cm  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features import targeting as tgm  # noqa: E402
from lineage_auto.runtime import hunt_metrics, recorder as recm  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.vision import minimap, party_screen  # noqa: E402
from test_rc13_11_23 import _lead, _vec  # noqa: E402

FAILS = []
DIRS8 = [(math.cos(a * math.pi / 4), math.sin(a * math.pi / 4)) for a in range(8)]


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _knight(zone=300, stop=200):
    lead, ctx, t = _lead(cls="knight", weapon="sword")
    sc = ctx.account.scan
    sc.melee_pull, sc.pull_zone_px, sc.leader_stop_px = True, zone, stop
    sc.zone_hold_sec = 0.0  # rc13.11.32: the pure zone geometry (the hold is tested in test_rc13_11_32)
    sc.leader_feet_dy = 0  # rc13.11.40: feet = crown + leader_feet_dy (0 = bar_dy, the geometry these tests were built on)
    lead.seen, lead._seen_t, lead.src = True, 0.0, "screen"
    return lead, ctx, t


def _put_feet(lead, t, feet):
    lead._feet_t = (feet, t[0])


def _mob_at_foot(foot, w):
    """The box centre whose feet (leader.mob_foot) are ``foot``."""
    return (foot[0], foot[1] - lm.MOB_FOOT_DY * w / 1280.0)


class _Rect:
    def __init__(self, w=1280, h=960):
        self.w, self.h = w, h

    def to_screen(self, x, y):
        return x, y


def _tg(lead, ctx, w=1280, char=(640.0, 395.0)):
    """A real TargetingFeature without __init__ (only what out_of_range / pick_order read)."""
    ctx.rect = lambda: _Rect(w, round(w * 0.75))
    tg = tgm.TargetingFeature.__new__(tgm.TargetingFeature)
    tg.ctx, tg.leader, tg.lure = ctx, lead, None
    try:
        tg.char = char
    except AttributeError:
        pass
    tg.tank = lambda: True
    tg.ranged = lambda: False
    return tg


# --------------------------------------------------------------------------------------------- E1 exact border
def test_e1_border():
    """R 150 / 300 / 400 / 800 px, client 1280 / 1600 / 1024, 8 directions: R - 1 / R in, R + 1 out (px at 1280)."""
    bad = []
    n = 0
    for w in (1280, 1600, 1024):
        k = w / 1280.0
        for R in (150, 300, 400, 800):
            lead, ctx, t = _knight(zone=R)
            feet = (0.37 * w, 0.41 * w)
            _put_feet(lead, t, feet)
            for ux, uy in DIRS8:
                for d, want in ((R - 1, True), (R, True), (R + 1, False)):
                    foot = (feet[0] + ux * d * k, feet[1] + uy * d * k)
                    got = lead.in_guard(_mob_at_foot(foot, w), w)
                    n += 1
                    if got != want:
                        bad.append((w, R, round(ux, 2), round(uy, 2), d, got))
    check(not bad, f"E1: {n} border cases in / in / out exactly ({bad[:4]})")


# ---------------------------------------------------------------------------------------- E2 reference points
def test_e2_reference():
    """A monster's point = its box's feet (bottom middle), whatever the box height; the leader = its feet = crown +
    bar_dy (never the crown): 0 px off the reference formula."""
    w = 1280
    lead, ctx, t = _knight(zone=300)
    crown = (700.0, 300.0)
    lead.point, lead.bar_dy = crown, 137.0
    feet = (crown[0], crown[1] + 137.0)
    errs = []
    rng = random.Random(3)
    for _ in range(200):
        bx, bottom = rng.uniform(200, 1100), rng.uniform(100, 800)
        for h in (30, 60, 110):
            box = (bx - 20, bottom - h, bx + 20, bottom)
            ref = math.hypot(bx - feet[0], bottom - feet[1])
            errs.append(abs(lead.guard_dist(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), w, box) - ref))
    check(max(errs) < 1e-9, f"E2: box feet vs the leader's feet, 3 box heights: max error {max(errs):.1e} px (0 px)")
    # a box whose CENTRE is 290 px from the crown but whose feet are 300 + px from the leader's feet: out
    far = (crown[0], crown[1] - 290)
    check(not lead.in_guard(far, w), "E2: measured from the feet (crown + bar_dy), not the crown")
    # through update(): the screen crown -> vec (party_screen.vec_of, to the feet) -> the filtered feet
    lead2, ctx2, t2 = _knight(zone=300)
    char = (640.0, 395.0)
    saved = party_screen.find, lm.party_minimap.read, lm.party_minimap.self_is_leader
    try:
        party_screen.find = lambda frame, ch: crown
        lm.party_minimap.read = lambda frame: None
        lm.party_minimap.self_is_leader = lambda frame: None
        lead2.update(np.zeros((960, 1280, 3), np.uint8), 1280, minimap_on=False, char=char)
    finally:
        party_screen.find, lm.party_minimap.read, lm.party_minimap.self_is_leader = saved
    c = lead2.zone_center(1280)
    want = (crown[0], crown[1] + lead2.bar_dy)
    check(c is not None and math.hypot(c[0] - want[0], c[1] - want[1]) < 1e-6,
          f"E2: update() puts the centre on crown + bar_dy ({c} vs {want})")


# --------------------------------------------------------------------------------- E3 not where we stand
def _update_with(lead, crown, char, t=None):
    saved = party_screen.find, lm.party_minimap.read, lm.party_minimap.self_is_leader
    try:
        party_screen.find = lambda frame, ch: crown
        lm.party_minimap.read = lambda frame: None
        lm.party_minimap.self_is_leader = lambda frame: None
        lead.update(np.zeros((960, 1280, 3), np.uint8), 1280, minimap_on=False, char=char)
    finally:
        party_screen.find, lm.party_minimap.read, lm.party_minimap.self_is_leader = saved


def test_e3_not_our_spot():
    """The same monsters, the character on 5 spots (near, far, in, out of the zone): identical in / out."""
    crown = (640.0, 250.0)
    rng = random.Random(5)
    mobs = [(rng.uniform(0, 1280), rng.uniform(0, 900)) for _ in range(300)]
    results = []
    for char in ((640, 395), (300, 700), (1100, 150), (650, 420), (100, 880)):
        lead, ctx, t = _knight(zone=350)
        _update_with(lead, crown, char)
        lead.point = None  # the crown_kept rule (a fight spot must keep the crown on OUR screen) is no zone rule
        tg = _tg(lead, ctx, char=char)
        results.append(([lead.in_guard(p, 1280) for p in mobs],
                        [not tgm.TargetingFeature.out_of_range(tg, p, char) for p in mobs]))
    same = all(r[0] == results[0][0] for r in results)
    check(same, "E3: in_guard identical from 5 character spots")
    check(all(r[1] == r[0] for r in results), "E3: targeting.out_of_range = not in_guard from every spot")


# -------------------------------------------------------------------------------- E4 one source of truth
def test_e4_one_source():
    """1000 random points: in_guard == targeting.out_of_range (negated) == pull_trip.Trip._in_guard (through the
    session's own env) == session._pull_kill_note "near"; and no zone distance computed anywhere else."""
    lead, ctx, t = _knight(zone=380)
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    tg = _tg(lead, ctx)
    me = types.SimpleNamespace(ctx=ctx, targeting=tg, account=ctx.account)
    ctx.sleep = lambda s: True
    ctx.char_pos = lambda r: (640.0, 395.0)
    env = sm.AccountSession._pull_env(me, lambda *a, **k: None)
    trip = pull_trip.Trip(env, 100, 10, 3, 8.0, 50, 60.0, guard_px=1)  # guard_px 1: proves env.in_zone is used
    events = []
    ctx.recorder = types.SimpleNamespace(event=lambda kind, **d: events.append(d), count=lambda *a: None)
    combat = types.SimpleNamespace(last_outcome="chat_kill", last_anchor=None)
    me.combat = combat
    tg.leader_body = lambda: feet
    rng = random.Random(9)
    bad = 0
    for _ in range(1000):
        p = (rng.uniform(0, 1280), rng.uniform(0, 960))
        a = lead.in_guard(p, 1280)
        b = not tgm.TargetingFeature.out_of_range(tg, p, (640.0, 395.0))
        c = trip._in_guard(p)
        combat.last_anchor = p
        sm.AccountSession._pull_kill_note(me, _Rect())
        d = events[-1]["near"]
        bad += not (a == b == c == d)
    check(bad == 0, f"E4: 1000 points, in_guard = targeting = pull_trip = pull_kill note ({bad} differ)")
    # the code: no zone radius compared anywhere but LeaderHome.in_guard / guard_dist (scan of the shipped modules)
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lineage_auto")
    hits = []
    for rel in ("features/targeting.py", "features/combat.py", "features/pull_trip.py", "runtime/session.py",
                "runtime/hunt_metrics.py", "features/leader.py"):
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        for m in re.finditer(r"[<>]=?\s*[^\n]*zone_px\(|zone_px\([^\n]*\)\s*[<>]", src):
            line = src[:m.start()].count("\n") + 1
            hits.append(f"{rel}:{line}")
    allowed = {"features/leader.py"}  # in_guard + the fight-slack of _pull_hold (our own position, not a monster)
    other = [h for h in hits if h.split(":")[0] not in allowed]
    check(not other, f"E4: no other module compares a distance with zone_px ({other})")


# -------------------------------------------------------------------------------- E5 jumpy / hidden crown
def test_e5_jumps_and_hiding():
    """The 022942 leader_jump read sequence (m6TSF63T/.../upd_1210_0033) through update(): the zone never moves off
    the true feet; hidden 2 s = the same zone, hidden 4 s = no zone."""
    lead, ctx, t = _knight(zone=300)
    char = (640.0, 395.0)
    k = minimap.SCALE
    true = _vec(2.5, -1, 1)
    seq = [true, _vec(13.8, 1, 0), true, _vec(11.8, 1, 0), true, true, _vec(6.1, 1, 0), true, _vec(5.3, -1, 0),
           _vec(5.3, -1, 0), true, _vec(12.0, 0, 1), true, _vec(10.4, 0, 1), _vec(10.4, 0, 1), true, _vec(6.8, -1, 1)]
    want = (char[0] + true[0] * k, char[1] + true[1] * k)
    off = []
    for v in seq:
        t[0] += 0.3
        crown = (char[0] + v[0] * k, char[1] + v[1] * k - lead.bar_dy)
        _update_with(lead, crown, char)
        c = lead.zone_center(1280)
        off.append(round(math.hypot(c[0] - want[0], c[1] - want[1]), 6))
    check(max(off) == 0.0, f"E5: 17 jumpy reads, the zone centre stays on the true feet (off {sorted(set(off))})")
    c0 = lead.zone_center(1280)
    mob = _mob_at_foot((c0[0] + 250, c0[1]), 1280)
    for _ in range(6):  # hidden 1.8 s
        t[0] += 0.3
        _update_with(lead, None, char)
    t[0] += 0.2  # 2.0 s
    c2 = lead.zone_center(1280)
    check(c2 == c0 and lead.in_guard(mob, 1280), f"E5: hidden 2 s - the same zone ({c2})")
    t[0] += 2.0  # 4.0 s
    _update_with(lead, None, char)
    check(lead.zone_center(1280) is None and not lead.in_guard(mob, 1280), "E5: hidden 4 s - no zone")


# ---------------------------------------------------------------------------- E6 stop distance switched off
def test_e6_stop_off():
    """stop 200, a monster 40 px from the leader's feet: the ring is off (no step out, we fight at the leader); dead
    + 2 s: the ring is back and the guard spot is 200 +- 30 px from the crown."""
    lead, ctx, t = _knight(zone=300, stop=200)
    char = (640.0, 395.0)
    ctx.state["char"] = char
    crown = (700.0, 300.0)
    feet = (crown[0], crown[1] + lead.bar_dy)
    lead.point = crown
    lead.vec = ((feet[0] - char[0]) / minimap.SCALE, (feet[1] - char[1]) / minimap.SCALE)  # ~60 px: too close
    _put_feet(lead, t, feet)
    t[0] = 10.0
    _put_feet(lead, t, feet)
    mob = _mob_at_foot((feet[0] + 40, feet[1]), 1280)
    ctx.state["mobs_seen"] = [mob]
    check(lead.off_ring(1280) is None and lead.guard_on, "E6: a monster at the leader's feet - no step out (guard on)")
    tg = _tg(lead, ctx, char=char)
    check(not tgm.TargetingFeature.out_of_range(tg, mob, char), "E6: it is a target (walk to it, up to the leader)")
    check(any(e["kind"] == "guard_on" and e["why"] == "leader_hit" for e in ctx.recorder.events),
          "E6: guard_on why=leader_hit (at its feet)")
    ctx.state["mobs_seen"] = []
    t[0] += 1.0
    _put_feet(lead, t, feet)
    check(lead.off_ring(1280) is None, "E6: dead + 1 s - still guarding")
    t[0] += 1.1
    _put_feet(lead, t, feet)
    err = lead.off_ring(1280)
    check(err is not None and err < 0 and not lead.guard_on, f"E6: dead + 2 s - the ring is back (step out, {err})")
    g = lead.guard_point(char, 1280)
    gd = math.hypot(g[0] - feet[0], g[1] - feet[1])
    check(abs(gd - 200) <= 30, f"E6: the guard spot is {gd:.0f} px from the leader (200 +- 30)")
    check(any(e["kind"] == "guard_off" for e in ctx.recorder.events), "E6: guard_off logged")


# ------------------------------------------------------------------------------------- E7 the leader hit
def test_e7_leader_hit_no_pull():
    """The leader's party bar falls with no monster on our screen: guard_on why=leader_hit, no pull trip."""
    lead, ctx, t = _knight()
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    lead.point = (feet[0], feet[1] - lead.bar_dy)
    lead.vec = (-10.0, 0.0)
    lead.note_leader_hp(90, 0.0)
    t[0] = 0.5
    _put_feet(lead, t, feet)
    lead.note_leader_hp(80, 0.5)
    ctx.state["mobs_seen"] = []
    check(lead.protect(1280) and lead.guard_why == "leader_hit", "E7: party bar 90 -> 80 % = guard_on leader_hit")
    tg = _tg(lead, ctx)
    tg.leader_body = lambda: feet
    me = types.SimpleNamespace(targeting=tg, account=ctx.account, ctx=ctx, _pull_clean_t=-100.0)
    walked = sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=100.0)
    check(walked is False and me._pull_clean_t == 100.0, "E7: no pull trip while the leader is hit (clock restarts)")


# ---------------------------------------------------------------------------------- E8 / C: pull only clean
def test_e8_pull_gate():
    """A monster in the zone = no trip (the beat fights it); a trip that sees one come into the zone turns home."""
    lead, ctx, t = _knight(zone=300)
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    lead.point, lead.vec = (feet[0], feet[1] - lead.bar_dy), (-10.0, 0.0)
    ctx.state["mobs_seen"] = [_mob_at_foot((feet[0] + 200, feet[1]), 1280)]
    tg = _tg(lead, ctx)
    tg.leader_body = lambda: feet
    me = types.SimpleNamespace(targeting=tg, account=ctx.account, ctx=ctx, _pull_clean_t=-100.0)
    check(sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=100.0) is False, "E8: a monster in the zone: no trip")
    char = (640.0, 395.0)
    boxes = [_mob_at_foot((feet[0] + 600, feet[1]), 1280)]
    env = types.SimpleNamespace(clock=lambda: 5.0, hp=lambda: 100, leader=lambda: (feet, 3.0, (-1.0, 0.0)),
                                home=lambda: ((feet[0], feet[1] - 137), 60.0, -140.0, (feet[0] + 200, feet[1])),
                                leader_moving=lambda: False, view=lambda: (1280, 960), char=lambda: char,
                                boxes=lambda: list(boxes), event=lambda *a, **k: None,
                                in_zone=lambda p: lead.in_guard(p, 1280))
    trip = pull_trip.Trip(env, 100, 10, 3, 8.0, 50, 60.0, back_px=100)
    trip.t0 = trip._seen_t = 5.0
    why_far = trip._abort()
    boxes.append(_mob_at_foot((feet[0] - 250, feet[1] + 20), 1280))  # gets into the zone, not next to us
    why = trip._abort()
    check(why_far is None and why == "guard", f"E8: a monster gets into the zone mid-trip = back guard ({why_far}, {why})")


# --------------------------------------------------------------------------------- D / F: lock left reasons
def test_lock_metrics():
    ev = [{"kind": "lock_left", "why": w, "t": i} for i, w in enumerate(["dead", "dead", "fled", "dead", "unreachable"])]
    ev += [{"kind": "guard_on", "t": 1}, {"kind": "guard_off", "seconds": 3.5, "t": 4}]
    m = hunt_metrics._locks(ev)
    check(m["switch_while_alive"] == 0 and m["kill_rate_locked"] == 60.0 and m["guard_s"] == 3.5,
          f"D: summary switch_while_alive 0 / kill_rate_locked 60 / guard_s ({m})")
    check(cm.LOCK_LEFT_WHY["fled"] == "fled" and cm.LOCK_LEFT_WHY["town"] == "town" and cm.FLED_SEC == 4.0
          and cm.SWORD_UNREACH_SEC == 6.0, "D: leave only dead / unreachable 6 s / fled 4 s / town")
    src = inspect.getsource(cm.CombatFeature)
    check("not sw and now - getattr(self, \"_melee_switch_t\"" in src and "if not kf and now - switch_t" in src
          and "if not ring and not kf else None" in src,
          "D / F: the switch rules (near_threat / stall / hit / approach / near scan) never run for a hand class")


def test_kill_first_classes():
    acc_w = types.SimpleNamespace(character_class="wizard")
    acc_e = types.SimpleNamespace(character_class="elf")
    acc_k = types.SimpleNamespace(character_class="knight")
    f = cm.CombatFeature._kill_first
    check(not f(types.SimpleNamespace(account=acc_w)) and f(types.SimpleNamespace(account=acc_e))
          and f(types.SimpleNamespace(account=acc_k)), "F: every hand class kills its lock first, the wizard does not")


# ------------------------------------------------------------------------------------------- D next target
def test_next_order():
    """After a kill: (a) at the leader's feet, (b) hitting us, (c) the zone, nearest the leader first."""
    lead, ctx, t = _knight(zone=400)
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    char = (640.0, 395.0)
    tg = _tg(lead, ctx, char=char)
    ctx.state["hp_falling"] = True
    at_leader = _mob_at_foot((feet[0] - 50, feet[1] + 10), 1280)
    on_us = (char[0] + 60, char[1] + 10)
    far_in = _mob_at_foot((feet[0] - 300, feet[1]), 1280)
    near_in = _mob_at_foot((feet[0] + 150, feet[1] - 60), 1280)
    order = tgm.TargetingFeature.pick_order(tg, [far_in, near_in, on_us, at_leader], char)
    # rc13.11.34 A: hitting us first, then at the leader's feet, then the cheapest walk from us (rc13.11.33 (8))
    check(order == [on_us, at_leader, near_in, far_in], f"D: next = on us, at the leader, then the zone by walk ({order})")


# ---------------------------------------------------------------------------------------------- F1 rescue
def test_f1_rescue():
    lead, ctx, t = _knight(zone=400)
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    char = (950.0, 250.0)
    tg = _tg(lead, ctx, char=char)
    lock = _mob_at_foot((feet[0] + 380, feet[1]), 1280)  # A on the zone's edge
    b = _mob_at_foot((feet[0] + 30, feet[1] + 10), 1280)  # B at the leader's feet
    ctx.state["mobs_seen"] = [lock, b]
    c = cm.CombatFeature.__new__(cm.CombatFeature)
    c.ctx, c.targeting = ctx, tg
    lead.hp_now = 35
    p = cm.CombatFeature._rescue_point(c, char, lock, now=100.0)
    check(p == b, f"F1: leader 35 % < 40 and B at its feet -> go to B ({p})")
    c._rescue_t = 100.0
    check(cm.CombatFeature._rescue_point(c, char, lock, now=103.0) is None, "F1: no second rescue within 5 s")
    check(cm.CombatFeature._rescue_point(c, char, lock, now=106.0) == b, "F1: again after 5 s while still low")
    lead.hp_now = 60
    check(cm.CombatFeature._rescue_point(c, char, lock, now=200.0) is None, "F1: leader 60 % -> keep A")
    ctx.account.scan.rescue_hp_pct = 70
    check(cm.CombatFeature._rescue_point(c, char, lock, now=200.0) == b, "F1: the threshold is the user's box (70 %)")
    check(ctx.account.scan.__class__().rescue_hp_pct == 40, "F1: default 40 %")


# --------------------------------------------------------------------------------------------- F2 intercept
def test_f2_intercept():
    """A monster from 600 px coming at the leader (R 400): met on its line ~360 px from the leader."""
    lead, ctx, t = _knight(zone=400)
    feet = (640.0, 300.0)
    _put_feet(lead, t, feet)
    for i in range(4):
        t[0] = 10.0 + 0.4 * i
        _put_feet(lead, t, feet)
        d = 600 - 40 * i  # 100 px/s at the leader
        ctx.state["mobs_seen"] = [_mob_at_foot((feet[0] + d, feet[1]), 1280)]
        lead.protect(1280)
    got = lead.coming(1280)
    check(got is not None, "F2: coming at the leader, in the zone in <= 2 s -> intercept")
    if got:
        spot = got[1]
        check(abs(math.hypot(spot[0] - feet[0], spot[1] - feet[1]) - 360) < 1e-6 and abs(spot[1] - feet[1]) < 1e-6,
              f"F2: the meeting spot is on its line, 360 px from the leader ({spot})")
    check(lead.guard_on and lead.guard_why == "intercept", "F2: the ring is off while meeting it (guard intercept)")
    lead2, ctx2, t2 = _knight(zone=400)
    _put_feet(lead2, t2, feet)
    for i in range(4):  # walking past (distance to the leader constant)
        t2[0] = 10.0 + 0.4 * i
        _put_feet(lead2, t2, feet)
        ctx2.state["mobs_seen"] = [_mob_at_foot((feet[0] + 600, feet[1] - 200 + 40 * i), 1280)]
        lead2.protect(1280)
    check(lead2.coming(1280) is None, "F2: a monster walking past, not at the leader: no intercept")
    m = hunt_metrics._locks([{"kind": "intercept", "first": True, "t": 1.0}, {"kind": "leader_hp", "hp": 90, "drop": 5,
                                                                           "t": 3.0}])
    check(m.get("intercepts") == 1 and m.get("hits_on_leader_after_intercept") == 1, f"F2: summary ({m})")


# --------------------------------------------------------------------------------------------- F3 guard side
def test_f3_side_memory():
    """10 monsters come in from the east: the guard spot moves east (and not before SIDE_TURN_SEC again)."""
    lead, ctx, t = _knight(zone=300, stop=150)
    feet = (640.0, 400.0)
    char = (600.0, 400.0)
    for n in range(10):
        for i, d in enumerate((360, 320, 280)):
            t[0] = 100.0 + 10 * n + 0.3 * i
            _put_feet(lead, t, feet)
            ctx.state["mobs_seen"] = [_mob_at_foot((feet[0] + d, feet[1] + 5), 1280)]
            lead._track(ctx.state["mobs_seen"], 1280, t[0])
    east = lm.direction_index(1, 0)
    check(max(range(8), key=lambda i: lead.side_mem[i]) == east and lead.side_mem[east] > 8,
          f"F3: 10 entries from the east ({[round(v, 1) for v in lead.side_mem]})")
    ctx.state["mobs_seen"] = []
    lead.vec = ((feet[0] - char[0]) / minimap.SCALE, (feet[1] - char[1]) / minimap.SCALE)
    lead.update_side(1280, t[0] + 1)
    g = lead.guard_point(char, 1280)
    check(g[0] > feet[0] + 100 and abs(g[1] - feet[1]) < 2, f"F3: the guard spot is east of the leader ({g})")
    check(any(e["kind"] == "guard_side" for e in ctx.recorder.events), "F3: guard_side logged")
    lead.side_mem = [0, 0, 0, 0, 0, 0, 50.0, 0]
    lead.update_side(1280, t[0] + 5)
    check(lead._side[0] > 0.9, "F3: no turn within SIDE_TURN_SEC")


# ----------------------------------------------------------------------------------------- F4 leader HP
def test_f4_leader_hp():
    ev = [{"kind": "leader_hp", "hp": h, "drop": d, "t": tt} for h, d, tt in
          ((100, 0, 0.0), (90, 10, 10.0), (45, 45, 20.0), (60, 0, 50.0), (58, 2, 55.0))]
    m = hunt_metrics.leader_hp(ev, 60.0)
    check(m["leader_hp_loss_per_min"] == 57.0 and m["leader_hits_n"] == 2 and m["leader_low_s"] == 30.0,
          f"F4: loss 57 %/min, 2 hits >= 5 %, 30 s under 50 % ({m})")
    lead, ctx, t = _knight()
    stats = types.SimpleNamespace(c={}, bump=lambda k, n=1: stats.c.__setitem__(k, stats.c.get(k, 0) + n))
    ctx.stats = stats
    lead.note_leader_hp(80, 0.0)
    lead.note_leader_hp(70, 1.0)
    check(stats.c.get("leader_hp_loss") == 10 and stats.c.get("leader_hits_n") == 1, f"F4: Stats tab counters ({stats.c})")


# --------------------------------------------------------------------------------------------- F5 drawing
def test_f5_draw():
    import cv2
    frame = np.zeros((960, 1280, 3), np.uint8)
    zone = {"c": [640.0, 420.0], "r": 300.0, "stop": 150.0, "crown": [640, 283], "foot_dy": 30.0, "guard": True,
            "lock": [700, 400]}
    img = recm.draw_zone(frame, zone, [(700, 400), (100, 100)])
    check(not frame.any(), "F5: the original frame is never drawn on")
    yellow = (img[..., 0] < 60) & (img[..., 1] > 120) & (img[..., 2] > 120)  # anti-aliased yellow
    ys, xs = np.nonzero(yellow)
    d = np.hypot(xs - 640, ys - 420)
    ring = d[(d > 250) & (d < 350)]
    check(ring.size > 500 and abs(float(np.median(ring)) - 300) <= 1.0, f"F5: circle centre on the feet, R 300 +- 1 px "
          f"(median {float(np.median(ring)) if ring.size else None})")
    check(tuple(img[430, 700]) == (0, 200, 0) and tuple(img[130, 100]) == (0, 0, 255),
          "F5: feet dots green in the zone / red out")
    import tempfile
    tmp = tempfile.mkdtemp()
    acc = _lead(cls="knight", weapon="sword")[1].account
    rec = recm.Recorder(acc, "hunt", root=tmp)
    rec.frame(frame, [(700, 400)], char=(640, 395), extra={"zone": zone})
    files = sorted(os.listdir(rec.path))
    check("f_00001.jpg" in files and os.path.exists(os.path.join(rec.path, "zone", "f_00001_zone.jpg")),
          f"F5: f_00001.jpg clean + zone/f_00001_zone.jpg ({files})")
    clean = cv2.imread(os.path.join(rec.path, "f_00001.jpg"))
    check(int(clean.max()) <= 8, "F5: the training picture has no drawing")
    acc.record.draw_zone = False
    rec2 = recm.Recorder(acc, "hunt", root=tempfile.mkdtemp())
    rec2.frame(frame, [], char=(640, 395), extra={"zone": zone})
    check(not os.path.exists(os.path.join(rec2.path, "zone")), "F5: the Data tab box off = no zone pictures")


# ------------------------------------------------------------------------------------------- F6 two melee
def test_f6_split():
    """rc13.11.32: the F6 split is gone - another melee in the zone west of the leader changes nothing: monsters on
    both sides are ours; guard_side fixed still turns the guard spot."""
    lead, ctx, t = _knight(zone=300, stop=150)
    feet = (640.0, 400.0)
    char = (800.0, 400.0)
    t[0] = 10.0
    _put_feet(lead, t, feet)
    lead.vec = ((feet[0] - char[0]) / minimap.SCALE, 0.0)
    ctx.state["team"] = [(520.0, 410.0)]
    ctx.state["party_melee"] = 1  # rc13.11.31: unread = 0 (no split); the party panel shows another melee icon
    ctx.state["mobs_seen"] = []
    lead.update_side(1280, 10.0)
    check(not hasattr(lead, "split") and lead._side is None, "rc13.11.32: no split, no guard_side 'split'")
    tg = _tg(lead, ctx, char=char)
    west = _mob_at_foot((feet[0] - 150, feet[1]), 1280)
    east = _mob_at_foot((feet[0] + 150, feet[1]), 1280)
    check(not tgm.TargetingFeature.out_of_range(tg, west, char) and not tgm.TargetingFeature.out_of_range(tg, east, char),
          "rc13.11.32: both halves of the zone are ours")
    ctx.account.scan.guard_side = 3
    lead.update_side(1280, 11.0)
    check(lead._side == (0.0, -1.0), "F6: guard_side 3 = up, at once")


def test_ui_and_config():
    from lineage_auto.config.models import ScanSettings, RecordSettings
    from lineage_auto.ui.i18n import I18N
    from lineage_auto.ui.panels import scan_panel
    s = ScanSettings.from_dict({"rescue_hp_pct": 300, "guard_side": 9})
    check((s.rescue_hp_pct, s.guard_side) == (100, 4) and ScanSettings.from_dict({}).rescue_hp_pct == 40,
          "config: rescue 0-100 (40), guard_side 0-4")
    check(RecordSettings.from_dict({}).draw_zone is True, "config: draw_zone on by default")
    check(all(f in scan_panel.PULL_FIELDS for f in ("rescue_hp_pct", "guard_side")), "UI: both boxes in the pull box")
    for lang, tr in I18N.items():
        check(all(k in tr for k in ("scan_rescue_hp", "scan_guard_side", "guard_sides", "rec_draw_zone",
                                    "stats_leader_loss")) and "{zone}" in tr["pull_zone_hint"],
              f"{lang}: strings")
    check("trưởng nhóm" in I18N["vi"]["scan_pull_zone"], "vi: Vùng đánh (px quanh trưởng nhóm)")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
