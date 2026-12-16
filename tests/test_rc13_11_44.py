"""rc13.11.44 (multi-PC bước 1: one account in a ~956x717 window, G1RN30H 16/12 cap_test): the virtual 1280x960 frame.

ctx.rect() = 1280x960 virtual px over the real client (scan.virtual_frame auto / on / off), every point out through
rect.to_screen (sx = client_w / 1280, sy = client_h / 960), every picture scaled up to 1280x960 (scan.virtual_upscale),
no resize while it is on; WindowGrabber = BitBlt from the window DC (scan.capture_mode, black > 90 % = mss + event);
meta.json client_real / virtual / scale / capture, summary capture_ms. The reader comparison on real frames is
tests/multi_pc_buoc1.py (docs/MULTI_PC_BUOC1.md); the cap_out pictures of the real windows are read here.
Run: python tests/test_rc13_11_44.py"""
import glob
import json
import os
import shutil
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from lineage_auto.config.models import AccountSettings, ScanSettings  # noqa: E402
from lineage_auto.vision import capture, exp_watch  # noqa: E402
from lineage_auto.winapi.window import ClientRect, game_rect, virtual_on  # noqa: E402

FAILS = []
WINDOWS = ((954, 715, 960, 34), (956, 717, 1, 33))  # the two clients of cap_out_20261216_222741
CAP_GLOB = r"C:\Tool\cap_test\cap_out_20261216_222741\r*_w*_bitblt.jpg"


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _rect(w, h, x, y, mode="auto"):
    return game_rect(ClientRect(x, y, w, h), mode, hwnd=7)


def test_round_trip():
    for w, h, x, y in WINDOWS:
        r = _rect(w, h, x, y)
        check(r.virtual and (r.w, r.h) == (1280, 960) and r.to_monitor() == {"top": y, "left": x, "width": w,
                                                                           "height": h}, f"{w}x{h}: virtual 1280x960")
        worst = 0.0
        for vx in range(0, 1280, 7):
            for vy in range(0, 960, 11):
                lx, ly = r.to_local(*r.to_screen(vx, vy))
                worst = max(worst, abs(lx - vx), abs(ly - vy))
        check(worst <= 1.0, f"{w}x{h} at ({x}, {y}): virtual -> screen -> virtual off by <= 1 px (max {worst:.2f})")
        sx, sy = r.scale
        check(abs(sx - w / 1280) < 1e-9 and abs(sy - h / 960) < 1e-9, f"{w}x{h}: per axis scale {sx:.4f} x {sy:.4f}")
        drop = r.to_screen(590, 860)
        want = (x + round(590 * w / 1280), y + round(860 * h / 960))
        check(drop == want, f"{w}x{h}: chat drop 590 / 860 -> screen {drop} (want {want})")
        # combat._chat_drop: scan.chat_drop_x * rect.w / 1280 = the same point (factor 1 inside the frame)
        from lineage_auto.features.combat import CombatFeature
        fake = types.SimpleNamespace(account=types.SimpleNamespace(scan=types.SimpleNamespace(chat_drop_x=590,
                                                                                               chat_drop_y=860)))
        check(CombatFeature._chat_drop(fake, r) == want, f"{w}x{h}: combat._chat_drop goes through the frame")
        check(r.contains(x + w - 1, y + h - 1) and not r.contains(x + w, y), f"{w}x{h}: contains = the real client")


def test_modes():
    check(not virtual_on("auto", 1280, 960) and not virtual_on("auto", 1282, 958), "auto: 1280x960 +-2 px = off")
    check(virtual_on("auto", 956, 717) and virtual_on("auto", 1283, 960), "auto: off by > 2 px = on")
    check(virtual_on("on", 1280, 960) and not virtual_on("off", 956, 717), "on / off are what they say")
    r = _rect(1280, 960, 5, 6)
    check(not r.virtual and r.to_screen(10.7, 3) == (15, 9) and r.to_local(15, 9) == (10, 3),
          "a 1280x960 client: the old arithmetic exactly (int, no scale)")
    off = _rect(956, 717, 1, 33, "off")
    check((off.w, off.h) == (956, 717) and not off.virtual, "off: the real client as it is")
    check(game_rect(types.SimpleNamespace(x=0, y=0, w=10, h=10), "on") is not None, "a test double rect passes")
    s = ScanSettings.from_dict({"virtual_frame": "x", "capture_mode": "bitblt", "virtual_upscale": "cubic"})
    check((s.virtual_frame, s.capture_mode, s.virtual_upscale) == ("auto", "bitblt", "cubic"), "settings load / bad = default")
    d = AccountSettings.from_dict(AccountSettings().to_dict()).scan
    check((d.virtual_frame, d.capture_mode) == ("auto", "auto"), "settings round trip")


