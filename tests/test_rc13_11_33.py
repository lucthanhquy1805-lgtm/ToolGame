"""rc13.11.33 (prince sword mG1RN30H/rc131132_1213_1429/20261213_161941_hunt): the zone is an ellipse with an exit margin,
the next lock is the cheapest walk, a stuck approach / a lost lock switch at once, the lure walks to aggro distance and
stands, the pull aborts for the leader, a trip's success is judged after it, monster kinds that never follow are left,
the crown slide along our walk is ours (no false leader_moving), fight loop timings. The e2e scenes are
tests/test_combat_e2e.py ad..ai. Run: python tests/test_rc13_11_33.py"""
import json
import math
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat as cm  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features import targeting as tgm  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.vision import minimap  # noqa: E402
from test_rc13_11_29 import _knight, _put_feet, _tg  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131132_1213_1429", "20261213_161941_hunt")
CHAR = (640.0, 380.0)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _foot(p):  # the box centre whose feet are p
    return (p[0], p[1] - lm.MOB_FOOT_DY)


# ------------------------------------------------------------------------------------------ 7 ellipse + margin
def test_ellipse():
    lead, ctx, t = _knight(zone=250, stop=140)
    feet = (700.0, 400.0)
    _put_feet(lead, t, feet)
    sc = ctx.account.scan
    check(ScanSettings().iso_y_factor == 1.0, "7: rc13.11.35 - iso_y_factor is 1.0 (the zone is a circle again)")
    sc.iso_y_factor = 2.0  # (_lead pins the old round zone for the rc13.11.23-32 tests)
    side, below = _foot((feet[0] + 240, feet[1])), _foot((feet[0], feet[1] + 150))
    check(lead.in_guard(side, 1280) and not lead.in_guard(below, 1280),
          "7: 240 px across = in, 150 px down (300 iso) = out at k 2")
    sc.iso_y_factor = 1.0
    check(lead.in_guard(below, 1280), "7: k 1 = the old circle (150 px down in)")
    sc.iso_y_factor, sc.zone_hold_sec, sc.zone_exit_margin_px = 2.0, 1.5, 30
    lead._held = []
    p_in, p_edge = _foot((feet[0] + 245, feet[1])), _foot((feet[0] + 270, feet[1]))
    check(not lead.in_guard(p_edge, 1280), "7: 270 px across, never in = out (margin only for one that was in)")
    lead._held = []
    check(lead.in_guard(p_in, 1280), "7: 245 px = in")
    t[0] += 0.5
    check(lead.in_guard(p_edge, 1280), "7: then 270 px (inside zone + exit margin 30) = still in")
    t[0] += 0.5
    far = _foot((feet[0] + 300, feet[1]))
    check(lead.in_guard(far, 1280), "7: 300 px (past the margin) = still held zone_hold_sec")
    t[0] += 1.6
    check(not lead.in_guard(far, 1280), "7: past the margin for longer than zone_hold_sec = out")


def test_blind_spots():
    from lineage_auto.ui.panels import scan_panel as sp
    check(sp.blind_spots(140, 250, 2.0) == [], "7: defaults (stop 140, zone 250, k 2) see the whole zone")
    miss = dict(sp.blind_spots(300, 400, 1.0))
    check(miss.get("left") == 300 + 400 - sp.VIEW_FROM_US["left"] and "down" in miss and "up" in miss,
          f"7: stop 300 + zone 400 at k 1 = left / up / down unseen with the missing px ({miss})")


# ----------------------------------------------------------------------------------------- 8 cost order
def test_cost():
    lead, ctx, t = _knight(zone=400, stop=140)
    tg = _tg(lead, ctx, char=CHAR)
    tg.minimap = None
    sc = ctx.account.scan
    sc.pull_cluster_px, sc.walk_wall_penalty, sc.iso_y_factor = 80, 10.0, 2.0
    a, b = (CHAR[0] + 100, CHAR[1]), (CHAR[0], CHAR[1] + 60)  # b: 60 px down = 120 iso, farther on the ground
    check(tg.walk_cost(a, CHAR) < tg.walk_cost(b, CHAR), "8: 100 px across costs less than 60 px down (iso)")
    pack = [b, (b[0] + 40, b[1] + 10)]
    check(tg.walk_cost(b, CHAR, pack) < tg.walk_cost(b, CHAR), "8: a neighbour within pull_cluster_px lowers the cost")
    tg.minimap, tg.route = object(), (lambda p: ("blocked", None))
    check(tg.walk_cost(a, CHAR) >= math.hypot(100, 0) + 10 * 20 - 1e-6, "8: a fence on the minimap adds the penalty")


