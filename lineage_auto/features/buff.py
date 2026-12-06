"""Auto buff upkeep: a schedule in SECONDS per slot, start casts, and an instant recast when the chat says a buff ran
out.

rc13.5 (customer: "spell A every 120 s, spell B every 150 s" did nothing): every press is booked at the moment of the
key, and the slot is pressed again ``BuffSkillSetting.period()`` seconds later - ``repeat_sec`` when set (whatever the
icon says), else the duration (catalog / typed). Durations are seconds now (they were minutes: 120 typed in the old
Skills panel meant 120 minutes). A hunt start casts every enabled buff at once: the cast times are NOT kept across
Stop / Start any more (a restarted hunt believed the buffs were still up). Two buffs due together go out
CAST_GAP_SEC apart, neither is dropped; during a fight (``tick_fight``) at most one press per call and no wait for
the icon, so a fight is never held longer than CAST_GAP_SEC. Events buff_cast / buff_skip.
The buff-bar icon is only used to wait out the ~1 s hotbar spin before the next key outside a fight.
Entries are keyed by (F-key, skill_id) so reassigning a slot starts fresh.
rc13.11.12: a row is the user's (free name, no catalog skill needed, proof = the icon when a class skill was picked, else
the MP drop via mana.settle). "Khi nào" (``when``): always / only in a fight (tick_fight) / only idle (tick). "Dừng khi MP
dưới %" holds the row (skill_skip mp_stop). Due rows go longest overdue first; a row waiting behind another press says
skill_skip "queued" {waited_s}; buff_cast carries due_wait_s (summary skill_due_wait_s). Kind "self_click" = key + a
click on our own name (party panel row 1); a "self" press that brings up the target picker is cancelled (right click):
spell_fail needs_target, state["buff_needs_target"]. A wizard with support on: every row runs in the Support queue
(SupportFeature.table), this feature presses nothing.
"""

import time

from ..characters.base import HOTKEYS
from ..skills.catalog import get_catalog
from ..vision import party_bars
from ..vision.buff_icons import icon_present_in_buff_bar, merge_buff_vision
from ..winapi.hotkeys import poll_escape
from . import mana
from .base import Feature

# Longest wait for the buff icon after a press (hotbar spin is ~1s).
CAST_WAIT_SEC = 2.5
CAST_POLL = 0.15
# Kept for callers that used the old name.
CAST_SETTLE = CAST_WAIT_SEC
# A press that did not go out (no MP) is tried again after this.
REBUFF_FLOOR_SEC = 8.0
# rc13.11.2 (mG1RN30H/20261205_033835: F1-F9 pressed, MP not dropped, booked 600 s): a press without the icon whose
# MP did not drop (mana.settle) is due again this soon, at most RETRY_MAX times in a row
RETRY_SEC = 20.0
RETRY_MAX = 3
# Minimum spacing between two buff presses so the next F-key is not eaten (also the longest a fight is held).
CAST_GAP_SEC = 1.2
CURSOR_POLL = 0.03
CURSOR_WAIT = 0.5  # rc13.11.12: a self press -> the target picker within this = the spell wants a target


