"""rc13.11.30 (user, mG1RN30H/rc131129_1212_2117): the prince read as the party leader, lure trips that hit nothing
and count who follows, the leader's view frame, no living lock left, a clean stop, the leader followed while it walks,
idle warning, detector rate range, light records, the Stats report, the pull rotation, box feet.

Run: python tests/test_rc13_11_30.py"""
import json
import math
import os
import sys
import tempfile
import time
import types

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.control.controller import InputController  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features.self_active import SelfActive  # noqa: E402
from lineage_auto.runtime import detector as dm  # noqa: E402
from lineage_auto.runtime import hunt_metrics, recorder as recm  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.vision import party_bars, party_minimap, party_screen  # noqa: E402
from lineage_auto.vision.yolox_mobs import Pt  # noqa: E402

FAILS = []
REC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "records_game", "mG1RN30H",
                   "rc131129_1212_2117", "20261212_211942_hunt")


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# ------------------------------------------------------------------------------------------------ 0 leader row
def test_leader_row_real():
    frames = [os.path.join(REC, f) for f in ("f_00001.jpg", "f_00058.jpg")]
    if not all(os.path.exists(f) for f in frames):
        print("skip: 211942 frames not on this machine")
        return
    for f in frames:
        img = cv2.imread(f)
        check(party_minimap.leader_row(img) == 5 and party_minimap.self_is_leader(img) is False,
              f"0: {os.path.basename(f)} - the crown on 길이다's row (index 5), the prince's crown icon is not it")
    img = cv2.imread(frames[0])
    moved = img.copy()  # the real small crown (y 531-545, x 22-37) put on OUR row's phase (row 0: y 289)
    crown = img[529:547, 20:40].copy()
    moved[529:547, 20:40] = img[529:547, 0:20].mean(axis=(0, 1)).astype(img.dtype)
    moved[287:305, 20:40] = crown
    check(party_minimap.leader_row(moved) == 0 and party_minimap.self_is_leader(moved) is True,
          "0: the small crown on row 1 (us) = we lead")


def test_leader_conflict():
    from test_rc13_11_23 import _lead
    lead, ctx, _t = _lead(cls="prince", weapon="sword")
    saved = party_minimap.self_is_leader, party_screen.find
    try:
        party_minimap.self_is_leader = lambda frame: True
        party_screen.find = lambda frame, char=None: (700, 240)  # a crowned bar over ANOTHER character
        frame = cv2.imread(os.path.join(REC, "f_00001.jpg")) if os.path.exists(REC) else __import__("numpy").zeros(
            (960, 1280, 3), "uint8")
        for _ in range(3):
            lead.update(frame, 1280, char=(640, 395))
    finally:
        party_minimap.self_is_leader, party_screen.find = saved
    check(not lead.self_leader and any(e["kind"] == "leader_conflict" for e in ctx.recorder.events),
          "0: panel says 'we lead' but a crown stands over another character = trust the screen, event leader_conflict")


