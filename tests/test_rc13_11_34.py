"""rc13.11.34 (prince sword mG1RN30H/rc131133_1213_2144/20261213_232611_hunt): approach_stuck only on the way to a lock
never hit, one screen picture per fight beat, the pull frame room warning, nearest first (the pack bonus only breaks
ties), the walk approach and its summaries. The e2e scenes are tests/test_combat_e2e.py ai ai2 aj ak al am an ao.
Run: python tests/test_rc13_11_34.py"""
import os
import sys
import threading
import types

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat as cm  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.features import pull_trip  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.ui.i18n import I18N  # noqa: E402
from lineage_auto.vision.capture import BeatGrabber  # noqa: E402
from test_rc13_11_29 import _knight, _put_feet, _tg  # noqa: E402

FAILS = []
CHAR = (640.0, 380.0)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# ----------------------------------------------------------------------------------------- (2) one picture a beat
class _R:
    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h


class _Inner:
    def __init__(self):
        self.n = 0

    def grab_bgr(self, rect):
        self.n += 1
        img = np.zeros((rect.h, rect.w, 3), np.uint8)
        img[:] = self.n % 250
        img[5, 7] = (1, 2, 3)
        return img

    def grab_gray(self, rect):
        return self.grab_bgr(rect)[:, :, 0]

    def grab_bgra(self, rect):
        return self.grab_bgr(rect)

    def close_thread(self):
        self.closed = True


def test_beat_grabber():
    inner, sent = _Inner(), [0]
    full = _R(0, 0, 64, 48)
    g = BeatGrabber(inner, token=lambda: sent[0], full=lambda: full)
    g.grab_bgr(full)
    g.grab_bgr(full)
    check(inner.n == 2, "2: outside a beat every read grabs")
    g.begin()
    a, b = g.grab_bgr(full), g.grab_bgr(full)
    check(inner.n == 3 and (a == b).all() and a is not b, "2: inside a beat one picture, every reader its own copy")
    sub = g.grab_bgr(_R(5, 3, 10, 6))
    check(inner.n == 3 and sub.shape == (6, 10, 3) and tuple(sub[2, 2]) == (1, 2, 3),
          "2: a box inside the client is cut from the beat's picture")
    g.grab_gray(full)
    check(inner.n == 3, "2: gray from the same picture")
    sent[0] += 1  # the bot moved the mouse / clicked / pressed a key
    g.grab_bgr(full)
    check(inner.n == 4, "2: an input sent = a new picture")
    other = []
    th = threading.Thread(target=lambda: other.append(g.grab_bgr(full)))
    th.start()
    th.join()
    check(inner.n == 5, "2: another thread (the detector) grabs its own")
    g.begin()
    g.grab_bgr(full)
    check(inner.n == 6, "2: a new beat = a new picture")
    g.end()
    g.grab_bgr(full)
    check(inner.n == 7, "2: after the beat every read grabs again")
    g.close_thread()
    check(getattr(inner, "closed", False), "2: the rest goes to the wrapped grabber")


# ----------------------------------------------------------------------------------------- (3) pull frame room
def test_pull_room():
    from lineage_auto.ui.panels import scan_panel as sp
    r60 = pull_trip.pull_room(60, 250, 1.5, 30)
    check(r60 == {"h": 8, "up": 7, "down": -59}, f"3: 60 % / zone 250 / k 1.5 / margin 30 = {r60}")
    check(sp.pull_room_short(60, 250, 1.5, 30, 60) == ["h", "up", "down"], "3: 60 % = warning, no side has 60 px")
    check(sp.pull_room_short(85, 250, 1.5, 30, 60) == [], "3: 85 % = no warning (128 px across)")
    check(sp.pull_room_short(85, 250, 1.5, 30, 200) == ["h", "up", "down"], "3: pull_room_min_px 200 = warning again")


# ----------------------------------------------------------------------------------------- A nearest first
def _picker(zone=400):
    lead, ctx, t = _knight(zone=zone, stop=140)
    _put_feet(lead, t, (CHAR[0] - 330, CHAR[1] + 10))  # the leader's feet away from every box (no "at its feet")
    tg = _tg(lead, ctx, char=CHAR)
    tg.minimap = None
    tg.zone_lead = lambda: lead
    ctx.state = {}
    sc = ctx.account.scan
    sc.pull_cluster_px, sc.iso_y_factor, sc.near_tie_px = 130, 1.5, 30
    return tg, ctx


