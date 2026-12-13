"""rc13.11.32 (mG1RN30H/rc131131_1212_2300/20261213_005742_hunt, prince sword, 144 s, party of 8: 2 wizards, 4 elves, 1
knight: 85 s idle with boxes on screen, 60 s of it "half", 3 locks left "fled" at 55 / 32 / 135 px, 4 empty lure trips).

Every monster in the leader's zone is fought (no F6 half, no crown_kept inside it), a living lock next to us / hitting
someone / taking our damage is never "fled", a monster counted in the zone stays in it zone_hold_sec, rotate falls back
to "always" (the other melee cannot be told apart on screen), the lure trip counts its detours. The e2e scenes are
tests/test_combat_e2e.py aa / ab. Run: python tests/test_rc13_11_32.py"""
import json
import math
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat as cm  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features import targeting as tgm  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.vision import minimap, party_bars  # noqa: E402
from test_rc13_11_29 import _knight, _put_feet, _tg  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131131_1212_2300", "20261213_005742_hunt")
CHAR = (640.0, 380.0)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _zone(feet, crown=None, zone=250, stop=140, hold=1.5, team=()):
    lead, ctx, t = _knight(zone=zone, stop=stop)
    ctx.account.scan.zone_hold_sec = hold
    ctx.account.scan.pull_min_gap_px = 0
    _put_feet(lead, t, feet)
    crown = crown or (feet[0], feet[1] - lead.bar_dy)
    lead.point = crown
    lead.vec = ((crown[0] - CHAR[0]) / minimap.SCALE, (crown[1] + lead.bar_dy - CHAR[1]) / minimap.SCALE)
    tg = _tg(lead, ctx, char=CHAR)
    tg.clock = lambda: t[0]
    tg._bans, tg._name_bans, tg._blocked = [], [], []
    tg.odo, tg.minimap = minimap.Odometry(), None
    tg._players, tg._team, tg._member_bans = [], list(team), []
    tg._zone_busy_t, tg._band_pts = t[0], []
    lead.real_box = lambda p: tg.skip_why(p, zone=False) in (None, "self")
    lead.fightable = lambda p: tg.skip_why(p) in (None, "self")
    ctx.state["char"] = CHAR
    ctx.state["team"] = list(team)
    return lead, ctx, t, tg


def _foot(p):  # the box centre whose feet are p
    return (p[0], p[1] - lm.MOB_FOOT_DY)


# ------------------------------------------------------------------------------- 1 no half, every side of the zone
def test_all_sides():
    """6 ranged + 1 knight round the leader, monsters on 4 sides of the zone, one 37 px from us (005742 t 77.0)."""
    feet = (798.0, 345.0)  # f_00049's zone centre
    team = [(633, 229), (700, 300), (760, 280), (850, 300), (880, 380), (720, 420), (760, 330)]
    lead, ctx, t, tg = _zone(feet, team=team)
    ctx.state["party_melee"] = 1  # the knight's icon on the panel (the old F6 trigger)
    mobs = [_foot((feet[0] - 200, feet[1] + 20)), _foot((feet[0] + 200, feet[1] - 10)),
            _foot((feet[0] + 10, feet[1] - 180)), _foot((feet[0] - 20, feet[1] + 200)),
            (CHAR[0] - 30, CHAR[1] - 20)]  # 37 px from us
    check(math.hypot(mobs[-1][0] - CHAR[0], mobs[-1][1] - CHAR[1]) < 40 and lead.in_guard(mobs[-1], 1280),
          "1: the t 77.0 box 37 px from us is in the zone")
    ctx.state["mobs_seen"] = mobs
    lead.update_side(1280, t[0])
    why = [tgm.TargetingFeature.out_of_range(tg, p, CHAR) for p in mobs]
    check(not any(why), f"1: all 5 boxes on 4 sides are targets (out_of_range {why})")
    check(not hasattr(lead, "split") and not hasattr(lead, "mine") and not hasattr(lead, "_members_in_zone"),
          "1: the F6 split code is gone")
    check(lead.protect(1280) and lead.guard_why == "zone", "1: they guard (protect counts every side)")
    check(lead._side is None, "1: guard_side auto never picks a 'split' side from the members")


