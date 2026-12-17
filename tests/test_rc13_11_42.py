"""rc13.11.42: the knight itself shut in (a field / a wall) - units + the replay of
records_game/mG1RN30H/rc131140_1215_2155/20261216_013754_hunt_dangchay (json, copied while it ran: 165 approach_stuck
"both", 88 wall, 2 approaches in 563 s).

  python tests/test_rc13_11_42.py

1  TrapWatch: scan.trap_stuck_n stuck fights (approach_stuck / wall) in a row on 2+ different monsters while our ground
   position stayed within TRAP_MOVE_PX = WE are stuck; the same monster 3 times, a walk, a kill = no.
2  the escape plan: the trail walked back in legs (ESC_LEG_PX), out once trap_probe_px x ESC_OUT_SHARE away.
4  the guard spot has a minimap way to the leader (nearer it / turned round it).
5  settings (Hunt tab, VI/EN/KR), summary self_trapped_n / trapped_s, the red line.
Replay: self_trapped within the first 10 s (stuck at t 3.0 / 7.1 / 10.1), the 165-long chain gone.
bosung (records_game/mG1RN30H/rc131141_1216_0001/20261216_020142_hunt, rc13.11.41, 388 s):
T  a zone box skipped as a body without a blue name keeps the zone busy body_hold_sec (the t 191.38 trip does not go);
   a trip turned back for a zone monster within QUICK_BACK_SEC doubles pull_clean_sec (<= 4 s); pull_out details.
R  the detour point leaves a body / box / minimap wall (t 72.7: (530, 311) on the box (524, 343)).
bosung2 (records_game/mG1RN30H/rc131141_1216_0020/20261216_021539_hunt, rc13.11.41, 285 s: 13 redrag no_hit, every one at
6.0-6.2 s with redrag_no_hit_sec 2.0 - swing_unreliable inherited from the hunt before, UNRELIABLE_NO_HIT_MULT 3):
1  no_hit = redrag_no_hit_sec after the order (x1), session.start drops self_active / swing_unreliable;
2  no real hit (trusted swing / EXP tick) after no_hit_redrag_max no_hit orders = the lock is left (outcome no_hit), its spot
   skipped no_hit_ban_sec, the next by the leader order (t 272.76: the "lock" was a party member's body);
3  a drag point on a person moves down its box body_margin_px at a time (combat._off_body).
Replayed on the events (no swing reads in a record = the worst case: only EXP ticks prove a hit)."""
import json
import math
import os
import sys
import types
from collections import Counter

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import melee_guard as mg  # noqa: E402
from lineage_auto.vision.minimap import Minimap  # noqa: E402

