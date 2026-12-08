"""rc13.11.9: bow prince (mG1RN30H/20261206_155800_hunt, rc13.11.8: 47 kills / 574 s) - near first with a near scan while
locked far, drag again right after a key, drop a lock that leaves the reach (no walk), take a wounded lock back, gaps
without an attack, far_stall, engage phases, HP potion under 50 % while hit, a bow re-reads the cursor before the press.

The fight-level checks run in the real session: `python tests/test_combat_e2e.py m`.
Run: python tests/test_rc13_11_9.py
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from lineage_auto.config.models import PotionSetting  # noqa: E402
from lineage_auto.features import combat as cb, survival, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.runtime import detector, hunt_metrics  # noqa: E402

REC = os.path.join(ROOT, "records_game", "mG1RN30H", "20261206_155800_hunt")
at = lambda dx, dy=0: (CHAR[0] + dx, CHAR[1] + dy)  # noqa: E731


class Rec:
    def __init__(self):
        self.events, self.counts = [], {}

    def event(self, kind, **d):
        self.events.append(dict(d, kind=kind))

    def count(self, k, n=1):
        self.counts[k] = self.counts.get(k, 0) + n

    def kinds(self, k):
        return [e for e in self.events if e["kind"] == k]


class PickTg:
    pick_order = TargetingFeature.pick_order
    pick_group = TargetingFeature.pick_group
    approaching = TargetingFeature.approaching
    note_snap = TargetingFeature.note_snap
    wound = TargetingFeature.wound
    _wounded = TargetingFeature._wounded
    wounded_at = TargetingFeature.wounded_at
    take_wounded = TargetingFeature.take_wounded

    def __init__(self):
        self.ctx = type("C", (), {"state": {}, "recorder": Rec()})()


def test_pick_near_first():
    tg = PickTg()
    tg.note_snap([at(-46, 45), at(-286, -174)])  # 155800 f_00001: 64 px and 335 px
    check(tg.pick_order([at(-286, -174), at(-46, 45)], CHAR)[0] == at(-46, 45), "64 px before 335 px")


def test_wounded_order():
    tg = PickTg()
    tg.wound(at(300), 8.8)
    for _ in range(3):
        tg.note_snap([at(300), at(200, 100), at(60)])
    order = tg.pick_order([at(200, 100), at(305), at(60)], CHAR)
    check(order == [at(60), at(305), at(200, 100)], f"near first, then the wounded lock, then the rest ({order})")
    tg.take_wounded(at(305), CHAR)
    ev = tg.ctx.recorder.kinds("resume_wounded")
    check(ev and ev[0]["shot_s"] == 8.8 and not tg.ctx.state["wounded"], f"resume_wounded once ({ev})")
    tg.wound(at(300), 2.0)
    tg.ctx.state["wounded"][0] = (at(300), time.time() - tgm.WOUNDED_SEC - 1, 2.0)
    check(tg.wounded_at(at(300)) is None and tg.ctx.recorder.counts.get("abandoned_unkilled") == 1,
          "after WOUNDED_SEC: gone, counted abandoned_unkilled")


class ProbeTg:
    probe = TargetingFeature.probe
    _near_spots = TargetingFeature._near_spots
    _foot_spots = TargetingFeature._foot_spots
    _at_feet = TargetingFeature._at_feet
    _hash_after_hover = TargetingFeature._hash_after_hover
    on_player = TargetingFeature.on_player  # rc13.11.11 B1
    bow = TargetingFeature.bow

    def __init__(self, ctx):
        self.ctx, self.input, self.scan, self.misses, self.confirmed = ctx, ctx.input, ctx.account.scan, [], None

    def _is_corpse_blob(self, p):
        return False

    def _record_hover(self, p, c):
        pass

    def _not_target(self, p, r):
        return None

    def _note_miss(self, p):
        self.misses.append(p)

    def _ban_member(self, p, c):
        pass


def _cursor_at(ctx, hot):
    """The attack cursor only within 6 px of ``hot`` (local) - the mouse = the last move of ctx.input."""
    def read():
        moves = [x for x in ctx.input.log if x[0] == "move"]
        if not moves:
            return "ground"
        sx, sy = moves[-1][1:3]
        lx, ly = sx - ctx.rect().x, sy - ctx.rect().y
        return "sword" if abs(lx - hot[0]) <= 6 and abs(ly - hot[1]) <= 6 else "ground"
    return read


def test_near_spots():
    """155800 t 2.6: the 64 px orc read ground on its box centre - its body above it is hovered too."""
    ctx = Ctx("prince")
    ctx.state["char"] = CHAR
    tg = ProbeTg(ctx)
    real = cb.CursorProbe.current_hash
    try:
        box = at(-46, 45)
        cb.CursorProbe.current_hash = staticmethod(_cursor_at(ctx, (box[0], box[1] - 18)))
        t = tg.probe([box, at(-286, -174)], ctx.rect())
        check(t is not None and t.local == (box[0], box[1] - 18), f"the near box taken on its body ({t and t.local})")
        far = at(300)
        cb.CursorProbe.current_hash = staticmethod(_cursor_at(ctx, (far[0], far[1] - 18)))
        n = len(ctx.input.log)
        check(tg.probe([far], ctx.rect()) is None and len([x for x in ctx.input.log[n:] if x[0] == "move"]) == 1,
              "a far box: the centre only (one hover)")
    finally:
        cb.CursorProbe.current_hash = real


def test_bow_reads_before_press():
    """B4: a probe proved it 0.3 s ago, but the cursor on the press point reads ground now -> no press (no walk)."""
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    p = at(200)
    tg = Tg(ctx, p)
    cf = cb.CombatFeature(ctx, targeting=tg)
    real = cb.CursorProbe.current_hash
    cb.CursorProbe.current_hash = staticmethod(lambda: "ground")
    try:
        tg.confirmed = (p, time.time() - 0.3, "sword")
        ok = cf._drag_to_chat(*ctx.rect().to_screen(*p))
        check(not ok and not any(x[0] == "hold" for x in ctx.input.log), "bow: ground under the mouse = no press")
    finally:
        cb.CursorProbe.current_hash = real


def test_far_stall_rule():
    ctx = Ctx("prince")
    cf = cb.CombatFeature(ctx, targeting=Tg(ctx, at(450)))
    cf._hold_t, cf._stall_t, cf._stall_ref = 100.0, None, None
    cf._dist = 450
    check(not cf._far_stall(103.9) and cf._far_stall(104.0), "450 px, no sign: far_stall at 4 s")
    cf._stall_t = None
    cf._dist = 450
    cf._far_stall(100.0)
    cf._dist = 410  # it came 40 px nearer at 102 s: a sign of a hit
    cf._far_stall(102.0)
    cf._dist = 405
    check(not cf._far_stall(105.0) and cf._far_stall(106.0), "coming nearer restarts the 4 s")
    cf._dist = 200
    check(not cf._far_stall(200.0), "under 250 px: never")


def test_potion_low_hurt():
    ctx = Ctx("prince")
    ctx.account.health.potions = [PotionSetting(enabled=True, stat="hp", key="F8", pct=30, cooldown=1.0)]
    h = survival.HealthFeature(ctx)
    pressed = []
    ctx.press_slot = lambda page, key, **k: pressed.append(key)
    h._hp_log = [(time.time() - 1, 60), (time.time(), 45)]
    h._extra_potions(45)
    check(pressed == ["F8"], f"HP 45 % falling: the 30 % potion goes out ({pressed})")
    h._hp_log = [(time.time(), 45)]
    h._extra_used = {}
    pressed.clear()
    h._extra_potions(45)
    check(not pressed, "HP 45 % not falling: the potion's own 30 % holds")


def test_danger_trace():
    ctx = Ctx("prince")
    ctx.recorder = Rec()
    ctx.state.update(char=CHAR, mobs_seen=[at(90), at(300)])
    h = survival.HealthFeature(ctx)
    for hp in (60, 58, 33):
        h._danger_now(hp)
    tr = ctx.recorder.kinds("danger_trace")
    check(tr and tr[0]["trace"][-1][1:] == [33, 90, 2] and "heal_left" in tr[0],
          f"danger_trace [s, hp, nearest px, boxes] ({tr})")


def test_metrics():
    ev = [{"kind": "fight_end", "t": 10.0, "seconds": 10.0, "outcome": "chat_kill", "mob": "오크 궁수"},
          {"kind": "no_attack_gap", "t": 3.0, "s": 1.2, "why": "cast"},
          {"kind": "no_attack_gap", "t": 6.0, "s": 0.8, "why": "probe"},
          {"kind": "recast_drag", "t": 3.1, "ms": 120},
          {"kind": "engage_phase", "t": 1.0, "engage_ms": 400, "wait_ms": 100, "pick_ms": 50, "hover_ms": 60,
           "settle_ms": 90, "drag_ms": 100, "detect_ms": 50, "probe_ms": 60},
          {"kind": "out_of_reach_drop", "t": 5.0}, {"kind": "far_stall", "t": 7.0}]
    m = hunt_metrics.metrics(ev, 20.0)
    g = m["no_attack_gaps"]
    check(g["n"] == 2 and g["total_s"] == 2.0 and g["pct_of_fight"] == 20.0 and list(g["why"]) == ["cast", "probe"],
          f"no_attack_gaps {g}")
    check(m["recast_drag_ms"]["p50"] == 120 and m["out_of_reach_drop"] == 1 and m["far_stall"] == 1
          and m["kill_s_by_mob"] == {"오크 궁수": {"n": 1, "p50_s": 10.0}}, "recast / drops / kill time by monster")
    check(m["engage_phase_ms"]["settle_ms"] == 90 and m["engage_phase_ms"]["wait_ms"] == 100, "engage phases")


def test_constants():
    check(detector.FAST_CPU_MAX == 50, "B6: fast search only under 50 % CPU")
    from lineage_auto.features import ring_probe
    check(ring_probe.COOLDOWN_HURT == 0.7, "A1c: hp_falling ring every 0.7 s")
    check(cb.NEAR_SCAN_SEC <= 0.5 and cb.NEAR_RING_SEC == 1.5, "A1b: near scan 0.5 s, ring 1.5 s")


def test_record_155800():
    """What rc13.11.8 did on 155800 (the numbers this build is measured against)."""
    path = os.path.join(REC, "events.jsonl")
    if not os.path.exists(path):
        print("skip: 155800 not on this machine")
        return
    ev = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    sw = [e for e in ev if e["kind"] == "near_threat_switch"]
    casts = [e for e in ev if e["kind"] == "cast_after_drop"]
    check(len(sw) == 14 and len(casts) == 14, "155800: 14 near_threat_switch, 14 cast_after_drop")
    m = hunt_metrics.metrics(ev, 574.0)
    print(f"   155800 rc13.11.8: near_first_pct {m['near_first_pct']}, engage_ms {m['engage_ms']}, "
          f"no_attack_gaps (not logged then) {m['no_attack_gaps']['n']}")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("rc13.11.9 tests OK")