def test_pick_order():
    tg, ctx = _picker()
    near = (CHAR[0] - 40, CHAR[1] + 5)
    pack = [(CHAR[0] + 190, CHAR[1] - 60), (CHAR[0] + 215, CHAR[1] - 40), (CHAR[0] + 200, CHAR[1] - 95)]
    pts = pack + [near]
    check(tg.pick_order(pts, CHAR)[0] == near, "A: a box 40 px away before a pack of 3 at ~200 px")
    a, b = (CHAR[0] + 100, CHAR[1]), (CHAR[0] - 115, CHAR[1])  # walk cost 100 / 115: a tie within 30
    pals = [(b[0] - 50, b[1] + 10), (b[0] - 60, b[1] - 20)]
    check(tg.pick_order([a, b] + pals, CHAR)[0] == b, "A: within near_tie_px the box with a pack goes first")
    c = (CHAR[0] - 170, CHAR[1])  # 70 px farther than a
    check(tg.pick_order([a, c, (c[0] - 50, c[1]), (c[0] - 60, c[1] - 25)], CHAR)[0] == a,
          "A: 70 px nearer beats a pack (no walk past a near box)")
    far = (CHAR[0] + 220, CHAR[1])
    ctx.state["hp_falling"] = True  # something hits us: the box next to us is rank 0
    hitter = (CHAR[0] + 110, CHAR[1])
    check(tg.pick_order([(CHAR[0] - 60, CHAR[1] + 160), far, hitter], CHAR)[0] == hitter,
          "A: HP falling - the box next to us (hitting us) first")
    check(tg.protect_key(tg.leader, hitter, CHAR)[0] == 0 and tg.protect_key(tg.leader, far, CHAR)[0] == 2,
          "A: rank 0 = hitting us, 2 = the rest")


def test_pick_trace():
    tg, ctx = _picker()
    ev = []
    ctx.recorder = types.SimpleNamespace(event=lambda kind, **k: ev.append(dict(k, kind=kind)))
    tg.last_monsters = [(CHAR[0] - 60, CHAR[1]), (CHAR[0] + 200, CHAR[1])]
    tg._misses, tg.clock, tg._corpses = [], lambda: 0.0, []
    tg._is_corpse_blob = lambda p: False
    tg.is_blocked = lambda p: False
    tg.is_banned = lambda p: False
    tg.skip_why = lambda p, char=None, zone=True: None
    tg.pick_trace(types.SimpleNamespace(local=(CHAR[0] + 200, CHAR[1])), CHAR, "acquire")
    e = ev[-1]
    check(e["kind"] == "target_pick" and e["dist"] == 200 and e["nearest_dist"] == 60
          and e["skipped"] == [{"dist": 60, "why": "order"}], f"A2: target_pick dist / nearest_dist / skipped ({e})")
    tg.skip_why = lambda p, char=None, zone=True: "member"
    tg.pick_trace(types.SimpleNamespace(local=(CHAR[0] + 200, CHAR[1])), CHAR, "next")
    check(ev[-1]["skipped"][0]["why"] == "member" and ev[-1]["via"] == "next", "A2: a member box is skipped as member")


# ----------------------------------------------------------------------------------------- B walk point
def test_walk_point():
    tg, ctx = _picker()
    c = cm.CombatFeature.__new__(cm.CombatFeature)
    c.ctx, c.targeting = ctx, tg
    ctx.account.scan.melee_stop_short_px = 30
    tg.on_player = lambda p: None
    lock = (CHAR[0] + 200, CHAR[1] - 30)  # its feet at (840, 380): straight across
    tg.last_monsters = [lock]
    p = c._walk_point(CHAR, lock, 1280)
    check(p is not None and abs(p[0] - (CHAR[0] + 170)) < 1 and abs(p[1] - CHAR[1]) < 1,
          f"B1: the click lands 30 px before the lock's feet ({p})")
    other = (CHAR[0] + 170, CHAR[1] - 10)
    tg.last_monsters = [lock, other]
    q = c._walk_point(CHAR, lock, 1280)
    check(q is not None and not (abs(q[0] - other[0]) <= cm.WALK_BODY_W and abs(q[1] - other[1]) <= cm.WALK_BODY_H),
          f"B1: a box on the spot moves the click off its sprite ({q})")
    above = (CHAR[0], CHAR[1] - 230)  # coming down onto it: the short spot would be its own body
    tg.last_monsters = [above]
    r = c._walk_point(CHAR, above, 1280)
    check(r is not None and not (abs(r[0] - above[0]) <= cm.WALK_BODY_W and abs(r[1] - above[1]) <= cm.WALK_BODY_H),
          f"B1: never a click on the lock's own sprite ({r})")
    check(c._foot_dist(CHAR, lock, 1280) == 200.0, "1: feet to feet = the char point to mob_foot")


