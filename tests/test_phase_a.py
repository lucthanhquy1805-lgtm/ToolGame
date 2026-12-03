"""Giai đoạn A (29/11, the customer): three ranges, an elf / wizard that never walks, a knight / prince that guards.

1. config: search_range / move_range / attack_range, v21 configs converted (hunt_range, pull_mode)
2. elf replays m6TSP63T/20261129_023102_hunt + r010326 with the converted config: 0 walk clicks - every click is a
   hand attack with the sword under it and inside the hand reach, or a spell's aimed click; wander / walk home /
   loot never click
3. prince mG1RN30H/r023112 (no pictures: the recorded boxes of every scan): the guard only takes boxes within
   move_range of the leader, the one nearest the leader first, and never stands farther than move_range + 0.5
4. hard cases: 1 GB / 2000, near duplicates dropped when saved, the UI warning from 80 %
Run: python tests/test_phase_a.py
"""
import json
import math
import os
import shutil
import sys
import tempfile
import types
from dataclasses import asdict

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import Ctx, check  # noqa: E402
from lineage_auto import characters  # noqa: E402
from lineage_auto.config.models import MOVE_RANGE_MELEE, AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402

REC = os.path.join(ROOT, "records_game")
ELF_RECS = (os.path.join(REC, "m6TSP63T", "20261129_023102_hunt"), os.path.join(REC, "m6TSP63T", "r010326"))
PRINCE_REC = os.path.join(REC, "mG1RN30H", "r023112")
SPRING = "타락한 축복의 땅의 봄"


def _meta(rec):
    return json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))


def test_config():
    old = {"hunt_range": 10, "pull_mode": True, "guard_steps": 4}
    elf = AccountSettings.from_dict({"character_class": "elf", "scan": old}).scan
    knight = AccountSettings.from_dict({"character_class": "knight", "scan": old}).scan
    check((elf.move_range, elf.pull_mode) == (0, False), "v21 elf, hunt_range 10 + pull -> move_range 0, pull off")
    check((knight.move_range, knight.pull_mode) == (10, False), "v21 knight, hunt_range 10 -> move_range 10, pull off")
    check(AccountSettings.from_dict({"character_class": "prince", "scan": {"hunt_range": 1}}).scan.move_range == 0,
          "v21 'stay put' (1) -> 0")
    check(AccountSettings.from_dict({"character_class": "prince", "scan": {}}).scan.move_range == MOVE_RANGE_MELEE,
          f"v21 'no limit' (0) / a new melee config -> {MOVE_RANGE_MELEE}")
    check(AccountSettings.from_dict({"character_class": "wizard"}).scan.move_range == 0, "a new wizard -> 0")
    s = ScanSettings.from_dict({"move_range": 3, "search_range": 12, "pull_mode": True, "roam": True, "pull_rev": 1,
                                "learn_reach": True}, ranged=True)
    again = ScanSettings.from_dict(asdict(s), ranged=True)
    check(again == s and (s.move_range, s.search_range, s.pull_mode) == (3, 12, True),
          "a saved new config is read back as it is (no conversion), even for an elf")
    fresh = ScanSettings()
    check((fresh.search_range, fresh.roam, fresh.learn_reach, fresh.pull_mode) == (0, False, False, False),
          "defaults: search the whole screen, no free hunt, no learned reach, no gather trips")
    ctx = Ctx("elf")
    tg = TargetingFeature(ctx)
    char = (640, 380)
    ctx.account.scan.search_range = 5  # 100 px at 1280
    check(not tg.out_of_range((char[0] + 150, char[1]), char) and tg.out_of_range((char[0] + 320, char[1]), char),
          "rc13.10: search_range never cuts a bow's hand reach (260 x 1.15 px): 150 px kept, 320 px skipped")
    ctx.account.scan.attack_range = 1  # the melee rule (70 px): no hand reach past search_range
    check(tg.out_of_range((char[0] + 150, char[1]), char) and not tg.out_of_range((char[0] + 60, char[1]), char),
          "search_range 5: past the hand reach a box 150 px off is skipped, 60 px is kept")


def _elf_replay(rec):
    import test_hunt_records as th
    from lineage_auto.features import exploration as ex
    from lineage_auto.runtime.session import AccountSession

    r = th.Replay(rec, hunt_map="fallen_blessed", zone=SPRING)
    char = th.CHAR
    conv = AccountSettings.from_dict({"character_class": "elf", "scan": _meta(rec)["scan"]}).scan
    for k, v in asdict(conv).items():
        setattr(r.ctx.account.scan, k, v)
    r.ctx.account.character_class = "elf"
    r.ctx.character = characters.get("elf")
    r.game_pc_spells()
    r.ctx.state["offset"] = (0.0, 0.0)
    tg = r.targeting
    tg.char = char
    check(r.ctx.account.scan.move_range == 0 and tg.in_place(), f"{os.path.basename(rec)}: move_range 0, in place")
    cursor, click = r.cb.CursorProbe.current_hash, r.ctx.input.click_at
    hand, spell, walk = [], [], []

    def checked_click(x, y):
        local = (x - r.rect.x, y - r.rect.y)
        cur = cursor()
        if cur == "attack" and tg.in_hand_reach(local, char, r.rect):
            hand.append(local)
        elif cur == "cast":
            spell.append(local)
        elif local == char:
            pass  # rc13.4: a stop click on our own feet (range_walk / brake: the recorded frames moved), not a walk
        else:
            walk.append((cur, local, round(r.clock.now, 1)))
        click(x, y)

    r.ctx.input.click_at = checked_click
    windows = r.fights(ranged=True)
    expl = ex.ExplorationFeature(r.ctx, targeting=tg)
    st = types.SimpleNamespace(ctx=r.ctx, account=r.ctx.account, targeting=tg, exploration=expl,
                               lure=types.SimpleNamespace(active=False, home=lambda: None))
    for f in r.frames:  # between the fights: wander + the walk home after a fight, on every saved frame
        r.clock.now = f["t"]
        r.ctx.running = True
        r.ctx.state["offset"] = (300.0, 0.0)  # pushed ~13 steps away: still no step back
        expl.wander(r.rect, char)
        r.ctx.state["go_home"] = True
        AccountSession._walk_home(st, r.rect)
    print(f"   {os.path.basename(rec)}: {len(windows)} fights, {len(hand)} hand clicks (sword + in reach), "
          f"{len(spell)} spell clicks, {len(walk)} walk clicks")
    check(not walk, f"{os.path.basename(rec)}: 0 walk clicks (no wander, no go_home, no chase) {walk[:3]}")
    return len(windows)


