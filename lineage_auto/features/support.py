"""Giai đoạn B/C: a wizard that stands still and keeps the party alive (heal / buffs), from the party panel.

Measured on records_game/mage_video (the leader wizard 길이다, 1280x960). One action per tick, in this order:
1. the member with the lowest HP% under ``heal_pct`` (not grey = in range) gets the heal spell (us too);
2. MP under ``mp_low_pct`` = heals only;
3. our own buffs whose icon left the right-edge column (vision.buff_column) are cast again;
4. party buffs by timer per member x spell, again ``refresh_sec`` before they run out (members that are not grey).
A target is chosen by clicking its NAME in the party panel (a yellow frame shows who is selected; the click never
walks) and checked before the key; the key waits for the shared countdown (vision.hotbar.slot_ready). Nothing here
clicks the ground. A buff's duration 0 = measured on our own column: the cast until the icon goes.
"""
import os
import time

import cv2

from ..vision import buff_column, hotbar, party_bars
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


class SupportFeature(Feature):
    key = "support"

    def __init__(self, ctx, clock=time.monotonic):
        super().__init__(ctx)
        self.clock = clock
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
        self._party_t = -1e9
        self._mp_low = False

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

    def _spells(self, role):
        return [s for s in self.settings.spells if s.enabled and s.role == role]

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
            if spell.target == "party" or icon is None:
                continue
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
        cands = sorted((r for r in rows if not r["grey"] and r["hp"] < self.settings.heal_pct
                        and self._fail_until.get(r["name_key"], 0) <= now), key=lambda r: r["hp"])
        for r in cands:
            spell = next((s for s in heals if s.target == "both" or (s.target == "self") == (r["row"] == 0)), None)
            if spell is not None:
                return r, spell
        return None

    def _self_due(self, frame, spell, now):
        cast = self._self_cast.get(spell.icon)
        # an icon that never showed after our cast is not read (another skin / scale): the timer decides, no spam
        if self.icon(spell.icon) is not None and (cast is None or self._seen.get(spell.icon, True)):
            return self._gone.get(spell.icon, 0) >= GONE_READS and (cast is None or now - cast > RECAST_GUARD)
        return cast is None or now >= cast + self.duration(spell) - self.settings.refresh_sec

    def _party_due(self, row, spell, now):
        key = (row["name_key"], spell.icon)
        cast = self.timers.get(key)
        if cast is None:
            return True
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
        if me is not None:
            for spell in buffs:
                if spell.target in ("self", "both") and self._self_due(frame, spell, now):
                    return me, spell
            if any(0 < self._gone.get(s.icon, 0) < GONE_READS for s in buffs if s.target != "party"):
                return None  # one of our icons just went: read it again before the party's turn
        for spell in buffs:
            if spell.target not in ("party", "both"):
                continue
            for r in rows:
                if (r["row"] and not r["grey"] and self._fail_until.get(r["name_key"], 0) <= now
                        and self._party_due(r, spell, now)):
                    return r, spell
        return None

    # ---------------------------------------------------------------- acting
    def _click_name(self, rect, row):
        f = rect.w / party_bars.BASE_W
        x, y = party_bars.row_click(row, f)
        # never a click outside the party panel: a click on the ground walks the character
        if not (x < party_bars.PANEL_X[1] * f and y < party_bars.row_top(party_bars.PANEL_ROWS, f)):
            raise ValueError(f"party click {(x, y)} outside the panel")
        self.input.click_at(*rect.to_screen(x, y))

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

    def cast(self, rect, row, spell, now=None):
        """Select ``row`` in the party panel, press ``spell``; True when the key was pressed."""
        now = self.clock() if now is None else now
        r, name_key, before = row["row"], row["name_key"], row["hp"]
        if not self._select(rect, r):
            self._fail_until[name_key] = now + FAIL_SKIP_SEC
            self._event("target_fail", row=r, spell=spell.icon)
            self.log(f"could not select party row {r + 1} for {spell.icon}")
            return False
        frame = self._wait_ready(rect, spell, self._open(rect, spell.page))
        self.input.press(spell.key)
        self.ctx.sleep(CONFIRM_SEC)
        after_frame = self._grab(rect)
        rows = party_bars.read_panel(after_frame)
        icon = self.icon(spell.icon)
        cooled = hotbar.slot_ready(after_frame, spell.key, icon) is False if icon is not None else None
        if spell.role == "heal":
            after = next((x["hp"] for x in rows if x["row"] == r), None)
            self._event("heal", who=r, hp_before=before, hp_after=after, countdown=cooled)
            self.log(f"heal row {r + 1}: {before}% -> {after}%")
        else:
            self.timers[(name_key, spell.icon)] = now
            self._expired.discard((name_key, spell.icon))
            if r == 0:
                self._self_cast[spell.icon] = now
                self._gone[spell.icon] = 0
                self._seen[spell.icon] = False
            self._event("buff", spell=spell.icon, who=r, countdown=cooled)
            self.log(f"buff {spell.icon} on row {r + 1}")
        self.ctx.goto_page(self.settings.return_page)
        return True

    def tick(self, rect):
        """One support action. True when a spell went out (or was tried)."""
        frame = self._grab(rect)
        rows = party_bars.read_panel(frame)
        if not rows:
            return False
        now = self.clock()
        self._watch(rows, now)
        self._learn(frame, now)
        todo = self.plan(frame, rows, now)
        if todo is None:
            return False
        return self.cast(rect, *todo, now=now) or True
