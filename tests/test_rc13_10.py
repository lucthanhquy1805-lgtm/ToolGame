"""rc13.10: the measured bow reach is the reach (isometric), learned in the hunt, faster fight beats.

Evidence: records_game/m6TSP63T/20261203_225311_hunt (elf, rc13.9, measured by hand 487 px): rc13.9 used 260 px and a
300 px pick cap -> 289 out_of_range_skip events at 302-520 px, 70 s idle with boxes; fight max_fps 1 (old config
detect_fps 1), fight_hz 2.0, probe_interval 457-489 ms (every beat waited up to 0.3 s for a new detection).

1. no sanity cap / pick cap: hand_reach_px = the measured px (else bow 260), compared on d = sqrt(dx^2 + (2 dy)^2)
2. learning: a drag that walked = 0.9 x d (a walk under 60 % of the set reach is no proof), a kill shot standing
   from farther = d; event reach_learn {d, walked, new_reach}
3. "measure by hand" keeps px (isometric) + [dx, dy]; config round trip
4. a dragged fight beat takes the newest detection without waiting
5. replay 225311: skips / idle_with_boxes_s before -> after (estimate)
Run: python tests/test_rc13_10.py
"""
import json
import math
import os
import statistics
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat as cb, range_probe as rp, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import REACH_PICK, iso_dist  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402

REC = os.path.join(ROOT, "records_game", "m6TSP63T", "20261203_225311_hunt")


def test_reach():
    check(iso_dist((100, 0), (0, 0)) == 100 and iso_dist((0, 50), (0, 0)) == 100, "iso: dy counts double")
    check(not hasattr(tgm, "BOW_SANE_MAX_PX") and not hasattr(tgm, "BOW_PICK_MAX_PX"), "no 320 / 300 px caps")
    scan = AccountSettings(character_class="elf").scan
    scan.attack_range = 24
    check(round(tgm.hand_reach_px(24, 1280, scan)) == 260, "unmeasured bow: 260 px")
    scan.attack_range_px = 487
    check(round(tgm.hand_reach_px(24, 1280, scan)) == 487, "225311: measured 487 px = the reach")
    elf = Tg(Ctx("elf"), (CHAR[0] + 300, CHAR[1]))
    elf.ctx.account.scan.attack_range, elf.ctx.account.scan.attack_range_px = 24, 487
    pick = 487 * REACH_PICK
    for dx, dy in ((520, 0), (0, 270), (300, 200)):
        check(elf.in_hand_reach((CHAR[0] + dx, CHAR[1] + dy), CHAR) == (math.hypot(dx, 2 * dy) <= pick),
              f"({dx}, {dy}): iso {math.hypot(dx, 2 * dy):.0f} vs pick {pick:.0f}")
    check(not elf.out_of_range((CHAR[0] + 450, CHAR[1]), CHAR), "450 px sideways is a target (was skipped)")
    elf.ctx.account.scan.search_range = 20  # 400 px: never cuts the hand reach
    check(not elf.out_of_range((CHAR[0] + 450, CHAR[1]), CHAR), "search_range 20 does not cut a 487 px reach")


def test_learning():
    ctx = Ctx("elf")
    ctx.account.scan.attack_range, ctx.account.scan.attack_range_px = 24, 487
    tg = Tg(ctx, (CHAR[0] + 400, CHAR[1]))
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._no_proof = lambda *a: None
    cf._learn_reach(400, point=(CHAR[0] + 400, CHAR[1]), char=CHAR)
    ev = ctx.recorder.kinds("reach_learn")
    check(ctx.account.scan.attack_range_px_learned == 360 and ev and ev[-1] == dict(ev[-1], d=400, walked=True,
                                                                                     new_reach=360),
          f"walked at 400 px -> 0.9 x 400 = 360 px ({ev[-1:]})")
    check(round(tgm.hand_reach_px(24, 1280, ctx.account.scan)) == 360, "in use 360 px")
    cf._learn_reach(200, point=(CHAR[0] + 200, CHAR[1]), char=CHAR)
    check(ctx.account.scan.attack_range_px_learned == 360 and ctx.recorder.kinds("reach_hold"),
          "a walk at 200 px (< 60 % of 487) is no proof")
    cf._learn_reach(175, point=(CHAR[0], CHAR[1] + 175), char=CHAR)  # iso 350 >= 292: a real walk
    check(ctx.account.scan.attack_range_px_learned == 360 and ctx.state.get("reach_v") == 315,
          "rc13.10.4: dy 175 = iso 350 -> the VERTICAL axis 315 px, the horizontal stays 360")
    cf._learn_reach(300, point=(CHAR[0] + 300, CHAR[1]), char=CHAR)
    check(ctx.account.scan.attack_range_px_learned == 270, "dx 300 -> the horizontal 270 px")
    cf._reach_shot(420)
    ev = ctx.recorder.kinds("reach_learn")[-1]
    check(ctx.account.scan.attack_range_px_learned == 420 and not ev["walked"] and ev["new_reach"] == 420,
          f"a kill shot standing at 420 px raises it to 420 ({ev})")
    cf._reach_shot(300)
    check(ctx.account.scan.attack_range_px_learned == 420, "a nearer kill never lowers it")
    cf._reach_shot(530)
    check(round(tgm.hand_reach_px(24, 1280, ctx.account.scan)) == 530, "may pass the set 487 px")
    # through _finish: a kill after a drag from d (isometric) is the standing shot
    cf._drag_d = 560.0
    cf._fight_start = cb.time.time()
    cf._finish(types.SimpleNamespace(local=(0, 0), screen=(0, 0)), "corpse_cursor", (CHAR[0] + 560, CHAR[1]))
    check(ctx.account.scan.attack_range_px_learned == 560, "_finish(corpse_cursor) after a 560 px drag -> 560")
    cf._drag_d = 600.0
    cf._finish(types.SimpleNamespace(local=(0, 0), screen=(0, 0)), "lost", (CHAR[0] + 600, CHAR[1]))
    check(ctx.account.scan.attack_range_px_learned == 560, "no kill = nothing learned")


