"""rc13.11.44 (PLAN multi-PC bước 1): how much every reader loses when the game runs in a ~956x717 window and the bot
scales its picture back to 1280x960 (the virtual frame).

On real 1280x960 hunt frames: original / shrunk to 956x717 with INTER_AREA (what the game does) and scaled up again
with linear / cubic. Compared with the original: the monster detector (boxes, IoU >= 0.5 matches, conf) at the map's
conf (detect_conf 0) and at 0.01, the HUD numbers, the party panel, the chat lines, the EXP tick, the minimap, the map
name, the crown (screen + minimap). Writes the tables to docs/MULTI_PC_BUOC1.md (--doc) and prints them.

    python tests/multi_pc_buoc1.py [--n 120] [--doc]

Frames are not committed: dist/20261216_125250_hunt.zip and records_game/mG1RN30H/rc131141_1216_0020/20261216_021539_hunt
on the build PC; a missing one is skipped. The cap_out pictures of the real 954 / 956 windows are read too.
"""
import argparse
import glob
import io
import json
import math
import os
import sys
import zipfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto import hunt_maps, monsters  # noqa: E402
from lineage_auto.vision import exp_watch, minimap, party_bars, party_minimap, party_screen, yolox_mobs  # noqa: E402
from lineage_auto.vision.geometry import char_anchor  # noqa: E402
from lineage_auto.vision.hud_numbers import HudNumberReader  # noqa: E402
from lineage_auto.vision.map_name import MapNameReader  # noqa: E402
from lineage_auto.vision.name_reader import NameReader  # noqa: E402

SMALL = (956, 717)
REC_ZIP = os.path.join(ROOT, "dist", "20261216_125250_hunt.zip")
REC_DIR = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131141_1216_0020", "20261216_021539_hunt")
CAP_GLOB = r"C:\Tool\cap_test\cap_out_*\r*_w*_bitblt.jpg"
VERSIONS = ("orig", "linear", "cubic")


def small_window(img, interp):
    """The game's own shrink to the small window, then the bot's scale back to 1280x960."""
    small = cv2.resize(img, SMALL, interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (img.shape[1], img.shape[0]), interpolation=interp)


def versions(img):
    return {"orig": img, "linear": small_window(img, cv2.INTER_LINEAR), "cubic": small_window(img, cv2.INTER_CUBIC)}


def load_frames(n):
    """[(record, name, bgr)] - every k-th regular frame so ``n`` per record."""
    out = []
    if os.path.exists(REC_ZIP):
        with zipfile.ZipFile(REC_ZIP) as z:
            names = sorted(f for f in z.namelist() if f.startswith("f_") and f.endswith(".jpg"))
            meta = json.loads(z.read("meta.json").decode("utf-8"))
            step = max(1, len(names) // n)
            for f in names[::step][:n]:
                img = cv2.imdecode(np.frombuffer(z.read(f), np.uint8), cv2.IMREAD_COLOR)
                out.append(("125250", f, img, meta))
    if os.path.isdir(REC_DIR):
        meta = json.load(open(os.path.join(REC_DIR, "meta.json"), encoding="utf-8"))
        for f in sorted(glob.glob(os.path.join(REC_DIR, "f_*.jpg")))[:n]:
            out.append(("021539", os.path.basename(f), cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR), meta))
    return [o for o in out if o[2] is not None and o[2].shape[:2] == (960, 1280)]


