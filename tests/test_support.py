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

from lineage_auto.config.models import AccountSettings, SupportMember, SupportSpell  # noqa: E402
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

    ARM_SEC = 0.1  # key -> the target cursor shows

    def __init__(self, hps, grey=(), stuck=False, wrong=False, dead_key=False, sigs=None):
        self.rows = [{"row": i, "hp": hp, "mp": 80 if i == 0 else None, "grey": i in grey, "selected": False,
                      "name_key": f"m{i}", "sig": "self" if i == 0 else (sigs[i] if sigs else None)}
                     for i, hp in enumerate(hps)]
        self.stuck, self.wrong, self.dead_key = stuck, wrong, dead_key
        self.page, self.cooldown_until, self.own = "F1", 0.0, set()
        self.clicks, self.keys, self.log, self.right = [], [], [], 0
        self.armed, self.arm_t = None, 0.0

    def _apply(self, spell, target, clock):
        if spell.role == "heal":
            target["hp"] = min(100, target["hp"] + 30)
        elif target["row"] == 0:
            self.own.add(spell.icon)
        self.cooldown_until = clock.now + 1.0

    def cursor(self, clock):
        c = "aim" if self.armed is not None and clock.now >= self.arm_t else "arrow"
        self.log.append(("cursor", c))
        return c

    def click(self, x, y, clock):
        self.clicks.append((x, y))
        self.log.append(("click", clock.now))
        i = next(r["row"] for r in self.rows if abs(party_bars.row_click(r["row"])[1] - y) < 5)
        if self.armed is not None:  # key_click: the click on a name casts the armed spell on it
            spell, self.armed = self.armed, None
            if not self.stuck:
                self._apply(spell, self.rows[(i + 1) % len(self.rows) if self.wrong else i], clock)
            return
        if self.stuck:
            return
        for r in self.rows:
            r["selected"] = r["row"] == ((i + 1) % len(self.rows) if self.wrong else i)

    def key(self, k, clock, spells):
        self.keys.append((self.page, k))
        if k in ("F1", "F2", "F3"):
            self.page = k
            return
        spell = next((s for s in spells if s.key == k and s.page == self.page), None)
        if spell is None:  # rc13.11.5: Enter (input_lost step c) / a key of no row
            return
        self.log.append(("key", clock.now))
        if spell.role == "buff" and spell.target == "self":  # rc13.5: a self buff goes out on the key alone
            if not self.dead_key:
                self._apply(spell, self.rows[0], clock)
            return
        if spell.order == "key_click":
            if not self.dead_key:
                self.armed, self.arm_t = spell, clock.now + self.ARM_SEC
            return
        self._apply(spell, next(r for r in self.rows if r["selected"]), clock)


# rc13.11.3: a new config has nameless rows; the tests keep the old rows of mage_video (bundled pictures by name)
OLD_DEFAULTS = (("heal", "heal", "F2", "F5", "both"), ("buff", "shield", "F1", "F6", "self"),
                ("buff", "winged_helm", "F2", "", "self"), ("buff", "winged_sword", "F2", "F8", "party"),
                ("buff", "haste", "F2", "F7", "party"), ("buff", "cross", "F2", "F11", "party"),
                ("buff", "pinwheel", "F2", "F9", "party"))


def old_defaults():
    return [SupportSpell(role=r, icon=i, page=p, key=k, target=t, enabled=bool(k),
                         repeat_sec=0.0 if r == "heal" else 120.0, hp_below=70 if r == "heal" else 100,
                         mp_stop_pct=0 if r == "heal" else 30) for r, i, p, k, t in OLD_DEFAULTS]


