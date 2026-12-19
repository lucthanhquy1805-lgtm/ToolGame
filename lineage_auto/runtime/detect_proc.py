"""rc13.11.11 A1: YOLOX on DirectML runs in a CHILD process.

G1RN30H 06/12: the NVIDIA D3D12 user-mode driver (nvwgf2umx_cfg.dll, 387.92 of 2017) killed main.exe twice in 2 h with
0xc0000005 while DirectML ran - Python cannot catch that. Now a driver crash kills only the child:
- ``yolox_mobs.REMOTE`` = a DetectorProcess: ``ensure_session`` returns a proxy, ``detect`` (and detect_near through it)
  sends the frame over a pipe and gets the centers back. Every caller (detector thread, combat crops, range probe)
  goes through it without knowing.
- a dead / hung child = ``on_crash(exit_code, n, cpu)`` (event detector_crash), the call raises DetectorDown (the
  detector thread keeps its last result, combat skips that crop), a new child starts on a thread (< RESTART_SEC).
- CPU_AFTER crashes within CRASH_WINDOW = the child is restarted on the CPU for the rest of the hunt
  (``cpu_fallback``; the session shows an orange line, the detector thread drops its GPU rates).
"""
import multiprocessing as mp
import threading
import time
from types import SimpleNamespace

import numpy as np

CALL_TIMEOUT = 5.0  # a detect on the game PC's GPU is ~50 ms; 5 s = the driver hangs
CRASH_WINDOW = 600.0
CPU_AFTER = 2
RESTART_SEC = 3.0  # the target (log line says what it really took)


class DetectorDown(RuntimeError):
    """The child died / is restarting: no detect this time."""


def _worker(conn, provider, threads):
    """Child process: own every ONNX session, answer ensure / detect until the pipe closes."""
    from ..vision import yolox_mobs

    yolox_mobs.PROVIDER, yolox_mobs.THREADS, yolox_mobs.REMOTE = provider, threads, None
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return  # the parent is gone
        try:
            if msg[0] == "ensure":
                sess = yolox_mobs.ensure_session(*msg[1:])
                inp = sess.get_inputs()[0]
                conn.send(("ok", yolox_mobs.session_device(sess), yolox_mobs.session_size(sess), inp.name,
                           dict(yolox_mobs.PROBES), list(yolox_mobs.FALLBACKS)))
            elif msg[0] == "detect":
                _op, shape, kwargs = msg
                frame = np.frombuffer(conn.recv_bytes(), np.uint8).reshape(shape)
                conn.send(("ok", yolox_mobs.detect(frame, **kwargs)))
            elif msg[0] == "stop":
                return
        except Exception as exc:  # a Python error is the caller's (missing model ...), not a crash
            conn.send(("err", f"{type(exc).__name__}: {exc}"))


