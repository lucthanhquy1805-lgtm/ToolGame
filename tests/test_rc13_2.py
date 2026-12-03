"""rc13.2: a melee class that hits from afar (prince / knight attack_range > 1) on a group hunt.

1. out_of_range: a box inside the hand reach (from the CHARACTER) is never skipped, whatever move_range from the
   crown / search_range say; outside the hand reach the move_range rule stays
2. keep the lock until it dies: on by default for such a class, off for elf / wizard; no "closer" switch, except
   HP under lock_keep_hp with a monster next to us; event lock_keep
3. boxes on a party member's body are dropped (melee only); a home click never lands on a member
4. summary / meta: boxes_per_frame, hover_not_monster, lock_flicker, lock_keep, switch, lock_keep_enabled
Run: python tests/test_rc13_2.py
"""
import json
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import Ctx, check  # noqa: E402
from lineage_auto import BUILD  # noqa: E402
from lineage_auto.config.models import AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.features import exploration as ex, targeting as tgm  # noqa: E402
from lineage_auto.features.combat import CombatFeature  # noqa: E402
from lineage_auto.features.targeting import MEMBER_PX, TargetingFeature  # noqa: E402

CHAR = (640, 380)


def _prince(attack_range=20, move_range=8, reach_px=400):
    ctx = Ctx("prince")
    ctx.account.scan.attack_range, ctx.account.scan.move_range = attack_range, move_range
    if attack_range > 1:
        ctx.account.scan.attack_range_px = reach_px  # rc13.8: a reach melee measures its px on the Hunt tab
    return ctx, TargetingFeature(ctx)


def test_range():
    ctx, tg = _prince()
    tg.from_home = lambda p, c=None: 12 * tg.step_px()  # 12 steps from the crown, past move_range 8
    check(tg.out_of_range((CHAR[0] + 300, CHAR[1]), CHAR),
          "rc13.10: a SWORD prince's 400 px reach is used as 120 px - 300 px, 12 steps from home: move_range rules")
    ctx.account.weapon = "bow"  # rc13.6: the reach that shoots 400 px is a bow's
    ctx.character = ctx.account.character
    tg = TargetingFeature(ctx)
    tg.from_home = lambda p, c=None: 12 * tg.step_px()
    check(not tg.out_of_range((CHAR[0] + 300, CHAR[1]), CHAR),
          "prince with a bow, attack_range 20: a box 300 px off (12 steps from the crown) is kept")
    check(tg.out_of_range((CHAR[0] + 500, CHAR[1]), CHAR), "outside the hand reach move_range from the crown applies")
    ctx.account.scan.search_range = 5
    check(not tg.out_of_range((CHAR[0] + 300, CHAR[1]), CHAR), "search_range 5 < attack_range 20 does not cut it")
    ctx, tg = _prince(attack_range=1)
    tg.from_home = lambda p, c=None: 12 * tg.step_px()
    check(tg.out_of_range((CHAR[0] + 200, CHAR[1]), CHAR), "attack_range 1: the old move_range rule past 150 px")
    check(not tg.out_of_range((CHAR[0] + 60, CHAR[1]), CHAR), "rc13.5: a box within NEAR_FIRST_PX of us is fought")


def test_lock_keep():
    check(AccountSettings.from_dict({"character_class": "prince", "scan": {"attack_range": 20}}).lock_keep_on(),
          "default on: prince attack_range 20")
    # rc13.5: on for every hand class (prince / knight / elf), off for the wizard only
    for cls, scan, want in (("prince", {}, True), ("elf", {"attack_range": 15}, True), ("wizard", {}, False)):
        check(AccountSettings.from_dict({"character_class": cls, "scan": scan}).lock_keep_on() is want,
              f"default {'on' if want else 'off'}: {cls} {scan}")
    check(AccountSettings.from_dict({"character_class": "elf", "scan": {"lock_keep": 1}}).lock_keep_on(),
          "the option set by hand wins over the class")
    check(ScanSettings.from_dict({"lock_keep": 0, "lock_keep_hp": 40}).lock_keep_hp == 40, "lock_keep_hp read back")

    # rc13.7: the switch rule (HP falling + nearer than half the lock) lives in tests/test_rc13_4.test_hurt_keep


