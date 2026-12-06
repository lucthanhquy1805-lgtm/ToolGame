"""rc13.11.11: (A) the DirectML detector in a child process (G1RN30H 06/12: main.exe died twice inside the NVIDIA driver
nvwgf2umx_cfg.dll), previous_crash flag, faulthandler, gpu_info; (B) bow prince mG1RN30H/20261206_211703_hunt.

Run: python tests/test_rc13_11_11.py
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import cv2  # noqa: E402

from lineage_auto import app_paths  # noqa: E402
from lineage_auto.runtime import crash_guard, detect_proc  # noqa: E402
from lineage_auto.vision import yolox_mobs  # noqa: E402

REC = os.path.join(ROOT, "records_game", "mG1RN30H", "20261206_211703_hunt")


def check(name, ok, info=""):
    print(("OK   " if ok else "FAIL ") + name + (f"  ({info})" if info else ""))
    if not ok:
        raise AssertionError(name)


def _frame():
    path = os.path.join(REC, "f_00007.jpg")
    if not os.path.exists(path):
        path = os.path.join(ROOT, "docs", "game_reference", "arrow_attack_B0400s.png")
    return cv2.imread(path)


def _wait_alive(dp, sec=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < sec:
        if dp.alive() and dp._sessions:
            try:
                yolox_mobs.detect(_frame(), 640, 380, 600, map_key="blessed_orc", size=416)
                return time.monotonic() - t0
            except detect_proc.DetectorDown:
                pass
        time.sleep(0.05)
    return None


# ---------------------------------------------------------------- A1. detector child killed mid-hunt
def test_detector_process_crash():
    crashes, logs = [], []
    dp = detect_proc.install("auto", 1, on_crash=lambda code, n, cpu: crashes.append((code, n, cpu)), log=logs.append)
    if dp is None:  # onnxruntime without DirectML: the CPU stays in-process, nothing to kill
        dp = yolox_mobs.REMOTE = detect_proc.DetectorProcess("gpu", 1, log=logs.append,
                                                             on_crash=lambda c, n, cpu: crashes.append((c, n, cpu)))
    try:
        frame = _frame()
        sess = yolox_mobs.ensure_session("blessed_orc", 416, 1)
        check("A1 the parent holds a proxy, the child the session", yolox_mobs.session_size(sess) == 416,
              yolox_mobs.session_device(sess))
        ref = yolox_mobs.detect(frame, 640, 380, 600, map_key="blessed_orc", size=416)
        check("A1 detect through the child", isinstance(ref[0], list), f"{len(ref[0])} boxes")
        for n in (1, 2):
            os.kill(dp.pid, 9)
            time.sleep(0.2)
            try:
                yolox_mobs.detect(frame, 640, 380, 600, map_key="blessed_orc", size=416)
                down = False
            except detect_proc.DetectorDown:
                down = True
            check(f"A1 kill {n}: the call fails, this process lives", down and len(crashes) == n, str(crashes))
            took = _wait_alive(dp)
            check(f"A1 kill {n}: restarted <= 3 s", took is not None and took <= 3.0, f"{took}")
        check("A1 detector_crash carries the exit code", crashes[0][0] not in (None, 0), str(crashes[0]))
        check("A1 2 crashes in 10 min = CPU for the rest", dp.cpu_fallback and dp.provider == "cpu"
              and crashes[-1][2] and dp.device == "CPUExecutionProvider", dp.device)
        again = yolox_mobs.detect(frame, 640, 380, 600, map_key="blessed_orc", size=416)
        check("A1 the CPU child finds the same boxes", len(again[0]) == len(ref[0]), f"{again[0]} vs {ref[0]}")
    finally:
        dp.close()
        yolox_mobs.REMOTE = None


def test_detector_thread_to_cpu():
    from lineage_auto.runtime.detector import DetectorThread

    th = DetectorThread.__new__(DetectorThread)
    th.ctx = type("C", (), {"log": staticmethod(lambda m: None)})()
    th.gpu, th.device, th.size, th.roi, th.adaptive, th.near = True, "DmlExecutionProvider", 416, False, False, False
    th.fps, th.floor, th.fps_why = {"search": 2, "fight": 6}, {"search": 2, "fight": 6}, {"search": "x", "fight": "gpu"}
    th.threads = {"search": 2, "fight": 1}
    th._cpu_fight = (2, 1, "config detect_fps")
    yolox_mobs.REMOTE = type("R", (), {"cpu_fallback": True, "crashes": [1, 2]})()
    try:
        th._to_cpu()
    finally:
        yolox_mobs.REMOTE = None
    check("A1 detector thread drops the GPU fight rate", not th.gpu and th.fps["fight"] == 2 and th.floor["fight"] == 1)


# ---------------------------------------------------------------- A2 / A4. previous crash, faulthandler file
def test_previous_crash():
    tmp = tempfile.mkdtemp()
    real = app_paths.data_path
    app_paths.data_path = lambda name: os.path.join(tmp, name)
    logs = []
    try:
        crash_guard.STATE["previous_crash"] = None
        crash_guard.install(log=logs.append)  # first run: no flag yet
        check("A2 a clean first start = no previous_crash", crash_guard.STATE["previous_crash"] is None)
        check("A4 faulthandler file open", any(n.startswith("crash_") for n in os.listdir(tmp)))
        # the process "dies" here: no clean_exit -> the flag stays
        crash_guard.install(log=logs.append)
        check("A2 a start after a crash = previous_crash + log", crash_guard.STATE["previous_crash"] is not None
              and any(m.startswith("previous_crash") for m in logs), logs[-1] if logs else "")
        crash_guard.clean_exit()
        check("A2 clean exit removes the flag", not os.path.exists(os.path.join(tmp, crash_guard.FLAG_FILE)))
        crash_guard.STATE["previous_crash"] = None
        crash_guard.install(log=logs.append)
        check("A2 after a clean exit = no previous_crash", crash_guard.STATE["previous_crash"] is None)
        crash_guard.clean_exit()
    finally:
        app_paths.data_path = real
        crash_guard.STATE["previous_crash"] = None


# ---------------------------------------------------------------- A3. gpu_info (WMI mocked)
def test_gpu_info():
    out = ("NVIDIA GeForce GTX 1060 6GB|23.21.13.8792|2017-10-06\n"
           "Intel(R) UHD Graphics 630|27.20.100.9168|2021-01-05\n")
    logs = []
    gpus = crash_guard.read_gpu_info(run=lambda cmd: out, log=logs.append)
    check("A3 two cards read", len(gpus) == 2 and gpus[0]["version"] == "23.21.13.8792")
    check("A3 NVIDIA 2017 = old driver", crash_guard.STATE["old_driver"]["date"].startswith("2017"))
    check("A3 log gpu_info", logs and logs[0].startswith("gpu_info: NVIDIA GeForce GTX 1060"), logs[0])
    crash_guard.read_gpu_info(run=lambda cmd: "NVIDIA GeForce RTX 3060|31.0.15.5222|2024-03-01\n", log=logs.append)
    check("A3 a 2024 driver = no warning", crash_guard.STATE["old_driver"] is None)
    crash_guard.read_gpu_info(run=lambda cmd: (_ for _ in ()).throw(OSError("no powershell")), log=logs.append)
    check("A3 unreadable WMI = no crash, no warning", crash_guard.STATE["old_driver"] is None and "unreadable" in logs[-1])
    if sys.platform == "win32":
        real = crash_guard.read_gpu_info(log=lambda m: None)
        check("A3 real WMI read on this PC", real is None or isinstance(real, list), str(real))
    crash_guard.STATE["old_driver"] = crash_guard.STATE["gpus"] = None


# ---------------------------------------------------------------- B. bow prince 211703 (frames on this machine)
def _events():
    import json
    with open(os.path.join(REC, "events.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def _tg_on(frame):
    """A TargetingFeature on one saved frame: the crown read (LeaderHome.update reads it the same way) + the members."""
    import types
    from lineage_auto.features.leader import LeaderHome
    from lineage_auto.features.targeting import TargetingFeature
    from lineage_auto.vision import party_screen

    tg = TargetingFeature.__new__(TargetingFeature)
    rect = types.SimpleNamespace(x=0, y=0, w=1280, h=960, to_screen=lambda x, y: (x, y))
    tg.ctx = types.SimpleNamespace(state={"char": (640, 380)}, rect=lambda: rect, recorder=None)
    tg.leader = LeaderHome.__new__(LeaderHome)
    tg.leader.point, tg.leader.bar_dy = party_screen.find(frame, (640, 380)), party_screen.BAR_DY
    tg.ranged = lambda: True
    tg._read_team(frame, (640, 380))
    return tg, rect


def test_b1_leader_is_no_target():
    """211703 f_00007 / 29 / 32 / 78: the ring's (690, 380) and the ring_idle (710, 380) are the leader (crown 719, 373)."""
    if not os.path.exists(os.path.join(REC, "f_00007.jpg")):
        print("SKIP 211703 frames not on this machine")
        return
    from lineage_auto.features import combat as cb

    for n in (7, 29, 32, 78, 137):
        tg, rect = _tg_on(cv2.imread(os.path.join(REC, f"f_{n:05d}.jpg")))
        check(f"B1 f_{n:05d}: (690, 380) is the leader", tg.on_player((690, 380)) is not None,
              f"crown {tg.leader.point}, members {[f for _t, f in tg._players]}")
        check(f"B1 f_{n:05d}: candidates drop it", tg._not_monster((690, 380), rect) in ("crown", "leader", "member"))
        check(f"B1 f_{n:05d}: a box next to our feet is still a target", tg.on_player((640, 430)) is None
              and tg.on_player((600, 380)) is None)
        if tg.leader.point is not None:  # e2e d: the monsters hitting the leader stand by its legs
            feet = tg.leader_body()
            check(f"B1 f_{n:05d}: a monster at the leader's feet is still a target",
                  all(tg.on_player((feet[0] + dx, feet[1] + dy)) is None
                      for dx, dy in ((30, -20), (-30, 20), (10, 30), (-20, -30))), str(feet))
        # the near ring: the attack cursor shows on the leader - no hit there any more
        cf = cb.CombatFeature.__new__(cb.CombatFeature)
        moves = []
        cf.targeting = tg
        cf.ctx = type("C", (), {"cursors": type("K", (), {"is_attack": lambda self, h: h == "attack"})(),
                                "input": type("I", (), {"move": lambda self, x, y: moves.append((x, y))})(),
                                "account": type("A", (), {"scan": type("S", (), {"hover_settle": 0.0})()})()})()
        tg.is_banned = lambda p: False
        tg._not_target = lambda p, r: tg.on_player(p)
        real = cb.CursorProbe.current_hash
        cb.CursorProbe.current_hash = staticmethod(
            lambda: "attack" if moves and abs(moves[-1][0] - 690) < 8 and abs(moves[-1][1] - 380) < 8 else "ground")
        try:
            hit = cf._near_ring(rect, (640, 380))
        finally:
            cb.CursorProbe.current_hash = real
        check(f"B1 f_{n:05d}: near ring = no near_threat at (690, 380)", hit is None and (690, 380) not in moves,
              f"hit {hit}")
        check(f"B1 f_{n:05d}: no drag / force_drag there", cf._on_player((690, 380)) is not None)
        foot = tg._foot_spots((700, 400), (640, 380))
        check(f"B1 f_{n:05d}: foot spots skip the leader", all(tg.on_player(q) is None for q in foot), str(foot))


