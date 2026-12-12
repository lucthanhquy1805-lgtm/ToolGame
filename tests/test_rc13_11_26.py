"""rc13.11.26: the tank pull with ONE stop distance (scan.leader_stop_px) - the follow ring and the pull trip's walk
back aim at the same spot (LeaderHome.guard_point); every monster seen on the way gets one hit until M follow; boxes
on screen first (guard zone = fought there, farther = a targeted trip); burst / leash aborts; the group healed before
a trip; the direction memory.

Evidence: mG1RN30H/logs_rc131116_2143/upd_2216/upd_1209_2131/rc131125_1210_1515/20261210_171153_hunt (knight,
leader_stop_px 200, pull_r_px 100): pull_skip_mob x2, pull_home 81-84 px while follow_stop p50 209 px.
The real session loop: tests/test_combat_e2e.py r r2 r3 s s2 s3 t6 u.
Run: python tests/test_rc13_11_26.py
"""
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features.pull_trip import Planner, Trip  # noqa: E402
from test_rc13_11_20 import CHAR, World, _ev  # noqa: E402
from test_rc13_11_23 import _lead, _vec  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def run(w, idx=6, steps=27, mobs=3, far=8.0, hp=50, max_sec=60.0, **kw):
    kw.setdefault("guard_px", 50)  # the guard-zone rule has its own tests (session / e2e u): here the trip itself
    return Trip(w.env(), 100, steps, mobs, far, hp, max_sec, **kw).run(idx)


def test_way_hits_and_home():
    """Tests 2 / 3 / 5: 3 monsters on the way (the 171153 trip 1 passed 2 without a hit) -> one hit each, 3 follow ->
    back, home on the stop distance 200 and 80 (+- 30 px)."""
    for stop in (200.0, 80.0):
        lead = (stop, 0.0)  # E of us: the trip goes N
        way = [(10.0, -120.0), (-20.0, -200.0), (15.0, -280.0)]
        w = World(mobs=way, lead=lead, stop=stop)
        out = run(w)
        check(not _ev(w, "pull_skip_mob") and out["hits"] == 3 and all(m["follow"] for m in w.mobs),
              f"stop {stop:.0f}: the 3 on the way hit once each ({out['hits']} hits)")
        check(out["why"] == "enough" and not out["over_m"], f"stop {stop:.0f}: 3 follow -> back ({out['why']})")
        check(out["home"] is not None and abs(out["home"] - stop) <= pull_trip.HOME_TOL_PX,
              f"stop {stop:.0f}: pull_home {out['home']} px (err {out['home_err_px']})")


def test_pack_m3():
    """Test 7: a pack of 6 on the way, M = 3 -> only 3 hit, back with 3."""
    pack = [(dx, -160.0 + dy) for dx, dy in ((0, 0), (40, 10), (-40, 10), (0, 40), (40, -30), (-40, -30))]
    w = World(mobs=pack, lead=(200.0, 0.0), stop=200.0)
    out = run(w)
    check(out["hits"] == 3 and sum(m["follow"] for m in w.mobs) == 3, f"6 in the pack, M 3: 3 hit ({out['hits']})")
    check(not out["over_m"], f"never more than M ({out['following_out']})")


def test_burst():
    """Test 8: HP -35 % within 2 s mid-trip -> back at once (burst)."""
    w = World(lead=(200.0, 0.0), stop=200.0)
    hp = {"v": 100}
    w.hp_ = lambda: hp["v"]
    old = w.sleep

    def sleep(s):
        if w.t >= 2.0 and hp["v"] == 100:
            hp["v"] = 80
        elif w.t >= 3.0 and hp["v"] == 80:
            hp["v"] = 65  # 35 % lost within ~1 s, still over pull_abort_hp 50
        return old(s)
    w.sleep = sleep
    out = run(w, burst_pct=30)
    check(out["why"] == "burst", f"HP 100 -> 65 in ~1 s: back burst ({out['why']})")


def test_targeted():
    """Test 6 (trip half): a box seen 3 x the stop distance off -> a targeted trip: one hit, back ("hit")."""
    w = World(mobs=[(0.0, -300.0), (300.0, 200.0)], lead=(200.0, 0.0), stop=200.0)
    out = run(w, target=w.scr(w.mobs[0]["p"]))
    check(out["why"] == "hit" and out["hits"] == 1 and w.mobs[0]["follow"] and not w.mobs[1]["follow"],
          f"targeted: the one box hit, back ({out['why']}, {out['hits']} hits)")
    check(out["targeted"] and abs(out["home_err_px"]) <= pull_trip.HOME_TOL_PX, f"home on 200 px ({out['home']})")


