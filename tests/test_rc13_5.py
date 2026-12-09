"""rc13.5: no standing around, at least as many kills as before, nearest first, stay by the wizard, buffs on time.

1. weapon: the sword / the arrow attack cursor, weapon_mismatch after 5 attack hovers that do not fit (034542:
   arrow 72/72 with class knight range 1); the class icon on our party row (034542: crown = prince) -> wrong_class
2. one click until it dies (rc13.7: one hold + drag until it dies, tests/test_rc13_7.py)
   went by without a sign of fighting; a ranged pace 0 = the same; the cursor is read before every click
3. every hand class keeps its lock (prince / knight / elf), not the wizard; melee cap 20 s, no_sword_lock
4. nearest the character first: nothing past NEAR_FIRST_PX ahead of a box within it
5. guard zone = scan.guard_px screen px around the leader + anything within 150 px of us; idle_reason; leader_return
6. buffs: seconds, repeat_sec, a hunt start casts everything, 2 due together = CAST_GAP_SEC apart, in a fight at
   most one press; support wizard: self buff = key only, timer from the key press (190245), every per spell / member
7. pull_mode off with a leader for an old config; summary metrics (fight_time_pct, gaps ...)
Run: python tests/test_rc13_5.py
"""
import json
import os
import sys
import types

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check, texture  # noqa: E402
from lineage_auto import BUILD  # noqa: E402
from lineage_auto.config.models import AccountSettings, BuffSkillSetting, ScanSettings  # noqa: E402
from lineage_auto.features import buff as bf, combat as cb, support as sp, targeting as tgm, weapon  # noqa: E402
from lineage_auto.features.targeting import NEAR_FIRST_PX, TargetingFeature  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402

REC_034542 = os.path.join(ROOT, "records_game", "new", "20261202_034542_hunt")
SWORD, BOW = "c0e0783028000000", "c0c0201818000000"


class Cursors:
    """Attack = the sword AND the arrow (real hashes), "ground" / "corpse" else."""

    def is_attack(self, h):
        return h in (SWORD, BOW, "sword")

    def is_corpse(self, h):
        return h == "corpse"

    def classify(self, h):
        return "attack" if self.is_attack(h) else "ground"


# ---------------------------------------------------------------- 1. weapon / class
def test_weapon():
    ctx = Ctx("knight")
    check(weapon.weapon_of(ctx.account, SWORD) == "sword" and weapon.weapon_of(ctx.account, BOW) == "bow"
          and weapon.weapon_of(ctx.account, "ffffffffffffffff") is None, "sword / bow told apart")
    for _ in range(4):
        weapon.note(ctx, BOW)
    check(not ctx.state.get("weapon_mismatch"), "4 arrows: not yet")
    weapon.note(ctx, BOW)
    check(ctx.state["weapon_mismatch"] == "bow" and ctx.recorder.kinds("weapon_mismatch"), "5th arrow: mismatch")
    elf = Ctx("elf")
    for h in (SWORD,) * 4 + (BOW,) + (SWORD,) * 4:
        weapon.note(elf, h)
    check(not elf.state.get("weapon_mismatch"), "elf: a bow read in between resets the count")
    reach = Ctx("prince")
    reach.account.scan.attack_range = 15
    for _ in range(6):
        weapon.note(reach, BOW)
    check(not reach.state.get("weapon_mismatch"), "prince with reach 15: the arrow fits")


