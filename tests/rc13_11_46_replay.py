"""rc13.11.46 before / after estimate of the knight's two fixes + "the one you hit must die" on real records.

    python tests/rc13_11_46_replay.py            # the 8 records of the prompt, markdown tables

"before" = the rc13.11.45.2 estimate (tests/rc13_11_45_replay.metrics, 99f5ec7). "after" = the same with:
- Fix 1: a pick hover whose point lies under a party bar / blue name (melee_guard.person_mark on the record's newest picture
  at most PIC_SEC older than the hover, a zone box matched within MATCH_PX for its bottom) is never made; its time is given
  back like a skipped spot's (<= 0.5 s). Needs the f_*.jpg next to the json: without them a record keeps its .45.2 hovers
  ("pictures" column). An ATTACK hover it would drop is counted as wrong_marks (must be 0) and kept.
- Fix 2: a fight that ended approach_stuck / unreachable (A never hit) with a zone monster B in a picture between
  order + approach_stuck_sec and its end, B's feet within melee_reach_px of ours (not A, not person-marked) = switched at
  order + approach_stuck_sec, B dragged at once: the stall after that fight is gone.
- bosung (hit = fought to death): every fight of the record that was HIT (an EXP tick after its melee_attack, or a melee_attack
  within MELEE_DIST redrag_no_hit_sec before its end) and ended other than by a death sign is listed with what .46 does:
  approach_stuck / unreachable / no_hit / no_sword_lock cannot fire on a hit lock ("fought on"); gone / cap with ground
  at the lock = hit_lost: a box within lock_track_px of the lock in the pictures up to lock_lost_sec + 0.5 s after = "fought
  on", none = gone_hit (allowed: ground + no box); cap with a person / no_target read = the lock was no monster.
"""
import functools
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import rc13_11_45_replay as R45  # noqa: E402

RECORDS = dict(R45.RECORDS, **{"231147": "rc131145_1217_2057/20261217_231147_hunt",
                               "231700": "rc131145_1217_2057/20261217_231700_hunt"})
PIC_SEC = 1.5
MATCH_PX = 30
MELEE_DIST = 70
KILLS = ("corpse_cursor", "die_box", "frozen", "chat_kill", "vanished", "exp_tick")
NOT_DEAD = ("gone", "cap", "approach_stuck", "unreachable", "no_hit", "no_sword_lock", "lost", "no_progress")


def path(key):
    return os.path.join(R45.BASE, *RECORDS[key].split("/"))


@functools.lru_cache(maxsize=64)
def _img(p, name):
    import cv2
    f = os.path.join(p, name)
    return cv2.imread(f) if os.path.exists(f) else None


def _frames(p):
    return sorted(R45._load(p, "frames.jsonl") or [], key=lambda e: e["t"])


def _pic_before(frames, t, p):
    """the newest frame entry with its picture on disk at most PIC_SEC before t"""
    best = None
    for e in frames:
        if e["t"] > t + 0.05:
            break
        if t - e["t"] <= PIC_SEC and _img(p, e["file"]) is not None:
            best = e
    return best


def _mark(p, frames, t, point, head_px):
    """-> "bar" / "name" / None (person_mark at that point on the newest picture), "nopic" without one."""
    from lineage_auto.features.melee_guard import person_mark
    from lineage_auto.vision import party_bars
    from lineage_auto.vision.yolox_mobs import Pt
    e = _pic_before(frames, t, p)
    if e is None:
        return "nopic"
    img = _img(p, e["file"])
    mobs = (e.get("zone") or {}).get("mobs") or []
    foot = None
    for h, m in zip(e.get("hits") or [], mobs):
        if math.dist(h, point) <= MATCH_PX:
            foot = m[1] + (point[1] - h[1])
            break
    return person_mark(Pt(point[0], point[1], foot), party_bars.head_bars(img, e.get("char") or (640, 380)), head_px,
                       1.0, img)