# ------------------------------------------------------------------------------------------------- 1 / 2 lure trip
class Env:
    """A flat world: the leader's feet fixed in world px, monsters in world px (some chase), we walk where we click."""

    def __init__(self, mobs, chase=(), feet=(640.0, 395.0), us=(640.0, 395.0)):
        self.t, self.us, self.feet = 0.0, list(us), feet
        self.mobs = [list(m) for m in mobs]
        self.chase = set(chase)  # indexes that follow once we came within AGGRO
        self.awake = set()
        self.clicks, self.drags, self.events = [], [], []
        self.lead_dx = 0.0  # the leader walks this many px / s to the right
        self._w = None

    # screen = world - us + (640, 395)
    def _s(self, p):
        return (p[0] - self.us[0] + 640.0, p[1] - self.us[1] + 395.0)

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.feet = (self.feet[0] + self.lead_dx * s, self.feet[1])
        for i, m in enumerate(self.mobs):
            if math.hypot(m[0] - self.us[0], m[1] - self.us[1]) <= 140 and i in self.chase:
                self.awake.add(i)
            if i in self.awake:  # runs to us, stops 40 px off
                dx, dy = self.us[0] - m[0], self.us[1] - m[1]
                d = math.hypot(dx, dy)
                if d > 40:
                    k = min(1.0, 200 * s / d)
                    m[0] += dx * k
                    m[1] += dy * k
        return True

    def running(self):
        return True

    def view(self):
        return 1280, 960

    def char(self):
        return (640.0, 395.0)

    def boxes(self):
        return [self._s(m) for m in self.mobs]

    def leader(self):
        f = self._s(self.feet)
        n = math.hypot(f[0] - 640, f[1] - 395) or 1.0
        return f, n / 20.0, ((f[0] - 640) / n, (f[1] - 395) / n)

    def home(self):
        f = self._s(self.feet)
        crown = (f[0], f[1] - 137)
        d = math.hypot(crown[0] - 640, crown[1] - 395)
        n = d or 1.0
        goal = (crown[0] - (crown[0] - 640) / n * 80, crown[1] - (crown[1] - 395) / n * 80)
        return crown, d, d - 80, goal

    def leader_moving(self):
        return bool(self.lead_dx)

    def hp(self):
        return 100

    def following(self):
        return len(self.awake)

    def walked(self):
        w, self._w = self._w, None
        return w

    def drag(self, p):
        self.drags.append(p)
        raise AssertionError("a lure trip never drags")

    def click(self, p):
        self.clicks.append(p)
        dx, dy = p[0] - 640.0, p[1] - 395.0
        self.us = [self.us[0] + dx, self.us[1] + dy]
        self._w = (math.hypot(dx, 2 * dy) / 20.0, (dx, dy))

    def event(self, kind, **data):
        self.events.append((kind, data))

    def in_zone(self, p):
        f = self._s(self.feet)
        return math.hypot(p[0] - f[0], p[1] + 30 - f[1]) <= 150


def _trip(env, mobs=2, view=85, **kw):
    t = pull_trip.Trip(env, 100, 0, mobs, 8.0, 50, 60.0, guard_px=150, lure=True, view_pct=view, follow_wait_sec=1.5,
                       cluster_px=120, reaim_sec=0.4, **kw)
    return t, t.run(0)


def test_lure_counts_followers():
    env = Env([(900, 395), (980, 420)], chase=(0,))  # one chaser only: never "enough" for 2
    t, out = _trip(env, mobs=2)
    kinds = [k for k, _d in env.events]
    check(not env.drags and "pull_hit" not in kinds, "1: a lure trip never drags (no drag_chat out of the zone)")
    check(out["why"] != "enough" and t.chasers >= 1, f"1: 1 follower of 2 -> the trip goes on ({out['why']}, "
          f"chasers {t.chasers})")
    env = Env([(860, 395), (940, 380), (1000, 410)], chase=(0, 1, 2))
    t, out = _trip(env, mobs=2)
    check(out["why"] == "enough" and out["following_out"] >= 2, f"1: 2 follow = back 'enough' ({out['why']}, "
          f"{out['following_out']})")
    check("pull_near" not in [k for k, _d in env.events], "1: no pull_near event any more")


def test_view_frame():
    feet = (640.0, 395.0)
    w = 1280
    for d in (430, 455, 480):
        p = (feet[0] + d, feet[1])
        check(not pull_trip.in_lead_view(p, feet, w, 85), f"2: a target {d} px across from the leader is outside "
              f"the 85 % frame")
    env = Env([(640 + 450, 395), (640 + 470, 380)])  # passive: they never walk into the frame
    t, out = _trip(env)
    check(not any(k == "pull_target" for k, _d in env.events), "2: 430-480 px targets are never picked")
    env = Env([], feet=(640.0, 395.0))
    env.lead_dx = -400.0  # the leader walks away fast: we leave its frame
    t = pull_trip.Trip(env, 100, 0, 3, 8.0, 50, 60.0, guard_px=150, lure=True, view_pct=85)
    t.t0 = t._seen_t = 0.0
    env.us = [640.0 + 420, 395.0]
    why = t._abort()
    check(why == "leash" and ("pull_leash", {"why": "out_of_view"}) in env.events,
          f"2: out of the leader's frame = back, event pull_leash out_of_view ({why})")