# ------------------------------------------------------------------------------------------------ 2 the rotation
def _turn(classes, role="rotate"):
    scan = ScanSettings(pull_role=role)
    evs = []
    ctx = types.SimpleNamespace(state={}, grabber=types.SimpleNamespace(grab_bgr=lambda r: "frame"),
                                recorder=types.SimpleNamespace(event=lambda k, **d: evs.append((k, d)),
                                                               count=lambda *a: None))
    me = types.SimpleNamespace(account=types.SimpleNamespace(scan=scan), ctx=ctx)
    saved = sm.read_panel, party_bars.row_class
    try:
        sm.read_panel = lambda f: [{"row": 0, "grey": False}] + [{"row": i, "grey": False}
                                                                 for i in range(1, len(classes) + 1)]
        party_bars.row_class = lambda f, r: classes[r - 1]
        ok = [sm.AccountSession._pull_turn(me, types.SimpleNamespace(w=1280, h=960), CHAR, None, now)
              for now in (100.0, 110.0, 131.0)]
    finally:
        sm.read_panel, party_bars.row_class = saved
    return ok, evs


def test_rotation_fallback():
    party = ["wizard", "elf", "elf", "elf", "wizard", "elf", "knight"]  # 005742's rows 2-8
    ok, evs = _turn(party)
    fb = [d for k, d in evs if k == "pull_role_fallback"]
    check(all(ok) and len(fb) == 2 and fb[0]["melee"] == 1,
          f"2: rotate with a knight we cannot identify on screen = pull like 'always', event once / 30 s ({fb})")
    ok, evs = _turn(["wizard", "elf", "elf"])
    check(all(ok) and not evs, "2: no other melee = 'always', no fallback event")
    ok, _evs = _turn(party, role="guard")
    check(not any(ok), "2: guard never pulls")
    check("pull_jitter_sec" not in [f[0] for f in __import__("lineage_auto.ui.panels.scan_panel",
                                                             fromlist=["FIELDS"]).FIELDS],
          "2: the jitter box left the Hunt tab (rotate never waits now)")


# --------------------------------------------------------------------------------- 3 a living lock is never fled
def _combat(lead, tg, ctx, hp_falling=False):
    me = types.SimpleNamespace(ctx=ctx, targeting=tg, account=ctx.account)
    me._fled_hold = lambda *a: cm.CombatFeature._fled_hold(me, *a)
    tg.zone_lead = lambda: lead
    ctx.state["hp_falling"] = hp_falling
    return me


def test_fled_hold():
    feet = (600.0, 420.0)
    lead, ctx, t, tg = _zone(feet)
    me = _combat(lead, tg, ctx)
    lock = (CHAR[0] - 30, CHAR[1] - 12)  # 32 px from us (t 76.6)
    _put_feet(lead, t, (CHAR[0] + 400, CHAR[1] - 200))  # the leader walked off: the lock is out of the zone
    lead._held = []
    check(tgm.TargetingFeature.out_of_range(tg, lock, CHAR, keep=True) and tg.last_range_why == "zone",
          "3: the 32 px lock reads 'zone' now")
    d = math.hypot(lock[0] - CHAR[0], lock[1] - CHAR[1])
    check(me._fled_hold(lock, CHAR, d, None, 8.0, 100.0) == "near", "3: within lock_keep_near_px 150 = kept ('near')")
    far = (CHAR[0] - 260, CHAR[1])
    check(me._fled_hold(far, CHAR, 260, None, 8.0, 100.0) is None, "3: 260 px, no hit, no damage = it really ran off")
    check(me._fled_hold(far, CHAR, 260, 95.0, 8.0, 100.0) == "damage", "3: our damage 5 s ago (< melee_max 8) = kept")
    check(me._fled_hold(far, CHAR, 260, 90.0, 8.0, 100.0) is None, "3: damage 10 s ago = no")
    tg._team = [(far[0] + 20, far[1] + 30)]
    check(me._fled_hold(far, CHAR, 260, None, 8.0, 100.0) == "hit", "3: on a member = kept ('hit')")
    ctx.account.scan.lock_keep_near_px = 0
    tg._team = []
    check(me._fled_hold(lock, CHAR, d, None, 8.0, 100.0) is None, "3: lock_keep_near_px 0 = the setting is read")
    ctx.state["hp_falling"] = True
    check(me._fled_hold(lock, CHAR, d, None, 8.0, 100.0) == "hit", "3: hitting us = kept")
    s = ScanSettings.from_dict({})
    check((s.lock_keep_near_px, s.zone_hold_sec) == (150, 1.5)
          and ScanSettings.from_dict({"lock_keep_near_px": 9999, "zone_hold_sec": -1}).lock_keep_near_px == 600,
          "3: defaults 150 px / 1.5 s, clamped")