def test_b2_approach_report():
    """Saved frames where a box came >= 30 px nearer over 2 frames (matched <= 60 px), >= 30 % nearer than the lock,
    and no switch followed: why the rc13.11.10 rule missed it, and what this build says."""
    import math
    if not os.path.exists(os.path.join(REC, "frames.jsonl")):
        print("SKIP 211703 not on this machine")
        return
    import json
    from lineage_auto.features import targeting as tgm
    from lineage_auto.features.targeting import TargetingFeature

    with open(os.path.join(REC, "frames.jsonl"), encoding="utf-8") as f:
        frames = [json.loads(line) for line in f]
    ev = _events()
    char = (640, 380)
    d = lambda q: math.hypot(q[0] - char[0], q[1] - char[1])  # noqa: E731
    switches = [e["t"] for e in ev if e["kind"].endswith("_switch")]

    def lock_at(t):
        lock = None
        for e in ev:
            if e["t"] > t:
                break
            if e["kind"] == "drag_chat":
                lock = e["target"]
            elif e["kind"] == "lock_move":
                lock = e["to"]
            elif e["kind"] == "fight_end":
                lock = None
        return lock

    old_tg = type("Old", (), {})()
    cases = missed_old = caught_new = 0
    for a, b in zip(frames, frames[1:]):
        if b["t"] - a["t"] > 1.5 or not a["hits"] or not b["hits"]:
            continue
        lock = lock_at(b["t"])
        if lock is None or d(lock) <= cb_near():
            continue
        for p in b["hits"]:
            m = min(a["hits"], key=lambda q: math.hypot(q[0] - p[0], q[1] - p[1]))
            if math.hypot(m[0] - p[0], m[1] - p[1]) > 60 or d(m) - d(p) < 30 or d(p) > 0.7 * d(lock):
                continue
            if any(b["t"] - 0.5 <= t <= b["t"] + 1.5 for t in switches):
                continue
            cases += 1
            matched_old = math.hypot(m[0] - p[0], m[1] - p[1]) <= tgm.TRACK_MATCH_PX
            new_tg = TargetingFeature.__new__(TargetingFeature)
            new_tg._snaps = [tuple(map(tuple, a["hits"])), tuple(map(tuple, b["hits"]))]
            new = TargetingFeature.approaching(new_tg, tuple(p), char)
            missed_old += not matched_old
            caught_new += new
            why = "match > 48 px (old TRACK_MATCH_PX)" if not matched_old else "saved frames 1 s apart: the bot saw it"
            print(f"  t {b['t']:6.1f} {b['file']}: box {p} {d(m):.0f} -> {d(p):.0f} px, lock {d(lock):.0f} px; "
                  f"old: {why}; rc13.11.11 approaching = {new}")
    del old_tg
    print(f"  {cases} approach cases without a switch, {missed_old} unmatched by the old 48 px, "
          f"{caught_new} caught by the 60 px / 2-frame rule")
    check("B2 the 60 px / 2-frame rule catches every listed case", caught_new == cases)


