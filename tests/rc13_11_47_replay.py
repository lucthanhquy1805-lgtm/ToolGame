"""rc13.11.47 before / after estimate of (B) - the raised "zone clean" wait - on the knight's real records.

    python tests/rc13_11_47_replay.py            # the 11 records of the prompt, markdown tables

"before" = the rc13.11.46 estimate (tests/rc13_11_46_replay.estimate, 9b3d901). "after" = the same where a stall (fight end
-> next pick > 3 s, trips left out) becomes a pull trip when the clean clock of melee_guard would reach the wait inside it:
- the clock starts at the stand on the guard spot (idle_detail t - s) and restarts on every sign the zone held a box that beat:
  a hover of a zone box (bad_spot hover_miss / corpse / person / no_target), a pick / drag / fight end, a frame whose zone
  centre moved > HOME_PX from the frame before (the guard spot moved: not home) or whose state is not "clear";
- before: a person_mark restarts it too (the box was a zone monster until _fight marked it) and the wait is the record's
  raised one (pull_clean_raise, never lowered); after: person_mark does not (marked before the clock) and a kill puts the
  wait back to pull_clean_sec;
- a trip needs a box outside the zone in the leader's view (pull_trip.in_lead_view, the frame nearest that time; the clean
  clock keeps running until one shows) and no trip waiting for its followers (pull_home AFTER_HOME_SEC before).
"model_ok" = the stalls where the BEFORE rules predict no trip either (the record had none): the model is not too optimistic.
(A) changes nothing: at 1280x960 every column is the .46 one.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import rc13_11_45_replay as R45  # noqa: E402
import rc13_11_46_replay as R46  # noqa: E402

R46.RECORDS.update({"130811": "rc131146_1219_1308/20261219_130811_hunt",
                    "134444": "rc131146_1219_1356/20261219_134444_hunt",
                    "135251": "rc131146_1219_1356/20261219_135251_hunt"})
RECORDS = R46.RECORDS
HOME_PX = 30
AFTER_HOME_SEC = 5.0
HOVER_RESET = ("hover_miss", "corpse", "person", "no_target", "ground")


def _model(p, after):
    """-> stall_extra(t, nxt, gap) for R46.estimate, and the list it fills with (t, gap, trip_at or None)."""
    from lineage_auto.features.pull_trip import in_lead_view
    ev = sorted(R45._load(p, "events.jsonl"), key=lambda e: e["t"])
    frames = sorted(R45._load(p, "frames.jsonl") or [], key=lambda e: e["t"])
    with open(os.path.join(p, "meta.json"), encoding="utf-8") as fh:
        sc = json.load(fh).get("scan") or {}
    base, view = float(sc.get("pull_clean_sec", 1.0)), float(sc.get("pull_view_pct", 85))
    on = bool(sc.get("melee_pull", True))
    raises = [(e["t"], float(e["to"])) for e in ev if e["kind"] == "pull_clean_raise"]
    kills = [e["t"] for e in ev if e["kind"] == "fight_end" and e.get("kill_source") not in (None, "none")]
    homes = [e["t"] for e in ev if e["kind"] == "pull_home"]
    out = []

    def need(t):
        r = [x for x in raises if x[0] <= t]
        if not r:
            return base
        if after and any(r[-1][0] < k <= t for k in kills):
            return base
        return r[-1][1]

    def resets(a, b):
        rs = []
        for e in ev:
            if not (a < e["t"] < b):
                continue
            k = e["kind"]
            if k in ("target_pick", "drag_chat", "fight_end") or (k == "state" and e.get("to") != "clear"):
                rs.append(e["t"])
            elif k == "bad_spot" and (e.get("why") in HOVER_RESET or (not after and e.get("why") == "person_mark")):
                rs.append(e["t"])
        prev = None
        for f in frames:
            z = f.get("zone") or {}
            c = z.get("c")
            if a < f["t"] < b and c and (z.get("state", "clear") != "clear" or (
                    prev is not None and math.dist(c, prev) > HOME_PX)):
                rs.append(f["t"])
            prev = c if c else prev
        return sorted(rs)

    def target(t):
        f = min(frames, key=lambda x: abs(x["t"] - t), default=None)
        z = (f or {}).get("zone") or {}
        if not f or not z.get("c") or abs(f["t"] - t) > 1.5:
            return False
        return any(not m[2] and math.dist((m[0], m[1]), z["c"]) > z.get("r", 240) and
                   in_lead_view((m[0], m[1]), z["c"], 1280, view) for m in z.get("mobs") or ())

    def stall_extra(t, nxt, ga):
        trip = None
        stand = [e["t"] - e.get("s", 0.0) for e in ev if e["kind"] == "idle_detail" and t < e["t"] < nxt]
        if on and stand:
            rs = resets(t, nxt)
            start = max(stand[0], t)
            for r in [x for x in rs if x > start] + [nxt]:
                T = start + need(start)
                # clean from T until the next reset: the first frame (or T) with a pull target, no trip pending
                for x in [T] + [f["t"] for f in frames if T < f["t"] < min(r, nxt)]:
                    if x < min(r, nxt) and not any(x - AFTER_HOME_SEC <= h <= x for h in homes) and target(x):
                        trip = x
                        break
                if trip is not None:
                    break
                start = max(start, r)
        out.append((round(t, 1), round(ga, 1), None if trip is None else round(trip, 1)))
        return ga if trip is None else 0.0
    return stall_extra, out


def estimate(key):
    p = R46.path(key)
    if R45._load(p, "events.jsonl") is None:
        return None
    hb, ob = _model(p, after=False)
    ha, oa = _model(p, after=True)
    b = R46.estimate(key, stall_extra=hb)  # only to fill ob: the model on the old rules
    a = R46.estimate(key, stall_extra=ha)
    m = R46.estimate(key)
    long_b = [x for x in ob if x[1] > R45.STALL_SEC]
    model_ok = sum(1 for x in long_b if x[2] is None)
    return {"before": m["after"], "after": a["after"], "stalls": [x for x in oa if x[1] > R45.STALL_SEC],
            "model_ok": f"{model_ok}/{len(long_b)}", "old_rules_after": b["after"]}


COLS = R46.COLS


def table():
    lines = ["| bản ghi | " + " | ".join(c[1] for c in COLS) + " | mô hình đúng với luật cũ |",
             "|---|" + "---|" * (len(COLS) + 1)]
    res = {}
    for key in RECORDS:
        m = estimate(key)
        res[key] = m
        if m is None:
            lines.append(f"| {key} | không có trên máy này |" + " |" * len(COLS))
            continue
        b, a = m["before"], m["after"]
        lines.append(f"| {key} | " + " | ".join(f"{b[c]} → {a[c]}" for c, _n in COLS) + f" | {m['model_ok']} |")
    return "\n".join(lines), res


if __name__ == "__main__":
    text, res = table()
    print(text)
    for key, m in res.items():
        if m:
            print(f"{key}: stalls > 3 s (t, gap, trip at) {m['stalls']}")
