"""Game window discovery and geometry."""
import ctypes
import ctypes.wintypes
import os
import time
from dataclasses import dataclass

import win32con
import win32gui
import win32process

GAME_TITLE_HINTS = ("lineage", "리니지")
IDE_TITLE_HINTS = ("cursor", "visual studio", "code", ".py", "pycharm")
# The Lineage Classic client exe (PLAN A10: "Program Files (x86)/NC/Lineage Classic/LC.exe").
GAME_EXE_NAMES = ("lc.exe",)
# Never the game, even with "lineage" in the title (a folder or web page named after it).
NON_GAME_EXE_NAMES = (
    "explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe", "whale.exe", "opera.exe", "brave.exe",
    "teamviewer.exe", "tv_w32.exe", "tv_x64.exe", "notepad.exe", "code.exe", "cursor.exe",
    "python.exe", "pythonw.exe", "main.exe", "windowsterminal.exe", "cmd.exe", "powershell.exe",
)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def process_exe(pid):
    """Lower-case exe file name of a process, "" if unreadable.

    The limited-information right also works on an elevated game client.
    """
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


@dataclass(frozen=True)
class ClientRect:
    """Screen position and size of a window's client area."""

    x: int
    y: int
    w: int
    h: int
    # rc13.11.44: the virtual 1280x960 frame - (rw, rh) = the real client size on screen (0 = same as w, h); the bot
    # sees w x h, every point goes out through to_screen (sx = rw / w, sy = rh / h); hwnd for the BitBlt grabber
    rw: int = 0
    rh: int = 0
    hwnd: int = 0

    @property
    def virtual(self):
        return bool(self.rw or self.rh) and (self.rw, self.rh) != (self.w, self.h)

    @property
    def scale(self):
        """(sx, sy): real screen px per virtual px."""
        return ((self.rw or self.w) / self.w, (self.rh or self.h) / self.h) if self.virtual else (1.0, 1.0)

    def to_monitor(self):
        return {"top": self.y, "left": self.x, "width": self.rw or self.w, "height": self.rh or self.h}

    def to_screen(self, local_x, local_y):
        if not self.virtual:
            return self.x + int(local_x), self.y + int(local_y)
        sx, sy = self.scale
        return self.x + int(round(local_x * sx)), self.y + int(round(local_y * sy))

    def to_local(self, screen_x, screen_y):
        """Screen px -> this rect's (virtual) px; the inverse of to_screen."""
        if not self.virtual:
            return screen_x - self.x, screen_y - self.y
        sx, sy = self.scale
        return (screen_x - self.x) / sx, (screen_y - self.y) / sy

    def contains(self, screen_x, screen_y):
        return 0 <= screen_x - self.x < (self.rw or self.w) and 0 <= screen_y - self.y < (self.rh or self.h)

    def sub(self, x0, y0, w, h):
        """The box (x0, y0, w, h) in this rect's px as a rect of its own (grabbed at w x h, virtual or not)."""
        if not self.virtual:
            return ClientRect(self.x + int(x0), self.y + int(y0), int(w), int(h), hwnd=self.hwnd)
        sx, sy = self.scale
        x, y = self.to_screen(x0, y0)
        return ClientRect(x, y, int(w), int(h), max(1, int(round(w * sx))), max(1, int(round(h * sy))), self.hwnd)


VIRTUAL_SIZE = (1280, 960)  # rc13.11.44: what every reader / rule was measured at
VIRTUAL_TOL = 2  # session.CLIENT_TOL: a client within this many px of 1280x960 is used as it is


def virtual_on(mode, w, h):
    """rc13.11.44: does the bot see the client through the virtual 1280x960 frame? auto = only when it is off by
    more than VIRTUAL_TOL px."""
    if mode == "on":
        return True
    if mode == "off":
        return False
    return abs(int(w) - VIRTUAL_SIZE[0]) > VIRTUAL_TOL or abs(int(h) - VIRTUAL_SIZE[1]) > VIRTUAL_TOL


def game_rect(real, mode="auto", hwnd=0):
    """rc13.11.44: the rect the bot works in - the client itself, or 1280x960 virtual px mapped onto it."""
    if not isinstance(real, ClientRect):
        return real  # test doubles
    if virtual_on(mode, real.w, real.h) and real.w > 0 and real.h > 0:
        return ClientRect(real.x, real.y, VIRTUAL_SIZE[0], VIRTUAL_SIZE[1], real.w, real.h, hwnd or real.hwnd)
    return ClientRect(real.x, real.y, real.w, real.h, hwnd=hwnd or real.hwnd)