def test_measure_by_hand():
    rows = [{"px": 400, "walked": False, "attack": True, "dx": 300, "dy": 132},
            {"px": 520, "walked": True, "attack": True, "dx": 0, "dy": 260}]
    px, nearer = rp.manual_result(rows)
    check(px == 400 and nearer == [], "the farthest standing attack click")
    acc = AccountSettings(character_class="elf")
    acc.scan.attack_range_px, acc.scan.attack_range_dxy = 400, [300, 132]
    back = AccountSettings.from_dict(acc.to_dict())
    check(back.scan.attack_range_dxy == [300, 132] and back.scan.attack_range_px == 400, "dx / dy saved")
    check(AccountSettings.from_dict({}).scan.attack_range_dxy == [], "an old config: no dx / dy")


def test_dragged_beat_no_wait():
    ctx = Ctx("elf")
    ctx.recorder = None
    tg = tgm.TargetingFeature(ctx)
    seen = []
    tg._detect = lambda rect, char, r, wait=0.0: (seen.append(wait), (None, [], [], [], 0.0))[1]
    tg.track_current(ctx.rect(), (CHAR[0] + 100, CHAR[1]), char=CHAR, wait=0.0)
    tg.track_current(ctx.rect(), (CHAR[0] + 100, CHAR[1]), char=CHAR)
    check(seen == [0.0, tgm.DETECT_WAIT], f"track_current passes the wait through ({seen})")
    src = open(cb.__file__, encoding="utf-8").read()
    check("follow = dict(follow, wait=0.0)" in src, "engage_ranged: after the drag the beat does not wait")
    from lineage_auto.runtime import detector
    check(detector.FIGHT_FPS_GPU >= 5, "a GPU fight detects >= 5/s")


def replay_225311():
    """Before (as recorded) -> after (estimate): a skip is gone when its nearest box is inside the measured 487 px x
    REACH_PICK on the isometric distance. A skip with a saved frame uses that frame's boxes; the rest only carry
    screen distances, scaled by the median iso / screen ratio of the saved frames' skipped boxes. A gap with boxes
    ends at its first skip that would now be a target, + the recorded median pick -> drag time."""
    path = os.path.join(REC, "events.jsonl")
    if not os.path.exists(path):
        print("   skip: 225311 not on this machine")
        return None
    ev = [json.loads(line) for line in open(path, encoding="utf-8")]
    frames = {f["file"]: f for f in (json.loads(line) for line in open(os.path.join(REC, "frames.jsonl"),
                                                                       encoding="utf-8"))}
    duration = json.load(open(os.path.join(REC, "summary.json"), encoding="utf-8"))["duration_sec"]
    reach = 487 * REACH_PICK
    skips = [e for e in ev if e["kind"] == "out_of_range_skip"]
    ratios = []
    for e in skips:
        f = frames.get(e.get("frame"))
        if f:
            char = tuple(f.get("char") or CHAR)
            for h in f["hits"]:
                d = math.hypot(h[0] - char[0], h[1] - char[1])
                if d > 0 and round(d) in e["dists"]:
                    ratios.append(iso_dist(h, char) / d)
    ratio = statistics.median(ratios) if ratios else 1.0

    def resolved(e):
        return e["nearest"] * ratio <= reach

    after = [e for e in skips if not resolved(e)]
    picks = sorted(e["t"] - p["t"] for p in ev if p["kind"] == "target_pick"
                   for e in ev if e["kind"] == "drag_chat" and 0 <= e["t"] - p["t"] <= 3)
    to_drag = statistics.median(picks) if picks else 1.0
    frames_l = list(frames.values())
    before_m = hunt_metrics.metrics(ev, duration, frames=frames_l)
    idle_after = 0.0
    box_t = sorted([e["t"] for e in ev if e["kind"] in ("idle_reason", "out_of_range_skip")]
                   + [f["t"] for f in frames_l if f.get("hits")])
    for a, b, _o in hunt_metrics.gaps(ev, duration):
        if not any(a <= t <= b for t in box_t):
            continue
        first = next((e["t"] for e in skips if a <= e["t"] <= b and resolved(e)), None)
        idle_after += (min(b, first + to_drag) if first is not None else b) - a
    rows = {"skips": (len(skips), len(after)),
            "skip_boxes": (sum(e["n"] for e in skips), sum(e["n"] for e in after)),
            "idle_with_boxes_s": (before_m["idle_with_boxes_s"], round(idle_after, 1)),
            "nearest_skip_px": (min(e["nearest"] for e in skips), min((e["nearest"] for e in after), default=None))}
    print(f"   225311 (iso / screen ratio {ratio:.2f} from {len(ratios)} boxes, pick -> drag {to_drag:.2f} s)")
    print(f"     {'':<22}{'before':>8}{'after':>8}")
    for k, (b, a) in rows.items():
        print(f"     {k:<22}{b!s:>8}{a!s:>8}")
    return rows


