"""rc13.10.4: the elf took 4-16 s to pick a target when the monsters stood up / down the screen.

Evidence: records_game/m6TSP63T/20261205_003436_hunt (elf, rc13.10.3, measured by hand 487 px, reach in use 559):
kill -> next drag mostly 0.6-1.1 s but 4.4 / 6.3 / 8.7 / 16.2 s; out_of_range_skip of boxes 358-551 px on screen =
iso 586-756 > 559 (the iso rule doubles a screen dy). The bot stood still: no shot, no step.

1. the reach has a vertical axis (targeting.reach_toward / default_v / ctx.state["reach_v"]): a measure near horizontal
   starts it at the measure in screen px, standing shots / walks up or down learn it (combat._dir_learn)
2. idle >= PROBE_IDLE_SEC: the nearest box within PROBE_SHARE x the reach toward it is dragged once (reach_probe)
3. session._reach_step: idle 2 s, leader within move_range + 3 steps (tests/test_rc13_7.py test_reach_step)
4. summary next_target_slow {n, why}; replay 003436 before -> after (estimate)
5. e2e: python tests/test_combat_e2e.py j
Run: python tests/test_rc13_10_4.py
"""
import json
import os
import statistics
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from lineage_auto.features import combat as cb, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature, iso_dist  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402

REC = os.path.join(ROOT, "records_game", "m6TSP63T", "20261205_003436_hunt")


def _elf(dxy=()):
    tg = Tg(Ctx("elf"), (CHAR[0] + 300, CHAR[1]))
    tg.ctx.account.scan.attack_range, tg.ctx.account.scan.attack_range_px = 24, 487
    tg.ctx.account.scan.attack_range_dxy = list(dxy)
    return tg


def test_axes():
    check(tgm.reach_dir((CHAR[0] - 200, CHAR[1] + 297), CHAR) == "v" and tgm.reach_dir((CHAR[0] + 480, CHAR[1] + 168),
                                                                                       CHAR) == "h",
          "003436: (-200, 297) is up / down, (480, 168) across")
    check(round(tgm.reach_toward((0, 300), (0, 0), 487, 974)) == 974
          and round(tgm.reach_toward((300, 0), (0, 0), 487, 974)) == 487, "the ellipse's axes")
    scan = _elf().scan
    check(tgm.default_v(487, scan) == 487, "no dx / dy saved: the iso circle (as rc13.10)")
    scan.attack_range_dxy = [480, 40]
    check(tgm.default_v(487, scan) == 974, "a measure across: the vertical = the measure in screen px")
    scan.attack_range_dxy = [200, 200]
    check(tgm.default_v(487, scan) == 487, "a slanted measure: iso")
    across, plain = _elf([487, 0]), _elf()
    up = (CHAR[0], CHAR[1] - 360)  # iso 720
    check(across.in_hand_reach(up, CHAR) and not plain.in_hand_reach(up, CHAR),
          "360 px straight up: in reach after a measure across, out of it with the iso circle")
    check(not across.in_hand_reach((CHAR[0] + 600, CHAR[1]), CHAR), "600 px across stays out (487 x 1.15 = 560)")
    plain.ctx.state["reach_v"] = 700
    check(plain.in_hand_reach((CHAR[0] - 200, CHAR[1] + 297), CHAR), "a learned vertical 700 takes iso 627 up / down")


class ProbeTg(Tg):
    _reach_probe = TargetingFeature._reach_probe
    _kept_t = 0.0

    def tank(self):
        return False

    def is_banned(self, p):
        return False

    def _recent_miss(self, p):
        return False

    def is_blocked(self, p):
        return False

    def _not_monster(self, p, rect):
        return None


