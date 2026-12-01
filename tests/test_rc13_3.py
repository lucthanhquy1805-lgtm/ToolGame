"""rc13.3 (elf m6TSP63T/20261201_214113 + customer video LC_2026_12_01_214230): shoot without pauses, never walk home
in the middle of a hunt, follow the right orc and drop a lock that takes no damage, a lighter detector.

1. pace: a ranged hand attack clicks the newest box every scan.attack_click_sec (0.7 s), a walking monster too; the
   spots are hovered again only when the box moved > SAME_SPOT_PX or the last read had no sword.
2. go_home: a standing class walks home only from wander, after HOME_QUIET_SEC with no fight / monster in reach and
   with a minimap position (else event home_skip). Replay of the 57 go_home walks of 214113.
3. the lock follows the nearest box within RANGED_FOLLOW_PX; LOCK_NO_DAMAGE_SEC with no damage sign = no_damage_lock
   (spot skipped NO_DAMAGE_BAN_SEC); a ranged fight is capped at RANGED_CAP_SEC. Replay of the 214113 fights.
4. detector: an elf is no longer forced to 640, fights at 320 at most 2/s, cpu_throttle over 85 % for 10 s.
5. the party panel is blanked for YOLOX only (a copy): read_panel still reads the raw frame; wrong-map red line.
Run: python tests/test_rc13_3.py
"""
import glob
import json
import os
import sys
import time
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Rec, Tg, check, texture  # noqa: E402
from test_rc12_6 import MovingTg, _fight  # noqa: E402
from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import exploration as ex  # noqa: E402
from lineage_auto.features.targeting import pick_chase_center, pick_nearest  # noqa: E402

REC = os.path.join(ROOT, "records_game", "m6TSP63T", "20261201_214113_hunt")
VIDEO = os.path.join(ROOT, "records_game", "hard_cases", "work", "video_20261201_214230")


