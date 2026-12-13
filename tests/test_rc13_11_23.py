"""rc13.11.23: a follower STANDS within scan.leader_stop_px (80) of the leader - no ground click of any kind - and
FOLLOWS only once the leader really left; the crown a decision uses is the median of one source; the Buff tab keeps
rows whose name was left empty.

Evidence: m6TSF63T/rc131116_1208/upd_1210_0033/20261210_022942_hunt (30 wander go_home / go_home_detour at 2.2-2.4 steps
with move_range 3; 24 leader_jump, screen and minimap mixed); the user's video (elf: Buff rows F9 / F10 / F11 with no name
vanished on Apply). The real session loop: tests/test_combat_e2e.py t1..t6.
Run: python tests/test_rc13_11_23.py
"""
import json
import math
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from lineage_auto.config.models import AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from lineage_auto.runtime.context import WalkOffset  # noqa: E402
from lineage_auto.vision import minimap  # noqa: E402


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


class Rec:
    def __init__(self):
        self.events, self.counts = [], {}

    def event(self, kind, **d):
        self.events.append(dict(kind=kind, **d))

    def count(self, k, n=1):
        self.counts[k] = self.counts.get(k, 0) + n


def _lead(move_range=3, cls="elf", weapon=""):
    acc = AccountSettings(character_class=cls)
    acc.weapon = weapon
    acc.scan.move_range = move_range
    acc.scan.home_mode = "leader"
    acc.scan.iso_y_factor = 1.0  # rc13.11.33: these tests (and 26-32 that import _lead) pin the old round zone
    t = [0.0]
    ctx = types.SimpleNamespace(account=acc, state={}, recorder=Rec(), log=lambda m: None)
    lead = lm.LeaderHome(ctx, clock=lambda: t[0])
    return lead, ctx, t


def _vec(steps, dx, dy):
    n = math.hypot(dx, dy)
    return (dx / n * steps * minimap.STEP_MM, dy / n * steps * minimap.STEP_MM)


def test_median_filter_022942():
    lead, ctx, t = _lead()
    true = _vec(2.5, -1, 1)
    seq = [true, _vec(13.8, 1, 0), true, _vec(11.8, 1, 0), true, true, _vec(6.1, 1, 0), true, _vec(5.3, -1, 0),
           _vec(5.3, -1, 0), true, _vec(12.0, 0, 1), true, _vec(10.4, 0, 1), _vec(10.4, 0, 1), true, _vec(6.8, -1, 1)]
    used = []
    for v in seq:
        t[0] += 0.3
        out = lead._filter(v, "screen", None, t[0])
        if out is not None:
            used.append(round(lead.steps(out), 1))
    jumps = [e for e in ctx.recorder.events if e["kind"] == "leader_jump"]
    check(used and max(used) <= 2.6, f"022942 sequence: every decision reads the true 2.5 steps ({sorted(set(used))})")
    check(len(jumps) == len(seq) - len(used), f"every jumpy read dropped as leader_jump ({len(jumps)})")
    # a leader that really moved: 3 reads in a row at the new place are taken
    far = _vec(9.0, 1, 0)
    outs = []
    for _ in range(3):
        t[0] += 0.3
        outs.append(lead._filter(far, "screen", None, t[0]))
    check(outs[:2] == [None, None] and outs[2] is not None and abs(lead.steps(outs[2]) - 9.0) < 0.1,
          "a real move is taken on its 3rd read in a row")
    # no mixing: a minimap read 5 steps off the screen median is a jump too (the other source = the sanity check)
    t[0] += 0.3
    check(lead._filter(_vec(3.0, -1, 0), "minimap", None, t[0]) is None, "a minimap read 6+ steps off the screen ones is dropped")


def _seen(lead, t, steps, src="screen", dx=1, dy=0):
    lead.seen, lead._seen_t, lead.src = True, t[0], src
    lead.vec = _vec(steps, dx, dy)


