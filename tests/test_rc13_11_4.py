"""rc13.11.4: a party / both buff row = ONE clock for the whole group (rounds, debts, per-member retries), kind
"self_click", needs_target, no_effect at MP >= 50 % with no known cost.

Evidence: records_game/m7AJBUJV/m7AJBUJV_rc13113_records.zip (rc13.11.3, wizard, group 3/3 in range):
20261205_233747 "chay nhanh" F1:F6 party pressed row 2 -> 3 -> 4 on three clocks; 233032 winged_sword F2:F6 only row 3
(mp_not_dropped at 279/319 -> wait_mp need 280), rows 2 / 4 never; haste as "self (key only)" failed.
Run: python tests/test_rc13_11_4.py
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_support import Party, setup  # noqa: E402
from lineage_auto.config.models import SupportSpell  # noqa: E402
from lineage_auto.features import mana, support as sp  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _party_buff(every=1500, order="key_click", mp_need=0):
    return SupportSpell(role="buff", name="chay nhanh", icon="haste", page="F1", key="F6", target="party",
                        repeat_sec=every, enabled=True, order=order, mp_need=mp_need)


def _who(events, since=0):
    return [e["who"] for e in events[since:] if e["kind"] == "buff_cast"]


def _ticks(feat, rect, clock, n, step=0.5):
    for _ in range(n):
        feat.tick(rect)
        clock.now += step


def test_round_every_1500():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=[_party_buff()])
    _ticks(feat, rect, clock, 6)
    t1 = feat._rounds["F1:F6"]["t"]
    check(_who(events) == [1, 2, 3], f"one round: rows 2, 3, 4 back to back ({_who(events)})")
    n = len(events)
    clock.now = t1 + 1499
    _ticks(feat, rect, clock, 1)
    check(_who(events, n) == [], "nothing before 1500 s")
    clock.now = t1 + 1500
    _ticks(feat, rect, clock, 6)
    check(_who(events, n) == [1, 2, 3] and feat._rounds["F1:F6"]["t"] == t1 + 1500,
          "round 2 exactly 1500 s after round 1, all 3, no drift")
    rounds = [e for e in events if e["kind"] == "buff_round"]
    check(rounds and rounds[0]["done"] == [2, 3, 4] and rounds[0]["reason"] == "ok", f"buff_round logged ({rounds[0]})")
    m = hunt_metrics._rounds(events)
    check(m["chay nhanh"]["avg_done_pct"] == 100.0, f"summary buff_rounds {m}")


def test_grey_owed():
    party = Party([100, 100, 100, 100], grey=(3,))
    feat, ctx, clock, events, rect = setup(party, spells=[_party_buff()])
    _ticks(feat, rect, clock, 6)
    t1 = feat._rounds["F1:F6"]["t"]
    check(_who(events) == [1, 2], "row 4 grey: not pressed")
    r = [e for e in events if e["kind"] == "buff_round"][0]
    check(r["owed"] == [4] and r["reason"] == "grey", f"row 4 owed ({r})")
    st = ctx.state["support_round"]["F1:F6"]
    check(st["ok"] == 2 and st["n"] == 3 and st["owed"] == [("row4", "grey", 0)], f"tab: 2/3 ok, owed row4 grey ({st})")
    party.rows[3]["grey"] = False
    clock.now = t1 + 400
    n = len(events)
    _ticks(feat, rect, clock, 4)
    check(_who(events, n) == [3] and any(e["kind"] == "buff_owed_cast" for e in events[n:]),
          "back in range at +400: one owed press")
    check(feat._rounds["F1:F6"]["t"] == t1, "the row's clock did not move")
    n = len(events)
    clock.now = t1 + 1500
    _ticks(feat, rect, clock, 6)
    check(_who(events, n) == [1, 2], "round 2 at +1500: row 4 (pressed at +400) has its own clock (rc13.11.15)")
    n, clock.now = len(events), t1 + 1902
    _ticks(feat, rect, clock, 4)
    check(_who(events, n) == [3], "row 4 again 1500 s after its own press")


def test_target_fail_others_go_on():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=[_party_buff(order="click_key")])
    click = party.click
    bad = {"on": True}

    def click_row3_fails(x, y, clk):
        if bad["on"] and abs(party_bars.row_click(2)[1] - y) < 5:
            party.clicks.append((x, y))
            return
        click(x, y, clk)
    party.click = click_row3_fails
    _ticks(feat, rect, clock, 8)
    fails = [e for e in events if e["kind"] == "target_fail"]
    check(fails and _who(events) == [1, 3], f"row 3 target_fail, rows 2 and 4 still pressed ({_who(events)})")
    t1 = feat._rounds["F1:F6"]["t"]
    bad["on"] = False
    n = len(events)
    _ticks(feat, rect, clock, 50)
    again = [(round(clock.now), w) for w in _who(events, n)]
    check(_who(events, n) == [2], f"row 3 alone again after the retry ({again})")
    check(feat._rounds["F1:F6"]["t"] == t1, "the row's clock did not move")


def test_mp_out_mid_round():
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=[_party_buff(mp_need=50)])
    hud = {"mp": [150, 300]}
    press = ctx.input.press

    def press_cost(k):
        press(k)
        if k == "F6":
            hud["mp"][0] -= 50
    ctx.input.press = press_cost
    ctx.read_hud = lambda r: {"mp": tuple(hud["mp"])}
    ctx.rect = lambda: None
    _ticks(feat, rect, clock, 8)
    t1 = feat._rounds["F1:F6"]["t"]
    check(_who(events) == [1, 2], f"MP 50 < 50 + 2 after 2 presses: the round stops ({_who(events)})")
    r = [e for e in events if e["kind"] == "buff_round"][0]
    check(r["owed"] == [4] and r["reason"] == "mp", f"the third is owed (mp) ({r})")
    hud["mp"][0] = 200
    n = len(events)
    _ticks(feat, rect, clock, 4)
    check(_who(events, n) == [3] and feat._rounds["F1:F6"]["t"] == t1, "MP back: the owed one, the clock unchanged")


def test_self_click_and_needs_target():
    party = Party([100, 100, 100, 100])
    spell = SupportSpell(role="buff", name="toc do", icon="haste", page="F1", key="F6", target="self_click",
                         repeat_sec=300, enabled=True)
    feat, ctx, clock, events, rect = setup(party, spells=[spell])
    _ticks(feat, rect, clock, 2)
    y0 = party_bars.row_click(0)[1]
    check(("F1", "F6") in party.keys and any(abs(y - y0) < 5 for _x, y in party.clicks) and 0 in _who(events),
          "self (click my name): the key + a click on row 1")
    party = Party([100, 100, 100, 100])
    spell = SupportSpell(role="buff", name="toc do", icon="haste", page="F1", key="F6", target="self",
                         repeat_sec=300, enabled=True)
    feat, ctx, clock, events, rect = setup(party, spells=[spell])
    key = party.key

    def key_arms(k, clk, spells):  # the game: this key wants a target
        key(k, clk, spells)
        if k == "F6":
            party.armed, party.arm_t = spells[0], clk.now
    ctx.input.press = lambda k: key_arms(k, clock, ctx.account.support.spells)
    _ticks(feat, rect, clock, 40)
    nt = [e for e in events if e["kind"] == "spell_fail" and e["reason"] == "needs_target"]
    check(len(nt) == 1 and party.right == 1, f"needs_target once, cancelled by a right click ({len(nt)}, {party.right})")
    check(any("toc do" in w for w in ctx.state["support_needs_target"]), "yellow line on the tab")
    check(sum(1 for k in party.keys if k == ("F1", "F6")) == 1, "not pressed again and again (20 s)")


def test_no_effect_mp_280():
    events = []
    ctx = types.SimpleNamespace(account=types.SimpleNamespace(spell_mp={}), state={}, rect=lambda: None,
                                read_hud=lambda r: {"mp": (280, 319)},
                                recorder=types.SimpleNamespace(event=lambda k, **d: events.append(dict(d, kind=k)),
                                                               count=lambda *a: None))
    mana.ok(ctx, "F2", "F6")
    mana.settle(ctx, now=time.time() + 1)
    check(mana.reason(ctx, "F2:F6") == "no_effect" and mana.can_pay(ctx, "F2", "F6")
          and not any(e["kind"] == "spell_wait_mp" for e in events), "280/319, no cost known, no drop: no_effect")
    ctx.read_hud = lambda r: {"mp": (120, 319)}
    mana.ok(ctx, "F2", "F7")
    mana.settle(ctx, now=time.time() + 1)
    check(mana.reason(ctx, "F2:F7") == "mp_not_dropped", "120/319 (< 50 %), no cost known: still mana")


if __name__ == "__main__":
    for fn in (test_round_every_1500, test_grey_owed, test_target_fail_others_go_on, test_mp_out_mid_round,
               test_self_click_and_needs_target, test_no_effect_mp_280):
        print("--", fn.__name__)
        fn()
    print("rc13.11.4 tests OK")