def _pull_me(scan, empty_n=0):
    """A bare session for _tank_pull with a fake leader, the Trip replaced by a stub."""
    rec = types.SimpleNamespace(evs=[], event=lambda k, **d: rec.evs.append((k, d)), count=lambda *a, **k: None)
    lead = types.SimpleNamespace(moving=False, mode="stand", protect=lambda w: False, zone_px=lambda w: 150.0,
                                 guard_dist=lambda p, w: 900.0, in_guard=lambda p, w=None: False, point=(640, 258),
                                 px=lambda w: 80.0, stop_px=lambda w: 80.0, watched=lambda p, w: True,
                                 approaching=lambda p, w: False)
    tg = types.SimpleNamespace(tank=lambda: True, leader=lead, leader_body=lambda: (640.0, 395.0),
                               is_banned=lambda p: False, on_player=lambda p: None)
    ctx = types.SimpleNamespace(state={"mobs_seen": []}, recorder=rec, log=lambda m: None)
    acc = types.SimpleNamespace(scan=scan)
    me = types.SimpleNamespace(targeting=tg, account=acc, ctx=ctx, _pull_clean_t=-100.0, _pull_empty=empty_n,
                               _pull_pause_until=0.0, health=types.SimpleNamespace(last_hp=100),
                               combat=types.SimpleNamespace(_end_attack=lambda why: None))
    me._pull_hold = lambda rect, hp, now: None
    me._pull_turn = lambda rect, char, lead, now: True
    me._pull_planner_for = lambda rect: pull_trip.Planner()
    me._pull_scores = lambda rect, char: {}
    me._pull_env = lambda event: None
    me._pull_mem_save = lambda: None
    return me, rec


class _Rect:
    w, h = 1280, 960


def test_empty_pause():
    scan = ScanSettings(melee_pull=True, pull_empty_stop=4, pull_pause_sec=60.0)

    class Stub:
        clamped = None

        def __init__(self, *a, **k):
            self.kw = k

        def run(self, idx):
            return {"why": "edge", "following_out": 0, "stuck": 0, "mobs": 0}
    saved = pull_trip.Trip
    pull_trip.Trip = Stub
    try:
        me, rec = _pull_me(scan)
        for i in range(4):
            me._pull_clean_t = -100.0
            sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=100.0 + i)
        paused = [d for k, d in rec.evs if k == "pull_paused"]
        walked = sm.AccountSession._tank_pull(me, _Rect(), (640.0, 395.0), now=105.0)
    finally:
        pull_trip.Trip = saved
    check(len(paused) == 1 and walked is False and me._pull_pause_until > time.monotonic() + 50,
          f"1: 4 empty trips -> pull_paused, no trip for pull_pause_sec ({paused})")


# ----------------------------------------------------------------------------------------- 4 a living lock is kept
class _SA(SelfActive):
    def __init__(self, damage):
        super().__init__()
        self.damage = damage

    def read(self, *a, **k):
        if self.damage:
            self.last_active = self.last_swing = time.time()
        return 0.0

    def calibrated(self):
        return True

    def idle_s(self, now):
        return 0.0 if self.damage else 99.0


def test_kill_first():
    import test_rc13_5 as t5
    p = (t5.CHAR[0] + 40, t5.CHAR[1])
    out = {}
    for damage in (True, False):
        ctx = t5.Ctx("prince")
        ctx.cursors = t5.Cursors()
        ctx.account.scan.melee_max_sec = 1.0  # "8 s without damage" scaled down
        ctx.account.scan.melee_hard_cap_sec = 2.5  # ... and the ceiling
        ctx.state["self_active"] = _SA(damage)
        tg = t5.MeleeTg(ctx, p, alive=True)
        cf = cb.CombatFeature(ctx, targeting=tg)
        cb.CursorProbe.current_hash = staticmethod(lambda: t5.SWORD)
        t0 = time.time()
        cf.engage(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), t5.CHAR,
                  force_melee=True)
        out[damage] = (time.time() - t0, ctx.recorder.kinds("fight_end")[-1])
    s_dmg, end_dmg = out[True]
    s_no, end_no = out[False]
    check(s_dmg >= 2.3 and "hard cap" in (end_dmg.get("detail") or ""),
          f"4: alive + attack cursor + damage past the no-damage time = kept to the ceiling ({s_dmg:.1f} s, "
          f"{end_dmg.get('detail')})")
    check(s_no < 2.0 and "no damage" in (end_no.get("detail") or ""),
          f"4: no damage sign for melee_max_sec = left ({s_no:.1f} s, {end_no.get('detail')})")