def test_replay():
    rows = replay_225311()
    if rows:
        check(rows["skips"][1] < rows["skips"][0] / 2, "225311: skips at least halved")
        check(rows["idle_with_boxes_s"][1] < rows["idle_with_boxes_s"][0], "225311: less idle with boxes")


# ---------------------------------------------------------------- 1. self_active / attack_refresh / crowd
def _frame(seed=None):
    import numpy as np
    img = np.full((960, 1280, 3), 90, np.uint8)
    if seed is not None:
        rng = np.random.default_rng(seed)
        img[300:400, 600:680] = rng.integers(0, 255, (100, 80, 3), dtype=np.uint8)
    return img


def test_self_active():
    from lineage_auto.features.self_active import SelfActive
    sa = SelfActive()
    t = 0.0
    for i in range(12):  # attacking: the sprite changes every read (0.5-1.5 s after the drag = the attack level)
        t += 0.15
        sa.read(_frame(i), CHAR, t, since_drag=0.5 + 0.08 * i)
    check(sa.idle_s(t) == 0.0, "a moving sprite reads active")
    for _ in range(12):  # standing: the same picture
        t += 0.15
        sa.read(_frame(99), CHAR, t)
    check(sa.calibrated() and sa.idle_s(t) >= 1.2, f"calibrated, still {sa.idle_s(t):.2f} s ({sa.levels()})")
    flat = SelfActive()
    for i in range(20):
        flat.read(_frame(), CHAR, 0.15 * i, since_drag=1.0)
    check(not flat.calibrated(), "a picture that never moves never calibrates (no refresh on a guess)")


def _refresh_cf(boxes, lock):
    from lineage_auto.features.self_active import SelfActive
    ctx = Ctx("elf")
    tg = Tg(ctx, lock)
    tg.last_monsters = list(boxes)
    cf = cb.CombatFeature(ctx, targeting=tg)
    now = cb.time.time()
    sa = SelfActive()
    sa.attack, sa.all, sa.last_active = [20.0] * 5, [0.5] * 20, now - 1.5  # calibrated, still 1.5 s
    ctx.state["self_active"] = sa
    cf._grab = lambda rect: _frame()
    cf._dragged, cf._hold_t, cf._cluster, cf._refresh_t = (1, 1), now - 3.0, False, now - 3.0
    drags = []
    cf._drag_to_chat = lambda x, y, why="first": (drags.append((x, y, why)), True)[1]
    return ctx, cf, drags, now


def test_attack_refresh():
    lock = (CHAR[0] + 133, CHAR[1])  # 002259: lock 133 px in a crowd
    ctx, cf, drags, now = _refresh_cf([lock], lock)
    out = cf._keep_attacking(ctx.rect(), CHAR, lock, now)
    ev = ctx.recorder.kinds("attack_refresh")
    check(drags and drags[0][2] == "refresh" and out == lock and ev and ev[-1]["same_target"],
          f"still 1.5 s with a live lock -> drag again on the lock ({ev[-1:]})")
    check(ev[-1]["idle_s"] >= cb.SELF_IDLE_SEC, "event attack_refresh {idle_s, dist, same_target}")
    # the lock no longer shows the attack cursor: the nearest box that does
    near = (CHAR[0] + 60, CHAR[1] + 20)
    ctx, cf, drags, now = _refresh_cf([lock, near], lock)
    cf._drag_to_chat = lambda x, y, why="first": (drags.append((x, y)), (x, y) != ctx.rect().to_screen(*lock))[1]
    out = cf._keep_attacking(ctx.rect(), CHAR, lock, now)
    check(out == near and not ctx.recorder.kinds("attack_refresh")[-1]["same_target"],
          "no attack cursor on the lock: the nearest box is dragged instead")


def test_crowd():
    lock = (CHAR[0] + 133, CHAR[1])
    crowd = [lock, (CHAR[0] + 60, CHAR[1]), (CHAR[0] - 90, CHAR[1] + 30)]
    ctx, cf, drags, now = _refresh_cf(crowd, lock)
    cf.ctx.state["self_active"].last_active = now  # moving: no self_idle
    cf._refresh_t = now - cb.CLUSTER_CAP_SEC - 0.1
    cf._keep_attacking(ctx.rect(), CHAR, lock, now)
    ev = ctx.recorder.kinds("attack_refresh")
    check(cf._cluster and ev and ev[-1]["why"] == "cluster_cap", f"3 boxes within 150 px: crowd; 8 s -> drag ({ev})")
    radii = []
    cf._box_near = lambda a, px: (radii.append(px), None)[1]
    cf._reanchor = lambda rect, a, px=None: (radii.append(px), None)[1]
    cf._probe_at = lambda rect, p: "ground"
    cf._ground_check(ctx.rect(), lock, now)
    check(radii == [cb.CLUSTER_REANCHOR_PX] * 2, f"in a crowd a walked lock is followed only within 40 px ({radii})")


