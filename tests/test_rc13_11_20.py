"""rc13.11.20: the melee pull trip (features/pull_trip.py) on a small fake world.

1. Planner: away from the leader, minimap-clear first, a direction that came back short is tried last.
2. max_steps: S clamped to the leader's screen (isometric step), event pull_clamped.
3. A whole trip: the ring clean -> straight out, 2 monsters on the way skipped, at S steps 4 within R -> one hit each,
   3 following -> back, stop ~R px from the leader.
4. Stuck: the character stands still after the clicks -> pull_stuck + pull_detour, freed by a turn.
5. Aborts: HP low, a monster in the leader's ring, the far wait K.
6. Config / UI rows / i18n.

Run: python tests/test_rc13_11_20.py
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.features.pull_trip import Planner, Trip, max_steps, px_per_step, unit  # noqa: E402

FAILS = []
CHAR = (640.0, 395.0)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class World:
    """World px; the character shows at CHAR. Speed 4 steps / s along the click (isometric steps)."""

    def __init__(self, mobs=(), hp=100, wall=None, ring_mob_at=None, lead=(-100.0, 0.0), aggro=(), drag_ok=True):
        self.t, self.P = 0.0, [0.0, 0.0]
        self.lead = lead  # feet 100 px W of us
        self.mobs = [{"p": list(m), "follow": False, "aggro": False} for m in mobs]
        self.mobs += [{"p": list(m), "follow": False, "aggro": True} for m in aggro]  # rc13.11.21: chase within 70 px
        self.drag_ok = drag_ok
        self.hp = hp
        self.wall = wall  # f(old, new) -> True = blocked
        self.ring_mob_at = ring_mob_at  # t at which a monster appears next to the leader
        self.events, self.clicks, self.drags = [], [], []
        self._mark = list(self.P)

    def scr(self, w):
        return (CHAR[0] + w[0] - self.P[0], CHAR[1] + w[1] - self.P[1])

    # env
    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.ring_mob_at is not None and self.t >= self.ring_mob_at:
            self.mobs.append({"p": [self.lead[0] + 30, self.lead[1]], "follow": False, "aggro": False})
            self.ring_mob_at = None
        if self._goal is not None:
            dx, dy = self._goal[0] - self.P[0], self._goal[1] - self.P[1]
            d = math.hypot(dx, 2 * dy)
            k = min(1.0, 4 * 20 * s / d) if d else 0.0
            new = [self.P[0] + dx * k, self.P[1] + dy * k]
            if not (self.wall and self.wall(self.P, new)):
                self.P = new
            self._goal = None
        for i, m in enumerate(self.mobs):
            if m["aggro"] and not m["follow"] and math.hypot(m["p"][0] - self.P[0], m["p"][1] - self.P[1]) <= 70:
                m["follow"] = True
            if m["follow"]:
                m["p"] = [self.P[0] + 40 + 10 * i, self.P[1] + 20]
        return True

    _goal = None

    def running(self):
        return True

    def view(self):
        return (1280, 960)

    def char(self):
        return CHAR

    def boxes(self):
        return [self.scr(m["p"]) for m in self.mobs]

    def leader(self):
        feet = self.scr(self.lead)
        d = math.hypot(feet[0] - CHAR[0], feet[1] - CHAR[1])
        steps = math.hypot(feet[0] - CHAR[0], 2 * (feet[1] - CHAR[1])) / 20.0
        return feet, steps, ((feet[0] - CHAR[0]) / d, (feet[1] - CHAR[1]) / d) if d else None

    def leader_moving(self):
        return False

    def hp_(self):
        return self.hp

    def following(self):
        return sum(1 for m in self.mobs if m["follow"] and math.hypot(m["p"][0] - self.P[0], m["p"][1] - self.P[1]) <= 150)

    def walked(self):
        w = math.hypot(self.P[0] - self._mark[0], 2 * (self.P[1] - self._mark[1])) / 20.0
        self._mark = list(self.P)
        return w

    def drag(self, p):
        w = (p[0] - CHAR[0] + self.P[0], p[1] - CHAR[1] + self.P[1])
        m = min(self.mobs, key=lambda m: math.hypot(m["p"][0] - w[0], m["p"][1] - w[1]))
        self.drags.append(p)
        if not self.drag_ok:
            return False
        m["follow"] = True
        return True

    def click(self, p):
        self._goal = (p[0] - CHAR[0] + self.P[0], p[1] - CHAR[1] + self.P[1])
        self.clicks.append(p)

    def event(self, kind, **data):
        self.events.append((kind, data))

    def kinds(self):
        return [k for k, _d in self.events]

    def env(self):
        import types
        return types.SimpleNamespace(clock=self.clock, sleep=self.sleep, running=self.running, view=self.view,
                                     char=self.char, boxes=self.boxes, leader=self.leader,
                                     leader_moving=self.leader_moving, hp=self.hp_, following=self.following,
                                     walked=self.walked, drag=self.drag, click=self.click, event=self.event)


def trip(world, idx=0, steps=27, mobs=3, far=8.0, hp=50, max_sec=60.0):
    return Trip(world.env(), 100, steps, mobs, far, hp, max_sec).run(idx)


def test_planner():
    p = Planner()
    west = (-1.0, 0.0)  # the leader is W of us
    first = p.choose({}, to_leader=west)
    ux, _uy = unit(first)
    check(ux >= 0, f"never toward the leader (W): {first}")
    scores = {i: (0.0, True) for i in range(8)}
    scores[0] = (5.0, False)  # E scores best but the minimap says blocked
    scores[1] = (1.0, True)
    check(Planner().choose(scores, to_leader=west) == 1, "a minimap-blocked way is skipped, the best clear one taken")
    p = Planner()
    a = p.choose({}, to_leader=west)
    p.result(a, good=False)
    b = p.choose({}, to_leader=west)
    check(b != a, f"a short / stuck trip: the next one goes another way ({a} -> {b})")
    p.result(b, good=False)
    for i in range(8):
        if i not in (a, b):
            p.bad[i] = 2
    c = p.choose({}, to_leader=west)
    check(c in (a, b), "the least bad way comes back when every way failed")


def test_clamp():
    e = max_steps(0)  # E: 600 px / 20 px a step
    s, n = max_steps(2), max_steps(6)  # a screen dy counts double: down 230 px = 23 steps, up 340 px = 34
    check((e, s, n) == (24, 23, 34), f"leader's screen (and the crown on ours): E {e}, S {s}, N {n} steps")
    check(abs(px_per_step(2) - 10.0) < 1e-6 and abs(px_per_step(0) - 20.0) < 1e-6, "isometric: 1 step = 20 px across, 10 down")
    w = World()
    trip(w, idx=0, steps=40, far=0.5)
    clamped = [d for k, d in w.events if k == "pull_clamped"]
    out = [d for k, d in w.events if k == "pull_out"][0]
    check(clamped and clamped[0]["max"] == 24 and out["steps"] == 24, f"S 40 E -> 24 + pull_clamped ({clamped})")
    w = World()
    trip(w, idx=6, steps=27, far=0.5)
    check("pull_clamped" not in w.kinds(), "S 27 up fits: no pull_clamped")
    check(Planner().choose({}, to_leader=(-1.0, 0.0), steps=27) == 6, "E / SE / S would be clamped at 27: N taken")


EAST_LEAD = (100.0, 0.0)  # the leader 100 px E of us: the trips below go W / SW


def _ev(w, kind):
    return [d for k, d in w.events if k == kind]


def test_farthest():
    """rc13.11.21 (a): monsters N / E / S / SW, the farthest SW; 2 passive ones on the way are never hit; at the
    farthest, it and the 2 within R of it get one hit each; back."""
    target = (-280.0, 140.0)
    around = [(-240.0, 150.0), (-300.0, 100.0)]
    on_way = [(-90.0, 50.0), (-160.0, 70.0)]
    others = [(0.0, -150.0), (220.0, 60.0), (0.0, 100.0)]
    w = World(mobs=[target] + around + on_way + others, lead=EAST_LEAD)
    out = trip(w, idx=6)
    tg = _ev(w, "pull_target")
    hits = _ev(w, "pull_hit")
    back = _ev(w, "pull_back")[0]
    exp = math.hypot(target[0], 2 * target[1]) / 20
    check(tg and abs(tg[0]["steps"] - exp) < 0.6 and tg[0]["point"][0] < CHAR[0] and tg[0]["point"][1] > CHAR[1],
          f"pull_target = the farthest (SW, {exp:.1f} steps): {tg[:1]}")
    check(_ev(w, "pull_skip_mob") and not any(m["follow"] for m in w.mobs[3:5]), "the 2 on the way: skipped, never hit")
    check(len(hits) == 3 and hits[0]["target"], f"the farthest first, then the 2 within R of it ({len(hits)} hits)")
    check(all(w.mobs[i]["follow"] for i in range(3)), "the farthest and the 2 round it follow")
    check(back["why"] in ("enough", "hit_far") and out["home"] is not None and out["home"] <= 115,
          f"back to R px of the leader ({back}, home {out['home']})")
    check(not any(m["follow"] for m in w.mobs[5:]), "the monsters the other ways never touched")


def test_enough_on_way():
    """(b): 3 aggressive monsters on the way chase us -> back at once (enough_on_way), the farthest never reached."""
    target = (-360.0, 180.0)
    w = World(mobs=[target], aggro=[(-60.0, 30.0), (-120.0, 60.0), (-180.0, 90.0)], lead=EAST_LEAD)
    out = trip(w, idx=6)
    back = _ev(w, "pull_back")[0]
    check(back["why"] == "enough_on_way" and back["following"] >= 3, f"3 chasing on the way: back enough_on_way ({back})")
    check(not _ev(w, "pull_hit") and not w.mobs[0]["follow"], "no hit, the farthest left alone")
    check(out["home"] is not None, f"home ({out})")


def test_two_on_way():
    """(c): 2 aggressive monsters on the way -> on to the farthest, one hit -> 3 following -> back."""
    target = (-360.0, 180.0)
    w = World(mobs=[target], aggro=[(-60.0, 30.0), (-150.0, 75.0)], lead=EAST_LEAD)
    trip(w, idx=6)
    back = _ev(w, "pull_back")[0]
    hits = _ev(w, "pull_hit")
    check(len(hits) == 1 and hits[0]["target"] and w.mobs[0]["follow"], f"the farthest hit once ({hits})")
    check(back["why"] == "enough" and back["following"] >= 3, f"3 following -> back ({back})")


def test_free_walk():
    """No monster seen: a free walk of S steps the Planner's way; a monster showing on the way becomes the target."""
    w = World()
    out = trip(w, idx=6, steps=27)
    check(out["why"] == "empty" and out["steps"] >= 26, f"nothing seen: S steps, back empty ({out})")
    check(all(abs(d[0] - CHAR[0]) < 1 for d in w.clicks[:8]), "a free walk is straight (N)")
    w = World(mobs=[(0.0, -330.0)])  # 33 steps N: off our screen's reach at first (S 27), comes in sight walking
    out = trip(w, idx=6, steps=27)
    check(_ev(w, "pull_target") and _ev(w, "pull_hit"), f"seen on the way: taken as the target and hit ({out})")