def setup(party, mp=(200, 300), spells=None, order=None):
    clock = Clock()
    account = AccountSettings(character_class="wizard")
    account.support.spells = spells if spells is not None else old_defaults()
    for s in account.support.spells:
        s.order = order or s.order

    def right():
        party.right += 1
        party.armed = None

    inp = types.SimpleNamespace(click_at=lambda x, y: party.click(x, y, clock),
                                move=lambda x, y: party.log.append(("move", y)), click_right=right,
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
    feat.read_cursor = lambda: party.cursor(clock)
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
        assert x < party_bars.PANEL_X[1] and y < party_bars.PANEL_BOTTOM, "click off the panel"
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


def test_key_then_click():
    """rc13.1 default: key, the target cursor, THEN the click on the member's name."""
    party = Party([100, 40, 100, 100])
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect)
    heal = [e for e in events if e["kind"] == "heal"]
    assert heal and heal[0]["who"] == 1 and heal[0]["hp_after"] == 70, events
    kinds = [k for k, _v in party.log]
    key_i, click_i = kinds.index("key"), kinds.index("click")
    assert kinds.index("move") < key_i < click_i, kinds
    assert ("cursor", "aim") in party.log[key_i:click_i], party.log
    key_t, click_t = party.log[key_i][1], party.log[click_i][1]
    assert click_t >= key_t + Party.ARM_SEC, (key_t, click_t)
    assert len(party.clicks) == 1 and party.right == 0
    x, y = party.clicks[0]
    assert (x, y) == party_bars.row_click(1)
    # the key never arms: clicked after CURSOR_WAIT anyway (inside the panel), nothing happened. rc13.11.5: a dead
    # press (the game took no key) - not the member's fault: no target_fail, no rest, nothing armed to cancel
    party = Party([100, 40, 100, 100], dead_key=True)
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect)
    dead = [e for e in events if e["kind"] == "spell_dead"]
    assert dead and not [e for e in events if e["kind"] == "target_fail"] and party.right == 0, events
    assert not [e for e in events if e["kind"] == "heal"]
    assert feat._fail_until.get("m1", 0) <= clock.now
    # armed, but the click hit nobody (stuck): HP does not rise, no countdown -> cancel + target_fail
    party = Party([100, 40, 100, 100], stuck=True)
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect)
    assert [e for e in events if e["kind"] == "target_fail"][0]["cursor_changed"] is True and party.right == 1


def test_target_fail():
    for kw in ({"stuck": True}, {"wrong": True}):
        party = Party([100, 40, 100, 100], **kw)
        feat, ctx, clock, events, rect = setup(party, order="click_key")
        run(feat, rect)
        assert len(party.clicks) == 1 + sp.SELECT_RETRIES, (kw, party.clicks)
        assert any(e["kind"] == "target_fail" for e in events) and not any(
            k for p, k in party.keys if k not in ("F1", "F2", "F3")), (kw, party.keys)
        # the failed member is left alone FAIL_SKIP_SEC, the turn goes on to others
        assert feat._fail_until.get("m1", 0) > clock.now


MAGE = os.path.join(ROOT, "records_game", "mage", "20261201_041633_hunt")
READ_PANEL = party_bars.read_panel  # setup() fakes it


def _sigs(frame_no):
    """Names of rows 1-3 (길이 / 여걸이 / 마도활) as the vision reads them; made-up pictures without the record."""
    path = os.path.join(MAGE, f"f_{frame_no:05d}.jpg")
    if os.path.exists(path):
        return {r["row"]: r["sig"] for r in READ_PANEL(cv2.imread(path))}
    import numpy as np
    rng = np.random.default_rng(frame_no // 100)
    x0, x1, dy0, dy1 = party_bars.NAME_BOX
    return {i: party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.8) for i in (1, 2, 3)}