def test_034542():
    path = os.path.join(REC_034542, "hovers.jsonl")
    if not os.path.exists(path):
        print("skip: 034542 not on this machine")
        return
    hovers = [json.loads(line) for line in open(path, encoding="utf-8")]
    meta = json.load(open(os.path.join(REC_034542, "meta.json"), encoding="utf-8"))
    ctx = Ctx(meta["class"])  # knight, attack range 1
    arms = [weapon.note(ctx, h["hash"]) for h in hovers if h["kind"] == "attack"]
    print(f"   034542 attack hovers: {arms.count('bow')} arrow / {arms.count('sword')} sword")
    check(ctx.state.get("weapon_mismatch") == "bow" and ctx.recorder.kinds("weapon_mismatch"),
          "034542 (knight, range 1, arrow cursor): weapon_mismatch")
    seen = {party_bars.own_class(cv2.imread(os.path.join(REC_034542, f"f_{i:05d}.jpg"))) for i in (1, 10, 50, 100)}
    check(seen == {"prince"} and meta["class"] == "knight", f"034542: party icon {seen} != class knight")
    from lineage_auto.runtime.session import AccountSession
    events, logs = [], []
    fake = types.SimpleNamespace(
        account=AccountSettings(character_class="knight"), _class_t=-1e9,
        ctx=types.SimpleNamespace(state={}, log=logs.append,
                                  grabber=types.SimpleNamespace(
                                      grab_bgr=lambda r: cv2.imread(os.path.join(REC_034542, "f_00010.jpg"))),
                                  recorder=types.SimpleNamespace(event=lambda k, **d: events.append((k, d)))))
    AccountSession._class_check(fake, None)
    check(fake.ctx.state.get("class_suspect") == "prince" and events[0][0] == "wrong_class",
          "session: wrong class -> state class_suspect + event wrong_class")


# ---------------------------------------------------------------- 2/3. one click, keep
class MeleeTg(Tg):
    """A melee target next to us; ``path(t)`` = where its box is t s into the fight; ``alive`` = its body moves."""

    def __init__(self, ctx, point, path=None, alive=False):
        super().__init__(ctx, point)
        self.path, self.alive, self.t0 = path, alive, cb.time.time()
        self._rng = np.random.default_rng(0)

    def in_place(self):
        return False

    def ranged(self):
        return False

    def track_current(self, rect, anchor, char=None, **_k):
        if self.path:
            self.point = self.path(cb.time.time() - self.t0)
        x, y = self.point
        sx, sy = rect.to_screen(x, y)
        return types.SimpleNamespace(local=self.point, local_x=x, local_y=y, screen=(sx, sy))

    def crop_gray_at(self, rect, local_xy, half=40):
        return self._rng.integers(0, 255, (80, 80), dtype=np.uint8) if self.alive else np.zeros((80, 80), np.uint8)

    def lock_keep(self):
        return self.ctx.account.lock_keep_on()


def melee(point, cls="prince", cap=3.0, cursor=SWORD, **tg_kw):
    ctx = Ctx(cls)
    ctx.cursors = Cursors()
    ctx.account.scan.melee_max_sec = cap
    tg = MeleeTg(ctx, point, **tg_kw)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: cursor)
    cf.engage(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR,
              force_melee=True)
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    return ctx, cf, clicks, ctx.recorder.kinds("fight_end")[-1]


def test_one_click_melee():
    """rc13.7: melee = ONE hold + drag that stays down (body moving, still, or the box moving 20 px)."""
    p = (CHAR[0] + 40, CHAR[1])
    for kw in ({"alive": True}, {"alive": False, "cap": 4.0},
               {"alive": True, "path": lambda t: (p[0] + (20 if t > 1.0 else 0), p[1])}):
        ctx, cf, clicks, end = melee(p, **kw)
        holds = [x for x in ctx.input.log if x[0] == "hold"]
        kinds = [x[0] for x in ctx.input.log if x[0] in ("hold", "release")]
        check(len(holds) == 1 and not clicks and end["clicks"] == 1 and kinds[kinds.index("hold") + 1:][:1] == ["release"]
              and "hold" not in kinds[kinds.index("hold") + 1:],
              f"melee {sorted(kw)}: one hold, no click, let go only at the end ({len(holds)} holds, {len(clicks)} clicks)")
    cb.CursorProbe.current_hash = staticmethod(lambda: "ground")
    ctx = Ctx("prince")
    ctx.cursors, ctx.account.scan.melee_max_sec = Cursors(), 1.0
    cf = cb.CombatFeature(ctx, targeting=MeleeTg(ctx, p))
    cf.engage(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR, force_melee=True)
    check(not [x for x in ctx.input.log if x[0] in ("click", "hold")], "no attack cursor = no hold, no click")


