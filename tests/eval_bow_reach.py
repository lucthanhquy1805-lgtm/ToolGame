"""rc13.11.8 B1: the bow's real reach by direction, from the kills of old recordings.

Every fight_end that ended in a kill with a hand attack (bow records: class elf, weapon bow, or a set reach past a
sword's) gives the anchor's (dx, dy) from the character (640, 380 at 1280x960). Per 8 screen sectors
(targeting.sector) it prints n / max / p90 screen px; the max of each sector is targeting.SECTOR_DEFAULT.

    python tests/eval_bow_reach.py [records_game ...]
"""
import glob
import json
import math
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lineage_auto.features import targeting  # noqa: E402
from lineage_auto.runtime.hunt_metrics import KILL_ENDS  # noqa: E402

CHAR = (640, 380)


def _read(path, name):
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            hit = next((n for n in z.namelist() if n.endswith(name)), None)
            return z.read(hit).decode("utf8") if hit else None
    p = os.path.join(path, name)
    return open(p, encoding="utf8").read() if os.path.exists(p) else None


def _bow(meta):
    rng = meta.get("attack_range") or {}
    return (meta.get("class") == "elf" or meta.get("weapon") == "bow"
            or (rng.get("px") or 0) > targeting.SWORD_MAX_PX)


def kills(roots):
    seen = set()
    for root in roots:
        for path in sorted(glob.glob(os.path.join(root, "**", "*_hunt*"), recursive=True)):
            stamp = os.path.basename(path).replace(".zip", "")
            if stamp in seen or not (path.endswith(".zip") or os.path.isdir(path)):
                continue
            try:
                meta, ev = _read(path, "meta.json"), _read(path, "events.jsonl")
            except (OSError, zipfile.BadZipFile, KeyError):
                continue
            if not meta or not ev:
                continue
            seen.add(stamp)
            meta = json.loads(meta)
            w = (meta.get("window") or [1280])[0] or 1280
            if not _bow(meta):
                continue
            for line in ev.splitlines():
                e = json.loads(line) if line.strip() else {}
                if e.get("kind") == "fight_end" and e.get("outcome") in KILL_ENDS and e.get("anchor") and not e.get("melee"):
                    f = 1280.0 / w
                    yield stamp, (e["anchor"][0] * f - CHAR[0], e["anchor"][1] * f - CHAR[1])


def table(points):
    out = {}
    for dx, dy in points:
        out.setdefault(targeting.sector((dx, dy)), []).append(math.hypot(dx, dy))
    return {s: (len(v), round(max(v)), round(sorted(v)[int(0.9 * (len(v) - 1))])) for s, v in sorted(out.items())}


def main(argv):
    roots = argv or [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "records_game")]
    pts = list(kills(roots))
    print(f"{len({s for s, _p in pts})} bow records, {len(pts)} kills")
    print("sector   n   max   p90   default")
    for s, (n, mx, p90) in table([p for _s, p in pts]).items():
        print(f"{targeting.SECTORS[s]:>6} {n:4d} {mx:5d} {p90:5d}   {targeting.SECTOR_DEFAULT[s]}")


if __name__ == "__main__":
    main(sys.argv[1:])
