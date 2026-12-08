"""rc13.7: fight like the player - drag the attack into the chat, know a death in under a second.

Evidence: mSKCU724/20261202_225134_hunt (rc13.6, elf 마도활, 240 px, move 0): 14 kills / 15 min, 17 one-click fights
capped at 25 s with the attack cursor and no damage, 26 fights picked at 239 px and dropped "out of range at 241-252
px" in 0.2-0.4 s, 1754 out_of_range_skips, 258 s idle with boxes on screen. The customer, by hand: press on the
monster, keep the button down, drag into the chat text, let go -> it attacks until the monster dies; hovering the
mouse over it afterwards and pressing F5 do not stop it. Monsters carry no HP bar.

1. drag_to_chat: down on the box -> DRAG_STEPS moves -> up at the chat drop; never a click on a monster
2. pick within the reach x 1.15, keep to x 1.35 (240 -> 276 / 324); 225134's lost fights at 241-252 px stay
3. death: hover_probe (attack / corpse / ground x2), HUD EXP tick, box gone 0.3 s; cast_after_drop
4. the wizard never runs the fight code; reach_step; summary next_target_ms / death_signal_counts / drags_per_kill
Run: python tests/test_rc13_7.py
"""
import os
import sys
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Tg, check  # noqa: E402
from test_rc13_5 import SWORD, Cursors, MeleeTg  # noqa: E402
from test_rc13_6 import bow_fight, events  # noqa: E402
from lineage_auto.config.models import RecordSettings, ScanSettings  # noqa: E402
from lineage_auto.control.controller import InputController  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import targeting as tgm  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.runtime.session import AccountSession  # noqa: E402
from lineage_auto.vision import exp_watch  # noqa: E402

RG = os.path.join(ROOT, "records_game")
REC_134 = os.path.join(RG, "mSKCU724", "20261202_225134_hunt")
MELEE_RECS = ("20261127_003555_hunt", "20261126_090350_hunt")


def frame_134(name):
    path = os.path.join(REC_134, name)
    return cv2.imread(path) if os.path.exists(path) else None


def drop_point(ctx):
    scan, rect = ctx.account.scan, ctx.rect()
    return rect.to_screen(scan.chat_drop_x * rect.w / 1280.0, scan.chat_drop_y * rect.h / 960.0)


def reach_240(ctx):
    ctx.account.scan.attack_range_px, ctx.account.scan.attack_range = 240, 12  # 225134's settings


# ---------------------------------------------------------------- 1. drag_to_chat
def test_drag_sequence():
    p = (CHAR[0] + 150, CHAR[1])
    ctx, cf, end = bow_fight([(0.0, p)], 1.0)
    log = ctx.input.log
    kinds = [x[0] for x in log]
    i = kinds.index("hold")
    j = kinds.index("release", i)
    moves = [x[1:] for x in log[i + 1:j] if x[0] == "move"]
    drag = ctx.recorder.kinds("drag_chat")
    print(f"   down at {log[i][1:]}, {len(moves)} moves to {moves[-1]}, drop {drop_point(ctx)}, {drag}")
    check(log[i][1:] == ctx.rect().to_screen(*p), "the button goes down on the monster")
    check(len(moves) == cb.DRAG_STEPS and moves[-1] == drop_point(ctx), "down -> DRAG_STEPS moves -> up at the drop")
    check(drag and drag[0]["ms_total"] <= 400 and drag[0]["weapon"] and drag[0]["dist"] == 150,
          "event drag_chat {target, dist, weapon, ms_total}")
    check("click" not in kinds and kinds.count("hold") == 1 and end["clicks"] == 1,
          "one drag a fight, never a click on the monster")
    check(not hasattr(cb, "DRAG_OFFSET") and not hasattr(cb, "HAND_CLICK_SEC")
          and not hasattr(cb, "RECLICK_IDLE_SEC") and not hasattr(InputController, "drag_nudge"),
          "the click / short-drag modes are gone")
    check(ScanSettings().chat_drop_y <= 915 and ScanSettings.from_dict({"chat_drop_y": 2000}).chat_drop_y == 915,
          "chat drop default inside the chat text, >= 30 px above the typing line")


