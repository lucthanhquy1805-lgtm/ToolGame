"""rc13.11.34 report on a recorded hunt (json only): approach_stuck while attacking, picks that were not the nearest box
(with the reason each nearer box was passed over), idle / follow gaps, pull_mobs.json per kind.

Usage: python tests/rc13_11_34_report.py [<record dir> ...]   (default: the four rc131133_1213_2144 hunts)
Reads the record only; writes nothing."""
import glob
import json
import math
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131133_1213_2144")
DEFAULT = ["20261213_232611_hunt", "20261213_231747_hunt", "20261213_232328_hunt", "20261213_233725_hunt"]
NOT_NEAREST_PX = 40  # a pick this much farther than a nearer box = "not the nearest"
SELF_W, SELF_UP, SELF_DOWN = 30, 70, 15  # targeting.in_self


def jl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def in_self(p, c):
    cy, ry = c[1] + (SELF_DOWN - SELF_UP) / 2, (SELF_UP + SELF_DOWN) / 2
    return ((p[0] - c[0]) / SELF_W) ** 2 + ((p[1] - cy) / ry) ** 2 <= 1.0


def stuck_report(ev):
    """approach_stuck at <= 110 px (foot to foot ~ centre + 30) or with the attack cursor last = while attacking."""
    ends = [e for e in ev if e["kind"] == "fight_end" and e.get("outcome") == "approach_stuck"]
    near = [e for e in ends if (e.get("dist") or 0) <= 110]
    att = [e for e in ends if e.get("cursor_last") == "attack"]
    return {"n": len(ends), "dist_le_110": len(near), "cursor_attack": len(att),
            "dists": sorted(e.get("dist") for e in ends)}


def pick_report(ev, frames, hovers):
    """Every first drag against the boxes of the newest frame before it: a nearer box (> NOT_NEAREST_PX) -> why."""
    drags = [e for e in ev if e["kind"] == "drag_chat" and e.get("why") == "first"]
    ends = [e for e in ev if e["kind"] == "fight_end" and e.get("anchor")]
    frames = [f for f in frames if f.get("hits") and f.get("char")]
    out, whys, rows, order_n = 0, Counter(), [], 0
    for d in drags:
        t = d["t"]
        fr = max((f for f in frames if f["t"] <= t), key=lambda f: f["t"], default=None)
        if fr is None or t - fr["t"] > 1.5:
            continue
        c = fr["char"]
        mobs = {tuple(m[:2]): m[2] for m in ((fr.get("zone") or {}).get("mobs") or [])}
        dist = d.get("dist") or 0
        skipped = []
        for h in fr["hits"]:
            dh = math.hypot(h[0] - c[0], h[1] - c[1])
            if dh >= dist - NOT_NEAREST_PX or math.hypot(h[0] - d["target"][0], h[1] - d["target"][1]) <= 40:
                continue
            if in_self(h, c):
                why = "self"
            elif any(t - 2.0 <= e["t"] <= t and math.hypot(h[0] - e["anchor"][0], h[1] - e["anchor"][1]) <= 45
                     for e in ends):
                why = "dead_lock"
            elif any(t - 3.0 <= hv["t"] <= t and hv.get("kind") != "attack" and hv.get("point")
                     and math.hypot(h[0] - hv["point"][0], h[1] - hv["point"][1]) <= 30 for hv in hovers):
                why = "hover_not_attack"
            else:
                foot = next((k for k in mobs if abs(k[0] - h[0]) <= 2 and 0 <= k[1] - h[1] <= 60), None)
                why = "out_of_zone" if foot is not None and mobs[foot] is False else "order"
            skipped.append((round(dh), why))
        if skipped:
            out += 1
            order_n += any(w == "order" for _x, w in skipped)
            for _d, w in skipped:
                whys[w] += 1
            if len(rows) < 8:
                rows.append({"t": t, "dist": dist, "skipped": skipped})
    n = len(drags)
    order = sum(1 for d in rows if any(w == "order" for _x, w in d["skipped"]))
    return {"drags": n, "not_nearest": out, "pct": round(100.0 * out / n, 1) if n else None,
            "picked_not_nearest_pct": round(100.0 * order_n / n, 1) if n else None,
            "why": dict(whys), "examples": rows, "examples_with_order": order}


def idle_report(ev, summ):
    kn = (summ.get("kill_next") or {}).get("over_2s") or []
    return {"kill_next_over_2s": kn, "idle_with_boxes_by_why": summ.get("idle_with_boxes_by_why"),
            "idle_with_zone_mob_s": summ.get("idle_with_zone_mob_s"),
            "idle_gap": [round(e.get("s", e.get("sec", 0)) or 0, 1) for e in ev if e["kind"] == "idle_gap"]}


def pull_report(ev, summ):
    pt = summ.get("pull_trips") or {}
    return {"trips": pt.get("n"), "mobs_hist": pt.get("mobs_hist"), "by_mob": pt.get("by_mob"),
            "lure_no_aggro": sum(1 for e in ev if e["kind"] == "lure_no_aggro"),
            "lure_reach": sum(1 for e in ev if e["kind"] == "lure_reach"),
            "pull_result": [{k: e.get(k) for k in ("mob", "success", "followers_out", "aggro")}
                            for e in ev if e["kind"] == "pull_result"],
            "type_skip": [e for e in ev if e["kind"] == "pull_type_skip"]}


def main(dirs):
    for d in dirs:
        path = d if os.path.isdir(d) else os.path.join(BASE, d)
        ev = jl(os.path.join(path, "events.jsonl"))
        if not ev:
            print(f"-- {d}: no events.jsonl, skipped")
            continue
        summ = json.load(open(os.path.join(path, "summary.json"), encoding="utf-8")) \
            if os.path.exists(os.path.join(path, "summary.json")) else {}
        frames, hovers = jl(os.path.join(path, "frames.jsonl")), jl(os.path.join(path, "hovers.jsonl"))
        print(f"-- {os.path.basename(path)}  kills/min {summ.get('kills_per_min')}  fight_hz {summ.get('fight_hz')}  "
              f"drags/kill {summ.get('drags_per_kill')}")
        print("   approach_stuck:", json.dumps(stuck_report(ev)))
        pr = pick_report(ev, frames, hovers)
        print("   picks:", json.dumps({k: v for k, v in pr.items() if k != "examples"}, ensure_ascii=False))
        for row in pr["examples"]:
            print("     ", json.dumps(row))
        print("   idle:", json.dumps(idle_report(ev, summ), ensure_ascii=False))
        print("   pull:", json.dumps(pull_report(ev, summ), ensure_ascii=False))
        print("   fight_loop_ms:", json.dumps(summ.get("fight_loop_ms")))
    for pm in glob.glob(os.path.join(BASE, "**", "pull_mobs.json"), recursive=True):
        print("pull_mobs.json:", pm, open(pm, encoding="utf-8").read()[:400])


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT)
