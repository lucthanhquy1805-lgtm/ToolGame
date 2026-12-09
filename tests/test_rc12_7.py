"""rc12.7 (rc12.6 field records: prince mG1RN30H/20261201_011014, elf m6TSP63T/20261201_011015).

A. wall loop: 011014 t=191-202 picked the same wall box 56 times (walk home -> _in_range_box -> home_fight ->
   quick_next -> wall, 0 clicks = the character stood still 11 s). A wall / unreachable spot is now banned
   (targeting.BAN_SEC 15 s, BAN_PX 40, next to the character too); _in_range_box / quick_next / acquire skip it.
   Replayed on the saved frames at t=191: every spot ends as a wall at most once.
B. idle_gap: the 16 s "gaps" of 011014 were fights (a melee hold / one elf click sends no input for 10-20 s and the
   gap was measured from the fight before to the last click of the fight after). A fight is never idle now and a
   gap ends when a beat engages.
C. loop_stall: a beat step over STALL_SEC (not the fight / a walk) = event loop_stall with the step name.
Run: .venv/Scripts/python tests/test_rc12_7.py
"""
import json
import math
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_hunt_records as H  # noqa: E402
from lineage_auto.characters import CombatStyle  # noqa: E402
from lineage_auto.runtime import session as S  # noqa: E402

RG = os.path.join(ROOT, "records_game")
PRINCE = os.path.join(RG, "mG1RN30H", "20261201_011014_hunt")
ELF = os.path.join(RG, "m6TSP63T", "20261201_011015_hunt")


def _recorder(events):
    return types.SimpleNamespace(
        count=lambda k, n=1: None, event=lambda kind, **d: events.append(dict(d, kind=kind)),
        fight=lambda *a: None, frame=lambda *a, **k: None, begin_scan=lambda: None, timing=lambda *a: None,
        hover=lambda *a, **k: None, credit=lambda **k: None, path=".")


def test_wall_loop_011014():
    if not os.path.exists(os.path.join(PRINCE, "f_00152.jpg")):
        print("skip: 011014 frames not on this machine")
        return
    from lineage_auto.features import targeting as tg

    r = H.Replay(PRINCE, hunt_map="fallen_blessed", zone="타락한 축복의 땅의 봄")
    events = []
    r.ctx.recorder = _recorder(events)
    r.ctx.account.scan.move_range, r.ctx.account.scan.search_range = 8, 25  # as the game PC ran it
    r.ctx.character.style = CombatStyle.MELEE
    r.clock.now = 191.1
    t = r.targeting
    t.leader.mode = "follow"  # rc13.11.23: standing by the leader nothing past the hand reach is walked to - this is the
    # not-standing path (solo / a free hunt), where a wall box can still be picked
    picks = []
    for _beat in range(40):  # 40 beats = what the old loop spent on 2 wall boxes
        t.see(r.frame_at(r.clock.now), H.CHAR)
        p = S._in_range_box(t, r.rect, H.CHAR)
        if p is None:
            r.clock.sleep(0.2)
            continue
        r.mouse["xy"] = p
        r.combat.engage(tg.Target(*p, *p), r.rect, H.CHAR)
        picks.append((r.clock.now, p, r.combat.last_outcome))
        if r.combat.last_outcome != "wall":
            break
    walls = [p for _t, p, o in picks if o == "wall"]
    print(f"   011014 t=191: {len(picks)} picks, {len(walls)} walls {walls}, then {picks[-1][2]}")
    for i, a in enumerate(walls):
        assert not any(math.dist(a, b) < tg.BAN_PX for b in walls[i + 1:]), f"wall spot picked again: {walls}"
    assert picks[-1][2] != "wall", "never left the walls"


def test_ban_near():
    from lineage_auto.features import targeting as tg

    now = [0.0]
    ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=types.SimpleNamespace()), state={})
    t = tg.TargetingFeature.__new__(tg.TargetingFeature)
    t.ctx, t.clock, t.char, t.minimap = ctx, (lambda: now[0]), (640, 380), None
    t._blocked, t._bans, t.next_points = [], [], [(700, 380), (900, 380)]
    t.world = lambda p: None
    t.ban((700, 380))  # 60 px away: near, still banned
    assert t.is_banned((730, 380)) and not t.is_banned((745, 380)), "BAN_PX 40"
    assert t.is_blocked((700, 380))
    now[0] = tg.BAN_SEC - 0.1
    assert t.is_banned((700, 380))
    now[0] = tg.BAN_SEC + 0.1
    assert not t.is_banned((700, 380)), "BAN_SEC 15"


def _idle_session():
    events = []
    st = types.SimpleNamespace(
        ctx=types.SimpleNamespace(recorder=_recorder(events), input=types.SimpleNamespace(last_action_t=None)),
        _idle_open=None, _busy_end=0.0, targeting=types.SimpleNamespace(last_monsters=[(660, 380)]))
    st._nearest_box = lambda char: S.AccountSession._nearest_box(st, char)
    return st, events


def test_idle_not_a_fight():
    st, events = _idle_session()
    now = time.monotonic()
    st.ctx.input.last_action_t = now - 20  # the fight before: last click 20 s ago, then a 19 s melee hold
    st._busy_end = now - 0.1  # ... that ended right now
    S.AccountSession._idle_watch(st, (640, 380), False)
    assert st._idle_open is None and not events, "a fight that just ended is not idle"
    # a real gap: no fight, no click for 2 s, then a beat engages
    st._busy_end, st.ctx.input.last_action_t = 0.0, now - 2.0
    S.AccountSession._idle_watch(st, (640, 380), False)
    assert st._idle_open is not None and not events
    st.ctx.input.last_action_t = now + 30  # the fight's last click must not stretch the gap
    S.AccountSession._idle_watch(st, (640, 380), False, acting=True)
    assert events and events[0]["kind"] == "idle_gap" and 1.9 <= events[0]["seconds"] < 3, events


def test_loop_stall():
    events, logs = [], []
    st = types.SimpleNamespace(ctx=types.SimpleNamespace(recorder=_recorder(events), log=logs.append))
    steps = [("start", 0.0), ("mouse", 0.01), ("acquire", 2.6), ("engage", 30.0), ("walk_home", 40.0)]
    S.AccountSession._stall_check(st, steps)
    assert events and events[0]["step"] == "acquire" and events[0]["seconds"] == 2.59, events
    events.clear()
    S.AccountSession._stall_check(st, [("start", 0.0), ("engage", 20.0), ("wander", 25.0)])
    assert not events, "a fight / a walk is not a stall"


def test_records_report():
    """What the field records say: the old idle_gap events sat on fights; the 011014 wall run."""
    for rec in (PRINCE, ELF):
        path = os.path.join(rec, "events.jsonl")
        if not os.path.exists(path):
            continue
        ev = [json.loads(line) for line in open(path, encoding="utf-8")]
        ends = [e for e in ev if e["kind"] == "fight_end"]
        fights = [(e["t"] - e["seconds"], e["t"]) for e in ends]
        gaps = [e for e in ev if e["kind"] == "idle_gap"]
        on_fight = sum(any(a < g["t"] - 1 and b > g["t"] - g["seconds"] + 1 for a, b in fights) for g in gaps)
        walls = sum(e["outcome"] == "wall" for e in ends)
        print(f"   {os.path.basename(rec)}: {len(gaps)} idle_gap ({on_fight} overlap a fight), {walls} walls")


if __name__ == "__main__":
    for fn in (test_ban_near, test_idle_not_a_fight, test_loop_stall, test_records_report, test_wall_loop_011014):
        fn()
        print(f"ok {fn.__name__}")