def test_one_click_ranged():
    p = (CHAR[0] + 150, CHAR[1])
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, 3.0
    ctx.frames = [texture()]
    tg = Tg(ctx, p)
    cf = cb.CombatFeature(ctx, targeting=tg)
    brakes = []
    cf._brake = lambda *a: brakes.append(1)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    old, cb.RANGED_CAP_BOW_SEC = cb.RANGED_CAP_BOW_SEC, 4.0  # rc13.6: a bow ignores melee_max_sec
    try:
        cf.engage_ranged(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR)
    finally:
        cb.RANGED_CAP_BOW_SEC = old
    holds = [x for x in ctx.input.log if x[0] == "hold"]
    end = ctx.recorder.kinds("fight_end")[-1]
    print(f"   elf: {len(holds)} holds in 4 s ({end['skipped']}), {len(brakes)} brake checks")
    check(len(holds) == 1 and not [x for x in ctx.input.log if x[0] == "click"],
          "elf, a still box with no sign: one hold for 4 s (rc13.6: click + idle re-click)")
    check(len(brakes) == 1, "move_range 0: the hold is followed by the brake check")


def test_keep_lock():
    for cls, want in (("prince", True), ("knight", True), ("elf", True), ("wizard", False)):
        check(AccountSettings(character_class=cls).lock_keep_on() is want, f"lock keep default {cls}: {want}")
    p = (CHAR[0] + 40, CHAR[1])
    old = cb.CombatFeature._hurt
    cb.CombatFeature._hurt = lambda self: True
    try:
        ctx, cf, clicks, end = melee(p, cap=1.5, alive=True)
        check(end["outcome"] == "cap", "prince hurt, HP fine: stays on its lock")
    finally:
        cb.CombatFeature._hurt = old
    ctx = Ctx("prince")
    ctx.cursors = Cursors()
    cb.CursorProbe.current_hash = staticmethod(lambda: SWORD)
    tg = MeleeTg(ctx, p, alive=True)
    cf = cb.CombatFeature(ctx, targeting=tg)
    t0 = cb.time.time()
    old_cap = cb.MELEE_CAP_KEEP_SEC
    cb.MELEE_CAP_KEEP_SEC = 2.0  # 20 s in the product; 2 here
    try:
        cf.engage(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR,
                  force_melee=True)
    finally:
        cb.MELEE_CAP_KEEP_SEC = old_cap
    check(old_cap == 20.0 and 1.9 <= cb.time.time() - t0 < 3.5, "melee keep cap MELEE_CAP_KEEP_SEC (20 s)")
    old_ns = cb.NO_SWORD_KEEP_SEC
    cb.NO_SWORD_KEEP_SEC = 0.5
    try:
        ctx, cf, clicks, end = melee(p, cap=3.0, cursor="ground", alive=True)
    finally:
        cb.NO_SWORD_KEEP_SEC = old_ns
        cb.CursorProbe.current_hash = staticmethod(lambda: SWORD)
    check(end["outcome"] == "no_sword_lock", f"no attack cursor on the lock = no_sword_lock ({end['outcome']})")


# ---------------------------------------------------------------- 4/5. order, guard zone
def _targeting(cls, hits, move_range=8):
    ctx = Ctx(cls)
    ctx.recorder = None
    ctx.account.scan.move_range = move_range
    ctx.account.scan.max_probe_points = 2
    tg = TargetingFeature(ctx)
    tg._detect = lambda rect, char, r, wait=0.0: (None, list(hits), [], [], 0.0)
    return ctx, tg