def test_stand_follow_states():
    lead, ctx, t = _lead(move_range=3)
    stop_steps = 80 / (minimap.STEP_MM * minimap.SCALE)  # 80 px at 1280 in leader steps
    _seen(lead, t, stop_steps * 70 / 80)  # 70 px: on the 80 +- 15 ring
    check(not lead.want_follow(1280, t[0]) and lead.standing() and ctx.state["leader_arrived"],
          "70 px: STAND, arrived")
    # rc13.11.26: the ring 80 +- 15 at any time - 92 px stands, 110 px follows, 50 px steps out
    _seen(lead, t, stop_steps * 92 / 80)
    went = []
    for _ in range(10):
        t[0] += 0.5
        went.append(lead.want_follow(1280, t[0]))
    check(not any(went), "92 px for 5 s: never FOLLOW")
    lead2, _c2, t2 = _lead(move_range=3)
    _seen(lead2, t2, stop_steps * 30 / 80)
    check(lead2.want_follow(1280, t2[0]) and lead2.off_ring(1280) < 0, "30 px: too close (past the 40 px dead zone) = FOLLOW (out to the ring)")
    ctx.account.scan.move_range = 6  # 110 px = 4.8 steps: inside move_range 6, which used to keep it standing
    _seen(lead, t, stop_steps * 105 / 80)  # rc13.11.31: within 80 + follow_hyst_px 40 = 120 a standing one stays
    t[0] += 0.1
    check(not lead.want_follow(1280, t[0]), "105 px: inside the follow dead zone (80 + 40): STAND")
    _seen(lead, t, stop_steps * 130 / 80)
    t[0] += 0.1
    check(lead.want_follow(1280, t[0]) and not lead.standing() and not ctx.state["leader_arrived"],
          "130 px: FOLLOW at once (move_range 6 does not hold it)")
    _seen(lead, t, stop_steps * 0.9)
    check(not lead.want_follow(1280, t[0]) and lead.standing(), "72 px (on the ring): STAND at once")
    stop = [e for e in ctx.recorder.events if e["kind"] == "follow_stop"]
    check(stop and stop[-1]["why"] == "arrived" and abs(stop[-1]["px"] - 80) <= 15, f"follow_stop arrived {stop[-1:]}")
    # move_range 0: the threshold is the stop distance itself
    lead0, ctx0, t0 = _lead(move_range=0)
    _seen(lead0, t0, stop_steps * 1.6)  # rc13.11.31: past 80 + follow_hyst_px 40
    lead0.want_follow(1280, t0[0])
    t0[0] += 0.4
    check(lead0.want_follow(1280, t0[0]), "move_range 0: past 80 px for 0.3 s = FOLLOW")
    # an odometry guess never starts a follow
    lead1, _c, t1 = _lead(move_range=0)
    _seen(lead1, t1, 8.0, src="odometry")
    lead1.want_follow(1280, t1[0])
    t1[0] += 3.0
    check(not lead1.want_follow(1280, t1[0]), "an odometry guess never starts a follow")
    # the crown lost: STAND
    lead.vec, lead._seen_t = None, t[0] - 10
    check(not lead.want_follow(1280, t[0]) and lead.standing(), "crown lost: STAND")
    # never seen (solo): no stand rules
    lead2, _c2, _t2 = _lead()
    check(not lead2.standing(), "never seen this hunt: the old rules (no stand)")
    # rc13.11.26: pull on (sword): ONE stand distance - leader_stop_px, R is no stand distance any more
    lead3, ctx3, _t3 = _lead(cls="prince", weapon="sword")
    ctx3.account.scan.melee_pull, ctx3.account.scan.pull_r_px = True, 100
    check(lead3.stop_px(1280) == ctx3.account.scan.leader_stop_px, "pull on: stand at leader_stop_px")


def test_follow_point_nearer():
    rect = types.SimpleNamespace(w=1280, h=960)
    char = (640, 400)
    lead, _ctx, t = _lead()
    k = minimap.SCALE
    for dx, dy, steps in ((1, 0, 6), (-1, 1, 9), (0, -1, 12), (1, 1, 5), (-1, -1, 30)):
        _seen(lead, t, steps, dx=dx, dy=dy)
        d = lead.px(1280)
        L = (char[0] + lead.vec[0] * k, char[1] + lead.vec[1] * k)
        for turned in (False, True):
            for n in (0, 1):
                p = sm._follow_point(rect, char, lead, d, None, turned=turned, n=n)
                ring = lead.stop_px(1280)
                check(p is not None and abs(math.hypot(p[0] - L[0], p[1] - L[1]) - ring) < abs(d - ring),
                      f"dir ({dx},{dy}) {steps} steps turned={turned}: the click ends nearer the 80 px ring")
    # too close (1 step = 23 px): the click goes AWAY from the crown, out to the ring
    _seen(lead, t, 1.0, dx=1, dy=0)
    d = lead.px(1280)
    p = sm._follow_point(rect, char, lead, d, None)
    L = (char[0] + lead.vec[0] * k, char[1] + lead.vec[1] * k)
    check(p is not None and p[0] < char[0] and abs(math.hypot(p[0] - L[0], p[1] - L[1]) - 80) <= 2,
          f"23 px: the click steps away to the ring ({p})")
    blocked = types.SimpleNamespace(clear_to=lambda a, b: False)
    check(sm._follow_point(rect, char, lead, lead.px(1280), blocked) is None, "every way fenced: no click")


