"""rc13.11.8: wizard - a poisoned (green) party bar is still read + a cure row, faster heals; bow / melee - the sector
reach, the target order (near -> coming -> the rest), fewer switches, a faster first shot.

Records: m7AJBUJV/20261206_052929_hunt (wizard, a row gone 12.5 -> 38 s), mG1RN30H/20261206_034115_hunt (bow prince,
reach 400 typed, 15 out_of_range_skip at 296-348 px, 6 hit_switch in 30 s).

Run: python tests/test_rc13_11_8.py
"""
import json
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, SECTOR_MODE, Ctx, Tg, check  # noqa: E402
from test_rc13_11_5 import _game, _heal, _kinds, _ticks  # noqa: E402
from lineage_auto.config.models import ScanSettings, SupportSpell  # noqa: E402
from lineage_auto.features import combat as cb, targeting as tgm  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402

READ_PANEL = party_bars.read_panel  # test_support's setup() fakes it
VIDEO = os.path.join(ROOT, "records_game", "mage_video", "f5")
REC_052929 = os.path.join(ROOT, "records_game", "m7AJBUJV", "20261206_052929_hunt")


# ---------------------------------------------------------------- A1 the green bar
def _poisoned(frame, row):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    by = party_bars.BAR_Y0 + party_bars.PANEL_PITCH * row
    strip = hsv[by:by + 4, party_bars.BAR_X:party_bars.BAR_X + party_bars.BAR_LEN]
    strip[..., 0][party_bars._red(strip)] = 60  # the same fill, green
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def test_green_bar():
    path = os.path.join(VIDEO, "m_0005.jpg")
    if not os.path.exists(path):
        print("skipped: mage_video not on this machine")
        return
    frame = cv2.imread(path)
    before = READ_PANEL(frame)
    after = READ_PANEL(_poisoned(frame, 2))
    check(len(before) == len(after) == 4, f"4 rows with a green bar ({len(after)})")
    check(after[2]["status"] == "poison" and after[2]["hp"] == before[2]["hp"],
          f"row 3 poison, HP {after[2]['hp']} = {before[2]['hp']} read on red")
    check(all(r["status"] == "" for i, r in enumerate(after) if i != 2), "the red rows: status ''")
    dialog = cv2.imread(os.path.join(VIDEO, "m_0170.jpg"))
    check(dialog is None or not READ_PANEL(dialog), "a dialog's yellow text over the panel is no row (m_0170)")


def _rows_feat(hps, spells):
    party, feat, ctx, clock, events, rect, hud = _game(hps, spells, mp=(1000, 1000), cost=5)
    for r in party.rows:
        r["status"] = ""
    return party, feat, ctx, clock, events, rect, hud


def _cure():
    return SupportSpell(role="cure", name="giai doc", icon="cure", page="F1", key="F7", target="both", enabled=True)


def test_status_events_and_cure():
    party, feat, ctx, clock, events, rect, hud = _rows_feat([100, 90, 100, 100], [_heal(), _cure()])
    apply = party._apply

    def land(spell, target, clk):
        if spell.role == "cure":
            target["status"] = "" if party.cure_works else "poison"
            party.cooldown_until = clk.now + 1.0
            hud["mp"][0] -= 5
        else:
            apply(spell, target, clk)
    party._apply, party.cure_works = land, False
    _ticks(feat, ctx, rect, clock, 1.0)
    party.rows[1]["status"] = "poison"
    _ticks(feat, ctx, rect, clock, 7.0)
    st = _kinds(events, "member_status")
    check(st and st[0]["row"] == 1 and st[0]["status"] == "poison", f"member_status poison ({st})")
    cures = [e for e in _kinds(events, "support_cast") if e["skill"] == "giai doc"]
    check(len(cures) >= 2 and all(e["target"] == "row2" for e in cures), f"cure pressed on row 2, again ({len(cures)})")
    gaps = [b["t"] - a["t"] for a, b in zip(cures, cures[1:])]
    check(all(g >= 2.9 for g in gaps), f"again every >= 3 s while it stays green ({gaps})")
    party.cure_works = True
    _ticks(feat, ctx, rect, clock, 4.0)
    n = len([e for e in _kinds(events, "support_cast") if e["skill"] == "giai doc"])
    _ticks(feat, ctx, rect, clock, 5.0)
    check(len([e for e in _kinds(events, "support_cast") if e["skill"] == "giai doc"]) == n,
          "red again: no more cure")
    check(_kinds(events, "member_status")[-1]["status"] == "normal", "member_status back to normal")
    # a row lost without turning grey: event + picture
    party.rows.pop(3)
    _ticks(feat, ctx, rect, clock, 0.5)
    check(_kinds(events, "party_row_lost"), "party_row_lost when a row is gone and none turned grey")
    # no cure row: the heal still runs by HP on a poisoned member
    party, feat, ctx, clock, events, rect, hud = _rows_feat([100, 60, 100, 100], [_heal()])
    party.rows[1]["status"] = "poison"
    _ticks(feat, ctx, rect, clock, 1.0)
    check(_kinds(events, "heal") and _kinds(events, "heal")[0]["who"] == 1, "no cure row: the poisoned member is healed")


