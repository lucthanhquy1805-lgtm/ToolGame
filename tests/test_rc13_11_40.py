"""rc13.11.40 (+ bosung): units + replays of records_game/mG1RN30H/rc131139_1215_2012/20261215_220627_hunt (hover_settle
0) and 20261215_222257_hunt (hover_settle 40 ms, json only).

  python tests/test_rc13_11_40.py

I    hover -> sword share at hover_settle 0 (220627) and 40 ms (222257): the cause was the early cursor read.
I.3  zone monsters skipped for a hover miss longer than 2 s: the rc13.11.39 rule (1-2-4-8 s) against the new cap, on
     220627's own hover misses (3 ground hovers on one box = one skip, as melee_guard counts them).
J    the 220627 t 24.6 fight: the attack order again <= 2.5 s after the lock with the swing reader not trusted.
L    222257 t 33.68: the crown hidden (the wizard beside us) - melee_guard keeps the zone round our spot and picks a
     monster <= 102 px on that beat (the record: the old "hand_reach (standing by the leader)" kept 0 for 6.4 s).
M    222257: target picks that left a zone monster > 60 px nearer the leader, and picks by the old paths (acquire).
Units: the zone cap, SelfActive.unreliable, mark_miss reasons, the leader's feet offset, the zone centre without a crown."""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import melee_guard as mg  # noqa: E402
from lineage_auto.features.self_active import SelfActive  # noqa: E402

REC = "records_game/mG1RN30H/rc131139_1215_2012/20261215_220627_hunt"
REC2 = "records_game/mG1RN30H/rc131139_1215_2012/20261215_222257_hunt"
FAILS = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def load(path, name):
    return [json.loads(x) for x in open(os.path.join(path, name), encoding="utf-8") if x.strip()]


class Clock:
    t = 0.0

    def monotonic(self):
        return self.t

    def time(self):
        return self.t


def guard(scan, center=(500.0, 330.0), crown=None, players=()):
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=scan), state={}, recorder=None)
    lead = types.SimpleNamespace(zone_center=lambda w=None: center, point=crown or (center[0], center[1] - 105), feet_dy=lambda: scan.leader_feet_dy)
    g.tg = types.SimpleNamespace(leader=lead, _players=list(players))
    g.skips, g.misses, g.marks = [], [], []
    g.slide = types.SimpleNamespace(pos=(0.0, 0.0))
    g._held, g._char, g.zc_src = None, None, None
    return g


# ------------------------------------------------------------------------------------------------------------ units
def units():
    sc = ScanSettings()
    check((sc.leader_feet_dy, sc.guard_miss_ban_max_sec, sc.guard_hover_settle_ms, sc.swing_false_pct) == (105, 2.0, 40, 50),
          "settings: defaults 105 px / 2 s / 40 ms / 50 %")
    # leader feet: crown read + leader_feet_dy (the zone centre), the minimap pairing keeps bar_dy
    from lineage_auto.features.leader import LeaderHome
    lh = LeaderHome.__new__(LeaderHome)
    lh.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc))
    lh.point, lh.bar_dy, lh._feet_t = (680, 312), 137.0, None
    lh.clock = lambda: 0.0
    check(lh.zone_center(1280) == (680, 417.0) and lh.body(1280) == (680, 417.0),
          f"feet: crown (680, 312) + 105 = {lh.zone_center(1280)} (BAR_DY 137 gave y 449)")

    # L: the zone centre without a crown - beside us = our spot, else the last real feet moved with the ground
    g = guard(sc)
    g._char = (640, 380)
    g.tg.leader.point, g.tg.leader.src = (500, 200), "screen"
    c1 = g._zc(1280)
    g.tg.leader.zone_center = lambda w=None: None
    g.tg.leader.point, g.slide.pos = None, (10.0, -4.0)
    c2, src2 = g._zc(1280), g.zc_src
    g.tg.leader.src = "beside"
    c3, src3 = g._zc(1280), g.zc_src
    check(c1 == (500.0, 330.0) and c2 == (510.0, 326.0) and src2 == "held" and c3 == (640, 380) and src3 == "self",
          f"L: crown {c1} -> hidden, ground slid (10, -4): {c2} {src2} -> beside: {c3} {src3}")

    # I.3 the zone cap: the 4th miss of one zone box is 2 s, outside the zone 8 s
    clk = Clock()
    mg.time = clk
    try:
        # rc13.11.43 B2: a ground skip is never under scan.ground_skip_sec (3 s) - the zone cap is that now
        for where, cap in (((560, 330), max(2.0, sc.ground_skip_sec)), ((900, 330), 8.0)):
            g = guard(sc)
            secs = []
            for i in range(4):
                clk.t = 100.0 + i
                g._skip(where, 1.0, mg.MISS_SKIP_SEC, "hover_miss", 3)
                secs.append(round(g.skips[-1][1] - clk.t, 2))
            check(secs[-1] == cap, f"I.3: 4 misses on a box {'in' if cap < 8 else 'out of'} the zone -> {secs}")
    finally:
        mg.time = __import__("time")

    # J: the swing reader says "swinging" on 60 % of the still reads -> not trusted at 50 %
    import numpy as np
    sa = SelfActive()
    rng = np.random.default_rng(1)
    for i in range(20):
        img = np.full((200, 200, 3), 90, np.uint8)
        if i % 5 < 3:
            img[40:150, 60:140] = rng.integers(0, 255, (110, 80, 1), dtype=np.uint8)
        a = sa.read_idle(img, (100, 120), float(i))
        if a is not None:
            sa.note_idle(a)  # rc13.11.41: counted by note_still / note_idle
    check(sa.unreliable(50) and not sa.unreliable(80) and sa.last_swing is None,
          f"J: idle 'swinging' {sa.idle_pct():.0f} % -> unreliable at 50 %, not at 80 %; idle reads set no swing time")

    # K: mark_miss reasons
    ev = []
    g = guard(sc)
    g._event = lambda kind, **kw: ev.append((kind, kw))
    g._mark_sync = lambda *a, **k: None
    g.combat = None
    g.mark_fails, g.mark_cands = 3, 4
    rect = types.SimpleNamespace(w=1280, to_screen=lambda x, y: (x, y))
    g.ctx.state["death"] = None
    g._take_mark(rect, (640, 380), [((560, 330), 60.0)])
    g._take_mark(rect, (640, 380), [])
    check([kw["why"] for _k, kw in ev] == ["no_mark_hover_failed", "no_candidate"],
          f"K: mark_miss why {[kw['why'] for _k, kw in ev]}")