def test_melee_replays():
    """003555 / 090350 hand fights (prince, melee true): one drag each, no click."""
    for name in MELEE_RECS:
        rec = os.path.join(RG, name)
        if not os.path.isdir(rec):
            print(f"skip: {name} not on this machine")
            continue
        hand = [e for e in events(rec) if e["kind"] == "fight_end" and e.get("melee")]
        bad = []
        for e in hand:
            p = (CHAR[0] + min(e["dist"] or 40, cb.MELEE_DIST - 5), CHAR[1])
            ctx = Ctx("prince")
            ctx.cursors, ctx.account.scan.melee_max_sec = Cursors(), 0.5
            cf = cb.CombatFeature(ctx, targeting=MeleeTg(ctx, p, alive=True))
            cb.CursorProbe.current_hash = staticmethod(lambda: SWORD)
            cf.engage(types.SimpleNamespace(local=p, screen=ctx.rect().to_screen(*p)), ctx.rect(), CHAR,
                      force_melee=True)
            kinds = [x[0] for x in ctx.input.log]
            if kinds.count("hold") != 1 or "click" in kinds or len(ctx.recorder.kinds("drag_chat")) != 1:
                bad.append(e["t"])
        cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
        print(f"   {name}: {len(hand)} hand fights, bad {bad[:5]}")
        check(hand and not bad, f"{name}: every hand fight = one drag into the chat, no click")


# ---------------------------------------------------------------- 2. reach hysteresis
def test_hysteresis():
    ctx = Ctx("elf")
    reach_240(ctx)
    tg = Tg(ctx, (CHAR[0] + 200, CHAR[1]))
    at = lambda px, **k: tg.in_hand_reach((CHAR[0] + px, CHAR[1]), CHAR, **k)  # noqa: E731
    check(at(276) and not at(277), "240 px -> picked within 276 px (x 1.15)")
    check(at(324, keep=True) and not at(325, keep=True), "the lock is kept to 324 px (x 1.35)")
    melee = Tg(Ctx("prince"), (CHAR[0] + 40, CHAR[1]))
    check(not melee.in_hand_reach((CHAR[0] + cb.MELEE_DIST + 5, CHAR[1]), CHAR, keep=True),
          "the melee rule is never stretched")


def test_replay_225134_lost():
    if not os.path.isdir(REC_134):
        print("skip: 225134 not on this machine")
        return
    ev = events(REC_134)
    lost = [e for e in ev if e["kind"] == "fight_end" and e["outcome"] == "lost" and "out of range" in e["detail"]]
    frame = frame_134("f_00001.jpg")
    now = []
    for e in lost:  # picked at 239 px, the box then at the recorded distance
        path = [(0.0, (CHAR[0] + 239, CHAR[1])), (0.2, (CHAR[0] + e["dist"], CHAR[1]))]
        now.append(bow_fight(path, 0.8, frames=[frame], setup=reach_240)[2]["outcome"])
    n_lost = now.count("lost")
    print(f"   recorded: {len(lost)} lost at {min(e['dist'] for e in lost)}-{max(e['dist'] for e in lost)} px -> "
          f"now {n_lost} lost ({ {o: now.count(o) for o in set(now)} })")
    check(len(lost) == 26 and n_lost == 0, "225134: the lost fights at 241-252 px are kept now")
    # the idle time with boxes on screen: a gap between two fights ends at its first box <= 276 px
    skips = [e for e in ev if e["kind"] == "out_of_range_skip"]
    pick = 240 * tgm.REACH_PICK
    fights = hunt_metrics.fights(ev)
    gaps = [(b, c) for (_a, b, _o), (c, _d, _p) in zip(fights, fights[1:])]
    idle = after = 0.0
    for b, c in gaps:
        inside = [e for e in skips if b <= e["t"] <= c]
        if not inside:
            continue
        idle += c - b
        first = next((e["t"] for e in inside if min(e.get("dists") or [9999]) <= pick), c)
        after += first - b
    print(f"   {len(skips)} out_of_range_skip scans, {sum(min(e.get('dists') or [9999]) <= pick for e in skips)} "
          f"with a box <= {pick:.0f} px; idle with boxes {idle:.0f} s -> {after:.0f} s")
    check(after < 0.7 * idle, "the idle time with boxes on screen drops by a third or more")