# ------------------------------------------------------------------------------- 10 abort for the leader
def _env(feet, boxes, lhp=100, events=None):
    ev = events if events is not None else []
    return types.SimpleNamespace(
        clock=lambda: 5.0, hp=lambda: 100, leader=lambda: (feet, 3.0, (-1.0, 0.0)),
        home=lambda: ((feet[0], feet[1] - 137), 60.0, -140.0, (feet[0] + 200, feet[1])),
        leader_moving=lambda: False, view=lambda: (1280, 960), char=lambda: CHAR, boxes=lambda: list(boxes),
        event=lambda kind, **k: ev.append(dict(k, kind=kind)), leader_hp=lambda: lhp)


def test_pull_abort():
    lead, ctx, t = _knight(zone=300)
    feet = (600.0, 420.0)
    _put_feet(lead, t, feet)
    boxes, ev = [], []
    env = _env(feet, boxes, events=ev)
    env.in_zone = lambda p: lead.in_guard(p, 1280)
    trip = pull_trip.Trip(env, 100, 10, 3, 8.0, 50, 60.0, lure=True, abort_leader_hp=80)
    trip.t0 = trip._seen_t = 5.0
    check(trip._abort() is None, "10: nothing in the zone, leader at 100 % = go on")
    boxes.append(_foot((feet[0] - 150, feet[1] + 20)))
    why = trip._abort()
    ab = [e for e in ev if e["kind"] == "pull_abort_leader"]
    check(why == "guard" and ab and ab[-1]["why"] == "zone_mob" and ab[-1]["mob_px"] is not None,
          f"10: a fightable monster in the zone = back, pull_abort_leader zone_mob ({why}, {ab})")
    off = pull_trip.Trip(env, 100, 10, 3, 8.0, 50, 60.0, lure=True, abort_zone=False)
    off.t0 = off._seen_t = 5.0
    check(off._abort() is None, "10: pull_abort_on_zone_mob off = the trip goes on")
    boxes.clear()
    env.leader_hp = lambda: 60
    ev.clear()
    why = trip._abort()
    check(why == "guard" and ev and ev[-1]["why"] == "leader_hp" and ev[-1]["leader_hp"] == 60,
          f"10: the leader's bar 60 % < pull_abort_leader_hp 80 = back ({why}, {ev})")


# ------------------------------------------------------------------------- D the crown slide along our walk
def _segments():
    path = os.path.join(REC, "events.jsonl")
    if os.path.exists(path):
        ev = [json.loads(line) for line in open(path, encoding="utf-8")]
        segs = []
        for a, b in ((5.0, 9.1), (74.0, 76.5), (325.0, 329.6)):
            segs.append([(e["t"], tuple(e["crown"]), tuple(e["out"])) for e in ev
                         if e["kind"] == "pull_lead_read" and a <= e["t"] <= b])
        return segs, True
    # the same reads, written down (161941 is not on every machine)
    return [[(5.62, (599, 414), (0, 30)), (6.47, (599, 364), (0, 50)), (7.3, (559, 334), (20, 60)),
             (8.15, (559, 284), (20, 80)), (9.01, (529, 249), (40, 90))],
            [(74.46, (720, 345), (-60, 0)), (75.31, (799, 387), (-120, 0)), (76.13, (899, 347), (-180, 0))],
            [(325.71, (519, 394), (0, -30)), (326.57, (517, 444), (0, -60)), (327.39, (519, 494), (1, -90)),
             (328.23, (499, 539), (21, -110)), (329.49, (381, 550), (70, -115))]], False


