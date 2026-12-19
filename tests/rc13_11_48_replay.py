"""rc13.11.48 before / after estimate of the guard-spot settle on the knight's real records (json only).

    python tests/rc13_11_48_replay.py            # the 12 records of the prompt, markdown tables

"before" = the rc13.11.47 estimate (tests/rc13_11_47_replay.estimate, 6d41acf). "after" = the same where the knight stood
off the guard spot (no idle_detail in the stall: melee_guard never reached its "home" branch) and the rc13.11.48 settle
applies: frames with the crown seen, no zone monster, state clear, d = |char - leader feet| - leader_stop_px in
(home_px, home_settle_px] (straight line: after a fight melee_guard.spot() puts the spot on the line to us), and d not
PROGRESS_PX shorter for home_settle_sec (standing or creeping); then the stand on the guard spot starts
(a synthetic idle_detail there) and the .47 clean-clock model takes it from that point (need, resets, a pull target in the
leader's view, no trip pending).
Also "vùng trống, không ở chỗ gác > 3 s": gaps > 3 s without drag_chat / melee_attack / pull_out / fight_end / target_pick,
no idle_detail inside, no zone monster in its frames; after = the same gap cut at the modelled trip.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import rc13_11_45_replay as R45  # noqa: E402
import rc13_11_47_replay as R47  # noqa: E402

R47.RECORDS.update({"162234": "rc131147_1219_1611/20261219_162234_hunt"})
RECORDS = R47.RECORDS
HOME_PX, SETTLE_SEC, SETTLE_PX = 30, 1.0, 100  # ScanSettings home_px / home_settle_sec / home_settle_px defaults
PROGRESS_PX = 15  # melee_guard.PROGRESS_PX
ACTS = ("drag_chat", "melee_attack", "pull_out", "fight_end", "target_pick")
GAP_SEC = 3.0
_load0 = R45._load


def _frames(p):
    return sorted(_load0(p, "frames.jsonl") or [], key=lambda f: f["t"])


def settles(p):
    """-> [(t settled, no progress since, d px)] where the .48 rule turns a stand off the spot into the guard spot."""
    ev = sorted(_load0(p, "events.jsonl") or [], key=lambda e: e["t"])
    idle_t = [e["t"] for e in ev if e["kind"] == "idle_detail"]
    acts = [e["t"] for e in ev if e["kind"] in ACTS]
    out, best = [], None  # best = (shortest way back, when) since the last fight / pick / drag
    for f in _frames(p):
        z = f.get("zone") or {}
        crown, c, ch = z.get("crown"), z.get("c"), f.get("char") or (640, 380)
        ok = (crown and c and z.get("state", "clear") in ("clear", None)
              and not any(m[2] for m in z.get("mobs") or ()))
        d = abs(math.dist(ch, c) - float(z.get("stop", 140))) if ok else None
        if d is None or d <= HOME_PX or d > SETTLE_PX or (best and any(best[1] < a <= f["t"] for a in acts)):
            best = None
            continue
        if best is None or d < best[0] - PROGRESS_PX:
            best = (d, f["t"])  # the clock from this frame (the progress / the stand may have begun earlier)
            continue
        if f["t"] - best[1] >= SETTLE_SEC - 1e-6:
            ts = best[1] + SETTLE_SEC
            if not any(ts - 1.0 <= x <= f["t"] + 1.0 for x in idle_t) and not (out and out[-1][1] == best[1]):
                out.append((round(ts, 2), round(best[1], 2), round(d)))
    return out


def _with_settles(p, name):
    rows = _load0(p, name)
    if name == "events.jsonl" and rows is not None and os.path.abspath(p) in _ON:
        rows = rows + [{"t": ts + 0.01, "kind": "idle_detail", "s": 0.01, "why": "settle_model"} for ts, _t0, _d in
                       settles(p)]
    return rows


_ON = set()
R45._load = _with_settles


def empty_gaps(p, trips=()):
    """-> [(t, gap s)] empty-zone gaps > GAP_SEC off the guard spot; ``trips`` = modelled trip times that cut them."""
    ev = sorted(_load0(p, "events.jsonl") or [], key=lambda e: e["t"])
    frames = _frames(p)
    acts = sorted(e["t"] for e in ev if e["kind"] in ACTS)
    idle_t = [e["t"] for e in ev if e["kind"] == "idle_detail"]
    out = []
    for a, b in zip(acts, acts[1:]):
        if b - a <= GAP_SEC or any(a < x < b for x in idle_t):
            continue
        fs = [f for f in frames if a < f["t"] < b]
        if any(m[2] for f in fs for m in (f.get("zone") or {}).get("mobs") or ()):
            continue
        cut = min((x for x in trips if a < x < b), default=b)
        if cut - a > GAP_SEC:
            out.append((round(a, 1), round(cut - a, 1)))
    return out


def estimate(key):
    p = R47.R46.path(key)
    if _load0(p, "events.jsonl") is None:
        return None
    b = R47.estimate(key)
    _ON.add(os.path.abspath(p))
    try:
        a = R47.estimate(key)
    finally:
        _ON.discard(os.path.abspath(p))
    trips = [x[2] for x in a["stalls"] if x[2] is not None]
    return {"before": b["after"], "after": a["after"], "settles": settles(p), "stalls_before": b["stalls"],
            "stalls_after": a["stalls"], "gaps_before": empty_gaps(p), "gaps_after": empty_gaps(p, trips + _gap_trips(p))}


def _gap_trips(p):
    """A settle inside an empty gap -> the trip time the .47 clean model gives from it (need + a pull target)."""
    from lineage_auto.features.pull_trip import in_lead_view
    sc = R45._meta(p).get("scan") or {}
    need, view = float(sc.get("pull_clean_sec", 1.0)), float(sc.get("pull_view_pct", 85))
    frames = _frames(p)
    out = []
    for ts, _t0, _d in settles(p):
        for f in frames:
            z = f.get("zone") or {}
            if f["t"] < ts + need or not z.get("c"):
                continue
            if any(m[2] for m in z.get("mobs") or ()):
                break  # a zone monster: the fight path, no trip from this settle
            if any(not m[2] and math.dist((m[0], m[1]), z["c"]) > z.get("r", 240)
                   and in_lead_view((m[0], m[1]), z["c"], 1280, view) for m in z.get("mobs") or ()):
                out.append(round(f["t"], 1))
                break
    return out


def table():
    cols = R47.COLS
    lines = ["| bản ghi | " + " | ".join(c[1] for c in cols) + " | vùng trống ngoài chỗ gác > 3 s (lần / s) |",
             "|---|" + "---|" * (len(cols) + 1)]
    res = {}
    for key in RECORDS:
        m = estimate(key)
        res[key] = m
        if m is None:
            lines.append(f"| {key} | không có trên máy này |" + " |" * len(cols))
            continue
        b, a = m["before"], m["after"]
        gb, ga = m["gaps_before"], m["gaps_after"]
        lines.append(f"| {key} | " + " | ".join(f"{b[c]} → {a[c]}" for c, _n in cols)
                     + f" | {len(gb)} / {round(sum(g for _t, g in gb), 1)} → {len(ga)} / {round(sum(g for _t, g in ga), 1)} |")
    return "\n".join(lines), res


if __name__ == "__main__":
    text, res = table()
    print(text)
    for key, m in res.items():
        if m:
            print(f"{key}: settles (t, still since, d) {m['settles']}")
            print(f"   stalls > 3 s after (t, gap, trip at) {m['stalls_after']}")
            print(f"   empty gaps before {m['gaps_before']}\n   empty gaps after  {m['gaps_after']}")