def test_leash_edge():
    """Test 11: S 0, a monster running off to the side: the crown near our screen's edge stops the trip (leash)."""
    w = World(mobs=[(-560.0, 0.0)], lead=(60.0, 0.0), stop=80.0)
    out = run(w, idx=4, steps=0)
    stops = _ev(w, "pull_leash_stop")
    check(out["why"] == "leash" and stops, f"crown <= {pull_trip.CROWN_EDGE_PX} px from the edge: leash ({out['why']})")
    w = World(lead=(60.0, 0.0), stop=80.0)
    out = run(w, idx=4, steps=0, leash_px=200)
    check(out["why"] == "leash" and out["dist_px"] <= 220, f"pull_leash_px 200: back at ~200 px ({out['dist_px']})")


def test_planner_memory():
    """Test 10: N stuck 3 trips, E met monsters -> the next free trip goes E (explore off)."""
    p = Planner(explore=0.0)
    for _ in range(3):
        p.result(6, good=True, mobs=0, stuck=2)  # N
        p.result(0, good=True, mobs=3, stuck=0)  # E
    check(p.choose({}, to_leader=(-1.0, 0.0)) == 0, f"E chosen ({p.last}, mem N {p.mem[6]}, E {p.mem[0]})")
    q, r = Planner(explore=1.0), Planner(explore=0.0)
    check([q.choose({}, to_leader=(-1.0, 0.0)) for _ in range(8)] == [r.choose({}, to_leader=(-1.0, 0.0)) for _ in range(8)],
          "nothing remembered: no random pick (the round robin explores)")
    q.result(0, good=True, mobs=1)
    picks = {q.choose({}, to_leader=(-1.0, 0.0)) for _ in range(40)}
    check(len(picks) > 1 and 4 not in picks, f"remembered + explore: other allowed ways tried, never toward the leader {picks}")


def test_one_spot():
    """Rule 8: the follow click and the trip's walk back aim at LeaderHome.guard_point; stop_px = leader_stop_px."""
    lead, ctx, t = _lead(cls="knight", weapon="sword")
    ctx.account.scan.melee_pull, ctx.account.scan.leader_stop_px, ctx.account.scan.pull_r_px = True, 200, 100
    lead.vec, lead.src, lead._seen_t, lead._active = _vec(15.0, -1.0, 0.0), "screen", 0.0, True
    check(lead.stop_px(1280) == 200, f"stop_px = leader_stop_px whatever R ({lead.stop_px(1280)})")
    g = lead.guard_point(CHAR, 1280)
    crown = (CHAR[0] + lead.vec[0] * 1.0 * 1280 / 1280 * lm_scale(), CHAR[1])
    check(abs(math.hypot(g[0] - crown[0], g[1] - crown[1]) - 200) < 1, f"guard spot 200 px from the crown ({g})")
    rect = types.SimpleNamespace(w=1280, h=960)
    from lineage_auto.runtime import session as sm
    p = sm._follow_point(rect, CHAR, lead, lead.px(1280), None)
    check(p is not None and abs(p[1] - CHAR[1]) < 2 and p[0] < CHAR[0], f"the follow click heads for that spot ({p})")


def lm_scale():
    from lineage_auto.vision import minimap
    return minimap.SCALE