class WindowPicker:
    @staticmethod
    def _owned_by_us(hwnd):
        """True for our own windows.

        The tool's title contains "Lineage" too, so without this check it can
        pick itself as the game window.
        """
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            return pid == os.getpid()
        except Exception:
            return False

    @staticmethod
    def list_windows():
        """Visible top-level windows as {"title (WxH) [exe:pid]": hwnd}, ours excluded.

        The pid keeps two clients with the same title apart (two characters on one PC).
        """
        windows = {}

        def callback(hwnd, _extra):
            if win32gui.IsWindowVisible(hwnd) and not WindowPicker._owned_by_us(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                w, h = right - left, bottom - top
                if title and w > 100 and h > 100:
                    try:
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    except Exception:
                        pid = 0
                    exe = process_exe(pid) if pid else ""
                    windows[f"{title} ({w}x{h}) [{exe or '?'}:{pid}]"] = hwnd
            return True

        win32gui.EnumWindows(callback, None)
        return windows

    @staticmethod
    def label_exe(label):
        """Exe name from a list_windows label, "" for old labels without one."""
        if not label.endswith("]") or " [" not in label:
            return ""
        return label.rsplit(" [", 1)[1][:-1].rsplit(":", 1)[0].lower()

    @staticmethod
    def guess_game_titles(windows):
        """LC.exe windows; if none, Lineage-looking titles that are not a known non-game app."""
        by_exe = [label for label in windows if WindowPicker.label_exe(label) in GAME_EXE_NAMES]
        if by_exe:
            return by_exe
        picks = []
        for label in windows:
            low = label.lower()
            if WindowPicker.label_exe(label) in NON_GAME_EXE_NAMES:
                continue
            if any(bad in low for bad in IDE_TITLE_HINTS):
                continue
            if any(hint in low for hint in GAME_TITLE_HINTS):
                picks.append(label)
        return picks


class GameWindow:
    """A single game client. One per account."""

    def __init__(self, hwnd=None, title=""):
        self.hwnd = hwnd
        self.title = title

    @property
    def attached(self):
        return bool(self.hwnd)

    def is_alive(self):
        try:
            return bool(self.hwnd) and win32gui.IsWindow(self.hwnd)
        except Exception:
            return False

    def client_rect(self):
        try:
            origin = win32gui.ClientToScreen(self.hwnd, (0, 0))
            _, _, w, h = win32gui.GetClientRect(self.hwnd)
            return ClientRect(origin[0], origin[1], w, h)
        except Exception:
            return ClientRect(0, 0, 1280, 960)

    def resize_client(self, w, h):
        """rc12.1: make the CLIENT area w x h, top-left corner kept, never maximized. None on success, else why.

        The frame is measured on the real window (window rect - client rect), not computed with
        AdjustWindowRectEx: same answer for a plain style, still right when the menu or frame is unusual.
        A second pass corrects what the first one missed (the game may snap its size)."""
        try:
            if win32gui.IsIconic(self.hwnd) or win32gui.GetWindowPlacement(self.hwnd)[1] == win32con.SW_SHOWMAXIMIZED:
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
            for _ in range(2):
                left, top, right, bottom = win32gui.GetWindowRect(self.hwnd)
                _, _, cw, ch = win32gui.GetClientRect(self.hwnd)
                if (cw, ch) == (w, h):
                    return None
                win32gui.SetWindowPos(self.hwnd, 0, 0, 0, right - left + w - cw, bottom - top + h - ch,
                                      win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
                time.sleep(0.1)
            _, _, cw, ch = win32gui.GetClientRect(self.hwnd)
            return None if (cw, ch) == (w, h) else f"client stays {cw}x{ch}"
        except Exception as exc:  # pywintypes.error: access denied when the game runs elevated and we do not
            return str(exc)

    def activate(self):
        try:
            win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(self.hwnd)
            time.sleep(0.05)
            return True
        except Exception:
            return False

    def is_foreground(self):
        try:
            return win32gui.GetForegroundWindow() == self.hwnd
        except Exception:
            return False
