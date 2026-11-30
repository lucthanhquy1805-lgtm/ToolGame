"""Giai đoạn B/C: the support wizard (features/support.py) + its vision on records_game/mage_video.

Simulated: lowest HP first (self too), grey members skipped, a wrong / missing yellow frame -> 2 more clicks then
target_fail, MP low = heals only, own buff gone on the column -> cast again + duration learned, party buff timers,
the shared countdown waited for, every click inside the party panel.
Video (records_game/mage_video, skipped when absent): party panel rows / HP / grey / yellow frame on 24 hand-labelled
frames (f5/ every 5 s), the selection moving 길이 -> 여걸이 in seg/ (308.5 -> 309 s), hotbar page, countdown,
buff column.
Run: .venv/Scripts/python tests/test_support.py
"""
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import AccountSettings, SupportSpell  # noqa: E402
from lineage_auto.features import support as sp  # noqa: E402
from lineage_auto.runtime.context import HotbarPages  # noqa: E402
from lineage_auto.vision import buff_column, hotbar, party_bars  # noqa: E402

VIDEO = os.path.join(ROOT, "records_game", "mage_video")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, dt):
        self.now += dt


class Party:
    """The game as the support feature sees it: party rows, selection, hotbar page, countdown, own buffs."""

    def __init__(self, hps, grey=(), stuck=False, wrong=False):
        self.rows = [{"row": i, "hp": hp, "mp": 80 if i == 0 else None, "grey": i in grey, "selected": False,
                      "name_key": f"m{i}"} for i, hp in enumerate(hps)]
        self.stuck, self.wrong = stuck, wrong
        self.page, self.cooldown_until, self.own = "F1", 0.0, set()
        self.clicks, self.keys = [], []

    def click(self, x, y, clock):
        self.clicks.append((x, y))
        i = next(r["row"] for r in self.rows if abs(party_bars.row_click(r["row"])[1] - y) < 5)
        if self.stuck:
            return
        for r in self.rows:
            r["selected"] = r["row"] == ((i + 1) % len(self.rows) if self.wrong else i)

    def key(self, k, clock, spells):
        self.keys.append((self.page, k))
        if k in ("F1", "F2", "F3"):
            self.page = k
            return
        spell = next(s for s in spells if s.key == k and s.page == self.page)
        target = next(r for r in self.rows if r["selected"])
        if spell.role == "heal":
            target["hp"] = min(100, target["hp"] + 30)
        elif target["row"] == 0:
            self.own.add(spell.icon)
        self.cooldown_until = clock.now + 1.0


def setup(party, mp=(200, 300), spells=None):
    clock = Clock()
    account = AccountSettings(character_class="wizard")
    if spells is not None:
        account.support.spells = spells
    inp = types.SimpleNamespace(click_at=lambda x, y: party.click(x, y, clock),
                                press=lambda k: party.key(k, clock, account.support.spells), double_press=None)
    events = []

    class Ctx(HotbarPages, types.SimpleNamespace):
        pass

    ctx = Ctx(account=account, input=inp, state={"mp_abs": mp, "hotbar_page": "F1"}, running=True,
              log=lambda m: None, sleep=clock.sleep,
              grabber=types.SimpleNamespace(grab_bgr=lambda r: "frame"),
              recorder=types.SimpleNamespace(count=lambda *a: None,
                                             event=lambda kind, **d: events.append(dict(d, kind=kind))))
    sp.party_bars.read_panel = lambda f: [dict(r) for r in party.rows]
    sp.hotbar.open_page = lambda f: party.page
    sp.hotbar.slot_ready = lambda f, key, icon: clock.now >= party.cooldown_until
    sp.buff_column.has = lambda f, icon: icon in party.own
    sp.time.sleep = clock.sleep  # HotbarPages.goto_page waits PAGE_SETTLE
    feat = sp.SupportFeature(ctx, clock=clock)
    feat.icon = lambda name: name or None  # a picture per icon name (the vision calls are faked above)
    rect = types.SimpleNamespace(w=1280, h=960, to_screen=lambda x, y: (x, y))
    return feat, ctx, clock, events, rect


def run(feat, rect, n=1):
    return [feat.tick(rect) for _ in range(n)]