# ---------------------------------------------------------------- 2. spells by MP
def _mana_ctx(mp):
    events = []
    acc = AccountSettings(character_class="elf")
    hud = {"mp": [mp, 142]}
    ctx = types.SimpleNamespace(account=acc, state={}, rect=lambda: None,
                                read_hud=lambda rect: {"mp": tuple(hud["mp"])},
                                recorder=types.SimpleNamespace(event=lambda k, **d: events.append(dict(d, kind=k)),
                                                               count=lambda *a: None))
    return ctx, hud, events


def test_mana():
    from lineage_auto.features import mana
    ctx, hud, events = _mana_ctx(12)
    check(not mana.ok(ctx, "F2", "F6", typed=15, now=0.0), "MP 12 < typed cost 15 + 2: not pressed")
    check(not mana.ok(ctx, "F2", "F6", typed=15, now=5.0) and
          len([e for e in events if e["kind"] == "spell_wait_mp"]) == 1, "spell_wait_mp once per 30 s")
    check(ctx.state["mana_wait"] == ["F2:F6"], "the UI lists the spell waiting for mana")
    hud["mp"][0] = 40
    check(mana.ok(ctx, "F2", "F6", typed=15, now=40.0) and not ctx.state["mana_wait"], "MP 40: pressed once")
    # learning the cost: MP before - after, median of the samples
    for t, after in ((41.0, 28), (50.0, 28 - 12), (60.0, 16 - 13)):
        hud["mp"][0] = after
        mana.settle(ctx, now=t)
        if t < 60:
            hud["mp"][0] = after
            mana.ok(ctx, "F2", "F6", now=t)
    check(ctx.account.spell_mp.get("F2:F6") in (12, 13), f"cost learned {ctx.account.spell_mp}")
    # no cost known, MP does not drop (the chat said "MP 부족"): wait until the HUD reaches MP + 1, no timer
    ctx, hud, events = _mana_ctx(8)
    check(mana.ok(ctx, "F1", "F5", now=0.0), "unknown cost: tried once")
    mana.settle(ctx, now=1.0)
    fail = [e for e in events if e["kind"] == "spell_fail"]
    check(fail and fail[-1]["need"] == 9, f"spell_fail {fail[-1:]}: need = MP + 1")
    check(not any(mana.ok(ctx, "F1", "F5", now=t) for t in (2.0, 30.0, 120.0)), "no retry on a timer")
    hud["mp"][0] = 9
    check(mana.ok(ctx, "F1", "F5", now=121.0), "the HUD MP reached the need: pressed")
    acc = AccountSettings.from_dict(dict(AccountSettings().to_dict(), spell_mp={"F2:F6": 13}))
    check(acc.spell_mp == {"F2:F6": 13}, "learned costs are saved per character")


# ---------------------------------------------------------------- 2b. wizard: every installed skill runs
def test_wizard_skills():
    import time as _time
    real_sleep = _time.sleep
    try:
        _wizard_skills()
    finally:
        _time.sleep = real_sleep  # test_support.setup patches the shared time module


def _wizard_skills():
    import test_support as ts
    from lineage_auto.config.models import BuffSkillSetting, SupportSpell
    from lineage_auto.features import buff as bf
    spells = [SupportSpell(role="buff", icon="shield", page="F2", key="F6", target="self", repeat_sec=120.0),
              SupportSpell(role="buff", icon="winged_sword", page="F2", key="F7", target="party",
                           repeat_sec=120.0)]  # rc13.11: every 0 = by HP
    party = ts.Party([100, 100])
    feat, ctx, clock, events, rect = ts.setup(party, spells=spells)
    ts.run(feat, rect, 6)
    keys = {k for _p, k in party.keys}
    check({"F6", "F7"} <= keys, f"self buff F6 + member buff F7 pressed ({sorted(keys)})")
    party2 = ts.Party([100])
    feat2, ctx2, clock2, events2, rect2 = ts.setup(party2, spells=spells)
    ts.sp.party_bars.read_panel = lambda f: []  # no party panel read
    ts.run(feat2, rect2, 4)
    check(("F2", "F6") in party2.keys and any(e["kind"] == "skill_skip" and e["reason"] == "no_target"
                                              for e in events2),
          "no party panel: our own buff still goes out, the party buff says skill_skip no_target")
    wctx = Ctx("wizard")
    wctx.account.buff_skills["F9"] = BuffSkillSetting(enabled=True, skill_id="999", duration_sec=120)
    b = bf.BuffFeature(wctx, clock=lambda: 0.0, icon_present=lambda sid: True, cast_wait=0, cast_gap=0,
                       sleep=lambda s: None)
    wctx.account.support.enabled = False  # rc13.11.12: with support on the Support queue presses it (test_rc13_11_12)
    check(b.enabled_keys() == ["F9"], "a buff slot outside the allow-list (id 999) is pressed on its schedule")
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "session.py"), encoding="utf-8").read()
    check("skills_loaded" in src and 'reason="class_gate"' not in src and "class_gate" in src,
          "skills_loaded at start, attack slots of a wizard say class_gate")


