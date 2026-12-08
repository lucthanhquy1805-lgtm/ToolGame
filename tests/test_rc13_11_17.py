"""rc13.11.17: a party member is known by the letters of the name whatever the scene behind the panel (real pictures of
records_game/mLQC72HT), old saved pictures are taken over and merged, a "buff only" list that fits nobody is never silent,
the return scroll goes first, is checked and pressed again. The 6-member party: tests/test_combat_e2e.py p.

Run: python tests/test_rc13_11_17.py
"""
import glob
import itertools
import json
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from test_attack_range import check  # noqa: E402
from lineage_auto.config.models import AccountSettings, SupportMember  # noqa: E402
from lineage_auto.features import survival as sv  # noqa: E402
from lineage_auto.runtime.context import HotbarPages  # noqa: E402
from lineage_auto.vision import party_bars, scene  # noqa: E402

READ_PANEL = party_bars.read_panel
REC = os.path.join(ROOT, "records_game", "mLQC72HT", "rc131116_1208")
NAMES = ("여걸이", "길이", "따랑해영아", "따랑해형", "길이다")  # rows 2-6 in every picture


def _pictures():
    """[(file, {name: sig})] of the real frames (the members in range)."""
    out = []
    for path in sorted(glob.glob(os.path.join(REC, "*_hunt", "f_*.jpg"))):
        rows = READ_PANEL(cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR))
        out.append((path[-30:], {NAMES[r["row"] - 1]: r["sig"] for r in rows if r["row"] and r["sig"]}))
    return out


def _saved():
    cfg = json.load(open(os.path.join(REC, "lineage_auto_config.json"), encoding="utf-8"))
    return [SupportMember.from_dict(m) for m in cfg["accounts"][0]["support"]["members"]]


# ---------------------------------------------------------------- names
def test_real_names():
    data = [(n, s, f) for f, sigs in _pictures() for n, s in sigs.items()]
    if not data:
        print("SKIP mLQC72HT is not on this machine")
        return
    same, other = [], []
    for a, b in itertools.combinations(data, 2):
        (same if a[0] == b[0] else other).append((round(party_bars.sig_similarity(a[1], b[1]), 2), a[0], a[2], b[0], b[2]))
    print(f"   one member {len(same)} pairs >= {min(same)[0]}, two members {len(other)} pairs <= {max(other)[0]}")
    check(min(same)[0] >= party_bars.SIG_SAME + 0.1, f"one member, every scene: the same name ({min(same)})")
    check(max(other)[0] <= party_bars.SIG_SAME - 0.2, f"two members never ({max(other)})")


def test_old_config_taken_over():
    """The game PC's 8 saved members (5 people, the scene in every picture) against each record's own pictures."""
    from test_rc13_11_4 import Party, _party_buff, setup
    if not os.path.isdir(REC):
        print("SKIP mLQC72HT is not on this machine")
        return
    want = {"여걸이": True, "길이다": True, "길이": True, "따랑해영아": False, "따랑해형": True}
    for file, sigs in [p for p in _pictures() if len(p[1]) == 5][::4]:
        feat, ctx, clock, events, _rect = setup(Party([100] * 6), spells=[_party_buff()])
        feat.settings.members = _saved()
        for _ in range(6):
            rows = feat.identify([{"row": NAMES.index(n) + 1, "sig": s, "grey": False} for n, s in sigs.items()])
            clock.now += 0.2
        got = {NAMES[r["row"] - 1]: feat.member(r["name_key"]) for r in rows}
        check(all(got.values()) and {n: m.only for n, m in got.items()} == want and len(feat.settings.members) == 5,
              f"{file}: 8 saved -> 5 people, the right ones ticked ({ {n: m and m.only for n, m in got.items()} })")
        for file2, sigs2 in _pictures():  # and every other picture knows them again
            rows = feat.identify([{"row": NAMES.index(n) + 1, "sig": s, "grey": False} for n, s in sigs2.items()])
            assert all(feat.member(r["name_key"]) is got[NAMES[r["row"] - 1]] for r in rows), f"not known again in {file2}"
        check(len(feat.settings.members) == 5, "no member added twice")