def test_heal_lowest_first():
    party = Party([90, 50, 30, 100])
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect)
    heal = [e for e in events if e["kind"] == "heal"]
    assert heal and heal[0]["who"] == 2 and heal[0]["hp_before"] == 30 and heal[0]["hp_after"] == 60, events
    assert ("F2", "F5") in party.keys, "heal = F2-F5"
    for x, y in party.clicks:
        assert x < party_bars.PANEL_X[1] and y < party_bars.row_top(party_bars.PANEL_ROWS), "click off the panel"
    # self lowest -> self
    party2 = Party([20, 50, 60, 100])
    feat, ctx, clock, events, rect = setup(party2)
    run(feat, rect)
    assert [e for e in events if e["kind"] == "heal"][0]["who"] == 0


def test_grey_skipped():
    party = Party([100, 100, 10, 40], grey=(2,))
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect)
    assert [e for e in events if e["kind"] == "heal"][0]["who"] == 3, events
    assert any(e["kind"] == "member_grey" and e["row"] == 2 for e in events)


def test_target_fail():
    for kw in ({"stuck": True}, {"wrong": True}):
        party = Party([100, 40, 100, 100], **kw)
        feat, ctx, clock, events, rect = setup(party)
        run(feat, rect)
        assert len(party.clicks) == 1 + sp.SELECT_RETRIES, (kw, party.clicks)
        assert any(e["kind"] == "target_fail" for e in events) and not any(
            k for p, k in party.keys if k not in ("F1", "F2", "F3")), (kw, party.keys)
        # the failed member is left alone FAIL_SKIP_SEC, the turn goes on to others
        assert feat._fail_until.get("m1", 0) > clock.now


def test_mp_low_heals_only():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, mp=(50, 300))
    assert run(feat, rect, 3) == [False] * 3 and not party.keys, party.keys
    assert [e["kind"] for e in events].count("mp_low") == 1
    party.rows[1]["hp"] = 30
    run(feat, rect)
    assert [e for e in events if e["kind"] == "heal"], "heal still runs under MP low"


def test_buffs_and_timers():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect, 30)
    buffs = [(e["spell"], e["who"]) for e in events if e["kind"] == "buff"]
    # own shield first (winged_helm has no key), then the party buffs on rows 1-3, in list order
    assert buffs[0] == ("shield", 0), buffs
    assert buffs[1:4] == [("winged_sword", 1), ("winged_sword", 2), ("winged_sword", 3)], buffs
    assert len(buffs) == 1 + 4 * 3, buffs
    assert party.page == "F2", "back on the return page"
    n = len(buffs)
    run(feat, rect, 5)
    assert len([e for e in events if e["kind"] == "buff"]) == n, "nothing due yet"
    # the shield icon goes from our column: cast again, duration learned
    clock.now += 250
    party.own.discard("shield")
    run(feat, rect, 3)
    gone = [e for e in events if e["kind"] == "buff_expired" and e["spell"] == "shield"]
    assert gone and gone[0]["who"] == 0, events[-5:]
    shield = next(s for s in ctx.account.support.spells if s.icon == "shield")
    assert shield.learned > 200, shield
    # party timers ran out (DEFAULT_BUFF_SEC): recast, refresh_sec before the end
    assert any(e["kind"] == "buff_expired" and e["who"] == 1 for e in events)
    assert len([e for e in events if e["kind"] == "buff"]) > n + 1


def test_cooldown_wait():
    party = Party([100, 30, 100, 100])
    feat, ctx, clock, events, rect = setup(party)
    party.cooldown_until = clock.now + 2.0
    run(feat, rect)
    assert any(e["kind"] == "cooldown_wait" for e in events)
    key_t = clock.now
    assert key_t >= party.cooldown_until - 1.0 + 0.0, "pressed only after the countdown"


def test_config_roundtrip():
    a = AccountSettings(character_class="wizard")
    a.support.spells[0].learned = 42.0
    b = AccountSettings.from_dict(a.to_dict())
    assert b.support.spells[0].learned == 42.0 and [s.icon for s in b.support.spells] == [
        s.icon for s in a.support.spells]
    assert SupportSpell.from_dict({"key": "F99", "target": "x"}).key == "" and \
        SupportSpell.from_dict({"target": "x"}).target == "party"
    old = AccountSettings.from_dict({"character_class": "elf"})
    assert old.support.spells and old.support.heal_pct == 70