def test_config_and_counts():
    s = ScanSettings.from_dict({})
    check(s.leader_stop_px == 80, "leader_stop_px default 80")
    check(ScanSettings.from_dict({"leader_stop_px": 5}).leader_stop_px == 40, "clamped to 40..300")
    both = ScanSettings.from_dict({"roam": True, "melee_pull": True, "melee_pull_rev": 1})
    check(both.melee_pull and not both.roam, "roam + melee pull never both (the pull wins)")

    class W(WalkOffset):
        pass
    w = W()
    w.account, w.state, w.recorder = AccountSettings(), {"leader_arrived": True}, Rec()
    w.rect = lambda: types.SimpleNamespace(w=1280, h=960)
    for reason in ("follow", "pull_trip", "brake", "wander", "home"):
        w.note_walk((640, 400), (700, 400), reason=reason)
    check(w.recorder.counts.get("clicks_after_arrive") == 2 and w.recorder.counts.get("walkr_follow") == 1,
          f"note_walk: walk_reason counted, clicks_after_arrive only for wander / home ({w.recorder.counts})")


def test_unnamed_buff_rows_kept():
    """User video: an elf's Buff rows F9 / F10 / F11 with the name left empty vanished on Apply (never pressed)."""
    import tkinter as tk
    from tkinter import messagebox
    warnings = []
    messagebox.showwarning = lambda *a, **k: warnings.append(a)
    from lineage_auto import app_paths
    tmp = tempfile.mkdtemp(prefix="la_rc131123_")
    app_paths.data_path = lambda name: os.path.join(tmp, name)
    json.dump({"lang": "vi", "accounts": [{"name": "A", "character_class": "elf"}]},
              open(os.path.join(tmp, app_paths.CONFIG_FILE), "w", encoding="utf-8"))
    from lineage_auto.ui.main_window import MainWindow
    from lineage_auto.ui.skill_setup_modal import SkillSetupModal
    root = tk.Tk()
    try:
        app = MainWindow(root)
        tab = app.current_tab
        modal = SkillSetupModal(tab.frame, tab)
        modal.show()
        root.update()
        for key in ("F9", "F10", "F11"):
            v = modal._add_buff_row(key)
            v["name"].set("")
            v["every"].set(1200)
        modal._apply()
        root.update()
        acc = tab.account
        got = {k: (acc.buff(k).name, acc.buff(k).active, acc.buff(k).period()) for k in ("F9", "F10", "F11")}
        check(not warnings and all(a for _n, a, _p in got.values()), f"3 unnamed rows kept and active ({got}, {warnings})")
        check(got["F9"][0] == "F1:F9", f"the slot names the row ({got['F9'][0]})")
        modal = SkillSetupModal(tab.frame, tab)
        modal.show()
        root.update()
        keys = sorted(v["f_key"].get() for v in modal._rows["buff"])
        check(keys == ["F10", "F11", "F9"], f"reopened: the 3 rows are there ({keys})")
        modal._cancel()
    finally:
        root.destroy()
    from test_rc13_11_12 import _buff
    ctx, feat, clock, pressed = _buff("elf")
    ctx.account.buff_skills.update({k: acc.buff(k) for k in ("F9", "F10", "F11")})
    ctx.mp = 100
    feat.on_start()
    feat.tick(None)
    check(sorted(pressed) == ["F1:F10", "F1:F11", "F1:F9"], f"the elf presses all three at the start ({pressed})")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (test_median_filter_022942, test_stand_follow_states, test_follow_point_nearer, test_config_and_counts,
               test_unnamed_buff_rows_kept):
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.11.23 OK")


if __name__ == "__main__":
    main()
