"""rc13.8: nearest first, never drop a living monster, follow the leader, detect at night.

Evidence (rc13.7 run on the game PC, records_game/):
- 20261203_024358_hunt (elf 마도활, night, no minimap, 664 s): 44 kills, 19 of 72 fights ended "gone" after 3.7 s,
  40 of 49 target_picks were the FARTHEST box in reach (154-396 px, one pick at 356 px with boxes at 183/235/296),
  fight 320 px input at night, leader 8.0 steps away for 200 s and never followed.
- 20261203_055832_hunt (knight / bow, day, 900 s): 60 kills, 40 of 99 fights ended "gone" after 2.4 s, 23 of them
  within 3 s of a lock_move (the monster walked out from under the probe), 20 reach_steps toward boxes 441-625 px.

1. targets nearest first, no 'far' rule left
2. the probe reading ground + a box within REANCHOR_PX = reanchor, never "gone"
3. home = the leader: past move_range + FOLLOW_SLACK steps the hunt stops and follows (leader_follow)
4. the bow reach is the measured px (rc13.10: no pick cap any more)
5. replay 024358 / 055832: the before / after table
Run: python tests/test_rc13_8.py
"""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from test_rc13_6 import bow_fight  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat as cb, leader as ld, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.runtime.session import AccountSession  # noqa: E402

RG = os.path.join(ROOT, "records_game")
REC_A = os.path.join(RG, "20261203_024358_hunt")  # elf, night, no minimap
REC_B = os.path.join(RG, "20261203_055832_hunt")  # knight / bow, day


def events(rec):
    path = os.path.join(rec, "events.jsonl")
    if not os.path.exists(path):
        return []
    return [json.loads(line) for line in open(path, encoding="utf-8")]


# ---------------------------------------------------------------- 1. nearest first
def test_near_first():
    hits = [(CHAR[0] + 290, CHAR[1]), (CHAR[0] + 100, CHAR[1]), (CHAR[0] + 200, CHAR[1])]
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.scan.attack_range = 0, 20
    ctx.account.scan.attack_range_px, ctx.account.scan.max_probe_points = 350, 5
    ctx.recorder = None
    tg = TargetingFeature(ctx)
    tg._detect = lambda rect, char, r, wait=0.0: (None, list(hits), [], [], 0.0)
    pts, _ = tg.candidates(ctx.rect(), CHAR)
    dists = [round(math.hypot(p[0] - CHAR[0], p[1] - CHAR[1])) for p in pts]
    print(f"   candidates: {dists}")
    check(dists == sorted(dists) and dists[0] == 100, f"targets nearest first ({dists})")
    check(not hasattr(tg, "far_first") and not hasattr(tgm, "far_first"), "the rc13.6 'far' rule is gone")
    check(tg.pick_order(list(hits), CHAR)[0] == hits[1], "pick_order: nearest first")


def test_hover_cache():
    """A box hovered without the attack cursor is skipped for scan.miss_ttl, next to the character too
    (024358: 1151 hovers that were no monster, most of them 80-90 px away = corpses and party members)."""
    ctx = Ctx("elf")
    ctx.account.scan.move_range, ctx.account.scan.attack_range_px = 0, 350
    ctx.recorder = None
    tg = TargetingFeature(ctx)
    near = (CHAR[0] + 85, CHAR[1])
    tg._detect = lambda rect, char, r, wait=0.0: (None, [near], [], [], 0.0)
    check(tg.candidates(ctx.rect(), CHAR)[0] == [near], "the box is a candidate")
    tg._note_miss(near)
    check(tg.candidates(ctx.rect(), CHAR)[0] == [], "hovered as no monster: not hovered again for miss_ttl")
    check(tgm.MISS_RADIUS == 20, "the cache is +-20 px")


