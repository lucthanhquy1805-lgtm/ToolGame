"""rc12.3 (records_game/mSKCU724/r191609: elf, 116 s, 0 kills; records_game/mG1RN30H/r211558: knight, 108 s, 5 kills).

1. settings: a learned reach is dropped when learning is off, the config is written through a temp file, the UI
   saves as soon as a box changes (MainWindow._autosave), meta.json carries the config path
2. elf: learn_reach off = the learned 200 px is never used: every box <= 340 px (17 steps) is a target
3. elf: move_range 0 checks the drift in EVERY fight, near ones too -> the 54-81 px fight of r191609 that walked
   14 steps ends as range_walk; drifted > 2 steps off the start = a warning, never a walk
4. knight: candidates = boxes within move_range of the CROWN (now read on the leader's dot too), nearest the leader
   first; a monster already in melee reach adds no walk to the offset (tests/test_attack_range.py)
6. party members from their HP bars (vision/party_bars), only for the log since rc12.4; every
   fight_end says clicks / finisher, summary.json "fight_credit"
Run: python tests/test_rc12_3.py
"""
import glob
import json
import math
import os
import sys
import tempfile
import types
from dataclasses import asdict

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import Rec, check  # noqa: E402
from lineage_auto.features.targeting import iso_dist  # noqa: E402
from lineage_auto.features import leader as ld  # noqa: E402
from lineage_auto import characters  # noqa: E402
from lineage_auto.config.models import AccountSettings, AppSettings, ScanSettings  # noqa: E402
from lineage_auto.vision import party_bars, party_minimap  # noqa: E402

ELF = os.path.join(ROOT, "records_game", "mSKCU724", "r191609")
KNIGHT = os.path.join(ROOT, "records_game", "mG1RN30H", "r211558")
SOLO = os.path.join(ROOT, "records_game", "mSKCU724", "r135815")


class _Rec(Rec):
    def __getattr__(self, name):
        return lambda *a, **k: None


def _replay(rec, cls, **scan):
    import test_hunt_records as th
    r = th.Replay(rec, hunt_map="blessed_orc", zone=th.ZONE)
    meta = json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))
    conv = AccountSettings.from_dict({"character_class": cls, "scan": dict(meta["scan"], **scan)}).scan
    for k, v in asdict(conv).items():
        setattr(r.ctx.account.scan, k, v)
    r.ctx.account.character_class = cls
    r.ctx.character = characters.get(cls)
    r.ctx.state["offset"] = (0.0, 0.0)
    r.ctx.recorder = _Rec()
    r.targeting.char = th.CHAR
    return r, th


def test_settings():
    s = ScanSettings.from_dict({"learn_reach": False, "attack_range_px_learned": 200})
    check(s.attack_range_px_learned == 0, "learning off: the learned 200 px is dropped on load")
    s = ScanSettings.from_dict({"learn_reach": True, "attack_range_px_learned": 200})
    check(s.attack_range_px_learned == 200, "learning on: kept")
    from lineage_auto.config.store import ConfigStore
    with tempfile.TemporaryDirectory() as d:
        store = ConfigStore(os.path.join(d, "c.json"), os.path.join(d, "legacy.json"))
        app = AppSettings()
        app.accounts[0].scan.move_range = 5
        check(store.save(app) and not os.path.exists(store.path + ".tmp"), "saved through a temp file")
        check(store.load().accounts[0].scan.move_range == 5, "move_range 5 read back")
        # the UI's autosave: a box changed -> saved at the next poll, nothing written when nothing changed
        from lineage_auto.ui.main_window import MainWindow
        writes = []
        tab = types.SimpleNamespace(store=lambda: setattr(app.accounts[0].scan, "move_range", tab.value), value=5)
        win = types.SimpleNamespace(tabs=[tab], settings=app, translator=types.SimpleNamespace(lang="vi"),
                                    store=types.SimpleNamespace(save=lambda s: writes.append(s.accounts[0].scan.move_range)))
        MainWindow._autosave(win)
        MainWindow._autosave(win)
        tab.value = 3
        MainWindow._autosave(win)
        check(writes == [5, 3], f"autosave writes on a change only: {writes}")
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "recorder.py"), encoding="utf-8").read()
    check('"config_path"' in src, "meta.json names the config file it hunted with")


