"""rc13.11.14: names that look alike (매드 / 하이 / 헤비 리자드맨, 맘보토끼 / 맘보토끼졸개), export drops boxes on the painted HUD.

Usage: python tests/test_rc13_11_14.py   (pictures: tests/data/lizard_names, real hover names of the 06/12 videos + 061327)
"""
import glob
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
sys.stdout.reconfigure(encoding="utf-8")

from build_name_templates import native  # noqa: E402
from lineage_auto import monsters  # noqa: E402
from lineage_auto.vision.name_reader import NameReader  # noqa: E402

KINDS = {"mad": "매드 리자드맨", "high": "하이 리자드맨", "heavy": "헤비 리자드맨"}
PICS = os.path.join(ROOT, "tests", "data", "lizard_names")


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def frame_of(crop):
    f = np.full((960, 1280, 3), 110, np.uint8)
    f[300:300 + crop.shape[0], 500:500 + crop.shape[1]] = crop
    return f


def read(reader, crop):
    hit = reader.read_near(frame_of(crop), (635, 390))
    return hit and hit["name"]


def files(kind):
    return sorted(glob.glob(os.path.join(PICS, f"{kind}_*.jpg")))


def test_lizards():
    reader = NameReader(monsters.for_real_map("해적섬"))
    for kind, name in KINDS.items():
        got = [read(reader, cv2.imread(f)) for f in files(kind)]
        check(len(got) >= 3 and all(g == name for g in got), f"{name}: {got.count(name)}/{len(got)} real pictures")


def test_lizards_unseen():
    """Templates from every second picture read the pictures they were not made of."""
    reader = NameReader(monsters.for_real_map("해적섬"))
    reader._native = [(name, f"{k}_lizardman", native([cv2.imread(f) for f in files(k)[::2]]).astype(np.float32) / 255)
                      for k, name in KINDS.items()]
    for kind, name in KINDS.items():
        got = [read(reader, cv2.imread(f)) for f in files(kind)[1::2]]
        check(all(g == name for g in got), f"{name}: {got.count(name)}/{len(got)} pictures the template never saw")


def test_unsure_is_the_group():
    reader = NameReader(monsters.for_real_map("해적섬"))
    crop = cv2.imread(files("mad")[2])
    hit = reader.read_near(frame_of(crop), (635, 390))
    x0, y0, x1, y1 = hit["box"]
    crop[y0 - 302:y1 - 298, x0 - 502:x0 - 500 + int((x1 - x0) * 0.36)] = 60  # the first word is covered
    got = read(reader, crop)
    check(got not in KINDS.values(), f"first word covered -> no guess ({got})")


def test_longer_name():
    """맘보토끼 is the start of 맘보토끼졸개. No picture of either exists: the first 2/3 of a real name stands for the short one."""
    reader = NameReader(monsters.for_real_map("해적섬"))
    full = next(t for n, _c, t in reader._native if n == KINDS["heavy"])
    cut = int(full.shape[1] * 0.64)  # before 드맨: 4 of 6 syllables
    reader._native = [("맘보토끼", "mambo_rabbit", full[:, :cut]), ("맘보토끼졸개", "mambo_rabbit_minion", full)]
    for i, f in enumerate(files("heavy")):
        crop = cv2.imread(f)
        hit = reader.read_near(frame_of(crop), (635, 390))
        ok = hit and hit["name"] == "맘보토끼졸개"
        x0, y0 = hit["box"][0] - 500, hit["box"][1] - 300
        crop[y0 - 2:y0 + full.shape[0] + 2, x0 + cut:] = 60
        got = read(reader, crop)
        if not (ok and got == "맘보토끼"):
            raise AssertionError((f, hit, got))
    print("ok   the short / long name read apart on", i + 1, "pictures (stand-in: no 맘보토끼 picture yet)")


def test_export_hud():
    import json
    import tempfile
    import export_dataset
    d = tempfile.mkdtemp()
    cv2.imwrite(os.path.join(d, "f_00001.jpg"), np.random.default_rng(1).integers(0, 90, (960, 1280, 3)).astype(np.uint8))
    json.dump({"images": {"f_00001.jpg": {"map": "해적섬", "todo": False, "boxes": [[600, 300, 660, 360, 0], [1200, 300, 1270, 360, 0],
                                                                                  [-9, 600, 4, 660, 0]]}}},
              open(os.path.join(d, "labels.json"), "w", encoding="utf-8"))
    c = export_dataset.export(tempfile.mkdtemp(), [d], val_every=99, mode="single")
    check(c["train"][1] <= 2 and c["train"][1] >= 1, f"a box under the painted HUD is not a training box ({c})")


def test_model_choice():
    from lineage_auto import hunt_maps
    check([m.variant for m in hunt_maps.variants("pirate_island")] == ["pirate_v4", "pirate_v0", "pirate_v3"], "v4 is the default (rc13.11.16), v0 / v3 are choices")
    packed = {os.path.basename(a) for a, _b in hunt_maps.pyinstaller_onnx_datas(os.path.join(ROOT, "model"))}
    check({f"yolox_tiny_pirate_{k}{s}.onnx" for k in ("island", "v3", "v4") for s in ("", "_416", "_320")} <= packed, "all are packed at 640 / 416 / 320")


if __name__ == "__main__":
    for fn in (test_lizards, test_lizards_unseen, test_unsure_is_the_group, test_longer_name, test_export_hud, test_model_choice):
        fn()
    print("rc13.11.14: all ok")
