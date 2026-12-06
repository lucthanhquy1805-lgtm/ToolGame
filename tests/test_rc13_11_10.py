"""rc13.11.10: bow prince (mG1RN30H/20261206_174840 rc13.11.8 / 180121 rc13.11.9) - a monster under our feet is hovered
on its outer side (dragged anyway while HP falls), the next target comes from the fight's queue / background plan without
waiting for a new detection, self_idle 0.6 s (2 still reads) drags again, a box walking in nearer than the lock takes its
place ("approach"), CursorWatch ignores one small drift after a drag, the partial summary carries the metrics.

Run: python tests/test_rc13_11_10.py
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, check, texture  # noqa: E402
from test_rc13_11_9 import ProbeTg, _cursor_at  # noqa: E402
from lineage_auto.features import combat as cb, targeting as tgm  # noqa: E402
from lineage_auto.features.self_active import SelfActive  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.winapi import hotkeys as hk  # noqa: E402

REC = os.path.join(ROOT, "records_game", "mG1RN30H")
at = lambda dx, dy=0: (CHAR[0] + dx, CHAR[1] + dy)  # noqa: E731
FOOT = (640, 413)  # 180121 t 8.98: the near_threat target, 33 px under the character (640, 380)


def _moves(ctx, start=0):
    return [x for x in ctx.input.log[start:] if x[0] == "move"]


# ---------------------------------------------------------------- 1. a box under our feet
def test_foot_box_outer_edge():
    ctx = Ctx("prince")
    ctx.state["char"] = CHAR
    tg = ProbeTg(ctx)
    edge = (FOOT[0], FOOT[1] + 18)  # the side away from us
    real = cb.CursorProbe.current_hash
    try:
        cb.CursorProbe.current_hash = staticmethod(_cursor_at(ctx, edge))
        t0 = time.perf_counter()
        t = tg.probe([FOOT, at(346)], ctx.rect())
        ms = 1000 * (time.perf_counter() - t0)
        check(t is not None and t.local == edge, f"the foot box taken on its outer edge ({t and t.local})")
        check(len(_moves(ctx)) == 2 and ms <= 400, f"centre + 1 spot, never the far box first ({len(_moves(ctx))} "
                                                     f"hovers, {ms:.0f} ms)")
        spots = tg._foot_spots(FOOT, CHAR)
        check(len(spots) <= tgm.FOOT_SPOTS_N and spots[0] == edge and not any(tgm.in_self(q, CHAR) for q in spots),
              f"at most 6 spots, the outer edge first, none on our sprite ({spots})")
        # nothing reads attack: no miss cached next to us (tried again next scan), the far box is probed after it
        cb.CursorProbe.current_hash = staticmethod(lambda: "ground")
        tg.misses.clear()
        check(tg.probe([FOOT], ctx.rect()) is None and not tg.misses, "a foot spot is never cached as a miss")
        # HP falling: dragged on the outer edge anyway
        ctx.state["hp_falling"] = True
        t = tg.probe([FOOT, at(346)], ctx.rect())
        check(t is not None and t.local == edge and tg.force_drag and tg.force_drag[0] == edge,
              f"HP falling, no attack cursor: the outer edge is the target ({t and t.local})")
        check(tg.confirmed and tg.confirmed[0] == edge, "marked fresh: engage drags it before its loop")
        ctx.account.weapon = "bow"
        cf = cb.CombatFeature(ctx, targeting=tg)
        check(cf._fresh(edge) is not None, "combat sees it as fresh")
        ok = cf._drag_to_chat(*ctx.rect().to_screen(*edge))
        check(ok and tg.force_drag is None and any(x[0] == "hold" for x in ctx.input.log),
              "the forced drag goes out even though the cursor reads ground")
    finally:
        cb.CursorProbe.current_hash = real


def test_no_negative_case_at_feet():
    ctx = Ctx("prince")
    ctx.state["char"] = CHAR
    saved = []
    ctx.hard_case = lambda *a, **k: saved.append(a[1])
    ctx.cursors.classify = lambda h: "ground"
    ctx.recorder.hover = lambda *a, **k: None
    tg = TargetingFeature(ctx)
    tg._record_hover(FOOT, "ground")
    tg._record_hover(at(200), "ground")
    check(saved == [at(200)], f"no negative hard case within 70 px of us ({saved})")


# ---------------------------------------------------------------- 2 / 6. the next target from the queue / the plan
def _queue_tg(boxes, frame_age=0.1):
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    ctx.state["char"] = CHAR
    ctx.recorder.hover = lambda *a, **k: None
    tg = TargetingFeature(ctx)
    tg.last_monsters = list(boxes)
    tg._frame_t = time.time() - frame_age
    return ctx, tg


def test_queue_from_last_frame():
    dead, nxt = at(200), at(-150, 40)
    ctx, tg = _queue_tg([dead, nxt])
    tg.queue_after = (dead, time.time())
    reads = []
    real = tgm.CursorProbe.current_hash
    tgm.CursorProbe.current_hash = staticmethod(lambda: (reads.append(1), "sword")[1])
    try:
        t0 = time.perf_counter()
        got = tg.quick_next(ctx.rect())
        ms = 1000 * (time.perf_counter() - t0)
    finally:
        tgm.CursorProbe.current_hash = real
    check(got is not None and got.local == nxt and len(reads) == 1 and ms <= 450,
          f"no queue: the newest frame's box hovered once, no new detection ({got and got.local}, {ms:.0f} ms)")
    ev = ctx.recorder.kinds("queue_hit")
    check(ev and ev[0]["via"] == "hover" and ctx.recorder.kinds("plan_ready"), f"queue_hit + plan_ready ({ev})")
    # an old frame (>= 300 ms) and no queue: nothing hovered, a miss (acquire waits for a new detection)
    ctx, tg = _queue_tg([dead, nxt], frame_age=0.5)
    tg.queue_after = (dead, time.time())
    check(tg.quick_next(ctx.rect()) is None and ctx.recorder.kinds("queue_miss"), "an old frame: queue_miss")
    # not right after a fight: no queue event
    ctx, tg = _queue_tg([nxt])
    tg.quick_next(ctx.rect())
    check(not ctx.recorder.kinds("queue_miss") and not ctx.recorder.kinds("queue_hit"), "no fight end, no queue event")


def test_plan_drag_fast():
    """A candidate confirmed 0.4 s ago in the fight: taken with no hover, dragged at once (bow: one cursor read)."""
    dead, nxt = at(200), at(-150, 40)
    ctx, tg = _queue_tg([dead, (nxt[0] + 6, nxt[1] + 3)], frame_age=0.6)  # the box walked 7 px since
    ctx.account.scan.drag_fast = True
    tg.plan = [(nxt, time.time() - 0.4, "sword"), (at(300), time.time() - 1.5, "sword")]
    tg.queue_after = (dead, time.time())
    cf = cb.CombatFeature(ctx, targeting=tg)
    real = cb.CursorProbe.current_hash
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    try:
        t0 = time.perf_counter()
        got = tg.quick_next(ctx.rect())
        n = len(_moves(ctx))
        ok = got is not None and cf._drag_to_chat(*got.screen)
        ms = 1000 * (time.perf_counter() - t0)
    finally:
        cb.CursorProbe.current_hash = real
    check(got is not None and got.local == (nxt[0] + 6, nxt[1] + 3) and n == 0,
          f"the plan point follows its box, no hover ({got and got.local}, {n} moves)")
    check(ok and ms <= 250, f"plan -> drag in {ms:.0f} ms (<= 250)")
    ev = ctx.recorder.kinds("plan_ready")
    check(ev and ev[0]["n"] == 1 and 300 <= ev[0]["confirmed_age_ms"] < 1000 and ev[0]["top_dist"] == 155,
          f"plan_ready {{n, top_dist, confirmed_age_ms}} ({ev})")
    check(ctx.recorder.kinds("queue_hit")[0]["via"] == "plan", "queue_hit via plan")


def test_plan_tick():
    lock, a, b = at(300), at(-120, 30), at(150, -90)
    ctx, tg = _queue_tg([lock, a, b])
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._plan_t = 0.0
    real = cb.CursorProbe.current_hash
    cb.CursorProbe.current_hash = staticmethod(_cursor_at(ctx, a))
    try:
        now = time.time()
        cf._plan_tick(ctx.rect(), CHAR, lock, now)
        cf._plan_tick(ctx.rect(), CHAR, lock, now + 0.1)  # under PLAN_HOVER_SEC: nothing
        cf._plan_tick(ctx.rect(), CHAR, lock, now + 0.35)
    finally:
        cb.CursorProbe.current_hash = real
    got = [(p, c is not None) for p, _t, c in tg.plan]
    check(got == [(a, True), (b, False)], f"one hover a tick, nearest first, the next one after ({got})")
    moves = _moves(ctx)
    check(len(moves) == 4, f"each hover goes back to the chat drop ({len(moves)} moves)")


# ---------------------------------------------------------------- 3. self idle 0.6 s
def test_self_idle_two_reads():
    lock = at(250)
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    tg = type("T", (), {"last_monsters": [lock], "leader_body": lambda self: None})()
    cf = cb.CombatFeature(ctx, targeting=tg)
    frame = texture()
    t0 = time.time()
    sa = SelfActive()
    sa.attack, sa.all, sa.last_active = [20.0] * 5, [0.5] * 20, t0
    sa.prev = SelfActive.roi(frame, CHAR)
    ctx.state["self_active"] = sa
    cf._grab = lambda rect: frame
    cf._dragged, cf._hold_t, cf._cluster, cf._refresh_t, cf._still_n = (1, 1), t0, False, t0, 0
    drags = []
    cf._drag_to_chat = lambda x, y, why="first": (drags.append(why), True)[1]
    at_t = None
    for i in range(1, 8):
        now = t0 + 0.21 * i  # the fight beats
        cf._keep_attacking(ctx.rect(), CHAR, lock, now)
        if drags and at_t is None:
            at_t = now - t0
    ev = ctx.recorder.kinds("attack_refresh")
    check(at_t is not None and abs(at_t - 0.63) < 0.01 and ev[0]["refresh_gap_ms"] <= 800,
          f"still >= 0.6 s (3 still reads) -> drag again at {at_t} s, refresh_gap {ev and ev[0]['refresh_gap_ms']} ms")
    cf._still_n = 0  # rc13.11.11 B4: one still read + 0.6 s is enough now; none is not
    sa.last_active = t0 + 10.0 - 1.0
    cf._refresh_t = t0
    drags.clear()
    sa.prev = None  # the first read of a new drag has no change: not a still read
    cf._keep_attacking(ctx.rect(), CHAR, lock, t0 + 10.0)
    check(not drags, "no still read yet is not enough")


# ---------------------------------------------------------------- 4. approach
def test_approach_switch():
    lock = at(330)
    coming = at(200)  # walked 300 -> 200 px
    check(cb.switch_rule(CHAR, lock, [coming], 1.0, 0, coming=[coming]) == ("approach", coming),
          "a box walking in to 200 px while the lock is 330 px -> approach")
    check(cb.switch_rule(CHAR, lock, [coming], 1.0, 0) is None, "the same box standing still: no switch")
    check(cb.switch_rule(CHAR, lock, [at(240)], 1.0, 0, coming=[at(240)]) is None,
          "240 px is not 30 % nearer than 330 px")
    check(cb.switch_rule(CHAR, lock, [at(60)], 1.0, 0, quiet=True)[0] == "near_threat",
          "a box at 60 px: near_threat at once, even right after a switch")
    check(cb.switch_rule(CHAR, lock, [at(110)], 1.0, 12, quiet=True)[0] == "near_threat", "HP falling: at once")
    # no ping-pong: the lock left for "approach" 1 s ago walks in again - not taken back unless the nearest box
    old, other = at(150, 40), at(140, -20)
    check(cb.switch_rule(CHAR, at(330), [old, other], 1.0, 0, coming=[old], recent=[old]) is None,
          "the lock just left is not taken back within 3 s (another box is nearer)")
    check(cb.switch_rule(CHAR, at(330), [old], 1.0, 0, coming=[old], recent=[old])[0] == "approach",
          "unless it is the nearest box")


def test_approach_in_fight():
    """_switch feeds targeting.approaching from the fight's own detections (track_current -> note_snap)."""
    class PickTg:
        approaching = TargetingFeature.approaching
        note_snap = TargetingFeature.note_snap

    tg = PickTg()
    for d in range(300, 199, -20):  # ~5 detections a second in a fight, an orc walks ~100 px/s
        tg.note_snap([at(330), at(d)])
    check(tg.approaching(at(200), CHAR) and not tg.approaching(at(330), CHAR), "300 -> 200 px = coming")
    src = open(os.path.join(ROOT, "lineage_auto", "features", "targeting.py"), encoding="utf-8").read()
    body = src[src.index("    def track_current"):src.index("    def closer_than")]
    check("self.note_snap(hits)" in body, "track_current keeps the snapshots during a fight")
    check(cb.SWITCH_CHECK_SEC <= 0.5, "switch rules every 0.5 s")


