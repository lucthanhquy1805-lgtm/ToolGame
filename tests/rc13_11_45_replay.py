"""rc13.11.45 before / after estimate of the knight's rules on real records (json only: events / hovers / meta).

    python tests/rc13_11_45_replay.py            # the 6 records of the prompt, a markdown table

It does not run the bot. "before" = what the record holds. "after" = the record with the rc13.11.45 rules applied where the
json can show them (an estimate, like tests/test_rc13_11_43.py):
- hovers inside a fight (marks / leader_switch probes) are gone;
- pick hovers: ONE bad-spot skip (melee_guard._skip): a spot (bad_spot_px) whose read was ground, a corpse or a person
  (target_reject) is skipped bad_spot_sec, doubling to bad_spot_max_sec while an earlier skip of it ended under
  bad_spot_max_sec ago; a hover on a skipped spot is dropped and its time (<= 0.5 s, to the next hover) given back;
- a pick that took a mark (no hover) costs one hover more (the median probe_ms of the record's guard engage_phase), every
  other kill_next gets the dropped hovers' time back;
- "rê ra đất %" = ground reads / hovers of the target CHOICE (outside fights) on both sides: rc13.11.45 makes no hover in a
  fight (marks / leader_switch), so the old all-hover share would only shrink its denominator (both are printed);
- each fight: an order again redrag_no_hit_sec after the last one / the arrival (melee_attack) / an EXP tick, the fight
  ends at melee_max_sec after the arrival (or the last EXP tick) when it lasted longer.
  bosung2: at that point ONE hover of the lock (combat._cap_check): a fight the record ended with a kill still had a monster
  under the attack cursor there = it goes on to its real end (melee_hard_cap_sec at most); any other fight is cut there.
"""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = os.path.join(ROOT, "records_game", "mG1RN30H")
RECORDS = {"235529": "rc131140_1215_2155/20261215_235529_hunt", "020142": "rc131141_1216_0001/20261216_020142_hunt",
           "021539": "rc131141_1216_0020/20261216_021539_hunt", "125250": "rc131142_1216_1250/20261216_125250_hunt",
           "235812": "rc131144_1216_2154/20261216_235812_hunt", "124648": "rc131144_1217_1046/20261217_124648_hunt"}
NON_NEAREST_PX = 60
STALL_SEC = 3.0
HOVER_FAIL = ("hover_miss", "corpse", "no_target", "body", "wall_ban", "person", "ground")


def path(key):
    return os.path.join(BASE, *RECORDS[key].split("/"))


