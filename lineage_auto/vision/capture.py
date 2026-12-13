"""Screen capture.

mss handles are not thread-safe, so each thread gets its own. That keeps one
shared ScreenGrabber usable by every account session.
"""

import threading
import time

import cv2
import mss
import numpy as np


class ScreenGrabber:
    def __init__(self):
        self._local = threading.local()

    @property
    def _sct(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.MSS()
            self._local.sct = sct
        return sct

    def grab_bgra(self, rect):
        return np.array(self._sct.grab(rect.to_monitor()))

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
                fx, fy, fw, fh = self._box(self.full())
            except Exception:
                fw = 0
            x, y, w, h = self._box(rect)
            if fw and (x, y, w, h) != (fx, fy, fw, fh) and fx <= x and fy <= y and x + w <= fx + fw and y + h <= fy + fh:
                img = self._bgr(self.full())
                return None if img is None else img[y - fy:y - fy + h, x - fx:x - fx + w]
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