def test_never_merge_two_people():
    from test_rc13_11_4 import Party, _party_buff, setup
    pics = [p[1] for p in _pictures() if "길이" in p[1] and "길이다" in p[1]]
    if not pics:
        print("SKIP mLQC72HT is not on this machine")
        return
    feat, *_ = setup(Party([100] * 3), spells=[_party_buff()])
    feat.settings.members = [m for m in _saved() if m.only][1:2]  # 길이다 alone, an old picture
    for _ in range(4):  # 길이다 is out of the party: 길이 must not take the entry
        rows = feat.identify([{"row": 1, "sig": pics[0]["길이"], "grey": False}])
    check(feat.member(rows[0]["name_key"]) is None, "길이 is not 길이다")


def test_not_in_list_and_no_match():
    from test_rc13_11_4 import Party, _party_buff, _ticks, setup
    feat, ctx, clock, events, rect = setup(Party([100] * 4), spells=[_party_buff()])
    feat.settings.members = [SupportMember(sig="nobody", only=True)]
    _ticks(feat, rect, clock, 12)
    for _ in range(40):
        clock.now += 1.0
        feat.tick(rect)
    skips = [e["member"] for e in events if e["kind"] == "skill_skip" and e["reason"] == "not_in_only_list"]
    lost = [e for e in events if e["kind"] == "buff_only_no_match"]
    check(sorted(skips) == ["row2", "row3", "row4"], f"not_in_only_list once each a round ({skips})")
    check(len(lost) == 2 and ctx.state["support_only_no_match"], f"buff_only_no_match every 30 s ({len(lost)})")
    feat.settings.members[0].sig = feat.identify(party_bars.read_panel("f"))[1]["name_key"]
    feat.tick(rect)
    check(not ctx.state["support_only_no_match"] and ctx.state["support_match"] == ["#1 ✓", "", ""],
          f"matched: no line, the table says who ({ctx.state['support_match']})")
    check(feat.clean_members() == 0, "clean keeps a ticked member")


# ---------------------------------------------------------------- town
FIELD = np.random.default_rng(1).integers(0, 255, (60, 80, 3), np.uint8)
FIELD = cv2.resize(FIELD, (1280, 960), interpolation=cv2.INTER_CUBIC)
TOWN = cv2.resize(np.random.default_rng(2).integers(0, 255, (60, 80, 3), np.uint8), (1280, 960),
                  interpolation=cv2.INTER_CUBIC)


class Game(HotbarPages):
    """A health context with a fake clock: ``works`` = the press that takes us to town (0 = none)."""

    def __init__(self, hp, works=1, pct=40):
        self.now, self.hp, self.works, self.keys, self.counts, self.events = 1000.0, hp, works, [], {}, []
        self.account = AccountSettings()
        h = self.account.health
        h.return_town, h.return_pct, h.return_page, h.return_key = True, pct, "F1", "F8"
        self.state, self.running = {"hp_abs": (hp, 100)}, True
        self.input = types.SimpleNamespace(press=self.key, double_press=self.key, release_left=lambda: None,
                                           release_all=lambda: None)
        self.recorder = types.SimpleNamespace(
            count=lambda k, n=1: self.counts.__setitem__(k, self.counts.get(k, 0) + n),
            event=lambda k, **d: self.events.append(k), snap=lambda f, w: None)
        self.grabber = types.SimpleNamespace(grab_bgr=lambda r: self.frame())
        self.log = lambda m: None

    def key(self, k):
        self.keys.append(k)

    def frame(self):
        return TOWN if self.works and self.keys.count("F8") >= self.works else FIELD

    def read_hp(self, _r):
        self.state["hp_source"] = "hud"
        return self.hp

    def read_mp(self, _r):
        return 100

    def can_cast(self, *_a):
        return True

    def rect(self):
        return None

    def sleep(self, s):
        self.now += s

    def feature(self):
        f = sv.HealthFeature(self)
        f.cancel_aim = lambda *_a: None
        return f