# ----------------------------------------------------------------------------------------- summaries
def test_metrics():
    ev = [
        {"t": 1.0, "kind": "approach_stuck", "dist": 236, "foot": 240, "reach": 110, "attacked": False},
        {"t": 2.0, "kind": "approach_stuck", "dist": 80, "foot": 90, "reach": 110, "attacked": False},
        {"t": 3.0, "kind": "target_pick", "dist": 200, "nearest_dist": 50, "skipped": [{"dist": 50, "why": "order"}]},
        {"t": 4.0, "kind": "target_pick", "dist": 200, "nearest_dist": 50, "skipped": [{"dist": 50, "why": "self"}]},
        {"t": 5.0, "kind": "target_pick", "dist": 60, "nearest_dist": 60, "skipped": []},
        {"t": 6.0, "kind": "approach", "ms": 900, "mode": "walk", "walk_clicks": 3},
        {"t": 7.0, "kind": "approach", "ms": 400, "mode": "drag", "walk_clicks": 0},
        {"t": 8.0, "kind": "follow_click", "zone_boxes": 2},
        {"t": 9.5, "kind": "kill_next", "ms": 3000},
        {"t": 0.1, "kind": "room_check", "h": 8, "up": 7, "down": -59},
    ]
    m = hunt_metrics.metrics(ev, 60.0)
    check(m["approach_stuck_while_attacking"] == 1, f"1: summary approach_stuck_while_attacking ({m['approach_stuck_while_attacking']})")
    check(m["picked_not_nearest_pct"] == 33.3, f"A2: picked_not_nearest_pct ({m['picked_not_nearest_pct']})")
    check(m["approach_ms"]["by_mode"]["walk"]["p50"] == 900 and m["walk_clicks_per_target"] == 1.5,
          f"B5: approach_ms by mode / walk_clicks_per_target ({m['approach_ms']}, {m['walk_clicks_per_target']})")
    over = m["kill_next"]["over_2s"]
    check(over and over[0]["why"] == "follow" and over[0]["zone_boxes"] == 2, f"4: over_2s follow with zone_boxes ({over})")
    check(m["pull_room_px"] == {"h": 8, "up": 7, "down": -59}, f"3: summary pull_room_px ({m['pull_room_px']})")


def test_settings():
    from lineage_auto.ui.panels import scan_panel as sp
    sc = ScanSettings.from_dict({"melee_approach": "fly", "melee_reach_px": 5, "fight_slow_every": 99})
    check(sc.melee_approach == "drag" and sc.melee_reach_px == 40 and sc.fight_slow_every == 10,
          "settings: an unknown approach = drag (rc13.11.36), numbers clamped")
    # rc13.11.36 MELEE_REV: the old default values saved by an older build become the new ones once; a choice stays
    old = ScanSettings.from_dict({"melee_approach": "walk", "lock_lost_sec": 0.4, "approach_stuck_sec": 0.6})
    kept = ScanSettings.from_dict({"melee_approach": "walk", "lock_lost_sec": 0.7, "melee_rev": 1})
    check((old.melee_approach, old.lock_lost_sec, old.approach_stuck_sec, kept.melee_approach, kept.lock_lost_sec)
          == ("drag", 1.0, 1.5, "walk", 0.7), "settings: MELEE_REV moves the old defaults once, keeps a saved choice")
    check(ScanSettings.from_dict({"melee_approach": "drag"}).melee_approach == "drag", "settings: drag kept")
    new = ("melee_reach_px", "fight_slow_every", "pull_room_min_px", "near_tie_px", "melee_approach",
           "melee_engage_px", "melee_stop_short_px", "walk_reclick_sec", "near_switch_px")
    names = {f[0] for f in sp.FIELDS}
    check(all(n in names for n in new), f"settings: every new number is a Hunt tab box ({[n for n in new if n not in names]})")
    keys = [f[1] for f in sp.FIELDS if f[0] in new] + ["warn_pull_room", "blind_h"]
    miss = [(lang, k) for lang in ("ko", "en", "vi") for k in keys + [k + "_tip" for k in keys[:-2]] if k not in I18N[lang]]
    check(not miss, f"settings: label + tooltip in VI / EN / KR ({miss})")
    check(lm.MOB_FOOT_DY == 30, "1: a monster's feet = box centre + 30 (the detector gives no box height)")


def main():
    for fn in (test_beat_grabber, test_pull_room, test_pick_order, test_pick_trace, test_walk_point, test_metrics,
               test_settings):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - one broken test must not hide the others
            import traceback
            traceback.print_exc()
            check(False, f"{fn.__name__} raised {exc!r}")
    print(f"rc13.11.34: {len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