def test_ring_hold():
    """Rule 6 / C1: no step out of the ring while a monster is on screen or within PULL_QUIET_SEC of a return; a box in
    the guard zone keeps us where we fight (no follow out of it); otherwise the ring rule is the rc13.11.25 one."""
    from lineage_auto.features import leader as lm
    lead, ctx, t = _lead(cls="knight", weapon="sword")
    sc = ctx.account.scan
    sc.melee_pull, sc.leader_stop_px = True, 200
    lead.vec, lead.src, lead._seen_t, lead._active = _vec(6.0, -1.0, 0.0), "screen", 0.0, True  # too close
    lead.point = (CHAR[0] + lead.vec[0] * lm_scale(), CHAR[1])
    lead.bar_dy = 137
    t[0] = 100.0
    check(lead.off_ring(1280) is not None and lead.off_ring(1280) < 0, "too close, nothing round: step out (rc13.11.25)")
    ctx.state["pull_home_t"] = 95.0
    check(lead.off_ring(1280) is None, "5 s after a trip came home: no step out")
    ctx.state["pull_home_t"] = 100.0 - lm.PULL_QUIET_SEC - 1
    ctx.state["mobs_seen"] = [(CHAR[0] + 300, CHAR[1] + 250)]
    check(lead.off_ring(1280) is None, "a monster on screen: no step out")
    lead.vec = _vec(18.0, -1.0, 0.0)  # too far (~250 px)
    lead.point = (CHAR[0] + lead.vec[0] * lm_scale(), CHAR[1])
    ctx.state["char"] = CHAR
    feet = lead.body(1280)
    ctx.state["mobs_seen"] = [(feet[0] - 150, feet[1] + 100)]  # rc13.11.29: the zone is round the leader's feet
    check(lead.off_ring(1280) is None, "a box in the guard zone: fight it there, no follow")
    ctx.state["mobs_seen"] = [(feet[0] - 400, feet[1] - 150)]  # past pull_zone_px of the leader's feet
    check(not lead.in_guard(ctx.state["mobs_seen"][0], 1280), "rc13.11.29: past R from the leader's feet = out of the zone")
    ctx.state["mobs_seen"] = []
    t[0] += lm.GUARD_CLEAR_SEC + 0.1  # rc13.11.29 B: the guard ends GUARD_CLEAR_SEC after the zone went clean
    check(lead.off_ring(1280) is not None and lead.off_ring(1280) > 0, "nothing in the zone: walk back to the ring")
    sc.melee_pull = False
    ctx.state["mobs_seen"] = [(lead.point[0] + 150, lead.point[1] + 120)]
    check(lead.off_ring(1280) is not None, "pull off: the rc13.11.25 ring rule unchanged (test 4)")


def test_pull_hold():
    """Test 9 / C3: a member at 55 % (party 60) holds the trip (pull_hold, once per 10 s); 70 % = go; poison holds."""
    from lineage_auto.config.models import AccountSettings
    from lineage_auto.runtime import session as sm
    acc = AccountSettings(character_class="knight")
    rows = [{"row": 0, "hp": 100}, {"row": 1, "hp": 55, "grey": False, "status": ""}]
    events = []
    rec = types.SimpleNamespace(event=lambda k, **d: events.append((k, d)), count=lambda *a: None)
    me = types.SimpleNamespace(account=acc, ctx=types.SimpleNamespace(recorder=rec, log=lambda m: None,
                                                                      grabber=types.SimpleNamespace(grab_bgr=lambda r: None)))
    old = sm.read_panel
    sm.read_panel = lambda frame: rows
    try:
        why = sm.AccountSession._pull_hold(me, None, 100, 0.0)
        check(why and why["why"] == "party_hp" and why["hp"] == 55, f"member 55 % < 60: hold ({why})")
        sm.AccountSession._pull_hold(me, None, 100, 3.0)
        sm.AccountSession._pull_hold(me, None, 100, 11.0)
        check([k for k, _d in events].count("pull_hold") == 2, f"pull_hold once per 10 s ({len(events)})")
        rows[1]["hp"] = 70
        check(sm.AccountSession._pull_hold(me, None, 100, 12.0) is None, "member 70 %: go")
        rows[1]["status"] = "poison"
        check(sm.AccountSession._pull_hold(me, None, 100, 13.0)["why"] == "poison", "a poisoned member: hold")
        rows[1].update(status="", grey=True, hp=10)
        check(sm.AccountSession._pull_hold(me, None, 100, 14.0) is None, "a grey member does not count")
        check(sm.AccountSession._pull_hold(me, None, 70, 15.0)["why"] == "self_hp", "our HP 70 < 80: hold")
    finally:
        sm.read_panel = old