def _trip(odo=None):
    env = types.SimpleNamespace(view=lambda: (1280, 960), event=lambda *a, **k: None, clock=lambda: 0.0)
    return pull_trip.Trip(env, 100, 27, 3, 8.0, 50, 60.0, lure=True, leader_abort_steps=4, odo=odo)


def test_odo_segments():
    segs, real = _segments()
    old_hit = []
    for seg in segs:
        trip = _trip()
        hit = False
        for t, crown, out in seg:
            trip.out_vec = out
            hit = hit or trip._leader_left(crown, t)
        old_hit.append(hit)
    check(segs and all(len(s) >= 3 for s in segs) and not any(old_hit),
          f"D: the 3 pull_lead_read segments of 161941 (t 5.6-9.0 / 74.5-76.1 / 325.7-329.5{'' if real else ', written down'})"
          f" = no leader_moving ({old_hit})")
    # the leader really walking: the crown moves across our walk 6 steps and stays there
    trip = _trip()
    moved = False
    for i in range(12):
        trip.out_vec = (0.0, 10.0 * i)
        crown = (600.0 + (130.0 if i >= 3 else 0.0), 400.0 - 2.0 * 10.0 * i)
        moved = moved or trip._leader_left(crown, 1.0 + 0.5 * i)
    check(moved, "D: a crown that moves 130 px across our walk and stays = leader_moving")


def test_odo_scale():
    odo, ev = {"k": None, "samples": []}, []
    for k in (1.5, 1.6, 1.7):
        trip = _trip(odo)
        trip.env.event = lambda kind, **kw: ev.append(dict(kw, kind=kind))
        trip.out_vec = (0.0, 0.0)
        trip._leader_left((600.0, 400.0), 0.0)
        trip.out_vec = (0.0, 50.0)
        trip._leader_left((600.0, 400.0 - k * 50.0), 0.5)
        trip._learn_k()
    check(odo["k"] == 1.6 and ev and ev[-1]["kind"] == "odo_scale" and ev[-1]["k"] == 1.6,
          f"D: 3 trips of crown slide 1.5 / 1.6 / 1.7 x our walk = odo_scale k 1.6 ({odo}, {ev})")
    lo, hi = _trip(odo)._k_range()
    check(lo < 1.6 < hi and hi <= pull_trip.ODO_K_MAX, f"D: the learned scale narrows the band ({lo:.2f}-{hi:.2f})")


# --------------------------------------------------------------------- E lure: walk to aggro, stand, aggro
def test_lure_show():
    ev, clock = [], [10.0]
    mob = [CHAR[0] + 70.0, CHAR[1]]
    env = types.SimpleNamespace(
        clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s) or True, running=lambda: True,
        char=lambda: CHAR, boxes=lambda: [tuple(mob)], view=lambda: (1280, 960),
        event=lambda kind, **k: ev.append(dict(k, kind=kind)))
    trip = pull_trip.Trip(env, 100, 27, 3, 8.0, 50, 60.0, lure=True, aggro_px=80, show_sec=0.8, target_name="오크")
    trip.t0, trip.target = 9.0, tuple(mob)
    trip._track = lambda boxes: None
    why = trip._show(70.0)
    reach = [e for e in ev if e["kind"] == "lure_reach"]
    check(why == "shown" and reach and reach[0]["dist"] == 70 and reach[0]["mob"] == "오크",
          f"E1: within lure_aggro_px = lure_reach {{dist, s}} and back as 'shown' ({why}, {reach})")
    check(trip.aggro is False and any(e["kind"] == "lure_no_aggro" and e["mob"] == "오크" for e in ev)
          and clock[0] - 10.0 >= 0.8 - 1e-6, "E2: a monster that never comes = lure_no_aggro {mob}, stood show_sec")
    ev.clear()
    clock[0] = 20.0
    trip2 = pull_trip.Trip(env, 100, 27, 3, 8.0, 50, 60.0, lure=True, aggro_px=80, show_sec=0.8)
    trip2.t0, trip2.target = 19.0, tuple(mob)
    trip2._track = lambda boxes: None

    def come(s):
        clock[0] += s
        mob[0] -= 20.0
        return True
    env.sleep = come
    trip2._show(70.0)
    check(trip2.aggro and trip2.chasers >= 1 and not any(e["kind"] == "lure_no_aggro" for e in ev),
          f"E2: a monster walking at us while we stand = aggro, counted following ({trip2.chasers})")