# ---------------------------------------------------------------------------------------------------- 5 stop
class _Backend:
    name, trusted = "fake", True

    def __init__(self):
        self.log = []

    def move(self, x, y):
        self.log.append(("move", x, y))

    def click(self, b="left"):
        self.log.append(("click", b))

    def mouse_down(self, b="left"):
        self.log.append(("down", b))

    def mouse_up(self, b="left"):
        self.log.append(("up", b))

    def key_up(self, k):
        pass

    def press(self, k):
        self.log.append(("key", k))


def test_stop():
    be = _Backend()
    inp = InputController(be)
    inp.hold_left()  # mid drag
    evs = []
    rect = types.SimpleNamespace(to_screen=lambda x, y: (x + 100, y + 50))
    ctx = types.SimpleNamespace(input=inp, rect=lambda: rect, char_pos=lambda r: (640, 395), log=lambda m: None,
                                recorder=types.SimpleNamespace(event=lambda k, **d: evs.append((k, d))))
    me = types.SimpleNamespace(ctx=ctx, account=types.SimpleNamespace(scan=ScanSettings()), _walk_cancelled=False)
    inp.block()
    inp.release_all()
    n0 = len(be.log)
    sm.AccountSession._cancel_walk(me, "stop")
    sm.AccountSession._cancel_walk(me, "loop_end")  # the loop's finally after stop(): no second click
    inp.click_at(300, 300)  # pull / follow / combat / survival after the stop
    inp.hold_left()
    inp.click_right()
    after = be.log[n0:]
    clicks = [x for x in after if x[0] == "click"]
    check(len(clicks) == 1 and ("move", 740, 445) in after and not [x for x in after if x[0] == "down"],
          f"5: stop mid drag = exactly 1 click on our feet, then no click / mouse_down ({after})")
    check([k for k, _d in evs] == ["stop_cancel_walk"] and inp.dropped == 3, "5: event stop_cancel_walk, 3 drops logged")


# ------------------------------------------------------------------------------------------ 6 the leader walking
def test_follow_ahead():
    from test_rc13_11_23 import _lead
    lead, ctx, _t = _lead(cls="prince", weapon="sword")
    lead.vec = (0.0, -10.0)
    lead.moving, lead.velocity = True, (20.0, 0.0)  # minimap px / s to the right
    now = lead.guard_point((640.0, 395.0), 1280)
    ahead = lead.guard_point((640.0, 395.0), 1280, ahead=0.8)
    k = lm.minimap.SCALE
    check(abs((ahead[0] - now[0]) - 20.0 * k * 0.8) < 1e-6 and ahead[1] == now[1],
          "6: a walking leader = the guard spot round where it will be in follow_lead_sec")


def test_no_follow_with_zone_mob():
    logs = []
    lead = types.SimpleNamespace(wanted=lambda: True, active=lambda: True, steps=lambda: 10.0, mode="stand",
                                 want_follow=lambda w, now: True, in_guard=lambda p, w=None: True)
    tg = types.SimpleNamespace(leader=lead, zone_lead=lambda: lead)
    ctx = types.SimpleNamespace(state={"mobs_seen": [(700, 400)]}, recorder=None, log=logs.append)
    me = types.SimpleNamespace(targeting=tg, ctx=ctx, lure=types.SimpleNamespace(active=False),
                               account=types.SimpleNamespace(scan=ScanSettings(move_range=3)))
    me._follow_log = lambda rec, why, now, *a: logs.append(why)
    walked = sm.AccountSession._leader_return(me, types.SimpleNamespace(w=1280, h=960))
    check(walked is False and "far" not in logs and not any("walking back" in str(x) for x in logs),
          "6: a monster in the (walking) zone: fight first, no 'walking back before hunting'")


# ------------------------------------------------------------------------------------------------- 8 detector
def test_detect_range():
    scan = ScanSettings(detect_fps_min=2, detect_fps_max=6)
    th = dm.DetectorThread.__new__(dm.DetectorThread)
    th.ctx = types.SimpleNamespace(state={}, account=types.SimpleNamespace(scan=scan))
    th.fps, th.fps_why, th.gpu = {"search": 2, "fight": 1}, {}, False
    th._box_t = time.monotonic()
    th.ctx.state["detect_boost_until"] = time.monotonic() + 5
    fast = 1.0 / th.period("search")
    th.ctx.state.pop("detect_boost_until")
    th._box_t = time.monotonic() - 60
    slow = 1.0 / th.period("search")
    th.ctx.state["cpu_pct"] = 95
    th._box_t = time.monotonic()
    th.ctx.state["leader_moving"] = True
    busy_cpu = 1.0 / th.period("search")
    check(round(fast) == 6 and round(slow) == 2 and round(busy_cpu) == 2,
          f"8: detect_fps_max on a trip ({fast:.0f}), min after 10 s without a box ({slow:.0f}) / CPU high ({busy_cpu:.0f})")
    old = ScanSettings.from_dict({"detect_fps": 3})
    check(old.detect_fps_min == 3 and old.detect_fps_max == 6, "8: an old config starts the range from detect_fps")