# ------------------------------------------------------------------------- 4 the crown at the top edge, mobs above
def test_crown_top_edge():
    crown = (560.0, 118.0)  # 005742 t 120.4 (f_00075)
    lead, ctx, t, tg = _zone((560.0, 118.0 + 137), crown=crown)
    above = _foot((520.0, 160.0))  # in the zone, above us
    below = _foot((600.0, 480.0))  # in the zone, below us: walking there pushes the crown over our screen's top
    check(lead.in_guard(below, 1280) and not pull_trip.crown_kept(crown, below, CHAR, 1280, 960),
          "4: a zone box crown_kept would have refused (t 120.6 idle_reason 'crown')")
    for p in (above, below):
        check(not tgm.TargetingFeature.out_of_range(tg, p, CHAR) and tg.skip_why(p) is None,
              f"4: the zone box at {p} is fought (no 'crown' inside the zone)")


# ------------------------------------------------------------------------------------------- 5 the zone hold
def test_zone_hold():
    feet = (640.0, 300.0)
    lead, ctx, t, tg = _zone(feet)
    box = _foot((feet[0] + 200, feet[1]))
    check(lead.in_guard(box, 1280), "5: 200 px from the leader's feet = in the zone")
    _put_feet(lead, t, (feet[0] - 150, feet[1]))  # one frame: the centre jumps 150 px away
    t[0] += 0.3
    check(lead.in_guard(box, 1280) and not tgm.TargetingFeature.out_of_range(tg, box, CHAR),
          "5: the centre jumped one read: the box stays in (zone_hold_sec)")
    _put_feet(lead, t, feet)
    t[0] += 0.3
    check(lead.in_guard(box, 1280), "5: back: still in")
    _put_feet(lead, t, (feet[0] - 150, feet[1]))
    t[0] += 2.0
    check(not lead.in_guard(box, 1280), "5: the centre really moved for 2 s > 1.5 s: out")
    lead2, ctx2, t2, _tg2 = _zone(feet, hold=0.0)
    lead2.in_guard(box, 1280)
    _put_feet(lead2, t2, (feet[0] - 150, feet[1]))
    check(not lead2.in_guard(box, 1280), "5: zone_hold_sec 0 = the old instant test")


# ---------------------------------------------------------------------------------------- 6 the lure trip
def test_trip_detour_counts():
    trip = pull_trip.Trip.__new__(pull_trip.Trip)
    trip.out_vec, trip.tried, trip.target, trip._last_vec = (0.0, 0.0), [], None, None
    trip._shift((50.0, 20.0))
    trip._shift(None)
    trip._shift((-10.0, 5.0))
    check(trip.out_vec == (40.0, 25.0), f"6: every walk (detours too) adds to out_vec ({trip.out_vec})")
    # the crown stood; we detoured 120 px right: crown on screen moved 120 px left = leader still (no leader_moving)
    clk = [0.0]
    env = types.SimpleNamespace(view=lambda: (1280, 960), clock=lambda: clk[0])
    trip.env, trip._lw0, trip._lmove_t, trip.leader_abort_steps = env, None, None, 4.0
    trip.out_vec = (0.0, 0.0)
    trip._leader_left((700.0, 300.0), 0.0)
    trip._shift((120.0, 0.0))
    left = [trip._leader_left((580.0, 300.0), s) for s in (0.5, 1.0, 1.6)]
    check(not any(left), "6: a detour walk is no leader walk")
    trip.detail = None
    check(trip._edge("target_out_of_lead_view") == "edge" and trip.detail == "target_out_of_lead_view",
          "6: an 'edge' end names which edge (pull_back detail)")


def test_screen_far_target_view():
    """005742 t 56.13: target (282, 50), the leader's feet (479, 385): the trip refused it at once ("edge")."""
    feet = (479.0, 385.0)
    tgt = (282.0, 50.0)
    check(not pull_trip.in_lead_view(tgt, feet, 1280, 85), "6: the box centre is outside the leader's 85 % frame")
    import inspect
    src = inspect.getsource(sm.AccountSession._tank_walk)
    check("in_lead_view(p, feet" in src, "6: session picks a lure target with the same centre test as the trip")


