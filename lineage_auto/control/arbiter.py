"""Turn-taking for the physical mouse and keyboard.

Several accounts can run at once, but there is only one real cursor and one keyboard focus. rc13.11.49 (bước 2: two
small clients side by side): a session no longer holds the mouse for a whole beat. Every input op takes its own turn
(``turn``) - a move, a click, a drag, a key, a hover read - while detection, HUD reads and decisions run in parallel.

- A turn is re-entrant per controller (a click = move + button inside one turn; a drag or a key + click spell is one
  turn when the caller wraps it).
- After a turn the owner keeps a short lease (``lease_sec``): a hover and its cursor read a few ms later stay together
  without every caller wrapping them. The lease ends at ``turn_max_sec`` of continuous ownership when someone waits,
  and at once for an urgent waiter (``urgent()``: heals, potions, the knight on a monster hitting the leader).
- A held mouse button never hands over (the drag is not finished).
- Another account takes over: the new owner's window is brought to the front (keys only reach the focused window) and,
  for a read / a button where the mouse already is, the mouse goes back to where that account left it.
- One account alone (``solo``): no clock is read, nothing waits - the beat runs exactly as before.

Waits are measured per controller and priority (summary ``input_wait``).
"""

import threading
import time
from contextlib import contextmanager, nullcontext

URGENT, NORMAL = 0, 1
PRIO_NAMES = {URGENT: "urgent", NORMAL: "normal"}
POLL_SEC = 0.002  # a waiter looks again this often (time.sleep: also runs on the e2e fake clocks)
LEASE_SEC = 0.03  # app setting input.lease_ms
TURN_MAX_SEC = 0.25  # app setting input.turn_max_ms
HOLD_WARN_SEC = 1.0  # app setting input.hold_warn_ms: one turn longer than this = event input_hold_long
RESTORE_SETTLE_SEC = 0.04  # the mouse put back for a cursor read: the game redraws the cursor first

_THREAD = threading.local()  # the controller of the session thread (CursorProbe reads take its turn)


def bind_thread(ctrl):
    _THREAD.ctrl = ctrl


def thread_turn(kind="read"):
    """The calling thread's turn (a session thread bound by bind_thread), else nothing (UI, observe, tests)."""
    ctrl = getattr(_THREAD, "ctrl", None)
    turn = getattr(ctrl, "turn", None)
    return turn(kind) if callable(turn) else nullcontext()


def urgent(ctx):
    """``with urgent(ctx):`` - every turn the thread takes inside goes first. Test doubles without it: nothing."""
    fn = getattr(getattr(ctx, "input", None), "urgent", None)
    return fn() if callable(fn) else nullcontext()


