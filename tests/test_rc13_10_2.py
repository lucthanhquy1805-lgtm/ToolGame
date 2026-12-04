"""rc13.10.2: 해적섬 safety layer on real frames (records_game/20261204_061327_observe, 20261202_012315_observe).

- vision/zone_label: "Safety zone" (blue, village) vs "Normal zone" / "Combat zone"; a blue spell behind the label
  (012315 f_00330) reads safety once, so targeting needs SAFETY_READS in a row.
- targeting.name_gate: the hovered name decides in a strict_names catalog (pirate_island): a listed monster passes,
  작은 상자 / 슬라임 are refused (spot banned NAME_BAN_SEC, event name_reject), an unread name passes outside a Safety
  zone and is refused inside one; other catalogs are never gated.
The session loop itself: tests/test_combat_e2e.py i.
"""
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto import monsters  # noqa: E402
from lineage_auto.features import targeting as tg  # noqa: E402
from lineage_auto.vision import zone_label  # noqa: E402
from lineage_auto.vision.name_reader import NameReader  # noqa: E402

R061 = os.path.join(ROOT, "records_game", "20261204_061327_observe")
R012 = os.path.join(ROOT, "records_game", "20261202_012315_observe")
R224 = os.path.join(ROOT, "records_game", "20261204_224029_observe")  # rc13.10.3: the village
FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def frame(rec, n):
    p = os.path.join(rec, f"f_{n:05d}.jpg")
    return cv2.imread(p) if os.path.exists(p) else None


def catalog(key):
    return next(c for c in monsters.load_all() if c.key == key)


class Rec:
    def __init__(self):
        self.events = []

    def event(self, kind, **k):
        self.events.append((kind, k))

    def count(self, *a):
        pass


def gate_of(cat):
    t = tg.TargetingFeature.__new__(tg.TargetingFeature)
    t.ctx = types.SimpleNamespace(state={}, recorder=Rec())
    t.name_reader = NameReader(cat)
    t._name_bans, t._bans = [], []
    t.char, t.minimap = None, None
    t.clock = lambda: 0.0
    t.odo = types.SimpleNamespace(epoch=0, world=lambda *a: None)
    return t


def test_zone_label():
    f289, f253, f330 = frame(R061, 289), frame(R061, 253), frame(R012, 330)
    if f289 is None or f253 is None:
        print("skip: 061327 frames not on this machine")
        return
    check(zone_label.read(f289) == "safety", "061327 f_00289 (village): Safety zone")
    check(zone_label.read(f253) == "other", "061327 f_00253: Normal zone")
    if f330 is not None:
        t = gate_of(catalog("pirate_island"))
        for f in (f253, f330, f253):
            t._read_zone(f)
        check(not t.ctx.state.get("safety_zone"), "012315 f_00330 (blue spell behind the label) alone is no Safety zone")
        t._read_zone(f289)
        t._read_zone(f289)
        check(t.ctx.state.get("safety_zone") is True, "two Safety reads in a row = safety_zone")


def test_name_gate():
    f253, f023 = frame(R061, 253), frame(R061, 23)
    if f253 is None or f023 is None:
        return
    t = gate_of(catalog("pirate_island"))
    check(t.name_gate((220, 330), frame=f253) == "name_not_monster", "작은 상자 (f_00253) is refused")
    check(t.is_banned((225, 335)) and t.ctx.recorder.events[-1][0] == "name_reject"
          and t.ctx.recorder.events[-1][1]["name"] == "작은 상자", "the spot is banned + name_reject {name}")
    check(t.name_gate((1037, 552), frame=f023) is None, "와일드 베놈 (f_00023) passes")
    check(t.name_gate((640, 700), frame=f023) is None, "no name read outside a Safety zone passes")
    t.ctx.state["safety_zone"] = True
    check(t.name_gate((640, 700), frame=f023) == "safety_zone", "no name read inside a Safety zone is refused")
    check(t.name_gate((1037, 552), frame=f023) is None, "a listed monster passes even there")
    other = gate_of(catalog("blessed_orc"))
    other.ctx.state["safety_zone"] = True
    check(other.name_gate((220, 330), frame=f253) is None, "blessed_orc (no strict_names): never gated")
    f070 = frame(R224, 70)
    if f070 is not None:  # the pen wolves show the ATTACK cursor
        t = gate_of(catalog("pirate_island"))
        check(t.name_gate((251, 499), frame=f070) == "name_not_monster", "224029 f_00070: 늑대 (village pen) is refused")


def test_blue_name():
    """rc13.10.3: a blue name over the hover (another player / a member) is refused everywhere in the zone."""
    f023 = frame(R061, 23)
    if f023 is None:
        return
    img = f023.copy()
    tpl = cv2.imread(os.path.join(ROOT, "lineage_auto", "data", "monsters", "names", "pirate_island", "mad_lizardman.png"), 0)
    ph, pw = tpl.shape
    img[400 - 30 - ph:400 - 30, 640 - pw // 2:640 - pw // 2 + pw][tpl > 127] = (255, 0, 0)
    t = gate_of(catalog("pirate_island"))
    check(t.name_gate((640, 400), frame=img) == "player_name", "a blue name outside the village: player_name")


if __name__ == "__main__":
    test_zone_label()
    test_name_gate()
    test_blue_name()
    print("rc13.10.2 tests " + ("OK" if not FAILS else f"FAILED ({len(FAILS)})"))
    sys.exit(1 if FAILS else 0)