def _town(hps, **kw):
    """Feed HP reads 0.5 s apart until check_death says stop."""
    g = Game(hps[0], **kw)
    sv.time = types.SimpleNamespace(time=lambda: g.now, monotonic=lambda: g.now, sleep=g.sleep)
    real, sv.poll_escape = sv.poll_escape, lambda c: None
    try:
        f = g.feature()
        for i, hp in enumerate(hps):
            g.hp = hp
            if f.check_death(None):
                return g, f, i
            g.now += 0.5
        return g, f, None
    finally:
        sv.time, sv.poll_escape = time, real


def test_town_first():
    g, f, i = _town([66, 60, 53, 36, 40, 43, 39])  # mG1RN30H 17:25: pressed at the last read, 9 s late
    check(f.returned and i <= 3 and "F8" in g.keys, f"pressed at read {i}, not after the heals")
    low = g.keys.index("F8")
    check("F8" not in g.keys[:low] and g.keys[low:] == ["F8"], f"no heal between the threshold and the scroll ({g.keys})")
    g, f, i = _town([9, 9])
    check(f.returned and i == 1 and g.keys == ["F8"], f"HP standing still under the threshold: 2 reads, no heal ({g.keys})")
    g, f, i = _town([36, 41, 36])
    check(f.returned and i == 2, "a heal over the threshold in between does not reset the count")
    g, f, i = _town([80, 70, 58])
    check(f.returned and g.hp == 58, "falling 22 % in 1 s at 58 %: the scroll before HP is under 40 %")
    g, f, i = _town([90, 88, 85, 80, 76, 74, 74, 74])
    check(not f.returned and "F8" not in g.keys, "a slow fall far from the threshold: no scroll")


def test_town_checked():
    g, f, _i = _town([9, 9], works=2)
    check(f.returned and g.keys.count("F8") == 2 and g.counts.get("town_ok") == 1, f"pressed again until it works ({g.keys})")
    check(g.counts["town_press_n"] == 2, "town_press_n")
    g, f, i = _town([9, 9, 9, 9], works=0)
    check(not f.returned and i is None and g.keys.count("F8") == 3, f"no effect: 3 presses, the hunt goes on ({g.keys})")
    check(g.state["town_failed"] == "F1+F8" and g.counts.get("town_fail") == 1 and "town_failed" in g.events,
          "town_failed is said")
    check("F5" in g.keys[g.keys.index("F8"):], f"it heals on ({g.keys})")


def test_scroll_slot():
    g = Game(100)
    f = g.feature()
    real = sv.hotbar.open_page, sv.hotbar.slot_empty
    try:
        sv.hotbar.open_page, sv.hotbar.slot_empty = lambda fr: "F1", lambda fr, k: True
        f._check_scroll()
        check(g.state["town_slot_empty"] == "F1+F8", "an empty scroll slot is said at Start")
        sv.hotbar.slot_empty = lambda fr, k: False
        f._check_scroll()
        check(g.state["town_slot_empty"] is None, "a full one is not")
    finally:
        sv.hotbar.open_page, sv.hotbar.slot_empty = real


def test_scene():
    moved = np.roll(FIELD, (60, -80), (0, 1))
    check(not scene.changed(FIELD, moved) and scene.changed(FIELD, TOWN), "a few steps are the same place, the town is not")
    files = sorted(glob.glob(os.path.join(ROOT, "records_game", "20261207_101410_hunt", "f_*.jpg")))[:40]
    village = sorted(glob.glob(os.path.join(ROOT, "records_game", "20261204_061327_observe", "f_003*.jpg")))[:3]
    if files and village:
        a, b, v = cv2.imread(files[0]), cv2.imread(files[1]), cv2.imread(village[0])
        check(not scene.changed(a, b) and scene.changed(a, v), "real pictures too")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print("all ok")