# ---------------------------------------------------------------- 3. death in < 1 s
def test_probe_kind():
    c = Cursors()
    for h, want in (("c0c0201818000000", "attack"), ("c0e0783028000000", "attack"), ("f0f0f03800000000", "corpse"),
                    ("80e0e0e060000000", "ground"), ("fc92fe3800000000", "aim"), ("corpse", "corpse")):
        check(cb.probe_kind(c, h) == want, f"hover_probe: {h} = {want}")


def test_probe_death():
    p = (CHAR[0] + 150, CHAR[1])
    for after, want in (("ground", ("gone", "vanished")), ("corpse", ("corpse_cursor",))):
        t0 = cb.time.time()
        # rc13.8: the box leaves the detections with the cursor - ground alone no longer ends a fight
        ctx, cf, end = bow_fight([(0.0, p)], 5.0, gone_at=1.0,
                                 cursor=lambda a=after: "sword" if cb.time.time() - t0 < 1.0 else a)
        probes = ctx.recorder.kinds("hover_probe")
        print(f"   {after} from 1.0 s: {end['outcome']} at {end['seconds']} s ({len(probes)} probes)")
        check(end["outcome"] in want and end["seconds"] - 1.0 < 1.5,
              f"{after} at the lock -> {want[0]} within 1.5 s (rc13.8: + the {cb.GONE_HOLD_SEC}s ground hold)")
        check(all(pr["ms"] < 150 for pr in probes), "each probe is a short visit")
        last_move = [x for x in ctx.input.log if x[0] == "move"][-1][1:]
        check(last_move == drop_point(ctx), "the mouse goes back to the chat drop after a probe")
    ctx, cf, end = bow_fight([(0.0, p)], 2.0)
    n = len(ctx.recorder.kinds("hover_probe"))
    print(f"   alive 2 s: {n} probes, fight loop {end['hz']} Hz")
    check(end["outcome"] == "cap" and n >= 7 and end["hz"] >= 5, "a probe every ~0.2 s, fight loop >= 5 Hz")


def test_exp_tick():
    names = ("f_00050.jpg", "f_00050.jpg", "f_00051.jpg", "f_00052.jpg", "f_00053.jpg", "f_00054.jpg")
    if frame_134("f_00054.jpg") is None:
        print("skip: 225134 frames not on this machine")
        return
    w = exp_watch.ExpWatch()
    reads = [w.observe(exp_watch.crop(frame_134(f))) for f in names]
    check(reads == [False, False, True, False, False, True], f"39.3390 -> 39.3419 -> 39.3437 % ticks ({reads})")
    ctx = Ctx("elf")
    cf = cb.CombatFeature(ctx, targeting=Tg(ctx, (CHAR[0] + 150, CHAR[1])))
    crops = iter([exp_watch.crop(frame_134(f)) for f in ("f_00050.jpg", "f_00051.jpg", "f_00053.jpg", "f_00054.jpg")])
    cf._exp_crop = lambda rect: next(crops)
    cf._reset_clicks(0.0)
    cf._dragged, cf._skipped = (1, 1), {}
    a = (CHAR[0] + 150, CHAR[1])
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    check(not cf._exp_tick(ctx.rect(), a, 10.0) and not cf._exp_tick(ctx.rect(), a, 10.5),
          "first read = baseline; a tick while the probe still sees the attack cursor = someone else's kill")
    cb.CursorProbe.current_hash = staticmethod(lambda: "corpse")

    def tick(t):  # rc13.8: a due probe comes before the EXP read - the probe has just run here
        cf._probe_t = t
        return cf._exp_tick(ctx.rect(), a, t)
    check(not tick(11.0) and tick(11.5),
          "a tick and no attack cursor on the lock: exp_tick kill")
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    check("exp_tick" in cb.KILL_OUTCOMES and cb.DEATH_SIGNAL["exp_tick"] == "exp" and cb.BOX_GONE_SEC == 0.3,
          "exp_tick counts as a kill (signal exp); BOX_GONE_SEC 0.3")