# ----------------------------------------------------------------------------------------------- 9 light records
def test_light_record():
    root = tempfile.mkdtemp()
    acc = AccountSettings()
    acc.record.while_hunting = False
    rec = recm.Recorder(acc, "hunt", root=root, light=True)
    rec.event("kill_line", name="x")
    check(rec.frame(__import__("numpy").zeros((10, 10, 3), "uint8"), [], force=True) is None, "9: light = no picture")
    rec.close()
    names = sorted(os.listdir(rec.path))
    check({"events.jsonl", "summary.json", "meta.json"} <= set(names) and not [n for n in names if n.endswith(".jpg")],
          f"9: a hunt with the record box off still writes events.jsonl + summary.json + meta.json ({names})")
    pics = os.path.join(root, "20000101_000000_hunt")
    os.makedirs(pics)
    json.dump({"light": False}, open(os.path.join(pics, "meta.json"), "w"))
    open(os.path.join(pics, "f_00001.jpg"), "wb").close()
    old = os.path.join(root, "20000101_000001_hunt")
    os.makedirs(old)
    json.dump({"light": True}, open(os.path.join(old, "meta.json"), "w"))
    os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))
    gone = recm.prune_light(7, 200, keep=rec.path, root=root)
    check(gone == [old] and os.path.isdir(pics) and os.path.isdir(rec.path),
          "9: a light record past 7 days deleted, a record with pictures / the current one never")


# --------------------------------------------------------------------------------------------- 10 the report
def test_report():
    s = {"duration_sec": 600, "kills_per_min": 1.5, "kills_total": 15, "next_target_ms": {"p50": 900, "p90": 3000},
         "pull_trips": {"n": 4, "mobs_hist": {"0": 3, "2": 1}}, "cap_with_attack_cursor": 6,
         "fights": {"cap": {"n": 10}, "kill": {"n": 10}}, "idle_no_box_s": 100, "idle_with_boxes_s": 40,
         "leader_follow": {"n": 5, "fight_breaks": 2}}
    lines, hints = hunt_metrics.report(s, lambda k, **kw: k + str(sorted(kw.items())))
    check(len(lines) == 6 and len(hints) == 3, f"10: 6 report lines, 3 hints (cap 30 %, empty 75 %, idle 23 %) {hints}")
    ev = [{"kind": "fight_end", "outcome": "cap", "cursor_last": "attack", "t": 1, "seconds": 5},
          {"kind": "pull_trip", "following_out": 0, "why": "edge", "s": 4, "t": 2},
          {"kind": "pull_trip", "following_out": 2, "why": "enough", "s": 6, "t": 3},
          {"kind": "pull_paused", "t": 4}, {"kind": "follow_start", "t": 5}, {"kind": "follow_stop", "t": 7, "px": 80}]
    m = hunt_metrics.metrics(ev, 10.0)
    pt = m["pull_trips"]
    check(m["cap_with_attack_cursor"] == 1 and pt["mobs_hist"] == {"0": 1, "2": 1} and pt["paused_n"] == 1
          and pt["why"] == {"edge": 1, "enough": 1} and m["leader_follow"]["follow_s"] == 2.0,
          f"13: summary cap_with_attack_cursor / pull_trips mobs_hist / why / paused_n / leader_follow ({pt})")