def test_nearest_first():
    hits = [(CHAR[0] + 260, CHAR[1]), (CHAR[0] + 120, CHAR[1] + 20)]
    ctx, tg = _targeting("elf", hits, move_range=0)
    tg.minimap = types.SimpleNamespace(clear_to=lambda c, p: p[0] > CHAR[0] + 200)  # the near one "behind a fence"
    pts, _r = tg.candidates(ctx.rect(), CHAR)
    check(pts[0] == hits[1], f"a box within {NEAR_FIRST_PX} px comes before a farther one, minimap or not ({pts})")
    ctx, tg = _targeting("prince", [(CHAR[0] + 140, CHAR[1]), (CHAR[0] + 30, CHAR[1])])
    tg.leader.active = lambda: True
    tg.from_home = lambda p, c=None: abs(p[0] - (CHAR[0] + 150))  # the leader stands 150 px right of us
    pts, _r = tg.candidates(ctx.rect(), CHAR)
    check(pts[0] == (CHAR[0] + 30, CHAR[1]), "the guard order is the character's, not the leader's")


def test_guard_zone():
    ctx, tg = _targeting("prince", [])
    lead = (CHAR[0] + 100, CHAR[1])
    tg.leader.active = lambda: True
    tg.from_home = lambda p, c=None: ((p[0] - lead[0]) ** 2 + (p[1] - lead[1]) ** 2) ** 0.5
    # rc13.11.23: standing by the leader a sword hits only its hand reach - never a step to a box in the zone
    check(tg.out_of_range((lead[0] + 250, lead[1]), CHAR) and tg.out_of_range((CHAR[0] - 140, CHAR[1]), CHAR)
          and not tg.out_of_range((CHAR[0] - 40, CHAR[1]), CHAR), "standing: only the hand reach (40 px in, 140 / 350 px out)")
    check(tg._limit_name() == "hand_reach (standing by the leader)", tg._limit_name())
    tg.leader.mode = "follow"  # the rc13.5 zone rules (still what a guard uses when it is not standing by a leader)
    check(tg.guard_zone() and tg.guard_px() == 300, "a melee guard with the crown: zone 300 px around the leader")
    check(not tg.out_of_range((lead[0] + 250, lead[1])), "250 px from the leader (350 from us): in the zone")
    check(not tg.out_of_range((CHAR[0] - 140, CHAR[1])), "140 px from us, 240 from the leader: fought")
    check(tg.out_of_range((CHAR[0] - 250, CHAR[1] + 200)), "far from both: dropped")
    check(tg._limit_name() == "guard 300px around leader", tg._limit_name())
    ctx.state["leader_lost"] = True
    check(not tg.guard_zone(), "crown lost: no zone (move_range around us)")
    # 034542: every wait had boxes 144-190 px off, all dropped by "move_range 8 from leader" (160 px)
    ctx, tg = _targeting("knight", [])
    tg.leader.active = lambda: True
    tg.leader.mode = "follow"  # rc13.11.23: not standing (see above)
    tg.from_home = lambda p, c=None: 175.0
    check(not tg.out_of_range((CHAR[0] + 175, CHAR[1])), "034542: a box 175 px off the leader is fought now")
    check(ScanSettings.from_dict({"guard_px": 50}).guard_px == 100 and ScanSettings().guard_px == 300,
          "guard_px default 300, min 100")


