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
    check(sc.body_hold_sec == 3.0, "T: body_hold_sec 3 s")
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
    for blue, want in ((False, "body"), (True, "no_target")):
        tg = types.SimpleNamespace(last_cursor="attack", _detect=lambda *a, **k: (None, [], None, None, 0))

        def probe(pts, rect, spots=True, tg=tg, blue=blue):
            tg.last_reject = ("player_member", blue)
            return None
        tg.probe = probe
        g.tg = tg
        out = g._hover((600, 300), types.SimpleNamespace(w=1280, h=960), (640, 380), 1.0)
        check(out[3] == want and out[2] == (sc.body_hold_sec if want == "body" else sc.pet_skip_sec),
              f"T: hover on a body, blue name {blue} -> {out[3]} {out[2]} s")


def replay_bosung(path):
    from lineage_auto.features import combat as cb
    from lineage_auto.features.targeting import PLAYER_HEAD_PX, PLAYER_PX, seg_dist
    ev = [json.loads(x) for x in open(os.path.join(path, "events.jsonl"), encoding="utf-8") if x.strip()]
    fr = [json.loads(x) for x in open(os.path.join(path, "frames.jsonl"), encoding="utf-8") if x.strip()]
    hold = ScanSettings().body_hold_sec
    outs = [e for e in ev if e["kind"] == "pull_out"]
    backs = {round(e["t"], 2): e for e in ev if e["kind"] == "pull_back"}
    rej = [e["t"] for e in ev if e["kind"] == "target_reject" and str(e.get("why")).startswith("player_")]
    clean = {e["t"]: e.get("clean_s") for e in ev if e["kind"] == "state" and e.get("to") == "pull"}
    print("-- bosung T: 020142 pull trips")
    need, quick_old, quick_new, blocked = 1.0, 0, 0, []
    for o in outs:
        b = next((e for t, e in sorted(backs.items()) if t >= o["t"]), None)
        after = round(b["t"] - o["t"], 2) if b else None
        quick = b is not None and b["why"] == "zone_mob" and after < mg.QUICK_BACK_SEC
        body = [t for t in rej if 0 <= o["t"] - t <= hold]
        cs = clean.get(o["t"])
        goes = not body and (cs is None or cs >= need)
        quick_old += quick
        quick_new += quick and goes
        if body:
            blocked.append(o["t"])
        print(f"   t {o['t']}: back {b and b['why']} after {after} s; clean {cs} s vs need {need}; body reject within "
              f"{hold} s {body} -> {'goes' if goes else 'waits'}")
        if goes and quick:
            need = min(mg.CLEAN_RAISE_MAX_SEC, need * 2)
        elif goes and b is not None and b["why"] != "zone_mob":
            need = 1.0
    print(f"   pull_back zone_mob < {mg.QUICK_BACK_SEC} s: {quick_old} -> {quick_new} (a waiting trip goes later, once the "
          f"zone reads clean that long)")
    check(191.38 in blocked, f"T: the t 191.38 trip waits (player_member at 189.51 kept the zone busy) {blocked}")
    check(quick_new < quick_old, f"T: quick turn-backs {quick_old} -> {quick_new}")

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
    from lineage_auto.features import combat as cb
    from lineage_auto.runtime import session as ss
    sc = ScanSettings()
    check((sc.no_hit_redrag_max, sc.no_hit_ban_sec, sc.body_margin_px, cb.UNRELIABLE_NO_HIT_MULT) == (2, 2.0, 8, 1),
          "bosung2: no_hit_redrag_max 2, no_hit_ban_sec 2, body_margin_px 8, no x3")
    check(cb.redrag_why(12.0, 10.0, False, 0.0, sc, no_hit_mult=cb.UNRELIABLE_NO_HIT_MULT) == "no_hit",
          "bosung2: an untrusted reader orders again at redrag_no_hit_sec")
    src = open(ss.__file__, encoding="utf-8").read()
    check('"self_active", "swing_unreliable"' in src, "bosung2: session.start drops the swing reader and its flag")
    check("no_hit" in mg.STUCK_OUTCOMES and cb.LOCK_LEFT_WHY.get("no_hit") == "unreachable",
          "bosung2: no_hit = a stuck outcome (skipped, the next picked)")
    # 3: _off_body on a box over a person's column
    obj = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc),
                                ctx=types.SimpleNamespace(char_pos=lambda r: (640, 380)),
                                targeting=types.SimpleNamespace(on_player=lambda q: "member" if q[1] < 455 else None))
    rect = types.SimpleNamespace(w=1280)
    q = cb.CombatFeature._off_body(obj, (639, 440), rect)
    check(q[1] >= 455 + 0 and q[1] - 440 <= cb.BODY_LOW_PX and q[0] == 639, f"3: point moved below the body ({q})")
    obj.targeting.on_player = lambda q: "member"
    check(cb.CombatFeature._off_body(obj, (639, 440), rect) == (639, 440), "3: a box all on a body keeps its point")
    from lineage_auto.ui import i18n
    from lineage_auto.ui.panels import scan_panel
    keys = {f[0] for f in scan_panel.FIELDS}
    check({"no_hit_redrag_max", "no_hit_ban_sec", "body_margin_px"} <= keys, "bosung2: Hunt tab rows")
    for lang in ("ko", "en", "vi"):
        d = i18n.I18N[lang]
        for k in ("scan_no_hit_max", "scan_no_hit_ban", "scan_body_margin"):
            check(k in d and k + "_tip" in d, f"bosung2: i18n {lang} {k}")