def test_cast_after_drop():
    p = (CHAR[0] + 150, CHAR[1])
    state = {}

    def setup(ctx):
        cf_ref = state

        def buff(rect):  # one buff key 0.5 s after the drag
            cf = cf_ref.get("cf")
            if cf is not None and not cf_ref.get("done") and cf._dragged is not None and \
                    cb.time.time() - cf._hold_t > 0.5:
                cf_ref["done"] = True
                ctx.input.last_key = ("F7", cb.time.monotonic())
                return True
            return False
        state["buff"] = buff
    orig = cb.CombatFeature._buff_in_fight
    cb.CombatFeature._buff_in_fight = lambda self, rect: (state.setdefault("cf", self), state["buff"](rect))[1]
    try:
        ctx, cf, end = bow_fight([(0.0, p)], 1.5, setup=setup)
    finally:
        cb.CombatFeature._buff_in_fight = orig
    after = ctx.recorder.kinds("cast_after_drop")
    print(f"   {after}, drags {len(ctx.recorder.kinds('drag_chat'))}")
    # rc13.11.9 A2: a key in the fight stops the game's attack - the lock is dragged again at once (recast_drag)
    drags = ctx.recorder.kinds("drag_chat")
    check(len(after) == 1 and after[0]["key"] == "F7" and after[0]["ok"] is True
          and len(drags) == 2 and drags[-1]["why"] == "recast" and len(ctx.recorder.kinds("recast_drag")) == 1,
          "a buff key after the drop: dragged again (recast), cast_after_drop ok")


# ---------------------------------------------------------------- 4. wizard / reach_step / summary / recording
def test_wizard_never_attacks():
    fake = lambda cls: types.SimpleNamespace(account=types.SimpleNamespace(character_class=cls))  # noqa: E731
    check(not AccountSession.attacks(fake("wizard")) and AccountSession.attacks(fake("elf"))
          and AccountSession.attacks(fake("prince")), "wizard: no fight code; elf / prince: fight")
    import inspect
    src = inspect.getsource(AccountSession._run)
    gate = src.index("if not self.attacks():")
    check(gate < src.index("self.targeting.rehover_last(rect)") and gate < src.index("self.combat.engage(")
          and "attack_idle" not in src, "the wizard gate comes before any targeting / engage call")
    wiz = types.SimpleNamespace(attacks=lambda: False, targeting=types.SimpleNamespace(last_out_points=[(900, 380)]),
                                account=types.SimpleNamespace(scan=types.SimpleNamespace(move_range=8)))
    check(AccountSession._reach_step(wiz, None, CHAR, -100.0, now=0.0) is False, "a wizard never takes a reach_step")


