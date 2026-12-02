"""rc13.5: before -> after table for the evidence recordings (an ESTIMATE - the game is not replayed, only its events).

Before = what the recording says (runtime/hunt_metrics on events.jsonl + frames.jsonl).
After = the same hunt with the rc13.5 rules applied to its WAITS:
  a wait (gap between two fights) is "reclaimable" when a box sat where rc13.5 now takes it during the wait:
    melee guard: within NEAR_FIRST_PX (150) of us, or within guard_px (300) of the leader - the leader's screen
                 distance is the newest leader_steps x STEP_PX, so "box <= 300 - leader px from us" (conservative);
    elf / wizard (move_range 0): within the hand reach (attack_range steps x 20 px) - rc13.5 does not reach further;
  a reclaimable wait shrinks to NEW_GAP_S (kill -> next target from the newest detection, <= 0.5 s + one hover
  + one click), the rest stays. Kills follow the fight time at the recording's own kills per fight second.
  Far picks (a fight on a box > 60 px farther than the nearest box of the frame before it) and lure trips become 0
  by rule (nearest first / pull_mode off with a leader); leader_steps of a melee guard is capped at move_range by
  leader_return, an elf (move_range 0) still stands where it is.
Every "after" number is a model; fight_time_pct, gaps and kills must be measured on the game PCs.
Run: python tests/rc13_5_report.py [record dir ...]
"""
import bisect
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto.runtime import hunt_metrics  # noqa: E402

RECORDS = ["new/20261202_034542_hunt", "new/20261202_021116_hunt", "mG1RN30H/20261202_005134_hunt",
           "mG1RN30H/20261201_153638_hunt", "mG1RN30H/20261201_152424_hunt", "mG1RN30H/20261201_151708_hunt",
           "m6TSP63T/20261201_214113_hunt", "m6TSP63T/20261202_005257_hunt",
           "m6TSP63T/20261130_220938_hunt", "m6TSP63T/20261130_222441_hunt"]
NEW_GAP_S = 1.5
STEP_PX = 20.0
FAR_PX = 60
KILLS = hunt_metrics.KILL_ENDS


def _jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    for line in open(path, encoding="utf-8"):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def _dist(p, c):
    return math.hypot(p[0] - c[0], p[1] - c[1])


