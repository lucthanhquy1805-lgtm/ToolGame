"""rc13.11.2: a bow prince hit by a lizard the detector never boxed (mG1RN30H/20261205_033835 t 139-195: 26 rings,
3 ring_hit, 0 clicks) - the ring read IS the attack, a ring target that stepped away is looked for around its spot;
the weapon box decides the rules (bow = archer, sword = melee) for prince / knight; failed buffs retried per member
and on the old Buff tab.
Run: python tests/test_rc13_11_2.py   (e2e: python tests/test_combat_e2e.py k)
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg  # noqa: E402
from lineage_auto.config.models import BuffSkillSetting, SupportSpell  # noqa: E402
from lineage_auto.features import buff as bf, combat as cb, mana, ring_probe as rp, weapon  # noqa: E402
from lineage_auto.ui.i18n import I18N as STRINGS  # noqa: E402

SWORD, BOW = "c0e0783028000000", "c0c0201818000000"


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


class Reads:
    """CursorProbe.current_hash double: the attack cursor only on ``spots`` (screen points), counts the reads."""

    def __init__(self, ctx, spots):
        self.ctx, self.spots, self.n = ctx, spots, 0

    def __call__(self):
        self.n += 1
        at = getattr(self.ctx.input, "at", None)
        return "sword" if at in self.spots else "ground"


def _patch(reads):
    old = (rp.CursorProbe.current_hash, cb.CursorProbe.current_hash)
    rp.CursorProbe.current_hash = staticmethod(reads)
    cb.CursorProbe.current_hash = staticmethod(reads)
    return old


def _unpatch(old):
    rp.CursorProbe.current_hash, cb.CursorProbe.current_hash = (staticmethod(old[0]), staticmethod(old[1]))


def test_ring_now():
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    ctx.account.scan.hover_settle = 0.0  # SWEEP_MAX_SEC would stop a real-time sweep before the 70 px circle
    ring = rp.RingProbeFeature(ctx, clock=lambda: 1000.0)
    probed = []
    ring.targeting = type("P", (), {"probe": lambda self, pts, rect: probed.append(pts)})()
    spot = (CHAR[0], CHAR[1] + 70)  # 033835: dist 70-71, under the character
    reads = Reads(ctx, {ctx.rect().to_screen(*spot)})
    old = _patch(reads)
    try:
        target = ring.sweep(ctx.rect(), CHAR, "hp_falling", urgent=True)
        check(target is not None and target.local == spot and not probed, "ring_hit 70 px while hit: no probe")
        check(ctx.state.get("ring_now", (None,))[0] == spot, "the read is handed to combat (state ring_now)")
        cf = cb.CombatFeature(ctx, targeting=Tg(ctx, spot))
        pre = cf._ring_pre(target, True)
        n = reads.n
        ok = cf._drag_to_chat(*target.screen, why="ring_now", cursor=pre)
        check(ok and reads.n == n and any(e[0] == "hold" for e in ctx.input.log),
              "dragged at once on that read - no cursor read / hover again first")
        check(ring.ready(urgent=False) is False and rp.COOLDOWN_HURT == 0.7, "hit + no box: 0.7 s between rings (rc13.11.9)")
        ring._last = 1000.0 - 1.0
        check(ring.ready(urgent=True), "urgent ring ready after 1 s")
        ring.after_fight(spot, "ring_gone")
        check(not ring._banned and not ring._duds, "a spot next to us while hit is never banned")
    finally:
        _unpatch(old)


def test_feet_points_first():
    ctx = Ctx("prince")
    ctx.account.scan.hover_settle = 0.0
    ring = rp.RingProbeFeature(ctx, clock=lambda: 1000.0)
    ring.targeting = type("P", (), {"probe": lambda self, pts, rect: None})()
    order = []
    ctx.input.move = lambda x, y: (order.append((x - CHAR[0], y - CHAR[1])), setattr(ctx.input, "at", (x, y)))
    old = _patch(lambda: "ground")
    try:
        ring.sweep(ctx.rect(), CHAR, "hp_falling", urgent=True)
    finally:
        _unpatch(old)
    n = len(rp.NEAR_POINTS)
    check(order[:n] == list(rp.NEAR_POINTS) and order[n:n + len(rp.FEET_POINTS)] == list(rp.FEET_POINTS),
          "NEAR_POINTS, then the points along our feet / lower sprite")
    check(any(abs(dx) == 35 and dy == 0 for dx, dy in order), "then the 35 px circle")


def test_ring_follow():
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    ctx.account.scan.hover_settle = 0.0
    anchor = (CHAR[0] + 40, CHAR[1] + 60)
    moved = (anchor[0] + 30, anchor[1])  # one RING_FOLLOW_RADII point to the east
    reads = Reads(ctx, {ctx.rect().to_screen(*moved)})
    old = _patch(reads)
    try:
        cf = cb.CombatFeature(ctx, targeting=Tg(ctx, anchor))
        cf._follows = 0
        cf._dist = 80
        got = cf._ring_chase(ctx.rect(), anchor)
        ev = [e for e in ctx.recorder.events if e["kind"] == "ring_follow"]
        check(got == moved, f"the lizard stepped 30 px east: found there ({got})")
        check(any(e[0] == "hold" and e[1:] == ctx.rect().to_screen(*moved) for e in ctx.input.log),
              "and dragged there at once")
        check(ev and ev[-1]["to"] == list(moved), "event ring_follow {from, to, dist}")
        cf._follows = cb.RING_FOLLOW_MAX
        check(cf._ring_chase(ctx.rect(), anchor) is None, f"at most {cb.RING_FOLLOW_MAX} follows a fight")
    finally:
        _unpatch(old)


def test_weapon_rules():
    from lineage_auto.features.targeting import TargetingFeature
    out = {}
    for w in ("bow", "sword"):
        ctx = Ctx("prince")
        ctx.account.weapon = w
        ctx.account.scan.move_range = 0
        ctx.account.scan.attack_range_px = 346
        ctx.character = ctx.account.character
        tg = TargetingFeature(ctx)
        tg.char = CHAR
        out[w] = (tg.in_place(), tg.tank(), tg._limit_name(), tg.bow(), tg.reach_melee())
    print(f"   {out}")
    check(out["bow"][:2] == (True, False) and out["bow"][2] == "hand_reach" and out["bow"][3] is True
          and not out["bow"][4], "prince + bow: in_place, hand_reach, the bow's reach, no reach melee")
    check(out["sword"][:2] == (False, True) and out["sword"][2].startswith("guard ")
          and out["sword"][2].endswith("steps around the group"), "prince + sword: tank, guard N steps around the group")


def test_weapon_mismatch():
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    for _ in range(5):
        weapon.note(ctx, SWORD)
    check(ctx.state.get("weapon_mismatch") == "sword", "prince + bow box, 5 sword cursors: weapon_mismatch")
    ctx2 = Ctx("knight")
    ctx2.account.weapon = "sword"
    for _ in range(5):
        weapon.note(ctx2, BOW)
    check(ctx2.state.get("weapon_mismatch") == "bow", "knight + sword box, 5 arrows: the other way too")
    vi = STRINGS["vi"]["warn_weapon_mismatch"].format(weapon=STRINGS["vi"]["weapon_sword"])
    check("Nhân vật đang cầm" in vi and "đổi ô Vũ khí sang" in vi, f"UI line: {vi}")
    for lang in STRINGS:
        check("warn_measure_hand" in STRINGS[lang], f"{lang}: measure-by-hand reminder")


def _support(dead=True):
    from test_support import Party, setup
    party = Party([100, 100, 100], stuck=dead)  # rc13.11.5: the picker comes, nothing lands (a dead key = input)
    spell = SupportSpell.from_dict({"icon": "winged_sword", "page": "F2", "key": "F6", "target": "party",
                                    "repeat_sec": 300, "enabled": True})
    feat, ctx, clock, events, rect = setup(party, spells=[spell])
    ctx.read_hud = lambda r: {"mp": (200, 300)}  # the key does nothing: MP never drops
    ctx.account.spell_mp = {"F2:F6": 30}  # known cost: after a fail it waits for 32 MP, not MP + 1
    ctx.rect = lambda: None
    return feat, ctx, clock, events, rect


def test_party_retry_every_member():
    feat, ctx, clock, events, rect = _support()
    feat.tick(rect)
    clock.now += 1
    feat.tick(rect)
    who = [e["target"] for e in events if e["kind"] == "support_cast"]
    check(len(who) == 2, f"rows 2 and 3 buffed, no proof ({who})")
    mana.settle(ctx, now=time.time() + 5)
    clock.now += 1
    feat.tick(rect)
    retries = [e for e in events if e["kind"] == "buff_retry"]
    check(len(retries) == 2, f"both failed presses retried, not only the last ({len(retries)})")
    clock.now += 5  # rc13.11.3: MP 200 paid for 30 + 2 = no_effect; rc13.11.5: a round member again after 5 s
    for _ in range(3):
        feat.tick(rect)
        clock.now += 1
    who = [e["target"] for e in events if e["kind"] == "support_cast"]
    check(len(who) == 4 and set(who[2:]) == set(who[:2]), f"both members pressed again ~5 s later (no_effect, OWED_BACKOFF) ({who})")


def test_old_buff_retry():
    class Clock:
        now = 100.0

        def __call__(self):
            return self.now
    clock = Clock()
    ctx = Ctx("prince")
    ctx.read_hud = lambda r: {"mp": (115, 200)}
    ctx.account.buff_skills["F9"] = BuffSkillSetting(enabled=True, skill_id="397", duration_sec=600)
    feat = bf.BuffFeature(ctx, clock=clock, icon_present=lambda sid: False, cast_wait=0, cast_gap=0,
                          sleep=lambda s: None)
    feat.tick(None)
    check(feat.remaining("F9") > 500, "033835: F1-F9 pressed, booked 600 s")
    mana.settle(ctx, now=time.time() + 5)
    clock.now += 1
    feat.tick(None)
    left = feat.remaining("F9")
    check(0 < left <= bf.RETRY_SEC + 0.5, f"MP did not drop, no icon: due again in {left:.0f} s, not 600")


TESTS = [test_ring_now, test_feet_points_first, test_ring_follow, test_weapon_rules, test_weapon_mismatch,
         test_party_retry_every_member, test_old_buff_retry]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.11.2 tests OK")
