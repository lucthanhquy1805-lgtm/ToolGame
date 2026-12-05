"""rc13.11.5: buffs / heals go out "whatever it takes" - a press the game did not take is no fail, input_lost runs the
recovery ladder, a failed member is retried 5 / 10 / 20 / 40 / 60 s, one seat = one member, pictures, summary.

Evidence: records_game/m7AJBUJV/20261206_001308_hunt (rc13.11.4 wizard): from t 230 s no spell went out at MP 319/319,
no picker cursor after the key, 14 target_fail on row 2, heal spell_paused x 4, buff_round targets [1, 2, 2, 3, 4].
Run: python tests/test_rc13_11_5.py
"""
import os
import sys
import tempfile
import types

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_support import Party, setup  # noqa: E402
from lineage_auto.config.models import AccountSettings, SupportSpell  # noqa: E402
from lineage_auto.features import mana, support as sp  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402

VIDEO = os.path.join(ROOT, "records_game", "mage_video")
READ_PANEL = party_bars.read_panel  # setup() fakes it


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _heal():
    return SupportSpell(role="heal", name="heal", icon="heal", page="F1", key="F5", target="both", hp_below=80, enabled=True)


def _haste(every=1500):
    return SupportSpell(role="buff", name="chay nhanh", icon="haste", page="F1", key="F6", target="party",
                        repeat_sec=every, enabled=True)


def _game(hps, spells, mp=(200, 300), cost=20):
    """setup() + HUD MP numbers that drop only when a cast lands; mana's clock = the fake clock."""
    party = Party(hps)
    feat, ctx, clock, events, rect = setup(party, spells=spells, mp=mp)
    hud = {"mp": list(mp)}
    apply = party._apply

    def landed(spell, target, clk):
        apply(spell, target, clk)
        hud["mp"][0] -= cost
    party._apply = landed
    ctx.read_hud = lambda r: {"mp": tuple(hud["mp"])}
    ctx.rect = lambda: None
    mana.time = types.SimpleNamespace(time=clock)  # settle() / ok() by the fake clock
    event = ctx.recorder.event
    ctx.recorder.event = lambda kind, **d: event(kind, t=round(clock.now, 2), **d)
    party.deaf = False
    press = ctx.input.press

    def keys(k):
        if party.deaf:
            party.keys.append(("deaf", k))
            return
        press(k)
    ctx.input.press = keys
    return party, feat, ctx, clock, events, rect, hud


def _ticks(feat, ctx, rect, clock, seconds, step=0.25):
    end = clock.now + seconds
    while clock.now < end:
        mana.settle(ctx)  # the session's health beat settles every press
        feat.tick(rect)
        clock.now += step


def _kinds(events, kind):
    return [e for e in events if e["kind"] == kind]


def test_focus_lost_30s():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal(), _haste()])
    t0 = clock.now
    party.deaf = True  # the game window lost focus: every key goes nowhere for 30 s, unless brought to the front

    def activate():
        party.deaf = False
        return True
    ctx.window = types.SimpleNamespace(activate=activate)
    _ticks(feat, ctx, rect, clock, 30)
    check(_kinds(events, "input_lost") and not _kinds(events, "spell_paused"), "input_lost, no spell_paused")
    rec = _kinds(events, "input_recover")
    check(rec and rec[0]["step"] == "a", f"step a (window to the front) brought it back ({rec})")
    heals = _kinds(events, "heal")
    check(heals and heals[0]["who"] == 1, f"the heal pressed again right after the recovery ({heals[:1]})")
    check(not _kinds(events, "target_fail") and feat._fail_until == {}, "no target_fail, no member rest")
    rounds = _kinds(events, "buff_round")
    check(rounds and rounds[-1]["done"] == [2, 3, 4], f"the buff round done for all ({rounds})")
    check(ctx.state["support_input_lost"] is None and rec[0]["t"] - t0 < 30, "recovered within the 30 s, no red line")


def test_chat_open():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal()])
    party.chat = True  # an open chat box swallows every key; Enter closes / opens it
    press = ctx.input.press

    def keys(k):
        if k == "enter":
            party.chat = not party.chat
            party.keys.append(("chat", k))
        elif party.chat:
            party.keys.append(("chat", k))
        else:
            press(k)
    ctx.input.press = keys
    ctx.window = types.SimpleNamespace(activate=lambda: True)
    _ticks(feat, ctx, rect, clock, 20)
    rec = _kinds(events, "input_recover")
    check(rec and rec[0]["step"] == "c", f"step c (Enter) closed the chat ({rec})")
    check(not any(k.lower() == "esc" for _p, k in party.keys) and ctx.running, "no ESC sent, the bot keeps running")
    check(_kinds(events, "heal") and not party.chat, "the heal went out, the chat stays closed")


