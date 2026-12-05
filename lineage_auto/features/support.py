"""Giai đoạn B/C: a wizard that stands still and keeps the party alive (heal / buffs), from the party panel.

Measured on records_game/mage_video (the leader wizard 길이다, 1280x960). One action per tick, chosen by plan()
(rc13.11, see the end of this docstring; the v1 order heal > "MP low = heals only" > own buffs by icon > party buffs
by timer is gone).
Each spell has its order (rc13.1, customer): "key_click" (default) = the key first, the cursor turns into the
target picker (read, up to CURSOR_WAIT), then a click on the member's NAME in the party panel; checked by the HP
rising / the hotbar countdown, else a right click cancels the armed spell (ESC is the bot's own stop key) and
target_fail. "click_key" = click the name (yellow frame checked), then the key. The key waits for the shared
countdown (vision.hotbar.slot_ready). Nothing here clicks outside the party panel. A buff's duration 0 = measured
on our own column: the cast until the icon goes.
rc13.1: members are known by the picture of their name (party_bars.sig_similarity), each with its own buff order /
on-off / heal % (SupportSettings.members, Support tab); an unknown member uses the spell list.
rc13.5: a buff with ``repeat_sec`` (or a member's own every_s) is cast again exactly that long after the last cast on
that member, by the clock only (no icon, no refresh_sec); a grey member waits until it is seen again. Event buff_cast.
rc13.5 (wizard 20261202_190245: "shield" on row 1 pressed 6 times in 9 s, 6 target_fail, the 1800 s never used):
- a buff with target "self" is the KEY only - no click on a name, no wait for the picker cursor, no right click;
- a buff with a time (duration / repeat > 0) runs its timer from the key press, confirmed or not, and is pressed again
  exactly when it is up - never sooner because of the icon / the countdown;
- proof it went out: our icon on the buff column within EVIDENCE_SEC, or the hotbar countdown; none = event
  buff_unconfirmed (never target_fail), the timer runs anyway;
- the rest after a fail (FAIL_SKIP_SEC) holds for row 1 too; FAIL_PAUSE_N fails of one spell in a row = that spell
  paused FAIL_PAUSE_SEC (state["support_paused"], red line on the Support tab); never the same buff on the same
  member twice within RECAST_MIN_SEC.
rc13.11 (wizard m7AJBUJV 0041-0046: 19 heals, 0 buffs - a heal under 80 % came first every tick and "MP under 60 % =
heals only" stopped the rest): every row of the table is a skill with "every (s)" (0 = by HP) / "HP below %" /
"stop under MP %", for us / the party / both; a member's own list (SupportMember.buffs) replaces the table's party
skills for it. plan(): a member under danger_pct is healed first; otherwise a buff due for BUFF_WAIT_SEC or after
HEAL_RUN_MAX heals in a row goes before the next heal; then the lowest HP under its skill's limit; then the due buffs
in table order. One press per MIN_GAP_SEC. Every due skill not pressed = skill_skip {key, reason, member}
(heal_first / mp_low / member_absent / wait_mp / no_key, once per key and reason every SKIP_LOG_SEC); event
support_cast {key, skill, target, hp_before, mp_before, ok}; ctx.state["support_status"] for the tab.
rc13.11.1 (wizard m7AJBUJV/20261205_035730: winged_helm, row 1, never paid by the MP, won the buff turn every tick -
0 heals for 40 s with a member at 60-75 %): a skill the MP does not pay for (mana.can_pay) is left out of plan() -
it waits alone, takes no turn and its due time does not count for BUFF_WAIT_SEC; plan() returns every candidate in
order and tick() takes the next one when a press still finds no MP. A booked buff whose press mana.settle() failed
(mp_not_dropped / chat_no_mp) is due again RETRY_SEC later (FAIL_PAUSE_N in a row = paused). Members: a new name is
saved only after REGISTER_READS reads over REGISTER_SEC, never a near-empty picture (< SIG_MEMBER_PX), never past
MAX_UNNAMED unnamed members. Every due skill not pressed in a tick: skill_skip heal_first / buff_first / blocked_by;
count support_due_not_cast_s (a heal due, none pressed).
"""
import os
import time

import cv2