# ---------------------------------------------------------------- 2. never drop a living monster
def test_reanchor():
    """ground at the lock while a box stands within REANCHOR_PX: the fight follows it, it does not end."""
    p = (CHAR[0] + 150, CHAR[1])
    t0 = cb.time.time()
    ctx, cf, end = bow_fight([(0.0, p)], 2.0, cursor=lambda: "sword" if cb.time.time() - t0 < 0.6 else "ground")
    print(f"   box still there, cursor ground: {end['outcome']} after {end['seconds']} s")
    check(end["outcome"] == "cap", "a box within 120 px of the anchor = the monster is alive, keep fighting")
    # and with the box gone as well, the fight ends - after the GONE_HOLD_SEC hold, not on the first ground read
    t0 = cb.time.time()
    ctx, cf, end = bow_fight([(0.0, p)], 4.0, gone_at=0.6,
                             cursor=lambda: "sword" if cb.time.time() - t0 < 0.6 else "ground")
    print(f"   box gone too: {end['outcome']} after {end['seconds']} s")
    check(end["outcome"] in ("gone", "vanished") and end["seconds"] >= 0.6 + cb.GONE_HOLD_SEC - 0.3,
          f"no box and ground everywhere for {cb.GONE_HOLD_SEC} s: gone ({end['seconds']} s)")


def test_ground_check_points():
    """_ground_check probes the new anchor, the old one and the point the lock was heading for."""
    ctx = Ctx("elf")
    anchor = (CHAR[0] + 150, CHAR[1])
    tg = Tg(ctx, anchor)
    tg.last_monsters = []
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._dragged, cf._lock_hist = (1, 1), [(anchor[0] - 30, anchor[1]), anchor]
    moved = (anchor[0] + 20, anchor[1])
    cf._reanchor = lambda rect, a, *_r: (setattr(cf, "_probe_to", moved), moved)[1]
    probed = []
    cf._probe_at = lambda rect, p: (probed.append(tuple(p)), "ground")[1]
    kind = cf._ground_check(ctx.rect(), anchor, cb.time.time())
    print(f"   probed {probed} -> {kind}")
    check(probed[0] == moved and (anchor[0] + 30, anchor[1]) in probed,
          f"the new anchor and the predicted point are probed ({probed})")
    check(kind == "alive" and cf._probe_to == moved, "a box was found: the fight follows it, no 'gone'")
    # nothing anywhere: the first read only starts the clock
    cf._reanchor = lambda rect, a, *_r: None
    now = cb.time.time()
    check(cf._ground_check(ctx.rect(), anchor, now) is None, "the first ground read alone is not 'gone'")
    check(cf._ground_check(ctx.rect(), anchor, now + cb.GONE_HOLD_SEC + 0.1) == "ground",
          f"ground everywhere for {cb.GONE_HOLD_SEC} s: gone")


def test_switch_window():
    """A monster that hits us takes the lock's place only in the first half of the expected kill."""
    # rc13.9: replaced by combat.switch_rule (near_threat / stall / hit), tests/test_rc13_9.py
    check(cb.switch_rule(CHAR, (CHAR[0] + 110, CHAR[1]), [(CHAR[0] + 70, CHAR[1])], 1.0, 0) is None,
          "no switch without a rule (the lock is killed first; rc13.11.8: a lock within 120 px)")


# ---------------------------------------------------------------- 3. follow the leader
def test_leader_far():
    acc = AccountSettings(character_class="elf")
    acc.scan.move_range = 4
    ctx = types.SimpleNamespace(account=acc, state={}, recorder=None, log=lambda m: None)
    lead = ld.LeaderHome(ctx)
    lead.seen, lead.vec = True, (6.0 * 2.3, 0.0)  # 6 steps at the default step_mm
    check(lead.far() is None, "6 steps <= move_range 4 + FOLLOW_SLACK 2: hunt on")
    lead.vec = (9.0 * 2.3, 0.0)
    check(round(lead.far()) == 9, f"9 steps > 4 + 2: follow ({lead.far()})")
    check(ld.FOLLOW_SLACK == 2.0, "the slack is 2 steps")