def test_one_member_backoff():
    party, feat, ctx, clock, events, rect, hud = _game([100, 100, 100, 100], [_haste()])
    y1 = party_bars.row_click(1)[1]
    click = party.click

    def row2_misses(x, y, clk):  # the picker comes, but a cast on row 2 never lands (cursor_changed true)
        if party.armed is not None and abs(y - y1) < 5:
            party.clicks.append((x, y))
            party.armed = None
            return
        click(x, y, clk)
    party.click = row2_misses
    _ticks(feat, ctx, rect, clock, 260)
    row2 = [e["t"] for e in _presses(events, "row2")]
    gaps = [round(b - a, 1) for a, b in zip(row2, row2[1:])]
    want = [5, 10, 20, 40, 60, 60]
    check(len(gaps) >= 6 and all(w <= g <= w + 3 for g, w in zip(gaps, want)),
          f"row 2 again after 5 / 10 / 20 / 40 / 60 / 60 s ({gaps})")
    check(not _kinds(events, "spell_paused") and not _kinds(events, "input_lost"), "no spell_paused, no input_lost")
    check(len(_presses(events, "row3")) == 1 and len(_presses(events, "row4")) == 1, "rows 3 / 4 once (ok)")
    xs = [x for x, y in party.clicks if abs(y - y1) < 5][:3]
    check(xs == [130, 90, 170], f"the name clicked middle / left / right ({xs})")
    owed = ctx.state["support_round"]["F1:F6"]["owed"]
    check(owed and owed[0][0] == "row2" and owed[0][2] >= 6, f"tab: row2 owed with its try count ({owed})")


def _presses(events, who):
    out = []
    for e in events:
        if e["kind"] == "support_cast" and e["target"] == who:
            out.append(e)
    return out


def test_order_flip():
    """key_click broken (a key right after a mouse MOVE goes nowhere), click_key works: step e."""
    party, feat, ctx, clock, events, rect, hud = _game([100, 40, 100, 100], [_heal()])
    ctx.window = types.SimpleNamespace(activate=lambda: True)
    press = ctx.input.press

    def keys(k):
        moves = [e for e in party.log if e[0] in ("move", "click")]
        if k not in ("F1", "F2", "F3", "enter") and moves and moves[-1][0] == "move":
            party.keys.append(("lost", k))
            return
        if k not in ("F1", "F2", "F3", "enter") and party.armed is None and any(r["selected"] for r in party.rows):
            sel = next(r for r in party.rows if r["selected"])
            party._apply(next(s for s in ctx.account.support.spells if s.key == k), sel, clock)
            return
        press(k)
    ctx.input.press = keys
    _ticks(feat, ctx, rect, clock, 20)
    rec = _kinds(events, "input_recover")
    check(rec and rec[0]["step"] == "e", f"click_key brought it back: input_recover step e ({rec})")
    check(_kinds(events, "heal") and "F1:F5" in feat._flip, "healed, the row keeps the other order")


def test_round_unique_seats():
    party, feat, ctx, clock, events, rect, hud = _game([100, 100, 100, 100], [_haste()])
    party.rows[1]["grey"] = True
    flip = {"n": 0}

    def read(f):  # row 2's name read as two saved members in turn (001308: 4 keys for one member)
        flip["n"] += 1
        rows = [dict(r) for r in party.rows]
        rows[1]["name_key"] = "m1" if flip["n"] % 2 else "m1b"
        return rows
    sp.party_bars.read_panel = read
    _ticks(feat, ctx, rect, clock, 10)
    r = _kinds(events, "buff_round")
    check(r and r[0]["targets"] == [2, 3, 4] and r[0]["owed"] == [2], f"targets [2, 3, 4], owed [2] once ({r})")
    sp.party_bars.read_panel = lambda f: [dict(x) for x in party.rows]