def test_elf_reach_r191609():
    if not os.path.exists(os.path.join(ELF, "frames.jsonl")):
        print("skip: r191609 not on this machine")
        return
    from lineage_auto.features.targeting import hand_reach_px
    r, th = _replay(ELF, "elf", learn_reach=False, attack_range_px=340)  # rc13.8: the reach is the measured px
    scan = r.ctx.account.scan
    check(scan.attack_range_px_learned == 0 and round(hand_reach_px(17, 1280, scan)) == 340,
          "learn_reach off: reach in use 340 px (17 steps), the saved 200 px gone")
    on = ScanSettings.from_dict(dict(json.load(open(os.path.join(ELF, "meta.json"), encoding="utf-8"))["scan"]))
    check(round(hand_reach_px(17, 1280, on)) == 200,
          "rc13.6: the game PC's saved 200 px is above the 60 % - 20 px floor (184 px) of 340")
    dropped = kept = 0
    for f in r.frames:
        for p in f["hits"]:
            d = iso_dist(p, th.CHAR)  # rc13.10: the reach is isometric
            if d <= 340:
                kept += not r.targeting.out_of_range(tuple(p), th.CHAR)
                dropped += r.targeting.out_of_range(tuple(p), th.CHAR)
    print(f"   boxes <= 340 px: {kept} targets, {dropped} dropped")
    check(kept > 0 and dropped == 0, "every box <= 340 px is a target")


def test_elf_drift_r191609():
    files = [os.path.join(ELF, f"f_{i:05d}.jpg") for i in range(5, 13)]
    if not all(os.path.exists(f) for f in files):
        print("skip: r191609 not on this machine")
        return
    from test_attack_range import CHAR, Ctx, Tg
    from lineage_auto.features import combat as cb
    real = [cv2.imread(f) for f in files]  # f_00005-06 standing, f_00007-12 the 14-step walk
    near = (CHAR[0] - 40, CHAR[1] + 40)  # ~57 px: the r191609 fight at 54-81 px

    def fight(move_range):
        ctx = Ctx("elf")
        ctx.account.scan.move_range = move_range
        ctx.account.melee_max_sec = 6.0
        ctx.frames = [real[0]] * 2 + real[1:]  # one frame per grab: one drift check every HOLD_DRIFT_SEC
        tg = Tg(ctx, near)
        cf = cb.CombatFeature(ctx, targeting=tg)
        cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
        cf.engage_ranged(types.SimpleNamespace(local=near, screen=ctx.rect().to_screen(*near)), ctx.rect(), CHAR)
        return ctx, cf
    ctx, cf = fight(0)
    walks = ctx.recorder.kinds("range_walk") + ctx.recorder.kinds("brake")
    end = ctx.recorder.kinds("fight_end")[-1]
    print(f"   move_range 0: {cf.last_outcome}, walks {walks}")
    check(cf.last_outcome in ("range_walk", "brake") and walks and walks[0]["dist"] < 100,
          "move_range 0: the 57 px fight that walked is stopped (rc12.5: brake right after the click)")
    check(end.get("clicks", 0) > 0 and end.get("finisher") and "mob_hp" in end, "fight_end: clicks + finisher")
    ctx, cf = fight(5)
    check(cf.last_outcome != "range_walk", "move_range 5 keeps the NEAR_KEEP exception (picture shaking)")
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "session.py"), encoding="utf-8").read()
    check("DRIFT_WARN_STEPS" in src and '"drift_warning"' in src, "drifted off the start: a warning, no walk")


def test_crown_r211558():
    files = sorted(glob.glob(os.path.join(KNIGHT, "f_*.jpg")))
    if not files:
        print("skip: r211558 not on this machine")
        return
    reads = [party_minimap.read(cv2.imread(f)) for f in files]
    seen = sum(v is not None for v in reads)
    print(f"   crown read on {seen}/{len(reads)} frames (rc12.2: 62)")
    check(seen >= 74, "the crown on the leader's orange dot is read (frames 9-20)")


tgm_near = __import__("lineage_auto.features.targeting", fromlist=["NEAR_FIRST_PX"]).NEAR_FIRST_PX


