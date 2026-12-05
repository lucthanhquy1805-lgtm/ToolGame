"""rc13.11.6: step c never sends a chat line (Enter only on an OPEN, EMPTY chat input; rc13.11.7: a typed line is never
touched - no key at all, red line, on to d / e), and one spell
that does not go out is not "the game takes no input" (input_lost needs 2 slots, or a slot that went out this run).

Run: python tests/test_rc13_11_6.py
"""
import os
import sys
import types

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_rc13_11_5 import _game, _haste, _heal, _kinds, _ticks, check  # noqa: E402
from lineage_auto.config.models import SupportSpell  # noqa: E402
from lineage_auto.features import mana, support as sp  # noqa: E402
from lineage_auto.vision import chat_input  # noqa: E402

BASE = np.random.default_rng(1).integers(30, 90, (960, 1280, 3), dtype=np.uint8)


def draw(chat, text=""):
    """A frame with the chat input line closed (chat None), open and empty (""), or open with ``text``."""
    img = BASE.copy()
    x0, y0, x1, y1 = chat_input.LINE
    if chat is not None:
        img[y0:y1, x0 - 20:x1 + 20] = 115
        img[y0 + 5:y1 - 5, x0 + 4:x0 + 6] = 255  # the caret
        if text:
            cv2.putText(img, text, (x0 + 12, y1 - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    return img


def test_reader():
    r = chat_input.ChatInput()
    check(r.read(draw(None)) is None, "nothing learned yet: unsure")
    r.learn(draw(None))
    check(r.read(draw(None)) == "closed", "the learned line: closed")
    check(r.read(draw("")) == "empty", "open, nothing typed: empty")
    check(r.read(draw("", "hello party")) == "text", "open with a typed line: text")
    banner = draw(None)
    banner[930:960, 735:1280] = 250  # a TeamViewer banner right of the line
    check(r.read(banner) == "closed", "an overlay right of the line is ignored")
    small = cv2.resize(draw(""), (640, 480), interpolation=cv2.INTER_AREA)
    r2 = chat_input.ChatInput()
    r2.learn(cv2.resize(draw(None), (640, 480), interpolation=cv2.INTER_AREA))
    check(r2.read(small) == "empty", "scaled client (640x480) reads the same")


class Chat:
    """The game's chat input on top of test_support.Party: an open box swallows every key (``into`` lists them);
    Enter sends what is typed and closes it."""

    def __init__(self, party, ctx):
        self.party, self.open, self.text, self.sent, self.enters, self.into = party, False, "", [], 0, []
        self.stuck = False
        press = ctx.input.press

        def keys(k):
            if self.open:
                self.into.append(k)
            if k == "enter":
                self.enters += 1
                if self.open and self.stuck:
                    return
                if self.open and self.text:
                    self.sent.append(self.text)
                self.open, self.text = not self.open, ""
            elif self.open:
                party.keys.append(("chat", k))
            else:
                press(k)
        ctx.input.press = keys
        ctx.grabber.grab_bgr = lambda r: draw(None if not self.open else "", self.text)
        ctx.window = types.SimpleNamespace(activate=lambda: True)


def _chat_game(open_at=8.0, text="", stuck=False, seconds=60):
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal()])
    chat = Chat(party, ctx)
    _ticks(feat, ctx, rect, clock, open_at)  # heals go out: the closed line is learned, the heal is "ok this run"
    check(_kinds(events, "heal") and feat._chat.closed is not None, "a heal went out, the closed chat line learned")
    party.rows[1]["hp"] = 40
    chat.open, chat.text, chat.stuck = True, text, stuck
    _ticks(feat, ctx, rect, clock, seconds)
    return party, feat, ctx, events, chat


def test_step_c():
    # the keys are lost for another reason, the chat is closed: no Enter at all
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal()])
    chat = Chat(party, ctx)
    _ticks(feat, ctx, rect, clock, 8)
    party.rows[1]["hp"] = 40
    press = ctx.input.press
    ctx.input.press = lambda k: party.keys.append(("deaf", k)) if k not in ("enter",) else press(k)
    _ticks(feat, ctx, rect, clock, 40)
    steps = [e.get("chat") for e in _kinds(events, "input_step") if e["step"] == "c"]
    check(_kinds(events, "input_lost") and steps == ["closed"] and chat.enters == 0,
          f"chat closed: step c sends no Enter ({steps}, {chat.enters} Enter)")
    # open and empty: one Enter closes it, the heal comes back
    party, feat, ctx, events, chat = _chat_game()
    rec = _kinds(events, "input_recover")
    check(chat.enters == 1 and not chat.open and rec and rec[0]["step"] == "c",
          f"open + empty: 1 Enter, input_recover c ({chat.enters}, {rec})")
    # rc13.11.7: open with a typed line: nothing pressed at all, red line, the ladder goes on to d / e
    party, feat, ctx, events, chat = _chat_game(text="hello party")
    steps = [e["step"] for e in _kinds(events, "input_step")]
    step_c_keys = [k for k in chat.into if not (k.startswith("F") and k[1:].isdigit())]  # spell retries are F-keys
    check(not chat.sent and step_c_keys == [] and chat.enters == 0 and chat.text == "hello party",
          f"open + text: 0 keys from step c (no Enter / backspace / ctrl+a), the line untouched ({step_c_keys})")
    check(_kinds(events, "chat_has_text") and ctx.state["support_chat_text"] and steps[:5] == list("abcde"),
          f"chat_has_text + red line, then steps d / e ({steps})")
    # Enter does not close it: red line, no second Enter within 60 s
    party, feat, ctx, events, chat = _chat_game(stuck=True, seconds=55)
    check(chat.enters == 1 and ctx.state["support_chat_stuck"] and _kinds(events, "chat_stuck"),
          f"still open after Enter: red line, Enter once ({chat.enters})")
    check(not any(k.lower() == "esc" for _p, k in party.keys), "no ESC, ever")