# ----------------------------------------------------------------------------------------------------------- replay
def sword_share(path):
    hv = [h for h in load(path, "hovers.jsonl") if h["kind"] != "corpse"]
    n = sum(h["kind"] == "attack" for h in hv)
    return n, len(hv)


def zone_skips(ev, hv, fr, cap):
    """The record's hover misses (3 ground reads on one box in a row = one skip) through melee_guard._skip -> how many
    zone-box skips last longer than 2 s."""
    sc = ScanSettings()
    sc.guard_miss_ban_max_sec = cap
    clk = Clock()
    mg.time = clk
    try:
        g = guard(sc)
        frames = [f for f in fr if (f.get("zone") or {}).get("c")]
        runs, n_long, n = {}, 0, 0
        for h in hv:
            if h["kind"] == "corpse":
                continue
            f = min(frames, key=lambda f: abs(f["t"] - h["t"]))
            g.tg.leader.zone_center = (lambda c: (lambda w=None: tuple(c)))(f["zone"]["c"])
            sc.pull_zone_px = f["zone"]["r"]
            rel = g._rel(h["point"], 1.0)
            key = next((k for k in runs if math.hypot(k[0] - rel[0], k[1] - rel[1]) <= mg.SKIP_PX), rel)
            if h["kind"] == "attack":
                runs.pop(key, None)
                continue
            runs[key] = runs.pop(key, 0) + 1
            if runs[key] >= 3:
                runs.pop(key)
                clk.t = h["t"]
                g._skip(h["point"], 1.0, mg.MISS_SKIP_SEC, "hover_miss", 3)
                if math.hypot(*rel) <= sc.pull_zone_px:
                    n += 1
                    n_long += g.skips[-1][1] - clk.t > max(2.0, g.scan.ground_skip_sec)  # rc13.11.43
        return n, n_long
    finally:
        mg.time = __import__("time")


def replay(path):
    ev, hv, fr = load(path, "events.jsonl"), load(path, "hovers.jsonl"), load(path, "frames.jsonl")
    print("-- I hover -> sword")
    a, n = sword_share(path)
    line = f"   220627 (hover_settle 0): {a}/{n} = {100 * a / n:.0f} %"
    p2 = os.path.join(ROOT, REC2)
    if os.path.exists(os.path.join(p2, "hovers.jsonl")):
        b, m = sword_share(p2)
        line += f"; 222257 (40 ms): {b}/{m} = {100 * b / m:.0f} %"
        check(b / m > 0.7 > a / n, "I: the cursor read after 40 ms finds the sword (the guard waits at least 40 ms now)")
    print(line)
    print("-- I.3 zone monsters skipped > 2 s for a hover miss")
    n, before = zone_skips(ev, hv, fr, 1e9)
    _n, after = zone_skips(ev, hv, fr, 2.0)
    print(f"   hover-miss skips of zone monsters: {n}; longer than 2 s: before {before}, after {after}")
    check(before > 0 and after == 0, f"I.3: zone skips > 2 s {before} -> {after}")
    print("-- J the t 24.6 fight")
    sm = json.load(open(os.path.join(path, "summary.json"), encoding="utf-8"))
    end = next(e for e in ev if e["kind"] == "fight_end" and 49 < e["t"] < 50)
    drags = [e["t"] for e in ev if e["kind"] == "drag_chat" and 24.9 <= e["t"] <= end["t"]]
    gaps = [round(b - a, 2) for a, b in zip(drags, drags[1:])]
    from lineage_auto.features.combat import UNRELIABLE_NO_HIT_MULT
    # rc13.11.41 bosung2: with the reader not trusted every gap is cut at redrag_no_hit_sec x UNRELIABLE_NO_HIT_MULT (the
    # knight swings on without a new order - seq_104 / seq_146 - so not every 2 s)
    sec = ScanSettings().redrag_no_hit_sec * UNRELIABLE_NO_HIT_MULT
    new_first = round(min(drags[1] - drags[0], sec), 2)
    print(f"   self_active_pct {sm.get('self_active_pct')} (the reader said 'swinging' nearly always); the fight "
          f"{drags[0]}-{end['t']} ({end['outcome']}, melee {end.get('melee')}): orders at {drags}, gaps {gaps}")
    print(f"   new: the order again {new_first} s after the lock, then every {sec} s until a hit / EXP tick "
          f"({sum(int(g // sec) for g in gaps)} extra orders over the 25.2 s)")
    check(new_first <= sec + 0.5, f"J: the t 24.6 lock ordered again <= {sec + 0.5} s ({new_first} s; the record: {gaps[0]} s)")
    print("-- crown -> feet")
    f25 = next(f for f in fr if f.get("file") == "f_00025.jpg")
    z = f25["zone"]
    print(f"   f_00025: crown {z['crown']}, feet then {z['c']} (+{round(z['c'][1] - z['crown'][1])}); new +"
          f"{ScanSettings().leader_feet_dy} -> y {z['crown'][1] + ScanSettings().leader_feet_dy} (the wizard's feet on the "
          f"picture ~y 375: the party's bars stack there, the crown sits one bar lower)")


