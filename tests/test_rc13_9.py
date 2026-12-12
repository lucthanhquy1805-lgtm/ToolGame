"""rc13.9: no more frozen fights, nearest first, never drop a living monster, follow the leader, sane bow reach.

Evidence (records_game/): 20261203_024358_hunt (elf, night, no minimap), 20261203_055832_hunt (prince / knight
with a bow), 20261203_201446_hunt (elf, 14.3 s on a 249 px lock while a monster stood at 101 px; bow measured
487 px; MP 6/139 the whole hunt - not on the dev machine, its cases are rebuilt here as units).

1. targets nearest first, no 'far' rule (rc13.8, re-checked)
2. probe ground + a box within REANCHOR_PX = reanchor, never "gone" (rc13.8, re-checked)
3. switch_rule: near_threat (101 px vs a 249 px lock), stall (6 s far / 10 s any), hit (-10 % HP, box <= 80 px);
   engage_ranged leaves a 249 px lock for a confirmed monster at 101 px within ~1 s
4. bow reach: (rc13.10 reverted the 487 -> 260 rule and the 300 px pick cap)
5. home = the leader; past move_range + 2 -> leader_follow; a walking leader is followed; odometry <= 5 s
6. a wizard never runs the fight code (no drag_to_chat / target_pick)
7. MP < 10 % for 30 s -> state mp_out + event mp_low; missed_near hard case
8. replays 024358 / 055832: before / after table
Run: python tests/test_rc13_9.py
"""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_rc13_8 as r8  # noqa: E402
from test_attack_range import CHAR, Ctx, check  # noqa: E402
from test_rc13_6 import PathTg, texture  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat as cb, leader as ld, survival as sv, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import in_self  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.runtime.session import AccountSession, MISSED_NEAR_PX  # noqa: E402


def at(px):
    return (CHAR[0] + px, CHAR[1])


# ---------------------------------------------------------------- 1 + 2: rc13.8, still true
def test_kept_from_rc13_8():
    r8.test_near_first()
    r8.test_hover_cache()
    r8.test_reanchor()
    r8.test_ground_check_points()


# ---------------------------------------------------------------- 3. switch rules
def test_switch_rule():
    lock = at(249)
    check(cb.switch_rule(CHAR, lock, [at(101)], 1.0, 0)[0] == "near_threat",
          "201446: a monster at 101 px, lock at 249 px -> near_threat at once")
    check(cb.switch_rule(CHAR, at(115), [at(101)], 1.0, 0) is None,
          "rc13.11.8 B2: a lock within 120 px (near itself) is not left for a threat")
    check(cb.switch_rule(CHAR, at(190), [at(101)], 1.0, 0)[0] == "near_threat",
          "rc13.11.8 B2: a 190 px lock is left for a box within 120 px")
    check(cb.switch_rule(CHAR, at(190), [at(101)], 1.0, 0, quiet=True)[0] == "near_threat",
          "rc13.11.10: a box within 120 px of us is taken even within 6 s of the last switch")
    leader = at(-300)
    check(cb.switch_rule(CHAR, lock, [(leader[0] + 60, leader[1])], 1.0, 0, leader)[0] == "near_threat",
          "a monster on the leader (<= 120 px) counts too")
    # rc13.11.8 B2: a box within 120 px is near_threat for any lock past 120 px - the stall / hit cases keep out of it
    check(cb.switch_rule(CHAR, at(300), [at(150)], 5.9, 0) is None, "a 300 px lock: no stall before 6 s")
    check(cb.switch_rule(CHAR, at(300), [at(150)], 6.0, 0)[0] == "stall", "a 300 px lock at 6 s, a box at 150 -> stall")
    check(cb.switch_rule(CHAR, at(300), [at(185)], 6.0, 0) is None, "the other box must be <= 0.6 x the lock")
    check(cb.switch_rule(CHAR, at(115), [at(60)], 9.9, 0) is None, "a near lock: no stall before 10 s")
    check(cb.switch_rule(CHAR, at(115), [at(60)], 10.0, 0)[0] == "stall", "any lock at 10 s -> stall")
    check(cb.switch_rule(CHAR, at(115), [at(60)], 1.0, 10)[0] == "hit", "HP -10 % in 2 s, a box at 60 px -> hit")
    check(cb.switch_rule(CHAR, at(115), [at(60)], 1.0, 9) is None, "HP -9 %: no hit switch")
    check(cb.switch_rule(CHAR, at(115), [at(90)], 1.0, 30) is None, "the hitter must be within 80 px")