# ------------------------------------------------------------------- 11 pull verdict / kinds / E4 pause
class _Lead:
    def __init__(self):
        self.entries = []

    def zone_center(self, w=None):
        return (600.0, 400.0)

    def in_guard(self, p, w=None):
        return math.hypot(p[0] - 600.0, p[1] - 400.0) <= 160


def _sess(tmp):
    ev, counts = [], {}
    rec = types.SimpleNamespace(event=lambda kind, **k: ev.append(dict(k, kind=kind)),
                                count=lambda k, n=1: counts.__setitem__(k, counts.get(k, 0) + n))
    scan = ScanSettings()
    me = types.SimpleNamespace(
        account=types.SimpleNamespace(scan=scan, hunt_map="blessed_orc"),
        ctx=types.SimpleNamespace(recorder=rec, state={}, log=lambda m: None),
        targeting=types.SimpleNamespace(leader=_Lead(), last_monsters=[]))
    return me, ev, counts


def test_pull_verdict():
    me, ev, _c = _sess(None)
    lead = me.targeting.leader
    u = (-1.0, 0.0)
    me._pull_evals = [{"t": 100.0, "dir": u, "out": {"followers_out": 2, "followers_home": 2, "s": 6.0, "aggro": True},
                       "mob": "오크", "home_in": 1}]
    lead.entries = [(102.0, (-0.9, 0.1)), (103.0, (1.0, 0.0))]  # one from the trip's way, one from the other side
    me._zone_kills = [(104.0, (-0.95, 0.05), True)]
    sm.AccountSession._pull_eval_tick(me, now=105.0)
    check(not [e for e in ev if e["kind"] == "pull_result"], "11: no verdict before PULL_KILLS_SEC")
    sm.AccountSession._pull_eval_tick(me, now=110.5)
    res = [e for e in ev if e["kind"] == "pull_result"]
    check(res and res[0]["success"] and res[0]["entered_zone"] == 2 and res[0]["kills_10s"] == 1
          and res[0]["followers_out"] == 2 and res[0]["followers_home"] == 2,
          f"11: 2 followers: one already in at home + one crossing from that way, a kill there = success ({res})")
    # E4: 10 trips without a success = pause x 2 + the orange line
    me._pull_pause_x, me._pull_results = 1, []
    for i in range(10):
        me._pull_evals = [{"t": 200.0 + i * 20, "dir": u, "out": {"s": 5.0}, "mob": None, "home_in": 0}]
        sm.AccountSession._pull_eval_tick(me, now=200.0 + i * 20 + 11)
    check(me._pull_pause_x == 2 and me.ctx.state.get("pull_ineffective") == 2 * me.account.scan.pull_pause_sec
          and any(e["kind"] == "pull_ineffective" for e in ev),
          f"E4: 10 trips with 0 success = the pull pause doubled ({me._pull_pause_x}, {me.ctx.state})")
    me._pull_pause_x = 100
    check(sm.AccountSession._pull_pause_sec(me) == sm.PULL_PAUSE_MAX_SEC, "E4: never past 10 min")