def test_members():
    real = tgm.party_bars.members
    tgm.party_bars.members = ex.party_bars.members = lambda frame, char=None: [(800, 360)]  # box centre (800, 400)
    try:
        ctx, tg = _prince()
        tg._read_team(None, CHAR)
        pts = [(805, 402), (900, 400)]
        check(tg._member_split(pts) == [(900, 400), (805, 402)], "a box on a member is probed last, not dropped")
        ctx.cursors = types.SimpleNamespace(classify=lambda c: "ground")
        tg._ban_member((805, 402), "h")
        check(ctx.recorder.kinds("member_ban") and tg._member_split(pts) == [(900, 400)],
              "a ground hover on it bans the member: its box is not probed")
        tgm.party_bars.members = lambda frame, char=None: [(850, 380)]  # we walked: the member moved on screen
        tg._read_team(None, CHAR)
        check(tg._member_split([(852, 420), (805, 402)]) == [(805, 402)], "the ban follows the member")
        ctx = Ctx("elf")
        tg = TargetingFeature(ctx)
        tg._read_team(None, CHAR)
        check(tg._member_split(pts) == pts, "elf: unchanged")
        tgm.party_bars.members = lambda frame, char=None: [(800, 360)]
        ctx, _tg = _prince()
        e = ex.ExplorationFeature(ctx)
        ctx.state["home_frame"] = object()
        x, y = e._off_members(ctx.rect(), CHAR, (805, 400))
        check(abs(((x - 800) ** 2 + (y - 400) ** 2) ** 0.5 - MEMBER_PX) < 0.5, f"home click pushed off the leader {x, y}")
        ctx.state["home_frame"] = object()
        check(e._off_members(ctx.rect(), CHAR, (700, 400)) == (700, 400), "a click away from members is unchanged")
        check(e._off_members(ctx.rect(), CHAR, (805, 400)) == (805, 400), "no frame from the walk home: unchanged")
    finally:
        tgm.party_bars.members = ex.party_bars.members = real


REC_153638 = os.path.join(ROOT, "records_game", "mG1RN30H", "20261201_153638_hunt")


def test_members_153638():
    """3: the hovers of 153638 (with their frames) replayed through _read_team / _member_split / _ban_member:
    probes on a member ("ground" within MEMBER_HIT_PX) down >= 70 %, no "attack" hover skipped."""
    import cv2
    if not os.path.exists(os.path.join(REC_153638, "hovers.jsonl")):
        print("skip: 153638 not on this machine")
        return
    frames = {f["file"]: f for f in map(json.loads, open(os.path.join(REC_153638, "frames.jsonl"), encoding="utf-8"))}
    hovers = [h for h in map(json.loads, open(os.path.join(REC_153638, "hovers.jsonl"), encoding="utf-8"))
              if h["frame"] and os.path.exists(os.path.join(REC_153638, h["frame"]))]
    ctx, tg = _prince()
    clock = [0.0]
    real_time = tgm.time.time
    tgm.time.time = lambda: clock[0]
    old = new = lost = 0
    try:
        for h in sorted(hovers, key=lambda h: h["t"]):
            clock[0] = h["t"]
            tg._read_team(cv2.imread(os.path.join(REC_153638, h["frame"])), tuple(frames[h["frame"]]["char"]))
            p = tuple(h["point"])
            on = h["kind"] == "ground" and any(((p[0] - mx) ** 2 + (p[1] - my) ** 2) ** 0.5 <= tgm.MEMBER_HIT_PX
                                               for mx, my in tg._team)
            old += on
            if not tg._member_split([p]):
                lost += h["kind"] == "attack"
                continue
            new += on
            ctx.cursors = types.SimpleNamespace(classify=lambda c, k=h["kind"]: k)
            tg._ban_member(p, h["hash"])
    finally:
        tgm.time.time = real_time
    check(old >= 40 and new <= 0.3 * old and lost == 0,
          f"153638: {old} -> {new} probes on a member ({len(hovers)} hovers with a frame), {lost} attack hovers lost")


REC_152424 = os.path.join(ROOT, "records_game", "mG1RN30H", "20261201_152424_hunt")


def test_replay_152424():
    """7: every out_of_range_skip of the customer's prince (attack_range 10 = 200 px, move_range 5 from the leader)
    that dropped a box <= 200 px from the character must be kept now - the crown as far as it can be."""
    if not os.path.exists(os.path.join(REC_152424, "events.jsonl")):
        print("skip: 152424 not on this machine")
        return
    meta = json.load(open(os.path.join(REC_152424, "meta.json"), encoding="utf-8"))
    ctx = Ctx("prince")
    ctx.account.scan = AccountSettings.from_dict({"character_class": "prince", "scan": meta["scan"]}).scan
    # rc13.8 / 13.10: the reach is the MEASURED px (unmeasured sword = 90 px); this prince hit at 200 px
    ctx.account.scan.attack_range_px = ctx.account.scan.attack_range_px or 200
    tg = TargetingFeature(ctx)
    tg.from_home = lambda p, c=None: 1e6  # worst case: every box past move_range of the crown
    # rc13.10: a sword measures from the leader on screen (20 steps), here 5 steps (move_range) east of us
    tg.leader.point = (CHAR[0] + 5 * 20, CHAR[1] - tg.leader.bar_dy)
    old = new = 0
    for line in open(os.path.join(REC_152424, "events.jsonl"), encoding="utf-8"):
        e = json.loads(line)
        if e["kind"] != "out_of_range_skip" or "move_range" not in e.get("limit", ""):
            continue
        near = [d for d in e["dists"] if d <= 200]
        old += bool(near)
        new += any(tg.out_of_range((CHAR[0] + d, CHAR[1]), CHAR) for d in near)
    check(old == 442 and new == 0, f"152424: {old} scans dropped a box <= 200 px for move_range -> {new} now")


