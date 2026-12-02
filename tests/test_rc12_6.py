"""rc12.6 (rc12.5 field records: elf mSKCU724/20261130_093335, prince mG1RN30H/20261130_113557).

A. elf / wizard (move_range 0): a hand attack is a short click (rc13.3: one per scan.attack_click_sec, see
   tests/test_rc13_3.py - rc12.6's "one click, then wait" was wrong: 1 click = 1 shot); never a held button (not even with no spell); fight_end "melee" false; the brake reads at
   0.15 s; 2 brakes in 60 s = no hand attack + event walk_on_attack. The record: clicks per fight before each brake.
A2. the anchor: minimap AND ground must agree >= 1.5 steps; a click >= 60 px; <= 2 clicks a try; opposite = stop;
   3 failed tries = the spot here is the anchor; home_dist = the anchor's own odometry.
B. prince 113557: gone / frozen fights left no live monster behind (no box / re-attack at the spot after them);
   the idle gaps are "nothing inside move_range of the leader".
Run: python tests/test_rc12_6.py
"""
import json
import math
import os
import sys
import time
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check, shifted, texture  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import exploration as ex  # noqa: E402
from lineage_auto.vision import minimap  # noqa: E402

RG = os.path.join(ROOT, "records_game")
ELF = os.path.join(RG, "mSKCU724", "20261130_093335_hunt")
PRINCE = os.path.join(RG, "mG1RN30H", "20261130_113557_hunt")


class Ctx(Ctx):  # noqa: F811 - rc13.5 made 0 (one click) the default pace; these tests check the paced mode
    def __init__(self, cls="wizard"):
        super().__init__(cls)
        self.account.scan.attack_click_sec = 0.7


def img(rec, n):
    return cv2.imread(os.path.join(rec, f"f_{n:05d}.jpg"))


def have(*files):
    if all(os.path.exists(f) for f in files):
        return True
    print(f"skip: {[os.path.relpath(f, ROOT) for f in files if not os.path.exists(f)]} not on this machine")
    return False