def test_type_skip():
    me, ev, counts = _sess(None)
    tmp = tempfile.mkdtemp(prefix="rc131133_")
    from lineage_auto import app_paths
    old = app_paths.data_path
    app_paths.data_path = lambda name: os.path.join(tmp, name)
    try:
        me._lure_name = lambda rect, p: "슬라임"
        for _ in range(5):
            sm.AccountSession._pull_mob_note(me, "슬라임", {"followers_out": 0, "followers_home": 0, "aggro": False})
        sm.AccountSession._pull_mob_note(me, "오크", {"followers_out": 1})
        saved = json.load(open(os.path.join(tmp, sm.PULL_MOBS_FILE), encoding="utf-8"))
        check(saved == {"blessed_orc": {"슬라임": [5, 0], "오크": [1, 1]}},
              f"11: per-kind lures / follows saved per hunting ground ({saved})")
        sm.AccountSession._lure_name = lambda self, rect, p: "슬라임"
        skip = sm.AccountSession._pull_type_skip(me, None, (100, 100), 50.0)
        sk = [e for e in ev if e["kind"] == "pull_type_skip"]
        check(skip and sk and sk[0]["mob"] == "슬라임" and sk[0]["pct"] == 0 and sk[0]["n"] == 5,
              f"11: a kind under pull_follow_min_pct after 5 lures = not lured, pull_type_skip ({sk})")
        sm.AccountSession._lure_name = lambda self, rect, p: "오크"
        check(not sm.AccountSession._pull_type_skip(me, None, (100, 100), 50.0), "11: a kind with < 5 lures is lured")
        me._mob_stat = None  # loaded back from the file
        check(sm.AccountSession._mob_stats(me).get("슬라임") == [5, 0], "11: the file is read back at the next hunt")
    finally:
        app_paths.data_path = old
        del sm.AccountSession._lure_name


# ---------------------------------------------------------------------------------- 9 / A / B / C metrics
def test_metrics():
    ev = [{"kind": "kill_next", "t": 10.0, "ms": 300}, {"kind": "kill_next", "t": 20.0, "ms": 500},
          {"kind": "follow_click", "t": 21.0}, {"kind": "kill_next", "t": 23.0, "ms": 2600},
          {"kind": "queue_miss", "t": 29.0, "why": "next_gone"}, {"kind": "kill_next", "t": 30.0, "ms": 2100},
          {"kind": "queue_hit", "t": 10.0}, {"kind": "queue_hit", "t": 20.0},
          {"kind": "switch_after_loss", "t": 40.0, "ms": 180, "why": "gone"},
          {"kind": "switch_after_loss", "t": 50.0, "ms": 420, "why": "approach_stuck"},
          {"kind": "approach_stuck", "t": 49.0}, {"kind": "odo_scale", "t": 60.0, "k": 1.55}]
    m = hunt_metrics.metrics(ev, 100.0)
    kn = m["kill_next"]
    check(kn["p50"] == 500 and kn["n"] == 4 and [o["why"] for o in kn["over_2s"]] == ["follow", "hover"],
          f"9: summary kill_next {{p50, p90, over_2s [t, ms, why]}} ({kn})")
    check(m["switch_after_loss_ms"] == {"p50": 180, "p90": 420, "n": 2} and m["approach_stuck"] == 1
          and m["odo_scale"] == 1.55 and m["next_used_pct"] == 50.0,
          f"C / D / B: switch_after_loss_ms, approach_stuck, odo_scale, next_used_pct ({m['switch_after_loss_ms']})")
    pt = hunt_metrics._pull_trips([
        {"kind": "pull_trip", "s": 6.0, "mobs": 2}, {"kind": "pull_trip", "s": 4.0, "mobs": 0},
        {"kind": "pull_result", "success": True, "entered_zone": 2, "s": 6.0, "mob": "오크", "followers_out": 2},
        {"kind": "pull_result", "success": False, "entered_zone": 0, "s": 4.0, "mob": "슬라임"}])
    check(pt["success_pct"] == 50.0 and pt["entered_per_trip"] == 1.0 and pt["s_per_mob"] == 5.0
          and pt["by_mob"] == {"오크": {"n": 1, "follow_pct": 100}, "슬라임": {"n": 1, "follow_pct": 0}},
          f"11: summary pull success %, mobs a trip, s per mob, per kind ({pt})")
    lines, _h = hunt_metrics.report({"pull_trips": pt, "duration_sec": 100}, lambda k, **kw: k + str(sorted(kw.items())))
    check(any(x.startswith("rep_pull_success") for x in lines) and any(x.startswith("rep_pull_mobs") for x in lines),
          "11: Stats tab lines (success %, per-kind table)")


