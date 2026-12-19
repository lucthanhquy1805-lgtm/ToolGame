"""Run one or many accounts.

The input backend and mouse arbiter are shared; every account gets its own session, context, thread and grabber
(rc13.11.49: capture mode / upscale / fallbacks per window). Detection, HUD reads and decisions run in parallel; only
each input op takes a turn of the physical mouse / keyboard (control.arbiter).
"""

from ..control.arbiter import InputArbiter
from ..control.backends import create_backend
from ..vision.capture import WindowGrabber
from .session import AccountSession, SessionState


class SessionManager:
    def __init__(self, settings, on_state_change=None):
        self.settings = settings
        self.backend = create_backend()
        inp = getattr(settings, "input", None)  # rc13.11.49: app-wide turn timing (one mouse for every account)
        self.arbiter = InputArbiter(**({} if inp is None else inp.arbiter_args()))
        self.on_state_change = on_state_change
        self._sessions = {}

    @property
    def backend_name(self):
        return self.backend.name

    @property
    def input_trusted(self):
        return self.backend.trusted

    def session_for(self, account):
        session = self._sessions.get(account.id)
        if session is None:
            session = AccountSession(
                account,
                self.backend,
                WindowGrabber(),  # rc13.11.44: BitBlt per window, mss when it cannot; rc13.11.49: one per account
                self.arbiter,
                on_state_change=self.on_state_change,
            )
            self._sessions[account.id] = session
        session.accounts = max(1, len(getattr(self.settings, "accounts", ()) or ()))
        return session

    def get(self, account_id):
        return self._sessions.get(account_id)

    def sessions(self):
        return tuple(self._sessions.values())

    def forget(self, account_id):
        session = self._sessions.pop(account_id, None)
        if session:
            session.stop()

    def running_count(self):
        return sum(1 for s in self._sessions.values() if s.running)

    def last_bot_move(self):
        """Monotonic time of the latest mouse move any session made (None = none yet). rc13.11.49: a session that just
        stopped counts too - its stop click must not read as a person to the account still hunting."""
        times = [s.ctx.input.last_move_t for s in self._sessions.values()
                 if getattr(s.ctx.input, "last_move_t", None) is not None]
        return max(times) if times else None

    def bot_moves(self):
        """rc13.11.49: (sequence, in flight) of every bot mouse move (control.controller.moves) - only while 2+ hunt (the
        stop watch's travel rule); None with one account (the rc13.11.10 anchor rule alone, as before)."""
        from ..control.controller import moves
        n = sum(1 for s in self._sessions.values() if s.running and s.state != SessionState.OBSERVING)
        return moves() if n >= 2 else None

    def hunting(self):
        """A session drives the game (not observe-only): ESC hotkey + key capture only then (PLAN 0.14)."""
        return any(s.running and s.state != SessionState.OBSERVING for s in self._sessions.values())

    def stop_all(self, include_observe=False):
        """ESC / Stop all. Observe-only sessions send no input and keep running
        (the player presses ESC in game); their own button, the second stop key
        and the STOP file (include_observe=True, PLAN 0.7) stop them."""
        for session in self._sessions.values():
            if include_observe or session.state != SessionState.OBSERVING:
                session.stop()