def follow_fake(acc, steps, walked, events_):
    """rc13.11.23: a session double for AccountSession._leader_return with a REAL LeaderHome seen ``steps`` away
    (screen) for longer than leader.FOLLOW_AFTER_SEC; _follow_walk records instead of clicking."""
    import time as _t
    from lineage_auto.runtime.session import AccountSession
    rec = types.SimpleNamespace(count=lambda k, n=1: None, event=lambda k, **d: events_.append((k, d)))
    ctx = types.SimpleNamespace(account=acc, state={}, recorder=rec, log=lambda m: None, sleep=lambda t: None)
    lead = ld.LeaderHome(ctx, clock=_t.monotonic)
    lead.seen, lead._seen_t, lead.src, lead.vec = True, _t.monotonic(), "screen", (steps * 2.3, 0.0)
    lead._far_since = _t.monotonic() - ld.FOLLOW_AFTER_SEC - 0.1
    fake = types.SimpleNamespace(account=acc, ctx=ctx, lure=types.SimpleNamespace(active=False),
                                 targeting=types.SimpleNamespace(leader=lead),
                                 _follow_walk=lambda r, lead: walked.append(1) or 1)
    fake._follow_log = lambda *a, **k: AccountSession._follow_log(fake, *a, **k)
    rect = types.SimpleNamespace(w=1280, h=960)
    return fake, lead, rect, AccountSession


def test_leader_follow_beat():
    """The beat stops hunting and walks to the crown - for every hand class (rc13.11.23: after FOLLOW_AFTER_SEC far)."""
    events_ = []
    walked = []
    acc = AccountSettings(character_class="elf")
    acc.scan.move_range = 8
    fake, lead, rect, AccountSession = follow_fake(acc, 11.0, walked, events_)
    check(AccountSession._leader_return(fake, rect) and walked, "an elf 11 steps off the crown walks back")
    follow = [d for k, d in events_ if k == "leader_follow"]
    check(follow and follow[-1]["dist"] == 11.0 and follow[-1]["src"] == "screen"
          and follow[-1]["during_fight"] is False, f"event leader_follow {follow}")


def test_leader_stale():
    """The same distance for STALE_SEC while the odometry walked = leader_stale (024358: 8.0 steps for 200 s)."""
    evs = []
    acc = AccountSettings(character_class="elf")
    acc.scan.move_range = 4
    rec = types.SimpleNamespace(count=lambda k, n=1: None, event=lambda k, **d: evs.append((k, d)))
    ctx = types.SimpleNamespace(account=acc, state={}, recorder=rec, log=lambda m: None)
    lead = ld.LeaderHome(ctx)
    vec = (8.0 * 2.3, 0.0)
    odo = types.SimpleNamespace(pos=(0.0, 0.0), epoch=1)
    lead._check_stale(vec, odo, 0.0)
    odo = types.SimpleNamespace(pos=(10.0, 0.0), epoch=1)  # ~4 steps walked
    lead._check_stale(vec, odo, ld.STALE_SEC + 1.0)
    stale = [d for k, d in evs if k == "leader_stale"]
    print(f"   leader_stale {stale}")
    check(stale and stale[-1]["steps"] == 8.0 and lead.stale_s >= ld.STALE_SEC, "leader_stale after 10 s")


# ---------------------------------------------------------------- 4. the bow reach
def test_bow_reach():
    scan = AccountSettings(character_class="elf").scan
    scan.attack_range = 20
    check(round(tgm.hand_reach_px(20, 1280, scan)) == tgm.BOW_REACH_PX, "nothing measured: a bow is 260 px")
    check(round(tgm.hand_reach_px(20, 1280, scan, bow=False)) == tgm.SWORD_REACH_PX, "a sword is 90 px")
    scan.attack_range_px = 300  # rc13.9: a bow measured past 320 px is a bad measure (test_rc13_9)
    check(round(tgm.hand_reach_px(20, 1280, scan)) == 300, "measured px, never steps x 20")
    ctx = Ctx("elf")
    ctx.account.scan.attack_range, ctx.account.scan.attack_range_px = 20, 300
    tg = Tg(ctx, (CHAR[0] + 100, CHAR[1]))
    check(not tg.in_hand_reach((CHAR[0] + 350, CHAR[1]), CHAR), "a bow picks nothing past 300 x 1.15 px")
    check(tg.in_hand_reach((CHAR[0] + 380, CHAR[1]), CHAR, keep=True), "a lock is kept to x REACH_KEEP")