def test_selected_row_hp():
    """The yellow 'selected' frame does not change a row's HP or its name picture (mage_video, real frames)."""
    seg = os.path.join(VIDEO, "seg")
    if not os.path.isdir(seg):
        print("skip: records_game/mage_video not on this machine")
        return
    names = sorted(os.listdir(seg))
    a, b = (READ_PANEL(cv2.imread(os.path.join(seg, names[k]))) for k in (17, 18))
    check(a[1]["selected"] and not b[1]["selected"], "s_017 row 2 selected, s_018 not")
    check(a[1]["hp"] == b[1]["hp"] == 77, f"row 2 HP 77 % framed and not ({a[1]['hp']}, {b[1]['hp']})")
    check(party_bars.sig_similarity(a[1]["sig"], b[1]["sig"]) >= party_bars.SIG_SAME, "same name picture")
    f56 = READ_PANEL(cv2.imread(os.path.join(VIDEO, "f5", "m_0056.jpg")))
    check(f56[1]["selected"] and abs(f56[1]["hp"] - 74) <= 8, f"f5/56: framed row 2 reads 74 by eye ({f56[1]['hp']})")


def test_snaps():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal(), _haste()])
    ctx.grabber.grab_bgr = lambda r: np.zeros((960, 1280, 3), np.uint8)
    shots = []
    ctx.recorder.snap = lambda frame, why: shots.append(why) or f"f_{len(shots):05d}.jpg"
    party.deaf = True
    ctx.window = types.SimpleNamespace(activate=lambda: True)  # never comes back
    _ticks(feat, ctx, rect, clock, 60)
    check("spell_fail" in shots and shots.count("input_lost") >= 2, f"pictures: first fail + input_lost ({shots[:6]})")
    f = [e for e in _kinds(events, "input_lost") if e["step"] == "f"]
    check(f and ctx.state["support_input_lost"], f"step f: event + red line ({f[:1]})")
    keys = [k for p, k in party.keys if p == "deaf" and k in ("F5", "F6")]
    t_f = f[0]["seconds"]
    check(len(keys) <= 2 + len(sp.LADDER) + (60 - t_f) / sp.LOST_RETRY_SEC + 2, f"one retry per 5 s ({len(keys)} presses)")
    feat._snap_n = sp.MAX_SNAPS - 1
    for _ in range(5):
        feat._snap("buff_round")
    check(feat._snap_n == sp.MAX_SNAPS, "at most MAX_SNAPS a hunt")
    # the real Recorder: a picture past the frame cap
    from lineage_auto.runtime.recorder import Recorder
    acc = AccountSettings()
    with tempfile.TemporaryDirectory() as tmp:
        rec = Recorder(acc, "hunt", root=tmp)
        rec.max_frames = 0  # full
        name = rec.snap(np.zeros((10, 10, 3), np.uint8), "input_lost")
        check(os.path.exists(os.path.join(rec.path, name)) and rec.full, "Recorder.snap writes even when full")


def test_summary():
    ev = [{"t": 10, "kind": "input_lost", "step": "detect"}, {"t": 12, "kind": "input_recover", "step": "a",
                                                               "seconds": 2.0},
          {"t": 20, "kind": "buff_round", "skill": "x", "targets": [2, 3, 4], "done": [3, 4], "owed": [2]},
          {"t": 30, "kind": "buff_owed_cast", "skill": "x", "row": 2},
          {"t": 40, "kind": "buff_round", "skill": "y", "targets": [2, 3], "done": [3], "owed": [2]},
          {"t": 90, "kind": "input_lost", "step": "detect"}]
    m = hunt_metrics.metrics(ev, 100.0)
    check(m["input_lost"] == {"n": 2, "total_s": 12.0, "recovered_by": {"a": 1}}, f"input_lost {m['input_lost']}")
    check(m["buff_round_done_pct"] == 75.0 and m["owed_open_at_end"] == ["y:row2"],
          f"done % with the debts paid ({m['buff_round_done_pct']}), open {m['owed_open_at_end']}")


if __name__ == "__main__":
    real = (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep,
            mana.time)
    for fn in (test_focus_lost_30s, test_chat_open, test_one_member_backoff, test_order_flip, test_round_unique_seats,
               test_snaps, test_summary):
        print("--", fn.__name__)
        fn()
    (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep,
     mana.time) = real
    print("--", test_selected_row_hp.__name__)
    test_selected_row_hp()
    print("rc13.11.5 tests OK")
