"""rc13.11.3: Support rows are the user's own (free name, "Loại", no picture by name); a press that did nothing at a
paid MP is "no_effect", not mana; a Support table rewritten by an older build is restored.

Evidence: records_game/m7AJBUJV/m7AJBUJV_rc13112_records.zip (20261205_221638 / 223138, rc13.11.2): the row
"ray_sword" F1:F6 (really haste) failed 26 times at MP 319/319 (mp_not_dropped -> paused -> again); 20261205_220346 was
an rc13.2 build on the same config path - it saved the table without version / every / HP / MP stop, and rc13.11.2
migrated it again.
Run: python tests/test_rc13_11_3.py
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy as np  # noqa: E402

from test_support import Party, setup  # noqa: E402
from lineage_auto.config.models import AccountSettings, AppSettings, SupportSettings, SupportSpell  # noqa: E402
from lineage_auto.config.store import ConfigStore  # noqa: E402
from lineage_auto.features import mana, support as sp  # noqa: E402
from lineage_auto.vision import buff_column  # noqa: E402


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _self_buff(name, key, every, page="F1"):
    return SupportSpell(role="buff", name=name, page=page, key=key, target="self", repeat_sec=every, enabled=True)


def _game(spells, mp, cost):
    """setup() + a HUD whose MP drops by cost[key] on a press of that key (no picture, no countdown)."""
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=spells)
    hud = {"mp": list(mp)}
    press = ctx.input.press

    def press_cost(k):
        press(k)
        hud["mp"][0] -= cost.get(k, 0)
    ctx.input.press = press_cost
    ctx.read_hud = lambda r: {"mp": tuple(hud["mp"])}
    ctx.rect = lambda: None
    ctx.state["mp_abs"] = tuple(mp)
    sp.hotbar.slot_ready = lambda f, key, icon: True  # no countdown read: only the MP can prove it
    sp.hotbar.slot_icon = lambda f, key: np.full((52, 52, 3), 200, np.uint8)
    return party, feat, ctx, clock, events, rect, hud


def _settle(ctx):
    mana.settle(ctx, now=time.time() + 1)


def test_free_name_ok():
    party, feat, ctx, clock, events, rect, hud = _game([_self_buff("chay nhanh", "F6", 300)], (300, 319), {"F6": 20})
    feat.tick(rect)
    check(("F1", "F6") in party.keys, "\"chay nhanh\" F1:F6 (no picture): the key alone")
    _settle(ctx)
    check(not any(e["kind"] == "spell_fail" for e in events), "MP dropped: no fail")
    clock.now += sp.BOOK_FRESH_SEC + 1
    feat.tick(rect)
    check(ctx.state["support_last"].get("F1:F6") == "ok" and ("self", "F1:F6") in feat.timers,
          "last = ok, the timer runs by (member, slot)")
    check(any(e["kind"] == "support_cast" and e["skill"] == "chay nhanh" for e in events), "events carry the free name")


def test_no_effect_full_mp():
    spells = [_self_buff("toc do", "F6", 1500), _self_buff("khien", "F7", 30)]
    party, feat, ctx, clock, events, rect, hud = _game(spells, (319, 319), {"F7": 20})
    presses = []
    for _cycle in range(3):
        n = len(party.keys)
        feat.tick(rect)
        _settle(ctx)
        hud["mp"][0] = 319
        clock.now += 1
        feat.tick(rect)
        _settle(ctx)
        hud["mp"][0] = 319
        presses.append([k for k in party.keys[n:] if k[1] in ("F6", "F7")])
        clock.now += sp.NO_EFFECT_RETRY_SEC
    # rc13.11.5: a self key that shows nothing (no countdown, no MP drop) is a dead press. rc13.11.6: a slot that never
    # went out this run = its own no_effect (not mana, never paused, no ladder), again each 60 s, yellow after 3
    dead = [e for e in events if e["kind"] == "spell_dead"]
    fails = [e for e in events if e["kind"] == "spell_fail"]
    check(dead and all(e["key"] == "F1:F6" for e in dead) and fails
          and all(e["reason"] == "no_effect" and e["key"] == "F1:F6" for e in fails),
          f"full MP, no drop, no countdown: spell_dead + no_effect ({len(fails)}), never mana")
    check(not any(e["kind"] in ("spell_wait_mp", "spell_paused", "input_lost") or e.get("reason") == "wait_mp"
                  for e in events), "no wait_mp, no pause, no input_lost")
    check(all(("F1", "F6") in p for p in presses), f"tried again each {sp.NO_EFFECT_RETRY_SEC:.0f} s ({presses})")
    check(any("toc do (F1:F6)" in w for w in ctx.state["support_no_effect"]), "3 in a row: the yellow line")
    check(all(("F1", "F7") in p for p in presses) and ctx.state["support_last"].get("F1:F7") == "ok",
          "the other spell goes on (ok)")
    check(ctx.state["support_last"].get("F1:F6") == "no_effect" and ("self", "F1:F6") not in feat.timers,
          "last = no effect, no timer booked")


def test_mana_rules():
    import types
    events = []
    ctx = types.SimpleNamespace(account=types.SimpleNamespace(spell_mp={}), state={}, rect=lambda: None,
                                read_hud=lambda r: {"mp": (319, 319)},
                                recorder=types.SimpleNamespace(event=lambda k, **d: events.append(dict(d, kind=k)),
                                                               count=lambda *a: None))
    mana._state(ctx)["need"]["F1:F6"] = 400  # an old need past the bar
    check(mana.can_pay(ctx, "F1", "F6") and mana.ok(ctx, "F1", "F6"), "a full bar never waits for mana")
    mana.settle(ctx, now=time.time() + 1)
    check(mana.reason(ctx, "F1:F6") == "no_effect", "no drop at a full bar = no_effect")
    ctx.read_hud = lambda r: {"mp": (100, 319)}
    mana.ok(ctx, "F1", "F8")
    mana.settle(ctx, now=time.time() + 1)
    check(mana.reason(ctx, "F1:F8") == "mp_not_dropped", "unknown cost, MP not full, no drop: still mana")


# the Support table of m7AJBUJV at 035730 (rc13.11, skills_loaded)
T035730 = {"enabled": True, "version": 2, "danger_pct": 50, "spells": [
    {"role": "heal", "icon": "heal", "page": "F1", "key": "F5", "target": "party", "repeat_sec": 0, "hp_below": 80,
     "mp_stop_pct": 0, "enabled": True},
    {"role": "buff", "icon": "ray_sword", "page": "F1", "key": "F6", "target": "self", "repeat_sec": 1500,
     "hp_below": 100, "mp_stop_pct": 40, "enabled": True},
    {"role": "buff", "icon": "winged_helm", "page": "F1", "key": "F10", "target": "self", "repeat_sec": 120,
     "hp_below": 100, "mp_stop_pct": 40, "enabled": True},
    {"role": "buff", "icon": "winged_sword", "page": "F2", "key": "F6", "target": "party", "repeat_sec": 1300,
     "hp_below": 100, "mp_stop_pct": 40, "enabled": True},
    {"role": "buff", "icon": "cross", "page": "F2", "key": "F9", "target": "party", "repeat_sec": 1300,
     "hp_below": 100, "mp_stop_pct": 40, "enabled": True},
    {"role": "buff", "icon": "cross", "page": "F2", "key": "F7", "target": "party", "repeat_sec": 1200,
     "hp_below": 80, "mp_stop_pct": 0, "enabled": True},
    {"role": "buff", "icon": "pinwheel", "page": "F2", "key": "F11", "target": "party", "repeat_sec": 1500,
     "hp_below": 100, "mp_stop_pct": 40, "enabled": True}],
    "members": [{"sig": "abc", "name": "a", "heal_pct": 0, "buffs": [["pinwheel", 0.0, 0]]}]}


def _rows(s):
    return [(x.page, x.key, x.repeat_sec, x.hp_below, x.mp_stop_pct, x.enabled, x.role, x.target, x.name)
            for x in s.spells]


def test_load_035730():
    s = SupportSettings.from_dict(json.loads(json.dumps(T035730)))
    want = [(d["page"], d["key"], float(d["repeat_sec"]), d["hp_below"], d["mp_stop_pct"], True, d["role"],
             d["target"], d["icon"]) for d in T035730["spells"]]
    check(_rows(s) == want and s.migrated is None and s.version == 3,
          "035730 table: pages / keys / every / HP / MP stop / on kept, the old name kept as the free name")
    check(not any(x.icon for x in s.spells), "no picture taken from the name")
    check(s.members[0].buffs == [["F2:F11", 0.0, 0]], "member entry -> the row's slot")


def test_older_build_rewrite():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "lineage_auto_config.json")
    store = ConfigStore(filename=path, legacy_filename=os.path.join(d, "none.json"))
    acc = AccountSettings.from_dict({"character_class": "wizard", "support": json.loads(json.dumps(T035730))})
    store.save(AppSettings(accounts=[acc]))
    before = _rows(store.load().accounts[0].support)
    raw = json.load(open(path, encoding="utf-8"))  # an rc13.2 build saves its own layout over it
    sup = raw["accounts"][0]["support"]
    sup.pop("version")
    sup["mp_low_pct"] = 30
    sup["spells"] = [{k: v for k, v in x.items() if k in ("role", "icon", "page", "key", "target", "duration",
                                                          "learned", "enabled", "order")} for x in sup["spells"]]
    json.dump(raw, open(path, "w", encoding="utf-8"))
    after = store.load().accounts[0].support
    check(_rows(after) == before and after.migrated is None,
          "Support table written by an older build: restored from the .support.json copy, nothing changed")
    os.remove(store.support_path)
    check(store.load().accounts[0].support.migrated is not None, "(without the copy it would have been migrated)")


def test_same_name_two_keys():
    spells = [_self_buff("x", "F6", 100, page="F2"), _self_buff("x", "F7", 300, page="F2")]
    party, feat, ctx, clock, events, rect, hud = _game(spells, (300, 319), {"F6": 10, "F7": 10})
    feat.tick(rect)
    clock.now += 1
    feat.tick(rect)
    check({("self", "F2:F6"), ("self", "F2:F7")} <= set(feat.timers), "two rows named x: two timers by slot")
    n = len(party.keys)
    clock.now += 100
    feat.tick(rect)
    clock.now += 1
    feat.tick(rect)
    again = [k for k in party.keys[n:] if k[1] in ("F6", "F7")]
    check(again == [("F2", "F6")], f"only the 100 s row again ({again})")


def test_capture_icon():
    before = np.zeros((540, 64, 3), np.uint8)
    after = before.copy()
    after[4 + 67 * 2:4 + 67 * 2 + 56, 4:60] = 180  # a new icon on row 3
    pic = buff_column.new_icon(before, after)
    check(pic is not None and pic.shape == (52, 52, 3) and pic.mean() == 180, "capture: the new icon row, 52 px")
    check(buff_column.new_icon(before, before.copy()) is None, "nothing new = no picture")


if __name__ == "__main__":
    for fn in (test_free_name_ok, test_no_effect_full_mp, test_mana_rules, test_load_035730, test_older_build_rewrite,
               test_same_name_two_keys, test_capture_icon):
        print("--", fn.__name__)
        fn()
    print("rc13.11.3 tests OK")