def events(rec):
    with open(os.path.join(rec, "events.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_config():
    s = ScanSettings.from_dict({})
    check(s.attack_click_sec == 0.7, "scan.attack_click_sec default 0.7 s")
    check(ScanSettings.from_dict({"attack_click_sec": 0.1}).attack_click_sec == 0.4
          and ScanSettings.from_dict({"attack_click_sec": 9}).attack_click_sec == 1.5, "clamped to 0.4-1.5 s")
    check(ScanSettings.from_dict(s.__dict__).attack_click_sec == 0.7, "config round trip")
    from lineage_auto.ui import i18n
    for lang in ("ko", "en", "vi"):
        check("scan_click_sec" in i18n.I18N[lang] and "warn_wrong_map" in i18n.I18N[lang], f"UI strings {lang}")
    from lineage_auto.ui.panels import scan_panel
    check(any(f[0] == "attack_click_sec" for f in scan_panel.FIELDS) and "attack_click_sec" in scan_panel.BASIC,
          "Hunt tab: click pace (s) in the basic box")


def _gaps(clicks_t):
    return [b - a for a, b in zip(clicks_t, clicks_t[1:])]


class TimedIn:
    """Wraps the double's input log with click times."""

    def __init__(self, inp):
        self.inp, self.times = inp, []

    def click_at(self, x, y, settle=0.0):
        self.times.append(time.time())
        self.inp.click_at(x, y)

    def __getattr__(self, name):
        return getattr(self.inp, name)


def _timed_fight(point, cap, tg_factory=None):
    ctx = Ctx("elf")
    timed = ctx.input = TimedIn(ctx.input)
    tg = tg_factory(ctx) if tg_factory else None
    ctx, cf, tg, clicks = _fight(point, [texture()], cap=cap, tg=tg, ctx=ctx)
    return ctx, cf, timed


def test_pace():
    """1: still box 4 s -> a click every ~0.7 s (<= 1 s), ONE hover; a walking box -> clicks keep coming."""
    ctx, cf, timed = _timed_fight((CHAR[0] + 150, CHAR[1]), 4.0)
    gaps = _gaps(timed.times)
    moves = [x for x in timed.inp.log if x[0] == "move"]
    print(f"   still: {len(timed.times)} clicks in 4 s, gaps {[round(g, 2) for g in gaps]}, hovers {len(moves)}")
    check(len(timed.times) >= 5 and max(gaps) <= 1.0, "still box: <= 1 s a click (214113: ~2.3 s)")
    check(len(moves) == 1, "still box: the spots are hovered once, not before every click")
    ctx, cf, timed = _timed_fight((CHAR[0] + 250, CHAR[1]), 4.0,
                                  lambda c: MovingTg(c, (CHAR[0] + 250, CHAR[1]), 40))
    gaps = _gaps(timed.times)
    print(f"   walking: {len(timed.times)} clicks, gaps {[round(g, 2) for g in gaps]}")
    check(len(timed.times) >= 5 and max(gaps) <= 1.0, "a walking monster is shot at the same pace (rc12.6: 1 click)")


def test_no_damage_lock():
    """3: no damage sign for LOCK_NO_DAMAGE_SEC -> no_damage_lock, spot skipped; caps 8 / 12 s."""
    check(cb.LOCK_NO_DAMAGE_SEC == 8.0 and cb.NO_DAMAGE_BAN_SEC == 10.0 and cb.RANGED_CAP_SEC == 12.0,
          "8 s without damage, ban 10 s, ranged cap 12 s (was scan.melee_max_sec 26)")
    old = cb.LOCK_NO_DAMAGE_SEC
    cb.LOCK_NO_DAMAGE_SEC = 1.0  # same rule, shorter wait for the test
    try:
        ctx, cf, tg, clicks = _fight((CHAR[0] + 150, CHAR[1]), [texture()], cap=26.0)
    finally:
        cb.LOCK_NO_DAMAGE_SEC = old
    end = ctx.recorder.kinds("fight_end")[-1]
    print(f"   {end['outcome']} after {end['seconds']} s, {end['clicks']} clicks, blocked {tg.blocked}")
    check(end["outcome"] == "no_damage_lock" and end["seconds"] < 2 and tg.blocked, "lock dropped, spot blocked")


def test_follow():
    """3: 214113 t=97-123 - an orc walks (648,86) -> (651,275) past a still box at (593,281); the ranged lock
    follows the walker (nearest within 80 px) whichever way it walks."""
    path = [(648, 86 + 27 * i) for i in range(8)]  # 27 px per detection, ~ the orc's walk at 2-3 detections/s
    other = (593, 281)
    lock_new = lock_old = path[0]
    for p in path[1:]:
        lock_new = pick_nearest(lock_new, [other, p], cb.RANGED_FOLLOW_PX) or lock_new
        lock_old = pick_chase_center(lock_old, [other, p], char_xy=(640, 400)) or lock_old
    print(f"   new lock {lock_new}, old lock {lock_old}, orc at {path[-1]}")
    check(lock_new == path[-1], "the lock ends on the walking orc")
    check(pick_nearest((0, 0), [(81, 0)], 80) is None, "nothing within 80 px = no box this detection")


def test_replay_214113():
    """2/3 on the recorded events: go_home walks and fight lengths, before -> after."""
    if not os.path.exists(os.path.join(REC, "events.jsonl")):
        print("skip: 214113 not on this machine")
        return
    ev = events(REC)
    ends = [e for e in ev if e["kind"] == "fight_end"]
    walks = [e for e in ev if e["kind"] == "wander" and e["why"] == "go_home"]
    spans = [(e["t"] - e["seconds"], e["t"]) for e in ends]

    # go_home: every recorded walk again through wander, with the fight ends at their recorded times
    kept = 0
    for w in walks:
        last_end = max((b for a, b in spans if b <= w["t"]), default=None)
        ctx = Ctx("elf")
        ctx.account.scan.move_range = 1
        ctx.sleep = lambda t: True
        if last_end is not None:
            ctx.state["fight_end_t"] = time.monotonic() - (w["t"] - last_end)
        ctx.state["offset"] = (w["home_dist"] * 20.0, 0.0)
        tg = types.SimpleNamespace(odo=types.SimpleNamespace(pos=(0.0, 0.0), epoch=0), minimap=types.SimpleNamespace(clear_to=lambda *a: True),
                                   char=CHAR, last_monsters=[], ranged=lambda: True, has_spell=lambda: False,
                                   in_hand_reach=lambda p: False, shot_reach=lambda: 380,
                                   steps_from_home=lambda: w["home_dist"], step_px=lambda: 20.0)
        e = ex.ExplorationFeature(ctx, targeting=tg)
        e.wander(ctx.rect(), CHAR)
        kept += bool([x for x in ctx.input.log if x[0] == "click"])
    soon = sum(1 for w in walks if any(0 <= w["t"] - b < ex.HOME_QUIET_SEC for a, b in spans))
    print(f"   go_home walks: {len(walks)} recorded, {soon} within {ex.HOME_QUIET_SEC:.0f} s of a fight end; "
          f"rc13.3 keeps {kept}")
    check(len(walks) == 57 and kept <= len(walks) - soon, "no walk home within 5 s of a fight")
    check(not any(a < w["t"] < b for w in walks for a, b in spans), "no go_home inside a fight")

    # no minimap = no walk, event home_skip
    ctx = Ctx("elf")
    ctx.account.scan.move_range = 1
    ctx.sleep = lambda t: True
    tg = types.SimpleNamespace(odo=types.SimpleNamespace(pos=None, epoch=0), minimap=None, char=CHAR,
                               last_monsters=[], ranged=lambda: True, has_spell=lambda: False,
                               steps_from_home=lambda: 19.0, step_px=lambda: 20.0)
    e = ex.ExplorationFeature(ctx, targeting=tg)
    e.wander(ctx.rect(), CHAR)
    skip = ctx.recorder.kinds("home_skip")
    check(not [x for x in ctx.input.log if x[0] == "click"] and skip and skip[0]["why"] == "no_minimap",
          "19 steps by the offset, no minimap position: no walk, event home_skip no_minimap")

    # fights: the 8 s rule and the pace on the recorded fights
    kills = [e for e in ends if e["outcome"] == "chat_kill"]
    long_dead = [e for e in ends if e["outcome"] not in cb.KILL_OUTCOMES and e["seconds"] > cb.LOCK_NO_DAMAGE_SEC]
    saved = sum(e["seconds"] - cb.LOCK_NO_DAMAGE_SEC for e in long_dead)
    pace = sum(e["seconds"] for e in kills) / sum(e["clicks"] for e in kills)
    per_kill = sum(e["clicks"] for e in kills) / len(kills)
    print(f"   fights: {len(ends)}, cap {sum(e['outcome'] == 'cap' for e in ends)} "
          f"({sum(e['seconds'] for e in ends if e['outcome'] == 'cap'):.0f} s); {len(long_dead)} non-kill fights "
          f"over 8 s -> no_damage_lock, {saved:.0f} s back")
    print(f"   kills: {len(kills)}, {sum(e['seconds'] for e in kills) / len(kills):.1f} s and {per_kill:.1f} clicks "
          f"each = {pace:.1f} s a click; at 0.7 s a click: ~{per_kill * 0.7:.1f} s a kill")
    check(pace > 1.5 and per_kill * 0.7 < cb.LOCK_NO_DAMAGE_SEC, "a kill fits in 8 s at the new pace")


def test_summary():
    from lineage_auto.runtime.recorder import Recorder
    rec = Recorder.__new__(Recorder)
    rec._fights, rec.counts, rec._timings = {}, {"hand_clicks": 8, "kill_clicks": 6}, {}
    rec.mode, rec.frames, rec.clock, rec.started = "hunt", 0, lambda: 60.0, 0.0
    rec.fight("chat_kill", 4.0, True)
    rec.fight("gone", 2.0, False)
    s = rec.summary()
    check(s["clicks_per_min"] == 8.0 and s["kill_fight_avg_s"] == 4.0 and s["clicks_per_kill"] == 6.0,
          "summary clicks_per_min / kill_fight_avg_s / clicks_per_kill")


def test_detector():
    from lineage_auto.runtime import detector as det
    check(not hasattr(det, "GPU_ELF_SIZE"), "no forced 640 for the elf on DirectML")
    ctx = Ctx("elf")
    ctx.account.hunt_map = "fallen_blessed"
    ctx.account.scan.input_size, ctx.account.scan.detect_fps, ctx.account.scan.lock_keep = 416, 3, 1
    ctx.account.scan.detect_provider = "cpu"
    d = det.DetectorThread(ctx)
    ctx.state["fight_until"] = time.monotonic() + 5
    mode = d._mode(1)
    print(f"   elf: search {d.size} @ {d.fps['search']}/s, fight {mode[0]} @ {d.fps['fight']}/s")
    check(d.size == 416 and mode[0] == 320 and mode[3] == "fight" and d.fps["fight"] <= 2,
          "elf: search at scan.input_size 416, fight at 320, fight <= 2/s")
    d.fps = {"search": 3, "fight": 2}
    check(not d._cpu_guard(80) and d.fps == {"search": 3, "fight": 2}, "80 % = no change")
    check(d._cpu_guard(90) and d.fps == {"search": 2, "fight": 1}, "90 % for 10 s = one step down")
    d._cpu_guard(95), d._cpu_guard(95)
    check(d.fps == {"search": 1, "fight": 1} and ctx.recorder.kinds("cpu_throttle"), "never under 1/s, event")
    ctx = Ctx("knight")
    ctx.account.hunt_map, ctx.account.scan.input_size = "fallen_blessed", 416
    ctx.account.scan.detect_provider = "cpu"
    d = det.DetectorThread(ctx)
    ctx.state["fight_until"] = time.monotonic() + 5
    check(d._mode(1)[0] == 416, "a melee class fights at its own size (unchanged)")


def test_party_blank():
    """5: 0 boxes on the party panel; the blank is a copy for YOLOX only - read_panel reads the raw frame."""
    from lineage_auto.vision import party_bars, yolox_mobs
    from lineage_auto.vision.geometry import play_max_radius
    files = sorted(glob.glob(os.path.join(VIDEO, "f_*.jpg")))
    if not files:
        print("skip: video frames not on this machine")
        return
    # frames whose boxes sat under the minimap / on the panel before rc13.3
    names = [167, 171, 173, 175, 181, 201, 209, 221, 223, 225, 233, 235, 15, 77, 197]
    inside = 0
    for n in names:
        im = cv2.imread(os.path.join(VIDEO, f"f_{n:05d}.jpg"))
        before = im.copy()
        hits, _f, _d = yolox_mobs.detect(im, 640, 380, play_max_radius(1280, 960, 640, 380),
                                         map_key="fallen_blessed", conf=0.3, size=416, roi=False)
        inside += sum(1 for x, y in hits if x < 115 and 120 <= y < 250)
        check((im == before).all(), f"f_{n:05d}: the frame itself is not touched") if n == names[0] else None
        rows = party_bars.read_panel(im)
        if n == names[0]:
            print(f"   read_panel on the raw frame: {len(rows)} rows")
            check(len(rows) >= 3, "the party panel still reads (support / heal use the raw frame)")
    check(inside == 0, f"{len(names)} frames: 0 boxes under the minimap / party buttons "
                       f"(x < 115, y 120-250; 11 in the video)")
    import re
    callers = [p for p in glob.glob(os.path.join(ROOT, "lineage_auto", "**", "*.py"), recursive=True)
               if re.search(r"_blank_play_hud\(", open(p, encoding="utf-8").read())]
    check([os.path.basename(p) for p in callers] == ["yolox_mobs.py"], "_blank_play_hud is only used for YOLOX")


def test_wrong_map():
    from lineage_auto.ui.panels.control_panel import ControlPanel
    from lineage_auto.config.models import AccountSettings
    panel = types.SimpleNamespace(account=AccountSettings())
    panel.account.hunt_map = "blessed_orc"
    panel.account.record.real_map = "타락한 축복의 땅의 봄"
    check(ControlPanel._ground_of_map(panel) == "fallen_blessed", "blessed_orc on 타락한 축복의 땅 -> red line")
    panel.account.hunt_map = "fallen_blessed"
    check(ControlPanel._ground_of_map(panel) is None, "the right ground -> no line")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            fn()
    print("ALL OK")