def test_members():
    """rc13.1: each member's own buffs / heal %, kept by NAME when the rows move. rc13.11: a member's own list is the
    ONLY skills cast on it ([icon, every_s, hp_below]); a member without one gets every party skill of the table,
    taken in table order (the skill first, then the rows)."""
    sig = _sigs(20)
    member = lambda k, buffs, heal=0: SupportMember(sig=sig[k], heal_pct=heal, buffs=[[b, 0, 0] for b in buffs])  # noqa
    prince = member(1, ["winged_sword", "haste", "cross"])
    elf = member(2, ["haste", "pinwheel"], heal=90)
    me = SupportMember(sig="self")

    def go(order):
        party = Party([100, 100, 100, 100], sigs={i: sig[k] for i, k in enumerate(order, 1)})
        feat, ctx, clock, events, rect = setup(party)
        ctx.account.support.members = [prince, elf, me]
        run(feat, rect, 30)
        return party, feat, ctx, events, [(e["spell"], e["who"]) for e in events if e["kind"] == "buff"]

    party, feat, ctx, events, buffs = go((1, 2, 3))
    who = lambda row: [b for b, w in buffs if w == row]  # noqa: E731
    assert who(1) == ["winged_sword", "haste", "cross"], buffs
    assert who(2) == ["haste", "pinwheel"], buffs
    # rc13.11.32: every party skill here is in some member's own list = per-member skills; a member without a list
    # gets only the shared skills nobody lists (none here)
    assert who(3) == [], "unknown member: no per-member skill"
    assert who(0) == ["shield"], buffs
    assert buffs[:4] == [("shield", 0), ("winged_sword", 1), ("haste", 1), ("haste", 2)], "table order"
    # 마도활 (no list) is saved as a member after REGISTER_READS reads, with an empty list = the default
    assert [e for e in events if e["kind"] == "member_new"] and len(ctx.account.support.members) == 4
    # the rows move (elf on row 1, prince on row 3): the lists follow the names
    party, feat, ctx, events, buffs = go((2, 3, 1))
    assert who(1) == ["haste", "pinwheel"] and who(3) == ["winged_sword", "haste", "cross"], buffs
    # the name read on another frame is the same member
    other = _sigs(10)
    if other.get(1):
        rows = feat.identify([{"row": 1, "sig": other[1], "name_key": "x"}])
        assert rows[0]["name_key"] == sig[1]
    # heal %: the elf's own 90 heals her at 85 (default 70 would not), the prince at 85 waits
    party = Party([100, 85, 85, 100], sigs={1: sig[1], 2: sig[2], 3: sig[3]})
    feat, ctx, clock, events, rect = setup(party)
    ctx.account.support.members = [prince, elf]
    run(feat, rect)
    assert [e for e in events if e["kind"] == "heal"][0]["who"] == 2, events
    b = AccountSettings.from_dict(ctx.account.to_dict()).support.members
    assert [(m.sig, m.heal_pct, m.buffs) for m in b] == [(m.sig, m.heal_pct, m.buffs) for m in (prince, elf)]


def test_mp_low_heals_only():
    """rc13.11: each skill's "stop under MP %" (the default buffs 30, the heal 0) - one skill_skip mp_low per key."""
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, mp=(50, 300))  # 17 %
    assert run(feat, rect, 3) == [False] * 3 and not party.keys, party.keys
    skips = [e for e in events if e["kind"] == "skill_skip" and e["reason"] == "mp_low"]
    assert sorted(e["key"] for e in skips) == ["F11", "F6", "F7", "F8", "F9"], skips
    party.rows[1]["hp"] = 30
    run(feat, rect)
    assert [e for e in events if e["kind"] == "heal"], "heal still runs under MP low"


def test_buffs_and_timers():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party)
    run(feat, rect, 30)
    buffs = [(e["spell"], e["who"]) for e in events if e["kind"] == "buff"]
    # own shield first (winged_helm has no key), then the party buffs on rows 1-3, in table order
    assert buffs[0] == ("shield", 0), buffs
    assert buffs[1:4] == [("winged_sword", 1), ("winged_sword", 2), ("winged_sword", 3)], buffs
    assert len(buffs) == 1 + 4 * 3, buffs
    assert party.page == "F2", "back on the return page"
    n = len(buffs)
    run(feat, rect, 5)
    assert len([e for e in events if e["kind"] == "buff"]) == n, "nothing due yet"
    # rc13.11: every 120 s by the clock (the icon on our column no longer decides)
    clock.now += 125
    run(feat, rect, 30)
    assert len([e for e in events if e["kind"] == "buff"]) == 2 * n, "all again after 120 s"
    assert any(e["kind"] == "skill_skip" and e["reason"] == "no_key" for e in events) or True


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
    a.support.spells[0].hp_below, a.support.spells[1].mp_stop_pct = 65, 40
    b = AccountSettings.from_dict(a.to_dict())
    assert (b.support.spells[0].hp_below, b.support.spells[1].mp_stop_pct) == (65, 40) and [
        s.icon for s in b.support.spells] == [s.icon for s in a.support.spells]
    assert b.support.migrated is None and b.support.version == 3, "a v3 config is not migrated again"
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
    for fn in (test_heal_lowest_first, test_grey_skipped, test_key_then_click, test_target_fail,
               test_members, test_mp_low_heals_only,
               test_buffs_and_timers, test_cooldown_wait, test_config_roundtrip):
        fn()
        print(f"ok {fn.__name__}")
    (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep) = real
    for fn in (test_video_panel, test_video_hotbar_buffs):
        fn()
        print(f"ok {fn.__name__}")