class ThreatTg(PathTg):
    """The 249 px lock never dies; a second monster stands at 101 px and hovers as a monster."""

    def __init__(self, ctx, path, threat, confirm=True):
        super().__init__(ctx, path)
        self.threat, self.confirm, self.next_points, self.probed = threat, confirm, None, []

    def track_current(self, rect, anchor, char=None, **_k):
        out = super().track_current(rect, anchor, char)
        self.last_monsters = [self.threat, self.point]  # nearest first
        return out

    def probe(self, points, rect):
        self.probed.append(list(points))
        return object() if self.confirm else None


def threat_fight(confirm, cap=3.0):
    ctx = Ctx("elf")
    ctx.account.scan.move_range = 0
    ctx.frames = [texture()]
    tg = ThreatTg(ctx, [(0.0, at(249))], at(101), confirm)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._brake = lambda *a: None
    old = cb.RANGED_CAP_BOW_SEC
    cb.RANGED_CAP_BOW_SEC = cap
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    try:
        p = at(249)
        cf.engage_ranged(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR)
    finally:
        cb.RANGED_CAP_BOW_SEC = old
    return ctx, tg, ctx.recorder.kinds("fight_end")[-1]


def test_near_threat_fight():
    ctx, tg, end = threat_fight(True)
    sw = ctx.recorder.kinds("near_threat_switch")
    print(f"   {end['outcome']} after {end['seconds']} s, {sw}")
    check(end["outcome"] == "switch" and end["seconds"] <= cb.SWITCH_CHECK_SEC + 0.6,
          f"the 249 px lock is left within ~1 s ({end['seconds']} s)")
    check(sw and sw[-1]["from_dist"] == 249 and sw[-1]["to_dist"] == 101, "event near_threat_switch {from, to}")
    # rc13.11.9 A4: the old lock is no longer blocked - it is remembered as wounded and taken back later
    check(tg.next_points == [at(101)] and at(249) not in tg.blocked, "next = the threat, the old lock not blocked")
    ctx, tg, end = threat_fight(False, cap=2.5)
    check(end["outcome"] != "switch", "a box that hovers as no monster (a party member) is no threat")


# ---------------------------------------------------------------- 4. bow reach
def test_bow_reach():
    scan = AccountSettings(character_class="elf").scan
    scan.attack_range, scan.attack_range_px = 24, 487
    # rc13.10 reverted rc13.9's sanity cap: the measured 487 px is the reach (test_rc13_10)
    check(round(tgm.hand_reach_px(24, 1280, scan)) == 487, "rc13.10: a bow measured 487 px keeps 487 px")
    from lineage_auto.ui.i18n import I18N as STRINGS
    check(all("warn_mp_out" in STRINGS[lang] for lang in STRINGS), "the red 'Hết MP' line exists in every language")


# ---------------------------------------------------------------- 5. the leader
def leader_ctx(move_range=4):
    acc = AccountSettings(character_class="elf")
    acc.scan.move_range = move_range
    acc.scan.home_mode = "leader"
    return types.SimpleNamespace(account=acc, state={}, recorder=None, log=lambda m: None)