from ..config.models import SupportMember
from ..vision import buff_column, hotbar, party_bars
from ..winapi.cursor import CursorProbe
from . import mana
from .base import Feature

ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "support", "icons")
PARTY_HP_EVERY = 5.0  # event party_hp
SELECT_RETRIES = 2  # clicks on a name after the first one before the turn is given up (target_fail)
SELECT_WAIT = 0.15  # s from a click on a name to the yellow frame
FAIL_SKIP_SEC = 5.0  # a member that could not be selected is left alone this long
COOLDOWN_MAX = 6.0  # longest wait for the shared countdown before a key
COOLDOWN_POLL = 0.2
CONFIRM_SEC = 0.8  # key -> read the HP / countdown again
DEFAULT_BUFF_SEC = 120.0  # shortcut: a party buff never measured on us; cast it on us once (target both) to learn
RECAST_GUARD = 3.0  # our buff icon needs a moment to appear: no second cast before this
GONE_READS = 2  # icon missing this many ticks in a row = the buff ran out
MIN_LEARN_SEC = 5.0
IDLE_SLEEP = 0.2  # nothing to do: the session waits this long before the next tick
CURSOR_WAIT = 0.5  # key_click: the key -> the target cursor, then the click (customer: up to 0.5 s)
CURSOR_POLL = 0.03
REGISTER_READS = 10  # rc13.11.1: a new name read this many times ...
REGISTER_SEC = 5.0  # ... over at least this long = a member (saved in SupportSettings.members)
SIG_MEMBER_PX = 40  # rc13.11.1: name pixels; real names read 99-264 (mage 041633 / mage_video), noise 00000000...
MAX_UNNAMED = 8  # rc13.11.1: no new member while this many have no name typed
RETRY_SEC = 20.0  # rc13.11.1: a booked buff whose press cost no MP is due again this soon
BOOK_FRESH_SEC = 6.0  # rc13.11.2: an unproven press is settled (mana.SETTLE_SEC) well within this
ABSENT_WARN_SEC = 60.0  # rc13.11.1: a member with its own list unseen this long = red line on the tab
MAX_MEMBERS = 30
EVIDENCE_SEC = 2.0  # rc13.5: our buff icon / the countdown this soon after the key = it went out
EVIDENCE_POLL = 0.25
RECAST_MIN_SEC = 10.0
FAIL_PAUSE_N = 3
FAIL_PAUSE_SEC = 60.0
BUFF_WAIT_SEC = 5.0  # rc13.11: a due buff waits at most this long behind heals above danger_pct
HEAL_RUN_MAX = 3  # rc13.11: ... or this many heals in a row
MIN_GAP_SEC = 0.6  # rc13.11: one press per this
SKIP_LOG_SEC = 30.0  # rc13.11: skill_skip once per (key, reason, member) this often


