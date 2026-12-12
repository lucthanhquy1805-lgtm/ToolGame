"""rc13.11.28 (knight 20261211_000827_hunt: stop 300 / zone 200 walked 300-500 px off its spot; the crown left the top of
the screen and the knight stood 165 s): the crown lost = a few clicks toward its last read. The rc13.11.28 "zone round
our stand spot" was undone by rc13.11.29 (tests/test_rc13_11_29.py). Run: python tests/test_rc13_11_28.py"""
import math
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.features import leader as lm  # noqa: E402
from lineage_auto.runtime import session as sm  # noqa: E402
from test_rc13_11_23 import _lead, _vec  # noqa: E402
from test_rc13_11_20 import CHAR  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _knight(stop=300, zone=200):
    lead, ctx, t = _lead(cls="knight", weapon="sword")
    sc = ctx.account.scan
    sc.melee_pull, sc.leader_stop_px, sc.pull_zone_px = True, stop, zone
    lead.src, lead._seen_t, lead._active = "screen", 0.0, True
    ctx.state["char"] = CHAR
    return lead, ctx, t


def _put(lead, dx_px, dy_px):
    k = lm.minimap.SCALE
    lead.vec = (dx_px / k, dy_px / k)
    lead.point = (CHAR[0] + dx_px, CHAR[1] + dy_px)


class _Rect:
    w, h = 1280, 960

    def to_screen(self, x, y):
        return x, y


def test_lost_search():
    lead, ctx, _t = _knight()
    k = lm.minimap.SCALE
    lead._last = ((0.0, -(CHAR[1] - 60) / k), 0.0, None)  # last read: straight up, 60 px under the top edge
    clicks, events = [], []
    ctx.char_pos = lambda rect: CHAR
    ctx.input = types.SimpleNamespace(click_at=lambda x, y: clicks.append((x, y)))
    ctx.note_walk = lambda *a, **k: None
    ctx.recorder = types.SimpleNamespace(count=lambda *a: None, event=lambda kind, **d: events.append((kind, d)))
    me = types.SimpleNamespace(ctx=ctx)
    r = _Rect()
    for i in range(6):
        sm.AccountSession._lost_search(me, r, lead)
        me._lost_t = -1e9  # the gap passed
    check(len(clicks) == sm.LOST_SEARCH_CLICKS, f"{sm.LOST_SEARCH_CLICKS} clicks, then stand ({len(clicks)})")
    check(all(abs(x - CHAR[0]) < 1 and y < CHAR[1] for x, y in clicks), f"toward the last read: up ({clicks[:1]})")
    check(events and events[0][0] == "leader_search", "event leader_search")
    me2, clicks[:] = types.SimpleNamespace(ctx=ctx), []
    lead._last = ((0.0, -80.0 / k), 0.0, None)  # 80 px off, mid screen: hidden, not gone (e2e t4)
    sm.AccountSession._lost_search(me2, r, lead)
    check(not clicks, "a crown lost in the middle of the screen: no click")


def test_ui_strings():
    from lineage_auto.ui.i18n import I18N
    for lang, t in I18N.items():
        check(all(k in t for k in ("pull_zone_hint", "warn_stop_far")), f"{lang}: zone hint + stop warning")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
