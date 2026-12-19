"""Keep the character alive: heal skill, potion, death detection."""
import math
import time

from ..control.arbiter import urgent
from ..runtime.stats import bump
from ..skills.policy import HEAL_SKILL_ID
from ..vision import hotbar, scene, zone_label
from ..vision.map_name import MapNameReader
from . import mana
from ..winapi.hotkeys import poll_escape
from .base import Feature

SKILL_COOLDOWN = 3.0
POTION_COOLDOWN = 1.5
# Give a heal skill time to land before also drinking a potion.
SKILL_SETTLE = 0.8
# Consecutive 0% bar reads before the character counts as dead.
DEATH_CONFIRMATIONS = 3
# Exact "HP:0/x" HUD text is trusted sooner (PLAN 0.3).
HUD_DEATH_CONFIRMATIONS = 2
# Consecutive reads under return_pct before using the return scroll (PLAN 1.3).
RETURN_CONFIRMATIONS = 2
# rc13.11.17 (mG1RN30H 17:25: 36 % with a threshold of 40, the heals lifted HP over it, the scroll came 9 s later;
# 23:22: F1+F8 pressed at 9 % one second after a heal spell, the character stayed in the field and the bot stopped):
# - the scroll goes before any heal; HP falling / a monster next to us = at the first low read (read twice in that
#   beat), else RETURN_CONFIRMATIONS low reads within LOW_KEEP_SEC (a read above in between does not reset);
# - two falls >= TOWN_DROP_PCT together in DANGER_WINDOW that would pass the threshold if they go on = now;
# - the press is checked (_arrived): TOWN_TRIES presses, else town_failed - the hunt goes on healing, and the scroll
#   is tried again after TOWN_AGAIN_SEC.
LOW_KEEP_SEC = 5.0
TOWN_DROP_PCT = 10
TOWN_WAITS = (2.0, 2.0, 3.0)  # s to wait for the town after each press
TOWN_POLL = 0.25
TOWN_AGAIN_SEC = 20.0
# PLAN 0.3: the death window covers the HUD, so HP numbers vanish while HP was already low - but so do a
# loading / teleport screen and any dialog drawn over the HUD (user 26/11). Missing numbers are therefore never
# called a death: the hunt stops safely as "HUD lost" instead, and only "HP:0" is death. Loading screens are
# ruled out first: the 83 night frames of 20261126_101941_hunt have a mean brightness of 54-62, a loading
# screen is nearly black, so under LOADING_DARK the timer just starts over.
LOW_FOR_DEATH_PCT = 50
HUD_GONE_DEAD_SEC = 2.0
LOADING_DARK = 30
DEATH_SNAPSHOTS = 3
# PLAN 0.40 (20261126_101941_hunt: HP 90 -> 46 % in 2 s at the end, MP down to 2 % so no heal spell was left):
# a burst of damage or a crowd next to the character is an emergency - heal / drink at once whatever
# threshold_pct says, step back out of the crowd, and use the return scroll while HP is still high when nothing
# can heal any more. Measured: >= 3 boxes within MELEE_DIST happened in 0 of the 412 frames of that hunt and in
# 24 of the 736 frames of 20261126_090350_hunt (the good run at 오크의 땅), so the crowd rule is rare but not free:
# user 26/11, it must not cost that run its 5.25 kills/min -> the crowd rule only runs on an `mp_hungry` ground
# (fallen_blessed), everywhere else only the HP burst counts.
DANGER_DROP_PCT = 20
DANGER_WINDOW = 2.0
DANGER_MOBS = 3  # PLAN 0.50: no longer danger - only combat._spell_why's "crowd" (spells allowed)
DANGER_HOLD = 3.0  # the emergency stays on this long after the last burst
DANGER_HEAL_PCT = 90  # healing at (nearly) full HP only burns the MP this ground is short of
DANGER_RETURN_PCT = 80  # danger + nothing left to heal with = return scroll now ...
# rc13.11.18 (mG1RN30H 00:04 / 00:07: MP out, no potion, to town at 68 % / 62 % with "town under 40 %"): ... but never more
# than this over the user's own return_pct (the 2 s forecast too), and only with HealthSettings.return_early
EARLY_OVER_PCT = 20
NO_HEAL_SEC = 10.0  # nothing left to heal with this long = state["no_heal"] (orange line)
# rc13.11.9 B5 (mG1RN30H/20261206_155800: HP 90 -> 56 % over 20 s, then -25 % in one read -> town): HP under LOW_HURT_PCT
# while it falls drinks an enabled HP potion whatever its own % (cooldown kept); danger writes the HP of the last
# TRACE_SEC (event danger_trace) to see what hit us
LOW_HURT_PCT = 50
TRACE_SEC = 30.0
# rc13.9 (201446: MP 6/139 the whole hunt): MP under MP_OUT_PCT for MP_OUT_SEC = red UI line "Hết MP", event mp_low
MP_OUT_PCT = 10
MP_OUT_SEC = 30.0
# PLAN 1.4b (20261127_003555_hunt: F1+F6 held 2 mana potions, both gone at 137 s, then pressed every 1.5 s for
# 12 minutes): an extra potion whose hotbar slot reads empty on EMPTY_READS pictures EMPTY_READ_SEC apart is
# marked out and never pressed again until the slot shows an item (looked at every RECHECK_SEC) or the next start.
EMPTY_READS = 2
EMPTY_READ_SEC = 1.0
RECHECK_SEC = 180.0


