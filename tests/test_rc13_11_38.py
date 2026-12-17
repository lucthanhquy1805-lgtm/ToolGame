"""rc13.11.38: replay of records_game/mG1RN30H/rc131137_1214_2235/20261215_003310_hunt (json only: no pictures, so a cursor
that was never read cannot be replayed) + units of the zone hover.

  python tests/test_rc13_11_38.py [<record dir>]

A. the fights that ended without a drag: did we move (the crown's way on screen), what the new rules do.
B. the first hover of a pick read ground, a later one the sword: before = the box skipped wall_ban_sec, after =
   hover_tries hovers (melee_guard._hover on a fake cursor).
C. combat.redrag_why over the fights' own EXP ticks and drags: the longest wait for the next attack order.
A record not on this machine: the units only."""
import json
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.config.models import ScanSettings  # noqa: E402
from lineage_auto.features import combat, melee_guard  # noqa: E402

REC = "records_game/mG1RN30H/rc131137_1214_2235/20261215_003310_hunt"
FAILS = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def load(path, name):
    return [json.loads(x) for x in open(os.path.join(path, name), encoding="utf-8") if x.strip()]


def unit_hover():
    """_hover on a fake targeting: the cursors of the hovers, in order."""
    def run(cursors, box=(800, 240), newest=(806, 238)):
        seen, left = [], list(cursors)

        def probe(points, rect, spots=True):
            seen.append(points[0])
            tg.last_cursor = left.pop(0)
            return types.SimpleNamespace(local=points[0]) if tg.last_cursor == "attack" else None
        tg = types.SimpleNamespace(probe=probe, last_cursor=None,
                                   _detect=lambda rect, char, radius, wait=0: (None, [newest], (), (), 0))
        cur = types.SimpleNamespace(is_attack=lambda c: c == "attack", is_corpse=lambda c: c == "corpse")
        g = melee_guard.MeleeGuard.__new__(melee_guard.MeleeGuard)
        g.ctx = types.SimpleNamespace(cursors=cur, running=True,
                                      account=types.SimpleNamespace(scan=ScanSettings()))
        g.tg = tg
        target, n, why = g._hover(box, types.SimpleNamespace(w=1280, h=960), (640, 380), 1.0)
        return target, n, why, seen
    # rc13.11.45 C: a READ cursor decides at once (a ground read = a bad spot, 124648: a tree hovered 3 x every 3.5 s);
    # hovered again only while no cursor was read - the rc13.11.38 "ground, then the sword" retries are retired
    t, n, why, seen = run([None, "attack"])
    check(t is not None and n == 2 and seen[1] == (806, 238), f"B: unread, then the sword on the newest centre ({seen})")
    t, n, why, seen = run([None, None, "attack"])
    check(t is not None and n == 3 and seen[2] == (806, 220), f"B: the third hover = the upper half ({seen})")
    t, n, why, _ = run(["ground", "attack"])
    check(t is None and n == 1 and why == "hover_miss", f"B (rc13.11.45): a ground read = a bad spot after one hover ({n})")
    t, n, why, _ = run(["corpse"])
    check(t is None and n == 1 and why == "corpse", "B: a corpse is hovered once")


def part_a(ev, fr):
    crowns = [(f["t"], f["zone"]["crown"]) for f in fr if (f.get("zone") or {}).get("crown")]
    picks = [e["t"] for e in ev if e["kind"] == "target_pick"]
    print("   start   end    outcome         crown moved  after")
    n, dropped = 0, 0
    for e in ev:
        if e["kind"] != "fight_end" or e["clicks"]:
            continue
        n += 1
        t0 = max(t for t in picks if t < e["t"])
        a = max((c for c in crowns if c[0] <= t0), key=lambda c: c[0])[1]
        b = min((c for c in crowns if c[0] >= e["t"] - 1.0), key=lambda c: c[0])[1]
        moved = math.hypot(b[0] - a[0], b[1] - a[1])
        if e["outcome"] == "corpse_cursor":
            act = "it died while we walked to it (no drag needed)"
        elif moved < combat.STUCK_MOVE_PX and e["seconds"] >= combat.DRAG_STILL_SEC:
            act = f"the clicks did not move us -> drag after {combat.DRAG_STILL_SEC} s"
        elif e["detail"].startswith("box gone") and e["hz"] and e["hz"] * e["seconds"] < 2:
            act = "lost on the first beat by a clock that ran during the walk -> kept, dragged"
        else:
            act, dropped = "still dropped", dropped + 1
        print(f"   {t0:6.2f} {e['t']:6.2f}  {e['outcome']:15s} {moved:5.0f} px     {act}")
    check(n == 4 and not dropped, f"A: fights without a drag: before {n}, dropped by the same rules after {dropped}")