# ------------------------------------------------------------------------------------------ 11 the pull rotation
def _turn(rows, classes, members, members_after=None, role="rotate"):
    scan = ScanSettings(pull_role=role, pull_jitter_sec=0.0)
    evs = []
    seq = [members, members_after if members_after is not None else members]
    ctx = types.SimpleNamespace(state={}, grabber=types.SimpleNamespace(grab_bgr=lambda r: "frame"),
                                recorder=types.SimpleNamespace(event=lambda k, **d: evs.append(k),
                                                               count=lambda *a: None),
                                sleep=lambda s: True)
    me = types.SimpleNamespace(account=types.SimpleNamespace(scan=scan), ctx=ctx)
    lead = types.SimpleNamespace(in_guard=lambda p, w=None: p[0] < 1000)
    saved = sm.read_panel, party_bars.row_class, party_bars.members
    try:
        sm.read_panel = lambda f: [{"row": 0, "grey": False}] + [{"row": i, "grey": False} for i in range(1, rows + 1)]
        party_bars.row_class = lambda f, r: classes[r - 1]
        party_bars.members = lambda f, char=None: seq.pop(0) if len(seq) > 1 else seq[0]
        ok = sm.AccountSession._pull_turn(me, types.SimpleNamespace(w=1280, h=960), (640, 395), lead, 100.0)
    finally:
        sm.read_panel, party_bars.row_class, party_bars.members = saved
    return ok, evs


def test_rotation():
    # 2 others: a wizard (stands by the leader) + another prince
    ok, evs = _turn(2, ["wizard", "prince"], [(600, 400), (700, 420)])
    check(ok, "11: another melee in the guard zone (2 members in it, 1 non-melee) = we may pull")
    ok, evs = _turn(2, ["wizard", "prince"], [(600, 400), (1200, 420)])
    check(not ok and "pull_skip_no_guard" in evs, "11: the other melee is not in the zone = we stay (pull_skip_no_guard)")
    ok, evs = _turn(2, ["wizard", "prince"], [(600, 400), (700, 420)], members_after=[(600, 400)])
    check(not ok and "pull_skip_other_out" in evs, "11: after the jitter the other one left the zone = we stay")
    ok, evs = _turn(2, ["wizard", "elf"], [])
    check(ok, "11: the only melee of the group = pull as 'always'")
    ok, evs = _turn(2, ["wizard", "prince"], [(600, 400), (700, 420)], role="guard")
    check(not ok, "11: pull_role guard never pulls")


# ------------------------------------------------------------------------------------------------- 12 box feet
def test_box_feet():
    p = Pt(500, 300, 345.0)
    check(lm.mob_foot(p, None, 1280) == (500, 345.0) and lm.mob_foot((500, 300), None, 1280) == (500, 330.0),
          "12: a detection's feet = its box bottom (y2); a bare point keeps centre + MOB_FOOT_DY")
    check(Pt(1, 2, 3.0).moved(10, 20).foot == 23.0 and Pt(1, 2) == (1, 2), "12: the foot follows crop offsets")


def test_config():
    sc = ScanSettings.from_dict({"pull_back_px": 300, "melee_max_sec": 6})
    d = ScanSettings()
    check((d.pull_follow_wait_sec, d.pull_min_gap_px, d.pull_empty_stop, d.pull_pause_sec, d.pull_view_pct,
           d.walk_reaim_sec, d.walk_wall_penalty, d.pull_cluster_px, d.melee_hard_cap_sec, d.stop_cancel_walk,
           d.follow_lead_sec, d.idle_warn_sec, d.detect_fps_min, d.detect_fps_max, d.pull_role, d.pull_jitter_sec)
          == (1.5, 60, 4, 60.0, 85, 0.4, 6.0, 120, 40.0, True, 0.8, 10.0, 2, 6, "rotate", 2.0),
          "settings: every new default as the prompt asks")
    check(sc.melee_max_sec == 6 and sc.pull_back_px == 300, "settings: an old config still loads (pull_back_px ignored)")
    from lineage_auto.ui.panels import scan_panel
    check("pull_back_px" not in scan_panel.PULL_FIELDS and all(
        f in [x[0] for x in scan_panel.FIELDS] for f in ("pull_mobs", "pull_view_pct", "pull_role", "melee_hard_cap_sec",
                                                        "detect_fps_min", "detect_fps_max", "stop_cancel_walk")),
          "UI: pull_back_px gone, the new rows on the Hunt tab")
    from lineage_auto.ui.i18n import I18N
    tips = [k for k in I18N["en"] if k.endswith("_tip") and k.startswith("scan_")]
    check(all(k in I18N[lang] for lang in ("ko", "en", "vi") for k in tips) and len(tips) >= 17,
          f"UI: {len(tips)} tooltips in vi / en / ko")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