def test_metrics():
    from lineage_auto.runtime.hunt_metrics import metrics
    ev = [{"kind": "pull_settings", "t": 0, "on": True, "mobs": 3, "stop_px": 200},
          {"kind": "pull_home", "t": 20, "dist_px": 210, "home_err_px": 10},
          {"kind": "follow_start", "t": 25, "px": 150},  # a step OUT 5 s after a return: counted
          {"kind": "follow_start", "t": 50, "px": 260},  # a step in: not counted
          {"kind": "pull_trip", "t": 20, "why": "enough", "mobs": 3, "following_out": 3, "s": 12.0, "hits": 3,
           "home_err_px": 10, "targeted": False, "over_m": False, "dir_scores": [[1, 0]] * 8},
          {"kind": "pull_trip", "t": 60, "why": "hit", "mobs": 1, "following_out": 4, "s": 6.0, "hits": 1,
           "home_err_px": -25, "targeted": True, "over_m": True},
          {"kind": "pull_kill", "t": 30, "near": True, "after_trip": True},
          {"kind": "pull_kill", "t": 40, "near": False, "after_trip": False},
          {"kind": "pull_hold", "t": 45, "why": "party_hp"}]
    p = metrics(ev, 120.0)["pull_trips"]
    check(p["pull_home_err_px"]["p90"] == 25 and p["screen_far_pulls"] == 1 and p["pull_over_m"] == 1,
          f"home err / targeted / over M ({p})")
    check(p["fights_near_leader_pct"] == 50.0 and p["screen_kills_before_pull"] == 1 and p["step_out_after_home"] == 1
          and p["pull_hold"] == 1, "near-leader share, screen kills, step out after home, holds")


def test_lure_free():
    """rc13.11.27: a free trip hits nothing; an aggressive monster within pull_back_px of us = back (near), it follows,
    home on the stop distance."""
    w = World(aggro=[(0.0, -200.0)], lead=(200.0, 0.0), stop=200.0)  # this world's monsters aggro within 70 px
    out = run(w, back_px=60)
    check(not w.drags and out["hits"] == 0, f"no drag on a lure trip ({len(w.drags)})")
    check(out["why"] == "near" and _ev(w, "pull_near"), f"a monster within 60 px: back ({out['why']})")
    check(w.mobs[0]["follow"], "the aggressive one follows us home")
    check(out["home"] is not None and abs(out["home_err_px"]) <= pull_trip.HOME_TOL_PX,
          f"home 200 +- 30 px ({out['home']})")
    w = World(lead=(200.0, 0.0), stop=200.0)
    out = run(w, back_px=150)
    check(out["why"] in ("empty", "leash") and not w.drags, f"nothing seen: the whole walk, back ({out['why']})")


def test_lure_targeted():
    """rc13.11.27: a box seen past the zone -> walk toward it, turn at pull_back_px from it, no hit."""
    w = World(mobs=[(0.0, -320.0)], lead=(200.0, 0.0), stop=200.0)
    out = run(w, back_px=150, target=w.scr(w.mobs[0]["p"]))
    near = _ev(w, "pull_near")
    check(out["why"] == "near" and near and near[0]["px"] <= 150 and not w.drags,
          f"walked toward it, back at {near[0]['px'] if near else None} px, no drag ({out['why']})")


def test_config_ui():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.ui.i18n import I18N
    from lineage_auto.ui.panels import scan_panel
    s = ScanSettings()
    check((s.pull_zone_px, s.pull_back_px, s.pull_burst_pct, s.pull_min_hp, s.pull_party_hp, s.pull_leash_px)
          == (400, 150, 30, 80, 60, 0), "defaults: zone 400 px, back at 150 px, burst 30 %, HP 80 / party 60 %, leash 0")
    b = ScanSettings.from_dict({"pull_zone_px": 5000, "pull_back_px": 1, "pull_burst_pct": 1, "pull_leash_px": -5})
    check((b.pull_zone_px, b.pull_back_px, b.pull_burst_pct, b.pull_leash_px) == (1000, 50, 5, 0), "typed values clamped")
    for f in ("pull_zone_px", "pull_burst_pct", "pull_min_hp", "pull_party_hp", "pull_leash_px"):  # rc13.11.30: no back_px row
        check(f in scan_panel.PULL_FIELDS and f in [x[0] for x in scan_panel.FIELDS], f"Hunt tab row {f}")
    for f in ("pull_r_px", "pull_far_sec"):  # rc13.11.30: pull_mobs is a row again (followers to bring back)
        check(f not in scan_panel.PULL_FIELDS, f"{f}: no row (a lure trip hits nothing)")
    for lang, t in I18N.items():
        check(all(k in t for k in ("scan_pull_zone", "scan_pull_back", "scan_pull_burst", "scan_pull_min_hp",
                                   "scan_pull_party_hp", "scan_pull_leash", "pull_mem_clear")), f"{lang}: the new strings")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