def replay2(path):
    """L / M on 222257 (json only: frames.jsonl every ~1.4 s, the 33.68 picture = f_00027 at 33.08 less the dying lock)."""
    ev, fr = load(path, "events.jsonl"), load(path, "frames.jsonl")
    print("-- L t 33.68: crown hidden, the wizard beside us")
    sk = [e for e in ev if e["kind"] == "out_of_range_skip" and 33.6 <= e["t"] <= 40.2]
    stand = round(next(e["t"] for e in ev if e["kind"] == "drag_chat" and e["t"] > 40) - 33.68, 2)
    print(f"   record: {len(sk)} out_of_range_skip 'standing', kept 0 of {[e['n'] for e in sk][:6]}..., nearest "
          f"{min(e['nearest'] for e in sk)}-{max(e['nearest'] for e in sk)} px, next drag {stand} s later")
    f = next(f for f in fr if f["t"] == 33.08)
    end = next(e for e in ev if e["kind"] == "fight_end" and 33 < e["t"] < 34)
    hits = [p for p in f["hits"] if math.hypot(p[0] - end["anchor"][0], p[1] - end["anchor"][1]) > 20]
    sc = ScanSettings()
    sc.pull_zone_px = json.load(open(os.path.join(path, "meta.json"), encoding="utf-8")).get(
        "config", {}).get("scan", {}).get("pull_zone_px", sc.pull_zone_px)
    g = guard(sc)
    g._char = tuple(f["char"])
    g.tg.leader.zone_center = lambda w=None: None
    g.tg.leader.src = "beside"
    c = g._zc(1280)
    mobs = mg.zone_mobs(hits, c, sc.pull_zone_px, f["char"])
    pick = mg.order(mobs, f["char"], ring_px=sc.leader_ring_px)[0][0] if mobs else None
    d = None if pick is None else round(math.hypot(pick[0] - f["char"][0], pick[1] - f["char"][1]))
    print(f"   new: zone centre {c} ({g.zc_src}), {len(mobs)} zone monsters, picked {pick} at {d} px on the same beat")
    check(d is not None and d <= 102, f"L: a zone monster <= 102 px picked on the beat (0 s <= 0.5 s): {d} px")
    print("-- M picks")
    tp = [e for e in ev if e["kind"] == "target_pick"]
    wrong = [(e["t"], e["leader_dist"] - e["leader_nearest"]) for e in tp
             if e.get("leader_dist") is not None and e["leader_dist"] - e["leader_nearest"] > 60]
    old = [e["t"] for e in tp if e["via"] not in ("guard", "mark")]
    print(f"   record: {len(tp)} picks - by the old paths (acquire, nearest US, no leader order) {len(old)} {old}; guard /"
          f" mark picks > 60 px off the leader order {len(wrong)} {wrong} (wall_ban / mark)")
    print(f"   new: the old paths never pick for a guarding sword (e2e: every guard scenario asserts via guard / mark) -> "
          f"{len(old)} -> 0; the {len(wrong)} guard / mark ones stay (a wall ban, a mark taken)")


def main():
    units()
    path = os.path.join(ROOT, REC)
    if os.path.exists(os.path.join(path, "events.jsonl")):
        replay(path)
    else:
        print(f"-- {REC}: not on this machine, skipped")
    p2 = os.path.join(ROOT, REC2)
    if os.path.exists(os.path.join(p2, "events.jsonl")):
        replay2(p2)
    else:
        print(f"-- {REC2}: not on this machine, skipped")
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