# ---------------------------------------------------------------------------- 7 the record: f_00049 / f_00075
def test_record_frames():
    fj = os.path.join(REC, "frames.jsonl")
    if not os.path.exists(fj):
        print(f"skip 7: {fj} not on this machine")
        return
    frames = {d["file"]: d for d in (json.loads(x) for x in open(fj, encoding="utf-8"))}
    for name in ("f_00049.jpg", "f_00075.jpg"):
        d = frames.get(name)
        if d is None:
            continue
        z = d["zone"]
        c, r = z["c"], z["r"]
        lead, ctx, t, tg = _zone((c[0], c[1]), crown=tuple(z["crown"]), zone=r)
        inside = [tuple(h) for h in d["hits"] if math.hypot(h[0] - c[0], h[1] + z["foot_dy"] - c[1]) <= r]
        why = [tgm.TargetingFeature.out_of_range(tg, p, tuple(d["char"])) for p in inside]
        check(len(inside) >= 3 and not any(why), f"7: {name}: {len(inside)} boxes in the zone, all targets ({why})")


def test_idle_zone_metric():
    feet = (640.0, 300.0)
    lead, ctx, t, tg = _zone(feet)
    tg.zone_lead = lambda: lead
    counts = {}
    ctx.recorder = types.SimpleNamespace(count=lambda k, n=1: counts.__setitem__(k, counts.get(k, 0) + n))
    me = types.SimpleNamespace(targeting=tg, ctx=ctx)
    ctx.state["mobs_seen"] = [_foot((feet[0] + 100, feet[1]))]
    for now in (10.0, 10.5, 11.0, 14.0):
        sm.AccountSession._idle_zone(me, CHAR, now)
    check(abs(counts.get("idle_with_zone_mob_s", 0) - 3.0) < 1e-6,
          f"5: idle_with_zone_mob_s = 0.5 + 0.5 + 2 (gap capped) ({counts})")



# ---------------------------------------------------------------- support addendum (wizard m7AJBUJV/wiz_1213_1224)
def _sup(hps, spells, members, grey=()):
    from test_support import Party, setup
    import numpy as np
    from lineage_auto.features import support as sp
    party = Party(hps, grey=grey)
    feat, ctx, clock, events, rect = setup(party, spells=spells)
    sp.hotbar.slot_icon = lambda f, key: np.full((52, 52, 3), 200, np.uint8)  # the fake frame has no hotbar
    ctx.account.support.members = members
    return party, feat, ctx, clock, events, rect


def _row(key, kind="heal", target="party", every=0, hp=70, on=True, name=""):
    from lineage_auto.config.models import SupportSpell
    return SupportSpell.from_dict({"name": name, "page": "F1", "key": key, "role": kind, "target": target,
                                   "repeat_sec": every, "hp_below": hp, "enabled": on})


def test_heal_limit_only_raises():
    from lineage_auto.config.models import SupportMember
    heal = _row("F5", hp=70)
    party, feat, *_ = _sup([100, 50, 80], [heal], [SupportMember(sig="m1", heal_pct=10),
                                                   SupportMember(sig="m2", heal_pct=85)])
    check(feat.hp_limit(heal, party.rows[1]) == 70, "1.1: heal_pct 10 under a 70 % row = healed under 70")
    check(feat.hp_limit(heal, party.rows[2]) == 85, "1.1: heal_pct 85 = healed earlier, under 85")
    from test_rc13_11_4 import _ticks
    _p, f2, _c, clock, events, rect = _sup([100, 50, 100], [heal], [SupportMember(sig="m1", heal_pct=10)])
    _ticks(f2, rect, clock, 4)
    check(any(e["kind"] == "heal" and e["who"] == 1 for e in events), "1.1: the member at 50 % is healed")


def test_heal_missed():
    from lineage_auto.config.models import SupportMember
    from test_support import run
    heal = _row("F5", hp=70)
    heal.mp_stop_pct = 100  # never pressed: MP under the stop
    party, feat, ctx, clock, events, rect = _sup([100, 40], [heal], [SupportMember(sig="m1")])
    counts = {}
    ctx.recorder = types.SimpleNamespace(count=lambda k, n=1: counts.__setitem__(k, counts.get(k, 0) + n),
                                         event=lambda kind, **kw: events.append(dict(kw, kind=kind)), snap=None)
    for _ in range(12):
        run(feat, rect)
        clock.now += 0.5
    miss = [e for e in events if e["kind"] == "heal_missed"]
    check(miss and miss[0]["row"] == 1 and miss[0]["limit"] == 70 and miss[0]["why"] == "mp_stop"
          and "name" in miss[0], f"1.2: heal_missed {{row, name, hp, limit, why}} ({miss[:1]})")
    check(len(miss) <= 2 and counts.get("heal_missed_s_row2", 0) > 0,
          f"1.2: once per heal_miss_warn_sec, heal_missed_s per row ({len(miss)}, {counts.get('heal_missed_s_row2')})")