# ---------------------------------------------------------------- 2c. knight = tank
def test_tank_order():
    from lineage_auto.features import tank
    wiz = (CHAR[0] + 120, CHAR[1] - 40)  # the crown
    near_wiz = (wiz[0] + 20, wiz[1])  # 1 step from the wizard, 6+ steps from us
    near_me = (CHAR[0] - 40, CHAR[1])  # 2 steps from us, 8 from the group
    check(round(tank.steps(near_wiz, wiz)) == 1 and tank.steps(near_me, wiz) >= 8 and tank.steps(near_wiz, CHAR) >= 6,
          "the setting of the unit test")
    check(tank.order([near_me, near_wiz], tank.group_points(wiz, []), CHAR)[0] == near_wiz,
          "the monster next to the wizard first, not the one next to the knight")
    check(tank.order([near_me, near_wiz], [], CHAR)[0] == near_me, "no group seen: nearest us")


class _PullEnv:
    def __init__(self, boxes, hp=100, moving=False, reach_at=1.0):
        self.t, self.bx, self.hp_, self.moving, self.reach_at = 0.0, list(boxes), hp, moving, reach_at
        self.mid, self.me, self.events, self.clicks, self.drags = (640.0, 380.0), [640.0, 380.0], [], [], []

    def boxes(self):
        return list(self.bx)

    def char(self):
        return tuple(self.me)

    def center(self):
        return self.mid

    def hp(self):
        return self.hp_

    def leader_moving(self):
        return self.moving

    def drag(self, p):
        self.drags.append(p)
        return True

    def click(self, p):
        self.clicks.append(p)
        self.me = [p[0], p[1]]  # walked back

    def sleep(self, s):
        self.t += s
        if self.drags and self.t >= self.reach_at and len(self.clicks) == 0:
            self.me = [self.bx[0][0] - 30, self.bx[0][1]]  # reached the monster

    def event(self, kind, **d):
        self.events.append(dict(d, kind=kind))

    def clock(self):
        return self.t


def test_tank_pull():
    from lineage_auto.features import tank
    mid = (640.0, 380.0)
    inside = (mid[0] + 10 * 20, mid[1])  # 10 steps
    far = (mid[0] + 24 * 20, mid[1])  # 24 steps
    env = _PullEnv([inside, far])
    check(tank.Pull(env, 20, 30).run() is None and not env.drags, "a monster within 20 steps: no pull")
    env = _PullEnv([far])
    out = tank.Pull(env, 20, 30).run()
    kinds = [e["kind"] for e in env.events]
    check(out == "hit" and env.drags == [far] and kinds == ["pull_start", "pull_hit", "pull_back"],
          f"nothing by the group: pull the 24-step one, hit once, back ({out}, {kinds})")
    check(env.events[0]["target_dist_group"] == 24.0, "pull_start {target_dist_group, steps}")
    env = _PullEnv([(mid[0] + 40 * 20, mid[1])])
    check(tank.Pull(env, 20, 30).run() is None, "past 30 steps: never")
    env = _PullEnv([far], hp=40)
    out = tank.Pull(env, 20, 30).run()
    check(out == "abort:hp" and any(e["kind"] == "pull_abort" and e["reason"] == "hp" for e in env.events),
          "HP < 50 %: pull_abort, back")
    env = _PullEnv([far], reach_at=99.0)
    orig = env.sleep

    def sleep(s):
        orig(s)
        if env.t > 0.5 and len(env.bx) == 1:
            env.bx.append((mid[0] + 60, mid[1]))  # a new monster by the group
    env.sleep = sleep
    out = tank.Pull(env, 20, 30).run()
    check(out == "abort:group_threat", f"a new monster near the group: pull_abort ({out})")


# ---------------------------------------------------------------- replay 002259
REC_B = os.path.join(ROOT, "records_game", "m6TSP63T", "20261204_002259_hunt")


def replay_002259():
    """Before (recorded) -> after (estimate): a fight that ran on with the attack cursor and no kill ('cap' /
    'switch' after > SELF_IDLE_SEC with kill_source none) is cut at the first attack_refresh - SELF_IDLE_SEC + a beat
    once self_active is calibrated, at the latest CLUSTER_CAP_SEC in a crowd."""
    path = os.path.join(REC_B, "events.jsonl")
    if not os.path.exists(path):
        print("   skip: 002259 not on this machine")
        return None
    ev = [json.loads(line) for line in open(path, encoding="utf-8")]
    ends = [e for e in ev if e["kind"] == "fight_end"]
    stuck = [e for e in ends if e.get("kill_source") == "none" and e.get("cursor_last") == "attack"]
    worst = [min(e["seconds"], cb.CLUSTER_CAP_SEC) if e in stuck else e["seconds"] for e in ends]
    best = [min(e["seconds"], cb.SELF_IDLE_SEC + 0.2) if e in stuck else e["seconds"] for e in ends]
    rows = {"max_fight_s": (max(e["seconds"] for e in ends), f"{max(best):.1f}-{max(worst):.1f}"),
            "cap": (sum(e["outcome"] == "cap" for e in ends), 0),
            "stuck_idle_s": (round(sum(e["seconds"] for e in stuck), 1),
                             f"{sum(min(e['seconds'], cb.SELF_IDLE_SEC + 0.2) for e in stuck):.1f}-"
                             f"{sum(min(e['seconds'], cb.CLUSTER_CAP_SEC) for e in stuck):.1f}"),
            "spell_press_mp_short": ("?", 0)}
    print(f"   002259 ({len(ends)} fights, {len(stuck)} with the attack cursor and no kill)")
    print(f"     {'':<22}{'before':>8}{'after':>12}")
    for k, (b, a) in rows.items():
        print(f"     {k:<22}{b!s:>8}{a!s:>12}")
    return rows, stuck