def test_fit_client():
    from lineage_auto.runtime import session as sess

    calls = []

    class Win:
        def client_rect(self):
            return ClientRect(1, 33, 956, 717)

        def resize_client(self, w, h):
            calls.append((w, h))
            return "kept"

    check(sess.fit_client(Win(), print, "auto") is None and not calls, "virtual auto: no resize, start allowed")
    check(sess.fit_client(Win(), print, "on") is None and not calls, "virtual on: no resize")
    bad = sess.fit_client(Win(), lambda m: None, "off")
    check(bad is not None and calls == [(1280, 960)], "virtual off: the old resize (and refusal)")


class _Inner:
    """A grabber of a 1280x960 'game' shown in a 956x717 client at (1, 33): what the screen holds."""

    def __init__(self):
        rng = np.random.default_rng(44)
        self.game = (rng.random((960, 1280, 3)) * 255).astype(np.uint8)
        self.screen = np.zeros((800, 1000, 3), np.uint8)
        self.screen[33:33 + 717, 1:1 + 956] = cv2.resize(self.game, (956, 717), interpolation=cv2.INTER_AREA)
        self.n = 0

    def grab_bgr(self, rect):
        self.n += 1
        m = rect.to_monitor()
        img = self.screen[m["top"]:m["top"] + m["height"], m["left"]:m["left"] + m["width"]]
        return capture.fit_virtual(img, rect)


def test_grab_and_beat():
    inner = _Inner()
    full = _rect(956, 717, 1, 33)
    img = inner.grab_bgr(full)
    check(img.shape == (960, 1280, 3), "a virtual grab is 1280x960")
    diff = float(np.abs(img.astype(int) - cv2.resize(cv2.resize(inner.game, (956, 717), interpolation=cv2.INTER_AREA),
                                                     (1280, 960), interpolation=capture._INTERP[capture.UPSCALE])
                                          .astype(int)).mean())
    check(diff < 1.0, f"= the client scaled up ({diff:.2f})")
    box = exp_watch.roi(full)
    sub = inner.grab_bgr(box)
    check(sub.shape[:2] == (box.h, box.w) == (24, 96), f"EXP crop: virtual size {sub.shape[:2]}")
    beat = capture.BeatGrabber(inner, full=lambda: full)
    beat.begin()
    whole = beat.grab_bgr(full)
    n = inner.n
    cut = beat.grab_bgr(box)
    beat.end()
    lx, ly = (round(v) for v in full.to_local(box.x, box.y))
    check(inner.n == n and np.array_equal(cut, whole[ly:ly + 24, lx:lx + 96]), "beat: the crop is cut from the beat picture")
    check(abs(lx - 120) <= 1 and abs(ly - 772) <= 1, f"beat crop origin ({lx}, {ly}) ~ EXP ROI (120, 772)")
    d = float(np.abs(cut.astype(int) - sub.astype(int)).mean())
    check(d < 40, f"crop from the beat ~ the crop grabbed alone ({d:.1f})")


def test_black_fallback():
    g = capture.WindowGrabber()
    rect = ClientRect(0, 0, 640, 480, hwnd=99)
    events = []
    capture.MODE, capture.ON_EVENT = "auto", lambda name, **kw: events.append((name, kw))
    try:
        g._bitblt = lambda r: np.zeros((480, 640, 4), np.uint8)
        g._mss = lambda r: np.full((480, 640, 4), 120, np.uint8)
        img = g.grab_bgra(rect)
        check(99 in g.fallback and events and events[0][0] == "capture_fallback" and img.mean() > 100,
              "auto: black BitBlt + a visible mss picture = mss + event capture_fallback")
        check(capture.LAST_MODE == "mss" and g.grab_bgra(rect).mean() > 100, "then mss for that window")
        g2, events[:] = capture.WindowGrabber(), []
        g2._bitblt = lambda r: np.zeros((480, 640, 4), np.uint8)
        g2._mss = lambda r: np.zeros((480, 640, 4), np.uint8)
        g2.grab_bgra(rect)
        check(not g2.fallback and not events, "both black (a loading screen) = BitBlt kept")
        capture.MODE = "mss"
        g3 = capture.WindowGrabber()
        g3._bitblt = lambda r: (_ for _ in ()).throw(AssertionError("no BitBlt in mss mode"))
        g3._mss = lambda r: np.full((480, 640, 4), 5, np.uint8)
        g3.grab_bgra(rect)
        check(capture.LAST_MODE == "mss", "mode mss: never BitBlt")
        check("mss" in capture.capture_ms(), f"capture_ms {capture.capture_ms()}")
    finally:
        capture.MODE, capture.ON_EVENT = "auto", None


