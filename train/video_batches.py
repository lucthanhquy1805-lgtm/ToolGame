"""rc13.3: frames cut from a customer video -> review batches for tests/prelabel.py + tests/label_tool.py --review.

Usage:  python train/video_batches.py <frames dir> --map "<real map>" [--per 115]
Copies f_*.jpg into <frames dir>_b1, _b2, ... (``--per`` frames each, in time order) and writes a labels.json per
batch with every frame's zone, which prelabel needs (a recording gets it from tests/analyze_records.py). A batch
that already has a labels.json is left alone (review work is never overwritten). docs/TRAINING.md 6.11.
"""
import argparse
import glob
import json
import os
import shutil


def make(src, real_map, per=115):
    files = sorted(glob.glob(os.path.join(src, "f_*.jpg")))
    n = max(1, round(len(files) / per))
    out = []
    for i in range(n):
        part = files[i * len(files) // n:(i + 1) * len(files) // n]
        dst = f"{os.path.normpath(src)}_b{i + 1}"
        out.append((dst, len(part)))
        labels = os.path.join(dst, "labels.json")
        if os.path.exists(labels):
            continue
        os.makedirs(dst, exist_ok=True)
        for f in part:
            shutil.copy2(f, dst)
        images = {os.path.basename(f): {"map": real_map, "night": False, "monster": [], "boxes": [], "ignore": [],
                                        "todo": True} for f in part}
        with open(labels, "w", encoding="utf-8") as fh:
            json.dump({"_doc": f"rc13.3 video frames {os.path.basename(src)} batch {i + 1}/{n}", "images": images},
                      fh, ensure_ascii=False, indent=1)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("--map", required=True)
    ap.add_argument("--per", type=int, default=115)
    args = ap.parse_args()
    for dst, k in make(args.src, args.map, args.per):
        print(f"{dst}: {k} frames")


if __name__ == "__main__":
    main()