def test_stuck():
    # a fence across E at x = 200: E stops dead, NE / SE slide past it (the fence ends at y < -60)
    w = World(wall=lambda old, new: old[0] < 200 <= new[0] and new[1] > -60)
    out = trip(w, idx=0, far=0.5)
    st = [d for k, d in w.events if k == "pull_stuck"]
    det = [d for k, d in w.events if k == "pull_detour"]
    check(st and det and det[0]["deg"] in (45, -45), f"stuck -> detour +-45 ({st[:1]}, {det[:2]})")
    check(out["stuck"] >= 1 and out["freed"] >= 1, f"stuck counted and freed ({out})")
    # a fence only on the way back (W across x = 300 below y -60): stuck coming home, a turn gets round it
    w = World(wall=lambda old, new: old[0] >= 300 > new[0] and new[1] > -60)
    out = trip(w, idx=0, far=0.5)
    back = [d for k, d in w.events if k == "pull_stuck" and d["phase"] == "back"]
    check(back and out["home"] is not None and out["home"] <= 115, f"stuck on the way back -> detour -> home ({out})")


def test_aborts():
    w = World(mobs=[(27 * 20 + 40, 0)], hp=30)
    check(trip(w, idx=0)["why"] == "hp", "HP under the box: back at once")
    w = World(ring_mob_at=2.0)
    out = trip(w, idx=0)
    check(out["why"] == "guard" and out["steps"] < 27, f"a monster in the leader's ring: back to guard ({out})")
    w = World(mobs=[(20 * 20, 0)], drag_ok=False)
    out = trip(w, idx=0, far=3.0)
    check(out["why"] == "far_wait" and out["mobs"] == 0, f"the drag never lands: K s at the far point, then back ({out})")
    w = World(mobs=[(20 * 20, 0)])
    out = trip(w, idx=0, far=3.0)
    check(out["why"] == "hit_far" and out["mobs"] == 1, f"only 1 at the far point: hit it, back with it ({out})")
    w = World()
    out = trip(w, idx=0, max_sec=4.0)
    check(out["why"] == "timeout", f"the trip past lure_max_sec: back ({out})")