class SupportFeature(Feature):
    key = "support"

    def __init__(self, ctx, clock=time.monotonic):
        super().__init__(ctx)
        self.clock = clock
        self.read_cursor = CursorProbe.current_hash
        self._icons = {}
        self.on_start()

    @property
    def settings(self):
        return self.account.support

    def active(self):
        return self.account.character_class == "wizard" and self.settings.enabled

    def on_start(self):
        self.timers = {}  # (name_key, icon) -> monotonic of the cast on that member
        self._self_cast = {}  # icon -> monotonic of our last cast on ourselves
        self._gone = {}  # icon -> ticks in a row its icon was missing from our column
        self._seen = {}  # icon -> its icon showed on our column since our last cast of it
        self._expired = set()  # (name_key, icon) whose buff_expired was already logged
        self._grey = set()
        self._fail_until = {}
        self._pressed = {}  # rc13.5: (name_key, icon) -> monotonic of the last key press (RECAST_MIN_SEC)
        self._spell_fails = {}  # icon -> fails in a row
        self._skip_said = set()  # rc13.10: skill_skip no_target once a run
        self._paused = {}  # icon -> monotonic until which the spell rests (FAIL_PAUSE_SEC)
        self.ctx.state["support_paused"] = []
        self._party_t = -1e9
        self._new = []  # [sig, reads] of names not yet saved as members
        self._due_t = {}  # rc13.11: (name_key, icon) -> monotonic when that buff first stood due
        self._heal_run = 0
        self._last_cast = -1e9
        self._skip_t = {}
        self.ctx.state["support_status"] = []
        self._booking = {}  # rc13.11.2: (name_key, icon) -> ("page:key", spell, monotonic) of unproven presses
        self._last_tick = None
        self._seen_t = {}  # rc13.11.1: member sig -> monotonic it was last in the party panel
        self.ctx.state["support_absent"] = []

    # ---------------------------------------------------------------- helpers
    def icon(self, name):
        if name not in self._icons:
            self._icons[name] = cv2.imread(os.path.join(ICON_DIR, f"{name}.png")) if name else None
        return self._icons[name]

    def _event(self, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count(kind)
            rec.event(kind, **data)

    def _grab(self, rect):
        return self.ctx.grabber.grab_bgr(rect)

    def duration(self, spell):
        return spell.duration or spell.learned or DEFAULT_BUFF_SEC

    def every(self, spell, name_key):
        """The seconds between two presses of ``spell`` on this member (its own, else the skill's), 0 = by HP."""
        m = self.member(name_key)
        return (m.every(spell.icon) if m is not None else 0.0) or spell.repeat_sec or spell.duration

    def hp_limit(self, spell, row):
        """rc13.11: cast only while the target's HP% is under this (the member's own value, else the skill's)."""
        m = self.member(row["name_key"])
        own = m.entry(spell.icon) if m is not None else None
        if own and own[2]:
            return own[2]
        if m is not None and m.heal_pct and not self.every(spell, row["name_key"]):
            return m.heal_pct  # the per-member "heal at %" of a by-HP skill
        return spell.hp_below

    def _spells(self, role=None, now=None):
        now = self.clock() if now is None else now
        return [s for s in self.settings.spells if s.enabled and (role is None or s.role == role)
                and self._paused.get(s.icon, 0) <= now]

    def _fixed(self, spell, name_key):
        return self.every(spell, name_key)

    def _recent(self, name_key, spell, now):
        last = self._pressed.get((name_key, spell.icon))
        return last is not None and now - last < RECAST_MIN_SEC

    # ---------------------------------------------------------------- members (rc13.1)
    def _match(self, sig, sigs):
        best = max(sigs, key=lambda x: party_bars.sig_similarity(sig, x), default=None)
        return best if best is not None and party_bars.sig_similarity(sig, best) >= party_bars.SIG_SAME else None

    def identify(self, rows, register=REGISTER_READS):
        """name_key = the member's saved name picture (us: "self"); a name read ``register`` times (over REGISTER_SEC
        when more than once - the button reads once) is saved."""
        members = self.settings.members
        now = self.clock()
        for r in rows:
            sig = r.get("sig")
            if sig == "self":
                r["name_key"] = "self"
            if not sig or sig == "self":
                continue
            known = self._match(sig, [m.sig for m in members])
            if known is None:
                new = next((n for n in self._new if party_bars.sig_similarity(sig, n[0]) >= party_bars.SIG_SAME),
                           None)
                if new is None:
                    new = [sig, 0, now]
                    self._new.append(new)
                new[1] += 1
                known = new[0]
                unnamed = sum(1 for m in members if m.sig != "self" and not m.name)
                if (new[1] >= register and (register <= 1 or now - new[2] >= REGISTER_SEC)
                        and len(members) < MAX_MEMBERS and unnamed < MAX_UNNAMED and not self._thin(sig)):
                    self._new.remove(new)
                    members.append(SupportMember(sig=known))
                    self._event("member_new", row=r["row"])
            r["name_key"] = known
        return rows

    @staticmethod
    def _thin(sig):
        img = party_bars.sig_image(sig)
        return img is None or int(img.sum()) // 255 < SIG_MEMBER_PX

    def clean_members(self):
        """rc13.11.1 (Support tab "clean members"): drop every member without a typed name and its own buffs."""
        keep = [m for m in self.settings.members if m.sig == "self" or m.name or m.buffs]
        n = len(self.settings.members) - len(keep)
        self.settings.members[:] = keep
        return n

    def member(self, name_key):
        return next((m for m in self.settings.members if m.sig == name_key), None)


    def buff_list(self, row, spells):
        """rc13.11: a member's own list (SupportMember.buffs, in its order) replaces the table's skills for it."""
        m = self.member(row["name_key"])
        if m is None or not m.buffs:
            return list(spells)
        by = {s.icon: s for s in spells}
        return [by[b[0]] for b in m.buffs if b[0] in by]

    # ---------------------------------------------------------------- reading
    def _watch(self, rows, now):
        if now - self._party_t >= PARTY_HP_EVERY:
            self._party_t = now
            self._event("party_hp", hp=[r["hp"] for r in rows], grey=[r["row"] for r in rows if r["grey"]])
        grey = {r["name_key"] for r in rows if r["grey"]}
        for r in rows:
            if r["grey"] and r["name_key"] not in self._grey:
                self._event("member_grey", row=r["row"])
        self._grey = grey

    def _mp(self, rows):
        mp = self.ctx.state.get("mp_abs")
        if mp and mp[1]:
            return 100.0 * mp[0] / mp[1]
        return rows[0]["mp"] if rows and rows[0]["row"] == 0 else None


    # ---------------------------------------------------------------- deciding (rc13.11)
    def _skip(self, now, key, reason, **data):
        k = (key, reason, data.get("member"))
        if now - self._skip_t.get(k, -1e9) >= SKIP_LOG_SEC:
            self._skip_t[k] = now
            self._event("skill_skip", key=key, reason=reason, **data)

    def _who(self, row):
        if row["row"] == 0:
            return "self"
        m = self.member(row["name_key"])
        return (m.name if m is not None and m.name else None) or f"row{row['row'] + 1}"

    def _targets(self, spell, rows, now):
        out = []
        for r in rows:
            if r["grey"] or self._fail_until.get(r["name_key"], 0) > now:
                continue
            if r["row"] == 0 and spell.target in ("self", "both"):
                out.append(r)
            elif r["row"] and spell.target in ("party", "both") and (
                    spell in self.buff_list(r, [spell]) or not (spell.repeat_sec or spell.duration)):
                # a member's own list filters the timed skills; a by-HP skill (heal) reaches every member
                out.append(r)
        return out

    def _absent(self, rows, now):
        """rc13.11: a member with its own list that is not in the party panel now -> skill_skip member_absent."""
        seen = {r["name_key"] for r in rows}
        absent = []
        for m in self.settings.members:
            if m.sig in seen:
                self._seen_t[m.sig] = now
            if m.sig != "self" and m.buffs and m.sig not in seen:
                self._skip(now, None, "member_absent", member=m.name or m.sig[:8])
                if now - self._seen_t.setdefault(m.sig, now) >= ABSENT_WARN_SEC:
                    absent.append(m.name or m.sig[:8])
        self.ctx.state["support_absent"] = absent

    def plan(self, frame, rows, now):
        """[(row, spell, "heal" | "buff")] in the order to try them, [] = nothing due (module docstring, rc13.11 /
        rc13.11.1)."""
        mp = self._mp(rows)
        heals, buffs, status = [], [], []
        self._absent(rows, now)
        for i, spell in enumerate(s for s in self.settings.spells if s.enabled or s.key):
            label = (spell.page, spell.key, spell.icon)
            if not spell.key:
                status.append(label + ("no_key", None, None))
                continue
            if not spell.enabled or self._paused.get(spell.icon, 0) > now:
                status.append(label + ("off", None, None))
                continue
            if mp is not None and mp < spell.mp_stop_pct:
                status.append(label + ("mp", None, None))
                if self._targets(spell, rows, now):
                    self._skip(now, spell.key, "mp_low", spell=spell.icon, mp=round(mp))
                continue
            soonest, mine_h, mine_b = None, [], []
            for r in self._targets(spell, rows, now):
                limit, every = self.hp_limit(spell, r), self.every(spell, r["name_key"])
                if not every:  # by HP: only under the limit
                    if r["hp"] < limit:
                        mine_h.append((r["hp"], i, r, spell))
                    continue
                if limit < 100 and r["hp"] >= limit:  # a timed skill: 100 = whatever the HP
                    continue
                key = (r["name_key"], spell.icon)
                last = self.timers.get(key)
                due = now if last is None else last + every
                if (soonest is None or due < soonest[0]):
                    soonest = (due, self._who(r))
                if now >= due and not self._recent(r["name_key"], spell, now):
                    mine_b.append((i, r["row"], r, spell, key))
            if (mine_h or mine_b) and not mana.can_pay(self.ctx, spell.page, spell.key, spell.mp_need):
                # rc13.11.1: only this skill waits for mana - no turn taken, its wait does not count (BUFF_WAIT_SEC)
                for b in mine_b:
                    self._due_t.pop(b[4], None)
                self._skip(now, spell.key, "wait_mp", spell=spell.icon)
                status.append(label + ("mp", None, None))
                continue
            heals += mine_h
            for b in mine_b:
                self._due_t.setdefault(b[4], now)
                buffs.append(b[:4] + (now - self._due_t[b[4]],))
            status.append(label + ("next", soonest[1], max(0, round(soonest[0] - now))) if soonest
                          else label + ("idle", None, None))
        self.ctx.state["support_status"] = status
        heals.sort(key=lambda h: (h[0], h[1]))
        buffs.sort(key=lambda b: (b[0], b[1]))
        danger = any(h[0] < self.settings.danger_pct for h in heals)
        h = [(x[2], x[3], "heal") for x in heals]
        b = [(x[2], x[3], "buff") for x in buffs]
        if not danger and buffs and (not heals or self._heal_run >= HEAL_RUN_MAX
                                     or max(x[4] for x in buffs) >= BUFF_WAIT_SEC):
            return b + h
        return h + b

    def _skip_rest(self, todo, done, now):
        """rc13.11.1: every due skill this tick did not press says why (``done`` = the one pressed)."""
        by = todo[done]
        for row, spell, kind in todo[done + 1:]:
            if kind != by[2]:
                reason = "heal_first" if by[2] == "heal" else "buff_first"
            else:
                reason = "blocked_by"
            self._skip(now, spell.key, reason, spell=spell.icon, member=self._who(row), by=by[1].key)

    # ---------------------------------------------------------------- acting
    def _name_point(self, rect, row):
        f = rect.w / party_bars.BASE_W
        x, y = party_bars.row_click(row, f)
        # never a click outside the party panel: a click on the ground walks the character / drops the spell there
        if not (party_bars.PANEL_X[0] * f < x < party_bars.PANEL_X[1] * f
                and party_bars.row_top(0, f) <= y < party_bars.row_top(party_bars.PANEL_ROWS, f)):
            raise ValueError(f"party click {(x, y)} outside the panel")
        return rect.to_screen(x, y)

    def _click_name(self, rect, row):
        self.input.click_at(*self._name_point(rect, row))

    def _wait_cursor(self, before):
        """key_click: poll the cursor until it is not the one before the key (the target picker). -> changed."""
        start = self.clock()
        while self.ctx.running:
            if self.read_cursor() != before:
                return True
            if self.clock() - start >= CURSOR_WAIT:
                return False
            self.ctx.sleep(CURSOR_POLL)
        return False

    def _select(self, rect, row):
        for _try in range(1 + SELECT_RETRIES):
            rows = party_bars.read_panel(self._grab(rect))
            if party_bars.selected_row(rows) == row:
                return True
            self._click_name(rect, row)
            self.ctx.sleep(SELECT_WAIT)
        return party_bars.selected_row(party_bars.read_panel(self._grab(rect))) == row

    def _open(self, rect, page):
        self.ctx.goto_page(page)
        frame = self._grab(rect)
        if hotbar.open_page(frame) != page:  # the game is on another page than we think
            self.ctx.state["hotbar_page"] = None
            self.ctx.goto_page(page)
            frame = self._grab(rect)
        return frame

    def _wait_ready(self, rect, spell, frame):
        icon = self.icon(spell.icon)
        if icon is None:
            return frame
        start, logged = self.clock(), False
        while self.ctx.running and hotbar.slot_ready(frame, spell.key, icon) is False:
            if self.clock() - start > COOLDOWN_MAX:
                break
            if not logged:
                logged = True
                self._event("cooldown_wait", spell=spell.icon)
            self.ctx.sleep(COOLDOWN_POLL)
            frame = self._grab(rect)
        return frame

    def _fail(self, row, spell, now, **data):
        self._fail_until[row["name_key"]] = now + FAIL_SKIP_SEC
        self._count_fail(spell, now)
        self._event("target_fail", row=row["row"], spell=spell.icon, order=spell.order, **data)
        self._event("support_cast", ok=False, **getattr(self, "_cast_ctx", {}))
        self.log(f"target_fail: party row {row['row'] + 1} for {spell.icon} ({spell.order})")
        return False

    def _count_fail(self, spell, now):
        n = self._spell_fails[spell.icon] = self._spell_fails.get(spell.icon, 0) + 1
        if n >= FAIL_PAUSE_N:
            self._spell_fails[spell.icon] = 0
            self._paused[spell.icon] = now + FAIL_PAUSE_SEC
            self.ctx.state["support_paused"] = sorted({*self.ctx.state.get("support_paused", []), spell.icon})
            self._event("spell_paused", spell=spell.icon, fails=n, sec=FAIL_PAUSE_SEC)
            self.log(f"{spell.icon}: {n} fails in a row - paused {FAIL_PAUSE_SEC:.0f} s")

    def _mana_failed(self, now):
        """rc13.11.1 (035730: ray_sword pressed, no MP drop, next in 1500 s): a booked buff whose press failed in
        mana.settle() is due again RETRY_SEC from now."""
        self._booking = {k: b for k, b in self._booking.items() if now - b[2] <= BOOK_FRESH_SEC}
        bad = mana.failed(self.ctx, {b[0] for b in self._booking.values()})
        for key, (slot, spell, _t) in list(self._booking.items()):
            if slot not in bad:
                continue
            del self._booking[key]
            every = self.every(spell, key[0])
            if every:
                self.timers[key] = now - every + RETRY_SEC
            self._count_fail(spell, now)
            self._event("buff_retry", skill=spell.icon, key=slot, member=key[0][:8], in_s=RETRY_SEC)

    def cast(self, rect, row, spell, now=None):
        """Target ``row`` in the party panel and cast ``spell`` in its order; True when it went out."""
        now = self.clock() if now is None else now
        r, name_key, before = row["row"], row["name_key"], row["hp"]
        if not mana.ok(self.ctx, spell.page, spell.key, spell.mp_need):
            self._skip(now, spell.key, "wait_mp", spell=spell.icon)  # rc13.10.1: once per key / 30 s
            self.ctx.state["support_status"] = [st[:3] + ("mp", None, None) if st[1] == spell.key and st[0] == spell.page
                                                 else st for st in self.ctx.state.get("support_status") or []]
            return None  # rc13.10: not booked; rc13.11.1: None = tick() tries the next skill
        gap = MIN_GAP_SEC - (self.clock() - self._last_cast)
        if gap > 0:
            self.ctx.sleep(gap)  # rc13.11: one press per MIN_GAP_SEC
        self._pressed[(name_key, spell.icon)] = now
        self._last_cast = self.clock()
        self._cast_ctx = {"key": spell.key, "skill": spell.icon, "target": self._who(row), "hp_before": before,
                          "mp_before": None if self._mp([row]) is None else round(self._mp([row]))}
        armed = cursor = None
        if spell.role == "buff" and spell.target == "self":
            # rc13.5: a self buff (shield...) goes out on the key alone - no name click, no cursor, no right click
            self._wait_ready(rect, spell, self._open(rect, spell.page))
            self.input.press(spell.key)
            return self._booked(rect, row, spell, now, self._evidence(rect, spell, r))
        if spell.order == "click_key":
            if not self._select(rect, r):
                return self._fail(row, spell, now)
            self._wait_ready(rect, spell, self._open(rect, spell.page))
            self.input.press(spell.key)
        else:
            self._wait_ready(rect, spell, self._open(rect, spell.page))
            point = self._name_point(rect, r)
            self.input.move(*point)  # the picker cursor then shows over the name, the click lands there
            cursor = self.read_cursor()
            self.input.press(spell.key)
            armed = self._wait_cursor(cursor)
            self.input.click_at(*point)
        if spell.role == "buff":
            # rc13.5: a party buff is booked at the key press, proof or not (a missing countdown is no fail)
            proof = self._evidence(rect, spell, r)
            if not proof and armed and self.read_cursor() != cursor:
                self.input.click_right()  # the picker is still up: cancel it over the panel, the timer runs anyway
            return self._booked(rect, row, spell, now, proof)
        self.ctx.sleep(CONFIRM_SEC)
        after_frame = self._grab(rect)
        rows = party_bars.read_panel(after_frame)
        icon = self.icon(spell.icon)
        cooled = hotbar.slot_ready(after_frame, spell.key, icon) is False if icon is not None else None
        after = next((x["hp"] for x in rows if x["row"] == r), None)
        if armed is not None:
            went = cooled or (after is not None and after > before)
            if not went:
                self.input.click_right()  # still armed: cancel it where the mouse is (over the panel)
                return self._fail(row, spell, now, cursor_changed=armed, hp_before=before, hp_after=after)
        self._spell_fails[spell.icon] = 0
        self._heal_run += 1
        self._event("support_cast", ok=True, **self._cast_ctx)
        self._event("heal", who=r, hp_before=before, hp_after=after, countdown=cooled)
        self.log(f"heal row {r + 1}: {before}% -> {after}%")
        self.ctx.goto_page(self.settings.return_page)
        return True

    def _evidence(self, rect, spell, r):
        """rc13.5: "icon" (ours on the buff column, row 1 only) / "countdown" (the hotbar slot) within EVIDENCE_SEC,
        or None."""
        icon = self.icon(spell.icon)
        if icon is None:
            return None
        start = self.clock()
        while self.ctx.running:
            frame = self._grab(rect)
            if r == 0 and buff_column.has(frame, icon):
                return "icon"
            if hotbar.slot_ready(frame, spell.key, icon) is False:
                return "countdown"
            if self.clock() - start >= EVIDENCE_SEC:
                return None
            self.ctx.sleep(EVIDENCE_POLL)
        return None

    def _booked(self, rect, row, spell, now, proof):
        """Start the buff's timer at the key press (``now``) whatever the proof says."""
        r, name_key = row["row"], row["name_key"]
        fixed = self._fixed(spell, name_key)
        prev = self.timers.get((name_key, spell.icon))
        if fixed and prev is not None and 0 <= now - (prev + fixed) < fixed:
            now = prev + fixed  # rc13.5: booked at the time it was due - a late tick never adds up
        self.timers[(name_key, spell.icon)] = now
        self._due_t.pop((name_key, spell.icon), None)
        self._heal_run = 0
        self._event("support_cast", ok=bool(proof), **getattr(self, "_cast_ctx", {}))
        self._expired.discard((name_key, spell.icon))
        if proof:
            self._spell_fails[spell.icon] = 0
        else:
            # rc13.11.1: an unconfirmed press may still fail in mana.settle() -> retried (a proven one went out: an MP
            # read that missed the drop is no fail). rc13.11.2: kept per member, so every member's failed press is
            # retried, not only the last one
            self._booking[(name_key, spell.icon)] = (mana._slot(spell.page, spell.key), spell, self.clock())
        if r == 0:
            self._self_cast[spell.icon] = now
            self._gone[spell.icon] = 0
            self._seen[spell.icon] = proof == "icon"
        if proof:
            self._event("buff", spell=spell.icon, who=r, countdown=proof == "countdown", proof=proof)
        else:
            self._event("buff_unconfirmed", spell=spell.icon, who=r)
        every = self._fixed(spell, name_key) or self.duration(spell) - self.settings.refresh_sec
        self._event("buff_cast", who=r, skill=spell.icon, key=spell.key, every_s=round(every, 1),
                    next_in_s=round(every, 1), proof=proof)
        self.log(f"buff {spell.icon} on row {r + 1} ({proof or 'unconfirmed'}), next in {every:.0f}s")
        self.ctx.goto_page(self.settings.return_page)
        return True

    def tick(self, rect):
        """One support action. True when a spell went out (or was tried)."""
        frame = self._grab(rect)
        rows = self.identify(party_bars.read_panel(frame))
        if not rows:
            # rc13.10 (user 03/12: the wizard's own skills never went out): no party panel read = our own buffs
            # still run on their schedule (a "self" row: key only, no heal - a heal needs the name click)
            rows = [{"row": 0, "hp": 100, "grey": False, "name_key": "self", "sig": "self", "mp": None}]
            for s in self._spells("buff"):
                if s.key and s.target == "party" and s.icon not in self._skip_said:
                    self._skip_said.add(s.icon)
                    self._event("skill_skip", key=s.key, spell=s.icon, reason="no_target")
        now = self.clock()
        self._mana_failed(now)
        self._watch(rows, now)
        todo = self.plan(frame, rows, now)
        done = next((i for i, (row, spell, _k) in enumerate(todo)
                     if self.cast(rect, row, spell, now=now) is not None), None)  # None = no MP: the next one
        if done is not None:
            self._skip_rest(todo, done, now)
        dt = 0.0 if self._last_tick is None else min(2.0, now - self._last_tick)
        self._last_tick = now
        if any(k == "heal" for _r, _s, k in todo) and (done is None or todo[done][2] != "heal"):
            rec = getattr(self.ctx, "recorder", None)
            if rec is not None:
                rec.count("support_due_not_cast_s", dt)  # rc13.11.1: a heal due, none pressed
        return done is not None