def test_knight_guard_r211558():
    if not os.path.exists(os.path.join(KNIGHT, "frames.jsonl")):
        print("skip: r211558 not on this machine")
        return
    r, th = _replay(KNIGHT, "knight")
    tg, scan = r.targeting, r.ctx.account.scan
    check(scan.move_range == 10 and scan.home_mode == "leader" and tg.guard(), "knight: guard, move_range 10")
    limit = tg.guard_px()  # rc13.5: the guard zone (scan.guard_px around the crown) replaced move_range px
    frames = took = far_kept = 0
    wrong = []
    for f in r.frames:
        img = cv2.imread(os.path.join(KNIGHT, f["file"]))
        tg.leader.update(img, 1280)
        if tg.leader.vec is None or not f["hits"]:
            continue
        frames += 1
        for p in map(tuple, f["hits"]):
            home = tg.from_home(p, th.CHAR)
            ok = not tg.out_of_range(p, th.CHAR)
            near = math.hypot(p[0] - th.CHAR[0], p[1] - th.CHAR[1]) <= tgm_near  # rc13.5: next to us = fought
            # rc13.11.23: standing by the seen leader a knight takes only what its hand reaches (no step to a box)
            want = tg.in_hand_reach(p, th.CHAR) if ld.standing(tg) else (home <= limit or near or tg.in_hand_reach(p, th.CHAR))
            if ok != want:
                wrong.append((f["file"], p, round(home), ok))
            took += ok
            far_kept += ok and math.hypot(p[0] - th.CHAR[0], p[1] - th.CHAR[1]) > 200
    print(f"   {frames} crowned frames: {took} boxes within move_range of the crown, {far_kept} of them > 200 px "
          "from the knight (the attack range does not limit a melee class)")
    check(not wrong, f"kept = the hand reach while standing by the crown, on every box: {wrong[:5]}")
    check(frames >= 50 and far_kept == 0, "rc13.11.23: no box past 200 px of the knight is a target while it stands")


def test_party_bars():
    for rec, most in ((ELF, 2), (KNIGHT, 2)):
        files = sorted(glob.glob(os.path.join(rec, "f_*.jpg")))
        if not files:
            print(f"skip: {rec} not on this machine")
            continue
        counts = [len(party_bars.members(cv2.imread(f), (640, 380))) for f in files]
        print(f"   {os.path.basename(rec)}: members per frame {sorted(set(counts))}, frames with one {sum(c > 0 for c in counts)}")
        check(max(counts) <= most and sum(c > 0 for c in counts) == len(counts), "the 2 other members, never more")
    files = sorted(glob.glob(os.path.join(SOLO, "f_*.jpg")))
    if files:
        check(not any(party_bars.members(cv2.imread(f), (640, 380)) for f in files), "solo hunt r135815: nobody")
    img = cv2.imread(os.path.join(ELF, "f_00003.jpg")) if os.path.exists(os.path.join(ELF, "f_00003.jpg")) else None
    if img is not None:
        got = party_bars.members(img, (640, 380))
        check(any(math.hypot(x - 600, y - 357) < 15 for x, y in got), f"the crowned member above the elf: {got}")


def test_team_order_and_credit():
    from lineage_auto.features import combat as cb
    from lineage_auto.runtime.recorder import Recorder
    rec = types.SimpleNamespace(counts={})
    rec.count = lambda name, n=1: rec.counts.__setitem__(name, rec.counts.get(name, 0) + n)
    for attacked, fin in ((True, "self"), (True, "team"), (False, "unknown"), (True, "none")):
        Recorder.credit(rec, attacked, fin)
    check(Recorder.credit_summary(rec) == {"attacked": 3, "no_attack": 1, "killed_by_us": 1, "killed_by_team": 1,
                                          "unknown": 1, "not_killed": 1}, "fight_credit summary")
    fake = types.SimpleNamespace(ctx=types.SimpleNamespace(state={"char": (640, 380)}, rect=lambda: None),
                                 _grab=lambda rect: None)
    old = party_bars.members
    try:
        party_bars.members = lambda frame, char=None: [(700, 300)]
        check(cb.CombatFeature._finisher(fake, "chat_kill", "chat", (700, 300)) == "self", "our kill line: self")
        check(cb.CombatFeature._finisher(fake, "gone", "none", (720, 310)) == "team", "box gone by a member: team")
        check(cb.CombatFeature._finisher(fake, "gone", "none", (300, 600)) == "unknown", "gone, nobody near: unknown")
        check(cb.CombatFeature._finisher(fake, "lost", "none", (700, 300)) == "none", "we left it: none")
    finally:
        party_bars.members = old
    src = open(os.path.join(ROOT, "lineage_auto", "features", "targeting.py"), encoding="utf-8").read()
    check("unique.sort(key=busy)" not in src,
          "rc12.4: no party-aware order any more (the whole party on one target); rc13.2 only drops boxes ON a member")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"== {name}")
            fn()
    print("rc12.3 tests OK")


if __name__ == "__main__":
    main()
