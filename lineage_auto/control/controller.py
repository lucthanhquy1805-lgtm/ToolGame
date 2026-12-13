"""Game-level input actions on top of a backend."""
import time


class InputController:
    """Mouse/keyboard actions in screen coordinates.

    Deliberately free of game logic so features stay testable and a future
    background (PostMessage) backend can slot in unchanged.
    """

    def __init__(self, backend, key_repeat_gap=0.06):
        self.backend = backend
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
        self.backend.move(sx, sy)
        time.sleep(0.02)
        self.backend.click("left")

    @property
    def backend_name(self):
        return self.backend.name

    @property
    def trusted(self):
        return self.backend.trusted

    def move(self, sx, sy):
        self.sent += 1
        self.last_move_t = time.monotonic()  # before too: the watch thread must never see our move as a stranger's
        self.backend.move(sx, sy)
        self.last_move_t = time.monotonic()

    def click_at(self, sx, sy, settle=0.02):
        if self._drop("click"):
            return
        self.move(sx, sy)
        time.sleep(settle)
        self.backend.click("left")
        self.sent += 1
        self.last_action_t = time.monotonic()

    def click_right(self):
        """Right button where the mouse already is. PLAN 0.35: cancels an armed spell (ESC is the bot's
        own stop hotkey, so it can never be used for that)."""
        if self._drop("right click"):
            return
        self.backend.click("right")
        self.sent += 1

    def hold_left(self):
        if self._drop("mouse_down"):
            return
        self._held_buttons.add("left")
        self.backend.mouse_down("left")
        self.sent += 1
        self._holding = True
        self.last_action_t = time.monotonic()

    def release_left(self):
        try:
            self.backend.mouse_up("left")
        except Exception:
            pass
        self.sent += 1
        self._held_buttons.discard("left")
        self._holding = False

    def release_all(self):
        """Stop / exit / mode change: left up always, plus an up for anything still tracked as held."""
        for button in self._held_buttons | {"left"}:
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
        if self._holding:  # rc13.7: a key goes out with the button up; combat holds the lock again after it
            self.release_left()
        self.last_key = (key, time.monotonic())
        self.last_action_t = self.last_key[1]
        self._held_keys.add(key)
        try:
            self.backend.press(key)
        finally:
            self.sent += 1
            self._held_keys.discard(key)

    def double_press(self, key):
        self.press(key)
        time.sleep(self.key_repeat_gap)
        self.press(key)