# ---------------------------------------------------------------- A2 faster heals
def test_fast_heals():
    party, feat, ctx, clock, events, rect, hud = _rows_feat([100, 100, 100, 100], [_heal()])
    ctx.account.support.return_page = "F2"

    def land(spell, target, clk):  # a small heal, the shared countdown 0.8 s (poison eats the rest)
        target["hp"] = min(100, target["hp"] + 3)
        party.cooldown_until = clk.now + 0.8
        hud["mp"][0] -= 5
    party._apply = land
    _ticks(feat, ctx, rect, clock, 1.0)
    party.rows[1]["hp"], party.rows[2]["hp"] = 60, 65  # both fall under 80 % at once
    _ticks(feat, ctx, rect, clock, 15.0, step=0.05)
    heals = _kinds(events, "heal")
    t0, t1 = heals[0]["t"], heals[-1]["t"]
    between = [e for e in _kinds(events, "page_switch") if t0 < e["t"] < t1]
    check(len(heals) >= 10 and not between, f"{len(heals)} heals, no page_switch between them ({between[:2]})")
    m = hunt_metrics.metrics(events, 16.0)
    print(f"   heal_latency_ms {m['heal_latency_ms']} heal_gap_s {m['heal_gap_s']}")
    check(m["heal_latency_ms"]["p50"] is not None and m["heal_latency_ms"]["p50"] <= 400,
          "heal_latency_ms p50 <= 400")
    check(m["heal_gap_s"]["p50"] is not None and m["heal_gap_s"]["p50"] <= 1.0, "heal_gap_s p50 <= 1.0 s")
    _ticks(feat, ctx, rect, clock, 0.1)
    party.rows[1]["hp"] = party.rows[2]["hp"] = 100
    _ticks(feat, ctx, rect, clock, 3.0)
    check(_kinds(events, "page_switch")[-1]["to_page"] == "F2", "back to return_page F2 once idle >= 2 s")
    # HP falling read after read: healed under the limit + 10
    party, feat, ctx, clock, events, rect, hud = _rows_feat([100, 100, 100, 100], [_heal()])
    for hp in (88, 86, 84):
        party.rows[1]["hp"] = hp
        _ticks(feat, ctx, rect, clock, 0.25)
    check(_kinds(events, "heal") and _kinds(events, "heal")[0]["who"] == 1,
          "84 % (limit 80) falling 2 reads in a row: healed")
    party, feat, ctx, clock, events, rect, hud = _rows_feat([100, 84, 100, 100], [_heal()])
    _ticks(feat, ctx, rect, clock, 1.0)
    check(not _kinds(events, "heal"), "84 % standing still: not healed")


def test_052929_events():
    path = os.path.join(REC_052929, "events.jsonl")
    if not os.path.exists(path):
        print("skipped: 052929 not on this machine")
        return
    ev = [json.loads(line) for line in open(path, encoding="utf8")]
    rows = [len(e["hp"]) for e in ev if e["kind"] == "party_hp"]
    check(3 in rows and 4 in rows, f"052929 (rc13.11.7): the reader lost a row ({rows}) - what A1 fixes")


# ---------------------------------------------------------------- B1 the sector reach
def _bow(px=400):
    tgm.sector_mode = SECTOR_MODE  # test_attack_range keeps the measured reach for the old tests
    ctx = Ctx("prince")
    ctx.account.weapon = "bow"
    ctx.account.scan.attack_range, ctx.account.scan.attack_range_px = 20, px
    tg = Tg(ctx, (CHAR[0] + 300, CHAR[1]))
    return ctx, tg