REC = "records_game/mG1RN30H/rc131140_1215_2155/20261216_013754_hunt_dangchay"
REC2 = "records_game/mG1RN30H/rc131141_1216_0001/20261216_020142_hunt"
REC3 = "records_game/mG1RN30H/rc131141_1216_0020/20261216_021539_hunt"
FAILS = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def units():
    sc = ScanSettings()
    check((sc.trap_stuck_n, sc.trap_trail_sec, sc.trap_probe_px, sc.trap_escape_max_sec) == (3, 30.0, 80, 30.0),
          "5: defaults 3 / 30 s / 80 px / 30 s")
    sc2 = ScanSettings.from_dict({"trap_stuck_n": 1, "trap_probe_px": 5000})
    check((sc2.trap_stuck_n, sc2.trap_probe_px) == (2, 400), f"5: loader clamps ({sc2.trap_stuck_n}, {sc2.trap_probe_px})")

    w = mg.TrapWatch()
    n = [w.note("approach_stuck", (0, 0), (0, 0), 3) for _ in range(3)]
    check(n == [False, False, False], f"1: the same monster 3 times = that monster, not us ({n})")
    w = mg.TrapWatch()
    n = [w.note(o, s, (0, 0), 3) for o, s in (("approach_stuck", (0, 0)), ("wall", (100, 0)), ("approach_stuck", (0, 5)))]
    check(n == [False, False, True], f"1: 3 in a row on 2 monsters, we did not move = trapped ({n})")
    w = mg.TrapWatch()
    n = [w.note(o, s, p, 3) for o, s, p in (("approach_stuck", (0, 0), (0, 0)), ("approach_stuck", (100, 0), (0, 0)),
                                             ("approach_stuck", (0, 0), (90, 0)))]
    check(n == [False, False, False] and w.n == 1, f"1: we walked 90 px between = a new streak ({n}, n {w.n})")
    w = mg.TrapWatch()
    n = [w.note(o, s, (0, 0), 3) for o, s in (("approach_stuck", (0, 0)), ("approach_stuck", (100, 0)),
                                             ("chat_kill", (50, 0)), ("approach_stuck", (0, 0)))]
    check(n == [False] * 4 and w.n == 1, f"1: a kill resets ({n})")
    w = mg.TrapWatch()
    n = [w.note(o, s, (0, 0), 3) for o, s in (("approach_stuck", (0, 0)), ("gone", None), ("wall", (100, 0)),
                                             ("approach_stuck", (200, 0)))]
    check(n == [False, False, False, True], f"1: other endings neither count nor reset ({n})")

    # 2: the trail back
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={}, recorder=None)
    g.trail = [(t, (300.0 - 15 * t, 0.0)) for t in range(12)]  # walked W from x 300 to 135
    back = g._trail_back((135.0, 0.0), 1.0)
    legs = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip([(135.0, 0.0)] + back, back)]
    check(back and all(x >= mg.ESC_LEG_PX for x in legs[:-1]) and back[-1] == (300.0, 0.0),
          f"2: back along the trail in legs >= {mg.ESC_LEG_PX} px to its oldest point ({back})")
    g.trail = [(0, (135.0, 0.0))]
    check(g._trail_back((135.0, 0.0), 1.0) == [], "2: no trail = no legs (8 directions)")

    # 4: the guard spot's minimap way to the leader: a fence (minimap x 22-23, no gap) between the leader's feet (x 10)
    # and the spot 140 px E of them (x 24) -> nearer the leader (x 19, share 0.66) is on the leader's side
    walk = np.ones((60, 100), bool)
    walk[:, 22:24] = False
    mm = Minimap(walk, np.zeros((60, 100), np.uint8), 1280)
    char = (640.0, 380.0)  # the minimap centre (50, 30) = us
    lead_feet = (char[0] - 400.0, char[1])
    sc.leader_stop_px = 140
    g.tg = types.SimpleNamespace(minimap=mm)
    ev = []
    g._event = lambda kind, **d: ev.append((kind, d))
    rect = types.SimpleNamespace(w=1280, h=960)
    u, f = g._reachable((1.0, 0.0), lead_feet, rect, char)
    p = (lead_feet[0] + u[0] * 140 * f, lead_feet[1] + u[1] * 140 * f)
    check(mm.to_mm(char, p)[0] < 22 and ev and ev[0][0] == "guard_spot_moved",
          f"4: spot moved to the leader's side of the fence (mm {mm.to_mm(char, p)}, share {f}, {ev})")
    walk2 = np.ones((60, 100), bool)
    g.tg = types.SimpleNamespace(minimap=Minimap(walk2, np.zeros((60, 100), np.uint8), 1280))
    ev.clear()
    check(g._reachable((1.0, 0.0), lead_feet, rect, char) == ((1.0, 0.0), 1.0) and not ev, "4: open ground = as is")
    g.tg = types.SimpleNamespace()
    check(g._reachable((0.0, 1.0), lead_feet, rect, char) == ((0.0, 1.0), 1.0), "4: no minimap = as is")

    # 5: i18n in the 3 languages, the summary keys, the Hunt tab rows
    from lineage_auto.ui import i18n
    tables = [v for v in vars(i18n).values() if isinstance(v, dict) and "ko" in v and "vi" in v][0]
    keys = ("scan_trap_stuck_n", "scan_trap_trail", "scan_trap_probe", "scan_trap_escape_max", "warn_self_trapped")
    check(all(k in tables[lang] and k + "_tip" in tables[lang] or k == "warn_self_trapped" and k in tables[lang]
              for k in keys for lang in ("ko", "en", "vi")), "5: VI / EN / KR strings + tooltips")
    from lineage_auto.ui.panels import scan_panel
    rows = {r[0] for r in scan_panel.FIELDS}
    check({"trap_stuck_n", "trap_trail_sec", "trap_probe_px", "trap_escape_max_sec"} <= rows, "5: Hunt tab rows")
    src = open(os.path.join(ROOT, "lineage_auto", "runtime", "recorder.py"), encoding="utf-8").read()
    check('"self_trapped_n"' in src and '"trapped_s"' in src, "5: summary self_trapped_n / trapped_s")