class BuffFeature(Feature):
    key = "buff"

    def __init__(
        self,
        ctx,
        health=None,
        clock=time.time,
        catalog=None,
        icon_present=None,
        cast_wait=None,
        cast_gap=None,
        sleep=time.sleep,
    ):
        super().__init__(ctx)
        self.health = health
        self.clock = clock
        self.sleep = sleep
        self.catalog = catalog
        self._icon_present = icon_present
        self._cast_wait = CAST_WAIT_SEC if cast_wait is None else float(cast_wait)
        self._cast_gap = CAST_GAP_SEC if cast_gap is None else float(cast_gap)
        # (key, skill_id) -> clock() of the last press.
        self.last_cast = {}
        self._last_attempt = {}
        self._last_press = None
        self._skip_said = {}
        self._unproven = {}  # rc13.11.2: "page:key" -> F-key of a press whose icon was not seen
        self._retries = {}
        try:
            from ..winapi.cursor import CursorProbe
            self.read_cursor = CursorProbe.current_hash  # tests replace it
        except Exception:
            self.read_cursor = lambda: None

    def enabled_keys(self):
        """F-keys with maintain_buff skills allowed in the current product phase."""
        if self.account.buffs_in_support():
            return []  # rc13.11.12: the Support queue presses them (one scheduler)
        keys = []
        for key in HOTKEYS:
            setting = self.account.buff(key)
            if not setting.active:
                continue
            # rc13.10 (user 03/12: the wizard's own skills never went out): every buff slot the user enabled runs on
            # its schedule - the allow-list (skills/policy) only decides what the setup modal offers
            keys.append(key)
        return sorted(keys)

    def _slot(self, key):
        b = self.account.buff(key)
        return key, b.skill_id or b.name

    def elapsed(self, key, now=None):
        """Seconds since this slot's current skill was last pressed."""
        last = self.last_cast.get(self._slot(key))
        if last is None:
            return None
        return (self.clock() if now is None else now) - last

    def remaining(self, key, now=None):
        """Seconds until the next press, 0 when due / never pressed."""
        elapsed = self.elapsed(key, now)
        if elapsed is None:
            return 0.0
        return max(0.0, self.account.buff(key).period() - elapsed)

    def _icon_up(self, key):
        skill_id = self.account.buff(key).skill_id
        if not skill_id:
            return False  # rc13.11.12: a typed row has no picture - proof = the MP drop (mana.settle)
        if self._icon_present is not None:
            return bool(self._icon_present(skill_id))
        try:
            frame = self.ctx.grabber.grab_bgr(self.ctx.rect())
            catalog = self.catalog if self.catalog is not None else get_catalog()
            template = catalog.load_icon_bgr(skill_id)
            if frame is None or template is None:
                return False
            cfg = merge_buff_vision(self.account.buff_vision)
            return icon_present_in_buff_bar(frame, template, cfg)
        except Exception:
            return False

    def _still_running(self):
        return bool(getattr(self.ctx, "running", True))

    def _event(self, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count(kind)
            rec.event(kind, **data)

    def _skip(self, key, why, **data):
        """buff_skip once per slot and reason until the slot goes out again."""
        if self._skip_said.get(key) == why:
            return
        self._skip_said[key] = why
        b = self.account.buff(key)
        self._event("buff_skip", who="self", skill=b.skill_id or b.name, key=key, why=why)
        self._event("skill_skip", key=key, skill=b.skill_id or b.name, reason=why, **data)  # rc13.10

    def _due_at(self, key):
        """When the row stood due (None = since the hunt start)."""
        last = self.last_cast.get(self._slot(key))
        return None if last is None else last + self.account.buff(key).period()

    def _waited(self, key, now):
        due = self._due_at(key)
        return 0.0 if due is None else max(0.0, now - due)

    def _mp_stop(self, key):
        """rc13.11.12: our MP% under the row's "Dừng khi MP dưới %" = the row waits (the MP is kept for heals)."""
        stop = self.account.buff(key).mp_stop_pct
        mp = self.ctx.state.get("mp_abs")
        pct = 100.0 * mp[0] / mp[1] if mp and mp[1] else self.ctx.state.get("mp")
        return bool(stop) and pct is not None and pct < stop

    def _due(self, now, when=None):
        """Due rows, longest overdue first (rc13.11.12). ``when`` = "fight" / "idle": rows allowed then."""
        due = []
        for key in self.enabled_keys():
            if when is not None and self.account.buff(key).when not in ("always", when):
                continue
            if self.remaining(key, now) > 0:
                continue
            last_try = self._last_attempt.get(self._slot(key))
            if last_try is not None and now - last_try < REBUFF_FLOOR_SEC:
                continue
            if self._mp_stop(key):
                self._skip(key, "mp_stop")
                continue
            due.append(key)
        return sorted(due, key=lambda k: (-self._waited(k, now), k))

    def _try_cast(self, key, fight=False):
        if not self._still_running():
            return False
        setting = self.account.buff(key)
        skill_id = setting.skill_id
        name = skill_id or setting.name
        if not mana.ok(self.ctx, setting.page, key, setting.mp_need):
            self._skip(key, "wait_mp")  # rc13.10: queued - pressed at the first tick the MP pays for it
            return False
        self._last_attempt[self._slot(key)] = self.clock()
        if skill_id and not self.ctx.can_cast(skill_id, self.ctx.rect()):
            self.log(f"{key} skip buff {skill_id} (no MP)")
            self._skip(key, "no_mp")
            return False

        cursor = self._cursor() if not fight else None
        self.ctx.press_slot(setting.page, key, double=True)
        pressed_at = time.monotonic()
        self._last_press = now = self.clock()
        waited = self._waited(key, now)
        if setting.kind == "self_click":
            self._click_self()
        elif cursor is not None and self._picker(cursor):
            # rc13.11.12 (as Support rc13.11.4): a key-only row that wants a target - cancel it, say so, no loop
            self.input.click_right()
            self._event("spell_fail", key=key, page=setting.page, skill=name, reason="needs_target")
            needs = self.ctx.state.setdefault("buff_needs_target", [])
            if key not in needs:
                needs.append(key)
        # rc13.5: the schedule runs from the press - from the time it was DUE when it went out within a period of
        # it (a tick / a fight / the gap made it a little late), so the lateness never adds up over a long hunt
        last = self.last_cast.get(self._slot(key))
        due = None if last is None else last + setting.period()
        self.last_cast[self._slot(key)] = due if due is not None and 0 <= now - due < setting.period() else now
        self._skip_said.pop(key, None)
        self.log(f"{key} buff {name} (self-cast, every {setting.period():.0f}s)")
        self._event("buff_cast", who="self", skill=name, key=key, page=setting.page, every_s=round(setting.period(), 1),
                    next_in_s=round(setting.period(), 1), fight=fight, due_wait_s=round(waited, 1))
        self.ctx.state.setdefault("buff_last", {})[key] = time.time()
        self.cancel_aim(f"buff {name}")  # PLAN 1.10
        slot = mana._slot(setting.page, key)
        self._unproven[slot] = key  # rc13.11.2: until the icon shows
        if fight:
            return True  # no icon wait in a fight: the next press waits CAST_GAP_SEC via _last_press
        deadline = pressed_at + self._cast_wait
        while self._still_running():
            poll_escape(self.ctx)
            if not self._still_running():
                return False
            if self._icon_up(key):
                self._unproven.pop(slot, None)
                self._retries.pop(key, None)
                break
            if time.monotonic() >= deadline:
                self.log(f"{key} icon not seen, timer started anyway")
                break
            self.sleep(CAST_POLL)
        gap_left = self._cast_gap - (time.monotonic() - pressed_at)
        if gap_left > 0 and self._still_running():
            self.sleep(gap_left)
        return True

    def _cursor(self):
        try:
            return self.read_cursor()
        except Exception:
            return None

    def _picker(self, before):
        """The cursor changed within CURSOR_WAIT after the key (the target picker came up)."""
        for _ in range(int(CURSOR_WAIT / CURSOR_POLL) + 1):
            now = self._cursor()
            if now is not None and before is not None and now != before:
                return True
            if not self._still_running():
                break
            self.sleep(CURSOR_POLL)
        return False

    def _click_self(self):
        """Kind self_click: our own name, party panel row 1 (never a click outside the panel)."""
        rect = self.ctx.rect()
        f = rect.w / party_bars.BASE_W
        x, y = party_bars.row_click(0, f)
        self.input.click_at(*rect.to_screen(x, y))

    def on_start(self):
        """rc13.5: "Start hunt" casts every enabled buff now - nothing is kept from the last run."""
        self.last_cast.clear()
        self._last_attempt.clear()
        self._skip_said.clear()
        self._unproven.clear()
        self._retries.clear()
        self._last_press = None
        self.ctx.state["buff_needs_target"] = []
        for key in self.enabled_keys():
            if self.account.buff(key).when == "fight":
                continue
            if self._mp_stop(key):
                self._skip(key, "mp_stop")
                continue
            if not self._still_running():
                self.log("buff cast aborted")
                return
            self._try_cast(key)

    def expired_from_chat(self):
        """PLAN 2.1b: a "<buff> ran out" chat line clears that slot's timer, so tick recasts it now.

        The ids come from vision/name_reader.buff_gone_skill (ctx.state["buff_gone"], filled by targeting.see).
        A line for a skill no slot is set to is only logged - the picture is there but nobody casts it."""
        gone = self.ctx.state.get("buff_gone") or []
        if not gone:
            return
        self.ctx.state["buff_gone"] = []
        keys = {self.account.buff(key).skill_id: key for key in self.enabled_keys() if self.account.buff(key).skill_id}
        for skill_id in gone:
            key = keys.get(skill_id)
            if key is None:
                self.log(f"chat: buff {skill_id} ran out but no slot is set to it")
                continue
            self.last_cast.pop(self._slot(key), None)
            self._last_attempt.pop(self._slot(key), None)
            self.log(f"chat: buff {skill_id} ran out -> recast {key} now")

    def _healing(self):
        return (self.health is not None and self.health.active
                and self.health.last_hp < self.health.settings.threshold_pct)

    def _retry_failed(self):
        """rc13.11.2: a press without the icon whose MP did not drop is due again RETRY_SEC from now."""
        if not self._unproven:
            return
        now = self.clock()
        for slot in mana.failed(self.ctx, set(self._unproven)):
            key = self._unproven.pop(slot)
            n = self._retries[key] = self._retries.get(key, 0) + 1
            if n > RETRY_MAX:
                continue  # its own schedule then
            self.last_cast[self._slot(key)] = now - self.account.buff(key).period() + RETRY_SEC
            self._last_attempt.pop(self._slot(key), None)
            b = self.account.buff(key)
            self._event("buff_retry", who="self", key=slot, skill=b.skill_id or b.name, in_s=RETRY_SEC, n=n)

    def tick(self, rect):
        """Between fights: every due buff, CAST_GAP_SEC apart."""
        self._retry_failed()
        due = self._due(self.clock(), "idle")
        if self._healing():
            # Healing has priority; do not spend a turn on buffs at low HP (the chat lines wait in the state).
            for key in due:
                self._skip(key, "low_hp")
            return
        self.expired_from_chat()
        for key in self._due(self.clock(), "idle"):  # rc13.11.12: all of them, one after the other - none dropped
            self._try_cast(key)

    def tick_fight(self, rect):
        """rc13.5: inside a fight - at most ONE due buff, never sooner than CAST_GAP_SEC after the last press.
        True when a key went out (the fight clicks its lock again)."""
        self._retry_failed()
        now = self.clock()
        if self._last_press is not None and now - self._last_press < self._cast_gap:
            return False
        due = self._due(now, "fight")
        if not due or self._healing():
            return False
        # rc13.11.1: a slot the MP does not pay for waits alone - the next due one goes
        for i, key in enumerate(due):
            b = self.account.buff(key)
            if mana.can_pay(self.ctx, b.page, key, b.mp_need):
                for other in due[i + 1:]:  # rc13.11.12: the rest go on the next beats (CAST_GAP_SEC)
                    self._skip(other, "queued", waited_s=round(self._waited(other, now), 1))
                return self._try_cast(key, fight=True)
            self._skip(key, "wait_mp")
        return False

    def on_stop(self):
        pass