def test_slow_detect():
    """6: lock_keep waits GONE_DETECTS real detection periods (>= 1.5 s) for a lost box; ring_gone needs 3 reads
    and no box at the lock; a reach prince shooting a lock in reach is hitting (no unreachable)."""
    from lineage_auto.features import combat as cb
    ctx, tg = _prince()
    cf = CombatFeature(ctx, targeting=tg)
    tg._det_t = [0.0, 0.5, 1.0]
    check(cf._gone_sec() == 1.5, "2/s detector: 1.5 s (min)")
    tg._det_t = [0.0, 1.0, 2.0]
    check(cf._gone_sec() == 3.0, "1/s detector: 3 detections = 3 s")
    tg._det_t = [0.0, 60.0]
    check(cf._gone_sec() == cb.GONE_MAX_SEC, "a stale period is capped")
    check(cf._ring_strikes() == 3, "ring_gone after 3 reads")
    tg.last_monsters = [(700, 380)]
    check(cf._ring_box((705, 382)) and not cf._ring_box((900, 380)), "a box at the ring lock keeps it")
    check(cf._reach_hit((CHAR[0] + 150, CHAR[1]), CHAR, ctx.rect()), "prince in reach at 150 px = hitting")
    check(not cf._dead_signal(ctx.rect(), (900, 380)), "no sword under the cursor is no death sign")
    ctx = Ctx("wizard")  # rc13.5: the elf keeps its lock now - the wizard is the class without it
    cf = CombatFeature(ctx, targeting=TargetingFeature(ctx))
    check(cf._gone_sec() == cb.BOX_GONE_SEC and cf._ring_strikes() == cb.RING_CHECK_STRIKES
          and not cf._ring_box((705, 382)), "wizard: unchanged")


REC_152244 = os.path.join(ROOT, "records_game", "m6TSP63T", "20261201_152244_hunt")


def test_learn_152244():
    """8: the elf's range_walks of 152244 (34-90 px, set reach 20 steps = 400 px) replayed through _learn_reach
    from a reset learned reach: short walks are no proof, the reach in use stays >= 300 px."""
    from lineage_auto.features import combat as cb
    from lineage_auto.features.targeting import hand_reach_px
    ctx = Ctx("elf")
    ctx.account.scan.attack_range, ctx.account.scan.learn_reach = 20, True
    ctx.account.scan.attack_range_px = 400  # rc13.8: 152244's 20 steps were measured as 400 px
    ctx.account.scan.attack_range_px_learned = 0  # session.start drops a saved one
    cf = CombatFeature(ctx, targeting=TargetingFeature(ctx))
    walks = [(204.16, 34), (296.44, 90), (321.71, 45), (648.43, 45), (686.48, 45)]
    if os.path.exists(os.path.join(REC_152244, "events.jsonl")):
        walks = [(e["t"], e["dist"]) for e in map(json.loads, open(os.path.join(REC_152244, "events.jsonl"),
                                                                    encoding="utf-8")) if e["kind"] == "range_walk"]
    for t, dist in walks:
        cf._learn_reach(dist, now=t)
    in_use = hand_reach_px(20, 1280, ctx.account.scan)
    holds = [e["why"] for e in ctx.recorder.kinds("reach_hold")]
    check(in_use >= 300 and not ctx.recorder.kinds("reach_learned") and holds.count("short_walk") == len(walks),
          f"152244: {len(walks)} range_walks -> reach in use {in_use} px, holds {holds}")
    ctx.account.scan.attack_range_px_learned = 200  # an old config's saved value
    check(hand_reach_px(20, 1280, ctx.account.scan) == 220, "rc13.6: a saved 200 px reads as 60 % of 400 - 20 = 220")
    ctx.account.scan.attack_range_px_learned = 0
    for _ in range(4):  # walks just over 60 % again and again
        cf._range_walks = [(0.0, 250)]
        cf._learn_reach(250, now=100.0)
    check(ctx.account.scan.attack_range_px_learned >= int(cb.LEARN_MIN_SHARE * 400), "a learned drop stops at 75 %")