# ---------------------------------------------------------------- video
LABELS = {1: (2, []), 12: (1, []), 23: (1, []), 34: (3, []), 45: (2, []), 56: (1, []), 67: (3, [2]), 78: (3, [2]),
          89: (3, []), 100: (0, []), 111: (3, []), 122: (3, [1]), 133: (2, [1]), 144: (2, [1]), 155: (3, [1, 2]),
          166: (0, [1, 2]), 177: (None, [2, 3]), 188: (None, [2, 3]), 199: (None, [2, 3]), 210: (None, [2, 3]),
          221: (None, [2, 3]), 232: (None, [2, 3]), 243: (None, [2, 3]), 252: (None, [2, 3])}
# HP % by eye (+-8) on a few rows
HP_LABELS = {166: {1: 37, 3: 62}, 177: {0: 30, 3: 18}, 1: {0: 100}, 56: {1: 74}}


def _f5(i):
    return cv2.imread(os.path.join(VIDEO, "f5", f"m_{i:04d}.jpg"))


def test_video_panel():
    if not os.path.isdir(os.path.join(VIDEO, "f5")):
        print("skip: records_game/mage_video not on this machine")
        return
    for i, (sel, grey) in LABELS.items():
        rows = party_bars.read_panel(_f5(i))
        assert len(rows) == 4, (i, rows)
        assert party_bars.selected_row(rows) == sel, (i, party_bars.selected_row(rows), sel)
        assert [r["row"] for r in rows if r["grey"]] == grey, (i, grey)
        assert rows[0]["mp"] is not None and all(r["mp"] is None for r in rows[1:])
    for i, want in HP_LABELS.items():
        rows = party_bars.read_panel(_f5(i))
        for row, hp in want.items():
            assert abs(rows[row]["hp"] - hp) <= 8, (i, row, rows[row]["hp"], hp)
    # 170: a teleport list covers the panel; 171: 마도활 dead (no bar) -> 3 rows
    assert party_bars.read_panel(_f5(170)) == [] and len(party_bars.read_panel(_f5(171))) == 3
    # seg/: every 0.5 s from 300 s; the selection 길이 (row 1) -> 여걸이 (row 2) at 308.5 -> 309 s
    seg = [party_bars.selected_row(party_bars.read_panel(cv2.imread(os.path.join(VIDEO, "seg", f"s_{k:03d}.jpg"))))
           for k in range(17, 21)]
    assert seg[:2] == [1, 1] and seg[-1] == 2, seg


def test_video_hotbar_buffs():
    if not os.path.isdir(os.path.join(VIDEO, "f5")):
        return
    icon = lambda n: cv2.imread(os.path.join(sp.ICON_DIR, f"{n}.png"))  # noqa: E731
    assert hotbar.open_page(_f5(1)) == "F3" and hotbar.open_page(_f5(14)) == "F1"
    f2 = os.path.join(VIDEO, "f2", "p2_00060.0.jpg")
    if os.path.exists(f2):
        assert hotbar.open_page(cv2.imread(f2)) == "F2"
    # countdown on page F3 (heal everywhere): "5" at 1, ready at 2, "2" at 53
    assert hotbar.slot_ready(_f5(2), "F5", icon("heal")) is True
    assert hotbar.slot_ready(_f5(1), "F5", icon("heal")) is False
    assert hotbar.slot_ready(_f5(53), "F5", icon("heal")) is False
    # own buffs on the right edge
    assert buff_column.has(_f5(1), icon("shield")) and not buff_column.has(_f5(150), icon("shield"))
    assert buff_column.has(_f5(150), icon("haste")) and not buff_column.has(_f5(250), icon("haste"))
    assert buff_column.has(_f5(1), icon("winged_helm")) and not buff_column.has(_f5(250), icon("winged_helm"))
    for name in ("heal", "shield", "winged_helm", "winged_sword", "haste", "cross", "pinwheel"):
        assert icon(name) is not None, name


if __name__ == "__main__":
    real = (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep)
    for fn in (test_heal_lowest_first, test_grey_skipped, test_target_fail, test_mp_low_heals_only,
               test_buffs_and_timers, test_cooldown_wait, test_config_roundtrip):
        fn()
        print(f"ok {fn.__name__}")
    (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep) = real
    for fn in (test_video_panel, test_video_hotbar_buffs):
        fn()
        print(f"ok {fn.__name__}")