def test_bitblt_real():
    """Windows: BitBlt of a real window (a Tk window of 4 solid colour bands) reads exactly what it drew (mss on a
    scaled desktop sits a few px off and shows the Windows 11 rounded corners), GDI objects stay bounded, close_thread
    frees them."""
    if os.name != "nt":
        print("-- not Windows: skipped")
        return
    import ctypes
    import tkinter as tk
    from ctypes import wintypes as wt

    u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u32.GetGuiResources.restype, u32.GetGuiResources.argtypes = wt.DWORD, [wt.HANDLE, wt.DWORD]
    k32.GetCurrentProcess.restype = wt.HANDLE
    gdi = lambda: u32.GetGuiResources(k32.GetCurrentProcess(), 0)  # noqa: E731
    root = tk.Tk()
    root.geometry("320x240+120+120")
    root.attributes("-topmost", True)
    cv = tk.Canvas(root, width=320, height=240, highlightthickness=0)
    cv.pack()
    for i, col in enumerate(("#c03030", "#30c030", "#3030c0", "#e0e040")):
        cv.create_rectangle(i * 80, 0, i * 80 + 80, 240, fill=col, outline=col)
    for _ in range(20):
        root.update()
    import win32gui

    hwnd = int(root.wm_frame(), 16)
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    _l, _t, w, h = win32gui.GetClientRect(hwnd)
    rect = ClientRect(x, y, w, h, hwnd=hwnd)
    g = capture.WindowGrabber()
    capture.MODE = "bitblt"
    want = ((48, 48, 192), (48, 192, 48), (192, 48, 48), (64, 224, 224))  # BGR of the bands
    try:
        for i in range(300):
            g.grab_bgr(ClientRect(x, y, w - (i % 6), h, hwnd=hwnd))  # 6 sizes > DIB_CACHE: evictions too
        start = gdi()
        for i in range(300):
            g.grab_bgr(ClientRect(x, y, w - (i % 6), h, hwnd=hwnd))
        check(start > 0 and gdi() <= start, f"300 more BitBlt grabs: GDI objects {start} -> {gdi()}")
        a = g.grab_bgr(rect)
        got = [tuple(int(v) for v in a[h // 2, i * 80 + 40]) for i in range(4)]
        check(a.shape == (h, w, 3) and all(max(abs(p - q) for p, q in zip(g_, w_)) <= 8 for g_, w_ in zip(got, want)),
              f"BitBlt reads the drawn bands {got}")
        before = gdi()
        g.close_thread()
        check(gdi() < before, f"close_thread frees the DC + bitmaps ({before} -> {gdi()})")
        v = g.grab_bgr(game_rect(ClientRect(x, y, w, h), "on", hwnd))
        check(v.shape == (960, 1280, 3) and abs(float(v[480, 80, 2]) - 0xc0) < 10, "a virtual BitBlt grab is 1280x960")
        g.close_thread()
    finally:
        capture.MODE = "auto"
        root.destroy()


def test_meta():
    from lineage_auto.runtime.recorder import Recorder

    tmp = tempfile.mkdtemp()
    try:
        acc = AccountSettings()
        acc.scan.virtual_upscale = "cubic"
        rec = Recorder(acc, "hunt", rect=_rect(956, 717, 1, 33), root=tmp, light=True)
        meta = json.load(open(os.path.join(rec.path, "meta.json"), encoding="utf-8"))
        check(meta["client_real"] == [956, 717] and meta["virtual"] is True and meta["window"] == [1280, 960]
              and meta["scale"] == [round(956 / 1280, 4), round(717 / 960, 4)] and meta["upscale"] == "cubic"
              and meta["capture"], f"meta {[meta[k] for k in ('client_real', 'virtual', 'scale', 'capture')]}")
        check("capture_ms" in rec.summary(), "summary capture_ms")
        rec2 = Recorder(acc, "hunt", rect=_rect(1280, 960, 0, 0), root=tmp, light=True)
        meta = json.load(open(os.path.join(rec2.path, "meta.json"), encoding="utf-8"))
        check(meta["virtual"] is False and meta["client_real"] == [1280, 960] and meta["scale"] == [1.0, 1.0],
              "1280x960: virtual false")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_cap_out():
    """The real 954 / 956 windows scaled to 1280x960 read the HUD and the party panel (cap_test 16/12)."""
    files = sorted(glob.glob(CAP_GLOB))
    if not files:
        print("-- cap_out pictures not on this machine: skipped")
        return
    from lineage_auto.vision import party_bars
    from lineage_auto.vision.hud_numbers import HudNumberReader

    hud, want = HudNumberReader(), {954: ((307, 307), (123, 123)), 956: ((220, 220), (371, 371))}
    for up in ("linear", "cubic"):
        capture.UPSCALE = up
        bad = []
        for f in files:
            img = cv2.cvtColor(cv2.imread(f), cv2.COLOR_BGR2BGRA)
            h, w = img.shape[:2]
            big = cv2.cvtColor(capture.fit_virtual(img, game_rect(ClientRect(0, 0, w, h), "on")), cv2.COLOR_BGRA2BGR)
            v = hud.read(big)
            rows = party_bars.read_panel(big)
            if (v["hp"], v["mp"]) != want[w] or len(rows) != 2 or any(r["hp"] < 95 for r in rows):
                bad.append(os.path.basename(f))
        check(not bad, f"cap_out {up}: {len(files)} pictures read HUD + 2 party rows ({bad[:3]})")
    capture.UPSCALE = "cubic"


TESTS = [test_round_trip, test_modes, test_fit_client, test_grab_and_beat, test_black_fallback, test_bitblt_real,
         test_meta, test_cap_out]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("rc13.11.44 tests OK")