def test_member_skills():
    from lineage_auto.config.models import SupportMember
    run_fast = _row("F10", kind="buff", every=300, hp=100, name="chay nhanh")
    shared = _row("F11", kind="buff", every=300, hp=100, name="shield")
    a, b = SupportMember(sig="m1", name="A", buffs=[["F1:F10", 0, 0]]), SupportMember(sig="m2", name="B")
    party, feat, *_ = _sup([100, 100, 100], [run_fast, shared], [a, b])
    check(feat.buff_list(party.rows[1], [run_fast, shared]) == [run_fast], "2.1: A gets its own chay nhanh only")
    check(feat.buff_list(party.rows[2], [run_fast, shared]) == [shared], "2.1: B (no list) never gets chay nhanh")
    # 2.2: the row is OFF in the table; A lists it -> still pressed for A (the row gives key / page / time)
    run_fast.enabled = False
    from test_rc13_11_4 import _ticks
    party, feat, ctx, clock, events, rect = _sup([100, 100, 100], [run_fast], [a, b])
    _ticks(feat, rect, clock, 8)
    who = sorted({e["who"] for e in events if e["kind"] == "buff_cast"})
    check(who == [1], f"2.2: a row that is off still goes to the member that lists it, nobody else ({who})")


def test_config_warnings():
    from lineage_auto.config.models import SupportMember, SupportSettings
    from lineage_auto.features.support import config_warnings
    s = SupportSettings(spells=[_row("F5", hp=70), _row("F10", kind="buff", every=300, hp=100, name="chay nhanh")],
                        members=[SupportMember(sig="self"), SupportMember(sig="a", heal_pct=10),
                                 SupportMember(sig="b", name="Bo", buffs=[["F1:F10", 0, 5]]),
                                 SupportMember(sig="c", heal_pct=85)])
    low, hp = config_warnings(s)
    check(low == ["#1"], f"1.1: a heal % under the row's is named on the orange line ({low})")
    check(hp == [("Bo", "chay nhanh", 5)], f"2.3: a timed buff with HP < 5 % is warned about ({hp})")


def test_dedupe_members():
    import numpy as np
    from lineage_auto.config.models import SupportMember
    rng = np.random.default_rng(7)
    x0, x1, dy0, dy1 = party_bars.NAME_BOX
    people = [party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.8) for _ in range(7)]
    saved = [SupportMember(sig="self")] + [SupportMember(sig=p) for p in people]
    saved += [SupportMember(sig=people[0], buffs=[["F1:F10", 0, 0]]), SupportMember(sig=people[1], name="Two"),
              SupportMember(sig=people[2], heal_pct=85)]
    _p, feat, ctx, *_ = _sup([100], [], saved)
    check(len(ctx.account.support.members) == 11, "10 entries + self")
    feat.dedupe_members()
    ms = [m for m in ctx.account.support.members if m.sig != "self"]
    by = {m.sig: m for m in ms}
    check(len(ms) == 7 and by[people[0]].buffs == [["F1:F10", 0, 0]] and by[people[1]].name == "Two"
          and by[people[2]].heal_pct == 85, f"3: 10 entries / 7 people -> 7, buffs / name / heal kept ({len(ms)})")
    labels = [ctx.account.support.member_label(m) for m in ms]
    check(labels == [m.name or f"#{i}" for i, m in enumerate(ms, 1)] and "Two" in labels and "00000000" not in labels,
          f"3: labels = name or #N ({labels})")



# ---------------------------------------------------------------- support addendum 2 (m7AJBUJV/wiz_1213_1241)
def _f10_party(dead_row=None):
    from lineage_auto.config.models import SupportMember
    run_fast = _row("F10", kind="buff", every=1200, hp=100, name="chay nhanh")
    run_fast.order = "key_click"
    party, feat, ctx, clock, events, rect = _sup([100, 100, 100], [run_fast],
                                                 [SupportMember(sig="m1", buffs=[["F1:F10", 0, 0]]),
                                                  SupportMember(sig="m2", buffs=[["F1:F10", 0, 0]])])
    press, st = ctx.input.press, {"dead": dead_row}

    def maybe_dead(k):  # the game ignores F10 while the mouse is on that row's name
        moves = [y for kind, y in party.log if kind == "move"]
        party.dead_key = st["dead"] is not None and bool(moves) and abs(
            moves[-1] - party_bars.row_click(st["dead"])[1]) < 5
        press(k)
    ctx.input.press = maybe_dead
    return party, feat, ctx, clock, events, rect, st