def test_idle_reason_and_leader_return():
    from lineage_auto.runtime.session import AccountSession
    events = []
    rec = types.SimpleNamespace(count=lambda *a: None, event=lambda k, **d: events.append(dict(d, kind=k)))
    tg = types.SimpleNamespace(last_reasons=[(160, "out_of_range"), (300, "out_of_range"), (90, "banned")],
                               last_monsters=[], _limit_name=lambda: "x")
    fake = types.SimpleNamespace(targeting=tg, ctx=types.SimpleNamespace(recorder=rec))
    AccountSession._idle_reason(fake, now=100.0)
    AccountSession._idle_reason(fake, now=102.0)
    AccountSession._idle_reason(fake, now=105.5)
    check(len(events) == 2 and events[0]["why"] == {"out_of_range": 2, "banned": 1} and events[0]["nearest"] == 90,
          f"idle_reason every 5 s with why each box was left ({events[:1]})")
    events.clear()
    walked = []
    acc = AccountSettings(character_class="prince")
    # rc13.11.23: a real LeaderHome; leader_return + leader_follow on a follow, none within the move range
    from test_rc13_8 import follow_fake
    evs = []
    fake, lead, rect, AccountSession = follow_fake(acc, 11.0, walked, evs)
    check(AccountSession._leader_return(fake, rect) and walked
          and [d for k, d in evs if "why" in d][-1]["why"] == "far" and evs[-1][1]["src"] == "screen",
          "leader 11 steps > move_range 8: leader_return + leader_follow + walk back")
    lead.mode, lead.vec, walked[:] = "stand", (3.0 * 2.3, 0.0), []
    check(not AccountSession._leader_return(fake, rect) and not walked, "3 steps: hunt on")
    fake.ctx.state["leader_lost"] = True
    AccountSession._leader_return(fake, rect)
    AccountSession._leader_return(fake, rect)
    check([d["why"] for k, d in evs if "why" in d] == ["far", "lost"], "crown lost: one leader_return 'lost', no walk")


# ---------------------------------------------------------------- 6. buffs
class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, dt):
        self.now += dt


def _buff_feature(slots):
    ctx = Ctx("knight")
    ctx.cursors = Cursors()
    cb.CursorProbe.current_hash = staticmethod(lambda: "ground")
    for key, sid, every in slots:
        ctx.account.buff_skills[key] = BuffSkillSetting(enabled=True, skill_id=sid, duration_sec=1800,
                                                         repeat_sec=every)
    clock = Clock()
    feat = bf.BuffFeature(ctx, clock=clock, icon_present=lambda sid: True, cast_wait=0, cast_gap=1.2,
                          sleep=clock.sleep)
    return ctx, feat, clock


def test_buff_schedule():
    ctx2, feat2, clock2 = _buff_feature([("F9", "385", 120), ("F10", "391", 150)])
    presses = []
    orig = feat2._try_cast

    def logged(key, fight=False):
        presses.append((key, clock2.now))
        return orig(key, fight)
    feat2._try_cast = logged
    feat2.on_start()
    while clock2.now <= 610:
        feat2.tick(None)
        clock2.now += 1.0
    # each buff against its own schedule from its first press (two buffs due together go out CAST_GAP_SEC apart)
    times = {}
    for key in ("F9", "F10"):
        ts_ = [t for k, t in presses if k == key]
        times[key] = [round(t - ts_[0], 1) for t in ts_ if t - ts_[0] <= 602]
    print(f"   A (120 s): {times['F9']}  first at {[t for k, t in presses if k == 'F9'][0]:.1f} s")
    print(f"   B (150 s): {times['F10']}  first at {[t for k, t in presses if k == 'F10'][0]:.1f} s")
    want = {"F9": [0, 120, 240, 360, 480, 600], "F10": [0, 150, 300, 450, 600]}
    check(len(times["F9"]) == 6 and len(times["F10"]) == 5, "600 s: A 6 presses, B 5 presses")
    lag = max(abs(t - w) for k in want for t, w in zip(times[k], want[k]))
    check(lag <= 2.0, f"each press within 2 s of its time (worst {lag:.1f} s)")
    casts = ctx2.recorder.kinds("buff_cast")
    check(len(casts) >= 11 and {c["every_s"] for c in casts} == {120, 150} and True, "event buff_cast")
    # stop / start: a new hunt presses everything at once
    n = len(presses)
    feat2.on_stop()
    clock2.now += 30
    feat2.on_start()
    check(len(presses) == n + 2, "Stop / Start: every buff pressed again at once")
    # in a fight: at most one press, never sooner than CAST_GAP_SEC after the last
    clock2.now += 500
    check(feat2.tick_fight(None) and not feat2.tick_fight(None), "tick_fight: one press, the second waits the gap")
    clock2.now += 1.3
    check(feat2.tick_fight(None), "...and goes out CAST_GAP_SEC later")