def test_leader():
    r8.test_leader_far()
    r8.test_leader_follow_beat()
    r8.test_leader_stale()
    clock = [0.0]
    lead = ld.LeaderHome(leader_ctx(), clock=lambda: clock[0])
    lead.seen, lead.vec, lead._seen_t = True, (3.0 * 2.3, 0.0), 0.0
    check(lead.follow() is None, "3 steps, standing leader: hunt on")
    lead.world, lead._walk = (1, (0.0, 0.0)), None
    lead.moving = lead._moving_now(0.0)
    lead.world = (1, (1.5 * 2.3, 0.0))
    lead.moving = lead._moving_now(0.5)
    lead.world = (1, (3.0 * 2.3, 0.0))  # rc13.11.31: 69 px one way in 1 s > scan.leader_move_px 60
    clock[0] = 1.0
    lead.moving = lead._moving_now(1.0)
    check(lead.moving, "3 steps one way in 1 s = the leader walks")
    check(round(lead.follow()) == 3, "a walking leader 3 steps away is followed (past ARRIVE_STEPS)")
    lead.vec = (1.5 * 2.3, 0.0)
    check(lead.follow() is None, "within ARRIVE_STEPS: no follow")
    check(ld.ODO_MAX_SEC == 5.0, "the odometry carries the crown 5 s at most")
    src = open(os.path.join(ROOT, "lineage_auto", "features", "leader.py"), encoding="utf-8").read()
    check("now - self._last[1] <= ODO_MAX_SEC" in src, "the odometry fallback checks the time of the last read")


def test_leader_odometry_cap():
    clock = [0.0]
    ctx = leader_ctx()
    lead = ld.LeaderHome(ctx, clock=lambda: clock[0])
    odo = types.SimpleNamespace(pos=(0.0, 0.0), epoch=1)
    lead.seen, lead._seen_t = True, 0.0
    lead.world, lead._last = (1, (20.0, 0.0)), ((20.0, 0.0), 0.0, (1, (0.0, 0.0)))
    ld.party_minimap.self_is_leader = lambda f: False
    ld.party_minimap.read = lambda f: None
    ld.party_screen.find = lambda f, c=None: None
    frame = texture()
    clock[0] = 4.0
    lead.update(frame, 1280, odo=odo, char=CHAR)
    check(lead.src == "odometry", f"4 s after the last read the odometry carries it ({lead.src})")
    clock[0] = 6.0
    lead.update(frame, 1280, odo=odo, char=CHAR)
    check(lead.vec is None, "6 s after: no odometry guess (lost after LOST_SEC: stand)")


# ---------------------------------------------------------------- 6. the wizard
def test_wizard_no_fight():
    acc = AccountSettings(character_class="wizard")
    check(not AccountSession.attacks(types.SimpleNamespace(account=acc)), "a wizard never runs the fight code")
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "session.py"), encoding="utf-8").read()
    beat = src[src.index("if not self.attacks():"):src.index("if self._leader_return(rect):")]
    check("continue" in beat and "engage" not in beat and "acquire" not in beat,
          "the wizard beat ends before acquire / engage (no target_pick, no drag_to_chat)")


# ---------------------------------------------------------------- 7. MP and missed_near
def test_mp_out_and_missed_near():
    evs = []
    rec = types.SimpleNamespace(count=lambda k, n=1: None, event=lambda k, **d: evs.append((k, d)))
    h = types.SimpleNamespace(ctx=types.SimpleNamespace(state={}, recorder=rec), _mp_low_t=None, log=lambda m: None)
    sv.HealthFeature._mp_watch(h, 6, now=0.0)
    sv.HealthFeature._mp_watch(h, 6, now=29.0)
    check(not h.ctx.state.get("mp_out"), "29 s under 10 %: not yet")
    sv.HealthFeature._mp_watch(h, 5, now=30.5)
    check(h.ctx.state["mp_out"] and evs and evs[-1][0] == "mp_low", "30 s under 10 % -> mp_out + event mp_low")
    sv.HealthFeature._mp_watch(h, 50, now=31.0)
    check(not h.ctx.state["mp_out"], "MP back: the line goes")
    saved = []
    fake = types.SimpleNamespace(
        targeting=types.SimpleNamespace(last_monsters=[at(200)]),
        ctx=types.SimpleNamespace(hard_case=lambda rect, p, kind, src: saved.append((p, kind))))
    fake._nearest_box = lambda char: AccountSession._nearest_box(fake, char)
    AccountSession._missed_near(fake, None, CHAR, True, now=100.0)
    check(saved == [(CHAR, "missed_near")], f"HP falling, no box within {MISSED_NEAR_PX} px -> hard case")
    AccountSession._missed_near(fake, None, CHAR, True, now=101.0)
    check(len(saved) == 1, "at most one every 10 s")
    fake.targeting.last_monsters = [at(100)]
    AccountSession._missed_near(fake, None, CHAR, True, now=200.0)
    check(len(saved) == 1, "a box within 150 px: the model saw it")