def test_replay_002259():
    out = replay_002259()
    if out:
        rows, stuck = out
        check(any(e["outcome"] == "cap" and e["seconds"] > 25 for e in stuck), "002259: the 25.4 s cap is there")
        check(rows["cap"][1] == 0, "after: no cap - the stuck fight drags again")


# ---------------------------------------------------------------- supplement: melee = sword (004836 prince)
REC_C = os.path.join(ROOT, "records_game", "mG1RN30H", "20261204_004836_hunt")


def _prince_tg(**scan):
    from lineage_auto.features.targeting import TargetingFeature
    ctx = Ctx("prince")
    for k, v in dict(dict(move_range=0, attack_range=9, attack_range_px=176, home_mode="leader"), **scan).items():
        setattr(ctx.account.scan, k, v)
    tg = TargetingFeature(ctx)
    tg.char = CHAR
    return ctx, tg


def test_sword_is_tank():
    for cls, weapon, want in (("prince", "", True), ("knight", "", True), ("elf", "sword", True),
                              ("elf", "", False), ("knight", "bow", False), ("wizard", "", False)):
        ctx, tg = _prince_tg()
        ctx.account.character_class, ctx.account.weapon = cls, weapon
        ctx.character = ctx.account.character
        check(tg.tank() == want, f"{cls} {weapon or 'class weapon'}: tank {want}")
    ctx, tg = _prince_tg()
    r = 176 * 1280 / 1280
    check(tgm.set_reach_px(9, 1280, ctx.account.scan, bow=False) == tgm.SWORD_MAX_PX and r > tgm.SWORD_MAX_PX,
          "a sword reach of 176 px is used as 120 px (only 'next to it')")
    ctx.account.scan.attack_range_px_learned = 91
    check(tgm.hand_reach_px(9, 1280, ctx.account.scan, bow=False) == tgm.SWORD_MAX_PX, "a sword reach is never learned")
    # the pick range = 20 steps around the group centre (the crown; else us)
    for d in (139, 218, 293):
        check(not tg.out_of_range((CHAR[0] + d, CHAR[1]), CHAR), f"004836: a box {d} px off is a target now")
    check(tg.out_of_range((CHAR[0] + 21 * 20, CHAR[1]), CHAR), "21 steps from us (no crown): not")
    tg.leader.point = (CHAR[0] + 300, CHAR[1] - tg.leader.bar_dy)  # the crown over the leader's bar
    # rc13.11.20: the pull trip on = the guard is R px around the leader + NEAR_FIRST_PX of us
    ctx.account.scan.melee_pull = True  # rc13.11.21: off by default
    check(tg.out_of_range((CHAR[0] + 21 * 20, CHAR[1]), CHAR) and not tg.out_of_range((CHAR[0] + 380, CHAR[1]), CHAR)
          and not tg.out_of_range((CHAR[0] + 140, CHAR[1]), CHAR), "pull on: R 100 px around the crown + 150 px of us")
    ctx.account.scan.melee_pull = False  # the rc13.10 20-step group guard
    check(not tg.out_of_range((CHAR[0] + 21 * 20, CHAR[1]), CHAR) and tg.out_of_range((CHAR[0] - 200, CHAR[1]), CHAR),
          "with the crown 15 steps east: measured from the crown")


