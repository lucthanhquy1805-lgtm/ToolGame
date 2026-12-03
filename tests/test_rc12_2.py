"""rc12.2: the next monster right after a kill.

1. the box gone BOX_GONE_FAST s + no attack cursor at the lock = dead (not BOX_GONE_SEC), the death time / signal
   kept for the "kill->next" log line of the next fight's first click
2. the next monster is preselected from the fight's last detection (range, not the corpse, nearest first) and
   confirmed with ONE cursor read
3. shooting a far lock while a monster next to us hits us -> switch to that one
4. HP falling with no box next to us: the cursor ring starts with 4 points next to the character
5. tests/kill_next.py (recorded): the 3 records still give the rc12.1 numbers
Run: python tests/test_rc12_2.py
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import ring_probe as rp  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402


def _target(ctx, point):
    return types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point))


def test_fast_death():
    ctx = Ctx("elf")
    ctx.frames = [None]
    ctx.account.melee_max_sec = 5.0
    point = (CHAR[0] + 120, CHAR[1])
    tg = Tg(ctx, point)
    tg.last_dies = []
    seen = {"n": 0}

    def track(rect, anchor, char=None):
        seen["n"] += 1
        return types.SimpleNamespace(local=point, local_x=point[0], local_y=point[1]) if seen["n"] <= 3 else None
    tg.track_current = track  # the box is gone from the 4th detection; rehover_last (the double) = no sword
    cf = cb.CombatFeature(ctx, targeting=tg)
    # rc13.7: held - the cursor read where the mouse sits loses the sword once the box is gone (it died)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword" if seen["n"] <= 3 else "ground")
    t0 = time.time()
    cf.engage(_target(ctx, point), ctx.rect(), CHAR)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    end = ctx.recorder.kinds("fight_end")[-1]
    # rc13.7: after the drag the hover_probe reads the ground twice (0.18 s apart) -> dead in under a second
    check(end["outcome"] in ("gone", "vanished") and end["box_seen_last_s"] < 1.0,
          f"box gone {end['box_seen_last_s']} s + no attack cursor -> {end['outcome']} (rc13.7: < 1 s)")
    died, signal = ctx.state["death"]
    # rc13.8: the cursor verdict waits GONE_HOLD_SEC, so the box-gone net usually signals first - either is a death
    check(signal in ("cursor", "box") and t0 <= died <= time.time(),
          f"death kept for the next click (signal {signal})")
    ctx.state["death"] = (time.time() - 0.3, "chat")
    tg2 = Tg(ctx, point, kill_after=2)
    cb.CombatFeature(ctx, targeting=tg2).engage(_target(ctx, point), ctx.rect(), CHAR)
    ev = ctx.recorder.kinds("kill_next")
    check(ev and ev[0]["signal"] == "chat" and 250 <= ev[0]["ms"] < 1500,
          f"the first click of the next fight logs kill->next {ev and ev[0]['ms']} ms")


def test_preselect():
    ctx = Ctx("elf")
    ctx.recorder.hover = lambda *a, **k: None
    tg = TargetingFeature(ctx)
    tg.char = CHAR
    dead = (CHAR[0] + 100, CHAR[1])
    far = (CHAR[0] + 900, CHAR[1])  # out of the elf's reach
    tg.last_monsters = [far, (CHAR[0] + 200, CHAR[1] + 40), (dead[0] + 10, dead[1]), (CHAR[0] - 150, CHAR[1])]
    tg.preselect_next(dead, CHAR)
    check(tg.next_points == [(CHAR[0] - 150, CHAR[1]), (CHAR[0] + 200, CHAR[1] + 40)],
          f"in range, not the corpse, nearest first: {tg.next_points}")
    reads = []

    def cursor():
        reads.append(1)
        return "sword" if len(reads) == 2 else "ground"
    import lineage_auto.features.targeting as tmod
    tmod.CursorProbe.current_hash = staticmethod(cursor)
    got = tg.quick_next(ctx.rect())
    check(got is not None and got.local == (CHAR[0] + 200, CHAR[1] + 40) and len(reads) == 2,
          "one cursor read per point, the second one confirmed")
    check(tg.next_points == [] and tg.quick_next(ctx.rect()) is None, "one shot")


def test_switch_to_adjacent():
    ctx = Ctx("elf")
    ctx.frames = [None]
    ctx.account.melee_max_sec = 3.0
    far = (CHAR[0] + 250, CHAR[1])
    near = (CHAR[0] + 40, CHAR[1] + 20)
    tg = Tg(ctx, far)
    tg.last_monsters = [near, far]
    tg.closer_than = lambda anchor, char, hurt=False: near if hurt else None
    tg.next_points = []
    tg.probe = lambda points, rect: object()  # rc13.9: the switch hover-confirms the other box
    cf = cb.CombatFeature(ctx, targeting=tg, health=types.SimpleNamespace(  # rc13.9: -15 % in 2 s = "hit"
        hp_falling=lambda: True, hp_drop=lambda: 15, check_death=lambda r: False, last_hp=20))  # rc13.4: elf switches under lock_keep_hp
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    cf.engage(_target(ctx, far), ctx.rect(), CHAR)
    check(cf.last_outcome == "switch" and tg.next_points == [near], "hit by the one next to us -> switch to it")


def test_ring_near_points():
    ctx = Ctx("elf")
    moved = []
    ctx.input.move = lambda x, y: moved.append((x, y))
    ring = rp.RingProbeFeature(ctx, clock=lambda: 1000.0)
    ring.targeting = types.SimpleNamespace(probe=lambda pts, rect: None)
    ring.on_start()
    rp.CursorProbe.current_hash = staticmethod(lambda: "ground")
    ring.sweep(ctx.rect(), CHAR, "hp_falling")
    first = [ctx.rect().to_screen(CHAR[0] + dx, CHAR[1] + dy) for dx, dy in rp.NEAR_POINTS]
    check(moved[:4] == first, "HP falling: the 4 points next to the character first")


def test_session_order():
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "session.py"), encoding="utf-8").read()
    run = src[src.index("    def _run(self):"):]
    check(run.index("quick_next(rect)") < run.index("self.targeting.acquire(rect, char)")
          and run.index('self.ring.sweep(rect, char, "hp_falling")') < run.index("self.targeting.acquire(rect, char)"),
          "session: preselected target and the HP ring come before acquire")


def test_recorded_numbers():
    import kill_next
    rec = os.path.join(ROOT, "records_game", "m6TSP63T", "r010326")
    if not os.path.isdir(rec):
        print("skip: r010326 not on this machine")
        return
    lags = kill_next.recorded(rec)
    check(len(lags) == 13 and max(lags) > 20, f"r010326 recorded: {len(lags)} deaths, worst {max(lags):.1f} s")


def main():
    test_fast_death()
    test_preselect()
    test_switch_to_adjacent()
    test_ring_near_points()
    test_session_order()
    test_recorded_numbers()
    print("rc12.2 tests OK")


if __name__ == "__main__":
    main()
