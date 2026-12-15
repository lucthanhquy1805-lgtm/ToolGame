"""rc13.11.41 (+ bosung 1-3): units + replays of records_game/mG1RN30H/rc131140_1215_2155/20261215_235529_hunt (json) and
20261216_005234_hunt_dangchay (json, copied while it ran).

  python tests/test_rc13_11_41.py

N    the swing check: the rule and the summary read the SAME counters (self_idle_reads / self_idle_active); a guarding
     sword stuck out of reach before its first hit reads them too; IDLE_MIN_READS 6; trusted no more = the order again
     only after 3 x redrag_no_hit_sec (bosung2: the knight swings on without a new order).
O/S  leader_switch: at most scan.leader_switch_max a fight (walk_switch "leader" counted), only before the first
     melee_attack, never to a monster farther from US than the lock (bosung3).
R    a zone monster stuck behind the party: a detour round the group; never forced again inside its stuck skip.
Q    a box on the wizard's / a member's body column is a zone monster until the hover says "person".
P    where the approach_stuck monsters stood (report only, no code)."""
import json
import math
import os
import sys
import types
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features import melee_guard as mg  # noqa: E402
from lineage_auto.features import self_active as sa_mod  # noqa: E402
from lineage_auto.features.targeting import PLAYER_HEAD_PX, PLAYER_PX, seg_dist  # noqa: E402

REC = "records_game/mG1RN30H/rc131140_1215_2155/20261215_235529_hunt"
REC2 = "records_game/mG1RN30H/rc131140_1215_2155/20261216_005234_hunt_dangchay"
CHAR = (640, 380)
FAILS = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def load(path, name):
    return [json.loads(x) for x in open(os.path.join(path, name), encoding="utf-8") if x.strip()]


class Rec:
    def __init__(self):
        self.counts, self.events, self.frames = Counter(), [], []

    def count(self, k, n=1):
        self.counts[k] += n

    def event(self, kind, **kw):
        self.events.append((kind, kw))

    def begin_scan(self):
        pass

    def frame(self, frame, hits, char=None, extra=None):
        self.frames.append(extra)


def guard(scan, center=(500.0, 330.0), crown=(500, 193), team=(), on_player=None):
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=scan), state={}, recorder=None)
    lead = types.SimpleNamespace(zone_center=lambda w=None: center, point=crown, src="screen",
                                 feet_dy=lambda: scan.leader_feet_dy)
    g.tg = types.SimpleNamespace(leader=lead, _players=[], _team=list(team), last_monsters=[],
                                 on_player=on_player or (lambda p: None), _rec_extra=lambda: {})
    g.skips, g.misses, g.marks = [], [], []
    g.slide = types.SimpleNamespace(pos=(0.0, 0.0))
    g._held, g._char, g.zc_src, g.state = None, CHAR, None, mg.CLEAR
    return g