def test_config_ui():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.ui.i18n import I18N
    from lineage_auto.ui.panels import scan_panel
    s = ScanSettings()
    check((s.melee_pull, s.pull_r_px, s.pull_wait_sec, s.pull_steps, s.pull_mobs, s.pull_far_sec)
          == (False, 100, 5.0, 27, 3, 8.0), "defaults: pull off (rc13.11.21) / R 100 / T 5 / S 27 / M 3 / K 8")
    check(not ScanSettings.from_dict({"tank_pull": False}).melee_pull, "an old config with the tank pull off: pull off")
    back = ScanSettings.from_dict(dict(ScanSettings().__dict__, pull_steps=99, pull_r_px=10))
    check((back.pull_steps, back.pull_r_px) == (60, 50), "typed values clamped (S 5-60)")
    names = [f[0] for f in scan_panel.FIELDS]
    check(all(n in names for n in scan_panel.PULL_FIELDS), "every pull row in the Hunt tab")
    check(not any(n in names for n in ("pull_mode", "lure_mobs", "lure_steps", "tank_pull", "tank_pull_steps")),
          "one set of pull rows (the lure / tank pull rows gone)")
    for lang, t in I18N.items():
        for f in scan_panel.FIELDS:
            check(f[1] in t, f"{lang}: {f[1]}") if f[1] not in t else None
        check("sec_pull" in t, f"{lang}: sec_pull")


def test_metrics():
    from lineage_auto.runtime.hunt_metrics import metrics
    ev = [{"kind": "pull_settings", "t": 0, "on": True, "mobs": 3},
          {"kind": "pull_trip", "t": 30, "why": "enough", "mobs": 3, "following_out": 3, "s": 20.0, "stuck": 1, "freed": 1},
          {"kind": "pull_trip", "t": 80, "why": "far_wait", "mobs": 0, "following_out": 0, "s": 30.0, "stuck": 0, "freed": 0}]
    p = metrics(ev, 120.0)["pull_trips"]
    check(p["on"] and p["n"] == 2 and p["mobs_avg"] == 1.5 and p["enough_pct"] == 50.0 and p["empty"] == 1
          and p["stuck"] == 1 and p["freed"] == 1 and p["s_p50"] == 20.0, f"summary pull_trips {p}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