def _load(p, name):
    f = os.path.join(p, name)
    if not os.path.exists(f):
        return None
    with open(f, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def _meta(p):
    f = os.path.join(p, "meta.json")
    if not os.path.exists(f):
        return {}
    with open(f, encoding="utf-8") as fh:
        return json.load(fh)


def _q(a, p):
    a = sorted(a)
    return a[int(p * (len(a) - 1))] if a else None


def _in(t, spans):
    return any(a <= t <= b for a, b in spans)


def metrics(p, hooks=None):
    """-> {"before": {...}, "after": {...}, "checks": {...}} or None when the record is not on this machine.
    rc13.11.46 ``hooks`` (tests/rc13_11_46_replay.py; None = the .45 estimate): "drop"(hover) -> True = a pick hover the
    later rules never make (its time given back), "stall"(fight end t, next act t, gap after) -> the gap after them."""
    hooks = hooks or {}
    from lineage_auto.config.models import ScanSettings
    ev, hv = _load(p, "events.jsonl"), _load(p, "hovers.jsonl")
    if ev is None:
        return None
    hv = hv or []  # rc13.11.48: 162234 came without hovers.jsonl / meta.json (hover columns 0 on both sides)
    meta = _meta(p)
    sc = ScanSettings()
    msc = meta.get("scan") or {}
    melee_max = float(msc.get("melee_max_sec") or 8.0)
    hard_cap = float(msc.get("melee_hard_cap_sec") or 40.0)
    from lineage_auto.features.combat import KILL_OUTCOMES
    redrag_sec = float(msc.get("redrag_no_hit_sec") or sc.redrag_no_hit_sec)
    base, top, r = sc.bad_spot_sec, sc.bad_spot_max_sec, sc.bad_spot_px
    ev.sort(key=lambda e: e["t"])
    hv.sort(key=lambda h: h["t"])
    t_end = max(e["t"] for e in ev)
    minutes = max(1e-6, (t_end - min(e["t"] for e in ev)) / 60.0)
    fights = [(e["t"] - e.get("seconds", 0.0), e["t"], e) for e in ev if e["kind"] == "fight_end"]
    fspans = [(a, b) for a, b, _e in fights]
    trips, out_t = [], None
    for e in ev:
        if e["kind"] == "pull_out":
            out_t = e["t"]
        elif e["kind"] == "pull_home" and out_t is not None:
            trips.append((out_t, e["t"]))
            out_t = None
    rejects = [(e["t"], e.get("point")) for e in ev if e["kind"] == "target_reject" and e.get("point")]

    # -- hovers: before = all; after = pick hovers through the bad-spot skip
    pick_hv = [h for h in hv if not _in(h["t"], fspans)]
    in_fight = len(hv) - len(pick_hv)
    kept, given, skips, ends = [], [], [], []
    for i, h in enumerate(pick_hv):
        dt = min(0.5, max(0.0, (pick_hv[i + 1]["t"] - h["t"]) if i + 1 < len(pick_hv) else 0.0))
        pt, t = h["point"], h["t"]
        if any(a <= t < b and math.dist(q, pt) <= r for q, a, b in skips):
            given.append((t, dt))
            continue
        if "drop" in hooks and hooks["drop"](h):  # rc13.11.46: never hovered, its spot skipped as a bad spot
            given.append((t, dt))
            n = sum(1 for q, e_ in ends if math.dist(q, pt) <= r and t - e_ <= top)
            sec = min(top, base * 2 ** n)
            skips.append((tuple(pt), t, t + sec))
            ends.append((tuple(pt), t + sec))
            continue
        kept.append(h)
        person = h["kind"] == "attack" and any(abs(rt - t) <= 0.3 and math.dist(rp, pt) <= r for rt, rp in rejects)
        if h["kind"] in ("ground", "corpse") or person:  # melee_guard._hover: the first cursor read decides
            n = sum(1 for q, e_ in ends if math.dist(q, pt) <= r and t - e_ <= top)
            sec = min(top, base * 2 ** n)
            skips.append((tuple(pt), t, t + sec))
            ends.append((tuple(pt), t + sec))

    def give(a, b):
        return sum(d for t, d in given if a <= t <= b)

    def ground_over(hs):
        """the most ground hovers one spot (r px) got within 30 s, and where / when"""
        worst = (0, None, None)
        g = [h for h in hs if h["kind"] == "ground"]
        for i, h in enumerate(g):
            n = sum(1 for x in g[i:] if x["t"] - h["t"] <= 30.0 and math.dist(x["point"], h["point"]) <= r)
            if n > worst[0]:
                worst = (n, h["point"], round(h["t"], 1))
        return worst

    # -- picks / kill_next
    picks = [e for e in ev if e["kind"] == "target_pick"]
    kn = [e for e in ev if e["kind"] == "kill_next" and e.get("ms") is not None]

    def pick_of(e):
        return max((x for x in picks if x["t"] <= e["t"] + 0.01), key=lambda x: x["t"], default=None)
    probe = [e.get("probe_ms") or 0 for e in ev if e["kind"] == "engage_phase" and e.get("via") == "guard"]
    hover_pick_ms = _q(probe, 0.5) or 100
    kn_before = [e["ms"] for e in kn]
    kn_after = []
    for e in kn:
        pk = pick_of(e)
        if pk is not None and pk.get("via") == "mark":
            kn_after.append(max(e["ms"], hover_pick_ms))
        else:
            kn_after.append(max(0.0, e["ms"] - 1000.0 * give(e["t"] - e["ms"] / 1000.0, e["t"])))

    def non_nearest(pk):
        ld = pk.get("leader_dist", -1)
        if ld < 0:
            return False
        if pk.get("via") == "mark":
            return ld - pk.get("leader_nearest", ld) > NON_NEAREST_PX
        return any(s.get("lead", 1e9) < ld - NON_NEAREST_PX and s.get("why") not in HOVER_FAIL
                   for s in pk.get("skipped") or ())
    nn_before = sum(non_nearest(pk) for pk in picks)

    # -- stalls: fight end -> the next pick / drag, trips left out (test_rc13_11_43._metrics)
    acts = sorted(e["t"] for e in ev if e["kind"] in ("drag_chat", "target_pick"))
    mark_after = {round(pk["t"], 2) for pk in picks if pk.get("via") == "mark"}
    stalls_b, stalls_a, last = [], [], -1.0
    for _a, t, _e in fights:
        if t < last:
            continue
        nxt = next((d for d in acts if d > t), None)
        if nxt is None:
            continue
        last = nxt
        if any(a < nxt and b > t for a, b in trips):
            continue
        g = nxt - t
        ga = g - give(t, nxt) + (hover_pick_ms / 1000.0 if round(nxt, 2) in mark_after else 0.0)
        if "stall" in hooks:
            ga = hooks["stall"](t, nxt, ga)
        if g > STALL_SEC:
            stalls_b.append((round(t, 1), round(g, 1)))
        if ga > STALL_SEC:
            stalls_a.append((round(t, 1), round(ga, 1)))

    # -- fights: orders, no-order gaps, the no-damage cap
    drags = [e for e in ev if e["kind"] == "drag_chat"]
    melee = [e["t"] for e in ev if e["kind"] == "melee_attack"]
    exps = [e["t"] for e in ev if e["kind"] == "exp_tick"]
    redrag_b = sum(1 for e in ev if e["kind"] in ("redrag", "leader_switch"))
    redrag_a, gaps_b, gaps_a, ends_a, fight_detail = 0, [], [], {}, {}
    for a, b, fe in fights:
        ds = [d["t"] for d in drags if a - 0.05 <= d["t"] <= b]
        if not ds:
            continue
        t0 = ds[0]
        orders = ds + [b]
        gaps_b += [y - x for x, y in zip(orders, orders[1:]) if y - x > STALL_SEC]
        arr = next((m for m in melee if t0 - 0.05 <= m <= b), None)
        xs = [x for x in exps if t0 <= x <= b]
        end, cap = b, None
        if arr is not None:
            dmg = arr
            for x in xs:
                if x - dmg >= melee_max:
                    break
                dmg = x
            cap = dmg + melee_max
            if fe["outcome"] in KILL_OUTCOMES and b > cap:  # bosung2: the cap check read the attack cursor - fight on
                cap = max(cap, arr + hard_cap)
            end = min(b, cap)
        last_o, prog, out = t0, max(t0, arr if arr is not None and arr <= t0 + 0.01 else t0), [t0]
        while True:
            pr = max([prog] + [x for x in xs if x <= last_o + redrag_sec] + ([arr] if arr and arr <= last_o + redrag_sec else []))
            nxt = max(last_o, pr) + redrag_sec
            if nxt >= end:
                break
            out.append(nxt)
            last_o = nxt
        redrag_a += len(out) - 1
        seq = out + [end]
        gaps_a += [y - x for x, y in zip(seq, seq[1:]) if y - x > STALL_SEC]
        ends_a[round(t0, 2)] = (round(end - t0, 2), "cap" if cap is not None and end == cap < b else fe["outcome"])
        fight_detail[round(t0, 2)] = {"orders_after": [round(x - t0, 2) for x in out], "end_after": round(end - t0, 2),
                                      "end_before": round(b - t0, 2), "outcome_before": fe["outcome"],
                                      "arrival": None if arr is None else round(arr - t0, 2)}
    before = {"stalls": len(stalls_b), "stall_s": round(sum(g for _t, g in stalls_b), 1),
              "kill_next_p90": _q(kn_before, 0.9), "kill_next_p50": _q(kn_before, 0.5),
              "hovers_per_min": round(len(hv) / minutes, 1),
              "ground_pct": round(100.0 * sum(h["kind"] == "ground" for h in pick_hv) / max(1, len(pick_hv)), 1),
              "ground_pct_all": round(100.0 * sum(h["kind"] == "ground" for h in hv) / max(1, len(hv)), 1),
              "ground_per_min": round(sum(h["kind"] == "ground" for h in hv) / minutes, 1),
              "non_nearest": nn_before, "redrags": redrag_b, "nofight_gap_over3": len(gaps_b),
              "ground_spot_30s": ground_over(hv)}
    after = {"stalls": len(stalls_a), "stall_s": round(sum(g for _t, g in stalls_a), 1),
             "kill_next_p90": None if not kn_after else round(_q(kn_after, 0.9)),
             "kill_next_p50": None if not kn_after else round(_q(kn_after, 0.5)),
             "hovers_per_min": round(len(kept) / minutes, 1),
             "ground_pct": round(100.0 * sum(h["kind"] == "ground" for h in kept) / max(1, len(kept)), 1),
             "ground_pct_all": round(100.0 * sum(h["kind"] == "ground" for h in kept) / max(1, len(kept)), 1),
             "ground_per_min": round(sum(h["kind"] == "ground" for h in kept) / minutes, 1),
             # by construction: melee_guard.order is the nearest-the-leader rule (TIE_PX 20) and a pick skips only bad
             # spots (C), which the "before" count leaves out too (HOVER_FAIL)
             "non_nearest": 0, "redrags": redrag_a, "nofight_gap_over3": len(gaps_a),
             "ground_spot_30s": ground_over(kept)}
    return {"before": before, "after": after, "fights": fight_detail, "melee_max": melee_max,
            "hover_pick_ms": hover_pick_ms, "in_fight_hovers": in_fight, "stalls_before": stalls_b,
            "stalls_after": stalls_a, "minutes": round(minutes, 1)}


COLS = (("stalls", "khựng > 3 s (lần)"), ("stall_s", "khựng (s)"), ("kill_next_p90", "p90 chọn con kế (ms)"),
        ("hovers_per_min", "rê / phút"), ("ground_pct", "rê ra đất % (lúc chọn)"), ("ground_per_min", "rê ra đất / phút"), ("non_nearest", "không gần trưởng nhóm nhất"),
        ("redrags", "kéo lại"), ("nofight_gap_over3", "trong trận > 3 s không lệnh"))


def table():
    lines = ["| bản ghi | " + " | ".join(c[1] for c in COLS) + " |", "|---|" + "---|" * len(COLS)]
    res = {}
    for key in RECORDS:
        m = metrics(path(key))
        res[key] = m
        if m is None:
            lines.append(f"| {key} | không có trên máy này |" + " |" * (len(COLS) - 1))
            continue
        b, a = m["before"], m["after"]
        lines.append(f"| {key} | " + " | ".join(f"{b[c]} → {a[c]}" for c, _n in COLS) + " |")
    return "\n".join(lines), res


if __name__ == "__main__":
    text, res = table()
    print(text)
    for key, m in res.items():
        if m:
            print(f"{key}: {m['minutes']} min, mark->hover pick {m['hover_pick_ms']} ms, in-fight hovers dropped "
                  f"{m['in_fight_hovers']}, worst ground spot/30 s {m['before']['ground_spot_30s']} -> "
                  f"{m['after']['ground_spot_30s']}")