def replay(path):
    ev = [json.loads(x) for x in open(os.path.join(path, "events.jsonl"), encoding="utf-8") if x.strip()]
    need = ScanSettings().trap_stuck_n
    w = mg.TrapWatch()
    pos = (0.0, 0.0)  # every stuck fight is "both": neither the drag nor the clicks moved us; an approach = we walked
    first, stuck_rec = None, Counter()
    for e in ev:
        if e["kind"] == "approach":
            pos = (pos[0] + 1000.0, pos[1])
        if e["kind"] != "fight_end":
            continue
        stuck_rec["all"] += e["outcome"] in mg.TRAP_OUTCOMES
        if first is None and w.note(e["outcome"], tuple(e.get("anchor") or (0, 0)), pos, need):
            first = e["t"]
    stop = first + ScanSettings().trap_escape_max_sec if first is not None else None
    after = sum(1 for e in ev if e["kind"] == "fight_end" and e["outcome"] in mg.TRAP_OUTCOMES and first is not None
                and e["t"] > first)
    print(f"-- record: {stuck_rec['all']} stuck fights (approach_stuck / wall) in "
          f"{max(e['t'] for e in ev):.0f} s, {after} of them after t {first}")
    print(f"   new: self_trapped at t {first}; no monster picked while escaping; the record shows the knight could "
          f"not move (walk_no_move on every try) -> trap_stop at t ~{stop} (red line, beep) instead of {after} more")
    check(first is not None and first <= 10.0, f"replay: self_trapped within 10 s (t {first})")
    check(after > 100, f"replay: the {after}-long chain after it is gone (0 stuck fights while escaping, stop at {stop})")


def units_bosung():
    sc = ScanSettings()
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    ev = []
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={}, recorder=None)
    g._event = lambda kind, **d: ev.append((kind, d))
    g.clean_need = None
    seq = []
    for _ in range(3):
        g._raise_clean(0.4)
        seq.append(g._clean_need())
    check(seq == [2.0, 4.0, 4.0] and [k for k, _ in ev] == ["pull_clean_raise"] * 2,
          f"T: quick turn-backs raise pull_clean_sec 1 -> 2 -> 4, no more ({seq})")
    # the hover: the attack cursor on a body, a monster name not proven, no blue name -> "body"; a blue name -> a person
    g.scan_ = sc
    cur = types.SimpleNamespace(is_attack=lambda c: c == "attack", is_corpse=lambda c: False)
    g.ctx.cursors, g.ctx.running = cur, True
    # rc13.11.45 B / C: a person read (blue name or not) = a bad spot "person" (body_hold_sec / pet_skip_sec are gone)
    for blue, want in ((False, "person"), (True, "person")):
        tg = types.SimpleNamespace(last_cursor="attack", _detect=lambda *a, **k: (None, [], None, None, 0))

        def probe(pts, rect, spots=True, tg=tg, blue=blue):
            tg.last_reject = ("player_member", blue)
            return None
        tg.probe = probe
        g.tg = tg
        out = g._hover((600, 300), types.SimpleNamespace(w=1280, h=960), (640, 380), 1.0)
        check(out[2] == want and out[1] == 1, f"T (rc13.11.45): hover on a body, blue name {blue} -> {out[2]} after {out[1]}")


def replay_bosung(path):
    from lineage_auto.features import combat as cb
    from lineage_auto.features.targeting import PLAYER_HEAD_PX, PLAYER_PX, seg_dist
    ev = [json.loads(x) for x in open(os.path.join(path, "events.jsonl"), encoding="utf-8") if x.strip()]
    fr = [json.loads(x) for x in open(os.path.join(path, "frames.jsonl"), encoding="utf-8") if x.strip()]
    print("-- bosung T retired in rc13.11.45 C: a skipped spot (a body) no longer keeps the zone busy (body_hold_sec)")
    print("-- bosung R: the detour points")
    tgt = types.SimpleNamespace(minimap=None, char=None, _team=[])
    cbt = cb.CombatFeature.__new__(cb.CombatFeature)
    cbt.targeting = tgt
    rows = []
    for e in (x for x in ev if x["kind"] == "detour"):
        f = min(fr, key=lambda x: abs(x["t"] - e["t"]))
        crown = (f.get("zone") or {}).get("crown")
        tgt.last_monsters = [tuple(h) for h in f.get("hits") or ()]
        tgt.on_player = (lambda q, c=crown: "leader" if c and seg_dist(q, c, (c[0], c[1] + PLAYER_HEAD_PX)) <= PLAYER_PX
                         else None)
        free = cbt._ground_free(tuple(e["point"]), (-999, -999), 1.0)
        rows.append((e["t"], e["moved"], free))
        print(f"   t {e['t']}: point {e['point']} moved {e['moved']} px -> free ground now: {free}")
    check(any(t == 72.72 and not free for t, _m, free in rows), f"R: t 72.72's point (on a box) is moved now ({rows})")


