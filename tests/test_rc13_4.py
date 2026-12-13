"""rc13.4 (elf m6TSP63T/20261202_005257, rc13.3, 71 s): 6 of 11 fights ended no_damage_lock at 8.0-8.3 s / 8 clicks,
2 chat kills; the orc dropped at t=9.9 (852,441) died at t=27-31 after 4 more clicks = the arrows hit.

1. no_damage_lock only for spell fights (a hand attack: never).
2. an elf keeps a live lock in reach: leaves on a kill / corpse, the box gone GONE_DETECTS detections + no sword on
   a re-hover, out of reach, HP < lock_keep_hp with a monster <= MELEE_DIST, or RANGED_CAP_BOW_SEC 25 s.
3. NO_SWORD_LOCK_N 6 hovers in a row without the sword = no_sword_lock, spot banned NO_SWORD_BAN_SEC 5 s.
4. event lock_move {px} each time the lock moved > LOCK_MOVE_PX.
5. summary kills_per_min / fights_per_kill / lock_leave. Wizard / prince unchanged except 1.
Run: python tests/test_rc13_4.py
"""
import json
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check, texture  # noqa: E402
from test_rc12_6 import MovingTg  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402

REC = os.path.join(ROOT, "records_game", "m6TSP63T", "20261202_005257_hunt")


class KillTg(Tg):
    """The orc dies after ``n`` shots (None = never; rc13.7: one shot per SHOT_SEC while the button is held, the
    rc13.3 click pace); after ``gone_after`` s the box leaves the detection."""

    SHOT_SEC = 0.7

    def __init__(self, ctx, point, n=None, gone_after=None, rehover=None):
        super().__init__(ctx, point)
        self.n, self.gone_after, self.rehover, self.t0 = n, gone_after, rehover, cb.time.time()
        self.last_dies, self.hold_t = [], None

    def pop_kills(self):
        if self.hold_t is None and any(x[0] == "hold" for x in self.ctx.input.log):
            self.hold_t = cb.time.time()
        shots = 0 if self.hold_t is None else 1 + (cb.time.time() - self.hold_t) / self.SHOT_SEC
        return [(cb.time.time(), "orc")] if self.n is not None and shots >= self.n else []

    def track_current(self, rect, anchor, char=None, **_k):
        if self.gone_after is not None and cb.time.time() - self.t0 >= self.gone_after:
            return None
        return super().track_current(rect, anchor, char)

    def detect_period(self):
        return 0.5

    def rehover_last(self, rect):
        return self.rehover


class NearTg(Tg):
    """A second monster ``near`` us while the lock is far."""

    def __init__(self, ctx, point, near):
        super().__init__(ctx, point)
        self.near = near

    def closer_than(self, *a, **k):
        return self.near

    def track_current(self, rect, anchor, char=None, **_k):
        self.last_monsters = [self.near, self.point]  # rc13.9: switch_rule reads the newest boxes
        return super().track_current(rect, anchor, char)

    def probe(self, points, rect):
        return object()  # rc13.9: the other box hovers as a monster