class HealthFeature(Feature):
    key = "health"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.last_hp = 100
        self.last_mp = None
        self._last_skill = 0.0
        self._last_potion = 0.0
        self._extra_used = {}
        self._empty = {}  # PLAN 1.4b: potion slot index -> when it was last seen empty
        self._empty_reads = {}  # slot index -> (consecutive empty reads, time of the last read)
        self._zero_reads = 0
        self.dead = False
        self._low_t = []  # times of the reads under return_pct in the last LOW_KEEP_SEC
        self._town_next = 0.0
        self._no_heal_t = None
        # True once the return scroll was used: the session stops (PLAN 1.3).
        self.returned = False
        # True when this tick pressed a heal/potion (combat re-arms afterwards).
        self.just_acted = False
        # PLAN 0.40: emergency (damage burst / crowd); combat leaves the fight while it is on.
        self.danger = False
        # PLAN 0.3: True when the HUD HP numbers vanished for good - a safe stop, not a death.
        self.hud_lost = False
        self._danger_until = 0.0
        self._hp_log = []
        self._mp_low_t = None
        self._hud_t = 0.0  # PLAN 0.3: when the HUD HP numbers were last read, and whether HP was low then
        self._hud_low = False

    @property
    def settings(self):
        return self.account.health

    @property
    def active(self):
        return self.settings.use_skill or self.settings.use_potion

    def read(self, rect):
        self.last_hp = self.ctx.read_hp(rect)
        self.ctx.state["hp"] = self.last_hp
        self.last_mp = self.ctx.read_mp(rect)
        return self.last_hp

    def tick(self, rect):
        """Read HP/MP and recover if needed. Returns the current HP percentage."""
        hp = self.read(rect)
        self.just_acted = False
        self._mp_watch(self.last_mp)
        if hp == 0 and self.ctx.state.get("hp_source") == "hud":
            return hp  # PLAN 0.3: the HUD says exactly 0 - dead, never press anything (check_death stops)
        danger = self._danger_now(hp)
        self._no_heal_watch()
        why = self._should_return(hp, rect)
        if why:  # rc13.11.17: the scroll first, then the heals
            self._go_town(hp, why, rect=rect)
            if self.returned or not self.ctx.running:
                return hp
        elif hp and self._low_t and hp < self.settings.return_pct:
            return hp  # the next beat confirms: a heal spell now would hold the scroll up (mG1RN30H 23:22)
        if danger:
            self._emergency(rect, hp)
        elif self.active and hp < self.settings.threshold_pct:
            self._recover(hp)
        if not self.just_acted:
            self._extra_potions(hp, rect)
        return hp

    def hp_falling(self):
        """PLAN 0.43: HP lower now than at some point in the last DANGER_WINDOW s = something is hitting us."""
        return bool(self._hp_log) and self._hp_log[-1][1] < max(e[1] for e in self._hp_log)

    def _mp_watch(self, mp, now=None):
        """rc13.9: MP < MP_OUT_PCT for MP_OUT_SEC -> state["mp_out"] (red UI line), event mp_low once a run."""
        now = time.time() if now is None else now
        if mp is None or mp >= MP_OUT_PCT:
            self._mp_low_t, self.ctx.state["mp_out"], self._mp_low_seen = None, False, None
            return
        rec = getattr(self.ctx, "recorder", None)
        last = getattr(self, "_mp_low_seen", None)
        if rec is not None and last is not None and 0 < now - last < 5:
            rec.count("mp_low_s", now - last)  # rc13.10: summary mp_low_s = seconds under MP_OUT_PCT
        self._mp_low_seen = now
        if self._mp_low_t is None:
            self._mp_low_t = now
        elif now - self._mp_low_t >= MP_OUT_SEC and not self.ctx.state.get("mp_out"):
            self.ctx.state["mp_out"] = True
            self.log(f"WARNING: MP {mp}% for {now - self._mp_low_t:.0f} s - turn the mana potion on")
            rec = getattr(self.ctx, "recorder", None)
            if rec is not None:
                rec.count("mp_low")
                rec.event("mp_low", mp=mp, seconds=round(now - self._mp_low_t))

    def hp_drop(self):
        """rc13.9: HP % lost within the last DANGER_WINDOW s (combat.switch_rule "hit")."""
        return max(e[1] for e in self._hp_log) - self._hp_log[-1][1] if self._hp_log else 0

    def _danger_now(self, hp):
        """PLAN 0.40: HP falling fast or a crowd next to the character (sticky for DANGER_HOLD s)."""
        now = time.time()
        if hp:
            self._hp_log = [e for e in self._hp_log if now - e[0] <= DANGER_WINDOW] + [(now, hp)]
            near = [round(math.hypot(p[0] - c[0], p[1] - c[1])) for c in [self.ctx.state.get("char")] if c
                    for p in self.ctx.state.get("mobs_seen") or ()]
            self._trace = [e for e in getattr(self, "_trace", []) if now - e[0] <= TRACE_SEC] + [
                (now, hp, min(near, default=None), len(near))]
            drop = max(e[1] for e in self._hp_log) - hp
            mobs = len(self.ctx.state.get("mobs_near") or ())
            # PLAN 0.50 (m6TSP63T/r195240: danger at HP 100, drop 0, 3 mobs -> 11 retreats, 0 fights): a crowd
            # is NOT danger (group hunt: the knight brings it to the archer on purpose); only an HP burst is.
            if drop >= DANGER_DROP_PCT:
                if now >= self._danger_until:
                    self.log(f"danger: {hp}% hp (-{drop}% in {DANGER_WINDOW:.0f}s), {mobs} monsters next to us")
                    # PLAN 0.47: one event per episode (191624 wrote 11 "danger" fight endings for one burst)
                    rec = getattr(self.ctx, "recorder", None)
                    if rec is not None:
                        rec.event("danger", hp=hp, drop=drop, mobs=mobs)
                        # rc13.11.9 B5: [s before, hp %, nearest box px, boxes] every read of the last TRACE_SEC
                        rec.event("danger_trace", heal_left=not self._no_heal_left(),
                                  trace=[[round(t - now, 1), h, d, n] for t, h, d, n in self._trace])
                self._danger_until = now + DANGER_HOLD
        self.danger = now < self._danger_until
        # PLAN 0.47: the detector runs its near crop at once while we are being hit
        self.ctx.state["hp_falling"] = self.danger or self.hp_falling()
        return self.danger

    def _emergency(self, rect, hp):
        """Heal / drink at once and keep fighting (PLAN 0.50: no class steps back any more); to town while HP is
        high if nothing can heal."""
        if hp and hp < DANGER_HEAL_PCT:
            self._recover(hp)
            s = self.settings
            if (s.return_town and s.return_early and hp < min(DANGER_RETURN_PCT, s.return_pct + EARLY_OVER_PCT)
                    and self._no_heal_left() and time.time() >= self._town_next):
                self._go_town(hp, "emergency_no_heal", rect=rect)

    def _no_heal_left(self):
        """No heal spell castable (MP) and no HP potion configured (one whose slot reads empty is none)."""
        s = self.settings
        if s.use_skill and self.ctx.can_cast(HEAL_SKILL_ID) and mana.can_pay(self.ctx, s.skill_page, s.skill_key):
            return False
        if s.use_potion:
            return False
        return not any(p.enabled and p.stat == "hp" and i not in self._empty for i, p in enumerate(s.potions))

    def _no_heal_watch(self):
        """rc13.11.18: NO_HEAL_SEC without any way to heal -> state["no_heal"], before it comes to the return scroll."""
        now = time.time()
        if not self._no_heal_left():
            self._no_heal_t, self.ctx.state["no_heal"] = None, False
        elif self._no_heal_t is None:
            self._no_heal_t = now
        elif now - self._no_heal_t > NO_HEAL_SEC and not self.ctx.state.get("no_heal"):
            self.ctx.state["no_heal"] = True
            self.log("WARNING: nothing left to heal with (MP out, no HP potion on)")

    def _extra_potions(self, hp, rect=None):
        """PLAN 1.4: drink the first due extra potion (slot order = priority), one per tick."""
        now = time.time()
        for i, potion in enumerate(self.settings.potions):
            if not potion.enabled:
                continue
            if i in self._empty:
                if now - self._empty[i] < RECHECK_SEC:
                    continue
                self._empty[i] = now
                if self._slot_empty(rect, potion) is not False:
                    continue  # still empty, or its page is not open: look again later
                del self._empty[i]
                self._show_empty()
                self.log(f"potion {potion.page}+{potion.key} is back")
            value = hp if potion.stat == "hp" else self.last_mp
            # rc13.11.9 B5: under LOW_HURT_PCT and falling, an HP potion is due whatever its own %
            pct = max(potion.pct, LOW_HURT_PCT) if potion.stat == "hp" and self.hp_falling() else potion.pct
            # hp 0 is death (check_death), mp None = unreadable
            if value is None or (potion.stat == "hp" and not value) or value >= pct:
                continue
            if self._out_of_potions(i, potion, rect, now):
                continue
            if now - self._extra_used.get(i, 0.0) < potion.cooldown:
                continue
            self.log(f"{value}% {potion.stat} -> potion {potion.page}+{potion.key}")
            self.ctx.press_slot(potion.page, potion.key)
            bump(self.ctx, f"potion_{potion.stat}")
            self._extra_used[i] = now
            self.just_acted = True
            return

    def _slot_empty(self, rect, potion):
        """PLAN 1.4b: True / False from the hotbar picture, None when the slot's page is not the open one."""
        if rect is None:
            return None
        try:
            frame = self.ctx.grabber.grab_bgr(rect)
        except Exception:
            return None
        if frame is None or hotbar.open_page(frame) != potion.page:
            return None
        return hotbar.slot_empty(frame, potion.key)

    def _out_of_potions(self, i, potion, rect, now):
        """Read a due potion's slot (at most every EMPTY_READ_SEC); EMPTY_READS empty pictures = mark it out."""
        n, last = self._empty_reads.get(i, (0, -EMPTY_READ_SEC))
        if now - last < EMPTY_READ_SEC:
            return False
        empty = self._slot_empty(rect, potion)
        if empty is None:
            return False
        n = n + 1 if empty else 0
        self._empty_reads[i] = (n, now)
        if n < EMPTY_READS:
            return False
        self._empty[i], self._empty_reads[i] = now, (0, now)
        slot = f"{potion.page}+{potion.key}"
        self.log(f"WARNING: no potion left in {slot} - not pressed again until the slot shows one "
                 f"(checked every {RECHECK_SEC / 60:.0f} min) or the next start")
        self._show_empty()
        bump(self.ctx, "potion_empty")
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("potion_empty")
            rec.event("potion_empty", slot=slot, stat=potion.stat)
        return True

    def _show_empty(self):
        """ctx.state["potion_empty"]: the slots the UI warns about."""
        self.ctx.state["potion_empty"] = [f"{p.page}+{p.key}" for i, p in enumerate(self.settings.potions)
                                          if i in self._empty]

    def _recover(self, hp):
        now = time.time()
        can_heal = self.ctx.can_cast(HEAL_SKILL_ID)
        if (self.settings.use_skill and now - self._last_skill > SKILL_COOLDOWN and can_heal
                and mana.ok(self.ctx, self.settings.skill_page, self.settings.skill_key)):  # rc13.10
            self.log(f"{hp}% hp -> heal skill {self.settings.skill_page}+{self.settings.skill_key}")
            self.ctx.press_slot(self.settings.skill_page, self.settings.skill_key, double=True)
            self.cancel_aim("heal skill")  # PLAN 1.10
            bump(self.ctx, "heal_skill")
            self._last_skill = now
            self.just_acted = True
        elif (
            self.settings.use_potion
            and now - self._last_potion > POTION_COOLDOWN
            and now - self._last_skill > SKILL_SETTLE
        ):
            mp = self.ctx.state.get("mp")
            extra = f" mp {mp}%" if mp is not None else ""
            self.log(f"{hp}% hp{extra} -> potion {self.settings.potion_page}+{self.settings.potion_key}")
            self.ctx.press_slot(self.settings.potion_page, self.settings.potion_key)
            bump(self.ctx, "potion_hp")
            self._last_potion = now
            self.just_acted = True

    def check_death(self, rect):
        """rc13.11.49: heals / potions / the return scroll go first in the shared mouse / keyboard queue (urgent)."""
        with urgent(self.ctx):
            return self._check_death(rect)

    def _check_death(self, rect):
        """Tick health and report whether the session must stop (dead or sent to town).

        A bar zero is only trusted when HP monitoring is on, otherwise a missing
        template would read as a permanent zero. The HUD text "HP:0/x" is
        exact, so it counts even with healing off and needs fewer reads.
        The return scroll comes before the heals (tick, rc13.11.17).
        """
        mana.settle(self.ctx)  # rc13.10: did the spells of the last beat cost MP (learn) or not (no mana)?
        if self.returned:
            return True
        why = self._hud_gone(rect)  # PLAN 0.3: checked before the tick, so this beat presses nothing
        if why:
            self._stop_hud_lost(why, rect)
            return True
        hp = self.tick(rect)
        if self.returned:
            return True
        from_hud = self.ctx.state.get("hp_source") == "hud"
        if hp == 0 and (self.active or from_hud):
            self._zero_reads += 1
            needed = HUD_DEATH_CONFIRMATIONS if from_hud else DEATH_CONFIRMATIONS
            if self._zero_reads >= needed:
                self._die("hud HP:0" if from_hud else "bar 0%", rect)
                return True
            return False
        self._zero_reads = 0
        return False

    def _should_return(self, hp, rect=None):
        """Why to go to town now ("under_limit" / "predicted"), None = stay."""
        s = self.settings
        now = time.time()
        self._low_t = [t for t in self._low_t if 0 <= now - t <= LOW_KEEP_SEC]
        if not s.return_town or not hp or self.returned or now < self._town_next:
            return None
        if hp < s.return_pct:
            self._low_t.append(now)
            if len(self._low_t) >= RETURN_CONFIRMATIONS:
                return "under_limit"
            hurt = self.danger or self.hp_falling() or bool(self.ctx.state.get("mobs_near"))
            return "under_limit" if hurt and 0 < self.ctx.read_hp(rect) < s.return_pct else None
        if not s.return_early or hp >= s.return_pct + EARLY_OVER_PCT:
            return None
        reads = [h for _t, h in self._hp_log]
        falls = sum(b < a for a, b in zip(reads, reads[1:]))
        drop = self.hp_drop()
        return "predicted" if falls >= 2 and drop >= TOWN_DROP_PCT and hp - drop < s.return_pct else None

    def _go_town(self, hp, why, rect=None):
        """Press the return scroll until the screen says we left (TOWN_WAITS); ``returned`` = the session stops."""
        s = self.settings
        slot = f"{s.return_page}+{s.return_key}"
        self.input.release_left()  # no drag / attack click over the scroll
        town = {"reason": why, "hp": hp, "mp": self.last_mp, "limit": s.return_pct}
        self.ctx.state["town_reason"] = town
        self.log(f"town: {why}, {hp}% hp, {self.last_mp}% mp, limit {s.return_pct}% -> return scroll {slot}")
        before = self._town_look(rect)
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            rec.town = town  # summary town_reason
        if rec is not None and before is not None:
            rec.snap(before["frame"], "town")  # what it looked like, outside the frame cap
        for n, wait in enumerate(TOWN_WAITS, start=1):
            if n > 1:
                self.ctx.state["hotbar_page"] = None  # the game may be on another page than we think
            self.ctx.press_slot(s.return_page, s.return_key)
            self._town_note("town_press_n", "town_press", n=n, **town)
            if before is None or self._town_wait(rect, before, wait):
                # no picture to check with = the old rule: one press, stop
                self.returned = True
                self.ctx.state["town_failed"] = None
                bump(self.ctx, "town")
                self._town_note("town_ok", "town_ok", n=n, checked=before is not None)
                self.log(f"return scroll {slot} worked (press {n}), stopping")
                return
            if not self.ctx.running:
                return
            if self.read(rect) == 0:
                break  # dead: check_death decides
        self._town_next, self._low_t = time.time() + TOWN_AGAIN_SEC, []
        self.ctx.state["town_failed"] = slot
        self._town_note("town_fail", "town_failed", slot=slot, hp=self.last_hp)
        self.log(f"WARNING: town_failed - return scroll {slot} did nothing after {n} presses, healing on "
                 f"(tried again in {TOWN_AGAIN_SEC:.0f} s)")

    def _town_note(self, count, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            rec.count(count)
            rec.event(kind, **data)

    def _town_look(self, rect):
        """{frame, safety, map} of the screen now, None when there is no picture."""
        try:
            frame = self.ctx.grabber.grab_bgr(rect)
            if frame is None:
                return None
            self._map_reader = getattr(self, "_map_reader", None) or MapNameReader()
            return {"frame": frame, "safety": zone_label.is_safety(frame), "map": self._map_reader.read(frame)[0]}
        except Exception:
            return None

    def _arrived(self, before, now):
        if float(now["frame"][::4, ::4].mean()) < LOADING_DARK <= float(before["frame"][::4, ::4].mean()):
            return True  # the loading screen
        if now["safety"] and not before["safety"]:
            return True
        if now["map"] and before["map"] and now["map"] != before["map"]:
            return True
        return scene.changed(before["frame"], now["frame"])

    def _town_wait(self, rect, before, sec):
        """The town within ``sec``, seen on 2 pictures in a row."""
        end, hits = time.time() + sec, 0
        while self.ctx.running and time.time() < end:
            self.ctx.sleep(TOWN_POLL)
            poll_escape(self.ctx)
            hp = self.read(rect)
            if hp == 0:
                return False
            self._extra_potions(hp, rect)  # potions do not hold up the scroll (a spell may), so drink meanwhile
            now = self._town_look(rect)
            hits = hits + 1 if now is not None and self._arrived(before, now) else 0
            if hits >= 2:
                return True
        return False

    def _check_scroll(self):
        """At Start: an empty return scroll slot = state["town_slot_empty"] (orange line on the Heal tab)."""
        s = self.settings
        self.ctx.state["town_slot_empty"] = None
        if not s.return_town:
            return
        try:
            self.ctx.goto_page(s.return_page)
            self.ctx.sleep(0.2)
            frame = self.ctx.grabber.grab_bgr(self.ctx.rect())
            empty = hotbar.open_page(frame) == s.return_page and hotbar.slot_empty(frame, s.return_key)
            self.ctx.goto_page(self.account.home_page or "F1")
        except Exception as exc:
            self.log(f"return scroll slot not checked: {exc}")
            return
        if empty:
            self.ctx.state["town_slot_empty"] = f"{s.return_page}+{s.return_key}"
            self.log(f"WARNING: return scroll slot {s.return_page}+{s.return_key} is empty")

    def _hud_gone(self, rect):
        """PLAN 0.3 (user 26/11): the reason for a safe stop when the HUD HP numbers are gone, else None.

        Low HP and then no numbers is NOT read as a death: a loading / teleport screen or a dialog over the
        HUD looks exactly the same. Only "HP:0" (check_death) and the resurrection window are deaths."""
        now = time.time()
        if self.ctx.state.get("hp_abs") is not None:
            self._hud_t, self._hud_low = now, self.last_hp is not None and self.last_hp <= LOW_FOR_DEATH_PCT
            return None
        if not self._hud_low or now - self._hud_t < HUD_GONE_DEAD_SEC:
            return None
        loading = self._loading_screen(rect)
        if loading:
            self._hud_t = now  # start the 2 s over once the ground is back on screen
            self.log(f"HUD HP gone but {loading} - waiting, not a death")
            return None
        return f"HUD HP gone for {HUD_GONE_DEAD_SEC:.0f} s after {self.last_hp}% hp"

    def _loading_screen(self, rect):
        """Why the HUD may be missing without anything being wrong (dark screen / another map), else ""."""
        from .. import monsters

        try:
            frame = self.ctx.grabber.grab_bgr(rect)
            if frame is None:
                return "there is no frame"
            if float(frame[::4, ::4].mean()) < LOADING_DARK:
                return "the whole screen is dark (loading / teleport)"
            zone = self.account.record.real_map
            cat = monsters.for_real_map(zone)
            seen = MapNameReader().read(frame)[0]
            if seen and cat is not None and not monsters.fits_map_name(cat, seen):
                return f"the map on screen is {seen}, not {zone} (teleported)"
        except Exception as exc:
            return f"the screen could not be checked ({exc})"
        return ""

    def _stop_hud_lost(self, why, rect):
        """Safe stop: release everything, keep pictures, but do not count a death (PLAN 0.3, user 26/11)."""
        self.hud_lost = True
        self.input.release_all()
        self.log(f"WARNING: {why} -> safe stop (HUD lost; not counted as a death)")
        self._snapshot_death(rect, "hud_lost")

    def _die(self, why, rect):
        """Stop the hunt: no more clicks or keys, a WARNING in the log, the death screen kept (PLAN 0.3)."""
        self.dead = True
        bump(self.ctx, "death")
        self.input.release_all()
        self.log(f"WARNING: character is dead ({why}), stopping - no more clicks or keys")
        self._snapshot_death(rect)

    def _snapshot_death(self, rect, kind="death"):
        """Keep DEATH_SNAPSHOTS raw screens (records/deaths/<kind>_*.png) for the restart-window check."""
        from ..runtime.recorder import save_snapshot

        for i in range(DEATH_SNAPSHOTS):
            try:
                path = save_snapshot(self.ctx.grabber.grab_bgr(rect), "deaths",
                                     prefix=f"{kind}_{i + 1}_", png=True)
                self.log(f"{kind} screen saved: {path}")
            except Exception as exc:
                self.log(f"{kind} screen not saved: {exc}")
                return

    def on_start(self):
        self.dead = False
        # PLAN 1.4b: potions marked out are tried again (the player may have restocked).
        self._empty, self._empty_reads = {}, {}
        self.ctx.state["potion_empty"] = []
        self.hud_lost = False
        self.returned = False
        self._zero_reads = 0
        self._low_t = []
        self._town_next = 0.0
        self.ctx.state["town_failed"] = self.ctx.state["town_reason"] = None
        self._no_heal_t, self.ctx.state["no_heal"] = None, False
        self._check_scroll()
        self._hud_t, self._hud_low = 0.0, False
        self.danger = False
        self._danger_until = 0.0
        self._hp_log = []
        self._mp_low_t = None
        self.ctx.state["mp_out"] = False