def units_bosung2():
    from lineage_auto.runtime import session as ss
    print("-- bosung2 1-3 retired in rc13.11.45 D: no_hit_redrag_max / no_hit_ban_sec / body_margin_px / redrag_why / "
          "_off_body are gone (the order again = no progress 2 s, no damage melee_max_sec = a bad spot)")
    src = open(ss.__file__, encoding="utf-8").read()
    check('"self_active", "swing_unreliable"' in src, "bosung2: session.start drops the swing reader and its flag")
    from lineage_auto.ui import i18n
    from lineage_auto.ui.panels import scan_panel
    keys = {f[0] for f in scan_panel.FIELDS}
    check({"no_hit_redrag_max", "no_hit_ban_sec", "body_margin_px"} <= keys, "bosung2: Hunt tab rows")
    for lang in ("ko", "en", "vi"):
        d = i18n.I18N[lang]
        for k in ("scan_no_hit_max", "scan_no_hit_ban", "scan_body_margin"):
            check(k in d and k + "_tip" in d, f"bosung2: i18n {lang} {k}")


def replay_bosung2(path):
    fr = [json.loads(x) for x in open(os.path.join(path, "frames.jsonl"), encoding="utf-8") if x.strip()]
    sc = ScanSettings()
    print("-- bosung2 replay 021539 (rc13.11.45: the lock is left at melee_max_sec without damage, tests/rc13_11_45_replay)")
    import rc13_11_45_replay as R
    m = R.metrics(path)
    last = [(t0, d) for t0, d in m["fights"].items() if 272.0 <= t0 <= 273.0]
    check(len(last) == 1 and last[0][1]["end_after"] <= m["melee_max"] + 0.5,
          f"2: the 272.76 fight (a member's body) left within melee_max + 0.5 s ({last})")
    if last:
        t = last[0][0] + last[0][1]["end_after"]
        f = max((x for x in fr if x["t"] <= t and x.get("hits")), key=lambda x: x["t"])
        z = f.get("zone") or {}
        crown, char, lock = z.get("crown"), tuple(f.get("char") or (640, 380)), z.get("lock")
        feet = (crown[0], crown[1] + sc.leader_feet_dy)
        skip = lambda p: math.hypot(p[0] - lock[0], p[1] - lock[1]) <= mg.SKIP_PX  # noqa: E731  (the banned spot)
        mobs = mg.zone_mobs([tuple(h) for h in f["hits"]], feet, sc.pull_zone_px, char, skip=skip)
        nxt = mg.order(mobs, char)
        pick = nxt[0][0] if nxt else None
        print(f"   t {t}: {f['file']} lock {lock} left, next by the leader order {pick} (zone {[m[0] for m in nxt]})")
        check(pick is not None and math.hypot(pick[0] - lock[0], pick[1] - lock[1]) > mg.SKIP_PX,
              f"2: the next pick is another zone monster ({pick})")
        # rc13.11.45: the lock is left 9.2 s in (melee_max), not at the old 3rd no_hit; that later picture has the zone
        # monster nearest the leader elsewhere and no leader ring orders by us - "the spear orc by the tree" is retired


def main():
    units()
    units_bosung()
    units_bosung2()
    p3 = os.path.join(ROOT, REC3)
    if os.path.exists(os.path.join(p3, "events.jsonl")):
        replay_bosung2(p3)
    else:
        print(f"-- {REC3}: not on this machine, skipped")
    p2 = os.path.join(ROOT, REC2)
    if os.path.exists(os.path.join(p2, "events.jsonl")):
        replay_bosung(p2)
    else:
        print(f"-- {REC2}: not on this machine, skipped")
    p = os.path.join(ROOT, REC)
    if os.path.exists(os.path.join(p, "events.jsonl")):
        replay(p)
    else:
        print(f"-- {REC}: not on this machine, skipped")
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