# ---------------------------------------------------------------- 5. the replays
def _table(rec, name):
    ev = events(rec)
    if not ev:
        print(f"   skip: {name} not on this machine")
        return None
    ends = [e for e in ev if e["kind"] == "fight_end"]
    gone = [e for e in ends if e["outcome"] in ("gone", "vanished")]
    moves = sorted(e["t"] for e in ev if e["kind"] == "lock_move")
    # after: a "gone" whose lock moved in the 3 s before it, or that had a box within REANCHOR_PX of the anchor,
    # is a reanchor now - the fight goes on
    frames = [json.loads(line) for line in open(os.path.join(rec, "frames.jsonl"), encoding="utf-8")]

    def reanchors(end):
        """Would rc13.8 have followed the monster instead of ending this fight? The lock moved just before, or
        a box of the nearest saved frame stands within REANCHOR_PX of the anchor."""
        t, a = end["t"], end.get("anchor")
        if any(t - 3.0 <= m <= t for m in moves):
            return True
        if not a:
            return False
        near_frame = min(frames, key=lambda f: abs(f["t"] - t), default=None)
        if near_frame is None or abs(near_frame["t"] - t) > 2.0:
            return False
        return any(math.hypot(h[0] - a[0], h[1] - a[1]) <= cb.REANCHOR_PX for h in near_frame.get("hits") or ())
    kept = [e for e in gone if reanchors(e)]
    picks = [e for e in ev if e["kind"] == "target_pick"]
    far = [e for e in picks if e.get("rule") == "far"]
    far_after = [e for e in far if e.get("dist", 0) <= 300 and e.get("rank") == 0]  # rc13.8's 300 px pick cap
    steps = [e for e in ev if e["kind"] == "reach_step"]
    far_steps = [e for e in steps if (e.get("from_dist") or 0) > 360]
    lead = [e for e in ev if e["kind"] == "leader_steps" and e.get("steps") is not None]
    stale, run_t, run_v = 0.0, None, None
    for e in lead:
        if run_v is None or abs(e["steps"] - run_v) > 0.3:
            run_v, run_t = e["steps"], e["t"]
        elif e["t"] - run_t >= ld.STALE_SEC:
            stale += e["t"] - run_t
            run_t = e["t"]
    print(f"   {name}: {len(ends)} fights")
    print(f"     {'gone':<22}{len(gone):>8}{len(gone) - len(kept):>8}   (-{100 * len(kept) / max(1, len(gone)):.0f} %)")
    print(f"     {'far picks':<22}{len(far):>8}{len(far_after):>8}")
    print(f"     {'reach_step > 360 px':<22}{len(far_steps):>8}{0:>8}")
    print(f"     {'leader_stale_s':<22}{stale:>8.0f}{0:>8}")
    return {"fights": len(ends), "gone": len(gone), "gone_after": len(gone) - len(kept),
            "far": len(far), "far_after": len(far_after), "steps_far": len(far_steps), "stale_s": round(stale, 1)}


def test_replays():
    print("     metric                   before   after")
    a = _table(REC_A, "024358 elf night")
    b = _table(REC_B, "055832 knight bow")
    if b:
        # §1's target: the 'gone' endings of 055832 drop by 70 % or more
        drop = 1 - b["gone_after"] / max(1, b["gone"])
        print(f"   055832 'gone' {b['gone']} -> {b['gone_after']} ({100 * drop:.0f} % fewer)")
        check(drop >= 0.7, f"055832: 70 % or more of the 'gone' endings were a monster still there ({drop:.2f})")
        check(b["far_after"] == 0, "no 'far' pick is possible any more (nearest first + the 300 px cap)")
        check(b["steps_far"] == 20, "055832 recorded 20 reach_steps past 360 px - rc13.8 refuses every one")
    if a:
        check(a["far_after"] == 0, "024358: the 40 'far' picks are gone")
    if a and b:
        metrics = hunt_metrics.metrics(events(REC_B), 900.8)
        print(f"   055832 metrics: near_first_pct {metrics['near_first_pct']} leader_follow_n "
              f"{metrics['leader_follow_n']} leader_dist_p90 {metrics['leader_dist_p90']} "
              f"reanchors {metrics['reanchors']}")


TESTS = [test_near_first, test_hover_cache, test_reanchor, test_ground_check_points, test_switch_window,
         test_leader_far, test_leader_follow_beat, test_leader_stale, test_bow_reach, test_replays]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.8 tests OK")