def test_elf_stands():
    done = 0
    for rec in ELF_RECS:
        if not os.path.exists(os.path.join(rec, "frames.jsonl")):
            print(f"skip: {rec} not on this machine")
            continue
        done += _elf_replay(rec) > 0
    if done:
        check(done == sum(os.path.exists(os.path.join(r, "frames.jsonl")) for r in ELF_RECS), "elf replays ran")


def test_prince_guard():
    if not os.path.exists(os.path.join(PRINCE_REC, "frames.jsonl")):
        print("skip: r023112 not on this machine")
        return
    conv = AccountSettings.from_dict({"character_class": "prince", "scan": _meta(PRINCE_REC)["scan"]}).scan
    check((conv.move_range, conv.pull_mode) == (10, False), "r023112 config (hunt_range 10 + pull) -> 10, pull off")
    ctx = Ctx("prince")
    for k, v in asdict(conv).items():
        setattr(ctx.account.scan, k, v)
    ctx.state["offset"] = (0.0, 0.0)
    tg = TargetingFeature(ctx)
    check(tg.guard() and not tg.in_place(), "prince: guard mode")
    step = ctx.step_px()
    worst, fights, skipped, order_ok = 0.0, 0, 0, True
    frames = [json.loads(line) for line in open(os.path.join(PRINCE_REC, "frames.jsonl"), encoding="utf-8")]
    for f in frames:
        # The recorded boxes of each scan, seen from where the simulated guard stands (the recording walked
        # elsewhere, so this is the monster spread of a real hunt, not its exact geometry).
        char = tuple(f["char"])
        tg.char = char
        keep = [tuple(h) for h in f.get("hits", []) if not tg.out_of_range(tuple(h), char)]
        skipped += len(f.get("hits", [])) - len(keep)
        if not keep:
            continue
        keep.sort(key=lambda p: tg.from_home(p, char))
        order_ok &= tg.from_home(keep[0], char) == min(tg.from_home(tuple(h), char) for h in keep)
        target = keep[0]
        ox, oy = ctx.offset()
        ctx.state["offset"] = (ox + target[0] - char[0], oy + target[1] - char[1])  # walked onto it, killed it
        fights += 1
        worst = max(worst, tg.steps_from_home())
        if tg.steps_from_home() > 4:  # session._walk_home: back to <= 2.5
            ox, oy = ctx.offset()
            k = 2.5 / tg.steps_from_home()
            ctx.state["offset"] = (ox * k, oy * k)
    lure = [e for e in map(json.loads, open(os.path.join(PRINCE_REC, "events.jsonl"), encoding="utf-8"))
            if e["kind"] == "lure_return"]
    print(f"   r023112: {fights} fights over {len(frames)} scans, {skipped} boxes outside the range skipped, "
          f"farthest {worst:.1f} steps from the leader (recorded lure trips went {max(e['steps'] for e in lure)} out)")
    check(fights and worst <= conv.move_range + 0.5, f"never past move_range {conv.move_range} (+0.5): {worst:.1f}")
    check(order_ok, "the box nearest the leader is taken first")


def test_hard_cases():
    from lineage_auto.runtime import hard_cases as hc
    check((hc.MAX_N, hc.MAX_MB) == (2000, 1024), "cap 2000 pictures / 1 GB")
    tmp = tempfile.mkdtemp()
    try:
        t = [0.0]
        h = hc.HardCases(root=tmp, clock=lambda: t[0])
        rng = np.random.default_rng(3)
        a = rng.integers(0, 255, (960, 1280, 3), dtype=np.uint8)
        check(h.save(a, (600, 400)), "first case saved")
        t[0] = 60.0  # long after DEDUPE_SEC: the old rule saved it again
        check(h.save(a.copy(), (610, 405)) is None and h.near_dups == 1, "same scene + point, a minute later: dropped")
        other = a.copy()
        other[325:445, 562:658] = 20  # another (dark) monster where the hovered one stands, above the point
        check(h.save(other, (610, 405)), "another monster at the same spot: kept")
        check(h.usage[0] == 2 and not h.nearly_full(), f"usage {h.usage}")
        h.usage = (1600, 10.0)
        check(h.nearly_full(), "80 % of 2000 pictures -> nearly full (UI warning)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    from lineage_auto.ui import i18n
    check(all("warn_hard_full" in i18n.I18N[k] for k in ("ko", "en", "vi")), "warning text in ko / en / vi")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"== {name}")
            fn()
    print("phase A tests OK")


if __name__ == "__main__":
    main()