def test_sword_walks():
    from test_attack_range import shifted, texture
    ctx = Ctx("prince")
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, 3.0
    ctx.account.health.use_skill = False
    img = texture()
    ctx.frames = [img] + [shifted(img, 40 * n, -20 * n) for n in range(1, 8)]
    point = (CHAR[0] + 111, CHAR[1])  # 004836 t 29: "4.0 steps walked at 111 px, button let go"
    tg = Tg(ctx, point)
    tg.ctx, tg.tank = ctx, (lambda: True)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    cf.engage(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    check(cf.last_outcome != "range_walk" and not ctx.recorder.kinds("range_walk")
          and not ctx.recorder.kinds("reach_learned"), f"a sword walks to its monster: {cf.last_outcome}, no range_walk")
    cf._learn_reach(111, now=1000.0)
    cf._learn_reach(111, now=1040.0)
    check(not ctx.account.scan.attack_range_px_learned, "no reach learned from a sword walk")


def test_leader_sword():
    from lineage_auto.features import exploration as ex, leader as ld
    ctx, tg = _prince_tg()
    check(tg.leader.wanted() and tg.leader.leash() == 8, "sword + home_mode leader + move_range 0: the crown is read")
    ctx.account.weapon = "bow"
    check(tg.leader.wanted(), "rc13.11.23: a bow with move_range 0 reads the crown too (it follows past leader_stop_px)")
    ctx.account.weapon = ""
    ctx.state["leader_lost"] = False
    feat = ex.ExplorationFeature(ctx)
    feat.targeting = tg
    feat.anchor_vec = lambda: (14 * 20.0, 0.0)  # 004836: 14 steps off the Start spot, crown never seen
    ctx.step_px = lambda rect: 20.0
    clicks = []
    feat._walk_click = lambda *a, **k: clicks.append(a)
    feat._anchor(ctx.rect(), CHAR)
    check(not clicks and ctx.recorder.kinds("anchor_skip"), "crown unseen, 14 steps off: no anchor walk (> 5)")
    check(ld.FOLLOW_SLACK and ex.ANCHOR_LEADER_MAX_STEPS == 5, "constants")


def test_ring_busy():
    from lineage_auto.features import ring_probe as rp_
    ctx = Ctx("prince")
    t = [100.0]
    ring = rp_.RingProbeFeature(ctx, clock=lambda: t[0])
    ring._last = 97.5
    check(ring.ready(), "2.5 s after a sweep: ready")
    ctx.state["cpu_pct"] = 92.0
    check(not ring.ready(), f"cpu 92 %: waits {rp_.COOLDOWN_BUSY} s")
    check(len(rp_.ring_points(*CHAR, 1280, 960, radii=rp_.RADII[:1])) == 8, "busy: the inner circle only (8 hovers)")


def test_no_mp_line():
    import cv2
    from lineage_auto import monsters
    from lineage_auto.vision import name_reader as nr
    f16 = os.path.join(REC_B, "f_00016.jpg")
    f100 = os.path.join(ROOT, "records_game", "20261124_183803_hunt", "f_00100.jpg")
    if not (os.path.exists(f16) and os.path.exists(f100)):
        print("   skip: 002259 / 183803 frames not here")
        return
    reader = nr.NameReader(monsters.for_real_map("fallen_blessed"), "chat")
    w = nr.KillWatcher(reader)
    lines = reader.chat_lines(cv2.imread(f16))
    w._prev = lines[:3]  # the MP line and the kill line are new
    w.update(cv2.imread(f16))
    check(w.no_mp == 1 and w.magic_fail == 0, f"002259 f_00016: one 'MP 부족' line, not a magic_fail ({w.no_mp}, "
                                                 f"{w.magic_fail})")
    w2 = nr.KillWatcher(reader)
    w2._prev = reader.chat_lines(cv2.imread(f100))[:3]
    w2.update(cv2.imread(f100))
    check(w2.magic_fail == 1 and w2.no_mp == 0, "183803 f_00100: '마법 사용: 실패' stays a magic_fail")
    from lineage_auto.features import mana
    ctx, hud, events = _mana_ctx(20)
    mana.ok(ctx, "F2", "F6", now=0.0)
    mana.chat_no_mp(ctx)
    fail = [e for e in events if e["kind"] == "spell_fail"]
    check(fail and fail[-1]["reason"] == "chat_no_mp" and fail[-1]["need"] == 21, f"chat -> spell_fail {fail[-1:]}")


def replay_004836(rec=None):
    """Before (recorded, rc13.9) -> after: every out_of_range_skip with a saved frame is re-judged with that frame's
    boxes and crown (party_screen) by the sword rule; the rest from the nearest screen px with the iso / screen ratio
    and us as the centre (no crown: the worst case). Gaps with boxes end at the first resolved skip + pick -> drag.
    range_walk: a sword never lets go (test_sword_walks). leader_seen: LeaderHome on every frame."""
    REC_C = rec or globals()["REC_C"]
    path = os.path.join(REC_C, "events.jsonl")
    if not os.path.exists(path):
        print(f"   skip: {os.path.basename(REC_C)} not on this machine")
        return None
    import cv2
    from lineage_auto.vision import party_screen
    ev = [json.loads(line) for line in open(path, encoding="utf-8")]
    frames = {f["file"]: f for f in (json.loads(line) for line in open(os.path.join(REC_C, "frames.jsonl"),
                                                                       encoding="utf-8"))}
    meta = json.load(open(os.path.join(REC_C, "meta.json"), encoding="utf-8"))
    summ = os.path.join(REC_C, "summary.json")
    duration = (json.load(open(summ, encoding="utf-8"))["duration_sec"] if os.path.exists(summ)
                else max(e["t"] for e in ev))  # a _live copy has no summary yet
    ctx, tg = _prince_tg(**{k: meta["scan"][k] for k in ("move_range", "attack_range", "attack_range_px",
                                                          "home_mode", "tank_guard_steps") if k in meta["scan"]})
    ctx.account.scan.melee_pull = False  # rc13.11.20: these replays measure the 20-step group guard (pull trip off)
    skips = [e for e in ev if e["kind"] == "out_of_range_skip"]
    ratios, judged = [], {}
    for e in skips:
        f = frames.get(e.get("frame"))
        img = cv2.imread(os.path.join(REC_C, e["frame"])) if f and os.path.exists(os.path.join(REC_C, e["frame"])) else None
        if img is None:
            continue
        char = tuple(f.get("char") or CHAR)
        tg.leader.point = party_screen.find(img, char)
        dropped = [h for h in f["hits"] if round(math.hypot(h[0] - char[0], h[1] - char[1])) in e["dists"]]
        for h in dropped:
            ratios.append(iso_dist(h, char) / max(1.0, math.hypot(h[0] - char[0], h[1] - char[1])))
        if dropped:
            judged[id(e)] = any(not tg.out_of_range(tuple(h), char) for h in dropped)
    ratio = statistics.median(ratios) if ratios else 1.0
    guard_px = ctx.account.scan.tank_guard_steps * 20

    def resolved(e):
        return judged[id(e)] if id(e) in judged else e["nearest"] * ratio <= guard_px

    after = [e for e in skips if not resolved(e)]
    picks = sorted(e["t"] - p["t"] for p in ev if p["kind"] == "target_pick"
                   for e in ev if e["kind"] == "drag_chat" and 0 <= e["t"] - p["t"] <= 3)
    to_drag = statistics.median(picks) if picks else 1.0
    frames_l = list(frames.values())
    before_m = hunt_metrics.metrics(ev, duration, frames=frames_l)
    box_t = sorted([e["t"] for e in ev if e["kind"] in ("idle_reason", "out_of_range_skip")]
                   + [f["t"] for f in frames_l if f.get("hits")])
    idle_after = 0.0
    for a, b, _o in hunt_metrics.gaps(ev, duration):
        if any(a <= t <= b for t in box_t):
            first = next((e["t"] for e in skips if a <= e["t"] <= b and resolved(e)), None)
            idle_after += (min(b, first + to_drag) if first is not None else b) - a
    # the crown, read the way the hunt reads it now (sword + move_range 0 + home_mode leader)
    from lineage_auto.features.leader import LeaderHome
    ctx.recorder = type(ctx.recorder)()
    lead = LeaderHome(ctx, clock=lambda: 0.0)
    seen = 0
    for name in sorted(frames):
        img = cv2.imread(os.path.join(REC_C, name)) if os.path.exists(os.path.join(REC_C, name)) else None
        if img is not None:
            lead.update(img, img.shape[1], minimap_on=True, char=CHAR)
            seen += lead.vec is not None
    rows = {"near_skips_left": sum(e["nearest"] <= 260 for e in after),
            "out_of_range_skip": (len(skips), len(after)),
            "idle_with_boxes_s": (before_m["idle_with_boxes_s"], round(idle_after, 1)),
            "range_walk": (sum(e["kind"] == "range_walk" for e in ev), 0),
            "reach_learned": (sum(e["kind"] == "reach_learned" for e in ev), 0),
            "leader_seen": (sum(e["kind"] == "leader_seen" for e in ev), len(ctx.recorder.kinds("leader_seen"))),
            "frames_with_crown": ("-", f"{seen}/{len(frames)}"),
            "cap_attack_cursor": (sum(e["kind"] == "fight_end" and e["outcome"] == "cap" and e.get("cursor_last") == "attack"
                                      for e in ev), "-")}
    print(f"   {os.path.basename(REC_C)} ({len(judged)} skips judged on their frame, iso / screen {ratio:.2f}, pick -> drag {to_drag:.2f} s)")
    print(f"     {'':<22}{'before':>8}{'after':>10}")
    for k, v in rows.items():
        if isinstance(v, tuple):
            print(f"     {k:<22}{v[0]!s:>8}{v[1]!s:>10}")
    return rows


def test_replay_004836():
    rows = replay_004836()
    if rows:
        # the skips left: boxes 278-380 screen px from us without a crown read (~420-570 iso px), and 2 with the
        # leader's feet at y 188-195 and the box at y 526-542 (> 20 steps from the group)
        check(rows["out_of_range_skip"][1] <= 0.35 * rows["out_of_range_skip"][0],
              "skips left = boxes past 20 steps of the group (278-380 screen px = 420-570 iso)")
        check(rows["leader_seen"][1] > 0, "leader_seen > 0")
        check(rows["idle_with_boxes_s"][1] < 0.5 * rows["idle_with_boxes_s"][0], "idle_with_boxes at least halved")


def test_sword_refresh():
    """010541: a sword fight standing still with the attack cursor -> drag again after SELF_IDLE_SEC (not a 15 s cap)."""
    from test_attack_range import texture
    from lineage_auto.features.self_active import SelfActive
    ctx = Ctx("prince")
    ctx.account.scan.move_range, ctx.account.scan.melee_max_sec = 0, 3.0
    ctx.account.health.use_skill = False
    ctx.frames = [texture()]
    sa = SelfActive()
    sa.attack, sa.all = [20.0] * 60, [0.5] * 20  # calibrated in earlier fights (a full history)
    ctx.state["self_active"] = sa
    point = (CHAR[0] + 50, CHAR[1])
    tg = Tg(ctx, point)
    tg.ctx, tg.tank = ctx, (lambda: True)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    cf.engage(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    ev = ctx.recorder.kinds("attack_refresh")
    check(ev and ev[0]["why"] == "self_idle" and ev[0]["idle_s"] >= cb.SELF_IDLE_SEC,
          f"sword standing still: attack_refresh ({len(ev)}, {cf.last_outcome})")


def test_replay_010541():
    rows = replay_004836(os.path.join(ROOT, "records_game", "mG1RN30H", "20261204_010541_hunt_live"))
    if rows:  # events only (no frames in the _live copy): every skip judged from its screen px, us as the centre
        check(rows["out_of_range_skip"][1] <= 0.35 * rows["out_of_range_skip"][0], "010541: skips past 20 steps only")


TESTS = [test_reach, test_learning, test_measure_by_hand, test_dragged_beat_no_wait, test_replay,
         test_self_active, test_attack_refresh, test_crowd, test_mana, test_wizard_skills, test_tank_order,
         test_tank_pull, test_replay_002259, test_sword_is_tank, test_sword_walks, test_leader_sword, test_ring_busy,
         test_no_mp_line, test_replay_004836, test_sword_refresh, test_replay_010541]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.10 tests OK")