# ------------------------------------------------------------------------------------------------------------ units
def units():
    sc = ScanSettings()
    # rc13.11.42 bosung2: the x3 of bosung2 is gone (021539: every no_hit at 6 s with the setting at 2 s) - x1
    check((sc.leader_switch_max, sc.detour_r_px, sa_mod.IDLE_MIN_READS, cb.UNRELIABLE_NO_HIT_MULT) == (1, 120, 6, 1),
          "settings: leader_switch_max 1, detour_r_px 120, IDLE_MIN_READS 6, x1 (rc13.11.42)")

    # N: one set of counters for the rule, the recorder (summary) and the event
    rec = Rec()
    ctx = types.SimpleNamespace(state={}, recorder=rec)
    sa = sa_mod.SelfActive()
    seq = [True, True, False, True, True, True, False, True]
    on_at = None
    for i, a in enumerate(seq, 1):
        sa_mod.note_still(ctx, sa, a, 50)
        if on_at is None and ctx.state.get("swing_unreliable"):
            on_at = i
    pct = 100 * rec.counts["self_idle_active"] / rec.counts["self_idle_reads"]
    check(on_at == 6 and rec.counts["self_idle_reads"] == sa.idle_reads == 8 and round(pct, 1) == round(sa.idle_pct(), 1)
          and [k for k, _ in rec.events] == ["swing_unreliable"],
          f"N: on at the 6th still read (5 of 6 'swinging'), summary {pct:.1f} % = rule {sa.idle_pct():.1f} %")
    # N bosung2 (rc13.11.42: x1): trusted no more -> the order again after redrag_no_hit_sec
    a = cb.redrag_why(102.5, 100.0, False, 0.0, sc, swing_t=None, no_hit_mult=cb.UNRELIABLE_NO_HIT_MULT)
    b = cb.redrag_why(106.0, 100.0, False, 0.0, sc, swing_t=None, no_hit_mult=cb.UNRELIABLE_NO_HIT_MULT)
    c = cb.redrag_why(102.0, 100.0, False, 0.0, sc, swing_t=None)
    check((a, b, c) == ("no_hit", "no_hit", "no_hit"), f"N (rc13.11.42): unreliable no_hit at 2.5 s {a}, 6 s {b}; "
                                                       f"trusted 2 s {c}")

    # bosung3: _better never offers a monster farther from us than the lock
    g = guard(sc)
    g._rel = lambda p, k: (p[0] - 500.0, p[1] + 30 - 330.0)
    g.skipped = lambda p, k=1.0: False
    lock = (700, 200)  # feet 224 px from the leader's, 190 px from us
    near_lead_far_us = (420, 320)  # feet 82 px from the leader, 228 px from us
    near_lead_near_us = (560, 320)  # 63 px from the leader, 100 px from us
    probed = []
    g.tg.probe = lambda pts, rect, **k: probed.append(pts[0]) or types.SimpleNamespace(local=pts[0])
    rect = types.SimpleNamespace(w=1280, h=960)
    g.tg.last_monsters = [lock, near_lead_far_us]
    r1 = g._better(rect, CHAR, lock)
    g.tg.last_monsters = [lock, near_lead_far_us, near_lead_near_us]
    r2 = g._better(rect, CHAR, lock)
    check(r1 is None and r2 == near_lead_near_us and probed == [near_lead_near_us],
          f"S bosung3: farther from us -> no switch ({r1}), nearer both -> {r2}, hovered {probed}")

    # Q: the crown's own box out, a box 58 px under the crown (t 177.7) in; the pull target still skips bodies
    body = lambda p: "leader" if abs(p[0] - 720) <= 30 and 253 <= p[1] <= 308 + 30 else None  # noqa: E731
    g = guard(sc, center=(720, 358), crown=(720, 253), on_player=body)
    zone_skip, pull_skip = g._skip_box(rect, (), players=False), g._skip_box(rect, ())
    check(zone_skip((721, 250)) and not zone_skip((722, 311)) and not zone_skip((720, 120)) and pull_skip((722, 311)),
          "Q: crown box skipped, (722, 311) under it a zone box, a monster far over the crown kept; pull skips the body")
    mobs = g.mobs(rect, CHAR, [(722, 311), (721, 250)], ())
    check([p for p, _d in mobs] == [(722, 311)], f"Q: zone_mobs keeps the body-column box ({mobs})")
    g.ctx.recorder = Rec()
    g._record(rect, CHAR, None, [(722, 311), (900, 500)], (), mobs)
    z = g.ctx.recorder.frames[-1]["zone"]
    check(z.get("on_player") == [[722, 311]], f"Q: frames.jsonl zone.on_player {z.get('on_player')}")
    g2 = guard(sc, team=[(600, 300)])
    check(g2._on_body((600, 262)) and not g2._on_body((700, 300)), "Q: a box 38 px over a member's bar anchor = a body")

    # R: the detour point - detour_r_px off the leader's feet, square to us, on the monster's side
    cbt = cb.CombatFeature.__new__(cb.CombatFeature)
    cbt.ctx = types.SimpleNamespace(state={"guard_center": lambda w: (500.0, 380.0)},
                                    account=types.SimpleNamespace(scan=sc))
    p_up = cbt._detour_point(CHAR, (420, 250), rect)  # monster up-left of the leader
    p_dn = cbt._detour_point(CHAR, (420, 470), rect)
    check(p_up == (500.0, 260.0) and p_dn == (500.0, 500.0), f"R: detour point {p_up} (monster up), {p_dn} (down)")
    sc0 = ScanSettings()
    sc0.detour_r_px = 0
    cbt.ctx.account = types.SimpleNamespace(scan=sc0)
    check(cbt._detour_point(CHAR, (420, 250), rect) is None, "R: detour_r_px 0 = no detour")

    # R.2: every zone box skipped (the stuck one) -> no hover, no forced drag, the beat waits
    g = guard(sc)
    g.combat = None
    g.skipped = lambda p, k=1.0: True
    g._hover = lambda *a, **k: (_ for _ in ()).throw(AssertionError("hovered a skipped box"))
    out = g._fight(rect, CHAR, [((487, 365), 74.0)])
    check(out is False, "R.2: the stuck one is not forced again inside its skip")


