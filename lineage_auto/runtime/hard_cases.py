"""PLAN 0.46 / 5: frames where the cursor (or a kill line) proves a monster the detector has no box for.

Written to records/hard_cases/ whatever the recording setting says - it is the training set for the next
model, and the user may hunt with recording off for days. Each case is one JPEG plus:
  * <name>.txt      YOLO label, one box of HC_BOX_W x HC_BOX_H around the point (an ESTIMATE, see below)
  * hard_cases.jsonl one line of context per case
  * labels.json      the same case in the format tests/label_tool.py reads, with todo=true

The box size is the median of the 3100 hand-labelled boxes of the existing recordings (57 x 95 px at
1280x960). It is good enough to review and fix in the label tool, and NOT good enough to train on blindly.
"""
import json
import os
import time

import cv2
import numpy as np

from .. import app_paths
from ..vision.name_reader import is_night_frame

HARD_DIR = "hard_cases"
JPEG_QUALITY = 92
# Estimated monster box around the cursor point (median of the hand labels). Review before training.
HC_BOX_W = 57
HC_BOX_H = 95
# The user's cap, oldest deleted first. Giai đoạn A (29/11): 500 / 200 MB was full on both game PCs
# (~0.55 MB a picture -> ~360 kept) -> 2000 / 1 GB, the tool warns from WARN_SHARE.
MAX_N = 2000
NEG_MAX = 300  # rc13.8: negative cases (a box the hover disproved) saved per hunt
MAX_MB = 1024
WARN_SHARE = 0.8
# The same spot within this many seconds / pixels is the same monster, not a new case.
DEDUPE_SEC = 2.0
DEDUPE_PX = 48
# Giai đoạn A: a NEAR duplicate (any time later) = the same scene (64-bit dHash of the frame <= DHASH_SAME bits)
# AND the same point AND the same picture around it (mean gray diff <= PATCH_SAME) - G1RN30H stood still and
# saved one monster 46 % of the time (29/11 zip). Same rule as train/hard_cases_prep.py.
DHASH_SAME = 6
PATCH_SAME = 15.0
NEAR_KEEP_N = 50


def dhash(img):
    small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (9, 8), interpolation=cv2.INTER_AREA)
    return int(np.packbits((small[:, 1:] > small[:, :-1]).flatten()).view(">u8")[0])


def patch(img, point):
    """Gray crop where the hovered monster stands (above the mouse tip), 24x30."""
    x, y = int(point[0]), int(point[1])
    g = cv2.copyMakeBorder(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 100, 100, 100, 100, cv2.BORDER_CONSTANT)
    return cv2.resize(g[y + 20:y + 140, x + 52:x + 148], (24, 30), interpolation=cv2.INTER_AREA).astype(np.float32)


def hard_dir(root=None):
    from .recorder import records_root
    return os.path.join(root or records_root(), HARD_DIR)


def yolo_line(point, w, h, cls=0):
    """YOLO label line for the estimated box around ``point``, clamped to the picture."""
    x0 = max(0.0, min(point[0] - HC_BOX_W / 2, w - HC_BOX_W))
    y0 = max(0.0, min(point[1] - HC_BOX_H / 2, h - HC_BOX_H))
    bw, bh = min(HC_BOX_W, w), min(HC_BOX_H, h)
    return f"{cls} {(x0 + bw / 2) / w:.6f} {(y0 + bh / 2) / h:.6f} {bw / w:.6f} {bh / h:.6f}"


