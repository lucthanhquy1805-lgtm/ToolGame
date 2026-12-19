"""Game-level input actions on top of a backend."""
import collections
import time
from contextlib import nullcontext

from .arbiter import RESTORE_SETTLE_SEC

MOVING = [0, 0]  # [moves begun + ended, in flight]: the 2-account stop watch counts only cursor travel while both stay


def moves():
    """(sequence, in flight) of every bot mouse move in this process (rc13.11.49 stop watch)."""
    return MOVING[0], MOVING[1]


class _Moving:
    """Around a backend.move (or a title-bar click): the stop watch must not count that travel as a person's."""
    __slots__ = ()

    def __enter__(self):
        MOVING[1] += 1
        MOVING[0] += 1

    def __exit__(self, *exc):
        MOVING[0] += 1
        MOVING[1] -= 1


_MOVE = _Moving()


class InputController:
    """Mouse/keyboard actions in screen coordinates.

    Deliberately free of game logic so features stay testable and a future
    background (PostMessage) backend can slot in unchanged.
    """

    def __init__(self, backend, key_repeat_gap=0.06, arbiter=None):
        self.backend = backend
        # rc13.11.49: every op takes its own turn of the shared mouse / keyboard (control.arbiter); with another account
        # running, the window is brought to the front for it and nothing goes out outside the client (bounds)
        self.arbiter = arbiter
        self.owner_name = ""
        self.window = None  # GameWindow of this account
        self.bounds = None  # callable -> ClientRect of the client on screen
        self.on_event = None  # callable(name, **data): the recorder
        self.restores = 0  # mouse put back on our point when a turn came after another account's
        self.pos = None  # screen px of our last move (put back when our turn comes after another account's)
        self.shared = False  # another account ran next to us this run (arbiter.register)
        self.waits = collections.deque(maxlen=50000)  # (priority, ms) waited for a turn (multi only)
        self.activate_ms = collections.deque(maxlen=20000)
        self.activate_fail = self.outside = self.no_focus = self.long_holds = 0
        self.key_repeat_gap = key_repeat_gap
        self._holding = False
        # PLAN 0.14: every key/button the bot holds, so stop/exit can always send the "up".
        self._held_keys = set()
        self._held_buttons = set()
        self.last_move_t = None  # monotonic; the stop watch tells the bot's moves from a person's (PLAN 0.30)
        self.last_key = None  # (key, monotonic) of the last press: which key a "마법 사용: 실패" line follows
        self.last_action_t = None  # PLAN 0.39: monotonic of the last click / hold / key = the character did something
        # rc13.11.30 (user: "stopped, the character walked on to the map's end"): after a stop every click / button down
        # from any thread (pull, follow, combat, survival) is dropped and logged; only cancel_walk gets through
        self.blocked = False
        self.dropped = 0
        self.sent = 0  # rc13.11.34: inputs sent - a beat's shared picture (vision.capture.BeatGrabber) is stale after one

    # -- rc13.11.49 turns
    def turn(self, kind="op", timeout=None):
        a = self.arbiter
        return a.turn(self, kind, timeout) if a is not None else nullcontext()

    def urgent(self):
        a = self.arbiter
        return a.urgent() if a is not None else nullcontext()

    def multi(self):
        a = self.arbiter
        return a is not None and not a.solo()

    def holding_any(self):
        return bool(self._held_buttons)

    def _event(self, name, **data):
        fn = self.on_event
        if fn is not None:
            try:
                fn(name, **data)
            except Exception:
                pass

    def on_turn(self, kind, other):
        """A new turn while another account runs: our window to the front (keys reach the focused window only); the
        mouse back where we left it when the op reads / presses where it already is."""
        w, moved = self.window, other
        hover = kind in ("move", "read") and not getattr(self.arbiter, "activate_hover", False)
        if w is not None and not hover and not w.is_foreground():  # a hover needs no focus (WM_MOUSEMOVE / SETCURSOR)
            t0 = self.last_move_t = time.monotonic()  # a title-bar click moves the mouse: never a person's move
            bring = getattr(w, "bring_front", None)
            with _MOVE:
                ok = bring(self.backend) if callable(bring) else w.activate()
            self.last_move_t, moved = time.monotonic(), True  # maybe a title-bar click: put the mouse back
            ms = round(1000.0 * (self.last_move_t - t0), 1)
            self.activate_ms.append(ms)
            if not ok:
                self.activate_fail += 1
                self._event("window_activate_fail", ms=ms, op=kind)
        if moved and kind in ("read", "button") and self.pos is not None:
            self.last_move_t = time.monotonic()
            self.restores += 1
            with _MOVE:
                self.backend.move(*self.pos)
            self.last_move_t = time.monotonic()
            time.sleep(RESTORE_SETTLE_SEC)

    def note_wait(self, prio, ms):
        self.waits.append((prio, round(ms, 1)))

    def note_long(self, kind, ms):
        self.long_holds += 1
        self._event("input_hold_long", ms=ms, op=kind)

    def _here_bad(self):
        """Multi: a button where the mouse already is - only on our own last point inside our client."""
        if not self.multi():
            return False
        if self.pos is None:
            self.outside += 1
            self._event("input_outside", point=None, why="no_pos")
            return True
        return self._outside(*self.pos)

    def _outside(self, sx, sy):
        """Multi: a screen point outside our own client = not sent (event input_outside)."""
        if self.bounds is None or not self.multi():
            return False
        try:
            r = self.bounds()
        except Exception:
            return False
        if r is None or r.contains(sx, sy):
            return False
        self.outside += 1
        self._event("input_outside", point=[int(sx), int(sy)], client=[r.x, r.y, r.rw or r.w, r.rh or r.h])
        return True

    def block(self):
        self.blocked = True

    def unblock(self):
        self.blocked, self.dropped = False, 0

    def _drop(self, what):
        if self.blocked:
            self.dropped += 1
            if self.dropped <= 3 or self.dropped % 50 == 0:
                print(f"[INPUT] {what} dropped after stop ({self.dropped})")
        return self.blocked

    def cancel_walk(self, sx, sy):
        """rc13.11.30: ONE left click on our own feet - the game drops the walk in progress. Goes through the block."""
        with self.turn("click", timeout=1.0):
            if self._outside(sx, sy):
                return
            multi = self.multi()
            if multi:  # the other account's stop watch must not read our cancel click as a person's move
                self.last_move_t = time.monotonic()
            with _MOVE:
                self.backend.move(sx, sy)
            if multi:
                self.last_move_t, self.pos = time.monotonic(), (sx, sy)
            time.sleep(0.02)
            self.backend.click("left")

    @property
    def backend_name(self):
        return self.backend.name

    @property
    def trusted(self):
        return self.backend.trusted

    def move(self, sx, sy):
        with self.turn("move"):
            if self._outside(sx, sy):
                return False
            self.sent += 1
            self.last_move_t = time.monotonic()  # before too: the watch thread must never see our move as a stranger's
            with _MOVE:
                self.backend.move(sx, sy)
            self.last_move_t = time.monotonic()
            self.pos = (sx, sy)
            return True

    def click_at(self, sx, sy, settle=0.02):
        if self._drop("click"):
            return
        with self.turn("click"):
            if self.move(sx, sy) is False:
                return
            time.sleep(settle)
            self.backend.click("left")
            self.sent += 1
            self.last_action_t = time.monotonic()

    def click_right(self):
        """Right button where the mouse already is. PLAN 0.35: cancels an armed spell (ESC is the bot's
        own stop hotkey, so it can never be used for that)."""
        if self._drop("right click"):
            return
        with self.turn("button"):
            if self._here_bad():
                return
            self.backend.click("right")
            self.sent += 1

    def hold_left(self):
        if self._drop("mouse_down"):
            return
        with self.turn("button"):  # the turn stays ours while the button is down (arbiter: holding_any)
            if self._here_bad():
                return
            self._held_buttons.add("left")
            self.backend.mouse_down("left")
            self.sent += 1
            self._holding = True
            self.last_action_t = time.monotonic()

    def release_left(self):
        if (self.shared or self.multi()) and "left" not in self._held_buttons:
            return  # rc13.11.49: a spare "up" would land on the other client (and end its drag)
        with self.turn("up"):
            try:
                self.backend.mouse_up("left")
            except Exception:
                pass
            self.sent += 1
            self._held_buttons.discard("left")
            self._holding = False

    def release_all(self):
        """Stop / exit / mode change: left up always, plus an up for anything still tracked as held. rc13.11.49: with
        another account running only what WE hold (a spare up lands on the other client and ends its drag)."""
        for button in self._held_buttons | (set() if self.shared or self.multi() else {"left"}):
            try:
                self.backend.mouse_up(button)
            except Exception:
                pass
        for key in list(self._held_keys):
            try:
                self.backend.key_up(key)
            except Exception:
                pass
        self._held_buttons.clear()
        self._held_keys.clear()
        self._holding = False

    @property
    def holding_left(self):
        return self._holding

    def press(self, key):
        with self.turn("key"):
            if self._holding:  # rc13.7: a key goes out with the button up; combat holds the lock again after it
                self.release_left()
            if self.multi() and self.window is not None and not self.window.is_foreground():
                self.no_focus += 1  # the other client has the focus: the key would land there
                self._event("key_no_focus", key=str(key))
                return
            self.last_key = (key, time.monotonic())
            self.last_action_t = self.last_key[1]
            self._held_keys.add(key)
            try:
                self.backend.press(key)
            finally:
                self.sent += 1
                self._held_keys.discard(key)

    def double_press(self, key):
        with self.turn("key"):
            self.press(key)
            time.sleep(self.key_repeat_gap)
            self.press(key)