def part_b(ev, hv):
    prev, first, near = 0.0, 0, 0
    for e in ev:
        if e["kind"] == "target_pick":
            hs = [h for h in hv if prev < h["t"] <= e["t"] + 0.01 and h["src"] == "probe"]
            first += len(hs) > 1 and hs[0]["kind"] == "ground"
            near += (len(hs) > 1 and hs[0]["kind"] == "ground"
                     and math.hypot(hs[0]["point"][0] - hs[-1]["point"][0], hs[0]["point"][1] - hs[-1]["point"][1]) > 40)
        if e["kind"] == "fight_end":
            prev = e["t"]
    picks = sum(e["kind"] == "target_pick" for e in ev)
    print(f"   {first} of {picks} picks: the first hover read ground; {near} took ANOTHER monster after it")
    print("   t 81.98, the two boxes 50 / 59 px from us: " + ", ".join(
        f"{h['point']} {h['kind']}" for h in hv if 81.8 < h["t"] < 81.95))
    # rc13.11.45 C: a ground read is a bad spot again (3 s, doubling) - since rc13.11.40 guard_hover_settle_ms reads the
    # sword on the first hover (89 % at 40 ms), the retries were left with the trees / bodies of 124648
    check(near > 0, f"B: boxes left after ONE ground hover: before {near} (rc13.11.45: by design, a bad spot of 3 s)")


def part_d(ev, fr):
    """D: the order. The rule (melee_guard.order) on the zone of the picture before each pick; the pick the record made."""
    print("   pick      took  nearest  order's first (px from the leader; picture up to ~1 s older than the pick)")
    far = wrong = hidden = 0
    for e in (x for x in ev if x["kind"] == "target_pick"):
        f = max((x for x in fr if x["t"] <= e["t"] and (x.get("zone") or {}).get("c")), key=lambda x: x["t"], default=None)
        if f is None:
            continue
        z = f["zone"]
        mobs = melee_guard.zone_mobs(f["hits"], z["c"], z["r"], f["char"])
        hidden += sum(math.hypot(p[0] - f["char"][0], p[1] - f["char"][1]) <= 45 for p, _d in mobs)
        if not mobs:
            continue
        head, best = melee_guard.order(mobs, f["char"])[0][1], min(d for _p, d in mobs)
        wrong += head > best + melee_guard.TIE_PX
        bad = e["leader_dist"] >= 0 and e["leader_dist"] - e["leader_nearest"] > ScanSettings().leader_switch_px
        far += bad
        print(f"   {e['t']:7.2f} {e['leader_dist']:6d} {e['leader_nearest']:8d} {head:8.0f}   "
              f"skipped {[x['why'] for x in e['skipped']]}{'  <-- > 60 px too far' if bad else ''}")
    print(f"   monsters within 45 px of us the old zone left out in these pictures: {hidden}")
    check(far == 4 and wrong == 0, f"D: picks > 60 px farther from the leader than the nearest: before {far}; the order "
                                   f"itself puts a farther one first {wrong} times")


def part_c(ev):
    sc = ScanSettings()
    fights, t0 = [], None
    for e in ev:
        if e["kind"] == "target_pick":
            t0 = e["t"]
        elif e["kind"] == "fight_end" and t0 is not None:
            fights.append((t0, e["t"]))
    worst = {"before": 0.0, "after": 0.0}
    at_2065 = None
    for a, b in fights:
        drags = [e["t"] for e in ev if e["kind"] == "drag_chat" and a <= e["t"] <= b]
        ticks = [e["t"] for e in ev if e["kind"] == "exp_tick" and a <= e["t"] <= b]
        if not drags:
            continue
        for t in ticks:
            worst["before"] = max(worst["before"], min([d for d in drags if d > t] + [b]) - t)
        t, last = drags[0], drags[0]  # the same fight on the new rule, 0.2 s beats
        todo = list(ticks)
        while t < b:
            t = round(t + 0.2, 2)
            hit = bool(todo and todo[0] <= t)
            why = combat.redrag_why(t, last, hit, 0.0, sc, swing_t=t)  # the swings are not in the record: "always swinging"
            if hit:
                tick = todo.pop(0)
                worst["after"] = max(worst["after"], t - tick)
                if abs(tick - 20.65) < 0.01:
                    at_2065 = why
            if why:
                last = t
    print(f"   EXP tick -> next attack order, longest: before {worst['before']:.1f} s, after {worst['after']:.1f} s")
    check(at_2065 == "exp_tick" and worst["after"] <= 0.5, f"C: t 20.65 -> dragged again at once ({at_2065})")


def main():
    unit_hover()
    print("-- C retired in rc13.11.45 D: combat.redrag_why (drift / no swing) is gone - the order again = no progress "
          "redrag_no_hit_sec after the last one, an EXP tick at once (tests/test_rc13_11_45.py, e2e g14 / g17)")
    rec = sys.argv[1] if sys.argv[1:] else REC
    path = rec if os.path.isabs(rec) else os.path.join(ROOT, rec)
    if os.path.exists(os.path.join(path, "events.jsonl")):
        ev, fr, hv = (load(path, n) for n in ("events.jsonl", "frames.jsonl", "hovers.jsonl"))
        part_a(ev, fr)
        part_b(ev, hv)
        part_d(ev, fr)
    else:
        print(f"-- {rec}: not on this machine, skipped")
    print("OK" if not FAILS else f"FAIL ({len(FAILS)})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
