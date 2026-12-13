"""PLAN 0.31: YOLOX on its own thread, non-stop, so the hunt never waits for a detect.

The thread grabs the client and runs the detector at most ``scan.detect_fps`` times a second; targeting reads the
newest result (TargetingFeature._detect). Size / ROI / onnxruntime threads and the measured ms go to the log
(every LOG_EVERY s) and to the recording (counts "detections", avg_ms "detect_ms").
"""

import ctypes
import threading
import time
from dataclasses import dataclass

from ..vision import yolox_mobs
from ..vision.name_reader import is_night_frame
from ..vision.geometry import play_max_radius

LOG_EVERY = 60.0
FIRST_LOG = 10.0
# PLAN 0.31: slower than this on average over the first FIRST_LOG s -> next smaller exported input, once.
# PLAN 0.32: only when it cannot even keep scan.detect_fps (the default 640 full frame costs ~165 ms on the game
# PC, which is still 5/s; stepping down to 416 would cost a quarter of the boxes).
SLOW_MS = 80.0
ERROR_PAUSE = 0.5
# PLAN 0.33: the detector may cost this share of ONE core on average; above it the rate drops by 1/s (min 1/s).
# 5/s of full 640 frames was ~0.9 core non-stop on the game PC and the client stuttered with 10-17 monsters up.
CPU_SHARE = 0.30
# PLAN 0.34: the rate may never fall below this while the bot is LOOKING for a monster - a slow search is what
# makes the bot stand around. A fight may go down to 1/s: it only has to follow a box next to the character.
FPS_FLOOR = {"search": 2, "fight": 1}
# rc13.11.8 B5: searching runs at SEARCH_FPS_FAST while the process CPU is under FAST_CPU_MAX % (not throttled);
# kick() (a fight just ended) starts the next detect at once instead of waiting the rest of the period.
SEARCH_FPS_FAST = 5
FAST_CPU_MAX = 50  # rc13.11.9 B6 (155800: CPU 70 % avg): fast search only under 50 %
# rc13.2: lock_keep (a reach prince, mG1RN30H 153638: the box "gone" between two detects at ~2/s) - the fight runs
# at FIGHT_FPS_KEEP (the 320 export, ~35 ms on DML) and never falls under 2/s
FIGHT_FPS_KEEP = 4
# rc13.10 (m6TSP63T/20261203_225311, DML: fight max_fps 1 from the game PC's old scan.detect_fps 1, a fight detect
# costs ~50 ms of GPU): on the GPU a fight detects at least this often, whatever the config says
FIGHT_FPS_GPU = 6
# rc13.11.30 (8, internal): scan.detect_fps_max for this long after a kill / while a trip or a walk to a monster runs
# (state detect_boost_until) / the leader walks; detect_fps_min when searching saw no box QUIET_SEC or the CPU is busy
BOOST_AFTER_KILL_SEC = 3.0
QUIET_SEC = 10.0
CPU_HIGH = 85
# PLAN 0.43: a fight must still see the WHOLE screen at least this often, whatever the rate has fallen to
# (seq % 2 gave ~1/s at 2/s, but nothing at all once the CPU guard dropped a fight to 1/s).
FULL_EVERY = 1.0
# PLAN 0.47: the near crop cost 78-87 ms on the game PC (not the 20 ms of the laptop) and ran on EVERY detect:
# search 87 -> 195 ms, fight 98 -> 183 ms, process CPU 50 -> 67 % (20261127_191624_hunt). It now runs only in a
# fight, at most once per NEAR_EVERY_SEC (~+20 ms on average at 2/s), and at once - searching included - while
# health says HP is falling (ctx.state["hp_falling"]): that is when a monster next to us has no box.
NEAR_EVERY_SEC = 2.0
# PLAN 0.48: on DirectML a detect costs a few ms of GPU (PC nhà: 640 6 ms, crop 320 3 ms against 80 / 22 ms on
# 2 CPU threads), so the near crop runs on every fight detect.
# rc13.3 (elf m6TSP63T/20261201_214113 on DirectML: forced to 640, fight 2-3.5/s, process CPU 78-98 %, the game
# stuttered): an elf searches at scan.input_size and fights at ELF_FIGHT_SIZE (when the map has that export).
SEARCH_MIN_SIZE = 416
ELF_FIGHT_SIZE = 416  # rc13.5: 320 lost ~25 % of the boxes at night (mG1RN30H/005134: 2.59 vs 3.45 a frame)
# rc13.8: no fight rate cap any more (20261203_024358 fought at 1.2 detects/s on a GPU that needs 21 ms); the CPU
# guard and _slow_down are what hold the rate down now.
# rc13.8: at night nothing below NIGHT_MIN_SIZE is detected - 024358 fought at 320 the whole night (input_size
# 416 -> adaptive stepped the fight down to 320) and saw 1.89 boxes a frame.
NIGHT_MIN_SIZE = 416
NIGHT_CHECK_SEC = 30.0
# rc13.3: process CPU over CPU_HIGH % for a whole CPU_CHECK_SEC window -> both rates one step down (never under
# 1/s), event cpu_throttle.
CPU_HIGH = 85.0
CPU_CHECK_SEC = 10.0
# rc13.11.15 (20261207_101410: the bot's own Python 127-172 %, the detector 1-6 % - the guard cut the detection to 1/s):
# the rates go down only when the detector itself is at least this share of the CPU; else ctx.state["cpu_pct"] slows the
# other work (ring sweeps, plan hovers, near scan). On the GPU a detect costs the CPU next to nothing.
DETECT_SHARE = 0.5
# rc13.11.15: a GPU that does 640 in NIGHT_640_MS or less detects at 640 at night whatever scan.input_size says
# (pirate_v3, night holdout: 61/64 at 640, 45/64 at 416)
NIGHT_640_MS = 40.0
NIGHT_640_READS = 20