def estimate(key, stall_extra=None):
    """rc13.11.47: ``stall_extra(t, nxt, gap)`` -> the gap after one more rule (tests/rc13_11_47_replay.py)."""
    p = path(key)
    if R45._load(p, "events.jsonl") is None:
        return None
    from lineage_auto.config.models import ScanSettings
    with open(os.path.join(p, "meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    msc, sc = meta.get("scan") or {}, ScanSettings()
    stuck = float(msc.get("approach_stuck_sec") or sc.approach_stuck_sec)
    reach = float(msc.get("melee_reach_px") or sc.melee_reach_px)
    lost = float(msc.get("lock_lost_sec") or sc.lock_lost_sec)
    track = float(msc.get("lock_track_px") or sc.lock_track_px)
    redrag = float(msc.get("redrag_no_hit_sec") or sc.redrag_no_hit_sec)
    head = sc.head_mark_px
    frames = _frames(p)
    ev = sorted(R45._load(p, "events.jsonl"), key=lambda e: e["t"])
    pics = sum(_img(p, e["file"]) is not None for e in frames)
    wrong, dropped = [], []

    def drop(h):
        m = _mark(p, frames, h["t"], h["point"], head)
        if m in ("bar", "name"):
            if h["kind"] == "attack":
                wrong.append((round(h["t"], 1), h["point"]))
                return False
            dropped.append((round(h["t"], 1), h["point"], h["kind"], m))
            return True
        return False

    # Fix 2: approach_stuck / unreachable fights with a monster next to us after approach_stuck_sec
    drags = [e for e in ev if e["kind"] == "drag_chat"]
    switched = {}
    for fe in (e for e in ev if e["kind"] == "fight_end" and e.get("outcome") in ("approach_stuck", "unreachable")):
        a, b = fe["t"] - fe.get("seconds", 0.0), fe["t"]
        t0 = next((d["t"] for d in drags if a - 0.05 <= d["t"] <= b), None)
        anchor = fe.get("anchor")
        if t0 is None or anchor is None or b - t0 < stuck:
            continue
        for e in frames:
            if not (t0 + stuck <= e["t"] <= b):
                continue
            ch = e.get("char") or (640, 380)
            img = _img(p, e["file"])
            for h, m in zip(e.get("hits") or [], (e.get("zone") or {}).get("mobs") or []):
                if not m[2] or math.dist((h[0], m[1]), (anchor[0], anchor[1] + (m[1] - h[1]))) <= 40:
                    continue
                if math.dist((h[0], m[1]), ch) > reach:
                    continue
                if img is not None and _mark(p, frames, e["t"], h, head) in ("bar", "name"):
                    continue
                switched[round(b, 2)] = {"t": round(t0 + stuck, 1), "b": h, "foot_px": round(math.dist((h[0], m[1]), ch)),
                                         "saved_s": round(b - (t0 + stuck), 1)}
                break
            if round(b, 2) in switched:
                break

    gaps = {}

    def stall(t, nxt, ga):
        ga = 0.3 if round(t, 2) in switched else ga
        if stall_extra is not None:
            ga = stall_extra(t, nxt, ga)
        gaps[round(t, 1)] = round(ga, 2)
        return ga

    m = R45.metrics(p)
    m46 = R45.metrics(p, hooks={"drop": drop, "stall": stall})

    # bosung: hit fights that did not end by a death sign
    hits_t = [e["t"] for e in ev if e["kind"] == "exp_tick"]
    melee = [e for e in ev if e["kind"] == "melee_attack"]
    aband = [e for e in ev if e["kind"] == "abandoned_alive"]
    rows = []
    for fe in (e for e in ev if e["kind"] == "fight_end"):
        a, b = fe["t"] - fe.get("seconds", 0.0), fe["t"]
        t0 = next((d["t"] for d in drags if a - 0.05 <= d["t"] <= b), None)
        if t0 is None:
            continue
        mel = next((x for x in melee if t0 - 0.05 <= x["t"] <= b), None)
        # an EXP tick counts once we reached it (melee_attack: feet within melee_reach_px) - 231700 t 33.0 ticked 285 px off
        exp = [x for x in hits_t if mel is not None and max(t0, mel["t"]) <= x <= b]
        stood = mel is not None and (mel.get("dist") or 999) <= MELEE_DIST and b - mel["t"] >= redrag
        hit = bool(exp) or stood
        ab = next((x for x in aband if b < x["t"] <= b + 4.0), None)
        out = fe.get("outcome")
        if not hit or (out in KILLS and ab is None) or out in ("stopped", "town", "char_dead"):
            continue
        anchor = fe.get("anchor") or [0, 0]
        if out in KILLS:
            after = "the same: a death sign was read (the box left near it = another monster / a misread)"
        elif out in ("approach_stuck", "unreachable", "no_hit", "no_sword_lock", "lost", "no_progress"):
            after = "fought on (this exit needs a lock never hit)"
        elif out in ("gone", "cap"):
            detail = str(fe.get("detail") or "")
            if out == "cap" and ("person" in detail or "no_target" in detail):
                after = "cap (person at the lock: no monster)"
            else:
                box = any(math.dist(h, anchor) <= track for e in frames if b - 0.2 <= e["t"] <= b + lost + 0.5
                          for h in e.get("hits") or [])
                after = ("fought on (hit_lost: a box at the lock)" if box else "gone_hit (ground, no box: allowed)")
        else:
            after = out
        rows.append({"t": round(a, 1), "end": round(b, 1), "s": fe.get("seconds"), "outcome": out,
                     "detail": str(fe.get("detail") or "")[:60], "hit_by": "exp" if exp else "melee",
                     "abandoned": bool(ab), "after": after})
    return {"before": m["after"], "after": m46["after"], "dropped": dropped, "wrong_marks": wrong, "pictures": pics,
            "switched": switched, "hit_not_dead": rows, "stalls_before": m["stalls_after"],
            "stalls_after": m46["stalls_after"], "fights": m46["fights"], "fights_before": m["fights"],
            "melee_max": m46["melee_max"], "gaps_after": gaps}


COLS = (("stalls", "khựng > 3 s"), ("stall_s", "khựng (s)"), ("kill_next_p90", "p90 chọn con kế (ms)"),
        ("ground_per_min", "rê ra đất / phút"), ("ground_pct", "rê ra đất % (lúc chọn)"),
        ("non_nearest", "không gần trưởng nhóm nhất"))


def table():
    lines = ["| bản ghi | " + " | ".join(c[1] for c in COLS) + " | rê vào người bỏ | ảnh |",
             "|---|" + "---|" * (len(COLS) + 2)]
    res = {}
    for key in RECORDS:
        m = estimate(key)
        res[key] = m
        if m is None:
            lines.append(f"| {key} | không có trên máy này |" + " |" * (len(COLS) + 1))
            continue
        b, a = m["before"], m["after"]
        lines.append(f"| {key} | " + " | ".join(f"{b[c]} → {a[c]}" for c, _n in COLS)
                     + f" | {len(m['dropped'])} | {m['pictures']} |")
    return "\n".join(lines), res


def hit_table(res):
    lines = ["| bản ghi | trận (t) | dài s | kết thúc (bản ghi) | đã đánh vì | abandoned | .46 |", "|---|---|---|---|---|---|---|"]
    for key, m in res.items():
        for r in (m or {}).get("hit_not_dead", []):
            lines.append(f"| {key} | {r['t']} | {r['s']} | {r['outcome']} {r['detail']} | {r['hit_by']} | "
                         f"{'có' if r['abandoned'] else ''} | {r['after']} |")
    return "\n".join(lines)


if __name__ == "__main__":
    text, res = table()
    print(text)
    print()
    print(hit_table(res))
    for key, m in res.items():
        if m:
            print(f"{key}: stalls {m['stalls_before']} -> {m['stalls_after']}; Fix 2 switches {m['switched']}; "
                  f"wrong marks {m['wrong_marks']}")