# ---------------------------------------------------------------- 8. replays
def _long_fights(rec):
    """fights_over_8s / max_fight_s as recorded, and as rc13.9's switch rules would have cut them: for each fight,
    the first saved frame where switch_rule fires on the frame's boxes (an estimate - the frames are 1-3 s apart and
    the hover check that rejects a party member cannot be replayed, so 'after' is a lower bound)."""
    ev = r8.events(rec)
    frames = [json.loads(line) for line in open(os.path.join(rec, "frames.jsonl"), encoding="utf-8")]
    before, after, reasons = [], [], {}
    for e in ev:
        if e["kind"] != "fight_end":
            continue
        start, end, a = e["t"] - e["seconds"], e["t"], e.get("anchor")
        cut = e["seconds"]
        if a:
            for f in frames:
                if not start <= f["t"] <= end:
                    continue
                char = tuple(f.get("char") or CHAR)
                others = [tuple(h) for h in f.get("hits") or () if math.hypot(h[0] - a[0], h[1] - a[1]) > 32
                          and not in_self(h, char)]
                rule = cb.switch_rule(char, a, others, f["t"] - start, 0)
                if rule:
                    cut = min(cut, max(f["t"] - start, cb.SWITCH_CHECK_SEC))
                    reasons[rule[0]] = reasons.get(rule[0], 0) + 1
                    break
        before.append(e["seconds"])
        after.append(cut)
    return before, after, reasons


def test_replays():
    rows = {}
    for rec, name in ((r8.REC_A, "024358 elf night"), (r8.REC_B, "055832 bow")):
        base = r8._table(rec, name)
        if not base:
            continue
        before, after, reasons = _long_fights(rec)
        over = (sum(s > 8 for s in before), sum(s > 8 for s in after))
        print(f"     {'fights_over_8s':<22}{over[0]:>8}{over[1]:>8}   (switch estimate {reasons})")
        print(f"     {'max_fight_s':<22}{max(before):>8.1f}{max(after):>8.1f}")
        rows[name] = dict(base, over=over, max=(max(before), max(after)))
        check(over[1] <= over[0], f"{name}: no more long fights than before")
    b = rows.get("055832 bow")
    if b:
        check(1 - b["gone_after"] / max(1, b["gone"]) >= 0.7, "055832: 'gone' -70 % or more")
    m = hunt_metrics.metrics(r8.events(r8.REC_B), 900.8) if b else None
    if m:
        print(f"   055832 summary: fights_over_8s {m['fights_over_8s']} max_fight_s {m['max_fight_s']} "
              f"switch_reasons {m['switch_reasons']}")
        check({"near_threat", "stall", "hit", "approach", "leader"} == set(m["switch_reasons"]), "summary switch_reasons")


TESTS = [test_kept_from_rc13_8, test_switch_rule, test_near_threat_fight, test_bow_reach, test_leader,
         test_leader_odometry_cap, test_wizard_no_fight, test_mp_out_and_missed_near, test_replays]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.9 tests OK")