def thread_cpu():
    """rc13.11.15: {thread name: CPU seconds} of this process's Python threads ({} off Windows)."""
    k32 = getattr(getattr(ctypes, "windll", None), "kernel32", None)
    if k32 is None or not hasattr(k32, "GetThreadTimes"):
        return {}
    out = {}
    for t in threading.enumerate():
        handle = k32.OpenThread(0x0800, False, t.native_id or 0)  # THREAD_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        ft = [ctypes.c_uint64() for _ in range(4)]
        if k32.GetThreadTimes(ctypes.c_void_p(handle), *(ctypes.byref(x) for x in ft)):
            out[t.name] = (ft[2].value + ft[3].value) / 1e7
        k32.CloseHandle(ctypes.c_void_p(handle))
    return out


def _bucket():
    return {"n": 0, "ms": 0.0, "boxes": 0, "near_n": 0, "near_ms": 0.0, "near_boxes": 0}


@dataclass(frozen=True)
class Detection:
    seq: int
    t: float
    frame: object
    char: tuple
    hits: list
    figures: list
    dies: list
    ms: float
    # PLAN 0.46 B2.1: centers from the native-resolution crop around the character, low confidence. Hover
    # candidates only: they never count as a crowd (danger) or as progress in a fight.
    near: tuple = ()