def test_dead_member_next_at_once():
    party, feat, ctx, clock, events, rect, st = _f10_party(dead_row=1)
    feat.tick(rect)
    got = [(e["who"], round(clock.now, 1)) for e in events if e["kind"] == "buff_cast"]
    fails = [e for e in events if e["kind"] == "spell_fail"]
    check([w for w, _t in got] == [2] and fails and fails[0]["reason"] == "no_effect_member"
          and fails[0]["retry_s"] == 5.0, f"B1: row 2 dead -> row 3 pressed in the same tick ({got}, {fails[:1]})")
    check(not feat._paused.get("F1:F10"), "B1: the slot is not paused 60 s for one dead press")
    clock.now += 0.5
    feat.tick(rect)
    status = {w: s for _sk, w, s, _v in ctx.state["support_member_buffs"]}
    check(status == {"#1": "dead", "#2": "done"}, f"B4: status lines say why ({ctx.state['support_member_buffs']})")
    st["dead"] = None
    t0, due = clock.now, feat._dead_wait[("m1", "F1:F10")]
    dead_t = due - feat.settings.buff_dead_retry_sec
    while clock.now - t0 < 7 and len([e for e in events if e["kind"] == "buff_cast"]) < 2:
        feat.tick(rect)
        clock.now += 0.5
    again = [(e["who"], round(clock.now - dead_t, 1)) for e in events if e["kind"] == "buff_cast"][1:]
    check(again and again[0][0] == 1 and 5.0 <= again[0][1] <= 6.5,
          f"B1: row 2 tried again after buff_dead_retry_sec 5 ({again})")


def test_dead_slot_pause_rule():
    party, feat, ctx, clock, events, rect, st = _f10_party(dead_row=1)
    feat.settings.buff_dead_retry_sec = 1.0
    feat.tick(rect)  # row 2 dead, row 3 ok
    feat.timers.clear()
    for rd in feat._rounds.values():
        rd["done"].clear()
    feat._ok_slots.discard("F1:F10")
    feat._dead_seq["F1:F10"] = ["m1", "m1"]
    clock.now += 2
    feat.tick(rect)
    check(not feat._paused.get("F1:F10"), "B1: 3 dead in a row on ONE member = no 60 s pause")
    feat._dead_seq["F1:F10"] = ["m1", "m2"]
    clock.now += 2
    feat._dead_wait.clear()
    feat.tick(rect)
    check(feat._paused.get("F1:F10", 0) > clock.now + 50, "B1: 3 dead in a row on 2 members = the slot waits 60 s")


def test_buff_between_heals_after_max_wait():
    from lineage_auto.config.models import SupportMember
    heal = _row("F5", hp=70)
    run_fast = _row("F10", kind="buff", every=1200, hp=100, name="chay nhanh")
    party, feat, ctx, clock, events, rect = _sup([100, 60, 100], [heal, run_fast],
                                                 [SupportMember(sig="m1"), SupportMember(sig="m2", buffs=[["F1:F10", 0, 0]])])
    feat.settings.buff_between_sec = 0  # the game PC's config: "never" (143930)
    counts = {}
    ctx.recorder = types.SimpleNamespace(count=lambda k, n=1: counts.__setitem__(k, counts.get(k, 0) + n),
                                         event=lambda kind, **kw: events.append(dict(kw, kind=kind)), snap=None)
    t0, first = clock.now, None
    while clock.now - t0 < 20:
        party.rows[1]["hp"] = 60  # healed, hit again: someone always under 70 %, nobody under danger 50 %
        feat.tick(rect)
        clock.now += 0.5
        if first is None and any(e["kind"] == "buff_cast" for e in events):
            first = clock.now - t0
    heals = sum(e["kind"] == "heal" for e in events)
    check(first is not None and 7.5 <= first <= 11, f"B2: the buff goes between two heals after ~8 s ({first}, {heals} heals)")
    mb = {k: v for k, v in counts.items() if k.startswith("mb|")}
    check(mb.get("mb|#2|chay nhanh|done") == 1 and mb.get("mb|#2|chay nhanh|wait_heal_s", 0) >= 6,
          f"B5: member_buffs counts ({mb})")
    from lineage_auto.runtime.recorder import _member_buffs
    check(_member_buffs(counts)["#2"]["chay nhanh"]["done"] == 1, "B5: summary member_buffs {member: {skill: {...}}}")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
