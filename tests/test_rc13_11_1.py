"""rc13.11.1: a spell the MP does not pay for waits ALONE - every other spell still goes (support / old Buff tab /
attack spells); learned MP costs that are misreads are dropped; a buff whose press cost no MP is retried soon; the
old Buff tab leaves the Support table's slots alone; noisy name reads make no members.

Evidence: records_game/m7AJBUJV/20261205_035730_hunt.zip (wizard, 50 s, 1 support_cast, 0 heals with row 4 at 60-75 %):
winged_helm (F1-F10, learned 318 of MP max ~318) won the buff turn every tick and could never be paid.
Run: python tests/test_rc13_11_1.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy as np  # noqa: E402

from test_support import Party, run, setup  # noqa: E402
from lineage_auto.config.models import BuffSkillSetting, SupportMember, SupportSpell  # noqa: E402
from lineage_auto.features import mana, support as sp  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _spell(icon, key, target, every, hp=100, need=0, page="F2"):
    return SupportSpell.from_dict({"icon": icon, "page": page, "key": key, "target": target, "repeat_sec": every,
                                   "hp_below": hp, "mp_need": need, "enabled": True})


def _hud(feat, ctx, cur, top, costs):
    """HUD MP numbers for features/mana.py; a key press costs what ``costs`` says (when the MP pays for it)."""
    hud = [cur, top]
    ctx.read_hud = lambda rect: {"mp": tuple(hud)}
    ctx.rect = lambda: None
    press = ctx.input.press

    def pay(k):
        press(k)
        if k in costs and hud[0] >= costs[k]:
            hud[0] -= costs[k]
        ctx.state["mp_abs"] = tuple(hud)
    ctx.input.press = pay
    ctx.state["mp_abs"] = tuple(hud)
    return hud


def _casts(events):
    return [e["skill"] for e in events if e["kind"] == "support_cast"]


def _table():
    return [_spell("winged_helm", "F10", "self", 120, need=300), _spell("heal", "F5", "both", 0, hp=80, need=15),
            _spell("winged_sword", "F6", "party", 300, need=40)]


def test_wait_alone():
    party = Party([100, 100, 100, 60])
    feat, ctx, clock, events, rect = setup(party, spells=_table())
    hud = _hud(feat, ctx, 100, 318, {"F10": 300, "F5": 15, "F6": 40})
    run(feat, rect, 2)
    c = _casts(events)
    check(c[:2] == ["heal", "winged_sword"], f"tick 1 heal, tick 2 the party buff ({c})")
    check("winged_helm" not in c and ("F2", "F10") not in party.keys, "row 1 (300 MP) never pressed")
    check(any(e["kind"] == "skill_skip" and e["reason"] == "wait_mp" and e["key"] == "F10" for e in events),
          "row 1: skill_skip wait_mp")
    hud[0] = 310
    run(feat, rect, 3)
    check("winged_helm" in _casts(events), "MP 310 >= 300 + 2: row 1 pressed")


def test_waiting_takes_no_turn():
    party = Party([100, 60, 60, 60])
    feat, ctx, clock, events, rect = setup(party, spells=_table()[:2])
    _hud(feat, ctx, 100, 318, {"F5": 15})
    for _ in range(12):
        for r in party.rows[1:]:
            r["hp"] = 60
        ctx.state["mp_abs"] = (100, 318)
        ctx.read_hud = lambda rect: {"mp": (100, 318)}
        run(feat, rect)
        clock.now += 1.0
    c = _casts(events)
    check(clock.now > 5 + 12 and c.count("heal") == 12 and "winged_helm" not in c,
          f"row 1 waiting > 5 s for MP never takes the heal's turn ({c.count('heal')} heals)")


def test_attack_and_old_buff_next_key():
    from test_attack_range import CHAR, Ctx, Tg
    from lineage_auto.features import buff as bf, combat as cb
    ctx = Ctx("elf")
    a = ctx.account
    a.ensure_skill_maps()
    for key, need in (("F5", 300), ("F6", 10)):
        s = a.attack(key)
        s.enabled, s.skill_id, s.page, s.mp_need = True, "386", "F2", need
    ctx.read_hud = lambda rect: {"mp": (100, 142)}
    ctx.read_mp = lambda rect: 90
    cf = cb.CombatFeature(ctx, targeting=Tg(ctx, (CHAR[0] + 150, CHAR[1])))
    key, _mp = cf._pick_skill(["F5", "F6"], ctx.rect(), 150, 1e9, in_reach=True)
    check(key == "F6", f"attack F5 (300 MP) waits, F6 goes ({key})")
    for key, sid, need in (("F7", "385", 300), ("F8", "391", 10)):
        a.buff_skills[key] = BuffSkillSetting(enabled=True, skill_id=sid, duration_sec=1800, mp_need=need)
    pressed = []
    feat = bf.BuffFeature(ctx, clock=lambda: 0.0, icon_present=lambda sid: True, cast_wait=0, cast_gap=0)
    feat._try_cast = lambda k, fight=False: pressed.append(k) or True
    feat.tick_fight(None)
    check(pressed == ["F8"], f"old Buff tab in a fight: F7 (300 MP) waits, F8 goes ({pressed})")


def test_035730_table():
    party = Party([100, 100, 100, 60])
    spells = [_spell("winged_helm", "F10", "self", 120, page="F1"), _spell("heal", "F5", "party", 0, hp=80, page="F1"),
              _spell("winged_sword", "F6", "party", 1300)]
    feat, ctx, clock, events, rect = setup(party, spells=spells)
    ctx.account.spell_mp = {"F1:F10": 318}
    # MP max 330 here: at the real ~318 the saved 318 is a misread and reset (test_learned_cost)
    _hud(feat, ctx, 276, 330, {})
    run(feat, rect, 3)
    c = _casts(events)
    check("heal" in c and "winged_sword" in c and "winged_helm" not in c,
          f"3 ticks: heal row 4 + winged_sword, winged_helm waits ({c})")
    check([e for e in events if e["kind"] == "heal"][0]["who"] == 3, "the heal went to row 4")
    check(any(e["kind"] == "skill_skip" and e["reason"] == "wait_mp" and e["spell"] == "winged_helm" for e in events),
          "winged_helm: skill_skip wait_mp only")


def test_learned_cost():
    events = []
    import types
    acc = types.SimpleNamespace(spell_mp={"F1:F10": 318})
    hud = {"mp": [276, 318]}
    ctx = types.SimpleNamespace(account=acc, state={}, rect=lambda: None, read_hud=lambda r: {"mp": tuple(hud["mp"])},
                                recorder=types.SimpleNamespace(event=lambda k, **d: events.append(dict(d, kind=k)),
                                                               count=lambda *a: None))
    check(mana.can_pay(ctx, "F1", "F10") and "F1:F10" not in acc.spell_mp
          and any(e["kind"] == "spell_mp_reset" for e in events), "saved 318 >= MP max 318: reset, spell_mp_reset")
    hud["mp"] = [310, 318]
    for t in (0.0, 10.0):
        mana.ok(ctx, "F2", "F6", now=t)
        hud["mp"][0] = 10  # a drop of 300 of 318
        mana.settle(ctx, now=t + 1)
        hud["mp"][0] = 310
    check("F2:F6" not in acc.spell_mp, "a 300 / 318 drop is no sample")
    acc.spell_mp["F2:F6"] = 50
    check(mana.cost(ctx, "F2", "F6", typed=20) == 20, "the typed MP need beats the learned cost")


def test_retry_failed_buff():
    party = Party([100, 100, 100, 100], dead_key=True)  # 035730: the key did nothing (no icon, no countdown)
    feat, ctx, clock, events, rect = setup(party, spells=[_spell("ray_sword", "F6", "self", 1500, page="F1")])
    ctx.account.spell_mp = {"F1:F6": 39}  # 035730: need 41 after the fail
    _hud(feat, ctx, 261, 318, {})  # the key does nothing: MP never drops
    run(feat, rect)
    check(_casts(events) == ["ray_sword"], "pressed once")
    # rc13.11.5: no icon, no countdown, no MP drop = a dead press: not booked for 1500 s, not settled as mana.
    # rc13.11.6: this slot never went out this run = its own no_effect: again min(every, 60 s) later, no input_lost
    fails = [e for e in events if e["kind"] == "spell_fail"]
    check(any(e["kind"] == "spell_dead" for e in events) and ("self", "F1:F6") not in feat.timers
          and fails and fails[0]["reason"] == "no_effect", "dead press of a never-ok slot: no timer, no_effect")
    clock.now += 30
    run(feat, rect)
    check(_casts(events) == ["ray_sword"], "not again within 60 s")
    clock.now += 31
    run(feat, rect)
    check(_casts(events) == ["ray_sword", "ray_sword"] and not any(e["kind"] in ("input_lost", "spell_paused")
                                                                   for e in events),
          "pressed again 60 s later, no input_lost, no spell_paused")


def test_support_owns_key():
    from lineage_auto.features import buff as bf
    from test_attack_range import Ctx
    ctx = Ctx("wizard")
    a = ctx.account
    a.ensure_skill_maps()
    a.buff_skills["F6"] = BuffSkillSetting(enabled=True, skill_id="391", page="F1", duration_sec=1800)
    a.buff_skills["F11"] = BuffSkillSetting(enabled=True, skill_id="397", page="F1", duration_sec=1800)
    a.support.enabled = True
    a.support.spells = [_spell("ray_sword", "F6", "self", 1500, page="F1")]
    feat = bf.BuffFeature(ctx, clock=lambda: 0.0, icon_present=lambda sid: True, cast_wait=0, cast_gap=0)
    # rc13.11.12: one queue - the Buff tab presses nothing, its rows join the Support table (F1-F6 merged, shorter time)
    from lineage_auto.features.support import SupportFeature
    table = {s.slot: s.repeat_sec for s in SupportFeature(ctx).table()}
    check(feat.enabled_keys() == [] and table == {"F1:F6": 1500, "F1:F11": 1800}
          and ctx.state["skill_dup_slots"] == ["F1:F6"], f"Buff tab rows in the Support queue, F1-F6 merged {table}")


def test_noise_members():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=[])
    x0, x1, dy0, dy1 = party_bars.NAME_BOX
    rng = np.random.default_rng(1)
    for i in range(30):  # 30 different noise pictures, a near-empty one each time, and one real name 10 x over 6 s
        noise = party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.8)
        thin = np.zeros((dy0 - dy1, x1 - x0), bool)
        thin[5, 3:30] = True
        feat.identify([{"row": 1, "sig": noise}, {"row": 2, "sig": party_bars._sig_str(thin)}])
        clock.now += 0.2
    real = np.zeros((dy0 - dy1, x1 - x0), bool)
    real[5:20, 10:60:3] = True
    for _ in range(10):
        feat.identify([{"row": 3, "sig": party_bars._sig_str(real)}])
        clock.now += 0.6
    n = len(ctx.account.support.members)
    check(n == 1, f"30 noisy reads + a thin picture: no member; the real name 10 x over 6 s: one ({n})")
    ctx.account.support.members += [SupportMember(sig="a"), SupportMember(sig="b", name="x"),
                                    SupportMember(sig="c", buffs=[["pinwheel", 0.0, 0]])]
    feat.clean_members()
    # rc13.11.43: "clean" drops nobody without a party panel read (the tab then syncs with the panel, test_rc13_11_43)
    check([m.sig for m in ctx.account.support.members][1:] == ["a", "b", "c"], "clean: no read = nobody dropped")


TESTS = [test_wait_alone, test_waiting_takes_no_turn, test_attack_and_old_buff_next_key, test_035730_table,
         test_learned_cost, test_retry_failed_buff, test_support_owns_key, test_noise_members]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.11.1 tests OK")