class InputArbiter:
    def __init__(self, lease_sec=LEASE_SEC, turn_max_sec=TURN_MAX_SEC, hold_warn_sec=HOLD_WARN_SEC,
                 activate_hover=False):
        self.lease_sec, self.turn_max_sec, self.hold_warn_sec = lease_sec, turn_max_sec, hold_warn_sec
        self.activate_hover = activate_hover  # True = a hover / cursor read also brings its window to the front
        self._lock = threading.Lock()
        self._owner = None  # the controller whose turn it is (or was, during its lease)
        self._depth = 0
        self._prio = NORMAL  # the owner's priority
        self._since = None  # monotonic: the owner took over (turn_max)
        self._last_t = None  # monotonic: the owner's last turn ended (lease)
        self._sec_t = None  # monotonic: the running turn began (hold_warn)
        self._queue = []  # [(prio, seq)]
        self._seq = 0
        self._members = []  # registered controllers (running sessions)
        self._tls = threading.local()

    # -- members
    def register(self, ctrl):
        with self._lock:
            if ctrl not in self._members:
                self._members.append(ctrl)
            if len(self._members) > 1:
                for c in self._members:  # this run shares the mouse: no spare button "up" for the rest of it
                    c.shared = True

    def unregister(self, ctrl):
        with self._lock:
            if ctrl in self._members:
                self._members.remove(ctrl)
            if self._owner is ctrl and self._depth == 0:
                self._owner = None

    def solo(self):
        return len(self._members) <= 1

    @property
    def owner(self):
        o = self._owner
        return getattr(o, "owner_name", o) if o is not None else None

    @contextmanager
    def hold(self, owner=None, timeout=None):
        """rc13.11.49: the session beat holds nothing any more (every input op takes its own turn). Kept as a context
        (the old name: test doubles implement it) so the beat's structure and its clock reads stay what they were."""
        yield True

    beat = hold

    # -- priority
    @contextmanager
    def urgent(self):
        prev = getattr(self._tls, "prio", NORMAL)
        self._tls.prio = URGENT
        try:
            yield
        finally:
            self._tls.prio = prev

    def prio(self):
        return getattr(self._tls, "prio", NORMAL)

    # -- turns
    def _other_free(self, prio, now):
        """Under the lock: the owner (another controller) is between turns - may it be taken over now?"""
        o = self._owner
        if o is None:
            return True
        if self._depth > 0 or getattr(o, "holding_any", lambda: False)():
            return False
        if self._last_t is None or prio < self._prio:
            return True  # never timed (it was alone) / an urgent turn beats a normal lease
        return now - self._last_t >= self.lease_sec or now - (self._since or now) >= self.turn_max_sec

    def _mine_keep(self, prio, now):
        """Under the lock: the owner asks again during its lease - keep it unless its time is up and someone waits."""
        if not self._queue:
            return True
        if self._depth > 0 or getattr(self._owner, "holding_any", lambda: False)():
            return True  # a held button first: an urgent waiter cannot take a held mouse (both would wait forever)
        if min(self._queue)[0] < prio:
            return False
        return now - (self._last_t or now) < self.lease_sec and now - (self._since or now) < self.turn_max_sec

    @contextmanager
    def turn(self, ctrl, kind="op", timeout=None):
        """One input op of ``ctrl`` (re-entrant). ``timeout`` None = wait as long as it takes; on a timeout the op goes
        out anyway (only the stop's cancel click uses it)."""
        prio = self.prio()
        took = False
        with self._lock:
            if self._owner is ctrl and self._depth > 0:
                self._depth += 1
                took = True
                fresh = False
            elif self.solo() and (self._owner is None or self._owner is ctrl):
                self._owner, self._depth, self._prio = ctrl, 1, prio  # alone: no clock, no wait
                took, fresh = True, False
        if not took:
            fresh = self._acquire(ctrl, prio, kind, timeout)
            if fresh is None:  # timed out: the op goes out without a turn (the stop's cancel click)
                yield
                return
        if fresh:
            ctrl.on_turn(kind, fresh == "other")
        try:
            yield
        finally:
            self._release(ctrl, kind)

    def _acquire(self, ctrl, prio, kind, timeout):
        """Multi: wait in the queue. Returns "other" (taken from another account), "mine" (a new turn of our own) or
        None (timed out, not owned)."""
        t0 = time.monotonic()
        with self._lock:
            if self._owner is ctrl and self._mine_keep(prio, t0):
                self._take(ctrl, prio, t0, same=True)
                ctrl.note_wait(prio, 0.0)
                return "mine"
            self._seq += 1
            me = (prio, self._seq)
            self._queue.append(me)
        try:
            while True:
                now = time.monotonic()
                with self._lock:
                    if min(self._queue) == me and (self._owner is ctrl or self._other_free(prio, now)):
                        self._queue.remove(me)
                        other = self._owner is not None and self._owner is not ctrl
                        self._take(ctrl, prio, now, same=self._owner is ctrl)
                        break
                    if timeout is not None and now - t0 >= timeout:
                        self._queue.remove(me)
                        return None
                time.sleep(POLL_SEC)
        except BaseException:
            with self._lock:
                if me in self._queue:
                    self._queue.remove(me)
            raise
        ctrl.note_wait(prio, 1000.0 * (now - t0))
        return "other" if other else "mine"

    def _take(self, ctrl, prio, now, same):
        if not same:
            self._since = now
        self._owner, self._depth, self._prio = ctrl, 1, prio
        self._sec_t = now

    def _release(self, ctrl, kind):
        warn = None
        with self._lock:
            if self._owner is not ctrl:
                return
            self._depth = max(0, self._depth - 1)
            if self._depth == 0 and not self.solo():
                now = time.monotonic()
                self._last_t = now
                if self._sec_t is not None and now - self._sec_t > self.hold_warn_sec:
                    warn = round(1000.0 * (now - self._sec_t))
            elif self._depth == 0:
                self._last_t = None
        if warn is not None:
            ctrl.note_long(kind, warn)