def test_buff_config():
    old = BuffSkillSetting.from_dict({"enabled": True, "skill_id": "385", "duration_min": 46.7})
    check(abs(old.duration_sec - 2802) < 1 and old.repeat_sec == 0 and old.period() == old.duration_sec,
          "an old config in minutes reads x 60 (46.7 min = 2802 s)")
    new = BuffSkillSetting.from_dict({"skill_id": "385", "duration_sec": 120, "repeat_sec": 150})
    check(new.period() == 150 and BuffSkillSetting.from_dict(new.__dict__) == new, "repeat_sec wins, round trip")


def _support(spells, party_kw=None):
    import test_support as ts
    party = ts.Party([100, 100, 100], **(party_kw or {}))
    feat, ctx, clock, events, rect = ts.setup(party, spells=spells)
    return party, feat, ctx, clock, events, rect


def test_support_190245():
    """190245: 'shield' (self, 1800 s) pressed 6 times in 9 s, 6 target_fail - no countdown to read. Now: the key
    alone, booked at the press, buff_unconfirmed, next press 1800 s later."""
    from lineage_auto.config.models import SupportSpell
    shield = SupportSpell(role="buff", icon="shield", page="F1", key="F6", target="self", duration=1800)
    party, feat, ctx, clock, events, rect = _support([shield], {"dead_key": True})
    t0 = clock.now
    presses = []
    while clock.now - t0 < 2000:
        n = len(party.keys)
        feat.tick(rect)
        presses += [clock.now - t0 for k in party.keys[n:] if k[1] == "F6"]
        clock.now += 0.5
    kinds = [e["kind"] for e in events]
    print(f"   shield presses at {[round(p) for p in presses]} s; events {sorted(set(kinds))}")
    check(len(presses) == 2 and presses[0] < 3 and 1795 <= presses[1] - presses[0] <= 1805,
          "shield: pressed once, again at ~1800 s")
    check("target_fail" not in kinds and kinds.count("buff_unconfirmed") == 2 and not party.clicks and not party.right,
          "no proof = buff_unconfirmed (no target_fail, no name click, no right click)")


def test_support_every():
    from lineage_auto.config.models import SupportSpell
    a = SupportSpell(role="buff", icon="shield", page="F1", key="F6", target="self", repeat_sec=120)
    b = SupportSpell(role="buff", icon="haste", page="F2", key="F7", target="self", repeat_sec=150)
    party, feat, ctx, clock, events, rect = _support([a, b])
    t0, presses = clock.now, {"F6": [], "F7": []}
    while clock.now - t0 <= 610:
        n = len(party.keys)
        feat.tick(rect)
        for page, k in party.keys[n:]:
            if k in presses:
                presses[k].append(round(clock.now - t0))
        clock.now += 1.0
    print(f"   support A 120 s: {presses['F6']}\n   support B 150 s: {presses['F7']}")
    for k in presses:
        presses[k] = [t - presses[k][0] for t in presses[k] if t - presses[k][0] <= 602]
    check(len(presses["F6"]) == 6 and len(presses["F7"]) == 5, "support: 120 s x6, 150 s x5 in 600 s")
    check(all(abs(t - 120 * i) <= 2 for i, t in enumerate(presses["F6"]))
          and all(abs(t - 150 * i) <= 2 for i, t in enumerate(presses["F7"])), "each within 2 s of its time")
    # per member: the member's own every wins over the spell's
    from lineage_auto.config.models import SupportMember
    m = SupportMember(sig="self", buffs=[["shield", 60, 0]])  # rc13.11: [icon, every_s, hp_below]
    feat.settings.members = [m]
    check(feat.every(a, "self") == 60 and feat.every(b, "self") == 150, "member every_s 60 overrides 120")