def test_probe():
    tg = ProbeTg(Ctx("elf"), (CHAR[0] + 300, CHAR[1]))
    tg.ctx.account.scan.attack_range, tg.ctx.account.scan.attack_range_px = 24, 559
    rect = tg.ctx.rect()
    near_v, far = (CHAR[0] - 200, CHAR[1] + 297), (CHAR[0] - 100, CHAR[1] + 420)  # iso 627 / 852 (> 1.4 x 559)
    tg.last_out_points = [far, near_v]
    now = tgm.time.monotonic()
    tg.ctx.state["fight_end_t"] = now - 1.0
    check(tg._reach_probe(rect, CHAR) is None, "1 s after a fight: no probe")
    tg.ctx.state["fight_end_t"] = now - 2.0
    check(tg._reach_probe(rect, CHAR) == near_v and tg.ctx.state["reach_probe"]["dir"] == "v",
          "2 s idle: the nearest box within 1.4 x the reach is probed (up / down)")
    check(tg.in_hand_reach(near_v, CHAR, keep=True), "the probe's box counts as in reach while it is under way")
    tg.ctx.state.pop("reach_probe")
    tg.last_out_points = [far]
    check(tg._reach_probe(rect, CHAR) is None, "iso 852 > 1.4 x 559: no probe")
    tg.last_out_points = [near_v]
    tg.ctx.state["dir_ban"] = {"v": (600, now + 60)}
    check(tg._reach_probe(rect, CHAR) is None and not tg.in_hand_reach(near_v, CHAR),
          "a walk at 600 up / down under 60 s ago: nothing at or past 600 that way")
    tg.ctx.state["dir_ban"] = {"v": (600, now - 1)}
    check(tg._reach_probe(rect, CHAR) == near_v, "60 s later the ban is over")
    tg.ctx.state.pop("dir_ban")
    tg.ctx.state.pop("reach_probe")
    tg.ctx.state["out_of_arrows"] = True
    check(tg._reach_probe(rect, CHAR) is None, "out of arrows: no probe")


def test_probe_result():
    ctx = Ctx("elf")
    ctx.account.scan.attack_range, ctx.account.scan.attack_range_px = 24, 487
    tg = Tg(ctx, (CHAR[0] + 300, CHAR[1]))
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._no_proof = lambda *a: None
    t = tgm.time.monotonic()
    ctx.state["reach_probe"] = {"p": (CHAR[0] - 200, CHAR[1] + 297), "d": 627.0, "dir": "v", "t": t}
    cf._probe_result(walked=False)
    ev = ctx.recorder.kinds("reach_probe")[-1]
    check(ctx.state.get("reach_v") == 627 and ev["dir"] == "v" and ev["walked"] is False and ev["new_reach"] == 627
          and "reach_probe" not in ctx.state, f"standing: the vertical axis grows to 627 ({ev})")
    check(ctx.account.scan.attack_range_px_learned == 0, "the horizontal axis is untouched")
    ctx.state["reach_probe"] = {"p": (CHAR[0] + 650, CHAR[1]), "d": 650.0, "dir": "h", "t": t}
    cf._learn_reach(650, point=(CHAR[0] + 650, CHAR[1]), char=CHAR)  # the probe walked us (range_walk / brake)
    ev = ctx.recorder.kinds("reach_probe")[-1]
    ban = ctx.state["dir_ban"]["h"]
    check(ev["walked"] is True and ban[0] == 650.0 and 59 < ban[1] - tgm.time.monotonic() <= 60
          and ctx.account.scan.attack_range_px_learned == 0 and len(ctx.recorder.kinds("dir_ban")) == 1,
          f"walked: one dir_ban h 650 for 60 s, the reach in use (487 < 0.9 x 650) unchanged ({ev})")
    cf._reach_shot(700, "v")
    check(ctx.state["reach_v"] == 700, "a standing kill up / down at 700 raises the vertical axis")
    cf._reach_shot(2000, "v")
    check(ctx.state["reach_v"] == 974, "never past the set reach in screen px (2 x 487)")
    cf._learn_reach(400, point=(CHAR[0], CHAR[1] + 400), char=CHAR)
    check(ctx.state["reach_v"] == 720 and ctx.state["dir_ban"]["v"][0] == 800,
          "a walk up / down at iso 800 -> 0.9 x 800 = 720, nothing at or past 800 that way for 60 s")
    cf._learn_reach(120, point=(CHAR[0] + 120, CHAR[1]), char=CHAR)
    check(ctx.state["dir_ban"]["h"][0] == 650.0, "a short walk (120 < 60 % of 487) bans nothing")
    check(not hasattr(cb, "WALK_ON_ATTACK_N"), "rc12.6 walk_on_attack is gone")