def test_self_152244():
    """8b: our own body is an ellipse; the 5 range_walks of 152244 drop the reach 0 times; a member's blue name /
    a "슬라임" under the attack cursor is no target."""
    import cv2
    from lineage_auto.features.targeting import in_self
    from lineage_auto.vision import party_bars
    check(in_self((640, 335), CHAR) and in_self((612, 352), CHAR) and in_self((640, 392), CHAR),
          "on the body: 45 px over the char point, 30 px aside, the feet")
    check(not in_self((640, 300), CHAR) and not in_self((675, 360), CHAR) and not in_self((640, 400), CHAR),
          "off the body: 80 px over, 35 px aside, 20 px under")
    ctx = Ctx("elf")
    ctx.account.scan.attack_range, ctx.account.scan.learn_reach = 20, True
    cf = CombatFeature(ctx, targeting=TargetingFeature(ctx))
    ends = []
    if os.path.exists(os.path.join(REC_152244, "events.jsonl")):
        ends = [e for e in map(json.loads, open(os.path.join(REC_152244, "events.jsonl"), encoding="utf-8"))
                if e["kind"] == "fight_end" and e["outcome"] == "range_walk"]
        for e in ends:
            ctx.frames = [cv2.imread(os.path.join(REC_152244, e["frame"]))]
            cf._learn_reach(e["dist"], now=e["t"], point=tuple(e["anchor"]), char=CHAR, attack=True)
        holds = [h["why"] for h in ctx.recorder.kinds("reach_hold")]
        check(len(ends) == 5 and not ctx.recorder.kinds("reach_learned") and holds.count("self") >= 2,
              f"152244: {len(ends)} range_walks, 0 reach drops (holds {holds})")
        f180 = cv2.imread(os.path.join(REC_152244, "f_00180.jpg"))
        f181 = cv2.imread(os.path.join(REC_152244, "f_00181.jpg"))
        check(party_bars.name_near(f180, 608, 348) and not party_bars.name_near(f181, 608, 348)
              and not party_bars.name_near(f180, 640, 470), "f180: the member's blue name under the lock")
        import glob
        flagged = total = 0
        for rec_dir in glob.glob(os.path.join(ROOT, "records_game", "m*", "2026120*_hunt")):
            path = os.path.join(rec_dir, "hovers.jsonl")
            if not os.path.exists(path):
                continue
            for h in map(json.loads, open(path, encoding="utf-8")):
                if h["kind"] == "attack" and h["frame"] and os.path.exists(os.path.join(rec_dir, h["frame"])):
                    total += 1
                    flagged += party_bars.name_near(cv2.imread(os.path.join(rec_dir, h["frame"])), *h["point"])
        check(flagged == 0, f"{total} real attack hovers (orcs next to members' names, blue clothes): {flagged} flagged")
        from lineage_auto import monsters
        from lineage_auto.vision.name_reader import NameReader
        ctx, tg = _prince()
        tg.name_reader = NameReader(monsters.for_hunt_map("blessed_orc"))
        ctx.frames = [cv2.imread(os.path.join(REC_152244, "f_00080.jpg"))]
        check(tg._not_target((560, 400), ctx.rect()) == "no_attack slime_pet" and tg.is_banned((560, 400)),
              "f80: the slime is no target, its spot is banned")
        ctx.frames = [cv2.imread(os.path.join(REC_152244, "f_00054.jpg"))]
        check(tg._not_target((560, 352), ctx.rect()) is None, "f54: an orc's name is a target")
    else:
        print("skip: 152244 not on this machine")


def test_summary():
    from lineage_auto.runtime.recorder import Recorder
    root = tempfile.mkdtemp()
    try:
        acc = AccountSettings.from_dict({"character_class": "prince", "scan": {"attack_range": 20}})
        rec = Recorder(acc, "hunt", root=root)
        meta = json.load(open(os.path.join(rec.path, "meta.json"), encoding="utf-8"))
        check(meta["version"] == BUILD and meta["lock_keep_enabled"] is True, "meta version + lock_keep")
        rec.frame(None, [(1, 1), (2, 2)])
        rec.frame(None, [])
        rec.hover((0, 0), "attack")
        rec.hover((0, 0), "ground")
        rec.count("lock_flicker")
        rec.fight("switch", 2.0)
        rec.count("fight_det_n", 6)
        rec.count("fight_det_s", 2.0)
        s = rec.close()
        check(s["fight_fps"] == 3.0, "summary fight_fps")
        check((s["boxes_per_frame"], s["hover_not_monster"], s["lock_flicker"], s["switch"]) == (1.0, 1, 1, 1),
              f"summary {s['boxes_per_frame'], s['hover_not_monster'], s['lock_flicker'], s['switch']}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    test_range()
    test_lock_keep()
    test_members()
    test_members_153638()
    test_replay_152424()
    test_slow_detect()
    test_learn_152244()
    test_self_152244()
    test_summary()
    print("all rc13.2 checks passed")