def test_reach_step():
    clicks, evs = [], []
    rect = Ctx("elf").rect()

    def session(lead_steps, move_range=8, box=300):
        lead = types.SimpleNamespace(active=lambda: True, vec=(1, 1), steps=lambda: lead_steps)
        # rc13.8: the step only happens for a box nearly in reach (reach_in_use + 60 px, never past 360 px)
        tg = types.SimpleNamespace(last_out_points=[(CHAR[0] + box, CHAR[1])], leader=lead, step_px=lambda r: 20.0,
                                   reach_in_use=lambda r=None: 260.0)
        ctx = types.SimpleNamespace(input=types.SimpleNamespace(click_at=lambda x, y: clicks.append((x, y))),
                                    note_walk=lambda *a, **k: None,
                                    recorder=types.SimpleNamespace(event=lambda k, **d: evs.append((k, d))))
        return types.SimpleNamespace(attacks=lambda: True, targeting=tg, ctx=ctx,
                                     account=types.SimpleNamespace(scan=types.SimpleNamespace(move_range=move_range),
                                                                   weapon_kind=lambda: "sword"))  # rc13.11.15: never a bow
    s = session(3.0)
    check(not AccountSession._reach_step(s, rect, CHAR, last_target=0.0, now=1.5), "under 2 s idle: stand (rc13.10.4)")
    check(AccountSession._reach_step(s, rect, CHAR, last_target=0.0, now=3.5) and clicks == [(CHAR[0] + 40, CHAR[1])],
          f"2 s idle, boxes past the reach: 2 steps (40 px) toward the nearest ({clicks})")
    check(evs[-1] == ("reach_step", {"from_dist": 300, "to_dist": 260, "leader_dist": 3.0}), f"event {evs[-1]}")
    check(not AccountSession._reach_step(session(3.0, box=400), rect, CHAR, last_target=0.0, now=20.0),
          "rc13.8: a box 400 px away is never walked to (reach 260 + 60)")
    check(not AccountSession._reach_step(s, rect, CHAR, last_target=0.0, now=4.0), "one step per 2 s")
    check(AccountSession._reach_step(session(9.0), rect, CHAR, last_target=0.0, now=9.0),
          "rc13.10.4: 9 + 2 steps <= move_range 8 + 3 from the leader: a step")
    check(not AccountSession._reach_step(session(10.0), rect, CHAR, last_target=0.0, now=19.0),
          "10 + 2 steps > move_range 8 + 3 from the leader: stand")
    check(not AccountSession._reach_step(session(1.0, move_range=0), rect, CHAR, last_target=0.0, now=9.0),
          "move_range 0: stand")


def test_summary():
    ev = [{"kind": "kill_next", "t": 1.0, "ms": ms, "signal": sig} for ms, sig in
          ((400, "cursor"), (550, "cursor"), (700, "chat"), (900, "exp"), (2900, "box"))]
    ev += [{"kind": "drag_chat", "t": 1.0}] * 6
    ev += [{"kind": "fight_end", "t": 10.0 * i, "seconds": 3.0, "outcome": "chat_kill"} for i in range(1, 5)]
    m = hunt_metrics.metrics(ev, 60.0)
    print(f"   {m['next_target_ms']} {m['death_signal_counts']} drags/kill {m['drags_per_kill']}")
    check(m["next_target_ms"] == {"p50": 700, "p90": 2900, "n": 5}
          and m["death_signal_counts"] == {"cursor": 2, "chat": 1, "exp": 1, "box": 1} and m["drags_per_kill"] == 1.5,
          "summary next_target_ms p50/p90, death_signal_counts, drags_per_kill")
    from lineage_auto.runtime.recorder import Recorder
    rec = Recorder.__new__(Recorder)
    rec._fights, rec._timings = {}, {}
    rec.counts = {"fight_beats": 60, "fight_ms": 10000}
    rec.mode, rec.frames, rec.clock, rec.started = "hunt", 0, lambda: 60.0, 0.0
    check(rec.summary()["fight_hz"] == 6.0, "summary fight_hz = fight loop beats a second")


def test_recording_cap():
    check(RecordSettings.from_dict({"max_frames": 10}).max_frames == 0
          and RecordSettings.from_dict({"max_frames": 250}).max_frames == 250
          and RecordSettings().max_frames == 0, "a 10-frame cap (mSKCU724) reads as automatic; 0 is the default")


def test_key_lets_go():
    log = []
    backend = types.SimpleNamespace(mouse_down=lambda b: log.append("down"), mouse_up=lambda b: log.append("up"),
                                    press=lambda k: log.append(k))
    inp = InputController(backend)
    inp.hold_left()
    inp.press("f5")
    check(log == ["down", "up", "f5"] and inp.holding_left is False, "a key never goes out with the button down")


if __name__ == "__main__":
    for fn in (test_drag_sequence, test_hysteresis, test_probe_kind, test_probe_death, test_exp_tick,
               test_cast_after_drop, test_wizard_never_attacks, test_reach_step, test_summary, test_recording_cap,
               test_key_lets_go, test_replay_225134_lost, test_melee_replays):
        print("--", fn.__name__)
        fn()
    print("rc13.7 tests OK")