def box_of(point, w, h):
    """The estimated box as label_tool stores it: [x0, y0, x1, y1]."""
    x0 = int(max(0, min(point[0] - HC_BOX_W // 2, w - HC_BOX_W)))
    y0 = int(max(0, min(point[1] - HC_BOX_H // 2, h - HC_BOX_H)))
    return [x0, y0, x0 + min(HC_BOX_W, w), y0 + min(HC_BOX_H, h)]


class HardCases:
    """One folder for every hunt, with a cap. Never raises into the hunt loop."""

    def __init__(self, root=None, clock=time.time):
        self.dir = hard_dir(root)
        self.clock = clock
        self.saved = 0
        self.near_dups = 0
        self._last = []  # [(t, point)] of the recent cases, for the dedupe
        self._kept = []  # [(point, dhash, patch)] of the last NEAR_KEEP_N cases (near duplicates)
        self.usage = self._usage()

    def _usage(self):
        """(pictures, MB) in the folder."""
        try:
            sizes = [e.stat().st_size for e in os.scandir(self.dir) if e.name.endswith(".jpg")]
        except OSError:
            return 0, 0.0
        return len(sizes), sum(sizes) / 1024 / 1024

    def nearly_full(self):
        """Giai đoạn A: past WARN_SHARE of the cap (the oldest cases are about to be deleted) -> UI warning."""
        n, mb = self.usage
        return n >= WARN_SHARE * MAX_N or mb >= WARN_SHARE * MAX_MB

    def _near_dup(self, frame, point):
        h, p = dhash(frame), patch(frame, point)
        dup = any(abs(k[0][0] - point[0]) <= DEDUPE_PX and abs(k[0][1] - point[1]) <= DEDUPE_PX
                  and bin(h ^ k[1]).count("1") <= DHASH_SAME and float(np.abs(p - k[2]).mean()) <= PATCH_SAME
                  for k in self._kept)
        if not dup:
            self._kept = (self._kept + [(point, h, p)])[-NEAR_KEEP_N:]
        return dup

    def _recent(self, point):
        now = self.clock()
        self._last = [(t, p) for t, p in self._last if now - t <= DEDUPE_SEC]
        return any(abs(p[0] - point[0]) <= DEDUPE_PX and abs(p[1] - point[1]) <= DEDUPE_PX
                   for _t, p in self._last)

    def _prune(self):
        """Keep at most MAX_N pictures and MAX_MB, oldest first; a dropped picture loses its label too."""
        try:
            files = sorted((e.stat().st_mtime, e.stat().st_size, e.name)
                           for e in os.scandir(self.dir) if e.name.endswith(".jpg"))
        except OSError:
            return
        total = sum(size for _t, size, _n in files)
        self.usage = (len(files), total / 1024 / 1024)
        labels = self._labels()
        changed = False
        while files and (len(files) > MAX_N or total > MAX_MB * 1024 * 1024):
            _t, size, name = files.pop(0)
            for path in (os.path.join(self.dir, name), os.path.join(self.dir, name[:-4] + ".txt")):
                try:
                    os.remove(path)
                except OSError:
                    pass
            total -= size
            changed = labels.pop(name, None) is not None or changed
        if changed:
            self._save_labels(labels)
        self.usage = (len(files), total / 1024 / 1024)

    def _labels_path(self):
        return os.path.join(self.dir, "labels.json")

    def _labels(self):
        try:
            with open(self._labels_path(), encoding="utf-8") as fh:
                return (json.load(fh) or {}).get("images") or {}
        except (OSError, ValueError):
            return {}

    def _save_labels(self, images):
        data = {"_doc": "PLAN 0.46 hard cases: boxes are ESTIMATES around a cursor hit - review with "
                         "tests/label_tool.py before training", "images": images}
        with open(self._labels_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)

    def save(self, frame, point, kind="cursor", src="", map_key="", extra=None):
        """Write one hard case. Returns its path, or None when it was skipped."""
        if frame is None or getattr(frame, "size", 0) == 0 or self._recent(point):
            return None
        if self._near_dup(frame, point):
            self.near_dups += 1
            return None
        os.makedirs(self.dir, exist_ok=True)
        h, w = frame.shape[:2]
        name = f"hc_{time.strftime('%Y%m%d_%H%M%S')}_{self.saved % 1000:03d}.jpg"
        path = os.path.join(self.dir, name)
        if not cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]):
            return None
        point = (int(point[0]), int(point[1]))
        night = bool(is_night_frame(frame))
        # rc12.1: a "phantom" is the cursor saying "attack" on nothing - no monster box, kept only for review
        # rc13.8: a negative has no box; rc13.9: missed_near = the point is OUR character (the monster is unknown)
        monster = [] if kind in ("phantom", "negative", "missed_near") else [point]
        if kind == "missed_near":  # rc13.9: the 300x300 crop around the character to label (a box, not a 2nd .jpg:
            extra = dict(extra or {}, crop=[max(0, point[0] - 150), max(0, point[1] - 150), 300, 300])  # prep reads *.jpg)
        with open(path[:-4] + ".txt", "w", encoding="utf-8") as fh:
            fh.write("".join(yolo_line(p, w, h) + "\n" for p in monster))
        with open(os.path.join(self.dir, "hard_cases.jsonl"), "a", encoding="utf-8") as fh:
            row = {"t": round(self.clock(), 2), "file": name, "point": list(point), "kind": kind, "src": src,
                   "map": map_key, "night": night}
            row.update(extra or {})
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        images = self._labels()
        images[name] = {"night": night, "map": map_key, "monster": [list(p) for p in monster],
                        "monster_names": [], "boxes": [box_of(p, w, h) for p in monster], "ignore": [], "todo": True}
        self._save_labels(images)
        self._last.append((self.clock(), point))
        self.saved += 1
        self._prune()
        return path


def stats(root=None):
    """(n, mb, by map, by day/night, reviewed) of the stored hard cases - for the UI and the export zip."""
    folder = hard_dir(root)
    out = {"n": 0, "mb": 0.0, "by_map": {}, "night": 0, "day": 0, "todo": 0, "reviewed": 0, "dir": folder}
    try:
        files = [e for e in os.scandir(folder) if e.name.endswith(".jpg")]
    except OSError:
        return out
    out["n"] = len(files)
    out["mb"] = round(sum(e.stat().st_size for e in files) / (1024 * 1024), 1)
    try:
        with open(os.path.join(folder, "labels.json"), encoding="utf-8") as fh:
            images = (json.load(fh) or {}).get("images") or {}
    except (OSError, ValueError):
        images = {}
    for name, lab in images.items():
        key = lab.get("map") or "?"
        out["by_map"][key] = out["by_map"].get(key, 0) + 1
        out["night" if lab.get("night") else "day"] += 1
        out["todo" if lab.get("todo") else "reviewed"] += 1
    return out


def export_zip(root=None, out_path=None):
    """Zip the whole hard_cases folder plus its stats. Returns (zip path, stats) or (None, stats)."""
    import zipfile
    info = stats(root)
    folder = info["dir"]
    if not info["n"]:
        return None, info
    out_path = out_path or os.path.join(root or app_paths.data_path("records"),
                                        f"hard_cases_{time.strftime('%Y%m%d_%H%M%S')}.zip")
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for entry in sorted(os.scandir(folder), key=lambda e: e.name):
            if entry.is_file():
                zf.write(entry.path, entry.name)
        zf.writestr("stats.json", json.dumps(info, ensure_ascii=False, indent=1))
    return out_path, info


def export_and_clean(root=None, out_path=None):
    """rc13.11.12 (Data tab "Export & clean": 2000/2000 pictures, 1023/1024 MB): export_zip, then delete exactly the
    files that went into the zip (read back from it first). Returns (zip path, stats, pictures deleted)."""
    import zipfile
    archive, info = export_zip(root, out_path)
    if archive is None:
        return None, info, 0
    with zipfile.ZipFile(archive) as zf:
        if zf.testzip() is not None:
            raise OSError(f"{archive}: zip check failed, nothing deleted")
        names = [n for n in zf.namelist() if n != "stats.json"]
    gone = 0
    for name in names:
        try:
            os.remove(os.path.join(info["dir"], name))
            gone += name.endswith(".jpg")
        except OSError:
            pass
    return archive, info, gone
