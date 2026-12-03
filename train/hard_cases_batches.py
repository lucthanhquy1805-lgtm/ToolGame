"""orc_v5 step 2: split the hard cases still to review (train/hard_cases_prep.py output) into ~15 min batches.

Usage:  python train/hard_cases_batches.py [--work records_game/hard_cases/work/all] [--zip DESKTOP-6TSP63T_20261203.zip]
                                           [--size 100]
Order (prompt_train_pirate_orcv5 B.2): the given zip's cases first, then (1) night, (2) missed_near / ring hits,
(3) negative (a member / corpse hovered as a monster), (4) the rest; in time order inside a group. Writes
<work>/batches/<machine>_bNN.txt (one frame name a line) and prints the label_tool command of each batch:
    python tests/label_tool.py <work>/<machine> --review --only <work>/batches/<machine>_bNN.txt
Every batch saves into the machine's own labels.json (label_tool --only), so nothing has to be merged.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "train"))

from hard_cases_prep import AUTO_SEC, REVIEW_SEC  # noqa: E402

GROUPS = ("night", "ring", "negative", "rest")


def group_of(e):
    hc = e.get("hc") or {}
    if e.get("night"):
        return 0
    if hc.get("kind") in ("ring", "missed_near", "ring_hit"):
        return 1
    if hc.get("kind") == "negative":
        return 2
    return 3


def plan(images, zip_name, size):
    """[[names]] batches of the todo frames, in review order."""
    todo = [(n, e) for n, e in images.items() if e.get("todo", True) and e.get("split")]
    todo.sort(key=lambda t: ((t[1].get("hc") or {}).get("zip") != zip_name, group_of(t[1]), t[0]))
    names = [n for n, _e in todo]
    return [names[i:i + size] for i in range(0, len(names), size)]


def minutes(images, names):
    auto = sum(1 for n in names if (images[n].get("hc") or {}).get("status") == "auto"
               and images[n].get("split") == "train")
    rest = len(names) - auto
    return [(auto * AUTO_SEC[i] + rest * REVIEW_SEC[i]) / 60 for i in (0, 1)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--work", default=os.path.join(ROOT, "records_game", "hard_cases", "work", "all"))
    p.add_argument("--zip", default="DESKTOP-6TSP63T_20261203.zip")
    p.add_argument("--size", type=int, default=100)
    a = p.parse_args()
    out_dir = os.path.join(a.work, "batches")
    os.makedirs(out_dir, exist_ok=True)
    for machine in sorted(os.listdir(a.work)):
        path = os.path.join(a.work, machine, "labels.json")
        if not os.path.isfile(path):
            continue
        images = json.load(open(path, encoding="utf-8"))["images"]
        batches = plan(images, a.zip, a.size)
        print(f"\n{machine}: {sum(map(len, batches))} frames to review in {len(batches)} batches")
        for i, names in enumerate(batches, 1):
            f = os.path.join(out_dir, f"{machine}_b{i:02d}.txt")
            open(f, "w", encoding="utf-8").write("\n".join(names) + "\n")
            kinds = [GROUPS[group_of(images[n])] for n in names]
            new = sum(1 for n in names if (images[n].get("hc") or {}).get("zip") == a.zip)
            lo, hi = minutes(images, names)
            mix = ", ".join(f"{g} {kinds.count(g)}" for g in GROUPS if kinds.count(g))
            print(f"  b{i:02d}: {len(names)} ({mix}; {new} from {a.zip}; test {sum(images[n]['split'] == 'test' for n in names)})"
                  f" ~{lo:.0f}-{hi:.0f} min")
            print(f"       python tests/label_tool.py {os.path.relpath(os.path.join(a.work, machine), ROOT)} --review "
                  f"--only {os.path.relpath(f, ROOT)}")


if __name__ == "__main__":
    main()