def test_reread_before_enter():
    """rc13.11.7: Enter only when the re-read still says empty (a line typed between the reads = no Enter)."""
    party, feat, ctx, clock, events, rect, hud = _game([100, 100, 100, 100], [_heal()])
    chat = Chat(party, ctx)
    for reads, enters in ((["empty", "text"], 0), (["empty", "closed"], 0), (["empty", "empty", "closed"], 1)):
        seq = iter(reads)
        feat._chat.read = lambda f: next(seq)
        feat._chat_t, chat.enters = -1e9, 0
        out = feat._close_chat(rect)
        check(chat.enters == enters, f"reads {reads}: {enters} Enter ({out})")


def _self_buff(key="F7"):
    return SupportSpell(role="buff", name="toc do", icon="haste", page="F1", key=key, target="self", repeat_sec=1500,
                        enabled=True)


def test_one_spell_is_not_input_lost():
    party, feat, ctx, clock, events, rect, hud = _game([100, 100, 100, 100], [_heal(), _self_buff()])
    press = ctx.input.press
    ctx.input.press = lambda k: party.keys.append(("nothing", k)) if k == "F7" else press(k)  # a speed potion runs
    ctx.window = types.SimpleNamespace(activate=lambda: party.keys.append(("activate", None)))
    _ticks(feat, ctx, rect, clock, 200)
    f7 = [k for _p, k in party.keys if k == "F7"]
    fails = [e for e in _kinds(events, "spell_fail") if e["key"] == "F1:F7"]
    check(not _kinds(events, "input_lost") and not party.clicks and party.right == 0
          and not any(k in ("enter", None) for _p, k in party.keys), "one self buff dead: no ladder, no click / Enter")
    check(fails and all(e["reason"] == "no_effect" for e in fails) and 3 <= len(f7) <= 5,
          f"its own no_effect, again every 60 s ({len(f7)} presses in 200 s)")
    check(any("toc do" in w for w in ctx.state["support_no_effect"]), "yellow line after 3")


def test_two_spells_dead():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal(), _self_buff()])
    party.deaf = True
    ctx.window = types.SimpleNamespace(activate=lambda: True)
    _ticks(feat, ctx, rect, clock, 10)
    lost = _kinds(events, "input_lost")
    check(lost and lost[0]["why"] == "slots", f"heal and buff dead: input_lost ({lost[:1]})")
    _ticks(feat, ctx, rect, clock, 30)
    steps = [e["t"] for e in _kinds(events, "input_step")]
    check(all(b - a >= sp.LOST_RETRY_SEC - 0.01 for a, b in zip(steps, steps[1:])), f"one step per 5 s ({steps})")


def test_was_ok_then_dead():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal()])
    ctx.window = types.SimpleNamespace(activate=lambda: True)
    _ticks(feat, ctx, rect, clock, 3)
    check(_kinds(events, "heal") and not _kinds(events, "input_lost"), "the heal went out")
    party.rows[1]["hp"] = 40
    party.deaf = True
    _ticks(feat, ctx, rect, clock, 5)
    lost = _kinds(events, "input_lost")
    check(lost and lost[0]["why"] == "was_ok", f"heal ok, then dead twice: input_lost ({lost[:1]})")


def test_other_ok():
    party, feat, ctx, clock, events, rect, hud = _game([100, 50, 100, 100], [_heal(), _haste()])
    ctx.window = types.SimpleNamespace(activate=lambda: True)
    _ticks(feat, ctx, rect, clock, 3)
    n0 = len(_kinds(events, "buff_cast"))
    party.rows[1]["hp"] = 40
    press = ctx.input.press
    ctx.input.press = lambda k: party.keys.append(("broken", k)) if k == "F5" else press(k)  # only the heal key
    feat._rounds.clear()  # the party buff is due again
    _ticks(feat, ctx, rect, clock, 15)
    rec = _kinds(events, "input_recover")
    check(_kinds(events, "input_lost") and rec and rec[0]["step"] == "other_ok" and rec[0]["key"] == "F1:F6"
          and len(_kinds(events, "buff_cast")) > n0, f"the buff went out during the ladder: other_ok ({rec[:1]})")


if __name__ == "__main__":
    real = (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep,
            mana.time)
    for fn in (test_reader, test_step_c, test_reread_before_enter, test_one_spell_is_not_input_lost, test_two_spells_dead, test_was_ok_then_dead,
               test_other_ok):
        print("--", fn.__name__)
        fn()
    (sp.party_bars.read_panel, sp.hotbar.open_page, sp.hotbar.slot_ready, sp.buff_column.has, sp.time.sleep,
     mana.time) = real
    print("rc13.11.6 tests OK")