def events(rec):
    with open(os.path.join(rec, "events.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


class MovingTg(Tg):
    """The monster walks ``speed`` px/s toward the character (as the orcs of 093335 did)."""

    def __init__(self, ctx, point, speed):
        super().__init__(ctx, point)
        self.t0, self.start, self.speed = time.time(), point, speed

    def track_current(self, rect, anchor, char=None):
        d = (time.time() - self.t0) * self.speed
        self.point = (int(self.start[0] - d), self.start[1])
        return super().track_current(rect, anchor, char)


def _fight(point, frames, cap=3.0, tg=None, ctx=None, cls="elf"):
    ctx = ctx or Ctx(cls)
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, cap
    ctx.frames = list(frames)
    tg = tg or Tg(ctx, point)
    tg.ctx = ctx
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    old, cb.RANGED_CAP_BOW_SEC = cb.RANGED_CAP_BOW_SEC, cap  # rc13.6: a bow ignores melee_max_sec
    try:
        cf.engage_ranged(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    finally:
        cb.RANGED_CAP_BOW_SEC = old
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    return ctx, cf, tg, clicks


def test_one_click():
    """A1: short clicks, never a hold; fight_end melee false (elf and wizard). rc13.3 changed the pace on purpose
    (214113: 5.7 clicks a kill at either pace = 1 click is 1 shot): a click every attack_click_sec 0.7 s, a walking
    monster too (was: one click per RECLICK_SEC 1 s on a still box, ONE click on a walker)."""
    tex = texture()
    for cls, point in (("elf", (CHAR[0] + 150, CHAR[1])), ("wizard", (CHAR[0] + 50, CHAR[1]))):
        ctx, cf, _tg, clicks = _fight(point, [tex], cap=3.0, cls=cls)
        end = ctx.recorder.kinds("fight_end")[-1]
        print(f"   {cls} still: {len(clicks)} clicks in 3 s, melee {end['melee']}")
        check(4 <= len(clicks) <= 5 and not [x for x in ctx.input.log if x[0] == "hold"],
              f"{cls}: a box standing still 3 s -> 4-5 short clicks (one per 0.7 s), never a hold")
        check(end["melee"] is False and end["clicks"] == len(clicks), f"{cls}: fight_end melee false")
    ctx = Ctx("elf")
    ctx, cf, _tg, clicks = _fight((CHAR[0] + 250, CHAR[1]), [tex], cap=3.0,
                                  tg=MovingTg(ctx, (CHAR[0] + 250, CHAR[1]), 40), ctx=ctx)
    print(f"   walking box: {len(clicks)} clicks, outcome {cf.last_outcome}")
    check(4 <= len(clicks) <= 5, "a monster walking toward us: still one click per 0.7 s (rc13.3)")


def test_click_is_short():
    """A1: the Interception click is down -> up in <= 50 ms."""
    import inspect
    from lineage_auto.control import backends
    src = inspect.getsource(backends.InterceptionBackend.click)
    delay = float(src.split("delay=")[1].split(")")[0])
    check(delay <= 0.05, f"click down -> up {delay * 1000:.0f} ms <= 50 ms")


def test_no_hold_without_spell():
    """A1: no attack spell and the hand off (walk_on_attack) at 40 px: the fight ends, no hold + drag melee."""
    ctx = Ctx("elf")
    ctx.state["walk_on_attack"] = True
    ctx, cf, _tg, clicks = _fight((CHAR[0] + 40, CHAR[1]), [texture()], ctx=ctx)
    check(cf.last_outcome == "no_spell" and not clicks and not [x for x in ctx.input.log if x[0] == "hold"],
          "the hand off, no spell, 40 px: no_spell, 0 clicks, no hold")


def test_brake_and_walk_on_attack():
    """A3: the real walk of 093335 f_00059 -> f_00060 (2 steps) right after a click = brake (read at 0.15 s);
    the second brake within 60 s = walk_on_attack: no hand attack any more, red UI key."""
    if not have(os.path.join(ELF, "f_00060.jpg")):
        return
    check(cb.BRAKE_SEC == 0.15, "brake read at 0.15 s")
    still, walked = img(ELF, 59), img(ELF, 60)
    point = (CHAR[0] + 40, CHAR[1])  # 093335 t=80.84: brake at 40 px, cursor attack
    ctx = Ctx("elf")
    for n in (1, 2):
        ctx.input.log.clear()
        ctx, cf, tg, clicks = _fight(point, [still, walked], ctx=ctx)
        print(f"   fight {n}: outcome {cf.last_outcome}, clicks {len(clicks)}")
        check(cf.last_outcome == "brake" and len(clicks) == 2, f"fight {n}: one attack click + one on our feet")
    check(ctx.state.get("walk_on_attack") and ctx.recorder.kinds("walk_on_attack"),
          "2 brakes in 60 s -> walk_on_attack (event)")
    ctx.input.log.clear()
    ctx, cf, tg, clicks = _fight(point, [still], ctx=ctx, cap=1.5)
    check(not clicks and not tg.in_hand_reach(point, CHAR), "after walk_on_attack: no hand click at all")
    from lineage_auto.ui import i18n
    for lang in ("ko", "en", "vi"):
        check("warn_walk_on_attack" in i18n.I18N[lang], f"red UI line in {lang}")


def test_report_093335():
    """A4: the rc12.5 record - clicks per fight and click pace before each brake (old code: one per 0.6 s,
    every click a 40 ms down -> up, no hold in engage_ranged)."""
    if not have(os.path.join(ELF, "events.jsonl")):
        return
    ev = events(ELF)
    ends = [e for e in ev if e["kind"] == "fight_end"]
    brakes = [e for e in ends if e["outcome"] == "brake"]
    rows = [(e["t"], e["dist"], e["clicks"], e["seconds"], e["melee"]) for e in brakes]
    for t, d, c, s, m in rows:
        print(f"   t={t:6.1f} brake at {d:3d}px after {c:2d} clicks in {s:4.1f}s ({c / max(s, 0.1):.1f}/s) melee={m}")
    print(f"   {len(brakes)} brakes; clicks/fight all {sum(e['clicks'] for e in ends) / len(ends):.1f}, "
          f"before a brake {sum(r[2] for r in rows) / len(rows):.1f}; held 0 ms (clicks only, 40 ms each)")
    check(len(brakes) == 23 and all(e["melee"] for e in brakes), "093335: 23 brakes, all logged melee=true (old)")
    # the new rules on the same record: the 2nd brake (t=63.7, 21 s after the 1st) already stops the hand
    times = [e["t"] for e in brakes]
    second = next(b for a, b in zip(times, times[1:]) if b - a <= cb.WALK_ON_ATTACK_SEC)
    print(f"   rc12.6: walk_on_attack at t={second} -> {sum(t > second for t in times)} later brakes avoided")
    check(second < 70, "at most 2 brakes, then the hand attack stops")


def _explorer(spot_frame, frames, pos):
    ctx = Ctx("elf")
    ctx.account.scan.move_range = 0
    ctx.frames = list(frames)
    tg = types.SimpleNamespace(odo=types.SimpleNamespace(pos=pos, epoch=0), minimap=None,
                               steps_from_home=lambda: 17.0)  # the dead-reckoned offset 093335 logged
    e = ex.ExplorationFeature(ctx, targeting=tg)
    e._start, e._epoch, e._spot_frame = (0.0, 0.0), 0, spot_frame
    ctx.sleep = lambda t: True
    return ctx, tg, e


def _clicks(ctx):
    return [x for x in ctx.input.log if x[0] == "click"]


def test_anchor_agree():
    """A2: 1.1 steps off (093335 t=175-183, 10 clicks) = no click; minimap 3 steps but the ground still = no click;
    both 2+ steps off = a click >= 60 px, home_dist = the anchor's own steps."""
    tex = texture()
    mm = minimap.STEP_MM
    ctx, tg, e = _explorer(tex, [shifted(tex, 80, 0)], (1.1 * mm, 0.0))
    for _ in range(12):
        e._home_t = None
        e.wander(ctx.rect(), CHAR)
    check(not _clicks(ctx), "1.1 steps off: no anchor click (was 10 clicks SW onto our own sprite)")
    ctx, tg, e = _explorer(tex, [tex], (3 * mm, 0.0))
    for _ in range(4):
        e.wander(ctx.rect(), CHAR)
    check(not _clicks(ctx), "minimap 3 steps off, ground 0: no click (the two must agree)")
    moved = shifted(tex, 80, 0)  # the picture moved 80 px sideways = 2 steps on the ground
    ctx, tg, e = _explorer(tex, [moved], (2 * mm, 0.0))
    e.wander(ctx.rect(), CHAR)
    e.wander(ctx.rect(), CHAR)
    clicks = _clicks(ctx)
    w = ctx.recorder.kinds("wander")
    sx, sy = ctx.rect().to_screen(*CHAR)
    print(f"   clicks {clicks}, wander {w}")
    check(len(clicks) == 1 and math.hypot(clicks[0][1] - sx, clicks[0][2] - sy) >= ex.ANCHOR_MIN_PX - 1,
          "both 2 steps off: one click, >= 60 px")
    check(w and w[0]["home_dist"] == 2.0, "home_dist = the anchor's odometry (not the 17-step offset)")


def test_anchor_tries():
    """A2: stuck 2.6 steps off (093335 t=197-205): <= 2 clicks a try, a pause, 3 failed tries = new anchor;
    N then S = the try stops."""
    tex = texture()
    mm = minimap.STEP_MM
    ctx, tg, e = _explorer(tex, [shifted(tex, 0, 60)], (0.0, -2.6 * mm))
    runs, run, seen = [], 0, 0
    for _ in range(60):
        n = len(_clicks(ctx))
        e._home_t, e._anchor_wait = None, 0.0  # the clock jumps past HOME_CLICK_SEC / ANCHOR_RETRY_SEC
        e.wander(ctx.rect(), CHAR)
        run += len(_clicks(ctx)) > n
        ends = len(ctx.recorder.kinds("anchor_fail")) + len(ctx.recorder.kinds("anchor_reset"))
        if ends > seen:
            runs.append(run)
            seen, run = ends, 0
        if ctx.recorder.kinds("anchor_reset"):
            break
    resets = len(ctx.recorder.kinds("anchor_reset"))
    print(f"   click runs {runs}, fails {len(ctx.recorder.kinds('anchor_fail'))}, reset {resets}")
    check(runs and max(runs) <= ex.ANCHOR_CLICKS, "never more than 2 anchor clicks in a row")
    check(resets == 1 and e._start == tg.odo.pos, "3 failed tries -> the spot here is the anchor")
    ctx.input.log.clear()
    for _ in range(4):
        e._home_t = None
        e.wander(ctx.rect(), CHAR)
    check(not _clicks(ctx), "after the reset: no more clicks")
    # N then S
    ctx, tg, e = _explorer(tex, [shifted(tex, 0, 60)], (0.0, 2.6 * mm))
    e.wander(ctx.rect(), CHAR)
    e.wander(ctx.rect(), CHAR)
    tg.odo.pos = (0.0, -2.6 * mm)
    for _ in range(3):
        e._home_t = None
        e.wander(ctx.rect(), CHAR)
    dirs = [w["dir"] for w in ctx.recorder.kinds("wander")]
    check(len(dirs) == 1 and ctx.recorder.kinds("anchor_fail"), f"N then S: the S click never goes ({dirs})")


def test_prince_113557():
    """B: no gone / frozen fight left a live monster at its spot; idle gaps = nothing within move_range."""
    if not have(os.path.join(PRINCE, "events.jsonl"), os.path.join(PRINCE, "hovers.jsonl")):
        return
    ev = events(PRINCE)
    with open(os.path.join(PRINCE, "hovers.jsonl"), encoding="utf-8") as f:
        hv = [json.loads(line) for line in f]
    ends = [e for e in ev if e["kind"] == "fight_end" and e["outcome"] in ("gone", "frozen")]
    again = [e["t"] for e in ends if any(e["t"] < h["t"] < e["t"] + 2 and h["kind"] == "attack"
                                         and math.hypot(h["point"][0] - e["anchor"][0],
                                                        h["point"][1] - e["anchor"][1]) < 45 for h in hv)]
    print(f"   {len(ends)} gone/frozen fights, attack cursor at the same spot within 2 s after: {again}")
    check(len(ends) == 22 and len(again) <= 3, "gone / frozen: the monster really left (<= 3 of 22 seen again)")
    for gap in (e for e in ev if e["kind"] == "idle_gap" and e["seconds"] >= 10):
        lo = gap["t"] - gap["seconds"]
        skips = [e for e in ev if lo <= e["t"] <= gap["t"] and e["kind"] == "out_of_range_skip"]
        print(f"   idle {gap['seconds']} s at t={gap['t']}: {len(skips)} out_of_range_skip")
        check(all("move_range" in e["limit"] for e in skips), f"idle t={gap['t']}: only monsters outside move_range")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print(f"-- {name}")
            fn()
    print("ALL OK")
