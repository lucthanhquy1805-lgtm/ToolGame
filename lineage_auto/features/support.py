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
rc13.11.3 (m7AJBUJV/20261205_221638: the row "ray_sword" F1:F6 was really haste - the name and the picture came from
the old default list, the icon never matched, every press "failed" at a full MP bar): a row is (page, key) (``slot``):
timers / pauses / member lists go by it, the name is the user's free text, the "Loại" box (role + target) decides how
it is pressed. Proof without a picture: the slot's own crop just before the key (``_ref``: the brightest one seen =
ready) going dark, the target's HP rising (heal) or the MP drop (mana.settle). A picture is optional (the Support tab's
"capture icon" -> CAPTURE_DIR). A press that cost no MP while the MP paid for it = mana reason "no_effect": due again
min(every, NO_EFFECT_RETRY_SEC), never paused; NO_EFFECT_WARN of them in a row = state["support_no_effect"] (yellow
line). state["support_last"] {slot: ok / no_effect / wait_mp / far}, state["support_party"] (members in range, all).
rc13.11.4 (m7AJBUJV/20261205_233747: "chay nhanh" party F1:F6 kept one clock per member, a grey member drifted off the
group's cycle, one fail retried only that member; 233032: winged_sword pressed for row 3 only): a party / both buff row
with a time has ONE clock (``_rounds[slot]``). Due -> a ROUND: every eligible member in range (a member's own list still
filters; "both" adds us), pressed back to back (buffs go before heals once a round started, unless danger). The clock
runs from the round's start. A grey member (or one MP stopped the round for) is "owed": pressed once when it can be,
the clock does not move; a new round clears the debts. A failed member (target_fail / mana fail / no_effect) is retried
by itself after RETRY_SEC / min(every, 60 s). A member's own "every" does not apply to a round row. Events buff_round
{key, page, skill, targets, done, owed, reason} (once a round), buff_owed_cast; state["support_round"] for the tab.
Kind "self_click" = the key + a click on our own name (row 1); a "self" (key only) press that brings up the target
cursor is cancelled (right click on the party panel): spell_fail needs_target, state["support_needs_target"] (yellow).
rc13.11.5 (m7AJBUJV/20261206_001308: from t 230 s no spell went out - MP 319/319, no picker cursor after the key, 14
target_fail on row 2, heal spell_paused x 4, row 2 never buffed): a press that did NOTHING (no picker cursor for a
target spell, no countdown / icon / HP rise, no MP drop) is "dead" - never the spell's or the member's fault (no fail
count, no pause, no timer, no mana settle, no member rest). INPUT_LOST_N dead presses in a row = input_lost: one recovery
step per retry press (heals first), LADDER a: game window to the front + a click on our row of the party panel, b: the
hotbar page pressed again, c: the chat input closed (rc13.11.6: _close_chat), d: right click over the party panel (a
stuck target picker), e: the row's order flipped (key_click <-> click_key); then the ladder again, a picture, event
input_lost {step f}, state["support_input_lost"] (red line). The step a press came back on = event input_recover
{step, seconds}.
rc13.11.6: input_lost only for dead presses in a row on 2+ slots, or INPUT_LOST_N in a row of a slot that went out this
run; a slot never ok this run that is dead = its own no_effect (waits min(every, 60 s), yellow line after 3, no ladder).
At most one step per LOST_RETRY_SEC; between steps the slots not dead yet still press, one going out = input_recover
other_ok. Step c reads the chat input line (vision/chat_input, the closed line learned on proven casts): closed / unsure
= no Enter, empty (read twice) = Enter, text = nothing pressed (rc13.11.7: red line, event chat_has_text, on to d / e);
still open after = red line, no repeat; at most once per CHAT_EVERY_SEC. ESC is never sent (the bot's stop key).
A member whose press did not land (the picker came, nothing happened) is retried by itself after OWED_BACKOFF (5, 10,
20, 40, 60, 60 ... s, never given up), the name clicked at NAME_DX (middle / left / right); after 3 the member is
owed "far" when fewer members stand on screen than are in range. A target_fail never pauses the spell (only that member
rests FAIL_SKIP_SEC). One seat of a round = one member (a name read as another saved member took 2 seats: targets
[1, 2, 2, 3, 4]). Pictures (max MAX_SNAPS a hunt, also with recording off): a spell's first fail, every input_lost,
every buff_round.
rc13.11.8 (m7AJBUJV/20261206_052929: a poisoned member's bar turned green, the row vanished from the reader for 30 s,
no heal; heals came every ~1.9 s with a page switch back and forth after each and a fixed 0.8 s wait):
- a row never vanishes for its colour (party_bars status "poison" / "h<hue>"), event member_status {row, status},
  count poisoned_s; a row count that drops with no row turning grey = event + picture party_row_lost;
- Loại "cure" (Giải độc): pressed on a member whose bar reads poison (key + name click), again every CURE_RETRY_SEC
  until the bar is red again; without a cure row the heal runs by HP as before;
- no return_page between presses: back only after RETURN_IDLE_SEC without a press; a heal is confirmed as soon as the
  countdown / an HP rise shows (CONFIRM_POLL, at most CONFIRM_SEC); no MIN_GAP_SEC when the slot's countdown is read
  (_wait_ready waits it); a member whose HP fell FALLING_READS reads in a row is healed under its limit +
  FALLING_BONUS; idle_sleep() URGENT_SLEEP while a member is under its limit. Event heal {latency_ms (first heal of an
  under-limit stretch, from the first read under it), ...}; counts hp_under_limit_s_row<n>.
rc13.11.12: ONE queue for the wizard - the Buff tab rows join the table (``table()``: a "self" / "self_click" buff row
each, pressed only here; the same (page, key) in both tables = one row with the shorter time, state["skill_dup_slots"]
yellow line). Due buffs go longest overdue first, party round rows after our own; a due buff left behind a press says
skill_skip "queued" {waited_s}; buff_cast carries due_wait_s (summary skill_due_wait_s).
rc13.11.13 (new_4_ps: the heal F1:F5 saved as a party buff every 1300 s = one heal per member, then 100 s of nothing
with members at 54-63 %): a poisoned member is healed under its limit + POISON_BONUS and before the buffs (a buff
still gets its turn after HEAL_RUN_MAX heals); counts heal_idle_s / member_grey_low_s (_heal_watch), event
heal_blocked_grey {row, hp, s}. A buff row with a time AND an HP limit (SupportSpell.conflict) is only warned about.
rc13.11.17 (mLQC72HT: 5 members ticked "buff only", F1:F12 never pressed, nothing logged): the name pictures saved by
older builds held the scene too, so no row was ever one of the ticked members. identify() takes such a picture over
(party_bars.in_old_sig: the clean name replaces it) and merges the members that are one person (member_merge). A buff
kept from a member by the list = skill_skip not_in_only_list (once a round); ticked members and none of them read for
ONLY_WARN_SEC = event buff_only_no_match every SKIP_LOG_SEC + state["support_only_no_match"] (orange line).
rc13.11.32: "buff only" became SupportMember.no_shared (a member without its own list gets no shared buff); a skill
in some member's list is for those members only (even when its table row is off); buff_only_no_match is gone.
state["support_match"] = per panel row the saved member it is taken for.
rc13.11.19 (mLQC72HT/20261208_214335: heal < 80 % and danger 80 % = every heal was "danger", F12 went to one of 4 ticked
members): while a member needs a heal, ONE buff goes between two heals (never two buffs in a row) once it waited
SupportSettings.buff_between_sec (0 = never). Under danger_pct / with a poisoned member at most one per
buff_between_sec; above it after every heal, or after HEAL_RUN_MAX heals. A round's debts keep since when they wait
(rd["since"], the member table's "owed"). Events buff_interleave, buff_round / buff_owed_cast {round_s}.
"""
import dataclasses
import os
import time

import cv2

from .. import app_paths
from ..characters.base import HOTKEYS
from ..config.models import SupportMember, SupportSpell
from ..control.arbiter import urgent
from ..skills.catalog import get_catalog
from ..vision import buff_column, chat_input, hotbar, party_bars
from ..winapi.cursor import CursorProbe
from . import mana
from .base import Feature

ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "support", "icons")
CAPTURE_DIR = app_paths.data_path("support_icons")  # rc13.11.3: pictures the user captured (Support tab)
NO_EFFECT_DEAD_N = 3  # rc13.11.32: dead presses of one slot in a row, on >= 2 members, before the slot waits 60 s
BUFF_DEAD_RETRY_SEC = 5.0  # rc13.11.32: SupportSettings.buff_dead_retry_sec default
BUFF_MAX_WAIT_SEC = 8.0  # rc13.11.32: SupportSettings.buff_max_wait_sec default
NO_EFFECT_RETRY_SEC = 60.0  # rc13.11.3: a press that did nothing at a paid MP is tried again at most this soon
NO_EFFECT_WARN = 3
PARTY_HP_EVERY = 5.0  # event party_hp
SELECT_RETRIES = 2  # clicks on a name after the first one before the turn is given up (target_fail)
SELECT_WAIT = 0.15  # s from a click on a name to the yellow frame
FAIL_SKIP_SEC = 5.0  # a member that could not be selected is left alone this long
COOLDOWN_MAX = 6.0  # longest wait for the shared countdown before a key
COOLDOWN_POLL = 0.05  # rc13.11.8: 0.2 -> 0.05, the next heal right when the countdown ends
CONFIRM_SEC = 0.8  # key -> read the HP / countdown again (rc13.11.8: at most; polled every CONFIRM_POLL)
CONFIRM_POLL = 0.1
RETURN_IDLE_SEC = 2.0  # rc13.11.8: back to return_page only after this long without a press
CURE_RETRY_SEC = 3.0  # rc13.11.8: a cure row on a member still poisoned
POISON_BONUS = 15  # rc13.11.13: a poisoned member is healed under its limit + this (the poison goes on)
HEAL_IDLE_SEC = 2.0  # rc13.11.13: heal_idle_s = a member to heal, none healed for longer than this
HEAL_MISS_WARN_SEC = 3.0  # rc13.11.32: SupportSettings.heal_miss_warn_sec default
GREY_LOG_SEC = 10.0  # rc13.11.13: heal_blocked_grey again this often while the member stays grey and low
FALLING_READS = 2  # rc13.11.8: HP fell this many reads in a row ...
FALLING_BONUS = 10  # ... = healed under its limit + this
URGENT_SLEEP = 0.05  # rc13.11.8: the tick sleep while a member is under its limit (party read <= 0.2 s)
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
HEAL_RUN_MAX = 3  # rc13.11: above danger_pct a buff goes after this many heals in a row
MIN_GAP_SEC = 0.6  # rc13.11: one press per this
SKIP_LOG_SEC = 30.0  # rc13.11: skill_skip once per (key, reason, member) this often
INPUT_LOST_N = 2  # rc13.11.5: dead presses in a row = the game takes no input (module docstring)
LADDER = "abcde"
LOST_RETRY_SEC = 5.0  # rc13.11.6: also the least time between two steps
CHAT_KEY = "enter"
CHAT_EVERY_SEC = 60.0  # rc13.11.6: step c at most this often
CHAT_SETTLE = 0.3
CHAT_LEARN_SEC = 10.0
OWED_BACKOFF = (5.0, 10.0, 20.0, 40.0, 60.0)
NAME_DX = (0, -40, 40)  # px from row_click x 130: the name box is x 80-206
FAR_TRIES = 3
MAX_SNAPS = 200
ROUND_SYNC_SEC = 10.0  # rc13.11.15: a new round also takes the members whose own clock is up this soon
SEAT_SAME = 0.6  # rc13.11.15: two name pictures this alike on one seat = one member read twice (two members: <= 0.41)
OLD_READS = 3  # rc13.11.17: a clean name read this often may take over an old saved picture
SNAP_DIR = "support_snaps"  # under records/ when the hunt is not recorded


def config_warnings(settings):
    """rc13.11.32: the Support tab's orange lines -> (members whose "heal earlier" % is under the heal rows' own limit -
    kept in the file, never used: [label]), (a member's timed buff that only goes out under an HP %: [(label, skill,
    pct)])."""
    heals = [s for s in settings.spells if s.enabled and s.key and s.role == "heal" and s.target in ("party", "both")]
    floor = min((s.hp_below for s in heals), default=0)
    low = [settings.member_label(m) for m in settings.members
           if m.sig != "self" and 0 < m.heal_pct < floor]
    hp = []
    for m in settings.members:
        for ref, every, pct in m.buffs:
            row = next((s for s in settings.spells if ref in s.refs()), None)
            if 0 < pct < 100 and row is not None and row.role == "buff" and (every or row.repeat_sec or row.duration):
                hp.append((settings.member_label(m), row.label, int(pct)))
    return low, hp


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
        self.dedupe_members()  # rc13.11.32: one entry per name before the first read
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
        self._seat = {}  # rc13.11.15: panel row -> the member last read there
        self._lines = {}  # rc13.11.43: member sig -> panel line of the last read (seats())
        self.ctx.state["support_members"] = []
        self.ctx.state["support_match"] = []
        self._new = []  # [sig, reads] of names not yet saved as members
        self._due_t = {}  # rc13.11: (name_key, icon) -> monotonic when that buff first stood due
        self._heal_run = 0
        self._buff_t, self._buff_last = -1e9, False  # rc13.11.19: the last buff tried, it was the last press
        self._last_cast = -1e9
        self._skip_t = {}
        self.ctx.state["support_status"] = []
        self._booking = {}  # rc13.11.2: (name_key, icon) -> ("page:key", spell, monotonic) of unproven presses
        self._last_tick = None
        self._seen_t = {}  # rc13.11.1: member sig -> monotonic it was last in the party panel
        self.ctx.state["support_absent"] = []
        self._refs = {}  # rc13.11.3: slot -> the brightest crop of it seen before a press (= ready)
        self._no_effect = {}  # rc13.11.3: slot -> no_effect presses in a row
        self.ctx.state["support_no_effect"] = []
        self.ctx.state["support_last"] = {}
        self.ctx.state["support_party"] = None
        self._rounds = {}  # rc13.11.4: slot -> the row's round (see the module docstring)
        self.ctx.state["support_round"] = {}
        self.ctx.state["support_needs_target"] = []
        self._dead_n = 0  # rc13.11.5: dead presses in a row
        self._lost = None  # rc13.11.5: the input_lost episode {t0, wall, i, next, step, slot, dead}
        self._dead_streak = set()  # rc13.11.6: slots of the dead presses in a row
        self._dead_slot = {}  # rc13.11.6: slot -> its dead presses in a row
        self._ok_slots = set()  # rc13.11.6: slots that reached the game this run
        # rc13.11.32: (member, slot) -> retry after a dead press; slot -> members of its dead presses in a row
        self._dead_wait, self._dead_seq, self._key_frame, self._ok_t = {}, {}, None, None
        self._dead_paused = set()  # rc13.11.6: slots waiting as their own no_effect
        self._chat = chat_input.ChatInput()
        self._chat_t = self._chat_learn_t = -1e9
        self.ctx.state["support_chat_stuck"] = self.ctx.state["support_chat_text"] = False
        self._flip = set()  # rc13.11.5: slots pressed in the other order (step e)
        self._tries = {}  # rc13.11.5: (name_key, slot) -> fails in a row of that member
        self._snap_n = 0
        self._snapped = set()  # slots whose first fail was pictured
        self._press_t = -1e9
        self._rect = None
        self.ctx.state["support_input_lost"] = None
        self._hp_hist = {}  # rc13.11.8: row -> [last hp, falls in a row]
        self._status = {}  # rc13.11.8: row -> last bar status
        self._row_n = None
        self._under = {}  # rc13.11.8: row -> its heal limit, this tick
        self._under_t = {}  # rc13.11.8: row -> [monotonic of the first read under the limit, healed since]
        self._miss, self._healed_at = {}, {}  # rc13.11.32: row -> [under its limit since, last heal_missed]; last heal
        self._heal_t = self._low_t = None  # rc13.11.13: the last heal pressed / since when a member needs one
        self._grey_low = {}  # rc13.11.13: row -> [monotonic it turned grey and low, last event, hp]

    # ---------------------------------------------------------------- helpers
    def icon(self, name):
        """The row's optional picture: a captured one (CAPTURE_DIR), else a bundled one; "" = none."""
        if name not in self._icons:
            path = next((p for p in (os.path.join(CAPTURE_DIR, f"{name}.png"), os.path.join(ICON_DIR, f"{name}.png"))
                         if os.path.exists(p)), None) if name else None
            self._icons[name] = cv2.imread(path) if path else None
        return self._icons[name]

    def _ref(self, spell, frame=None):
        """rc13.11.3: the slot's ready picture: the row's own picture, else the brightest pre-press crop seen; with
        ``frame`` (the open page just before a key) that crop is offered first."""
        own = self.icon(spell.icon)
        if own is not None:
            return own
        crop = hotbar.slot_icon(frame, spell.key) if frame is not None else None
        old = self._refs.get(spell.slot)
        if crop is not None and crop.size and (old is None or hotbar.bright_share(crop) > hotbar.bright_share(old)):
            self._refs[spell.slot] = old = crop.copy()
        return old

    def _last(self, spell, what):
        self.ctx.state.setdefault("support_last", {})[spell.slot] = what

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
        if spell.role in ("heal", "cure"):
            return 0.0  # rc13.11.3: the "Loại" box: a heal goes by HP only (rc13.11.8: a cure by the bar's colour)
        m = self.member(name_key)
        return (m.every(spell) if m is not None else 0.0) or spell.repeat_sec or spell.duration

    def hp_limit(self, spell, row):
        """rc13.11: cast only while the target's HP% is under this (the member's own value, else the skill's)."""
        m = self.member(row["name_key"])
        own = m.entry(spell) if m is not None else None
        if not self.every(spell, row["name_key"]):
            # rc13.11.32 (m7AJBUJV/20261213_140652: members with "heal at %" 10 under a 70 % heal row went to 2 %
            # unhealed): the member's box only RAISES the row's limit (heal earlier), never lowers it
            limit = max(spell.hp_below, m.heal_pct if m is not None else 0, own[2] if own and own[2] else 0)
        elif own and own[2]:
            return own[2]
        else:
            limit = spell.hp_below
        base = limit
        if spell.role == "heal" and self.falling(row):
            limit = min(100, limit + FALLING_BONUS)  # rc13.11.8: losing HP read after read
        if spell.role == "heal" and row.get("status") == "poison":
            limit = min(100, max(limit, base + POISON_BONUS))  # rc13.11.13
        return limit

    def _heal_watch(self, rows, now):
        """rc13.11.13: how long the party went unhealed. A conflict row counts as a heal: that is what it was meant for."""
        dt = 0.0 if self._last_tick is None else min(2.0, max(0.0, now - self._last_tick))
        rec = getattr(self.ctx, "recorder", None)
        mp = self._mp(rows)
        spells = [s for s in self.table() if s.enabled and s.key and (s.role == "heal" or s.conflict)]
        need = False
        low = {}
        warn = getattr(self.settings, "heal_miss_warn_sec", HEAL_MISS_WARN_SEC)
        missing = set()
        for r in rows:
            mine = [s for s in spells if s.target == "both" or (s.target == "party") == bool(r["row"])]
            mine = [s for s in mine if r["hp"] < self.hp_limit(s, r)]
            if mine and r["grey"]:
                low[r["row"]] = r["hp"]
                if rec:
                    rec.count(f"member_grey_low_s_row{r['row'] + 1}", dt)  # rc13.11.32: per row too
            elif mine:
                need = need or any((mp is None or mp >= s.mp_stop_pct)
                                   and mana.can_pay(self.ctx, s.page, s.key, s.mp_need) for s in mine)
                missing.add(r["row"])
                self._heal_missed(r, mine, mp, now, dt, warn)
        for row in [k for k in self._miss if k not in missing]:
            self._miss.pop(row)
        self._low_t = (now if self._low_t is None else self._low_t) if need else None
        if need and now - max(self._low_t, -1e9 if self._heal_t is None else self._heal_t) >= HEAL_IDLE_SEC and rec:
            rec.count("heal_idle_s", dt)
        if low and rec:
            rec.count("member_grey_low_s", dt)
        for row in set(low) | set(self._grey_low):
            if row in low:
                g = self._grey_low.setdefault(row, [now, now, low[row]])
                g[2] = low[row]
            else:
                g = self._grey_low.pop(row)
            if now - g[1] >= (GREY_LOG_SEC if row in low else HEAL_IDLE_SEC):
                g[1] = now
                self._event("heal_blocked_grey", row=row, hp=g[2], s=round(now - g[0], 1))

    def _heal_missed(self, r, mine, mp, now, dt, warn):
        """rc13.11.32: a member (not grey) under its heal limit and not healed for SupportSettings.heal_miss_warn_sec -> event
        heal_missed {row, name, hp, limit, why} once per that many s, summary heal_missed_s per row."""
        row = r["row"]
        m = self._miss.setdefault(row, [now, -1e9])
        start = max(m[0], self._healed_at.get(row, -1e9))
        if not warn or now - start < warn:
            return
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            rec.count(f"heal_missed_s_row{row + 1}", dt)
        if now - m[1] < warn:
            return
        m[1] = now
        s = mine[0]
        why = ("paused" if self._paused.get(s.slot, 0) > now else
               "mp_stop" if mp is not None and mp < s.mp_stop_pct else
               "wait_mp" if not mana.can_pay(self.ctx, s.page, s.key, s.mp_need) else
               "failing" if self._fail_until.get(r["name_key"], 0) > now else "busy")
        self._event("heal_missed", row=row, name=self._who(r), hp=r["hp"], limit=self.hp_limit(s, r), why=why)

    def falling(self, row):
        return self._hp_hist.get(row["row"], (0, 0))[1] >= FALLING_READS

    def table(self):
        """rc13.11.12: the Support rows + the Buff tab rows (module docstring), one row per (page, key)."""
        rows, by_slot, dup = [], {}, []
        for sp in self.settings.spells:
            if sp.enabled and sp.key and sp.slot in by_slot:
                continue  # the first row of a slot wins inside one table (the tab warns)
            rows.append(sp)
            if sp.enabled and sp.key:
                by_slot[sp.slot] = len(rows) - 1
        for key in HOTKEYS if self.account.buffs_in_support() else ():
            b = self.account.buff(key)
            if not b.active:
                continue
            mine = SupportSpell(role="buff", name=b.label(get_catalog()), page=b.page, key=key, target=b.kind,
                                repeat_sec=b.period(), mp_need=b.mp_need, mp_stop_pct=b.mp_stop_pct)
            i = by_slot.get(mine.slot)
            if i is None:
                rows.append(mine)
                by_slot[mine.slot] = len(rows) - 1
                continue
            dup.append(mine.slot)  # merged: one press, the shorter time
            old = rows[i]
            every = min(x for x in (old.repeat_sec or old.duration, mine.repeat_sec) if x) if old.role == "buff" else 0
            if every:
                rows[i] = dataclasses.replace(old, repeat_sec=every)
        self.ctx.state["skill_dup_slots"] = dup
        return rows

    def _spells(self, role=None, now=None):
        now = self.clock() if now is None else now
        return [s for s in self.table() if s.enabled and (role is None or s.role == role)
                and self._paused.get(s.slot, 0) <= now]

    def _fixed(self, spell, name_key):
        return self.every(spell, name_key)

    def _recent(self, name_key, spell, now):
        last = self._pressed.get((name_key, spell.slot))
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
                if new[1] >= min(register, OLD_READS):
                    old = self._old_pictures(sig, rows)
                    if old:
                        self._new.remove(new)
                        r["name_key"] = self._merge(old, sig)
                        continue
                # rc13.11.43: only the unnamed members ON the panel now (8 left-the-party entries blocked every new name)
                seen = [x["sig"] for x in rows if x.get("sig") and x["sig"] != "self"]
                unnamed = sum(1 for m in members if m.sig != "self" and not m.name and self._match(m.sig, seen) is not None)
                if (new[1] >= register and (register <= 1 or now - new[2] >= REGISTER_SEC)
                        and len(members) < MAX_MEMBERS and not self._thin(sig)
                        and unnamed < max(MAX_UNNAMED, len(rows) + 2)):  # rc13.11.21: a party of 9+ unnamed
                    self._new.remove(new)
                    members.append(SupportMember(sig=known))
                    self._event("member_new", row=r["row"])
            else:
                same = [m for m in members if m.sig != "self" and self._alike(sig, m.sig) >= party_bars.SIG_SAME]
                if len(same) > 1:
                    known = self._merge(same)
            r["name_key"] = known
        # rc13.11.15: a grey row's name is not read (its name_key is the scene behind): the member last seen on that seat,
        # unless it is on another row now
        here = {r["name_key"] for r in rows if not r.get("grey")}
        for r in rows:
            if not r.get("grey"):
                self._seat[r["row"]] = r["name_key"]
            else:
                was = self._seat.get(r["row"])
                r["name_key"] = was if was is not None and was not in here else f"grey{r['row']}"
        self._lines = {r["name_key"]: r["row"] + 1 for r in rows if r.get("row")}  # rc13.11.43: the tab's "line N"
        return rows

    def _old_pictures(self, sig, rows):
        """rc13.11.17: the saved members whose picture (an older build: name + scene) shows this name."""
        seen = [r["sig"] for r in rows if r.get("sig") and r["sig"] != "self"]
        return [m for m in self.settings.members if m.sig != "self" and party_bars.in_old_sig(sig, m.sig)
                and self._match(m.sig, seen) is None
                and not any(party_bars.sig_width(o) > party_bars.sig_width(sig) and party_bars.in_old_sig(o, m.sig)
                            for o in seen)]

    def _merge(self, same, sig=None):
        """rc13.11.17: these saved members are one person -> one entry (with the picture ``sig``), its sig. Two names
        the user typed differently are never merged."""
        keep = max(same, key=lambda m: (bool(m.name), bool(m.buffs)))  # the first of the best
        rest = [m for m in same if m is not keep and m.name in ("", keep.name)]
        for m in rest:
            keep.no_shared = keep.no_shared and m.no_shared  # one entry ticked "buff only" (old) = the person was
            keep.heal_pct = keep.heal_pct or m.heal_pct
            keep.buffs = keep.buffs or m.buffs
        if sig:
            keep.sig = sig
        if rest:
            gone = {id(m) for m in rest}
            self.settings.members[:] = [m for m in self.settings.members if id(m) not in gone]
            self._event("member_merge", member=self.settings.member_label(keep), n=len(rest))
            self.log(f"{len(rest) + 1} saved members are one person - merged")
        return keep.sig

    def _seat_now(self, frame, row):
        """rc13.11.15: the panel row this member is on NOW (rows move when somebody joins / leaves; the countdown wait
        before a key can take seconds); its old row when the name is not read."""
        if not row.get("sig") or row["sig"] == "self":
            return row["row"]
        rows = [x for x in party_bars.read_panel(frame) if x.get("sig") and x["sig"] != "self"]
        best = max(rows, key=lambda x: self._alike(x["sig"], row["sig"]), default=None)
        return best["row"] if best is not None and self._alike(best["sig"], row["sig"]) >= party_bars.SIG_SAME \
            else row["row"]

    @staticmethod
    def _alike(a, b):
        return 1.0 if a == b else party_bars.sig_similarity(a, b)

    @staticmethod
    def _thin(sig):
        img = party_bars.sig_image(sig)
        return img is None or int(img.sum()) // 255 < SIG_MEMBER_PX

    def dedupe_members(self):
        """rc13.11.32: saved members whose pictures are one name (sig_similarity >= SIG_SAME) -> one entry each (_merge:
        the one with a name / own buffs kept, the rest's settings folded in). -> entries removed."""
        n0 = len(self.settings.members)
        i = 0
        while i < len(self.settings.members):
            m = self.settings.members[i]
            if m.sig != "self":
                same = [x for x in self.settings.members if x.sig != "self"
                        and (x is m or self._alike(m.sig, x.sig) >= party_bars.SIG_SAME)]
                if len(same) > 1:
                    self._merge(same)
            i += 1
        return n0 - len(self.settings.members)

    def clean_members(self):
        """Support tab "clean members": rc13.11.32 duplicates of one name merged (dedupe_members). rc13.11.43: nobody else
        is dropped here - the tab then syncs with the party panel (absent_members / drop_members, the user confirms)."""
        return self.dedupe_members()

    def absent_members(self, rows):
        """rc13.11.43 ("read party panel" / "clean members", never in the hunt): -> (saved members no row of this read is,
        why). A grey row = the member last seen on its seat (kept). Nothing (None) when no row has a readable name that
        is not grey (minimised, panel covered) or a lit row's name is unread: why "no_rows" / "unread"."""
        rows = [r for r in rows if r.get("row")]
        if not any(r.get("sig") and not r.get("grey") for r in rows):
            return None, "no_rows"
        if any(not r.get("sig") and not r.get("grey") for r in rows):
            return None, "unread"
        here = {r["name_key"] for r in self.identify(rows, register=1)}
        return [m for m in self.settings.members if m.sig != "self" and m.sig not in here], ""

    def drop_members(self, gone):
        """rc13.11.43: the user said yes -> these entries leave the list."""
        ids = {id(m) for m in gone}
        self._event("member_drop", members=[self.settings.member_label(m) for m in gone])
        self.settings.members[:] = [m for m in self.settings.members if id(m) not in ids]
        return len(gone)

    def seats(self):
        """rc13.11.43: member sig -> the party panel line (1 = us) of the last read; a member not in it = absent."""
        return dict(self._lines)

    def member(self, name_key):
        return next((m for m in self.settings.members if m.sig == name_key), None)


    def _own_refs(self):
        """rc13.11.32: the skills some member lists as its own (a per-member skill)."""
        return {b[0] for m in self.settings.members for b in m.buffs}

    def _used(self, spell):
        """rc13.11.32: a table row is pressed when it is on, or - off - for the members that list it (the row only
        gives the key, page and default time; never for us)."""
        return spell.enabled or bool(spell.key and spell.refs() & self._own_refs())

    def buff_list(self, row, spells):
        """rc13.11: a member's own list (SupportMember.buffs, in its order) replaces the table's skills for it.
        rc13.11.32 (user: "a skill added under a member is for that member only"): a skill some member lists is for
        the members that list it; a member without a list gets the shared skills nobody lists, none when ticked
        no_shared (heals / cures are no matter of this list)."""
        m = self.member(row["name_key"])
        if m is not None and m.buffs:
            out = []
            for b in m.buffs:  # rc13.11.3: an entry names the row's slot (or its old name)
                out += [s for s in spells if b[0] in s.refs() and s not in out]
            return out
        if m is not None and m.no_shared:
            return []
        own = self._own_refs()
        return [s for s in spells if s.enabled and not (s.refs() & own)]

    # ---------------------------------------------------------------- reading
    def _watch(self, rows, now):
        if now - self._party_t >= PARTY_HP_EVERY:
            self._party_t = now
            self._event("party_hp", hp=[r["hp"] for r in rows], grey=[r["row"] for r in rows if r["grey"]])
        party = [r for r in rows if r["row"]]
        self.ctx.state["support_party"] = (sum(1 for r in party if not r["grey"]), len(party))
        grey = {r["row"] for r in rows if r["grey"]}  # rc13.11.13: a grey row's name_key changes with the scene behind
        new_grey = False
        for r in rows:
            if r["grey"] and r["row"] not in self._grey:
                self._event("member_grey", row=r["row"])
                new_grey = True
        self._grey = grey
        # rc13.11.8 A1: bar colour, HP falling read after read, a row lost without turning grey
        dt = 0.0 if self._last_tick is None else min(2.0, max(0.0, now - self._last_tick))
        rec = getattr(self.ctx, "recorder", None)
        for r in rows:
            st = r.get("status", "")
            if st != self._status.get(r["row"], ""):
                self._event("member_status", row=r["row"], status=st or "normal")
            self._status[r["row"]] = st
            if st == "poison" and rec is not None:
                rec.count("poisoned_s", dt)
            h = self._hp_hist.setdefault(r["row"], [r["hp"], 0])
            h[1] = h[1] + 1 if r["hp"] < h[0] else 0 if r["hp"] > h[0] else h[1]
            h[0] = r["hp"]
        seen = {r["row"] for r in rows}
        for k in [k for k in self._status if k not in seen]:
            self._status.pop(k)
            self._hp_hist.pop(k, None)
        if self._row_n is not None and len(rows) < self._row_n and not new_grey:
            self._event("party_row_lost", was=self._row_n, now=len(rows))
            self._snap("party_row_lost")
        self._row_n = len(rows)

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
            if (r["grey"] or self._fail_until.get(r["name_key"], 0) > now
                    or self._dead_wait.get((r["name_key"], spell.slot), 0) > now):
                continue
            if r["row"] == 0 and spell.target in ("self", "self_click", "both") and spell.enabled:
                out.append(r)
            elif r["row"] and spell.target in ("party", "both") and (
                    spell in self.buff_list(r, [spell]) or (spell.enabled and not self.every(spell, r["name_key"]))):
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
                self._skip(now, None, "member_absent", member=self.settings.member_label(m))
                if now - self._seen_t.setdefault(m.sig, now) >= ABSENT_WARN_SEC:
                    absent.append(self.settings.member_label(m))
        self.ctx.state["support_absent"] = absent

    def plan(self, frame, rows, now):
        """[(row, spell, "heal" | "buff")] in the order to try them, [] = nothing due (module docstring, rc13.11 /
        rc13.11.1)."""
        mp = self._mp(rows)
        heals, buffs, status = [], [], []
        self._absent(rows, now)
        for i, spell in enumerate(s for s in self.table() if s.enabled or s.key):
            label = (spell.page, spell.key, spell.label)
            if not spell.key:
                status.append(label + ("no_key", None, None))
                continue
            if not self._used(spell) or self._paused.get(spell.slot, 0) > now:
                status.append(label + ("off", None, None))
                continue
            if mp is not None and mp < spell.mp_stop_pct:
                status.append(label + ("mp", None, None))
                if self._targets(spell, rows, now):
                    self._skip(now, spell.key, "mp_low", spell=spell.label, mp=round(mp))
                continue
            soonest, mine_h, mine_b = None, [], []
            if not spell.is_self and not self._targets(spell, rows, now) and any(
                    r["row"] and r["grey"] for r in rows):
                self._last(spell, "far")  # rc13.11.3: every member it could reach is grey (out of range)
            rd = None
            if self._round_row(spell):
                rd, mine_b = self._round_due(spell, rows, now, i)
                soonest = (rd["t"] + rd["every"], "all")
            for r in [] if rd is not None else self._targets(spell, rows, now):
                limit, every = self.hp_limit(spell, r), self.every(spell, r["name_key"])
                if spell.role == "cure":  # rc13.11.8: a poisoned bar, again every CURE_RETRY_SEC until it is red
                    last = self._pressed.get((r["name_key"], spell.slot))
                    if r.get("status") == "poison" and (last is None or now - last >= CURE_RETRY_SEC):
                        mine_h.append((r["hp"], i, r, spell))
                    continue
                if not every:  # by HP: only under the limit
                    if r["hp"] < limit:
                        mine_h.append((r["hp"], i, r, spell))
                        self._under[r["row"]] = limit
                    continue
                if limit < 100 and r["hp"] >= limit:  # a timed skill: 100 = whatever the HP
                    continue
                key = (r["name_key"], spell.slot)
                last = self.timers.get(key)
                due = now if last is None else last + every
                if (soonest is None or due < soonest[0]):
                    soonest = (due, self._who(r))
                if now >= due and not self._recent(r["name_key"], spell, now):
                    mine_b.append((i, r["row"], r, spell, key))
            if (mine_h or mine_b) and not mana.can_pay(self.ctx, spell.page, spell.key, spell.mp_need):
                # rc13.11.1: only this skill waits for mana - no turn taken, its wait does not count
                for b in mine_b:
                    self._due_t.pop(b[4], None)
                if rd is not None:  # rc13.11.4: the round stops here, the rest is owed (pressed once MP allows)
                    for b in mine_b:
                        rd["owed"].setdefault(b[2]["name_key"], "mp")
                    self._round_log(spell, rd, "mp")
                self._skip(now, spell.key, "wait_mp", spell=spell.label)
                self._last(spell, "wait_mp")
                status.append(label + ("mp", None, None))
                continue
            heals += mine_h
            for b in mine_b:
                self._due_t.setdefault(b[4], now)
                buffs.append(b[:4] + (now - self._due_t[b[4]],))
            status.append(label + ("next", soonest[1], max(0, round(soonest[0] - now))) if soonest
                          else label + ("idle", None, None))
        self.ctx.state["support_status"] = status
        # rc13.11.8: above danger_pct a member not healed yet in its under-limit stretch goes first (latency)
        healed = lambda h: h[0] >= self.settings.danger_pct and bool(self._under_t.get(h[2]["row"], (0, False))[1])  # noqa: E731
        heals.sort(key=lambda h: (healed(h), h[0], h[1]))
        # rc13.11.12: our own buffs (both tables alike) longest overdue first, then the party round rows
        buffs.sort(key=lambda b: (self._round_row(b[3]), -(now - self._due_t.get((b[2]["name_key"], b[3].slot), now)),
                                  b[0], b[1]))
        danger = any(h[0] < self.settings.danger_pct for h in heals)
        h = [(x[2], x[3], "heal") for x in heals]
        b = [(x[2], x[3], "buff") for x in buffs]
        if not heals or not buffs:
            return b + h
        poison = any(x[2].get("status") == "poison" for x in heals)
        gap = self.settings.buff_between_sec  # rc13.11.19 (module docstring)
        if self._lost is not None or self._buff_last:
            return h + b
        # rc13.11.32 (m7AJBUJV/143930: buff_between_sec 0, heals 18 s, the round never went): a buff blocked by heals
        # longer than buff_max_wait_sec goes between two heals while nobody is under danger_pct
        most = getattr(self.settings, "buff_max_wait_sec", BUFF_MAX_WAIT_SEC)
        if most > 0 and not danger and max(x[4] for x in buffs) >= most:
            return b + h
        if gap <= 0:
            return h + b
        waited = max(x[4] for x in buffs) >= gap and (not (danger or poison) or now - self._buff_t >= gap)
        return b + h if waited or (not danger and self._heal_run >= HEAL_RUN_MAX) else h + b

    def _member_table(self, rows, now):
        """rc13.11.15: state["support_members"] = [(name, [(skill, "left" | "none" | "owed" | "owed_far" | "far" | "other",
        seconds left / waited)])]: the Support tab's table - every party member x every timed party buff."""
        out, match = [], []
        spells = [s for s in self.table() if self._used(s) and s.key and self._round_row(s)]
        saved = [m for m in self.settings.members if m.sig != "self"]
        for r in rows:
            if not r["row"]:
                continue
            cells = []
            for s in spells:
                rd = self._rounds.get(s.slot) or {"done": {}, "since": {}}
                t, since = rd["done"].get(r["name_key"]), rd["since"].get(r["name_key"])
                left = None if t is None else t + self.every(s, r["name_key"]) - now
                state = ("other" if s not in self.buff_list(r, [s]) else "far" if r["grey"]
                         else "left" if left is not None and left > 0 else "none")
                sec = left if state == "left" else None
                if state in ("none", "far") and since is not None:  # rc13.11.19
                    state, sec = "owed" if state == "none" else "owed_far", now - since
                cells.append((s.label, state, None if sec is None else round(sec)))
            out.append((self._who(r), cells))
            m = self.member(r["name_key"])  # rc13.11.17: "#k name" as on the tab's member list, "" = none
            match.append("" if m is None else f"#{next(i for i, x in enumerate(saved, 1) if x is m)} {m.name}".strip()
                         + (" ✓" if m.no_shared else ""))
        self.ctx.state["support_match"] = match
        self.ctx.state["support_members"] = out
        # rc13.11.43 A2: a lit member without its own list that gets none of the timed party buffs (the rc13.11.32 rule:
        # every one is in somebody's list) -> yellow line "line N: new member, no own buffs"
        bare = []
        for r in rows:
            m = self.member(r["name_key"])
            if (r["row"] and not r["grey"] and spells and (m is None or not (m.buffs or m.no_shared))
                    and not self.buff_list(r, spells)):
                bare.append(r["row"] + 1)
        self.ctx.state["support_new_member"] = bare

    # ---------------------------------------------------------------- rounds (rc13.11.4)
    @staticmethod
    def _round_row(spell):
        return spell.role == "buff" and spell.target in ("party", "both") and bool(spell.repeat_sec or spell.duration)

    def _round_due(self, spell, rows, now, i):
        """-> (round, [(i, row, r, spell, key)] due now). Starts a new round when the row's clock is up."""
        every = spell.repeat_sec or spell.duration
        rd = self._rounds.get(spell.slot)
        if rd is None or now >= rd["t"] + every:
            if rd is not None:
                self._round_log(spell, rd, "cycle_end")
            late = rd is not None and now - (rd["t"] + every) < every
            # rc13.11.15: every member has its own clock - one pressed late in the old round is not pressed again now
            keep = {k: t for k, t in rd["done"].items()
                    if now < t + self.every(spell, k) - min(ROUND_SYNC_SEC, every / 4)} if rd is not None else {}
            since = rd["since"] if rd is not None else {}  # still owed from the old round
            rd = self._rounds[spell.slot] = {"since": since, "first": None, "last": None, "t": rd["t"] + every if late else now, "every": every, "rows": {},
                                             "done": keep, "retry": {}, "owed": {}, "logged": False, "not_only": set()}
        rd["every"] = every
        here = {r["name_key"] for r in rows if not r.get("grey")}
        due = []
        for r in rows:
            nk = r["name_key"]
            if not ((r["row"] == 0 and spell.target == "both" and spell.enabled)
                    or (r["row"] and spell in self.buff_list(r, [spell]))):
                if r["row"] and not r["grey"] and nk not in rd["not_only"]:  # rc13.11.32: once a round, why
                    rd["not_only"].add(nk)
                    m = self.member(nk)
                    self._event("skill_skip", key=spell.key, spell=spell.label,
                                reason="no_shared" if m is not None and m.no_shared and not m.buffs else
                                "not_in_member_list" if m is not None and m.buffs else "member_skill",
                                member=self._who(r))
                continue
            limit = self.hp_limit(spell, r)
            if limit < 100 and r["hp"] >= limit:
                continue
            for k2, seat in list(rd["rows"].items()):
                if seat == r["row"] + 1 and k2 != nk and k2 not in here:
                    del rd["rows"][k2]
                    if not k2.startswith("grey") and self._alike(k2, nk) < SEAT_SAME:
                        continue  # rc13.11.15: the rows moved - another member (what it got stays its own)
                    for part in ("done", "owed", "retry", "since"):
                        if k2 in rd[part]:
                            rd[part].setdefault(nk, rd[part].pop(k2))
            rd["rows"][nk] = r["row"] + 1
            if nk in rd["done"]:
                if now < rd["done"][nk] + self.every(spell, nk):
                    continue
                del rd["done"][nk]  # rc13.11.15: its own clock is up before the row's next round
            rd["since"].setdefault(nk, now)
            if r["grey"]:
                rd["owed"].setdefault(nk, "grey")
                continue
            # rc13.11.5: a failed member goes by its backoff (OWED_BACKOFF 5 s < RECAST_MIN_SEC)
            if (self._fail_until.get(nk, 0) > now or rd["retry"].get(nk, 0) > now
                    or self._dead_wait.get((nk, spell.slot), 0) > now
                    or (nk not in rd["retry"] and self._recent(nk, spell, now))):
                continue
            due.append((i, r["row"], r, spell, (nk, spell.slot)))
        if not due and rd["rows"]:
            self._round_log(spell, rd, "fail" if "fail" in rd["owed"].values() else
                            "grey" if rd["owed"] else "ok")
        self._round_state(spell, rd, now)
        return rd, due

    def _round_log(self, spell, rd, reason):
        if rd["logged"] or not rd["rows"]:
            return
        rd["logged"] = True
        rows = rd["rows"]
        self._event("buff_round", key=spell.key, page=spell.page, skill=spell.label, targets=sorted(rows.values()),
                    done=sorted(rows[k] for k in rd["done"] if k in rows),
                    owed=sorted(rows[k] for k in rd["owed"] if k in rows and k not in rd["done"]), reason=reason,
                    round_s=self._round_s(rd))
        if reason != "stop":
            self._snap("buff_round")

    @staticmethod
    def _round_s(rd):
        """rc13.11.19: the round's first press -> its last one, None = nobody yet."""
        return None if rd["first"] is None else round(rd["last"] - rd["first"], 1)

    def on_stop(self):
        """rc13.11.19: a round the hunt ended in the middle of is logged too (its members left = owed)."""
        for spell in self.table():
            rd = self._rounds.get(spell.slot)
            if rd is not None:
                for k in rd["since"]:
                    rd["owed"].setdefault(k, "heal")
                self._round_log(spell, rd, "stop")

    def _round_state(self, spell, rd, now):
        wall = time.time() - now
        rows = rd["rows"]
        self.ctx.state.setdefault("support_round", {})[spell.slot] = {
            "t": wall + rd["t"], "next": wall + rd["t"] + rd["every"], "ok": len(rd["done"]), "n": len(rows),
            "owed": [(f"row{rows[k]}" if rows[k] > 1 else "self", why, self._tries.get((k, spell.slot), 0))
                     for k, why in rd["owed"].items() if k in rows and k not in rd["done"]]}

    def _round_pressed(self, spell, name_key, now):
        rd = self._rounds.get(spell.slot) if self._round_row(spell) else None
        if rd is None:
            return
        rd["done"][name_key] = now
        rd["since"].pop(name_key, None)
        rd["first"], rd["last"] = now if rd["first"] is None else rd["first"], now
        rd["retry"].pop(name_key, None)
        why = rd["owed"].pop(name_key, None)
        if why is not None:
            self._event("buff_owed_cast", key=spell.key, page=spell.page, skill=spell.label,
                        row=rd["rows"].get(name_key), owed=why, round_s=self._round_s(rd))
        self._round_state(spell, rd, now)

    def _round_failed(self, spell, name_key, now):
        """A member of a round failed: retried alone after OWED_BACKOFF (rc13.11.5), the row's clock stays.
        -> the retry in s, None if not a round row."""
        k = self._tries[(name_key, spell.slot)] = self._tries.get((name_key, spell.slot), 0) + 1
        rd = self._rounds.get(spell.slot) if self._round_row(spell) else None
        if rd is None:
            return None
        retry = OWED_BACKOFF[min(k, len(OWED_BACKOFF)) - 1]
        rd["done"].pop(name_key, None)
        rd["retry"][name_key] = now + retry
        rd["owed"][name_key] = "far" if k >= FAR_TRIES and self._far() else "fail"
        self._round_state(spell, rd, now)
        return retry

    def _far(self):
        """rc13.11.5: fewer party members on screen (their HP bar over the head) than in range in the panel."""
        # shortcut: counts only, it cannot tell WHICH member is off screen; upgrade with a name read over the bars
        frame = self._grab(self._rect) if self._rect is not None else None
        if not hasattr(frame, "shape"):
            return False
        rows = party_bars.read_panel(frame)
        return len(party_bars.members(frame)) < sum(1 for r in rows if r["row"] and not r["grey"])

    def _skip_rest(self, todo, done, now):
        """rc13.11.1: every due skill this tick did not press says why (``done`` = the one pressed)."""
        by = todo[done]
        for row, spell, kind in todo[done + 1:]:
            if kind != by[2]:
                reason = "heal_first" if by[2] == "heal" else "buff_first"
            elif kind == "buff":
                # rc13.11.12: a due buff behind another press goes on the next one - never dropped
                due = self._due_t.get((row["name_key"], spell.slot), now)
                self._skip(now, spell.key, "queued", spell=spell.label, member=self._who(row), by=by[1].key,
                           waited_s=round(max(0.0, now - due), 1))
                continue
            else:
                reason = "blocked_by"
            self._skip(now, spell.key, reason, spell=spell.label, member=self._who(row), by=by[1].key)

    # ---------------------------------------------------------------- acting
    def _name_point(self, rect, row, dx=0):
        f = rect.w / party_bars.BASE_W
        x, y = party_bars.row_click(row, f)
        x += round(dx * f)
        # never a click outside the party panel: a click on the ground walks the character / drops the spell there
        if not (party_bars.PANEL_X[0] * f < x < party_bars.PANEL_X[1] * f
                and party_bars.row_top(0, f) <= y < party_bars.PANEL_BOTTOM * f):  # rc13.11.21: no row cap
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
        icon = self._ref(spell)
        if icon is None:
            return frame
        start, logged = self.clock(), False
        while self.ctx.running and hotbar.slot_ready(frame, spell.key, icon) is False:
            if self.clock() - start > COOLDOWN_MAX:
                break
            if not logged:
                logged = True
                self._event("cooldown_wait", spell=spell.label)
            self.ctx.sleep(COOLDOWN_POLL)
            frame = self._grab(rect)
        return frame

    def _fail(self, row, spell, now, **data):
        # rc13.11.5: only that member rests (FAIL_SKIP_SEC / the round's backoff) - one member never pauses the spell
        self._fail_until[row["name_key"]] = now + FAIL_SKIP_SEC
        self._round_failed(spell, row["name_key"], now)
        self._event("target_fail", row=row["row"], spell=spell.label, order=self._order(spell), **data)
        self._snap_first(spell)
        self._event("support_cast", ok=False, **getattr(self, "_cast_ctx", {}))
        self.log(f"target_fail: party row {row['row'] + 1} for {spell.label} ({spell.order})")
        return False

    def _count_fail(self, spell, now):
        n = self._spell_fails[spell.slot] = self._spell_fails.get(spell.slot, 0) + 1
        if n >= FAIL_PAUSE_N:
            self._spell_fails[spell.slot] = 0
            self._paused[spell.slot] = now + FAIL_PAUSE_SEC
            self.ctx.state["support_paused"] = sorted({*self.ctx.state.get("support_paused", []), spell.label})
            self._event("spell_paused", spell=spell.label, fails=n, sec=FAIL_PAUSE_SEC)
            self.log(f"{spell.label}: {n} fails in a row - paused {FAIL_PAUSE_SEC:.0f} s")

    def _mana_failed(self, now):
        """rc13.11.1 (035730: ray_sword pressed, no MP drop, next in 1500 s): a booked buff whose press failed in
        mana.settle() is due again RETRY_SEC from now."""
        for k, b in list(self._booking.items()):
            if now - b[2] > BOOK_FRESH_SEC:  # settled without a fail: it went out
                del self._booking[k]
                self._tries.pop(k, None)
                self._worked(b[1])
        bad = mana.failed(self.ctx, {b[0] for b in self._booking.values()})
        for key, (slot, spell, _t) in list(self._booking.items()):
            if slot not in bad:
                continue
            del self._booking[key]
            every = self.every(spell, key[0])
            self._snap_first(spell)
            if mana.reason(self.ctx, slot) == "no_effect":
                # rc13.11.3: it did nothing at a paid MP (the effect still runs / a speed potion...): not mana, no pause
                retry = min(every or NO_EFFECT_RETRY_SEC, NO_EFFECT_RETRY_SEC)
                n = self._no_effect[slot] = self._no_effect.get(slot, 0) + 1
                self._last(spell, "no_effect")
                if n >= NO_EFFECT_WARN:
                    self._warn_no_effect(spell, True)
            else:
                retry = RETRY_SEC
                self._count_fail(spell, now)
            back = self._round_failed(spell, key[0], now)
            if back is not None:
                retry = back  # rc13.11.4: only that member again, the row's clock stays; rc13.11.5: 5 -> 60 s
            elif every:
                self.timers[key] = now - every + retry
            self._event("buff_retry", skill=spell.label, key=slot, member=key[0][:8], in_s=retry,
                        reason=mana.reason(self.ctx, slot))

    def _warn_no_effect(self, spell, on):
        text = f"{spell.label} ({spell.slot})"
        warn = [w for w in self.ctx.state.get("support_no_effect") or [] if w != text]
        self.ctx.state["support_no_effect"] = warn + [text] if on else warn

    def _worked(self, spell):
        self._no_effect.pop(spell.slot, None)
        self._warn_no_effect(spell, False)
        self._last(spell, "ok")

    def cast(self, rect, row, spell, now=None):
        """rc13.11.49: a heal goes first in the shared mouse / keyboard queue (urgent); see _cast_spell."""
        if spell.role in ("heal", "cure"):
            with urgent(self.ctx):
                return self._cast_spell(rect, row, spell, now)
        return self._cast_spell(rect, row, spell, now)

    def _cast_spell(self, rect, row, spell, now=None):
        """Target ``row`` in the party panel and cast ``spell`` in its order; True when it went out, False = tried
        (failed / dead), None = no MP (tick() tries the next skill)."""
        now = self.clock() if now is None else now
        r, name_key, before = row["row"], row["name_key"], row["hp"]
        if not mana.ok(self.ctx, spell.page, spell.key, spell.mp_need):
            self._skip(now, spell.key, "wait_mp", spell=spell.label)  # rc13.10.1: once per key / 30 s
            self._last(spell, "wait_mp")
            self.ctx.state["support_status"] = [st[:3] + ("mp", None, None) if st[1] == spell.key and st[0] == spell.page
                                                 else st for st in self.ctx.state.get("support_status") or []]
            return None  # rc13.10: not booked; rc13.11.1: None = tick() tries the next skill
        gap = MIN_GAP_SEC - (self.clock() - self._last_cast)
        if gap > 0 and self._ref(spell) is None:
            self.ctx.sleep(gap)  # rc13.11: one press per MIN_GAP_SEC (rc13.11.8: _wait_ready reads the countdown)
        self._pressed[(name_key, spell.slot)] = now
        self._last_cast = self.clock()
        if spell.role == "heal" or spell.conflict:
            self._heal_t = now
        mp0 = self._mp_abs()
        self._cast_ctx = {"key": spell.key, "skill": spell.label, "target": self._who(row), "hp_before": before,
                          "mp_before": None if self._mp([row]) is None else round(self._mp([row]))}
        armed = cursor = None
        if spell.role == "buff" and spell.target == "self":
            # rc13.5: a self buff (shield...) goes out on the key alone - no name click, no cursor, no right click
            ref = self._ref(spell, self._wait_ready(rect, spell, self._open(rect, spell.page)))
            cursor = self.read_cursor()
            self._key(spell)
            if self._wait_cursor(cursor):
                self._alive(spell)
                return self._needs_target(rect, row, spell, now)
            proof = self._evidence(rect, spell, r, ref)
            if not proof and self._dead(mp0, None):
                return self._dead_press(rect, row, spell, now)
            return self._booked(rect, row, spell, now, proof)
        if self._order(spell) == "click_key":
            if not self._select(rect, r):
                return self._fail(row, spell, now)
            ref = self._ref(spell, self._wait_ready(rect, spell, self._open(rect, spell.page)))
            self._key(spell)
        else:
            frame = self._wait_ready(rect, spell, self._open(rect, spell.page))
            ref, r = self._ref(spell, frame), self._seat_now(frame, row)
            # rc13.11.5: a member whose press did not land is clicked at another spot of its name
            point = self._name_point(rect, r, NAME_DX[self._tries.get((name_key, spell.slot), 0) % len(NAME_DX)])
            self.input.move(*point)  # the picker cursor then shows over the name, the click lands there
            cursor = self.read_cursor()
            self._key(spell)
            armed = self._wait_cursor(cursor)
            self._key_frame = None if armed else self._grab(rect)  # rc13.11.32: the screen of a press that showed nothing
            self.input.click_at(*point)
        if spell.role == "buff":
            # rc13.5: a party buff is booked at the key press, proof or not (a missing countdown is no fail)
            proof = self._evidence(rect, spell, r, ref)
            if not proof and self._dead(mp0, armed):
                return self._dead_press(rect, row, spell, now)
            if not proof and armed and self.read_cursor() != cursor:
                self.input.click_right()  # the picker is still up: cancel it over the panel, the timer runs anyway
            return self._booked(rect, row, spell, now, proof)
        t_key = self.clock()
        if spell.role == "cure":
            self._pressed[(name_key, spell.slot)] = t_key  # rc13.11.13: CURE_RETRY_SEC from the key, not from before the countdown
        while True:  # rc13.11.8: done as soon as the countdown / an HP rise (a cure: the red bar) shows
            self.ctx.sleep(CONFIRM_POLL)
            after_frame = self._grab(rect)
            rows = party_bars.read_panel(after_frame)
            cooled = hotbar.slot_ready(after_frame, spell.key, ref) is False if ref is not None else None
            mine = next((x for x in rows if x["row"] == r), None)
            after = mine["hp"] if mine is not None else None
            went = cooled or (after is not None and after > before) or (
                spell.role == "cure" and mine is not None and mine.get("status") != "poison")
            if went or not self.ctx.running or self.clock() - t_key >= CONFIRM_SEC:
                break
        if not went and self._dead(mp0, armed):
            return self._dead_press(rect, row, spell, now)
        self._alive(spell)
        if armed is not None and not went:
            self.input.click_right()  # still armed: cancel it where the mouse is (over the panel)
            return self._fail(row, spell, now, cursor_changed=armed, hp_before=before, hp_after=after)
        self._spell_fails[spell.slot] = 0
        self._tries.pop((name_key, spell.slot), None)
        self._worked(spell)
        self._heal_run += 1
        self._event("support_cast", ok=True, **self._cast_ctx)
        if spell.role == "cure":
            self._event("cure", who=r, hp_before=before, hp_after=after, countdown=cooled)
            self.log(f"cure row {r + 1}")
            return True
        self._healed_at[r] = now  # rc13.11.32: heal_missed counts from here
        under = self._under_t.get(r)  # rc13.11.8: latency of the first heal of an under-limit stretch only
        first = under[0] if under is not None and not under[1] else None
        if under is not None:
            under[1] = True
        self._event("heal", who=r, hp_before=before, hp_after=after, countdown=cooled,
                    latency_ms=None if first is None else round(1000 * max(0.0, self._press_t - first)))
        self.log(f"heal row {r + 1}: {before}% -> {after}%")
        return True

    # ---------------------------------------------------------------- input lost (rc13.11.5)
    def _order(self, spell):
        if spell.slot not in self._flip:
            return spell.order
        return "key_click" if spell.order == "click_key" else "click_key"

    def _key(self, spell):
        self.input.press(spell.key)
        self._press_t = self.clock()

    def _mp_abs(self):
        mp = mana._mp(self.ctx)
        return mp[0] if mp else None

    def _dead(self, mp0, armed):
        """The press did nothing: no picker cursor (``armed`` False; None = no cursor to wait for) and the MP did not
        drop (read mana.SETTLE_SEC after the key). Without HUD numbers only a missing cursor says so."""
        if armed:
            return False
        wait = mana.SETTLE_SEC - (self.clock() - self._press_t)
        if wait > 0:
            self.ctx.sleep(wait)
        mp1 = self._mp_abs()
        if mp0 is None or mp1 is None:
            return armed is False
        return mp1 >= mp0

    def _dead_press(self, rect, row, spell, now):
        """Not the member's fault: no member rest / round fail / timer / mana settle. rc13.11.6: input_lost only when
        INPUT_LOST_N dead presses in a row span 2 slots, or a slot that went out this run is dead INPUT_LOST_N times
        in a row; a slot never ok this run that is dead = its own no_effect (no ladder)."""
        mana.forget(self.ctx, spell.slot)
        self._dead_n += 1
        self._dead_streak.add(spell.slot)
        n_slot = self._dead_slot[spell.slot] = self._dead_slot.get(spell.slot, 0) + 1
        self._event("support_cast", ok=False, dead=True, **self._cast_ctx)
        frame, self._key_frame = self._key_frame, None
        # rc13.11.32: what the screen said at the press (page tab, chat line, time since the last press that went out)
        seen = {}
        if hasattr(frame, "shape"):
            try:
                seen = {"page_seen": hotbar.open_page(frame), "chat": self._chat.read(frame)}
            except Exception:  # a reading is never worth stopping the support for
                seen = {}
        self._event("spell_dead", key=spell.slot, skill=spell.label, target=self._who(row), n=self._dead_n,
                    page=spell.page, since_ok_ms=None if self._ok_t is None else round(1000 * (now - self._ok_t)),
                    **seen)
        if hasattr(frame, "shape"):
            self._snap("dead_press", frame)
        else:
            self._snap_first(spell)
        lost = self._lost
        if lost is None:
            many = len(self._dead_streak) >= 2 and self._dead_n >= INPUT_LOST_N
            known = spell.slot in self._ok_slots and n_slot >= INPUT_LOST_N
            if many or known:
                lost = self._lost = {"t0": now, "wall": time.time(), "i": 0, "next": now, "step": None,
                                     "dead": set(self._dead_streak)}
                for slot in self._dead_paused:  # it was the input after all: no own wait for those
                    self._paused.pop(slot, None)
                self._dead_paused.clear()
                self._event("input_lost", step="detect", seconds=0.0, why="slots" if many else "was_ok")
                self._snap("input_lost")
                self.log(f"input_lost: {self._dead_n} presses in a row did nothing (no cursor / countdown / MP drop)"
                         f" on {sorted(self._dead_streak)} - recovering")
            elif spell.slot not in self._ok_slots:
                if not row["row"]:
                    self._no_effect_dead(spell, now)  # our own buff: no other member to go on with
                elif self._dead_member(row, spell, now):
                    self.ctx.goto_page(self.settings.return_page)
                    return None  # rc13.11.32: the next member of the round is pressed in this same tick
            # else: RECAST_MIN_SEC guards the same spell on the same member (no press loop on a key that shows nothing)
        else:
            lost["dead"].add(spell.slot)
            lost["next"] = self.clock() + LOST_RETRY_SEC  # rc13.11.6: at most one step per 5 s
            if lost["i"] >= len(LADDER) and lost["i"] % len(LADDER) == 0:  # a whole pass did not help: step f
                secs = round(self.clock() - lost["t0"], 1)
                self.ctx.state["support_input_lost"] = lost["wall"]
                self._event("input_lost", step="f", seconds=secs)
                self._snap("input_lost")
                self.log(f"input_lost for {secs:.0f} s - trying again every {LOST_RETRY_SEC:.0f} s")
        if lost is not None:
            lost["slot"] = spell.slot
            self._pressed.pop((row["name_key"], spell.slot), None)  # the retry after the next step: at once
        self.ctx.goto_page(self.settings.return_page)
        return False

    def _dead_member(self, row, spell, now):
        """rc13.11.32 (m7AJBUJV/143930: one dead press stopped the whole round 60 s, nobody buffed): that member is
        tried again after SupportSettings.buff_dead_retry_sec; the slot waits NO_EFFECT_RETRY_SEC only after
        NO_EFFECT_DEAD_N dead presses in a row on >= 2 members. True = member only."""
        nk = row["name_key"]
        seq = self._dead_seq.setdefault(spell.slot, [])
        seq.append(nk)
        if len(seq) >= NO_EFFECT_DEAD_N and len(set(seq)) >= 2:
            seq.clear()
            self._no_effect_dead(spell, now)
            return False
        retry = getattr(self.settings, "buff_dead_retry_sec", BUFF_DEAD_RETRY_SEC)
        self._dead_wait[(nk, spell.slot)] = now + retry
        self._pressed.pop((nk, spell.slot), None)  # the retry goes by buff_dead_retry_sec, not RECAST_MIN_SEC
        self._mb_count(row, spell, "dead", 1)
        self._event("spell_fail", key=spell.slot, reason="no_effect_member", dead=True, retry_s=retry,
                    member=self._who(row))
        return True

    def _no_effect_dead(self, spell, now):
        """rc13.11.6: a slot that never went out this run and shows nothing (a speed buff while a speed potion runs,
        a wrong key): that slot alone waits min(every, NO_EFFECT_RETRY_SEC), yellow line after NO_EFFECT_WARN."""
        retry = min(spell.repeat_sec or spell.duration or NO_EFFECT_RETRY_SEC, NO_EFFECT_RETRY_SEC)
        self._paused[spell.slot] = now + retry
        self._dead_paused.add(spell.slot)
        n = self._no_effect[spell.slot] = self._no_effect.get(spell.slot, 0) + 1
        self._last(spell, "no_effect")
        if n >= NO_EFFECT_WARN:
            self._warn_no_effect(spell, True)
        self._event("spell_fail", key=spell.slot, reason="no_effect", dead=True, retry_s=retry)

    def _alive(self, spell):
        """A press of ``spell`` reached the game (cursor / countdown / MP / HP): the input works."""
        self._dead_n = 0
        self._dead_streak.clear()
        self._dead_slot.clear()
        self._dead_seq.pop(spell.slot, None)
        self._ok_t = self.clock()
        self._ok_slots.add(spell.slot)
        if self.clock() - self._chat_learn_t >= CHAT_LEARN_SEC and self._rect is not None:
            self._chat_learn_t = self.clock()  # a key reached the game: the chat input is closed on this frame
            self._chat.learn(self._grab(self._rect))
        self.ctx.state["support_chat_stuck"] = self.ctx.state["support_chat_text"] = False
        lost, self._lost = self._lost, None
        if lost is None:
            return
        self.ctx.state["support_input_lost"] = None
        step = lost["step"] if spell.slot in lost["dead"] else "other_ok"  # rc13.11.6
        secs = round(self.clock() - lost["t0"], 1)
        self._event("input_recover", step=step, seconds=secs, key=spell.slot)
        self.log(f"input_recover: step {step} after {secs:.0f} s ({spell.label})")

    def _recover_step(self, rect):
        """One step of LADDER before the next retry press (module docstring)."""
        lost = self._lost
        step = LADDER[lost["i"] % len(LADDER)]
        lost["i"] += 1
        lost["step"] = step
        panel = self._name_point(rect, 0)  # our own row: a click there never walks
        data = {}
        if step == "a":
            window = getattr(self.ctx, "window", None)
            if window is not None:
                window.activate()
            self.input.click_at(*panel)
        elif step == "b":
            frame = self._grab(rect)
            page = self.ctx.state.get("hotbar_page")
            if page is None or hotbar.open_page(frame) != page:
                self.ctx.state["hotbar_page"] = None
            self.ctx.goto_page(self.settings.return_page)
        elif step == "c":
            data = self._close_chat(rect)
        elif step == "d":
            self.input.move(*panel)
            self.input.click_right()
        elif step == "e" and lost.get("slot"):
            self._flip ^= {lost["slot"]}
        self._event("input_step", step=step, **data)

    def _close_chat(self, rect):
        """rc13.11.6 step c: Enter only on an OPEN chat input (Enter on a closed one opens it), at most once per
        CHAT_EVERY_SEC, checked closed after (else a red line, no repeat). rc13.11.7: a line typed in it is never
        touched (no ctrl+a / backspace / Enter: a wrong key could send it) - red line + chat_has_text, the ladder goes
        on to d / e; Enter only when two reads CHAT_SETTLE apart both say open and empty. ESC is never sent."""
        now = self.clock()
        if now - self._chat_t < CHAT_EVERY_SEC:
            return {"chat": "wait"}
        state = self._chat.read(self._grab(rect))
        if state == "empty":
            self.ctx.sleep(CHAT_SETTLE)
            state = self._chat.read(self._grab(rect))  # the re-read decides: Enter only on a box still empty
            if state == "empty":
                state = "empty_twice"
        self.ctx.state["support_chat_text"] = state == "text"
        if state == "text":
            self._event("chat_has_text")
            self.log("chat input has typed text - the bot does not press Enter")
            return {"chat": "text"}
        if state != "empty_twice":
            return {"chat": state or "unsure"}  # closed / no learned line / changed between reads: no Enter
        self._chat_t = now
        self.input.press(CHAT_KEY)
        self.ctx.sleep(CHAT_SETTLE)
        after = self._chat.read(self._grab(rect))
        if after != "closed":
            self.ctx.state["support_chat_stuck"] = True
            self._event("chat_stuck", chat=after)
            self.log(f"chat input still {after} after Enter - no more Enter")
        return {"chat": "empty", "after": after}

    def _snap(self, why, frame=None):
        """A picture for the record, outside the frame cap / interval (MAX_SNAPS a hunt); recording off =
        records/support_snaps/. rc13.11.32: ``frame`` = that picture (the screen right after a dead key press)."""
        if self._snap_n >= MAX_SNAPS or (self._rect is None and frame is None):
            return
        frame = self._grab(self._rect) if frame is None else frame
        if not hasattr(frame, "shape"):
            return
        self._snap_n += 1
        rec = getattr(self.ctx, "recorder", None)
        try:
            if rec is not None:
                name = rec.snap(frame, why)
            else:
                from ..runtime.recorder import records_root
                folder = os.path.join(records_root(), SNAP_DIR)
                os.makedirs(folder, exist_ok=True)
                name = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}_{self._snap_n:03d}_{why}.jpg")
                cv2.imwrite(name, frame)
        except Exception as exc:  # a picture is never worth stopping the support for
            self.log(f"support snap error: {exc}")

    def _snap_first(self, spell):
        if spell.slot not in self._snapped:
            self._snapped.add(spell.slot)
            self._snap("spell_fail")

    def _needs_target(self, rect, row, spell, now):
        """rc13.11.4: a "self (key only)" press brought up the target cursor: cancel it over the party panel, never
        settled as mana, the row waits its own time (no press loop), yellow line on the tab."""
        self.input.move(*self._name_point(rect, 0))
        self.input.click_right()
        mana.forget(self.ctx, spell.slot)
        self.timers[(row["name_key"], spell.slot)] = now
        self._event("spell_fail", key=spell.slot, reason="needs_target", skill=spell.label)
        self._event("support_cast", ok=False, **getattr(self, "_cast_ctx", {}))
        self._last(spell, "needs_target")
        text = f"{spell.label} ({spell.slot})"
        if text not in self.ctx.state.setdefault("support_needs_target", []):
            self.ctx.state["support_needs_target"].append(text)
        self.log(f"{spell.label}: the key asked for a target - set its type to self (click my name) or both")
        self.ctx.goto_page(self.settings.return_page)
        return True

    def _evidence(self, rect, spell, r, ref=None):
        """rc13.5: "icon" (the row's picture on our buff column, row 1 only) / "countdown" (the hotbar slot darker than
        its ready crop ``ref``) within EVIDENCE_SEC, or None (rc13.11.3: then the MP drop decides, mana.settle)."""
        icon = self.icon(spell.icon)
        if icon is None and ref is None:
            return None
        start = self.clock()
        while self.ctx.running:
            frame = self._grab(rect)
            if r == 0 and icon is not None and buff_column.has(frame, icon):
                return "icon"
            if ref is not None and hotbar.slot_ready(frame, spell.key, ref) is False:
                return "countdown"
            if self.clock() - start >= EVIDENCE_SEC:
                return None
            self.ctx.sleep(EVIDENCE_POLL)
        return None

    def _booked(self, rect, row, spell, now, proof):
        """Start the buff's timer at the key press (``now``) whatever the proof says."""
        r, name_key = row["row"], row["name_key"]
        fixed, t_press = self._fixed(spell, name_key), now
        prev = self.timers.get((name_key, spell.slot))
        if fixed and prev is not None and 0 <= now - (prev + fixed) < fixed:
            now = prev + fixed  # rc13.5: booked at the time it was due - a late tick never adds up
        self.timers[(name_key, spell.slot)] = now
        self._round_pressed(spell, name_key, t_press)
        due_t = self._due_t.pop((name_key, spell.slot), None)
        waited = 0.0 if due_t is None else max(0.0, self.clock() - due_t)
        self._heal_run = 0
        self._alive(spell)
        self._dead_wait.pop((name_key, spell.slot), None)
        self._mb_count(row, spell, "done", 1)
        if proof:
            self._tries.pop((name_key, spell.slot), None)
        self._event("support_cast", ok=bool(proof), **getattr(self, "_cast_ctx", {}))
        self._expired.discard((name_key, spell.slot))
        if proof:
            self._spell_fails[spell.slot] = 0
            self._worked(spell)
        else:
            # rc13.11.1: an unconfirmed press may still fail in mana.settle() -> retried (a proven one went out: an MP
            # read that missed the drop is no fail). rc13.11.2: kept per member, so every member's failed press is
            # retried, not only the last one
            self._booking[(name_key, spell.slot)] = (spell.slot, spell, self.clock())
        if r == 0:
            self._self_cast[spell.slot] = now
            self._gone[spell.slot] = 0
            self._seen[spell.slot] = proof == "icon"
        if proof:
            self._event("buff", spell=spell.label, who=r, countdown=proof == "countdown", proof=proof)
        else:
            self._event("buff_unconfirmed", spell=spell.label, who=r)
        every = self._fixed(spell, name_key) or self.duration(spell) - self.settings.refresh_sec
        self._event("buff_cast", who=r, skill=spell.label, key=spell.key, page=spell.page, every_s=round(every, 1),
                    next_in_s=round(every, 1), proof=proof, due_wait_s=round(waited, 1))
        self.log(f"buff {spell.label} on row {r + 1} ({proof or 'unconfirmed'}), next in {every:.0f}s")
        return True

    def _mb_count(self, row, spell, field, n):
        """rc13.11.32: summary member_buffs {member: {skill: {due_s, done, dead, wait_heal_s}}} - own-list skills only."""
        m = self.member(row["name_key"])
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None and m is not None and m.entry(spell):
            rec.count(f"mb|{self.settings.member_label(m)}|{spell.label}|{field}", n)

    def _member_buffs(self, rows, todo, now):
        """rc13.11.32: state["support_member_buffs"] = [(skill, member, state, value)] for every skill of a member's
        own list: done (value = wall clock of the next one) / wait_heal (s waited) / dead (s to the retry) / due /
        far (grey) / paused / absent. The Support tab's status lines."""
        dt = 0.0 if self._last_tick is None else min(2.0, max(0.0, now - self._last_tick))
        healing = bool(todo) and todo[0][2] == "heal"
        seen, out = {}, []
        for r in rows:
            m = self.member(r["name_key"]) if r["row"] else None
            if m is not None and m.buffs:
                seen[id(m)] = r
        for m in self.settings.members:
            if m.sig == "self" or not m.buffs:
                continue
            who, r = self.settings.member_label(m), seen.get(id(m))
            for ref, _every, _hp in m.buffs:
                spell = next((s for s in self.table() if ref in s.refs() and s.key), None)
                if spell is None:
                    continue
                if r is None:
                    out.append((spell.label, who, "absent", None))
                    continue
                nk, key = r["name_key"], (r["name_key"], spell.slot)
                rd = self._rounds.get(spell.slot) or {}
                t = (rd.get("done") or {}).get(nk, self.timers.get(key))
                every = self.every(spell, nk) or self.duration(spell)
                if t is not None and now < t + every:
                    out.append((spell.label, who, "done", time.strftime("%H:%M", time.localtime(time.time() + t + every - now))))
                    continue
                self._mb_count(r, spell, "due_s", dt)
                if self._dead_wait.get(key, 0) > now:
                    out.append((spell.label, who, "dead", round(self._dead_wait[key] - now)))
                elif r["grey"]:
                    out.append((spell.label, who, "far", None))
                elif self._paused.get(spell.slot, 0) > now:
                    out.append((spell.label, who, "paused", round(self._paused[spell.slot] - now)))
                elif healing:
                    self._mb_count(r, spell, "wait_heal_s", dt)
                    out.append((spell.label, who, "wait_heal", round(now - self._due_t.get(key, now))))
                else:
                    out.append((spell.label, who, "due", round(now - self._due_t.get(key, now))))
        self.ctx.state["support_member_buffs"] = out

    def _under_time(self, rows, now):
        """rc13.11.8: hp_under_limit_s per row; the first read under the limit (heal latency)."""
        dt = 0.0 if self._last_tick is None else min(2.0, max(0.0, now - self._last_tick))
        rec = getattr(self.ctx, "recorder", None)
        for row in self._under:
            self._under_t.setdefault(row, [now, False])
            if rec is not None:
                rec.count(f"hp_under_limit_s_row{row + 1}", dt)
        for row in [k for k in self._under_t if k not in self._under]:
            self._under_t.pop(row)

    def idle_sleep(self):
        """rc13.11.8: the session's sleep after a tick without a press."""
        return URGENT_SLEEP if self._under else IDLE_SLEEP

    def tick(self, rect):
        """One support action. True when a spell went out (or was tried)."""
        self._rect = rect
        lost = self._lost
        if lost is not None and self.clock() >= lost["next"]:
            self._recover_step(rect)  # rc13.11.5: one recovery step, then one retry press
            lost = None
        frame = self._grab(rect)
        raw = party_bars.read_panel(frame)
        if getattr(frame, "shape", None) is not None:  # rc13.11.21: the last row that fits holds a member = more below
            hidden = party_bars.rows_hidden(raw, frame.shape[0], frame.shape[1] / party_bars.BASE_W)
            st = self.ctx.state
            if hidden != bool(st.get("party_rows_hidden")):
                f = frame.shape[1] / party_bars.BASE_W
                st["party_rows_hidden"] = party_bars.max_rows(frame.shape[0], f) if hidden else 0
                if hidden:
                    self._event("party_rows_hidden", rows=st["party_rows_hidden"])
        rows = self.identify(raw)
        if not rows:
            # rc13.10 (user 03/12: the wizard's own skills never went out): no party panel read = our own buffs
            # still run on their schedule (a "self" row: key only, no heal - a heal needs the name click)
            rows = [{"row": 0, "hp": 100, "grey": False, "name_key": "self", "sig": "self", "mp": None}]
            for s in self._spells("buff"):
                if s.key and s.target == "party" and s.slot not in self._skip_said:
                    self._skip_said.add(s.slot)
                    self._event("skill_skip", key=s.key, spell=s.label, reason="no_target")
        now = self.clock()
        self._mana_failed(now)
        self._watch(rows, now)
        self._under = {}
        todo = self.plan(frame, rows, now)
        self._member_buffs(rows, todo, now)
        self._member_table(rows, now)
        self._under_time(rows, now)
        self._heal_watch(rows, now)
        if lost is not None:  # rc13.11.6: between steps only a slot that did not die yet (its ok = other_ok)
            todo = [t for t in todo if t[1].slot not in lost["dead"]]
        done = next((i for i, (row, spell, _k) in enumerate(todo)
                     if self.cast(rect, row, spell, now=now) is not None), None)  # None = no MP: the next one
        if done is not None:
            self._skip_rest(todo, done, now)
            self._buff_last = todo[done][2] == "buff"
            if self._buff_last:
                self._buff_t = now
                if any(k == "heal" for _r, _s, k in todo[done:]):  # it went before a heal
                    self._event("buff_interleave", key=todo[done][1].key, member=self._who(todo[done][0]))
        elif self._last_cast > -1e9 and self.clock() - self._last_cast >= RETURN_IDLE_SEC:
            self._last_cast = -1e9  # rc13.11.8: back to return_page once nothing was pressed for a while
            self.ctx.goto_page(self.settings.return_page)
        dt = 0.0 if self._last_tick is None else min(2.0, now - self._last_tick)
        self._last_tick = now
        if any(k == "heal" for _r, _s, k in todo) and (done is None or todo[done][2] != "heal"):
            rec = getattr(self.ctx, "recorder", None)
            if rec is not None:
                rec.count("support_due_not_cast_s", dt)  # rc13.11.1: a heal due, none pressed
        return done is not None