# ---------------------------------------------------------------- 7. CursorWatch
def test_cursor_watch():
    cw = hk.CursorWatch()
    for t in (1.0, 1.06):  # 0.5 s after the drag ended, 2 still reads
        cw.update(t, (1240, 850), 0.5)
    check(cw.anchor == (1240, 850), "anchored after 2 still reads >= 0.4 s after the bot's move")
    cw2 = hk.CursorWatch()
    cw2.update(0.7, (1240, 850), 0.5)
    cw2.update(0.76, (1240, 850), 0.5)
    check(cw2.anchor is None, "under 0.4 s after the drag: no anchor")
    check(cw.update(1.2, (1270, 865), 0.5) is None and cw.ignored == [(45, (1240, 850))],
          "one 45 px drift after a drag: no stop, logged as cursor_drift_ignored")
    check(cw.update(1.3, (1470, 865), 0.5) is not None, "a person drags 200 px: stop")
    cw = hk.CursorWatch()
    for t in (1.0, 1.06):
        cw.update(t, (600, 400), 0.5)
    check(cw.update(1.2, (650, 400), 0.5) is None and cw.update(1.8, (700, 400), 0.5) is not None,
          "two 50 px drifts within 1 s: stop")
    cw = hk.CursorWatch()
    for t in (1.0, 1.06):
        cw.update(t, (600, 400), 0.5)
    check(cw.update(1.2, (650, 400), 0.5) is None and cw.update(2.5, (700, 400), 0.5) is None,
          "two 50 px drifts 1.3 s apart: no stop")