def fight(point, cls="elf", cap=30.0, tg=None, cursor="sword", frames=None, hp=None, drop=None):
    ctx = Ctx(cls)
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, cap
    ctx.frames = frames or [texture()]
    if hp is not None:
        ctx.state["hp"] = hp
    tg = tg(ctx) if tg else Tg(ctx, point)
    tg.ctx = ctx
    cf = cb.CombatFeature(ctx, targeting=tg)
    if drop is not None:  # rc13.9: HP % lost in the last 2 s (switch_rule "hit")
        cf.health = types.SimpleNamespace(hp_drop=lambda: drop, hp_falling=lambda: drop > 0,
                                          check_death=lambda r: False, last_hp=hp)
    cb.CursorProbe.current_hash = staticmethod(cursor if callable(cursor) else lambda: cursor)
    old, cb.RANGED_CAP_BOW_SEC = cb.RANGED_CAP_BOW_SEC, cap  # rc13.6: a bow ignores melee_max_sec
    try:
        cf.engage_ranged(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    finally:
        cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
        cb.RANGED_CAP_BOW_SEC = old
    end = ctx.recorder.kinds("fight_end")[-1]
    return ctx, cf, tg, end


def test_constants():
    check(cb.RANGED_CAP_BOW_SEC == 25.0 and cb.NO_SWORD_LOCK_N == 6 and cb.NO_SWORD_BAN_SEC == 5.0
          and cb.LOCK_MOVE_PX == 40 and cb.RANGED_CAP_SEC == 12.0 and cb.HAND_NO_SWORD == 3,
          "bow cap 25 s, 6 hovers / ban 5 s, lock_move 40 px; wizard keeps 12 s / 3 hovers")


def test_hand_no_damage_lock():
    """1: a hand fight longer than LOCK_NO_DAMAGE_SEC (shortened to 1 s) never ends no_damage_lock."""
    old = cb.LOCK_NO_DAMAGE_SEC
    cb.LOCK_NO_DAMAGE_SEC = 1.0
    try:
        for cls, point in (("elf", (CHAR[0] + 150, CHAR[1])), ("wizard", (CHAR[0] + 50, CHAR[1]))):
            ctx, cf, tg, end = fight(point, cls, cap=2.5)
            print(f"   {cls}: {end['outcome']} after {end['seconds']} s, {end['clicks']} clicks")
            check(end["outcome"] == "cap" and end["clicks"] == 1, f"{cls} hand attack (one hold): no no_damage_lock")
        # a spell-only fight (wizard, lock out of hand reach, nothing castable) still drops at the limit
        ctx = Ctx("wizard")
        ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, 5.0
        ctx.frames = [texture()]
        point = (CHAR[0] + 300, CHAR[1])
        tg = Tg(ctx, point)
        cf = cb.CombatFeature(ctx, targeting=tg)
        cf.active_skills = lambda: ["F5"]
        cf._pick_skill = lambda *a, **k: (None, None)
        cf.engage_ranged(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
        end = ctx.recorder.kinds("fight_end")[-1]
        check(end["outcome"] == "no_damage_lock" and tg.blocked, f"spell fight: no_damage_lock ({end['outcome']})")
    finally:
        cb.LOCK_NO_DAMAGE_SEC = old


def test_no_sword_lock():
    """3: elf - 6 hovers without the sword = no_sword_lock, banned 5 s, no click; wizard: 3 hovers = lost."""
    ctx, cf, tg, end = fight((CHAR[0] + 150, CHAR[1]), cap=6.0, cursor="ground")
    print(f"   elf: {end['outcome']} {end['detail']}, blocked {tg.blocked}")
    check(end["outcome"] == "no_sword_lock" and cf._skipped["no_sword"] == 6 and tg.blocked and not end["clicks"],
          "elf: no_sword_lock after 6 hovers, spot banned")
    ctx, cf, tg, end = fight((CHAR[0] + 50, CHAR[1]), "wizard", cap=6.0, cursor="ground")
    check(end["outcome"] == "lost" and cf._skipped["no_sword"] == 3, "wizard unchanged: lost after 3 hovers")


def test_gone():
    """2: the box gone keeps the lock while a re-hover shows the sword; gone + no sword after 3 detections ends."""
    p = (CHAR[0] + 150, CHAR[1])
    t0 = cb.time.time()  # rc13.7: held, the cursor at the mouse is the ground once it died
    ctx, cf, tg, end = fight(p, cap=5.0, tg=lambda c: KillTg(c, p, gone_after=0.5, rehover=None),
                             cursor=lambda: "sword" if cb.time.time() - t0 < 0.5 else "ground")
    print(f"   gone, no sword: {end['outcome']} after {end['seconds']} s")
    check(end["outcome"] == "vanished" and end["seconds"] < 1.5, "rc13.7: hover_probe ground x2 ends it < 1 s after")
    ctx, cf, tg, end = fight(p, cap=3.0, tg=lambda c: KillTg(c, p, gone_after=0.5, rehover=object()))
    check(end["outcome"] == "cap", "gone from the detection but the sword is still there: keep shooting")


def test_hurt_keep():
    """2, rc13.9: HP -10 % in 2 s + the other one within combat.HIT_PX (80) = switch; farther = keep."""
    p, near = (CHAR[0] + 200, CHAR[1]), (CHAR[0] + 30, CHAR[1])
    if True:
        ctx, cf, _tg, end = fight(p, cap=1.5, tg=lambda c: NearTg(c, p, near), hp=90, drop=12)
        check(end["outcome"] == "switch", "hit (-12 %), the other at 30 px (<= 80): switch")
        p110 = (CHAR[0] + 110, CHAR[1])  # rc13.11.8 B2: a lock past 120 px is left for a box within 120 (near_threat)
        ctx, cf, _tg, end = fight(p110, cap=1.5, tg=lambda c: NearTg(c, p110, near), hp=90, drop=5)
        check(end["outcome"] == "cap", "-5 % is no hit: the lock (110 px, near itself) is killed first")
        mid = (CHAR[0] + 150, CHAR[1])
        ctx, cf, _tg, end = fight(p, cap=1.5, tg=lambda c: NearTg(c, p, mid), hp=20, drop=30)
        check(end["outcome"] == "cap", "hit, the other at 150 px (> 80): the lock is killed first")
        w = (CHAR[0] + 150, CHAR[1])

        def wiz(c):
            c.account.scan.attack_range = 10  # hand reach for a 150 px lock (else no_spell)
            c.account.scan.attack_range_px = 200  # rc13.8: the reach is measured px, not steps x 20
            return NearTg(c, w, near)
        ctx, cf, _tg, end = fight(w, "wizard", cap=1.5, tg=wiz, hp=90, drop=12)
        check(end["outcome"] == "switch", f"wizard: the same hit rule ({end['outcome']})")


def test_lock_move():
    """4: a walking orc (40 px/s) -> one lock_move per > 40 px."""
    p = (CHAR[0] + 250, CHAR[1])
    ctx, cf, tg, end = fight(p, cap=3.0, tg=lambda c: MovingTg(c, p, 40))
    moves = ctx.recorder.kinds("lock_move")
    print(f"   lock_move: {[m['px'] for m in moves]}")
    check(2 <= len(moves) <= 3 and all(m["px"] > 40 for m in moves), "2-3 lock_move events in 3 s at 40 px/s")


def test_replay_005257():
    """The fight of t=2-10 (852,441): 8 clicks then no_damage_lock; it died 4 clicks later at t=27-31.
    rc13.4 keeps the lock: chat kill at click 12, no no_damage_lock."""
    path = os.path.join(REC, "events.jsonl")
    if not os.path.exists(path):
        print("skip: 005257 not on this machine")
        return
    ev = [json.loads(line) for line in open(path, encoding="utf-8")]
    ends = [e for e in ev if e["kind"] == "fight_end"]
    ndl = [e for e in ends if e["outcome"] == "no_damage_lock"]
    first = ends[0]
    later = [e for e in ends if e["outcome"] == "chat_kill" and e["anchor"] == first["anchor"]]
    print(f"   recorded: {len(ends)} fights, {len(ndl)} no_damage_lock, first {first['anchor']} "
          f"{first['clicks']} clicks, killed later with {later[0]['clicks'] if later else '?'} clicks")
    check(len(ndl) == 6 and first["outcome"] == "no_damage_lock" and later, "recorded rc13.3 behaviour")
    frame = cv2.imread(os.path.join(REC, "f_00001.jpg"))
    lock = tuple(first["anchor"])
    need = first["clicks"] + later[0]["clicks"]
    ctx, cf, tg, end = fight(lock, cap=30.0, frames=[frame], tg=lambda c: KillTg(c, lock, n=need))
    print(f"   rc13.4: {end['outcome']} after {end['seconds']} s, {end['clicks']} clicks")
    check(end["outcome"] == "chat_kill" and end["clicks"] == 1 and end["seconds"] > cb.LOCK_NO_DAMAGE_SEC,
          f"the lock is held past 8 s until the chat kill ({need} shots = one hold, rc13.7)")
    check(len(ctx.recorder.kinds("fight_end")) == 1, "one fight, no no_damage_lock")


def test_summary():
    from lineage_auto.runtime.recorder import Recorder
    rec = Recorder.__new__(Recorder)
    rec._fights, rec.counts, rec._timings = {}, {}, {}
    rec.mode, rec.frames, rec.clock, rec.started = "hunt", 0, lambda: 120.0, 0.0
    rec.fight("chat_kill", 4.0, True)
    rec.fight("no_sword_lock", 2.0, False)
    rec.fight("lost", 2.0, False)
    rec.fight("lost", 2.0, False)
    s = rec.summary()
    check(s["kills_per_min"] == 0.5 and s["fights_per_kill"] == 4.0
          and s["lock_leave"] == {"no_sword_lock": 1, "lost": 2}, "summary kills_per_min / fights_per_kill / lock_leave")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("ALL OK")