def test_support_fail_rest():
    from lineage_auto.config.models import SupportSpell
    heal = SupportSpell(role="heal", icon="heal", page="F2", key="F5", target="both")
    party, feat, ctx, clock, events, rect = _support([heal], {"stuck": True})
    party.rows[0]["hp"] = 30
    for _ in range(60):  # 30 s: fails every ~5 s (FAIL_SKIP_SEC)
        feat.tick(rect)
        clock.now += 0.5
    fails = [e for e in events if e["kind"] == "target_fail"]
    check(fails and all(e["row"] == 0 for e in fails), "heal on row 1 that never lands: target_fail")
    # rc13.11.5: one member never pauses the spell - only that member rests FAIL_SKIP_SEC, then it is tried again
    check(len(fails) >= 4 and not any(e["kind"] == "spell_paused" for e in events)
          and not ctx.state["support_paused"], f"{len(fails)} fails in 30 s: the member rests 5 s, no spell pause")


# ---------------------------------------------------------------- 7. config / summary
def test_config_and_summary():
    old = ScanSettings.from_dict({"pull_mode": True, "home_mode": "leader", "move_range": 8})
    check(not old.pull_mode, "an old config with pull_mode + leader: off")
    again = ScanSettings.from_dict(dict(ScanSettings().__dict__, pull_mode=True))
    check(again.pull_mode, "switched on again by hand (pull_rev saved): kept")
    check(BUILD.startswith("rc13."), f"meta version {BUILD}")
    ev = [{"kind": "fight_end", "t": 10.0, "seconds": 8.0, "outcome": "chat_kill"},
          {"kind": "out_of_range_skip", "t": 15.0},
          {"kind": "fight_end", "t": 30.0, "seconds": 5.0, "outcome": "lost"},
          {"kind": "fight_end", "t": 33.0, "seconds": 2.0, "outcome": "chat_kill"},
          {"kind": "buff_cast", "t": 1.0, "skill": "385"}, {"kind": "detect_stats", "t": 5, "cpu_pct": 20}]
    m = hunt_metrics.metrics(ev, 40.0)
    check(m["fight_time_pct"] == 37.5 and m["gaps_over_8s"] == {"n": 1, "s": 15.0, "max": 15.0}
          and m["idle_with_boxes_s"] == 15.0 and m["gap_after_kill_avg_s"] == 15.0 and m["kills_per_15min"] == 45.0
          and m["buff_casts"] == {"385": 1} and m["cpu_pct"] == 20.0, f"hunt metrics {m}")
    path = os.path.join(REC_034542, "events.jsonl")
    if os.path.exists(path):
        ev = [json.loads(line) for line in open(path, encoding="utf-8")]
        m = hunt_metrics.metrics(ev, 735.0, kills=7)
        print(f"   034542: {m['fight_time_pct']} % fighting, gaps > 8 s {m['gaps_over_8s']}")
        check(43 <= m["fight_time_pct"] <= 45 and m["gaps_over_8s"]["n"] == 13, "034542 as reported: 44 %, 13 waits")


if __name__ == "__main__":
    tgm.party_bars.members = lambda frame, char=None: []
    for fn in (test_weapon, test_034542, test_one_click_melee, test_one_click_ranged, test_keep_lock,
               test_nearest_first, test_guard_zone, test_idle_reason_and_leader_return, test_buff_config,
               test_buff_schedule, test_support_190245, test_support_every, test_support_fail_rest,
               test_config_and_summary):
        print(f"-- {fn.__name__}")
        fn()
    print("all rc13.5 checks passed")
