"""Giai đoạn B/C: a wizard that stands still and keeps the party alive (heal / buffs), from the party panel.

Measured on records_game/mage_video (the leader wizard 길이다, 1280x960). One action per tick, in this order:
1. the member with the lowest HP% under ``heal_pct`` (not grey = in range) gets the heal spell (us too);
2. MP under ``mp_low_pct`` = heals only;
3. our own buffs whose icon left the right-edge column (vision.buff_column) are cast again;
4. party buffs by timer per member x spell, again ``refresh_sec`` before they run out (members that are not grey).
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
MP_SKIP_LOG_SEC = 30.0  # rc13.10.1: skill_skip wait_mp once per key this often (like mana's spell_wait_mp)
CURSOR_WAIT = 0.5  # key_click: the key -> the target cursor, then the click (customer: up to 0.5 s)
CURSOR_POLL = 0.03
REGISTER_READS = 3  # a new name read this many times = a member (saved in SupportSettings.members)
MAX_MEMBERS = 30
EVIDENCE_SEC = 2.0  # rc13.5: our buff icon / the countdown this soon after the key = it went out
EVIDENCE_POLL = 0.25
RECAST_MIN_SEC = 10.0
FAIL_PAUSE_N = 3
FAIL_PAUSE_SEC = 60.0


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
        self._mp_low = False
        self._new = []  # [sig, reads] of names not yet saved as members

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
        """rc13.5: the fixed repeat (s) of ``spell`` on this member (its own, else the spell's), 0 = none."""
        m = self.member(name_key)
        return (m.every(spell.icon) if m is not None else 0.0) or spell.repeat_sec

    def _spells(self, role, now=None):
        now = self.clock() if now is None else now
        return [s for s in self.settings.spells if s.enabled and s.role == role and self._paused.get(s.icon, 0) <= now]

    def _fixed(self, spell, name_key):
        """rc13.5: the seconds between two presses when the user gave a time (repeat / member every / duration),
        else 0 (measured on our column / DEFAULT_BUFF_SEC)."""
        return self.every(spell, name_key) or spell.duration

    def _recent(self, name_key, spell, now):
        last = self._pressed.get((name_key, spell.icon))
        return last is not None and now - last < RECAST_MIN_SEC

    # ---------------------------------------------------------------- members (rc13.1)
    def _match(self, sig, sigs):
        best = max(sigs, key=lambda x: party_bars.sig_similarity(sig, x), default=None)
        return best if best is not None and party_bars.sig_similarity(sig, best) >= party_bars.SIG_SAME else None

    def identify(self, rows, register=REGISTER_READS):
        """name_key = the member's saved name picture (us: "self"); a name read ``register`` times is saved."""
        members = self.settings.members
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
                    new = [sig, 0]
                    self._new.append(new)
                new[1] += 1
                known = new[0]
                if new[1] >= register and len(members) < MAX_MEMBERS:
                    self._new.remove(new)
                    members.append(SupportMember(sig=known))
                    self._event("member_new", row=r["row"])
            r["name_key"] = known
        return rows

    def member(self, name_key):
        return next((m for m in self.settings.members if m.sig == name_key), None)

    def heal_pct(self, row):
        m = self.member(row["name_key"])
        return m.heal_pct if m is not None and m.heal_pct else self.settings.heal_pct

    def buff_list(self, row, spells):
        """``spells`` in this member's own order, the ones it switched off left out (unknown member: as given)."""
        m = self.member(row["name_key"])
        if m is None or not m.buffs:
            return list(spells)
        order = {icon: (i, on) for i, (icon, on) in enumerate(m.buffs)}
        return [s for s in sorted(spells, key=lambda s: order.get(s.icon, (len(order), True))[0])
                if order.get(s.icon, (0, True))[1]]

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

    def _learn(self, frame, now):
        """Our own buffs: present / gone on the column; a buff we cast that ran out teaches its duration."""
        for spell in self._spells("buff"):
            icon = self.icon(spell.icon)
            if spell.target == "party" or icon is None or self._fixed(spell, "self"):
                continue  # rc13.5: a buff with a time is never recast early because its icon is not seen
            if buff_column.has(frame, icon):
                self._gone[spell.icon] = 0
                self._seen[spell.icon] = True
                continue
            self._gone[spell.icon] = self._gone.get(spell.icon, 0) + 1
            cast = self._self_cast.get(spell.icon)
            if self._gone[spell.icon] == GONE_READS and cast is not None and now - cast > RECAST_GUARD:
                sec = now - cast
                if not spell.duration and sec >= MIN_LEARN_SEC:
                    spell.learned = round(sec, 1)
                self._self_cast.pop(spell.icon, None)
                self._event("buff_expired", spell=spell.icon, who=0, sec=round(sec, 1))

    # ---------------------------------------------------------------- deciding
    def _heal_target(self, rows, now):
        heals = self._spells("heal")
        if not heals:
            return None
        cands = sorted((r for r in rows if not r["grey"] and r["hp"] < self.heal_pct(r)
                        and self._fail_until.get(r["name_key"], 0) <= now), key=lambda r: r["hp"])
        for r in cands:
            spell = next((s for s in heals if s.target == "both" or (s.target == "self") == (r["row"] == 0)), None)
            if spell is not None:
                return r, spell
        return None

    def _self_due(self, frame, spell, now):
        cast = self._self_cast.get(spell.icon)
        if self._recent("self", spell, now):
            return False
        every = self._fixed(spell, "self")
        if every:
            return cast is None or now >= cast + every  # rc13.5: the schedule, whatever the icon says
        # an icon that never showed after our cast is not read (another skin / scale): the timer decides, no spam
        if self.icon(spell.icon) is not None and (cast is None or self._seen.get(spell.icon, True)):
            return self._gone.get(spell.icon, 0) >= GONE_READS and (cast is None or now - cast > RECAST_GUARD)
        return cast is None or now >= cast + self.duration(spell) - self.settings.refresh_sec

    def _party_due(self, row, spell, now):
        key = (row["name_key"], spell.icon)
        cast = self.timers.get(key)
        if self._recent(row["name_key"], spell, now):
            return False
        if cast is None:
            return True
        every = self._fixed(spell, row["name_key"])
        if every:
            return now >= cast + every
        end = cast + self.duration(spell)
        if now >= end and key not in self._expired:
            self._expired.add(key)
            self._event("buff_expired", spell=spell.icon, who=row["row"], sec=round(now - cast, 1))
        return now >= end - self.settings.refresh_sec

    def plan(self, frame, rows, now):
        """(row, spell) to cast now, or None."""
        heal = self._heal_target(rows, now)
        if heal is not None:
            return heal
        mp = self._mp(rows)
        low = mp is not None and mp < self.settings.mp_low_pct
        if low != self._mp_low:
            self._mp_low = low
            if low:
                self._event("mp_low", mp=round(mp))
        if low:
            return None
        buffs = [s for s in self._spells("buff") if s.key]
        me = next((r for r in rows if r["row"] == 0), None)
        if me is not None and self._fail_until.get(me["name_key"], 0) <= now:  # rc13.5: row 1 rests too
            for spell in self.buff_list(me, [s for s in buffs if s.target in ("self", "both")]):
                if self._self_due(frame, spell, now):
                    return me, spell
            if any(0 < self._gone.get(s.icon, 0) < GONE_READS for s in buffs if s.target != "party"):
                return None  # one of our icons just went: read it again before the party's turn
        party = [s for s in buffs if s.target in ("party", "both")]
        best = None  # (rank in the member's own list, row): everyone's first buff before anyone's second
        for r in rows:
            if not r["row"] or r["grey"] or self._fail_until.get(r["name_key"], 0) > now:
                continue
            for rank, spell in enumerate(self.buff_list(r, party)):
                if self._party_due(r, spell, now):
                    if best is None or rank < best[0]:
                        best = (rank, r, spell)
                    break
        return best[1:] if best else None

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
        n = self._spell_fails[spell.icon] = self._spell_fails.get(spell.icon, 0) + 1
        if n >= FAIL_PAUSE_N:
            self._spell_fails[spell.icon] = 0
            self._paused[spell.icon] = now + FAIL_PAUSE_SEC
            self.ctx.state["support_paused"] = sorted({*self.ctx.state.get("support_paused", []), spell.icon})
            self._event("spell_paused", spell=spell.icon, fails=n, sec=FAIL_PAUSE_SEC)
            self.log(f"{spell.icon}: {n} fails in a row - paused {FAIL_PAUSE_SEC:.0f} s")
        self._event("target_fail", row=row["row"], spell=spell.icon, order=spell.order, **data)
        self.log(f"target_fail: party row {row['row'] + 1} for {spell.icon} ({spell.order})")
        return False

    def cast(self, rect, row, spell, now=None):
        """Target ``row`` in the party panel and cast ``spell`` in its order; True when it went out."""
        now = self.clock() if now is None else now
        r, name_key, before = row["row"], row["name_key"], row["hp"]
        if not mana.ok(self.ctx, spell.page, spell.key, spell.mp_need):
            said = getattr(self, "_mp_skip_t", None)
            if said is None:
                said = self._mp_skip_t = {}
            if now - said.get(spell.key, -1e9) >= MP_SKIP_LOG_SEC:  # rc13.10.1: was every beat (21/s, e2e h)
                said[spell.key] = now
                self._event("skill_skip", key=spell.key, spell=spell.icon, reason="wait_mp")
            return False  # rc13.10: not booked - cast at the first pick the MP pays for it
        self._pressed[(name_key, spell.icon)] = now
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
        self._expired.discard((name_key, spell.icon))
        self._spell_fails[spell.icon] = 0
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
        self._watch(rows, now)
        self._learn(frame, now)
        todo = self.plan(frame, rows, now)
        if todo is None:
            return False
        return self.cast(rect, *todo, now=now) or True