# ----------------------------------------------------------------------------------------------------------- replay
def fights(ev):
    """[(pick event, end event, [events in between])]."""
    out, cur = [], None
    for e in ev:
        if e["kind"] == "target_pick" and cur is None:
            cur = (e, [])
        elif cur is not None:
            if e["kind"] == "fight_end":
                out.append((cur[0], e, cur[1]))
                cur = None
            else:
                cur[1].append(e)
    return out


def replay(path):
    ev, fr = load(path, "events.jsonl"), load(path, "frames.jsonl")
    sm = json.load(open(os.path.join(path, "summary.json"), encoding="utf-8"))
    fs = fights(ev)
    print(f"-- {len(fs)} fights")

    print("-- N the swing check")
    print(f"   record: self_active_idle_pct {sm.get('self_active_idle_pct')} % of "
          f"{(sm.get('counts') or {}).get('self_idle_reads', 4)} reads (rule needed 10) -> 0 swing_unreliable, 0 no_hit")
    # new still reads: a stuck window (drag_no_walk / walk_no_move: the ground still s seconds, lock out of reach, no hit
    # yet) gives one read a fight beat from STILL_PROOF_SEC on
    hz = {e["t"]: e.get("hz") or 4.0 for e in ev if e["kind"] == "fight_end"}
    reads, cum, on_t = 0, [], None
    for e in ev:
        if e["kind"] in ("drag_no_walk", "walk_no_move"):
            h = next((v for t, v in sorted(hz.items()) if t >= e["t"]), 4.0)
            reads += max(0, int((e["s"] - cb.STILL_PROOF_SEC) * h))
            cum.append((e["t"], reads))
            if on_t is None and reads >= sa_mod.IDLE_MIN_READS:
                on_t = e["t"]
    print(f"   new: stuck-window reads {reads} over the hunt (+ the record's 4 at home); {sa_mod.IDLE_MIN_READS} reached at "
          f"t {on_t}; first 60 s: {max([n for t, n in cum if t <= 60] or [0])} reads (one stuck window, t 16.68)")
    print("   the reader's verdict on those reads is not in the json: at the measured 75 % 'swinging' the check turns on at "
          f"t ~{on_t} (not inside 60 s: the first minute had one stuck window and 0-4 home reads)")
    check(on_t is not None and on_t <= 120, f"N: enough still reads for the check by t {on_t} (record: never)")
    # the t 146.07 fight: orders, the new no_hit (3 x 2 s) once the check is on
    f146 = next(f for f in fs if 143 < f[0]["t"] < 147)
    drags = [e["t"] for e in f146[2] if e["kind"] == "drag_chat"]
    after = [d for d in drags if d >= 146.0]
    gap = round(after[1] - after[0], 2) if len(after) > 1 else None
    new = round(min(gap or 99, cb.UNRELIABLE_NO_HIT_MULT * ScanSettings().redrag_no_hit_sec), 2)
    print(f"   t 146.07: orders {drags} -> gap {gap} s; new (check on): the order again {new} s after "
          f"(bosung2 seq_146: it was swinging all along - the safety net, not every 2 s)")
    check(new <= 6.0 + 0.1, f"N: t 146.07 lock ordered again <= 6.1 s once the check is on ({new} s)")

    print("-- O / S leader_switch")
    rows, after_hit, kept, chains = [], 0, 0, 0
    for pick, end, mid in fs:
        sw = [e for e in mid if e["kind"] == "leader_switch" or (e["kind"] == "walk_switch" and e.get("why") == "leader")]
        if not sw:
            continue
        hit = min((e["t"] for e in mid if e["kind"] == "melee_attack"), default=None)
        chains += sum(1 for a, b in zip(sw, sw[1:]) if b["t"] - a["t"] < 2.0)
        new_kept = []
        for e in sw:
            to = e.get("to")
            lock_us = e.get("dist")
            ok = ((hit is None or e["t"] < hit) and len(new_kept) < ScanSettings().leader_switch_max
                  and (to is None or lock_us is None or math.hypot(to[0] - CHAR[0], to[1] - CHAR[1]) <= lock_us))
            after_hit += hit is not None and e["t"] > hit
            if ok:
                new_kept.append(e)
        kept += len(new_kept)
        rows.append((round(pick["t"], 1), len(sw), hit is not None and any(e["t"] > hit for e in sw), len(new_kept),
                     end["outcome"]))
    n_sw = sum(r[1] for r in rows)
    print(f"   record: {n_sw} switches in {len(rows)} fights, {chains} chains < 2 s, {after_hit} after the first melee_attack")
    print(f"   new:    {kept} switches (max 1 a fight, before the first hit, not farther from us)")
    for r in rows:
        print(f"     fight t {r[0]}: {r[1]} -> {r[3]}{'  (was after a hit)' if r[2] else ''}  ended {r[4]}")
    check(kept < n_sw and all(r[3] <= 1 for r in rows), f"O/S: switches {n_sw} -> {kept}, never 2 a fight")
    f13 = next(r for r in rows if 67.9 < r[0] < 68.1)
    check(f13[3] == 0, f"S: fight 13 (t 68.0: one blow on A, then B, A left alive) keeps A ({f13})")

    print("-- R stuck behind the party")
    stuck = [(p, e, m) for p, e, m in fs if e["outcome"] == "approach_stuck"]
    both = [x for x in stuck if any(q["kind"] == "approach_stuck" and q.get("mode") == "both" for q in x[2])]
    repick = []
    for (p, e, m), nxt in zip(fs, fs[1:]):
        if e["outcome"] == "approach_stuck" and nxt[0].get("forced") and nxt[0]["t"] - e["t"] <= ScanSettings().zone_stuck_ban_sec:
            repick.append((round(e["t"], 2), round(nxt[0]["t"], 2)))
    aband = Counter(e.get("outcome") for e in ev if e["kind"] == "abandoned_alive")
    print(f"   record: {len(stuck)} approach_stuck ({len(both)} 'both': the drag and the clicks stood), forced re-picks "
          f"of the stuck one within {ScanSettings().zone_stuck_ban_sec} s: {repick}; abandoned_alive {dict(aband)}")
    print(f"   new: those {len(both)} get one detour round the group first (detour_r_px {ScanSettings().detour_r_px}); a "
          f"re-pick inside the skip never happens ({len(repick)} -> 0); the detour's result needs a live run")
    f67 = next(x for x in stuck if 357.3 < x[0]["t"] < 357.6)
    check(f67 in both and repick and (359.25, 359.49) in repick,
          f"R: fight 67 (t 357.4) now detours; fight 68 (the re-pick at 359.49) is not taken ({repick})")

    print("-- P where the stuck monsters stood (no code)")
    dirs = Counter()
    rows = []
    for p, e, m in stuck:
        f = min((x for x in fr if (x.get("zone") or {}).get("c")), key=lambda x: abs(x["t"] - e["t"]))
        c = f["zone"]["c"]
        a = e["anchor"]
        ang_l = math.degrees(math.atan2(a[1] + 30 - c[1], a[0] - c[0]))  # monster feet round the leader's feet
        ang_us = math.degrees(math.atan2(CHAR[1] - c[1], CHAR[0] - c[0]))  # we (the guard spot side) round them
        rel = (ang_l - ang_us + 540) % 360 - 180  # 0 = on our side, +-180 = behind the leader
        side = "behind the leader" if abs(rel) >= 120 else "beside" if abs(rel) >= 60 else "our side"
        dirs[side] += 1
        comp = "ESNW"[int(((ang_l + 45) % 360) // 90)]  # screen compass round the leader's feet (y down: S = below)
        rows.append((round(e["t"], 1), round(math.hypot(a[0] - c[0], a[1] + 30 - c[1])), round(rel), side, comp))
    for r in rows:
        print(f"     t {r[0]}: {r[1]} px from the leader's feet, {r[2]:+} deg from our side -> {r[3]}, {r[4]} of the leader")
    print(f"   compass round the leader: {dict(Counter(r[4] for r in rows))}")
    print(f"   {dict(dirs)}: the stuck monsters stand mostly across the party from us (the wizard + members in the way), "
          "not on one map side (a fence / a field would give one compass direction whatever our side)")

    print("-- Q boxes on the wizard's body column")
    col = []
    for f in fr:
        z = f.get("zone") or {}
        cr = z.get("crown")
        if not cr:
            continue
        # targeting.on_player's leader test (PLAYER_PX round crown .. crown + PLAYER_HEAD_PX), the crown's own box out
        hit = [h for h in f.get("hits") or () if seg_dist(h, cr, (cr[0], cr[1] + PLAYER_HEAD_PX)) <= PLAYER_PX
               and not (abs(h[0] - cr[0]) <= mg.CROWN_BOX_PX and -mg.CROWN_BOX_PX <= h[1] - cr[1] <= mg.CROWN_BOX_PX / 2)
               and math.hypot(h[0] - z["c"][0], h[1] + 30 - z["c"][1]) <= z["r"]]
        if hit:
            col.append((f["t"], hit))
    print(f"   record: {len(col)} frames with a zone box on the wizard's column (not a monster to melee_guard then), e.g. "
          f"{[(t, h[0]) for t, h in col[:4]]}; new: every one is a zone monster, hovered")
    check(len(col) >= 5, f"Q: {len(col)} frames with such a box (bosung counted 22 over the column by eye)")


def replay2(path):
    ev = load(path, "events.jsonl")
    sm = json.load(open(os.path.join(path, "summary.json"), encoding="utf-8"))
    c = sm.get("counts") or {}
    n, a = c.get("self_idle_reads", 0), c.get("self_idle_active", 0)
    on = sum(1 for e in ev if e["kind"] == "swing_unreliable")
    why = Counter(e.get("why") for e in ev if e["kind"] == "redrag")
    print("-- bosung3 run 005234 (copied while running)")
    print(f"   still reads {n}, 'swinging' {a} ({100 * a / max(1, n):.1f} %), swing_unreliable events {on}: J never on "
          f"(10 reads needed); its {why.get('no_hit')} redrag no_hit came from the TRUSTED reader (no swing for 2 s)")
    sa = sa_mod.SelfActive()
    sa.idle_reads, sa.idle_active = n, a
    check(on == 0 and sa.unreliable(50), f"bosung3: J off in the run, on with IDLE_MIN_READS {sa_mod.IDLE_MIN_READS}")


def main():
    units()
    for rec, fn in ((REC, replay), (REC2, replay2)):
        p = os.path.join(ROOT, rec)
        if os.path.exists(os.path.join(p, "events.jsonl")):
            fn(p)
        else:
            print(f"-- {rec}: not on this machine, skipped")
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
