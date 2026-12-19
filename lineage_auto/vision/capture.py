"""Screen capture.

mss handles are not thread-safe, so each thread gets its own. That keeps one
shared ScreenGrabber usable by every account session.
"""

import collections
import ctypes
import threading
import time

import cv2
import mss
import numpy as np

_INTERP = {"linear": cv2.INTER_LINEAR, "cubic": cv2.INTER_CUBIC}
# rc13.11.44 module defaults; rc13.11.49: every account's grabber has its own (``mode`` / ``upscale`` / ``on_event`` /
# ``last_mode`` / ``ms``, set by session.start) - these stay for tools and old tests that build a grabber of their own
MODE = "auto"
UPSCALE = "cubic"
LAST_MODE = None  # "bitblt" / "mss": what the last grab really used (meta.json capture)
MS = collections.deque(maxlen=2000)  # (mode, ms) of the last grabs (summary capture_ms)
ON_EVENT = None  # callable(name, **data): capture_fallback
BLACK_V = 16  # a pixel whose every channel is under this is black
BLACK_SHARE = 0.9  # rc13.11.44: a BitBlt picture this black (PrintWindow read 100 %) = BitBlt does not work here
BLACK_CHECK_SEC = 30.0
BLACK_MIN_PX = 200_000  # only whole-client pictures are checked (a crop may be dark: night, a bar)


def black_share(img):
    return float((img[:, :, :3].max(axis=2) < BLACK_V).mean())


def fit_virtual(img, rect, upscale=None):
    """rc13.11.44: a picture of the real client box -> the virtual w x h the bot works in (UPSCALE)."""
    if getattr(rect, "virtual", False) and (img.shape[1], img.shape[0]) != (rect.w, rect.h):
        return cv2.resize(img, (rect.w, rect.h), interpolation=_INTERP.get(upscale or UPSCALE, cv2.INTER_LINEAR))
    return img


class ScreenGrabber:
    def __init__(self):
        self._local = threading.local()
        self.mode = self.upscale = self.on_event = None  # rc13.11.49: this account's (None = the module default)
        self.last_mode = None
        self.ms = collections.deque(maxlen=2000)

    def _mode(self):
        return self.mode or MODE

    def _emit(self, name, **data):
        fn = self.on_event or ON_EVENT
        if fn is not None:
            try:
                fn(name, **data)
            except Exception:
                pass

    @property
    def _sct(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.MSS()
            self._local.sct = sct
        return sct

    def _mss(self, rect):
        return np.array(self._sct.grab(rect.to_monitor()))

    def grab_bgra(self, rect):
        return fit_virtual(self._mss(rect), rect, self.upscale)

    def grab_bgr(self, rect):
        return cv2.cvtColor(self.grab_bgra(rect), cv2.COLOR_BGRA2BGR)

    def grab_gray(self, rect):
        return cv2.cvtColor(self.grab_bgra(rect), cv2.COLOR_BGRA2GRAY)

    def close_thread(self):
        sct = getattr(self._local, "sct", None)
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            self._local.sct = None


class _Gdi:
    """ctypes GDI with its own function prototypes (64-bit handles), loaded on first use (offline tools never)."""

    def __init__(self):
        from ctypes import wintypes as wt

        self.wt = wt
        u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        for f, res, args in (
            (u.GetWindowDC, wt.HDC, [wt.HWND]), (u.ReleaseDC, ctypes.c_int, [wt.HWND, wt.HDC]),
            (u.GetWindowRect, wt.BOOL, [wt.HWND, ctypes.POINTER(wt.RECT)]),
            (g.CreateCompatibleDC, wt.HDC, [wt.HDC]), (g.DeleteDC, wt.BOOL, [wt.HDC]),
            (g.CreateDIBSection, wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                                              wt.HANDLE, wt.DWORD]),
            (g.SelectObject, wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]), (g.DeleteObject, wt.BOOL, [wt.HGDIOBJ]),
            (g.BitBlt, wt.BOOL, [wt.HDC] + [ctypes.c_int] * 4 + [wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]),
            (g.GdiFlush, wt.BOOL, []),
        ):
            f.restype, f.argtypes = res, args
        self.u, self.g = u, g


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32),
                ("colors", ctypes.c_uint32)]


SRCCOPY = 0x00CC0020
DIB_CACHE = 4  # bitmaps kept per thread (the whole client + a few crop sizes)


