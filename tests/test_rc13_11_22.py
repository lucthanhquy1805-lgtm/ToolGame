"""rc13.11.22: "Số bước tối đa" S = 0 = the whole screen (user: "in case the step is measured wrong").

1. S 0 and the farthest monster at the screen's edge (past 27 steps by the step conversion): the trip goes there.
2. S 0, no monster: a free walk to the allowed screen's edge (px, no step conversion), then back.
3. Config 0-60 (default 27), pull_settings steps "screen", summary pull_trips.dist_px, the Hunt tab label.

Run: python tests/test_rc13_11_22.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_rc13_11_20 import CHAR, World, trip  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.vision import drift  # noqa: E402

FAILS = []
EAST_LEAD = (100.0, 0.0)  # the leader 100 px E of us: the trips go W


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _ev(w, kind):
    return [d for k, d in w.events if k == kind]


def test_edge_monster():
    far = (-470.0, 0.0)  # 470 px W = 23.5 steps (iso); with a 20 px step the edge needs S 24, and up-left more
    up = (-300.0, -330.0)  # 330 px up, 300 W: iso hypot(300, 660) / 20 = 36 steps - past S 27
    steps = drift.iso_steps(*up)
    check(steps > 27 and pull_trip.in_view(*up), f"the test monster: {steps:.1f} steps, inside the screen")
    w = World(mobs=[up], lead=EAST_LEAD)
    out = trip(w, idx=4, steps=27)
    check(not _ev(w, "pull_hit"), f"S 27: the monster {steps:.0f} steps out is not taken ({out['why']})")
    w = World(mobs=[up], lead=EAST_LEAD)
    out = trip(w, idx=4, steps=0)
    tg = _ev(w, "pull_target")
    check(tg and _ev(w, "pull_hit") and w.mobs[0]["follow"], f"S 0: walked to it and hit it ({tg[:1]}, {out['why']})")
    check(out["s_set"] == "screen" and out["dist_px"] >= 300, f"trip result: s_set screen, dist_px {out['dist_px']}")
    w = World(mobs=[(-600.0, 0.0)], lead=EAST_LEAD)  # past the allowed screen (480 px across): never
    out = trip(w, idx=4, steps=0, far=0.5)
    check(not _ev(w, "pull_target") or _ev(w, "pull_target")[0]["point"][0] > CHAR[0] - 490,
          f"S 0: a box past the crown's screen is not a target ({_ev(w, 'pull_target')[:1]})")


def test_free_walk_edge():
    for idx, edge in ((4, 480.0), (6, 340.0), (2, 230.0)):  # W / N / S: the allowed screen's edge in px
        w = World(lead=(100.0, 0.0) if idx == 4 else (60.0, 0.0))
        out = trip(w, idx=idx, steps=0)
        # rc13.11.26 C5: the crown CROWN_EDGE_PX from our screen's edge stops it first (pull_leash_stop)
        far = out["dist_px"]
        check(out["why"] in ("empty", "leash") and edge - 140 <= far <= edge + 2,
              f"S 0 dir {idx}: free walk to the edge {edge:.0f} px ({far} px), back ({out['why']})")
        check(out["home"] is not None, f"dir {idx}: home ({out['home']})")
        check(not _ev(w, "pull_clamped") and _ev(w, "pull_out")[0]["steps"] == "screen", "no clamp, pull_out screen")


def test_config():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.runtime.hunt_metrics import metrics
    check(ScanSettings().pull_steps == 27, "default S 27")
    check(ScanSettings.from_dict({"pull_steps": 0}).pull_steps == 0, "S 0 kept")
    check(ScanSettings.from_dict({"pull_steps": -3}).pull_steps == 0, "S under 0 = 0")
    ev = [{"kind": "pull_settings", "t": 0, "on": True, "mobs": 3, "steps": "screen"},
          {"kind": "pull_trip", "t": 30, "why": "enough", "mobs": 3, "following_out": 3, "s": 20.0, "dist_px": 412},
          {"kind": "pull_trip", "t": 80, "why": "empty", "mobs": 0, "following_out": 0, "s": 9.0, "dist_px": 470}]
    p = metrics(ev, 120.0)["pull_trips"]
    check(p["dist_px"] == [412, 470] and p["steps_set"] == "screen", f"summary dist_px per trip + steps_set ({p})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