def test_fight_loop():
    from lineage_auto.runtime.recorder import Recorder
    rec = Recorder.__new__(Recorder)
    rec._samples = {}
    laps = cm._Laps(rec)
    for name in ("pace", "cursor", "track"):
        laps.mark(name)
    for v in range(100):
        rec.sample("loop:track", float(v))
    out = rec._loop_ms()
    check(set(out) == {"pace", "cursor", "track"} and out["track"]["n"] == 101 and 48 <= out["track"]["p50"] <= 50 and 88 <= out["track"]["p90"] <= 90,
          f"A1: fight_loop_ms per step p50 / p90 ({out['track']})")
    check(cm.FIGHT_MIN_BEAT_SEC <= 0.05 and cm.FROZEN_SAMPLE_SEC >= 0.3,
          "A2: no fixed 0.1 s sleep a beat (a 50 ms floor), the freeze watch keeps its old sample pace")


def test_settings():
    sc = ScanSettings.from_dict({"iso_y_factor": 9, "zone_exit_margin_px": -5, "approach_stuck_sec": 0,
                                 "next_box_fresh_ms": 99999, "lock_track_px": 1, "lock_lost_sec": 99,
                                 "pull_abort_on_zone_mob": 0, "pull_abort_leader_hp": 150, "follow_track_px": 0,
                                 "pull_success_sec": 0, "pull_follow_min_pct": -1, "lure_aggro_px": 1,
                                 "lure_show_sec": 99})
    check((sc.iso_y_factor, sc.zone_exit_margin_px, sc.approach_stuck_sec, sc.next_box_fresh_ms, sc.lock_track_px,
           sc.lock_lost_sec, sc.pull_abort_on_zone_mob, sc.pull_abort_leader_hp, sc.follow_track_px,
           sc.pull_success_sec, sc.pull_follow_min_pct, sc.lure_aggro_px, sc.lure_show_sec)
          == (1.0, 0, 0.2, 2000, 10, 5.0, False, 100, 5, 1.0, 0, 20, 5.0),
          "settings: every new number is clamped (rc13.11.35: a saved iso_y_factor is ignored = 1.0)")
    d = ScanSettings()
    check((d.iso_y_factor, d.zone_exit_margin_px, d.approach_stuck_sec, d.next_box_fresh_ms, d.lock_track_px,
           d.lock_lost_sec, d.pull_abort_on_zone_mob, d.pull_abort_leader_hp, d.follow_track_px, d.pull_success_sec,
           d.pull_follow_min_pct, d.lure_aggro_px, d.lure_show_sec)
          == (1.0, 30, 1.5, 300, 60, 1.0, True, 80, 40, 6.0, 20, 80, 0.8),
          "settings: the prompt's defaults (iso 1.0: rc13.11.35; approach_stuck 1.5 / lock_lost 1.0: rc13.11.36)")
    from lineage_auto.ui.panels import scan_panel as sp
    from lineage_auto.ui.i18n import I18N
    names = {f[0] for f in sp.FIELDS}
    new = ("iso_y_factor", "zone_exit_margin_px", "approach_stuck_sec", "next_box_fresh_ms", "lock_track_px",
           "lock_lost_sec", "pull_abort_on_zone_mob", "pull_abort_leader_hp", "follow_track_px", "pull_success_sec",
           "pull_follow_min_pct", "lure_aggro_px", "lure_show_sec")
    check(all(n in names for n in new), f"settings: every new number is a Hunt tab box ({[n for n in new if n not in names]})")
    keys = [f[1] for f in sp.FIELDS if f[0] in new]
    miss = [(lang, k) for lang in ("ko", "en", "vi") for k in keys + [k + "_tip" for k in keys] if k not in I18N[lang]]
    check(not miss, f"settings: label + tooltip in VI / EN / KR ({miss})")


def main():
    for fn in (test_ellipse, test_blind_spots, test_cost, test_pull_abort, test_odo_segments, test_odo_scale,
               test_lure_show, test_pull_verdict, test_type_skip, test_metrics, test_fight_loop, test_settings):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - one broken test must not hide the others
            import traceback
            traceback.print_exc()
            check(False, f"{fn.__name__} raised {exc!r}")
    print(f"rc13.11.33: {len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