class WindowGrabber(ScreenGrabber):
    """rc13.11.44: BitBlt from the game window's own DC (G1RN30H 16/12: right even under the console, 11-37 ms;
    PrintWindow was 100 % black). Same interface as ScreenGrabber; a rect without ``hwnd`` / MODE "mss" / a window
    whose BitBlt reads black (auto) goes through mss. One memory DC + up to DIB_CACHE DIB sections per thread, the
    window DC released after every grab, all freed by close_thread."""

    _gdi = None

    def __init__(self):
        super().__init__()
        self.fallback = {}  # hwnd -> black share: BitBlt read black there, mss from then on (auto)
        self._checked = {}  # hwnd -> time of the last black check

    @classmethod
    def gdi(cls):
        if cls._gdi is None:
            cls._gdi = _Gdi()
        return cls._gdi

    def _use_bitblt(self, rect):
        hwnd = getattr(rect, "hwnd", 0)
        mode = self._mode()
        return bool(hwnd) and mode != "mss" and not (mode == "auto" and hwnd in self.fallback)

    def _dib(self, gdi, w, h):
        loc = self._local
        if getattr(loc, "mem", None) is None:
            loc.mem, loc.dibs, loc.old = gdi.g.CreateCompatibleDC(None), collections.OrderedDict(), None
            if not loc.mem:
                loc.mem = None
                raise OSError("CreateCompatibleDC failed")
        got = loc.dibs.get((w, h))
        if got is None:
            bmi = _BMIH(ctypes.sizeof(_BMIH) - 4, w, -h, 1, 32, 0, 0, 0, 0, 0, 0, 0)  # top-down BGRA
            bits = ctypes.c_void_p()
            hbmp = gdi.g.CreateDIBSection(loc.mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
            if not hbmp or not bits.value:
                raise OSError("CreateDIBSection failed")
            got = loc.dibs[(w, h)] = (hbmp, bits.value)
            while len(loc.dibs) > DIB_CACHE:
                (_k, (old_bmp, _b)) = loc.dibs.popitem(last=False)
                self._select(gdi, loc.dibs[next(reversed(loc.dibs))][0])  # never delete a selected bitmap
                gdi.g.DeleteObject(old_bmp)
        else:
            loc.dibs.move_to_end((w, h))
        self._select(gdi, got[0])
        return got

    def _select(self, gdi, hbmp):
        prev = gdi.g.SelectObject(self._local.mem, hbmp)
        if self._local.old is None:
            self._local.old = prev  # the DC's own 1x1 bitmap, put back before the DC is deleted

    def _bitblt(self, rect):
        gdi = self.gdi()
        hwnd = rect.hwnd
        w, h = int(rect.rw or rect.w), int(rect.rh or rect.h)
        wr = gdi.wt.RECT()
        if not gdi.u.GetWindowRect(hwnd, ctypes.byref(wr)):
            raise OSError("GetWindowRect failed")
        hbmp, bits = self._dib(gdi, w, h)
        src = gdi.u.GetWindowDC(hwnd)
        if not src:
            raise OSError("GetWindowDC failed")
        try:
            ok = gdi.g.BitBlt(self._local.mem, 0, 0, w, h, src, int(rect.x) - wr.left, int(rect.y) - wr.top, SRCCOPY)
        finally:
            gdi.u.ReleaseDC(hwnd, src)
        if not ok:
            raise OSError("BitBlt failed")
        gdi.g.GdiFlush()
        return np.ctypeslib.as_array((ctypes.c_uint8 * (w * h * 4)).from_address(bits)).reshape(h, w, 4).copy()

    def _black_check(self, rect, img):
        """auto: a whole-client BitBlt picture > BLACK_SHARE black while mss sees the window = mss from now on."""
        now = time.monotonic()
        if self._mode() != "auto" or img.shape[0] * img.shape[1] < BLACK_MIN_PX or now - self._checked.get(rect.hwnd, -1e9) < BLACK_CHECK_SEC:
            return img
        self._checked[rect.hwnd] = now
        share = black_share(img)
        if share <= BLACK_SHARE:
            return img
        other = self._mss(rect)
        if black_share(other) > BLACK_SHARE:
            return img  # the game itself is black (a loading screen): BitBlt is not at fault
        self.fallback[rect.hwnd] = round(100 * share, 1)
        self._emit("capture_fallback", black_pct=round(100 * share, 1), to="mss")
        return other

    def grab_bgra(self, rect):
        global LAST_MODE
        t0 = time.perf_counter()
        self._sct  # mss turns on per-monitor DPI awareness when it is made: the same moment as before BitBlt (px of clicks)
        img = None
        mode = None
        if self._use_bitblt(rect):
            try:
                img = self._black_check(rect, self._bitblt(rect))
                mode = "bitblt" if rect.hwnd not in self.fallback else "mss"
            except Exception as exc:
                if self._mode() == "bitblt":
                    raise
                self.fallback[rect.hwnd] = str(exc)  # auto: a GDI error = mss for this window
                self._emit("capture_fallback", error=str(exc), to="mss")
        if img is None:
            img = self._mss(rect)
            mode = "mss"
        LAST_MODE = self.last_mode = mode
        ms = (mode, round(1000 * (time.perf_counter() - t0), 1))
        MS.append(ms)
        self.ms.append(ms)
        return fit_virtual(img, rect, self.upscale)

    def close_thread(self):
        super().close_thread()
        loc = self._local
        mem = getattr(loc, "mem", None)
        if mem is None:
            return
        gdi = self.gdi()
        if loc.old:
            gdi.g.SelectObject(mem, loc.old)
        for hbmp, _bits in loc.dibs.values():
            gdi.g.DeleteObject(hbmp)
        gdi.g.DeleteDC(mem)
        loc.mem, loc.dibs, loc.old = None, None, None


def capture_ms(grabs=None):
    """rc13.11.44: summary capture_ms {mode: {p50, p90, n}} of the last grabs (rc13.11.49: ``grabs`` = one account's
    grabber.ms; None = every grab of the process)."""
    out = {}
    for mode in ("bitblt", "mss"):
        v = sorted(ms for m, ms in list(MS if grabs is None else grabs) if m == mode)
        if v:
            out[mode] = {"p50": v[len(v) // 2], "p90": v[min(len(v) - 1, int(len(v) * 0.9))], "n": len(v)}
    return out


BEAT_FRAME_MAX_SEC = 0.1  # rc13.11.34 (hằng số nội bộ): a beat's shared picture is never older than this


class BeatGrabber:
    """rc13.11.34 (2) (232611: fight_loop_ms checks 40 / dead 34 / body 25 / rest 33 ms - each step took its own
    1280x960 picture): inside a fight beat (``begin`` .. ``end``, on the calling thread only) every reader shares ONE
    picture. Any input the bot sends (``token()`` changed: a move, a click, a key) or BEAT_FRAME_MAX_SEC takes a new
    one; other threads (the detector) always grab their own. A smaller box inside the client (``full()``: the EXP text,
    a crop) is cut from that one picture. Everything else is the wrapped grabber's."""

    def __init__(self, inner, token=lambda: 0, full=None):
        self.inner, self.token, self.full = inner, token, full
        self._local = threading.local()
        self.grabs = self.shared = 0  # picture taken / served from the beat's own (fight_loop_ms "grab" counts)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def begin(self):
        self._local.on, self._local.frame = True, None

    def end(self):
        self._local.on, self._local.frame = False, None

    @staticmethod
    def _box(rect):
        return (getattr(rect, "x", 0), getattr(rect, "y", 0), getattr(rect, "w", 0), getattr(rect, "h", 0))

    def _bgr(self, rect):
        loc = self._local
        if not getattr(loc, "on", False):
            return None
        if self.full is not None:
            try:
                full = self.full()
                fx, fy, fw, fh = self._box(full)
            except Exception:
                fw = 0
            x, y, w, h = self._box(rect)
            if fw and (x, y, w, h) != (fx, fy, fw, fh):
                lx, ly = x - fx, y - fy
                if getattr(full, "virtual", False):  # rc13.11.44: the sub box's origin in the full picture's px
                    lx, ly = (int(round(v)) for v in full.to_local(x, y))
                if lx >= 0 and ly >= 0 and lx + w <= fw and ly + h <= fh:
                    img = self._bgr(full)
                    return None if img is None else img[ly:ly + h, lx:lx + w]
        key = (getattr(rect, "x", 0), getattr(rect, "y", 0), getattr(rect, "w", 0), getattr(rect, "h", 0), self.token())
        got = loc.frame
        if got is not None and got[0] == key and time.monotonic() - got[1] <= BEAT_FRAME_MAX_SEC:
            self.shared += 1
            return got[2]
        img = self.inner.grab_bgr(rect)
        self.grabs += 1
        loc.frame = (key, time.monotonic(), img)
        return img

    def grab_bgr(self, rect):
        img = self._bgr(rect)
        return self.inner.grab_bgr(rect) if img is None else img.copy()  # a reader may draw on its picture

    def grab_bgra(self, rect):
        img = self._bgr(rect)
        return self.inner.grab_bgra(rect) if img is None else cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)

    def grab_gray(self, rect):
        img = self._bgr(rect)
        return self.inner.grab_gray(rect) if img is None else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