def test_sector_reach():
    ctx, tg = _bow()
    at = lambda dx, dy: (CHAR[0] + dx, CHAR[1] + dy)  # noqa: E731
    check(tg.bow() is True and tgm.sector_mode(ctx.account.scan, True), "a bow prince without a hand measure")
    check(tg.in_hand_reach(at(376, -238), CHAR) and tg.in_hand_reach(at(343, 235), CHAR),
          "(376, -238) / (343, 235) killed in old records: in reach (iso 606 / 576 > 400 was not)")
    check(not tg.in_hand_reach(at(0, -400), CHAR), "(0, -400): out of reach")
    check(all(tg.in_hand_reach(at(*d), CHAR) for d in ((296, 0), (-323, 0), (0, 348), (350, 0))),
          "034115's boxes at 296 / 323 / 348 px and a standing one at 350 px: in reach")
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._sector_learn((0, -375))
    ev = ctx.recorder.kinds("reach_sector")
    check(ctx.account.scan.reach_sectors == {"N": 375} and ev[-1]["dir"] == "N" and ev[-1]["px"] == 375,
          f"a standing kill at (0, -375) raises N to 375 ({ev})")
    check(tg.in_hand_reach(at(0, -374), CHAR), "(0, -374) in reach after it")
    cf._sector_learn((0, -500))
    check(ctx.account.scan.reach_sectors["N"] == 380, "never past the 560 x 380 ellipse")
    check(ScanSettings.from_dict({"reach_sectors": {"N": 380, "X": 9}}).reach_sectors == {"N": 380},
          "saved in the config (only the 8 sectors)")
    cf._no_proof = lambda *a: None
    cf._learn_reach(440, point=at(440, 0), char=CHAR)
    check(ctx.state["sector_cap"]["E"] == 396 and not tg.in_hand_reach(at(430, 0), CHAR)
          and tg.in_hand_reach(at(390, 0), CHAR), "a shot at 440 px that walked: E capped at 396 this hunt")
    ctx2, tg2 = _bow()
    ctx2.account.scan.attack_range_dxy = [400, 0]
    check(not tgm.sector_mode(ctx2.account.scan, True), "a hand measure keeps the measured ellipse")


# ---------------------------------------------------------------- B2 the target order
class PickTg:
    pick_order = TargetingFeature.pick_order
    pick_group = TargetingFeature.pick_group
    approaching = TargetingFeature.approaching
    note_snap = TargetingFeature.note_snap


def test_pick_order():
    at = lambda dx, dy=0: (CHAR[0] + dx, CHAR[1] + dy)  # noqa: E731
    tg = PickTg()
    tg.note_snap([at(60), at(300)])
    check(tg.pick_order([at(300), at(60)], CHAR) == [at(60), at(300)], "60 px and 300 px: the 60 px one first")
    tg = PickTg()
    for d in ((270, 440), (260, 420), (250, 400)):  # two coming at us, one standing at 300 px
        tg.note_snap([at(d[0]), at(d[1]), at(0, 300)])
    order = tg.pick_order([at(0, 300), at(400), at(250)], CHAR)
    check(order == [at(250), at(400), at(0, 300)], f"nothing near: the coming ones 250 then 400, then 300 ({order})")
    tg = PickTg()
    tg.note_snap([at(350)])
    tg.note_snap([at(350)])
    check(tg.pick_order([at(350)], CHAR) == [at(350)], "one standing at 350 px, nothing coming: still taken")
    tg = PickTg()
    for x in (130, 110):
        tg.note_snap([at(x), at(250)])
    check(tg.pick_order([at(250), at(110)], CHAR)[0] == at(110), "near (110 px) before anything else")


# ---------------------------------------------------------------- B3 fewer switches
def test_switch_limits():
    a, b = (554, 369), (680, 345)  # 034115: two orcs 49-87 px from us, 6 hit_switch in 30 s
    char = (640, 380)
    check(cb.switch_rule(char, a, [b], 3.0, 12) is None,
          "lock 87 px, the hitter at 53 px (not 40 % nearer): no hit_switch")
    check(cb.switch_rule(char, (char[0] + 140, char[1]), [(char[0] + 50, char[1])], 3.0, 12)[0] == "hit",
          "lock 140 px, the hitter at 50 px (64 % nearer): hit")
    check(cb.switch_rule(char, a, [b], 6.0, 12, melee_max=5.0)[0] == "hit", "past melee_max_sec on the lock: hit")
    check(cb.switch_rule(char, (char[0] + 115, char[1]), [(char[0] + 50, char[1])], 3.0, 12)[0] == "hit"
          and cb.switch_rule(char, (char[0] + 115, char[1]), [(char[0] + 50, char[1])], 3.0, 12, quiet=True) is None,
          "a hit switch under 6 s ago: none")
    check(cb.switch_rule(char, (char[0] + 140, char[1]), [(char[0] + 50, char[1])], 3.0, 12,
                         left=[(char[0] + 45, char[1])]) is None, "never straight back to the lock just left")
    check(cb.switch_rule(char, (char[0] + 140, char[1]), [(char[0] + 50, char[1])], 3.0, 12, quiet=True)[0]
          == "near_threat", "B2: a box within 120 px hitting us takes a 140 px lock's place even when quiet")
    ctx = Ctx("elf")
    cf = cb.CombatFeature(ctx, targeting=Tg(ctx, a))
    cf._switch_note(a)
    check(cf._switch_quiet(b) and cf._switch_quiet(a), "right after a switch: quiet, and the left lock is held")
    ctx.state["hit_switch_t"] -= 6.1
    check(not cf._switch_quiet(b) and cf._switch_quiet(a), "6 s later another switch may go, not back to A (8 s)")
    ctx.state["hit_left"] = [(p, t - 8.1) for p, t in ctx.state["hit_left"]]
    check(not cf._switch_quiet(a), "8 s later A again")
    sim, t, last, left, lock = 0, 0.0, -99.0, [], a  # 30 s of the 034115 pair, each hitting us
    while t < 30:
        other = b if lock == a else a
        rule = cb.switch_rule(char, lock, [other], t, 12, quiet=t - last < cb.HIT_SWITCH_GAP_SEC,
                              left=[p for p, tt in left if t - tt < cb.HIT_BACK_SEC], melee_max=5.0)
        if rule:
            sim, last, left, lock = sim + 1, t, left + [(lock, t)], other
        t += 1.0
    check(sim <= 30 / cb.HIT_SWITCH_GAP_SEC, f"034115 pair: {sim} hit_switch in 30 s (was 6 ping-pong)")