def analyse(rec):
    meta = json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))
    summ = json.load(open(os.path.join(rec, "summary.json"), encoding="utf-8"))
    ev, fr = _jsonl(os.path.join(rec, "events.jsonl")), _jsonl(os.path.join(rec, "frames.jsonl"))
    dur = summ["duration_sec"]
    kills = summ.get("kills_total", summ["counts"].get("kills_chat", 0) + summ["counts"].get("kills_corpse_only", 0))
    before = hunt_metrics.metrics(ev, dur, kills=kills, frames=fr)
    cls, scan = meta.get("class"), meta.get("scan", {})
    melee = cls in ("prince", "knight") and scan.get("move_range", 0) > 0
    reach = (scan.get("attack_range") or (17 if cls == "elf" else 1)) * STEP_PX
    lead_t = [(e["t"], e.get("steps")) for e in ev if e["kind"] == "leader_steps"]
    lead_ts = [t for t, _s in lead_t]

    def leader_px(t):
        i = bisect.bisect_right(lead_ts, t) - 1
        s = lead_t[i][1] if i >= 0 else None
        return (s or 0.0) * STEP_PX

    # boxes seen during the hunt: (t, nearest px from us)
    seen = sorted([(f["t"], min(_dist(h, f.get("char") or (640, 380)) for h in f["hits"])) for f in fr if f.get("hits")]
                  + [(e["t"], e["nearest"]) for e in ev if e["kind"] == "out_of_range_skip" and e.get("nearest")])
    seen_t = [t for t, _d in seen]

    def takes(t, d):
        if melee:
            return d <= 150 or d <= 300 - leader_px(t)
        return d <= max(reach, 70)

    gaps = hunt_metrics.gaps(ev, dur)
    new_gaps, reclaimed = [], 0
    for a, b, o in gaps:
        i, j = bisect.bisect_left(seen_t, a), bisect.bisect_right(seen_t, b)
        ok = any(takes(t, d) for t, d in seen[i:j])
        if ok and b - a > NEW_GAP_S and b < dur:
            new_gaps.append((b - a, NEW_GAP_S, o))
            reclaimed += 1
        else:
            new_gaps.append((b - a, b - a, o))
    fight_s = dur * before["fight_time_pct"] / 100.0
    fight_after = fight_s + sum(old - new for old, new, _o in new_gaps)
    long_after = [new for _old, new, _o in new_gaps if new > hunt_metrics.GAP_LONG]
    after_kill = [new for (old, new, o), (a, b, _o2) in zip(new_gaps, gaps) if o in KILLS and b < dur]
    k15_after = before["kills_per_15min"] * (fight_after / fight_s) if fight_s else 0.0
    # far picks: the first click of a fight (melee_attack dist) vs the nearest box of the frame before it
    fr_t = [f["t"] for f in fr]
    far = 0
    for e in ev:
        if e["kind"] != "melee_attack" or e.get("dist") is None:
            continue
        i = bisect.bisect_right(fr_t, e["t"]) - 1
        if i < 0 or e["t"] - fr_t[i] > 3.5 or not fr[i].get("hits"):
            continue
        c = fr[i].get("char") or (640, 380)
        if e["dist"] > min(_dist(h, c) for h in fr[i]["hits"]) + FAR_PX:
            far += 1
    lures = sum(1 for e in ev if e["kind"] in ("lure_start", "pull_start"))
    steps = [s for _t, s in lead_t if s is not None]
    leave = {}
    for e in ev:
        if e["kind"] == "fight_end" and e.get("outcome") not in KILLS:
            leave[e["outcome"]] = leave.get(e["outcome"], 0) + 1
    return {
        "rec": os.path.basename(rec), "cls": cls, "ver": meta.get("version", "?"), "dur": dur, "kills": kills,
        "before": before, "far": far, "lures": lures, "lead_max": max(steps, default=None), "leave": leave,
        "after": {"fight_time_pct": round(100.0 * fight_after / dur, 1),
                  "gaps_over_8s": {"n": len(long_after), "s": round(sum(long_after), 1)},
                  "gap_after_kill_avg_s": round(sum(after_kill) / len(after_kill), 2) if after_kill else None,
                  "kills_per_15min": round(k15_after, 1), "reclaimed": reclaimed,
                  "lead_max": (min(max(steps, default=0), scan.get("move_range", 0)) if melee else
                               max(steps, default=None))},
    }


def main(args):
    recs = args or [os.path.join(ROOT, "records_game", r) for r in RECORDS]
    rows = []
    for rec in recs:
        if not os.path.exists(os.path.join(rec, "summary.json")):
            print(f"skip {rec}: not on this machine")
            continue
        rows.append(analyse(rec))
    head = ("record", "class", "kills", "fight % b->a", "gaps>8s n/s b->a", "gap after kill b->a",
            "far picks b->a", "lures b->a", "leader max b->a", "k/15min b->a (est.)")
    print(" | ".join(head))
    for r in rows:
        b, a = r["before"], r["after"]
        print(" | ".join(str(x) for x in (
            r["rec"], f"{r['cls']} {r['ver']}", f"{r['kills']}/{r['dur']:.0f}s",
            f"{b['fight_time_pct']} -> {a['fight_time_pct']}",
            f"{b['gaps_over_8s']['n']}/{b['gaps_over_8s']['s']:.0f} -> {a['gaps_over_8s']['n']}/{a['gaps_over_8s']['s']:.0f}",
            f"{b['gap_after_kill_avg_s']} -> {a['gap_after_kill_avg_s']}",
            f"{r['far']} -> 0", f"{r['lures']} -> 0", f"{r['lead_max']} -> {a['lead_max']}",
            f"{b['kills_per_15min']} -> {a['kills_per_15min']}")))
        print(f"    left the lock: {r['leave']}  (reclaimed waits: {a['reclaimed']})")
    return rows


if __name__ == "__main__":
    main(sys.argv[1:])