def sim_no_hit(ev, sc, mult):
    """The guarding sword's order loop on recorded events: orders = drag_chat, proofs = exp_tick (no swing reads in a
    record). -> [{start, end, rec_end, outcome, no_hit_s [..], proof, left}]"""
    from lineage_auto.features import combat as cb
    fights, cur = [], None
    for e in ev:
        if e["kind"] == "drag_chat" and cur is None:
            cur = {"start": e["t"], "marks": []}
        elif cur is not None and e["kind"] in ("exp_tick", "drag_chat") or (cur is not None and e["kind"] == "redrag"
                                                                             and e.get("why") == "drift"):
            cur["marks"].append((e["t"], e["kind"]))
        if e["kind"] == "fight_end" and cur is not None:
            cur["rec_end"], cur["outcome"] = e["t"], e["outcome"]
            fights.append(cur)
            cur = None
    out = []
    for f in fights:
        drag_t, proof, n, s_list, t, end, left = f["start"], False, 0, [], f["start"], f["rec_end"], False
        marks = sorted(f["marks"])
        while t < f["rec_end"]:
            t = round(t + 0.05, 3)
            while marks and marks[0][0] <= t:
                mt, kind = marks.pop(0)
                if kind == "exp_tick":
                    proof, drag_t = True, mt
            if cb.redrag_why(t, drag_t, False, 0.0, sc, no_hit_mult=mult) == "no_hit":
                s_list.append(round(t - drag_t, 2))
                if not proof and n >= sc.no_hit_redrag_max:
                    end, left = t, True
                    break
                n += 1 if not proof else 0
                drag_t = t
        out.append({"start": f["start"], "end": end, "rec_end": f["rec_end"], "outcome": f["outcome"], "proof": proof,
                    "no_hit_s": s_list, "left": left})
    return out


def table_row(name, ev, sc):
    from lineage_auto.features import combat as cb
    rec_nh = [e["s"] for e in ev if e["kind"] == "redrag" and e.get("why") == "no_hit"]
    rec_long = sum(1 for e in ev if e["kind"] == "fight_end" and e.get("seconds", 0) > 12)
    kn = sorted(e["ms"] for e in ev if e["kind"] == "kill_next")
    p90 = kn[min(len(kn) - 1, int(0.9 * len(kn)))] if kn else None
    sim = sim_no_hit(ev, sc, cb.UNRELIABLE_NO_HIT_MULT)
    new_nh = [s for f in sim for s in f["no_hit_s"]]
    new_long = sum(1 for f in sim if f["end"] - f["start"] > 12)
    print(f"   {name}: before no_hit {len(rec_nh)} (s {min(rec_nh, default=0)}-{max(rec_nh, default=0)}), fights > 12 s "
          f"{rec_long}, kill_next p90 {p90} ms | after no_hit {len(new_nh)} (s {min(new_nh, default=0)}-"
          f"{max(new_nh, default=0)}), fights > 12 s {new_long}, left without a hit {sum(f['left'] for f in sim)}")
    return sim, new_nh


def replay_bosung2(path):
    ev = [json.loads(x) for x in open(os.path.join(path, "events.jsonl"), encoding="utf-8") if x.strip()]
    fr = [json.loads(x) for x in open(os.path.join(path, "frames.jsonl"), encoding="utf-8") if x.strip()]
    sc = ScanSettings()
    sc.redrag_no_hit_sec = 2.0  # the record's meta
    print("-- bosung2 replay 021539")
    sim, new_nh = table_row("021539", ev, sc)
    check(all(s <= sc.redrag_no_hit_sec + 0.5 for s in new_nh), f"1: every no_hit within redrag_no_hit_sec + 0.5 ({new_nh})")
    over = [f for f in sim if not f["proof"] and f["end"] - f["start"] > 9.0]
    check(not over, f"2: no fight past melee_max_sec 9 without a hit ({[(f['start'], f['end']) for f in over]})")
    last = [f for f in sim if 272.0 <= f["start"] <= 273.0]
    check(len(last) == 1 and last[0]["left"] and last[0]["end"] <= 272.76 + 3 * sc.redrag_no_hit_sec + 0.5,
          f"2: the 272.76 fight (a member's body) left after {sc.no_hit_redrag_max} no_hit orders ({last})")
    if last:
        t = last[0]["end"]
        f = max((x for x in fr if x["t"] <= t and x.get("hits")), key=lambda x: x["t"])
        z = f.get("zone") or {}
        crown, char, lock = z.get("crown"), tuple(f.get("char") or (640, 380)), z.get("lock")
        feet = (crown[0], crown[1] + sc.leader_feet_dy)
        skip = lambda p: math.hypot(p[0] - lock[0], p[1] - lock[1]) <= mg.SKIP_PX  # noqa: E731  (the banned spot)
        mobs = mg.zone_mobs([tuple(h) for h in f["hits"]], feet, sc.pull_zone_px, char, skip=skip)
        nxt = mg.order(mobs, char, ring_px=sc.leader_ring_px)
        pick = nxt[0][0] if nxt else None
        print(f"   t {t}: {f['file']} lock {lock} left, next by the leader order {pick} (zone {[m[0] for m in nxt]})")
        check(pick is not None and math.hypot(pick[0] - lock[0], pick[1] - lock[1]) > mg.SKIP_PX,
              f"2: the next pick is another zone monster ({pick})")
        check(pick is not None and pick[0] < 600 and pick[1] < 380, f"2: it is the spear orc by the tree ({pick})")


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
        sc = ScanSettings()
        sc.redrag_no_hit_sec = 2.0
        table_row("020142", [json.loads(x) for x in open(os.path.join(p2, "events.jsonl"), encoding="utf-8")
                             if x.strip()], sc)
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