def cb_near():
    from lineage_auto.features import combat as cb
    return cb.NEAR_THREAT_PX


def test_b4_estimate():
    """next_target p90 before (the recorded kill_next) and after (the kills that followed a leader near_threat - B1 - or
    a range_walk - B3 - at the recording's p50)."""
    if not os.path.exists(os.path.join(REC, "events.jsonl")):
        print("SKIP 211703 not on this machine")
        return
    ev = _events()
    kn = [e for e in ev if e["kind"] == "kill_next"]
    v = sorted(e["ms"] for e in kn)
    p50, p90 = v[len(v) // 2], v[int(len(v) * 0.9)]
    bad = [e["t"] for e in ev if (e["kind"] == "near_threat_switch" and e["to_dist"] <= 55)
           or e["kind"] in ("range_walk", "brake")]
    hit = [e for e in kn if e["ms"] > 1000 and any(0 < e["t"] - t <= 6.0 for t in bad)]
    fixed = sorted(p50 if e in hit else e["ms"] for e in kn)
    after = fixed[int(len(fixed) * 0.9)]
    print(f"  kill_next p50 / p90: {p50} / {p90} ms recorded -> {fixed[len(fixed) // 2]} / {after} ms without the "
          f"B1 / B3 stalls ({len(hit)} kills: t {[e['t'] for e in hit]})")
    check("B4 estimate: p90 lower once B1 / B3 are gone", after < p90)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    only = sys.argv[1:]
    for t in tests:
        if not only or any(o in t.__name__ for o in only):
            print(f"--- {t.__name__}")
            t()
    print("rc13.11.11 tests OK")