class DetectorThread:
    def __init__(self, ctx):
        self.ctx = ctx
        scan = ctx.account.scan
        self.map_key = ctx.account.hunt_map
        self.conf = scan.conf_for(self.map_key)
        self.near_conf = scan.near_conf
        self.roi = scan.detect_roi
        yolox_mobs.THREADS = scan.detect_threads  # before the first session: opts.intra_op_num_threads
        yolox_mobs.PROVIDER = scan.detect_provider  # PLAN 0.48
        # PLAN 0.34: searching runs the full 640 frame, which one core cannot do twice a second, so it gets
        # its own thread count; a fight runs the cheap crop and keeps one thread next to the game.
        self.threads = {"search": max(1, scan.search_threads), "fight": max(1, scan.detect_threads)}
        keep = getattr(ctx.account, "lock_keep_on", None)
        # rc13.2's faster fight detection is for the reach melee (prince / knight with a bow) only - rc13.5 made the
        # lock keep the default of every hand class, which must not raise everyone's CPU
        # rc13.11.2: by the weapon - a bow prince / knight runs the archer rules (below), a sword with a reach is this
        kind = getattr(ctx.account, "weapon_kind", lambda: None)()
        reach = kind == "sword" and hasattr(ctx.account, "attack_steps") and ctx.account.attack_steps() > 1
        self.floor = dict(FPS_FLOOR, fight=2) if keep and keep() and reach else dict(FPS_FLOOR)
        self.fps = {mode: max(self.floor[mode], scan.detect_fps) for mode in FPS_FLOOR}
        self._probes_n = self._rings_n = 0  # rc13.10: counts at the last detect_stats
        # rc13.10: why each rate is what it is (detect_stats fps_why)
        self.fps_why = {mode: ("config detect_fps" if scan.detect_fps >= self.floor[mode] else "floor")
                        for mode in FPS_FLOOR}
        if self.floor["fight"] > FPS_FLOOR["fight"]:
            self.fps["fight"] = max(self.fps["fight"], FIGHT_FPS_KEEP)
            self.fps_why["fight"] = "reach melee keep"
        self.elf = kind == "bow"  # rc13.11.2: every bow, not the elf class
        sess = yolox_mobs.ensure_session(self.map_key, max(scan.input_size, SEARCH_MIN_SIZE), self.threads["search"])
        self.device = yolox_mobs.session_device(sess)
        self.gpu = self.device == "DmlExecutionProvider"
        self._cpu_fight = (self.fps["fight"], self.floor["fight"], self.fps_why["fight"])  # rc13.11.11: _to_cpu
        if self.gpu and self.fps["fight"] < FIGHT_FPS_GPU:
            self.fps["fight"], self.fps_why["fight"] = FIGHT_FPS_GPU, "gpu"
            self.floor["fight"] = FIGHT_FPS_GPU  # ms on DML is GPU time: the CPU share rule must not undo it
        self.size = yolox_mobs.session_size(sess)  # 640 when this map has no export at input_size
        # PLAN 0.33: while a fight runs only boxes next to the character matter, so EVERY OTHER detect crops the
        # play area and uses the next smaller export when the map has one (~35 ms instead of ~180 ms); the full
        # frame in between still shows far monsters. Searching always keeps the full frame at self.size.
        # Measured on the saved frames of 092741 + 112040 (tests/eval_detect_modes.py): cropping every fight
        # frame costs 17% of the boxes, alternating costs 8%, which is inside the 10% the user allowed. The 416 +
        # ROI *default* of v14 is still wrong (PLAN 0.32) - this is only the second tier of a fight.
        self.fight_size = self.size
        if scan.adaptive_detect:
            smaller = [z for z in yolox_mobs.EXPORT_SIZES
                       if z < self.size and yolox_mobs.model_path(self.map_key, z)]
            if smaller:
                self.fight_size = max(smaller)
                yolox_mobs.ensure_session(self.map_key, self.fight_size, self.threads["fight"])
        if self.elf and self.size > ELF_FIGHT_SIZE and yolox_mobs.model_path(self.map_key, ELF_FIGHT_SIZE):
            self.fight_size = ELF_FIGHT_SIZE  # rc13.3: every fight detect, full frame (the bow reaches far)
            yolox_mobs.ensure_session(self.map_key, self.fight_size, self.threads["fight"])
        yolox_mobs.ensure_session(self.map_key, self.size, self.threads["fight"])  # full frame inside a fight
        # PLAN 0.46 B2.1: the near crop runs at NEAR_SIZE; a map without that export would silently fall back
        # to 640 and cost a whole detect for nothing, so the pass stays off there.
        self.near = bool(self.near_conf) and yolox_mobs.model_path(self.map_key, yolox_mobs.NEAR_SIZE) is not None
        if self.near:
            yolox_mobs.ensure_session(self.map_key, yolox_mobs.NEAR_SIZE, self.threads["fight"])
        self.adaptive = self.fight_size != self.size  # rc13.8: a fight crops whenever it has a smaller export
        self.latest = None
        self._cond = threading.Condition()
        self._kick = threading.Event()
        self._stop = False
        self._thread = None
        self._errors_t = 0.0
        self._stepped = False  # the automatic step down is tried once, at the first log line
        self._full_t = 0.0  # when the last WHOLE-screen detect ran (PLAN 0.43)
        self._night_t, self._night = float("-inf"), False  # rc13.8: NIGHT_MIN_SIZE while it is dark
        self._near_t = float("-inf")  # when the near crop last ran (PLAN 0.47)
        # rc13.11.15: None = not measured yet, False = this GPU is too slow for it
        self._night640 = None if self.gpu and yolox_mobs.model_path(self.map_key) else False
        self._ms640 = []
        self.cpu_why = None  # rc13.11.15: detect_stats cpu_why

    def describe(self):
        fight = f" fight {self.fight_size}+roi, full frame every {FULL_EVERY:.0f}s" if self.adaptive else ""
        fight += (f" near crop {yolox_mobs.NEAR_CROP}@{yolox_mobs.NEAR_SIZE} conf {self.near_conf}"
                  if self.near else "")
        return (f"{self.device} size {self.size} roi {'on' if self.roi else 'off'} "
                f"threads {self.threads['search']}/{self.threads['fight']} search/fight "
                f"max {self.fps['search']}/{self.fps['fight']}/s{fight}")

    def fighting(self):
        return self.ctx.state.get("fight_until", 0.0) > time.monotonic()

    def _mode(self, seq):
        """(input size, crop the play area, onnx threads, mode) for this cycle.

        Searching is always the full frame (a far monster is the whole point); every other detect of a fight is
        the cheap crop, and a fight keeps one thread so the client has the rest."""
        if not self.fighting():
            self._full_t = time.monotonic()
            return self.night_size(self.size), self.roi, self.threads["search"], "search"
        now = time.monotonic()
        # rc13.8: in a fight the whole frame runs at most once a second (FULL_EVERY); in between it is the crop
        # around the character at the fight size - never under NIGHT_MIN_SIZE at night.
        if self.fight_size != self.size and now - self._full_t < FULL_EVERY:
            return self.night_size(self.fight_size), True, self.threads["fight"], "fight"
        self._full_t = now
        return self.night_size(self.size), self.roi, self.threads["fight"], "fight"

    def night_size(self, size):
        """rc13.8: at night a detect never runs under NIGHT_MIN_SIZE (when the map has that export); rc13.11.15: 640
        on a GPU that is fast enough."""
        if self._night and self._night640 is not False:
            return yolox_mobs.INPUT_SIZE
        if self._night and size < NIGHT_MIN_SIZE and yolox_mobs.model_path(self.map_key, NIGHT_MIN_SIZE):
            return NIGHT_MIN_SIZE
        return size

    def _near_size(self):
        return min(self.night_size(yolox_mobs.NEAR_SIZE), NIGHT_MIN_SIZE)  # the crop is native pixels: 640 adds nothing

    def _note_640(self, size, ms):
        """rc13.11.15: the first NIGHT_640_READS night detects at 640 decide whether this GPU keeps it."""
        if self._night640 is not None or not self._night or size != yolox_mobs.INPUT_SIZE:
            return
        self._ms640.append(ms)
        if len(self._ms640) >= NIGHT_640_READS:
            mid = sorted(self._ms640)[len(self._ms640) // 2]
            self._night640 = mid <= NIGHT_640_MS
            self.ctx.log(f"[detect] night at 640: {mid:.0f} ms -> {'kept' if self._night640 else f'back to {self.size}'}")

    def _read_night(self, frame, now=None):
        """rc13.8: is it night? Read every NIGHT_CHECK_SEC from the frame we already grabbed."""
        now = time.monotonic() if now is None else now
        if frame is None or now - self._night_t < NIGHT_CHECK_SEC:
            return self._night
        self._night_t = now
        try:
            self._night = bool(is_night_frame(frame))
        except Exception:
            self._night = False
        self.ctx.state["night"] = self._night
        return self._night

    def near_due(self, mode, now=None):
        """PLAN 0.47: run the near crop on this detect? In a fight every NEAR_EVERY_SEC; HP falling = now."""
        if not self.near:
            return False
        now = time.monotonic() if now is None else now
        every = 0.0 if self.gpu else NEAR_EVERY_SEC
        if self.ctx.state.get("hp_falling") or (mode == "fight" and now - self._near_t >= every):
            self._near_t = now
            return True
        return False

    def period(self, mode):
        fps = self.fps[mode]
        cpu = self.ctx.state.get("cpu_pct")
        throttled = str(self.fps_why.get(mode, "")).startswith("process cpu") or (
            not self.gpu and cpu is not None and cpu >= CPU_HIGH)  # rc13.11.15: no CPU rule slows a GPU detector
        if (mode == "search" and (self.gpu or (cpu is not None and cpu < FAST_CPU_MAX))
                and not str(self.fps_why.get("search", "")).startswith("process cpu")):
            fps = max(fps, SEARCH_FPS_FAST)  # rc13.11.8 B5
        lo, hi = self._fps_range()
        if lo is not None:  # rc13.11.30 (8): scan.detect_fps_min .. detect_fps_max by what the bot is doing
            now = time.monotonic()
            st = self.ctx.state
            # rc13.11.33 A: every fight (a lock) and every guard (a monster in the leader's zone) runs at the max rate -
            # the fight beat waits for each new detection, a slow detector was the 2.5 beats/s of 161941
            busy = (st.get("detect_boost_until", 0.0) > now or bool(st.get("leader_moving"))
                    or mode == "fight" or bool(st.get("guard_on"))
                    or (mode == "search" and now - st.get("fight_end_t", -1e9) <= BOOST_AFTER_KILL_SEC))
            quiet = mode == "search" and now - getattr(self, "_box_t", now) >= QUIET_SEC
            fps = hi if busy and not throttled else lo if quiet or throttled else min(max(fps, lo), hi)
            self.fps_why["range"] = "max" if busy and not throttled else "min" if quiet or throttled else "mid"
        return 1.0 / max(1, fps)

    def _fps_range(self):
        scan = getattr(getattr(self.ctx, "account", None), "scan", None)
        lo, hi = getattr(scan, "detect_fps_min", None), getattr(scan, "detect_fps_max", None)
        if not isinstance(lo, int) or not isinstance(hi, int):
            return None, None
        return min(lo, hi), max(lo, hi)

    def _to_cpu(self):
        """rc13.11.11 A1: the detector process fell back to the CPU after driver crashes - drop the GPU fight rate."""
        remote = yolox_mobs.REMOTE
        if not self.gpu or remote is None or not remote.cpu_fallback:
            return
        self.gpu, self.device = False, "CPUExecutionProvider"
        self.fps["fight"], self.floor["fight"], self.fps_why["fight"] = self._cpu_fight
        self.ctx.log(f"[detect] GPU crashed {len(remote.crashes)}x - CPU for the rest of this hunt: {self.describe()}")

    def kick(self):
        """rc13.11.8 B5: a fight ended - the next detect now."""
        self._kick.set()

    def _slow_down(self, mode, avg_ms, achieved_fps):
        """PLAN 0.33/0.34: drop 1/s while this mode costs more than CPU_SHARE of a core, never below its floor."""
        duty = avg_ms / 1000.0 * achieved_fps * self.threads[mode]
        if not self.gpu and duty > CPU_SHARE and self.fps[mode] > self.floor[mode]:
            self.fps[mode] -= 1
            self.fps_why[mode] = f"cpu share {duty * 100:.0f}% > {CPU_SHARE * 100:.0f}%"
            self.ctx.log(f"[detect] {mode} {duty * 100:.0f}% of a core > {CPU_SHARE * 100:.0f}% "
                         f"-> {self.fps[mode]}/s")
        return duty

    def _cpu_guard(self, cpu_pct, det_pct=None):
        """rc13.3: one CPU_CHECK_SEC window over CPU_HIGH % -> every rate one step down (min 1/s). -> True = throttled.
        rc13.11.15: only when the detector (``det_pct``, None = unknown) is at least DETECT_SHARE of it."""
        self.cpu_why = None
        if cpu_pct <= CPU_HIGH:
            return False
        if det_pct is not None and det_pct < DETECT_SHARE * cpu_pct:
            self.cpu_why = (f"process cpu {cpu_pct:.0f}%, detector {det_pct:.0f}%: the bot's own work - detection rate "
                            f"kept, ring / plan hovers slowed")
            rec = self.ctx.recorder
            if rec is not None:
                rec.event("cpu_high", cpu_pct=round(cpu_pct), detector_pct=round(det_pct))
                rec.count("cpu_high")
            return False
        self.cpu_why = f"process cpu {cpu_pct:.0f}%: detection slowed"
        if all(fps <= 1 for fps in self.fps.values()):
            return False
        self.fps = {mode: max(1, fps - 1) for mode, fps in self.fps.items()}
        self.fps_why = {mode: f"process cpu {cpu_pct:.0f}%" for mode in self.fps}
        self.floor = {mode: min(self.floor[mode], self.fps[mode]) for mode in self.floor}  # _slow_down never lifts it
        self.ctx.log(f"[detect] process cpu {cpu_pct:.0f}% > {CPU_HIGH:.0f}% for {CPU_CHECK_SEC:.0f}s -> "
                     f"search {self.fps['search']}/s, fight {self.fps['fight']}/s")
        rec = self.ctx.recorder
        if rec is not None:
            rec.event("cpu_throttle", cpu_pct=round(cpu_pct), search_fps=self.fps["search"],
                      fight_fps=self.fps["fight"])
            rec.count("cpu_throttle")
        return True

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="detector")
        self._thread.start()

    def stop(self):
        self._stop = True
        self._kick.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def newest(self, seen_seq, wait=0.0):
        """Newest Detection, waiting up to ``wait`` s for one newer than ``seen_seq`` (None before the first)."""
        with self._cond:
            if wait > 0 and not self._stop:
                self._cond.wait_for(lambda: self._stop or (self.latest is not None and self.latest.seq > seen_seq),
                                    timeout=wait)
            elif self.latest is None and not self._stop:
                self._cond.wait_for(lambda: self._stop or self.latest is not None, timeout=1.0)
            return self.latest

    def _step_down(self, avg_ms):
        # rc13.7: the search never steps under SEARCH_MIN_SIZE (320 lost ~25 % of the boxes at night)
        smaller = [s for s in yolox_mobs.EXPORT_SIZES if SEARCH_MIN_SIZE <= s < self.size
                   and yolox_mobs.model_path(self.map_key, s)]
        if self._stepped or avg_ms <= max(SLOW_MS, 1000 * self.period("search")) or not smaller:
            self._stepped = True
            return
        self._stepped = True
        old, self.size = self.size, max(smaller)
        self.ctx.log(f"[detect] {avg_ms:.0f} ms > {SLOW_MS:.0f} ms at {old} -> input {self.size} "
                     f"(scan.input_size stays {self.ctx.account.scan.input_size})")

    def _run(self):
        ctx = self.ctx
        seq = 0
        stats = {mode: _bucket() for mode in FPS_FLOOR}
        log_t = time.monotonic() - LOG_EVERY + FIRST_LOG  # first line soon after the start, then every minute
        cpu_t = time.process_time()  # whole-process CPU seconds: no psutil needed for the bot's CPU %
        guard_t, guard_cpu = time.monotonic(), cpu_t  # rc13.3: the CPU_CHECK_SEC window of _cpu_guard
        thr_t = time.thread_time()  # rc13.10: this (detector) thread's own CPU - the rest of the process is the bot
        guard_thr, guard_ms, thr_cpu = thr_t, 0.0, thread_cpu()  # rc13.11.15
        try:
            while not self._stop and ctx.running:
                start = time.perf_counter()
                self._to_cpu()
                try:
                    rect = ctx.rect()
                    char = ctx.char_pos(rect)
                    frame = ctx.grabber.grab_bgr(rect)
                    self._read_night(frame)
                    size, roi, threads, mode = self._mode(seq)
                    t0 = time.perf_counter()
                    hits, figures, dies = yolox_mobs.detect(
                        frame, char[0], char[1], play_max_radius(rect.w, rect.h, char[0], char[1]),
                        map_key=self.map_key, conf=self.conf, size=size, roi=roi, threads=threads)
                    ms = 1000 * (time.perf_counter() - t0)
                    if hits or not hasattr(self, "_box_t"):
                        self._box_t = time.monotonic()  # rc13.11.30 (8): the last detect that saw a box                    # PLAN 0.46 B2.1: second pass on the native-resolution crop around the character, on the
                    # SAME frame (no extra grab). Its ms are counted into this mode so the CPU guard sees them.
                    near, near_ms = (), 0.0
                    if self.near_due(mode):
                        t1 = time.perf_counter()
                        near = tuple(yolox_mobs.detect_near(frame, char[0], char[1], conf=self.near_conf,
                                                            map_key=self.map_key, threads=threads,
                                                            size=self._near_size()))
                        near_ms = 1000 * (time.perf_counter() - t1)
                except Exception as exc:
                    if time.monotonic() - self._errors_t > 10:
                        self._errors_t = time.monotonic()
                        ctx.log(f"[detect] error: {exc}")
                    time.sleep(ERROR_PAUSE)
                    continue
                seq += 1
                with self._cond:
                    self.latest = Detection(seq, time.time(), frame, tuple(char), hits, figures, dies,
                                            ms + near_ms, near)
                    self._cond.notify_all()
                rec = ctx.recorder
                if rec is not None:
                    rec.count("detections")
                    rec.timing("detect_ms", ms)
                bucket = stats[mode]
                # PLAN 0.47: "ms" is the full detect alone again; the near crop is counted apart (runs, ms,
                # boxes) and both go into the CPU guard (_slow_down / CPU_SHARE).
                bucket["n"], bucket["ms"], bucket["boxes"] = bucket["n"] + 1, bucket["ms"] + ms, \
                    bucket["boxes"] + len(hits)
                if near_ms:
                    bucket["near_n"] += 1
                    bucket["near_ms"] += near_ms
                    bucket["near_boxes"] += len(near)
                self._note_640(size, ms)
                guard_ms += (ms + near_ms) * threads
                now = time.monotonic()
                if now - guard_t >= CPU_CHECK_SEC:
                    cpu_now = time.process_time()
                    ctx.state["cpu_pct"] = 100.0 * (cpu_now - guard_cpu) / (now - guard_t)  # rc13.10: ring_probe reads it
                    # rc13.11.15: what the detector itself cost: on the CPU its onnxruntime threads, on the GPU this thread
                    thr = time.thread_time()
                    det_s = thr - guard_thr if self.gpu else guard_ms / 1000.0
                    self._cpu_guard(ctx.state["cpu_pct"], 100.0 * det_s / (now - guard_t))
                    guard_t, guard_cpu, guard_thr, guard_ms = now, cpu_now, thr, 0.0
                if now - log_t >= LOG_EVERY:
                    # PLAN 0.33/0.34: one line a minute per mode (searching vs fighting) with the rate really
                    # kept, the cost of a detect and the boxes it sees, plus the whole process's CPU %, so a
                    # field recording shows whether the game had room to run.
                    window = now - log_t
                    cpu_now = time.process_time()
                    cpu_pct = 100.0 * (cpu_now - cpu_t) / window
                    thr_now = time.thread_time()
                    det_pct = 100.0 * (thr_now - thr_t) / window
                    thr_new = thread_cpu()
                    by_thread = {k: round(100.0 * (v - thr_cpu.get(k, 0.0)) / window) for k, v in thr_new.items()}
                    by_thread["native"] = round(max(0.0, cpu_pct - sum(by_thread.values())))  # OpenCV / driver threads
                    thr_cpu = thr_new
                    rec = ctx.recorder
                    parts, data = [], {}
                    for name, b in stats.items():
                        if not b["n"]:
                            continue
                        avg_ms, real_fps = b["ms"] / b["n"], b["n"] / window
                        per_frame = b["boxes"] / b["n"]
                        # the guard sees full + near per detect: what this mode really costs a core
                        duty = self._slow_down(name, (b["ms"] + b["near_ms"]) / b["n"], real_fps)
                        near_avg = b["near_ms"] / b["near_n"] if b["near_n"] else 0.0
                        near_per_frame = b["near_boxes"] / b["near_n"] if b["near_n"] else 0.0
                        near_part = (f" (+near {b['near_n']}x {near_avg:.0f} ms {near_per_frame:.2f} boxes)"
                                     if self.near else "")
                        parts.append(f"{name} {avg_ms:.0f} ms {real_fps:.1f}/s {duty * 100:.0f}%core "
                                     f"{per_frame:.2f} boxes{near_part}")
                        data[name] = {"ms": round(avg_ms), "fps": round(real_fps, 2), "duty": round(duty, 2),
                                      "boxes_per_frame": round(per_frame, 2), "threads": self.threads[name],
                                      "max_fps": self.fps[name], "fps_why": self.fps_why.get(name),
                                      # PLAN 0.47: near_ms / boxes per crop that RAN, near_runs how many;
                                      # ms_total = (full + near) averaged over every detect of this mode
                                      "near_runs": b["near_n"], "near_ms": round(near_avg, 1),
                                      "near_boxes_per_frame": round(near_per_frame, 2),
                                      "ms_total": round((b["ms"] + b["near_ms"]) / b["n"])}
                    ctx.log(f"[detect] {self.describe()}: " + " | ".join(parts) + f" | process cpu {cpu_pct:.0f}%")
                    # PLAN 1.10 B6: what the main tab shows (the game PC cannot read the log while hunting).
                    slowest = max(data.values(), key=lambda b: b["ms_total"], default=None)
                    ctx.state["detect_info"] = {"device": self.device, "size": self.size,
                                                "ms": slowest["ms_total"] if slowest else None,
                                                "width": rect.w}  # PLAN 1.11: px per step scales with it
                    if stats["search"]["n"]:
                        self._step_down(stats["search"]["ms"] / stats["search"]["n"])
                    if rec is not None:
                        gaps = sorted(ctx.state.get("probe_gaps") or ())
                        rec.event("detect_stats", cpu_pct=round(cpu_pct), size=self.size, provider=self.device,
                                  fight_size=self.night_size(self.fight_size), night=self._night,
                                  near_size=self._near_size() if self.near else 0,
                                  # rc13.8: what the fight loop and the hover_probe really managed
                                  fight_hz=(round(1000 * rec.counts.get("fight_beats", 0) / rec.counts["fight_ms"], 1)
                                            if rec.counts.get("fight_ms") else None),
                                  probe_interval_ms=(round(1000 * gaps[len(gaps) // 2]) if gaps else None),
                                  # rc13.10 (004836: 86-94 % cpu, 3 throttles): the cost of a detect and who
                                  # burns the CPU - this detector thread vs the rest of the bot (probes, grabs, UI)
                                  detect_ms=slowest["ms_total"] if slowest else None, cpu_why=self.cpu_why,
                                  load={"detector_pct": round(det_pct), "bot_pct": round(max(0.0, cpu_pct - det_pct)),
                                        # rc13.11.15: which thread burns it (% of one core)
                                        "threads": {k: v for k, v in sorted(by_thread.items(), key=lambda x: -x[1])
                                                    if v >= 3},
                                        "probes": rec.counts.get("hover_probe", 0) - self._probes_n,
                                        "ring_probes": rec.counts.get("ring_probe", 0) - self._rings_n},
                                  **data)
                        self._probes_n = rec.counts.get("hover_probe", 0)
                        self._rings_n = rec.counts.get("ring_probe", 0)
                        ctx.state["probe_gaps"] = []
                    stats = {mode_: _bucket() for mode_ in FPS_FLOOR}
                    log_t, cpu_t, thr_t = now, cpu_now, thr_now
                rest = self.period(mode) - (time.perf_counter() - start)
                if rest > 0:
                    self._kick.wait(rest)
                self._kick.clear()
                if mode == "fight" and ctx.recorder is not None:  # rc13.2: summary fight_fps = n / s fighting
                    ctx.recorder.count("fight_det_n")
                    ctx.recorder.count("fight_det_s", time.perf_counter() - start)
        finally:
            ctx.grabber.close_thread()
            with self._cond:
                self._stop = True
                self._cond.notify_all()