def boxes(img, map_key, size, conf):
    """[(x1, y1, x2, y2, score)] in frame px - yolox_mobs.detect's own pipeline, boxes kept."""
    sess = yolox_mobs.ensure_session(map_key, size)
    size = yolox_mobs.session_size(sess)
    hunt = hunt_maps.get(map_key)
    canvas, scale, _dx, _dy = yolox_mobs.letterbox(yolox_mobs._blank_play_hud(img), size)
    if hunt.channels == "rgb":
        canvas = canvas[:, :, ::-1]
    pred = sess.run(None, {sess.get_inputs()[0].name: np.ascontiguousarray(canvas.transpose(2, 0, 1)[None],
                                                                            dtype=np.float32)})[0]
    rows = np.asarray(pred, np.float32).reshape(-1, pred.shape[-1])
    score = rows[:, 4] * rows[:, 5]
    keep = (np.argmax(rows[:, 5:], axis=1) == 0) & (score >= conf)
    rows, score = rows[keep], score[keep]
    if not len(rows):
        return []
    xywh = np.stack([rows[:, 0] - rows[:, 2] / 2, rows[:, 1] - rows[:, 3] / 2, rows[:, 2], rows[:, 3]], 1)
    idx = np.array(cv2.dnn.NMSBoxes(xywh.tolist(), score.tolist(), conf, yolox_mobs.DETECT_NMS_IOU)).reshape(-1)
    return [(*(xywh[i, :2] / scale), *((xywh[i, :2] + xywh[i, 2:]) / scale), float(score[i])) for i in idx]


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max(1e-6, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def matched(ref, got):
    """Greedy IoU >= 0.5 pairs [(ref score, got score)]."""
    pairs, used = [], set()
    for r in sorted(ref, key=lambda b: -b[4]):
        best, bi = 0.5, None
        for i, g in enumerate(got):
            if i not in used and iou(r, g) >= best:
                best, bi = iou(r, g), i
        if bi is not None:
            used.add(bi)
            pairs.append((r[4], got[bi][4]))
    return pairs


def pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def detector_table(frames):
    rows = []
    for conf_name in ("map", "0.01"):
        acc = {v: {"boxes": 0, "match": 0, "ref": 0, "dconf": []} for v in VERSIONS}
        for _rec, _f, img, meta in frames:
            mk, size = meta["hunt_map"], int(meta["scan"].get("input_size") or 640)
            conf = float(meta.get("conf") or hunt_maps.get(mk).conf) if conf_name == "map" else 0.01
            vs = versions(img)
            ref = boxes(vs["orig"], mk, size, conf)
            for v in VERSIONS:
                got = ref if v == "orig" else boxes(vs[v], mk, size, conf)
                pairs = matched(ref, got)
                a = acc[v]
                a["boxes"] += len(got)
                a["ref"] += len(ref)
                a["match"] += len(pairs)
                a["dconf"] += [g - r for r, g in pairs]
        for v in VERSIONS:
            a = acc[v]
            d = sorted(a["dconf"])
            rows.append((conf_name, v, a["boxes"], round(a["boxes"] / max(1, len(frames)), 2), pct(a["match"], a["ref"]),
                         round(float(np.median(d)), 3) if d else None, round(d[len(d) // 10], 3) if d else None))
    return rows


def reader_table(frames):
    hud, names, kill_lines = HudNumberReader(), MapNameReader(), {}
    stats = {v: {k: [0, 0] for k in ("hud", "party_rows", "party_hp", "chat_lines", "chat_names", "exp_tick",
                                     "minimap", "map_name", "crown_screen", "crown_minimap")}
             for v in VERSIONS}
    exp = {v: exp_watch.ExpWatch() for v in VERSIONS}
    walk_iou = {v: [] for v in VERSIONS}
    for _rec, _f, img, meta in frames:
        zone = monsters.for_real_map(meta.get("real_map")) or monsters.for_hunt_map(meta["hunt_map"])
        key = getattr(zone, "key", None)
        if key not in kill_lines:
            kill_lines[key] = NameReader(zone, "chat") if zone is not None else None
        chat = kill_lines[key]
        vs = versions(img)
        char = char_anchor(1280, 960)
        ref = {}
        for v in VERSIONS:
            f = vs[v]
            got = {
                "hud": hud.read(f),
                "party": party_bars.read_panel(f),
                "chat": [n for _m, n in chat.chat_lines(f)] if chat is not None and chat.available else None,
                "exp": exp[v].observe(exp_watch.crop(f)),
                "mm": minimap.read(f),
                "map": names.read(f)[0] if names.available else None,
                "crown_s": party_screen.find(f, char),
                "crown_m": party_minimap.read(f),
            }
            if v == "orig":
                ref = got
            s = stats[v]

            def same(k, ok):
                s[k][0] += bool(ok)
                s[k][1] += 1
            same("hud", got["hud"] == ref["hud"])
            pr, rr = got["party"] or [], ref["party"] or []
            same("party_rows", len(pr) == len(rr))
            for a, b in zip(pr, rr):
                same("party_hp", abs((a.get("hp") or 0) - (b.get("hp") or 0)) <= 2)
            if got["chat"] is not None:
                same("chat_lines", len(got["chat"]) == len(ref["chat"]))
                same("chat_names", got["chat"] == ref["chat"])
            same("exp_tick", got["exp"] == ref["exp"])
            same("minimap", (got["mm"] is None) == (ref["mm"] is None))
            if got["mm"] is not None and ref["mm"] is not None and got["mm"].walk.shape == ref["mm"].walk.shape:
                a, b = got["mm"].walk, ref["mm"].walk
                walk_iou[v].append((a & b).sum() / max(1, (a | b).sum()))
            same("map_name", got["map"] == ref["map"])
            same("crown_screen", (got["crown_s"] is None and ref["crown_s"] is None) or (
                got["crown_s"] is not None and ref["crown_s"] is not None
                and math.dist(got["crown_s"][:2], ref["crown_s"][:2]) <= 6))
            same("crown_minimap", (got["crown_m"] is None and ref["crown_m"] is None) or (
                got["crown_m"] is not None and ref["crown_m"] is not None
                and math.dist(got["crown_m"][:2], ref["crown_m"][:2]) <= 2))
    rows = []
    for k in stats["orig"]:
        rows.append((k, *[pct(*stats[v][k]) for v in VERSIONS], stats["orig"][k][1]))
    rows.append(("minimap_walk_iou", *[round(float(np.mean(walk_iou[v])) * 100, 1) if walk_iou[v] else None
                                       for v in VERSIONS], len(walk_iou["orig"])))
    return rows


def cap_out():
    """The real 954 / 956 windows (G1RN30H 16/12): HUD + party after the scale to 1280x960, one row per window and
    upscale: pictures, distinct HUD reads, party rows / HP read."""
    hud, acc = HudNumberReader(), {}
    for f in sorted(glob.glob(CAP_GLOB)):
        img = cv2.imread(f)
        if img is None or img.shape[1] > 1000:
            continue  # the first run's windows were 1271 / 1266 wide
        for name, interp in (("linear", cv2.INTER_LINEAR), ("cubic", cv2.INTER_CUBIC)):
            big = cv2.resize(img, (1280, 960), interpolation=interp)
            rows = party_bars.read_panel(big) or []
            a = acc.setdefault((f"{img.shape[1]}x{img.shape[0]}", name), {"n": 0, "hud": set(), "party": set()})
            a["n"] += 1
            a["hud"].add(str(hud.read(big)))
            a["party"].add(str([(r.get("hp"), bool(r.get("sig") is not None)) for r in rows]))
    return [(k[0], k[1], a["n"], " / ".join(sorted(a["hud"])), " / ".join(sorted(a["party"]))) for k, a in acc.items()]


def md_table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join("-" if c is None else str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=120, help="frames per record")
    ap.add_argument("--doc", action="store_true", help="write the tables into docs/MULTI_PC_BUOC1.md")
    a = ap.parse_args()
    frames = load_frames(a.n)
    if not frames:
        print("no frames on this PC: skipped")
        return 0
    recs = sorted({r for r, *_ in frames})
    print(f"{len(frames)} frames from {recs}")
    det = detector_table(frames)
    rd = reader_table(frames)
    cap = cap_out()
    out = io.StringIO()
    out.write(f"Frames: {len(frames)} ({', '.join(f'{r}: {sum(1 for x in frames if x[0] == r)}' for r in recs)}), "
              f"game shrink {SMALL[0]}x{SMALL[1]} INTER_AREA.\n\n### Detector\n\n")
    out.write(md_table(("conf", "picture", "boxes", "boxes/frame", "match IoU>=0.5 %", "Δconf p50", "Δconf p10"), det))
    out.write("\n\n### Readers (% of frames that read the same as the original)\n\n")
    out.write(md_table(("reader", *VERSIONS, "n"), rd))
    out.write("\n\n### cap_out (the real windows)\n\n")
    out.write(md_table(("client", "upscale", "pictures", "HUD reads", "party rows (hp, name sig)"), cap))
    text = out.getvalue()
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    if a.doc:
        path = os.path.join(ROOT, "docs", "MULTI_PC_BUOC1.md")
        doc = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        start, end = "<!-- measure:start -->", "<!-- measure:end -->"
        if start in doc and end in doc:
            doc = doc[:doc.index(start) + len(start)] + "\n" + text + "\n" + doc[doc.index(end):]
        else:
            doc += f"\n{start}\n{text}\n{end}\n"
        open(path, "w", encoding="utf-8").write(doc)
        print(f"written {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
