"""rc13.6 (elf 마도활 on mSKCU724, rc13.5): 203819 - 3 bow fights x 6 clicks cut at 5.8 s, 0 kills (an orc archer
walking, a click every 12 px it moved = the bow drawn again); 203905 - 1 click on a standing orc = kill in 3.3 s,
a click at 282 px walked 6.5 steps (20 steps = 400 px set); wrong_class elf/wizard in every rc13.5 record.

1. one click: never again because the lock moved; again after RECLICK_IDLE_SEC 3 s without a sign or on a
   "retarget" (attack cursor lost, then back); a bow ignores scan.melee_max_sec (RANGED_CAP_BOW_SEC 25 s)
2. the Main tab class is final: the flask icon fits the elf too (no warning); weapon bow / sword picks the logic
3. the reach = the measured px (by hand: the farthest own click that did not walk; auto: farthest first); a range_walk / brake at >= 60 % of it sets it to dist - 20 px; near first, then the
   FARTHEST in reach (event target_pick); a bow refuses to start unmeasured
4. attack spells (Skills tab, off by default): MP >= spell_min_mp_pct casts on the lock in reach (003555: 151 bolts)
5. move_range 0 turns roam off; orc_v1 is not offered on the purple orcs (fallen_blessed_v1 -> fallen_blessed)
Run: python tests/test_rc13_6.py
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
from lineage_auto import hunt_maps  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat as cb, weapon  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature, hand_reach_px  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402
from lineage_auto.features import targeting as tgm_sane  # noqa: E402  (rc13.9 bow sanity cap)

M = os.path.join(ROOT, "records_game", "mSKCU724")
REC_819, REC_905 = os.path.join(M, "20261202_203819_hunt"), os.path.join(M, "20261202_203905_hunt")
REC_835 = os.path.join(M, "20261202_202835_hunt")
REC_555 = os.path.join(ROOT, "records_game", "20261127_003555_hunt")


def events(rec):
    return [json.loads(line) for line in open(os.path.join(rec, "events.jsonl"), encoding="utf-8")]


class PathTg(Tg):
    """The lock walks along ``path`` [(t, (x, y))] (the recorded lock_move points); its body moves (= a sign);
    ``kill_at`` s = a chat kill line."""

    def __init__(self, ctx, path, kill_at=None, gone_at=None):
        super().__init__(ctx, path[0][1])
        self.path, self.kill_at, self.t0 = path, kill_at, cb.time.time()
        self.last_dies = []
        self.gone_at = gone_at  # rc13.8: the box leaves the detections at this second (a real death / despawn)
        self.rng = np.random.default_rng(0)

    def gone(self):
        return self.gone_at is not None and cb.time.time() - self.t0 >= self.gone_at

    def track_current(self, rect, anchor, char=None, **_k):
        t = cb.time.time() - self.t0
        self.point = [p for s, p in self.path if s <= t][-1]
        if self.gone():
            self.last_monsters = []
            return None
        self.last_monsters = [self.point]
        return super().track_current(rect, anchor, char)

    def pop_kills(self):
        return [(cb.time.time(), "orc")] if self.kill_at is not None and cb.time.time() - self.t0 >= self.kill_at else []

    def crop_gray_at(self, rect, local_xy, half=40):
        return self.rng.integers(0, 255, (80, 80), dtype=np.uint8)


def bow_fight(path, cap, frames=None, kill_at=None, cursor="sword", setup=None, gone_at=None):
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, 5.0  # 203819's settings
    if setup:
        setup(ctx)
    ctx.frames = frames or [texture()]
    tg = PathTg(ctx, path, kill_at, gone_at)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._brake = lambda *a: None
    old = cb.RANGED_CAP_BOW_SEC
    cb.RANGED_CAP_BOW_SEC = cap  # the recorded fight's length (the real cap is 25 s)
    cb.CursorProbe.current_hash = staticmethod(lambda: cursor() if callable(cursor) else cursor)
    try:
        p = path[0][1]
        cf.engage_ranged(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR)
    finally:
        cb.RANGED_CAP_BOW_SEC = old
        cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    return ctx, cf, ctx.recorder.kinds("fight_end")[-1]


# ---------------------------------------------------------------- 1. one click
def test_constants():
    check(cb.RANGED_CAP_BOW_SEC == 25.0, "bow cap 25 s")
    acc = AccountSettings(character_class="elf")
    acc.scan.melee_max_sec = 5.0
    check(acc.melee_cap() == 5.0, "the melee cap stays 5 s for melee")


def test_replay_203819():
    """3 fights on a walking orc archer: rc13.5 6 clicks each (reclick_moved 5) -> rc13.6 <= 2."""
    if not os.path.isdir(REC_819):
        print("skip: 203819 not on this machine")
        return
    ev = events(REC_819)
    starts = [e for e in ev if e["kind"] == "melee_attack"]
    ends = [e for e in ev if e["kind"] == "fight_end"]
    frame = cv2.imread(os.path.join(REC_819, "f_00001.jpg"))
    for start, end in zip(starts, ends):
        t0 = start["t"]
        path = [(0.0, tuple(start["target"]))] + [
            (e["t"] - t0, tuple(e["to"])) for e in ev if e["kind"] == "lock_move" and t0 < e["t"] <= end["t"]]
        path.append((end["seconds"] * 0.8, tuple(end["anchor"])))  # it ends at the recorded anchor
        ctx, cf, new = bow_fight(path, end["seconds"], frames=[frame])
        print(f"   fight at t={t0}: rc13.5 {end['clicks']} clicks {end['skipped']} {end['outcome']} -> "
              f"rc13.6 {new['clicks']} clicks {new['skipped']} {new['outcome']}")
        check(end["clicks"] == 6 and new["clicks"] == 1 and not [x for x in ctx.input.log if x[0] == "click"],
              "203819: a walking lock is held once (rc13.7), never clicked")
    check(any(e["kind"] == "wrong_class" and e.get("seen") == "wizard" for e in ev), "recorded: wrong_class elf / wizard")


def test_replay_203905():
    """A standing orc at 238 px: 1 click, chat kill at 3.3 s (rc13.5: 2 clicks, reclick_moved 1)."""
    if not os.path.isdir(REC_905):
        print("skip: 203905 not on this machine")
        return
    ev = events(REC_905)
    end = next(e for e in ev if e["kind"] == "fight_end")
    start = next(e for e in ev if e["kind"] == "melee_attack")
    frame = cv2.imread(os.path.join(REC_905, "f_00001.jpg"))
    path = [(0.0, tuple(start["target"])), (1.0, tuple(end["anchor"]))]
    ctx, cf, new = bow_fight(path, 25.0, frames=[frame], kill_at=end["seconds"])
    print(f"   203905: rc13.5 {end['outcome']} {end['clicks']} clicks -> rc13.6 {new['outcome']} {new['clicks']} clicks "
          f"in {new['seconds']} s")
    check(new["outcome"] == "chat_kill" and new["clicks"] == 1, "203905: one click, killed")


def test_no_melee_cap_for_bow():
    p = (CHAR[0] + 150, CHAR[1])
    ctx, cf, end = bow_fight([(0.0, p)], 7.0)
    check(end["outcome"] == "cap" and end["seconds"] >= 6.5, f"a bow fight is not cut at melee_max_sec 5 ({end['seconds']})")
    check(end["clicks"] == 1, f"the body moves the whole time: one click in 7 s ({end['clicks']})")


def test_idle_and_retarget():
    """rc13.7: no idle re-click and no retarget: ONE drag into the chat; the hover_probe reading the ground twice
    ends the fight (it died / left) - the same lock is never dragged again."""
    p = (CHAR[0] + 150, CHAR[1])
    ctx = bow_fight([(0.0, p)], 4.0)[0]
    end = ctx.recorder.kinds("fight_end")[-1]
    check(end["clicks"] == 1 and not ctx.recorder.kinds("reclick"), f"4 s still: one drag, no idle re-click ({end})")
    reads = {"n": 0}

    def cursor():  # the drag reads the sword, the probes then read the ground
        reads["n"] += 1
        return "sword" if reads["n"] <= 2 else "ground"
    # rc13.8: ground everywhere AND the box gone - ground alone keeps the fight (the monster walked)
    ctx, cf, end = bow_fight([(0.0, p), (0.8, (p[0] + 30, p[1]))], 4.0, cursor=cursor, gone_at=0.9)
    print(f"   ground after the drag: {end['outcome']} {end['detail']} {end['seconds']} s")
    check(end["clicks"] == 1 and end["outcome"] in ("gone", "vanished") and end["seconds"] < 2.5,
          "the probe lost the attack cursor and the box: the fight ends, no second drag")


def test_melee_one_click():
    from test_rc13_5 import Cursors, MeleeTg
    p = (CHAR[0] + 40, CHAR[1])
    for path, want in ((None, 1), (lambda t: (p[0] + (20 if t > 1.0 else 0), p[1]), 1)):
        ctx = Ctx("prince")
        ctx.cursors, ctx.account.scan.melee_max_sec = Cursors(), 3.0
        tg = MeleeTg(ctx, p, path=path, alive=True)
        cf = cb.CombatFeature(ctx, targeting=tg)
        cb.CursorProbe.current_hash = staticmethod(lambda: "c0e0783028000000")
        cf.engage(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR, force_melee=True)
        cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
        holds = [x for x in ctx.input.log if x[0] == "hold"]
        check(len(holds) == want and not [x for x in ctx.input.log if x[0] == "click"],
              f"melee (moved: {path is not None}): {want} hold, no click ({len(holds)})")


# ---------------------------------------------------------------- 2. class / weapon
def test_class_icon():
    for rec in (REC_819, REC_905):
        f = os.path.join(rec, "f_00001.jpg")
        if not os.path.exists(f):
            continue
        seen = party_bars.own_class(cv2.imread(f))
        check(party_bars.icon_fits(seen, "elf"), f"{os.path.basename(rec)}: the {seen} icon fits the elf")
    check(not party_bars.icon_fits("prince", "knight") and party_bars.icon_fits(None, "knight"),
          "crown vs knight still warns; unsure (None) never does")
    from lineage_auto.runtime.session import AccountSession
    if os.path.isdir(REC_819):
        events_, logs = [], []
        fake = types.SimpleNamespace(
            account=AccountSettings(character_class="elf"), _class_t=-1e9,
            ctx=types.SimpleNamespace(state={}, log=logs.append,
                                      grabber=types.SimpleNamespace(
                                          grab_bgr=lambda r: cv2.imread(os.path.join(REC_819, "f_00001.jpg"))),
                                      recorder=types.SimpleNamespace(event=lambda k, **d: events_.append((k, d)))))
        AccountSession._class_check(fake, None)
        check(not events_ and not fake.ctx.state.get("class_suspect") and not fake.ctx.state.get("wizard_suspect"),
              f"203819 frame, class elf: no wrong_class ({events_})")


def test_weapon_setting():
    a = AccountSettings(character_class="elf")
    check(a.weapon_kind() == "bow" and a.character.style.name != "MELEE", "elf = bow by default")
    a.weapon = "sword"
    check(a.character.style.name == "MELEE" and a.attack_steps() == 1 and weapon.expected(a) == "sword",
          "elf + sword = melee, expects the sword cursor")
    p = AccountSettings(character_class="prince")
    check(p.weapon_kind() == "sword" and p.character.style.name == "MELEE", "prince = sword by default")
    p.weapon = "bow"
    check(p.character.style.name != "MELEE" and p.attack_steps() == 17 and weapon.expected(p) == "bow",
          "prince + bow = stand and shoot")
    check(AccountSettings.from_dict(p.to_dict()).weapon == "bow", "saved")
    w = AccountSettings(character_class="wizard")
    w.weapon = "sword"
    check(w.weapon_kind() is None and w.character.style.name != "MELEE", "the wizard ignores the weapon")


# ---------------------------------------------------------------- 3. reach / order / measure first
def test_reach():
    scan = AccountSettings(character_class="elf").scan
    scan.attack_range = 20
    # rc13.8: the steps x 20 conversion is gone - unmeasured, a bow reaches BOW_REACH_PX
    check(round(hand_reach_px(20, 1280, scan)) == 260, "unmeasured: a bow is 260 px, whatever the steps say")
    scan.attack_range_px = 300
    check(round(hand_reach_px(20, 1280, scan)) == 300, "measured 300 px = the reach in use")
    tgm_sane.BOW_SANE_MAX_PX = 500  # rc13.9 caps a bow at 320 px; this test checks the reach maths on the recorded 340 / 400 px
    ctx = Ctx("elf")
    # rc13.8: the set reach is the measured px (203905 measured 400 px for its 20 steps)
    ctx.account.scan.attack_range, ctx.account.scan.learn_reach = 20, False
    ctx.account.scan.attack_range_px = 400
    tg = Tg(ctx, (CHAR[0] + 282, CHAR[1]))
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._no_proof = lambda *a: None
    cf._learn_reach(282, point=tg.point, char=CHAR)
    check(ctx.account.scan.attack_range_px_learned == 262, f"203905: a walk at 282 px of 400 -> 262 px "
          f"({ctx.account.scan.attack_range_px_learned})")
    check(round(hand_reach_px(20, 1280, ctx.account.scan)) == 262, "in use = 262 px")
    check(not tg.in_hand_reach((CHAR[0] + 282, CHAR[1]), CHAR), "the 282 px orc is not clicked again")
    cf._learn_reach(200, point=tg.point, char=CHAR)
    check(ctx.account.scan.attack_range_px_learned == 262 and ctx.recorder.kinds("reach_hold"),
          "a walk at 200 px (< 60 % of 400) is no proof")


def test_near_first():
    """rc13.8: the rc13.6 "farthest in reach" rule is gone - always nearest first, and a bow picks <= 300 px."""
    hits = [(CHAR[0] + 100, CHAR[1]), (CHAR[0] + 200, CHAR[1]), (CHAR[0] + 330, CHAR[1]), (CHAR[0] + 420, CHAR[1])]
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.scan.attack_range, ctx.account.scan.max_probe_points = 0, 20, 2
    ctx.account.scan.attack_range_px, ctx.recorder = 350, None
    tg = TargetingFeature(ctx)
    tg._detect = lambda rect, char, r, wait=0.0: (None, list(hits), [], [], 0.0)
    pts, _ = tg.candidates(ctx.rect(), CHAR)
    check(pts == [hits[0], hits[1]], f"nearest first: 100 then 200 ({pts})")
    check(tg.out_of_range(hits[2], CHAR) and tg.out_of_range(hits[3], CHAR),
          "330 and 420 px are past the 300 px pick cap of a bow")
    check(not hasattr(tg, "far_first"), "the far_first rule is gone")
    check(tg.pick_order(list(reversed(hits)), CHAR) == hits, "pick_order sorts nearest first")


def test_bow_must_measure():
    from lineage_auto.runtime.session import AccountSession
    logs = []
    acc = AccountSettings(character_class="elf")
    acc.scan.move_range, acc.scan.roam = 0, True
    fake = types.SimpleNamespace(
        running=False, account=acc,
        ctx=types.SimpleNamespace(state={}, log=logs.append, rect=lambda: types.SimpleNamespace(w=1280, h=960),
                                  window=types.SimpleNamespace(attached=True),
                                  cursors=types.SimpleNamespace(ready=True)))
    ok = AccountSession.start(fake)
    check(ok is False and any("measure" in m for m in logs),
          "a bow without a measured reach does not start")
    check(acc.scan.roam is False, "move_range 0 turns roam off (202835: 8-12 wanders)")


def _probe_ctx():
    from lineage_auto.winapi.window import ClientRect
    rect = ClientRect(100, 50, 1280, 960)
    clicks = []
    return types.SimpleNamespace(
        rect=lambda: rect, char_pos=lambda r: CHAR, grabber=types.SimpleNamespace(grab_bgr=lambda r: "frame"),
        cursors=types.SimpleNamespace(is_attack=lambda h: h == "sword"),
        input=types.SimpleNamespace(move=lambda x, y: None, click_at=lambda x, y: clicks.append((x, y)),
                                    release_left=lambda: None), clicks=clicks)


def test_manual_measure():
    """3b: the player clicks at 120 / 238 / 282 px (203905: kill at 238 standing, 282 walked) -> reach 238."""
    from lineage_auto.features import range_probe as rp
    ctx = _probe_ctx()
    plan = [(120, 0.0), (238, 0.0), (282, 6.5)]  # px right of the character, steps walked after the click
    state = {"i": -1, "poll": 0, "t": 0.0}
    seq = []
    for i in range(len(plan)):
        seq += [(i, False)] * 3 + [(i, True)] * 2
    seq += [(len(plan) - 1, False)] * 3

    def pressed():
        i, down = seq[min(state["poll"], len(seq) - 1)]
        state["i"], state["poll"] = i, state["poll"] + 1
        return down

    def sleep(sec):
        state["t"] += sec

    old_drift, old_hash = rp.drift_steps, rp.CursorProbe.current_hash
    rp.drift_steps = lambda a, b: plan[state["i"]][1]
    rp.CursorProbe.current_hash = staticmethod(lambda: "sword")
    try:
        rows = rp.watch_clicks(ctx, None, sleep=sleep, pressed=pressed,
                               mouse=lambda: (100 + CHAR[0] + plan[state["i"]][0], 50 + CHAR[1]),
                               escape=lambda: state["poll"] >= len(seq), clock=lambda: state["t"])
    finally:
        rp.drift_steps, rp.CursorProbe.current_hash = old_drift, old_hash
    print(f"   manual rows: {rows}")
    check([r["px"] for r in rows] == [120, 238, 282] and [r["walked"] for r in rows] == [False, False, True],
          "3 clicks watched: px + walked")
    px, nearer = rp.manual_result(rows)
    check(px == 238 and not nearer, f"reach = 238 px, the farthest click that did not walk ({px})")
    px, nearer = rp.manual_result(rows + [{"px": 200, "walked": True, "attack": True}])
    check(px == 238 and nearer == [200], "a nearer click that walked -> warning")
    check(rp.manual_result([{"px": 300, "walked": False, "attack": False}])[0] is None,
          "no attack cursor before the click = not a hit")


def test_auto_far_first():
    """3b: the automatic measure tries the FARTHEST first, brakes a walk, stops at the first hit standing still."""
    from lineage_auto.features import range_probe as rp
    ctx = _probe_ctx()
    hits = [(CHAR[0] + 120, CHAR[1]), (CHAR[0] + 238, CHAR[1]), (CHAR[0] + 282, CHAR[1])]
    walks = {282: 6.5}
    tried = []
    old_drift, old_hash = rp.drift_steps, rp.CursorProbe.current_hash
    rp.drift_steps = lambda a, b: walks.get(tried[-1], 0.0) if tried else 0.0
    rp.CursorProbe.current_hash = staticmethod(lambda: "sword")
    ctx.input.click_at = lambda x, y, _c=ctx.clicks: (_c.append((x, y)), tried.append(x - 100 - CHAR[0]))
    try:
        steps, px, why, rows = rp.measure(ctx, detect=lambda f, c: list(hits), sleep=lambda s: None, log=lambda m: None)
    finally:
        rp.drift_steps, rp.CursorProbe.current_hash = old_drift, old_hash
    print(f"   auto: {steps} steps / {px} px {why} {rows}")
    check(px == 238 and [r["px"] for r in rows] == [282, 238] and rows[0]["result"] == "walked",
          "282 walked (braked), 238 hit standing still = 238 px, 120 never tried")


# ---------------------------------------------------------------- 4. spells
def test_spells_on_lock():
    ctx = Ctx("elf")
    a = ctx.account
    a.ensure_skill_maps()
    s = a.attack("F5")
    s.enabled, s.skill_id, s.page = True, "386", "F2"  # 003555: 에너지 볼트 F5 page F2
    cf = cb.CombatFeature(ctx, targeting=Tg(ctx, (CHAR[0] + 150, CHAR[1])))
    ctx.read_mp = lambda rect: 90
    key, mp = cf._pick_skill(["F5"], ctx.rect(), 150, 1e9, in_reach=True)
    check(key == "F5" and cf._cast_why == "mp_high", "MP 90 >= 70: the spell goes on the lock in reach")
    ctx.read_mp = lambda rect: 40
    cf._slot_used = {}
    key, mp = cf._pick_skill(["F5"], ctx.rect(), 150, 2e9, in_reach=True)
    check(key is None, "MP 40: the bow alone")
    check(not [k for k in AccountSettings(character_class="elf").attack_skills
               if AccountSettings(character_class="elf").attack(k).enabled], "attack spells off by default")
    if os.path.isdir(REC_555):
        ev = events(REC_555)
        casts = [e for e in ev if e["kind"] == "spell_cast"]
        kills = [e for e in ev if e["kind"] == "kill_line"]
        print(f"   003555 (reference): {len(casts)} spell casts, {len(kills)} kill lines")


# ---------------------------------------------------------------- 5. maps
def test_maps():
    check("fallen_blessed_v1" not in [m.key for m in hunt_maps.variants("fallen_blessed")],
          "orc_v1 not offered on the purple orcs")
    check(hunt_maps.get("fallen_blessed_v1").key == "fallen_blessed", "a saved fallen_blessed_v1 loads orc_v3")
    a = AccountSettings.from_dict({"hunt_map": "fallen_blessed_v1", "character_class": "elf"})
    check(a.hunt_map == "fallen_blessed" and a.map_blocked == "fallen_blessed_v1", "red line flag set")
    check([m.key for m in hunt_maps.variants("blessed_orc")][0] == "blessed_orc", "blessed_orc keeps orc_v1")
    if os.path.isdir(REC_835):
        meta = json.load(open(os.path.join(REC_835, "meta.json"), encoding="utf-8"))
        check(meta["hunt_map"] == "fallen_blessed_v1" and meta["scan"]["move_range"] == 0 and meta["scan"]["roam"],
              "202835 recorded: fallen_blessed_v1, move 0 + roam")
        print(f"   202835: wanders {sum(1 for e in events(REC_835) if e['kind'] == 'wander')}")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("rc13.6 tests OK")