class DetectorProcess:
    def __init__(self, provider, threads=0, on_crash=None, log=print, clock=time.monotonic):
        self.provider, self.threads = provider, threads
        self.on_crash, self.log, self.clock = on_crash, log, clock
        self.cpu_fallback = False
        self.crashes = []  # clock() of each crash within CRASH_WINDOW
        self.device = None
        self._lock = threading.Lock()
        self._proc = self._conn = None
        self._sessions = {}  # (map_key, size, threads) -> proxy; replayed into a restarted child
        self._closed = False
        self._spawn()

    # -- process
    def _spawn(self):
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=_worker, args=(child, self.provider, self.threads), daemon=True,
                           name="detector-proc")
        proc.start()
        child.close()
        self._proc, self._conn = proc, parent

    @property
    def pid(self):
        return self._proc.pid if self._proc is not None else None

    def alive(self):
        return self._conn is not None and self._proc is not None and self._proc.is_alive()

    def _crashed(self, why):
        """Under self._lock: the child is dead or hung."""
        proc, conn = self._proc, self._conn
        self._proc = self._conn = None
        try:
            if proc.is_alive():
                proc.kill()
            proc.join(1.0)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
        code = proc.exitcode
        now = self.clock()
        self.crashes = [t for t in self.crashes if now - t < CRASH_WINDOW] + [now]
        if len(self.crashes) >= CPU_AFTER and self.provider != "cpu":
            self.provider, self.cpu_fallback = "cpu", True
        elif self.device == "DmlExecutionProvider" and self.provider == "auto":
            self.provider = "gpu"  # no new speed race on a restart (RESTART_SEC)
        self.log(f"[detect] detector process died ({why}, exit code {code}) - crash {len(self.crashes)} in "
                 f"{CRASH_WINDOW / 60:.0f} min, restarting on {self.provider}")
        if self.on_crash is not None:
            try:
                self.on_crash(code, len(self.crashes), self.cpu_fallback)
            except Exception as exc:
                self.log(f"[detect] on_crash error: {exc}")
        if not self._closed:
            threading.Thread(target=self._restart, daemon=True, name="detector-restart").start()

    def _restart(self):
        t0 = time.perf_counter()
        with self._lock:
            if self._closed:
                return
            try:
                self._spawn()
                for key in list(self._sessions):
                    self._ensure_locked(*key)
            except Exception as exc:
                self.log(f"[detect] detector process restart failed: {exc}")
                if self._conn is not None:
                    self._crashed(f"restart: {exc}")
                return
        self.log(f"[detect] detector process restarted in {time.perf_counter() - t0:.1f} s on {self.device}")

    def _call_locked(self, msg, payload=None, timeout=CALL_TIMEOUT):
        if self._conn is None:
            raise DetectorDown("detector process restarting")
        try:
            self._conn.send(msg)
            if payload is not None:
                self._conn.send_bytes(payload)
            if not self._conn.poll(timeout):
                raise TimeoutError(f"no answer in {timeout:.0f} s")
            reply = self._conn.recv()
        except (EOFError, OSError, TimeoutError) as exc:
            self._crashed(type(exc).__name__)
            raise DetectorDown(str(exc)) from exc
        if reply[0] == "err":
            raise RuntimeError(reply[1])
        return reply[1:]

    # -- yolox_mobs API
    def _ensure_locked(self, map_key, size, threads):
        device, side, name, probes, fallbacks = self._call_locked(("ensure", map_key, size, threads), timeout=60.0)
        from ..vision import yolox_mobs

        yolox_mobs.PROBES.update(probes)
        yolox_mobs.FALLBACKS[:] = fallbacks
        yolox_mobs.LAST_DEVICE = self.device = device
        proxy = self._sessions.get((map_key, size, threads))
        if proxy is None:
            proxy = self._sessions[(map_key, size, threads)] = _Proxy()
        proxy.device, proxy.inputs = device, [SimpleNamespace(name=name, shape=[1, 3, side, side])]
        return proxy

    def session(self, map_key, size, threads):
        with self._lock:
            proxy = self._sessions.get((map_key, size, threads))
            return proxy if proxy is not None else self._ensure_locked(map_key, size, threads)

    def detect(self, frame, **kwargs):
        frame = np.ascontiguousarray(frame, dtype=np.uint8)
        with self._lock:
            return self._call_locked(("detect", frame.shape, kwargs), memoryview(frame).cast("B"))[0]

    def close(self):
        with self._lock:
            self._closed = True
            if self._conn is not None:
                try:
                    self._conn.send(("stop",))
                except Exception:
                    pass
            proc, self._proc, self._conn = self._proc, None, None
        if proc is not None:
            proc.join(2.0)
            if proc.is_alive():
                proc.kill()


class _Proxy:
    """Stands in for an onnxruntime session in the parent (session_device / session_size read it)."""
    device = "CPUExecutionProvider"
    inputs = ()

    def get_providers(self):
        return [self.device]

    def get_inputs(self):
        return self.inputs


def install(provider, threads=0, on_crash=None, log=print, shared=False):
    """Session start: DirectML providers (auto / gpu) detect in a child process; "cpu" stays in this process.
    rc13.11.49 ``shared`` (another account is hunting): a living child is kept for both (its pipe has its own lock);
    closing it would cut the other account's detector."""
    from ..vision import yolox_mobs

    old = yolox_mobs.REMOTE
    if shared and old is not None and not old._closed and provider != "cpu":
        return old
    yolox_mobs.REMOTE = None
    if old is not None:
        old.close()
    if provider == "cpu":
        return None
    try:
        import onnxruntime as ort

        if "DmlExecutionProvider" not in ort.get_available_providers():
            return None  # no DirectML build: auto = CPU in this process, gpu = the old load error
    except Exception:
        return None
    yolox_mobs.REMOTE = DetectorProcess(provider, threads, on_crash=on_crash, log=log)
    return yolox_mobs.REMOTE