def test_summary():
    ev = [{"kind": "kill_next", "t": 10.0, "ms": 5000}, {"kind": "out_of_range_skip", "t": 7.0},
          {"kind": "kill_next", "t": 20.0, "ms": 4000}, {"kind": "fight_end", "t": 18.0, "outcome": "no_sword_lock"},
          {"kind": "kill_next", "t": 30.0, "ms": 3500}, {"kind": "kill_next", "t": 40.0, "ms": 900}]
    m = hunt_metrics.metrics(ev, 60.0)
    check(m["next_target_slow"] == {"n": 3, "why": {"out_of_range": 1, "missed": 1, "no_box": 1}},
          f"next_target_slow {m['next_target_slow']}")


def replay_003436():
    """Estimate: a kill -> next wait with an out_of_range_skip of a box within PROBE_SHARE x the reach would now end
    PROBE_IDLE_SEC after the kill (or at that skip, if later) + the recorded median pick -> drag."""
    path = os.path.join(REC, "events.jsonl")
    if not os.path.exists(path):
        print("   skip: 003436 not on this machine")
        return
    ev = [json.loads(line) for line in open(path, encoding="utf-8")]
    picks = [d["t"] - p["t"] for p in ev if p["kind"] == "target_pick"
             for d in ev if d["kind"] == "drag_chat" and 0 <= d["t"] - p["t"] <= 3]
    to_drag = statistics.median(picks)
    before, after, why_after = [], [], {}
    for e in ev:
        if e["kind"] != "kill_next":
            continue
        a, b = e["t"] - e["ms"] / 1000.0, e["t"]
        ok = [s["t"] for s in ev if s["kind"] == "out_of_range_skip" and a <= s["t"] < b
              and s["iso_nearest"] <= tgm.PROBE_SHARE * s["reach"]]
        new = e["ms"]
        if ok:
            new = min(new, round(1000 * (max(ok[0], a + tgm.PROBE_IDLE_SEC) + to_drag - a)))
        before.append(e["ms"])
        after.append(new)
        if new > hunt_metrics.SLOW_NEXT_MS:  # still slow: what kept it before the far box showed up
            w = hunt_metrics.slow_reason(ev, a, (ok[0] if ok else b) - 0.01)
            why_after[w] = why_after.get(w, 0) + 1
    m = hunt_metrics.metrics(ev, max(x["t"] for x in ev))
    pct = hunt_metrics._pct
    print(f"   003436 kill -> next drag (n {len(before)}, pick -> drag {to_drag:.2f} s):")
    print(f"     {'':<18}{'before':>8}{'after':>8}")
    print(f"     {'p50 ms':<18}{pct(before, 50):>8}{pct(after, 50):>8}")
    print(f"     {'p90 ms':<18}{pct(before, 90):>8}{pct(after, 90):>8}")
    print(f"     {'> 3 s':<18}{m['next_target_slow']['n']:>8}{sum(why_after.values()):>8}")
    print(f"     why before {m['next_target_slow']['why']}  after {why_after}")
    check(m["next_target_slow"]["why"].get("out_of_range") == 4, "003436: 4 slow waits were out_of_range")
    check(not why_after.get("out_of_range"), "every out_of_range wait is now probed (estimate)")


TESTS = [test_axes, test_probe, test_probe_result, test_summary, replay_003436]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.10.4 tests OK")