# ---------------------------------------------------------------- 5. partial summary
def test_partial_summary():
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "recorder.py"), encoding="utf-8").read()
    snap = src[src.index("    def snapshot"):src.index("    def close")]
    check("_full_summary" in snap, "snapshot writes the hunt metrics too")
    m = hunt_metrics.metrics([{"kind": "queue_hit", "t": 1.0, "via": "plan"}, {"kind": "queue_miss", "t": 2.0},
                              {"kind": "approach_switch", "t": 3.0}], 10.0)
    check(m["queue_hit_pct"] == 50.0 and m["queue_via_plan"] == 1 and m["switch_reasons"]["approach"] == 1,
          "summary queue_hit_pct / queue_via_plan / switch_reasons.approach")


def test_records():
    """What rc13.11.8 / .9 did (the numbers the next real run is measured against)."""
    for name in ("20261206_174840_hunt", "20261206_180121_hunt"):
        path = os.path.join(REC, name, "events.jsonl")
        if not os.path.exists(path):
            print(f"skip: {name} not on this machine")
            continue
        ev = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
        dur = max(e.get("t", 0) for e in ev)
        m = hunt_metrics.metrics(ev, dur)
        print(f"   {name}: engage_ms {m['engage_ms']} next_target_ms {m['next_target_ms']} switch_ms {m['switch_ms']} "
              f"gaps {m['no_attack_gaps']['total_s']} s refresh_gap {m['refresh_gap_ms']} ms")
        check(m["engage_ms"]["n"] > 0, f"{name}: the metrics read from events.jsonl")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("rc13.11.10 tests OK")
