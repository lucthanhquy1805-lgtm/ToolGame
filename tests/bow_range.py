"""rc12.5 item A4: the elf's real bow reach from recorded hunts - per fight, the distance at the first hand click
and whether the character walked (range_walk / brake) or the monster died where it stood.

Run: python tests/bow_range.py [<record dir> ...]   (default: the rc12.4 elf records of m6TSP63T)
Prints one row per 50 px band: fights, walked, killed. A band past which EVERY fight walks would be the real reach.
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = sorted(glob.glob(os.path.join(ROOT, "records_game", "m6TSP63T", "20261130_02*_hunt")))
WALKED = ("range_walk", "brake")
KILLED = ("chat_kill", "corpse_cursor")
BAND = 50


def fights(record):
    """[(px at the first click, outcome)] of one record's hand fights."""
    path = os.path.join(record, "events.jsonl")
    if not os.path.exists(path):
        return []
    out, start = [], None
    for line in open(path, encoding="utf-8"):
        e = json.loads(line)
        if e.get("kind") == "melee_attack":
            start = e["dist"]
        elif e.get("kind") == "fight_end":
            if start is not None:
                out.append((start, e["outcome"]))
            start = None
    return out


def table(records):
    """{band start px: [fights, walked, killed]} and the farthest kill without a walk."""
    rows, far_kill = {}, 0
    for rec in records:
        for px, outcome in fights(rec):
            row = rows.setdefault(px // BAND * BAND, [0, 0, 0])
            row[0] += 1
            row[1] += outcome in WALKED
            row[2] += outcome in KILLED
            if outcome in KILLED:
                far_kill = max(far_kill, px)
    return rows, far_kill


def real_reach(rows):
    """The smallest band start from which every fight farther out walked (None = no such band)."""
    bands = sorted(rows)
    for b in bands:
        if all(rows[c][1] == rows[c][0] for c in bands if c >= b):
            return b
    return None


def main(args):
    records = args or DEFAULT
    rows, far_kill = table(records)
    print(f"{len(records)} records")
    print(" px band   fights walked killed")
    for b in sorted(rows):
        n, w, k = rows[b]
        print(f"{b:4d}-{b + BAND - 1:<4d} {n:6d} {w:6d} {k:6d}")
    x = real_reach(rows)
    print(f"farthest kill without a walk: {far_kill} px; every fight walked from: {x if x is not None else 'none'}")
    return rows, far_kill, x


if __name__ == "__main__":
    main(sys.argv[1:])