# ---------------------------------------------------------------- B5 a faster first shot
def test_fast_drag():
    ctx = Ctx("elf")
    tg = Tg(ctx, (CHAR[0] + 200, CHAR[1]))
    cf = cb.CombatFeature(ctx, targeting=tg)
    reads = []
    real = cb.CursorProbe.current_hash
    cb.CursorProbe.current_hash = staticmethod(lambda: reads.append(1) or "sword")
    try:
        ctx.account.scan.drag_fast = True
        tg.confirmed = ((CHAR[0] + 200, CHAR[1]), time.time(), "sword")
        t0 = time.perf_counter()
        check(cf._drag_to_chat(*ctx.rect().to_screen(CHAR[0] + 200, CHAR[1])), "dragged")
        ms = 1000 * (time.perf_counter() - t0)
        log = ctx.input.log
        i = [x[0] for x in log].index("hold")
        moves = [x for x in log[i:] if x[0] == "move"]
        # rc13.11.9 B4: a bow reads the cursor once more before the press (a press on the ground walks)
        check(len(reads) == 1 and len(moves) == cb.DRAG_FAST_STEPS and ms <= 150,
              f"proven 0 s ago: one cursor read (bow), no name read, {len(moves)} moves, {ms:.0f} ms (<= 150)")
        check(tg.confirmed is None, "the proof is used once")
        ev = ctx.recorder.kinds("drag_chat")[-1]
        check(ev["fast"] is True and ev["fresh"] is True, f"drag_chat fast / fresh ({ev})")
        cf._end_attack("test")
        tg.confirmed = ((CHAR[0] + 200, CHAR[1]), time.time() - 1.5, "sword")
        cf._drag_to_chat(*ctx.rect().to_screen(CHAR[0] + 200, CHAR[1]))
        check(len(reads) == 2, "proven 1.5 s ago: the cursor is read again")
    finally:
        cb.CursorProbe.current_hash = real


def test_metrics():
    ev = [{"kind": "engage_phase", "t": 1.0, "engage_ms": 300, "switch_ms": None, "detect_ms": 30, "probe_ms": 60,
           "drag_ms": 90},
          {"kind": "engage_phase", "t": 5.0, "engage_ms": 500, "switch_ms": 250, "detect_ms": 0, "probe_ms": 40,
           "drag_ms": 80},
          {"kind": "fight_end", "t": 4.0, "seconds": 3.0, "outcome": "chat_kill"},
          {"kind": "hit_switch", "t": 4.5},
          {"kind": "heal", "t": 1.0, "latency_ms": 200}, {"kind": "heal", "t": 1.9, "latency_ms": None},
          {"kind": "heal", "t": 2.8, "latency_ms": None}]
    m = hunt_metrics.metrics(ev, 10.0)
    check(m["engage_ms"] == {"p50": 300, "p90": 500, "n": 2} and m["switch_ms"]["p50"] == 250, f"{m['engage_ms']}")
    check(m["switch_per_kill"] == 1.0 and m["heal_latency_ms"]["p50"] == 200 and m["heal_gap_s"]["p50"] == 0.9,
          f"switch_per_kill {m['switch_per_kill']}, heal {m['heal_latency_ms']} {m['heal_gap_s']}")


def test_kill_next_reset():
    from lineage_auto.runtime import session
    src = open(session.__file__, encoding="utf8").read()
    check('"death", "sector_cap"' in src, "session.start drops the last hunt's death (kill_next 137707 ms)")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("rc13.11.8 tests OK")
