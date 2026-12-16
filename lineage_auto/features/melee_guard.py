"""rc13.11.35 (user: "the knight clears every monster round the wizard, THEN goes to pull; a pull walks out and comes
back. Nothing more."): ONE controller for a sword fighter whose party leader is on screen. It replaces guard /
intercept / band / pull_turn / pull pause / ring probe / leader follow for that case - session._run calls tick() and
none of those rules is asked. It only uses the low-level parts: detection (targeting._detect), the hover (probe),
the fight (combat.engage: walk / drag to the chat, kill, lost), ground clicks, the crown (LeaderHome), HP.

The zone (zone_mobs, the only definition): a CIRCLE of scan.pull_zone_px screen px round the leader's feet, no iso
factor; a monster is in it when its feet (box centre + MOB_FOOT_DY) are. Three states:
  CLEAR  (default) monsters in the zone -> fight the one whose feet are nearest the LEADER's feet (rc13.11.36; within
         TIE_PX of it: the nearest to us); to death, then the next at once. None: stand on the guard spot
         (leader_stop_px from the leader's feet), walk back to it when farther than HOME_PX.
  PULL   the zone clean pull_clean_sec, our HP >= pull_min_hp, the crown seen, a box outside the zone inside the pull
         frame (pull_view_pct of the leader's screen): walk to lure_aggro_px of the one nearest the leader (no hit),
         stand lure_show_sec, ALWAYS walk back to the guard spot (<= HOME_PX). A monster in the zone / the leader's
         bar under pull_abort_leader_hp = back at once; lure_max_sec for the whole trip, then back anyway. rc13.11.36:
         on the way BACK a monster in the zone while we stand in it ends the trip (end zone_fight: CLEAR fights it, then
         walks home), so does BACK_STUCK_PX no nearer the guard spot in BACK_STUCK_SEC (end no_progress).
         pull_empty_stop trips in a row with nobody following = no trip for pull_pause_sec (orange line).
  FOLLOW the zone clean and the guard spot farther than move_range steps: walk to it; a monster in the zone = CLEAR.
  TRAPPED rc13.11.42 (013754: 165 approach_stuck in 9 min, 2 approaches, the knight shut in a field): scan.trap_stuck_n
         stuck fights in a row (TRAP_OUTCOMES) on 2+ different monsters while our ground position stayed within
         TRAP_MOVE_PX (TrapWatch) = WE are stuck: no monster is picked (but one hitting us within melee_reach_px), walk
         back the trail of the last trap_trail_sec in legs, else trap_probe_px in 8 directions, the one that moves us
         leads on to the leader (minimap route); trap_escape_max_sec without getting out = the bot stops (red line, beep).
"""
import math
import time

from ..vision import exp_watch, party_bars
from ..vision.drift import Slide
from ..vision.geometry import play_max_radius
from ..winapi.hotkeys import beep, poll_escape
from .combat import BODY_LOW_PX, KILL_OUTCOMES
from .leader import MOB_FOOT_DY
from .self_active import SelfActive, note_still
from .targeting import MEMBER_HIT_PX, PLAN_FRESH_SEC, PLAN_MATCH_PX, Target, in_self

CLEAR, PULL, FOLLOW, TRAPPED = "clear", "pull", "follow", "trapped"
HOME_PX = 30  # the guard spot is reached within this (the user's 40 px less the crown read's ~10 px wobble)
CLICK_SEC = 0.25  # rc13.11.36: two ground clicks at least this far apart (no fixed pace: see walk())
GOAL_MOVED_PX = 40  # rc13.11.36: ... again when the goal moved this far on the ground since the click
NEAR_CLICK_PX = 60  # ... or we are this close to the point clicked (the next click carries the walk on)
STOPPED_SEC, STOPPED_PX = 0.3, 3  # ... or the ground slid under STOPPED_PX for STOPPED_SEC (we stopped short)
BACK_STUCK_PX, BACK_STUCK_SEC = 10, 1.5  # rc13.11.36: the walk back no nearer the guard spot = the trip ends
TIE_PX = 20  # rc13.11.36: feet this close in distance to the leader = the one nearer us first
ABANDON_SEC, ABANDON_PX = 2.0, 40  # rc13.11.36: a lock left alive = a box within ABANDON_PX of it ABANDON_SEC later
READ_SEC = 0.1  # a pull trip reads the screen this often
TRACK_PX = 80  # the lure target's next box is within this of where it should be
LURE_TOL_PX = 10  # ... reached within lure_aggro_px + this
FOLLOWER_PX = 150  # a box this close to us when we are home followed us
AFTER_HOME_SEC = 5.0  # ... or enters the zone this long after we are home
MAX_CLICK_PX = 300  # one walk click at most this far
OVERRUN_SEC = 5.0  # the walk back ends at lure_max_sec + this whatever happens (then CLEAR walks on)
SKIP_PX = 40  # a skipped spot covers boxes this close
TRY_N = 3  # boxes hovered a beat at most
# rc13.11.38 (003310: 19 of 21 picks read "ground" on the FIRST hover after a fight, then the sword - t 65.4 on the very
# same point 0.26 s later; the first one hovered is the monster nearest the leader, it was skipped wall_ban_sec): a zone
# box is hovered scan.hover_tries times (the box, its newest centre, its upper half) before it is skipped, MISS_SKIP_SEC only
MISS_SKIP_SEC = 1.0
# rc13.11.39 (e2e ac: 5 members in the leader ring read ground 3 times each, 1 s skips ran out before the hovers reached
# the 2 monsters past them): the same spot missing again within MISS_MEMORY_SEC is skipped twice as long, up to MISS_SKIP_MAX_SEC
MISS_MEMORY_SEC = 20.0
OUT_STUCK_PX = 10  # rc13.11.39 H: the ground slid less than this on the way out = not walking (combat.STUCK_MOVE_PX)
MISS_SKIP_MAX_SEC = 8.0
UPPER_PX = 18  # the upper half of a box (where 5 of the 003310 retries found the sword)
IDLE_SWING_STAND_SEC = 0.5  # rc13.11.40 J: standing this long at home with no lock = "surely still" for the swing check
NEWEST_PX = 60  # the same box in the newest detection
HOVER_MAX_SEC = 1.0  # a beat's hovers: then the next beat (HP, a new picture) goes on with the others
IDLE_LOG_SEC = 5.0
CROWN_BOX_PX = 20  # rc13.11.41 Q: a box this close across / above (half that below) the crown read is the crown's own box
STUCK_OUTCOMES = ("approach_stuck", "unreachable", "wall", "no_progress", "no_sword_lock", "lost", "no_hit")
# rc13.11.39 bosung (user: "mark the next monsters so the knight knows which one to hit next"): during a fight the first
# scan.mark_n zone monsters (the CLEAR order, the lock left out) are hovered - one every scan.mark_sec, no click - and the
# attack cursor marks them; on the lock's death mark #1 is dragged at once when its box stands in the newest detection and
# its proof is under PLAN_FRESH_SEC old (else #2, else the normal pick). A mark is hovered again past MARK_REFRESH_SEC.
MARK_REFRESH_SEC = 0.6
# rc13.11.42 TRAPPED (scan.trap_*): what counts as stuck, our position, the escape legs
TRAP_OUTCOMES = ("approach_stuck", "wall")
TRAP_MOVE_PX = 40  # our ground position moved this far since the streak's first stuck fight = a new streak
TRAIL_STEP_PX = 15  # a trail point every this far walked
ESC_LEG_PX = 50  # the trail is walked back in legs at least this long
ESC_MOVE_PX = 10  # the ground slid this far = the leg is moving
ESC_STILL_SEC = 1.0  # a leg that did not move this long failed
ESC_OUT_SHARE = 2.0  # the trail is walked back until trap_probe_px x this from the trapped spot (or its oldest point)
ESC_DIR_SHARE = 0.6  # a probe direction that took us this share of trap_probe_px worked
QUICK_BACK_SEC = 1.5  # rc13.11.42 bosung: a trip turned back for a zone monster this soon = the clean time was too short
CLEAN_RAISE_MAX_SEC = 4.0  # ... pull_clean_sec doubles up to this (back to the setting after a trip that went right)
SKIP_NOT_ZONE = ("no_target", "body")  # skipped zone boxes that are no zone monster (a pet / player; a person's body)
GUARD_SPOT_TRIES = ((1.0, 0), (0.66, 0), (0.33, 0), (1.0, 45), (1.0, -45), (1.0, 90), (1.0, -90), (1.0, 135),
                    (1.0, -135), (1.0, 180))  # rc13.11.42 (4): (share of leader_stop_px, turn deg) of the guard spot


MINIMAP_UI = (225, 205)  # rc13.11.43: the minimap's box (top left) at 1280x960, while the minimap is read
SKILL_UI = (1210, 480)  # ... the skill buttons' column (x from, y to)


def on_ui(p, w, hud_top_px, rows=0, minimap=True):
    """rc13.11.43: the game's own interface under a box centre at client width ``w`` -> "hud" / "minimap" / "skills" /
    "party" (``rows`` party panel rows read; 0 = its +/- buttons only), None = the play area."""
    k = w / 1280.0
    x, y = p[0] / k, p[1] / k
    if y >= hud_top_px:
        return "hud"
    if minimap and x < MINIMAP_UI[0] and y < MINIMAP_UI[1]:
        return "minimap"
    if x >= SKILL_UI[0] and y < SKILL_UI[1]:
        return "skills"
    if x < party_bars.PANEL_X[1] and party_bars.PANEL_TOP - 45 <= y < party_bars.PANEL_TOP + party_bars.PANEL_PITCH * rows:
        return "party"
    return None


class TrapWatch:
    """rc13.11.42: stuck fights in a row on different monsters without our ground position moving = WE are stuck."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.n, self.spots, self.pos0 = 0, [], None

    def note(self, outcome, spot, pos, need, move_px=TRAP_MOVE_PX, same_px=SKIP_PX):
        """One fight's end: ``spot`` the monster (ground), ``pos`` ours (ground) -> True = trapped."""
        if outcome not in TRAP_OUTCOMES:
            if outcome in KILL_OUTCOMES:
                self.reset()
            return False
        if self.pos0 is not None and math.hypot(pos[0] - self.pos0[0], pos[1] - self.pos0[1]) > move_px:
            self.reset()
        if self.pos0 is None:
            self.pos0 = pos
        self.n += 1
        if spot is not None and all(math.hypot(spot[0] - q[0], spot[1] - q[1]) > same_px for q in self.spots):
            self.spots.append(spot)
        return self.n >= need and len(self.spots) >= 2


def foot(p, k=1.0):
    """A monster's feet on screen: the box centre + MOB_FOOT_DY (the detector gives centres only)."""
    return (p[0], p[1] + MOB_FOOT_DY * k)


def zone_mobs(hits, center, r, char, k=1.0, skip=None):
    """THE zone: [(box centre, feet px off the leader's feet)] of the boxes whose feet stand within ``r`` of ``center``
    (a circle on screen). Boxes on our own body (targeting.in_self; rc13.11.38: was a 45 px circle, which hid the monsters on
    the tiles next to us - 39 boxes in the 111 frames of 003310) and those ``skip(p)`` is true for (a member's body, a
    corpse) are not monsters."""
    if center is None:
        return []
    out = []
    for p in hits or ():
        if char is not None and in_self(p, char):
            continue
        if skip is not None and skip(p):
            continue
        f = foot(p, k)
        d = math.hypot(f[0] - center[0], f[1] - center[1])
        if d <= r:
            out.append((tuple(p), d))
    return out


def order(mobs, char, tie_px=TIE_PX, ring_px=0.0):
    """rc13.11.36 (user: "next, the monster pressing closest on the leader"): nearest the leader's feet first (the d of
    zone_mobs); of the ones within ``tie_px`` of the head, the nearest to us. rc13.11.39 (122124: 8 of 10 far picks left a
    monster 37-53 px from the wizard on its far side, walled in by the party): every one within ``ring_px`` of the
    leader's feet is ONE rank, the nearest to us first, before the rest."""
    us = lambda m: math.hypot(m[0][0] - char[0], m[0][1] - char[1])  # noqa: E731
    ring = sorted((m for m in mobs if ring_px > 0 and m[1] <= ring_px), key=us)
    rest, out = sorted((m for m in mobs if not (ring_px > 0 and m[1] <= ring_px)), key=lambda m: m[1]), ring
    while rest:
        near = [m for m in rest if m[1] <= rest[0][1] + tie_px]
        m = min(near, key=us)
        out.append(m)
        rest.remove(m)
    return out


def better_lock(lock_d, mobs, switch_px, ring_px=0.0):
    """rc13.11.36: before the first hit, a zone monster ``switch_px`` nearer the leader than the lock (``lock_d`` its
    feet to the leader's) -> its box, else None. rc13.11.39: a lock within ``ring_px`` of the leader keeps its rank."""
    if ring_px > 0 and lock_d <= ring_px:
        return None
    best = min(mobs, key=lambda m: m[1], default=None)
    return best[0] if best is not None and best[1] <= lock_d - switch_px else None


def back_end(mobs, char, center, r):
    """rc13.11.36: the walk BACK of a trip ends for CLEAR when a monster is in the zone and we stand in it (our point
    within ``r`` of the leader's feet) -> "zone_fight", else None. Pure: tests/test_rc13_11_36.py replays it."""
    if mobs and center is not None and math.hypot(char[0] - center[0], char[1] - center[1]) <= r:
        return "zone_fight"
    return None


def decide(mobs, char, clean_s, may_pull, clean_need, ring_px=0.0):
    """The CLEAR / PULL decision of one beat (pure: tests/test_rc13_11_35_replay.py runs it on real frames).
    -> ("fight", box) | ("pull", None) | ("stand", None)."""
    if mobs:
        return "fight", order(mobs, char, ring_px=ring_px)[0][0]
    if may_pull and clean_s is not None and clean_s >= clean_need:
        return "pull", None
    return "stand", None


class MeleeGuard:
    def __init__(self, session):
        self.s = session
        self.ctx, self.tg, self.combat = session.ctx, session.targeting, session.combat
        self.on_start()

    def on_start(self):
        self.state = CLEAR
        self.clean_t, self.clean_n = None, 0  # since when the zone is clean, pictures in a row (rc13.11.38: _clean)
        self.skips = []  # (feet off the leader's feet, until, why, hovers): zone boxes skipped
        self.dir = None  # unit vector leader feet -> our guard spot
        self.click_t = -1e9
        self.empty = 0  # pull trips in a row nobody followed
        self.pause_until = 0.0
        self.pending = None  # a trip home, waiting AFTER_HOME_SEC for followers: dict
        self.stand_t = None
        self.idle_log_t = -1e9
        self._back_t = None
        self.slide = Slide()  # rc13.11.36: the ground's slide between our own pictures (walk clicks)
        self._held, self.zc_src, self._char = None, None, None  # rc13.11.40 L: the last real leader feet (ground)
        self.last_click = None  # (ground goal, ground point clicked, ground pos when it last moved, when)
        self.left = []  # rc13.11.36: [(due, feet off the leader's, outcome)] locks left alive, checked ABANDON_SEC later
        self.marks = []  # rc13.11.39: [{rel, p, d, t, seen, cursor}] zone monsters proven during the fight, in order
        self.mark_tries = []  # [(rel, hovers)] candidates that read no attack cursor yet
        self.mark_t = -1e9
        self.misses = []  # rc13.11.39: [(rel, when)] hover_miss skips, for the longer skip of a spot that misses again
        self.clean_need = None  # rc13.11.42 bosung: the raised pull_clean_sec (None = the setting)
        self.stop_k = 1.0  # rc13.11.42 (4): the guard spot at this share of leader_stop_px (a minimap way to the leader)
        self.trap, self.trail, self.esc = TrapWatch(), [], None  # rc13.11.42: [(t, ground pos)], the escape
        self.ctx.state.pop("self_trapped_stop", None)

    # -- helpers
    @property
    def scan(self):
        return self.ctx.account.scan

    @property
    def lead(self):
        return getattr(self.tg, "leader", None)

    def active(self, rect, char=None):
        """A sword fighter (not a wizard) following a leader. rc13.11.40 L (222257 t 33.7-40.1: the crown hidden under
        the wizard standing on us -> the old path's "hand_reach (standing by the leader)" kept 0 of 4-7 monsters at
        73-102 px for 6.4 s): melee_guard decides whether the crown shows or not (_zc)."""
        lead = self.lead
        if lead is None or not callable(getattr(lead, "sword", None)):
            return False
        on = lead.sword() and not lead.wizard() and lead.wanted()
        if char is not None:
            self._char = char
        if on and lead.zone_center(rect.w) is None and char is not None and self._held is None:
            self._detect(rect, char)  # the newest detection reads the crown (the hunt's first beat)
        self.ctx.state["melee_guard"] = on
        if not on:
            self.ctx.state.pop("guard_skip", None)  # the old path's walk switch owes melee_guard nothing
        return on

    def _event(self, kind, **data):
        rec = self.ctx.recorder
        if rec:
            rec.event(kind, **data)

    def _set(self, to, why, **data):
        if to != self.state:
            self._event("state", **{"from": self.state, "to": to, "why": why}, **data)
            self.state = to

    def _k(self, rect):
        return rect.w / 1280.0

    def _detect(self, rect, char):
        frame, hits, _f, dies, ms = self.tg._detect(rect, char, play_max_radius(rect.w, rect.h, char[0], char[1]))
        return frame, hits, dies, ms

    def _skip_box(self, rect, dies, players=True):
        """A corpse / the crown's own box: no monster; ``players`` (the pull target) - a member's / the leader's body too.
        rc13.11.41 Q (235529: 22 frames with a box on the wizard's body column, t 177.7 (722, 311) under the crown (720,
        253)): in the zone a box on a body IS a monster until the hover says otherwise (_fight: no attack cursor / a blue
        name = a person, skipped pet_skip_sec and followed)."""
        k = self._k(rect)
        on_player = getattr(self.tg, "on_player", None)
        crown = getattr(self.lead, "point", None)

        def skip(p):
            if any(math.hypot(p[0] - d[0], p[1] - d[1]) < 30 * k for d in dies or ()):
                return True
            if self._ui(p, rect.w):
                return True
            if (crown is not None and abs(p[0] - crown[0]) <= CROWN_BOX_PX * k
                    and -CROWN_BOX_PX * k <= p[1] - crown[1] <= CROWN_BOX_PX * k / 2):
                return True  # the crown itself (leader_feet_dy over the feet); a monster farther up is no crown (e2e g1)
            return bool(players and callable(on_player) and on_player(p))
        return skip

    def _ui(self, p, w):
        st = getattr(self.ctx, "state", None) or {}
        return on_ui(p, w, getattr(self.scan, "hud_top_px", 690), st.get("party_rows_n") or 0, st.get("minimap", True))

    def mobs(self, rect, char, hits, dies):
        """The zone's monsters; rc13.11.39 G: a box a hover proved no target (a pet, a player: "no_target") is no monster
        while its skip runs (122124 t 533: the pet alone in the zone was hovered 18 times in 0.5 s, kill_next 12.1 s)."""
        c, k = self._zc(rect.w), self._k(rect)
        skip = self._skip_box(rect, dies, players=False)
        return zone_mobs(hits, c, self.scan.pull_zone_px * k, char, k,
                         lambda p: skip(p) or self._skip_why(p, k) in SKIP_NOT_ZONE)

    def _body_held(self, rect, char, hits, dies):
        """rc13.11.42 bosung: zone boxes skipped as a person's body without a blue name - the zone is not clean."""
        c, k = self._zc(rect.w), self._k(rect)
        skip = self._skip_box(rect, dies, players=False)
        return [p for p, _d in zone_mobs(hits, c, self.scan.pull_zone_px * k, char, k, skip)
                if self._skip_why(p, k) == "body"]

    def _clean_need(self):
        return self.clean_need if getattr(self, "clean_need", None) is not None else self.scan.pull_clean_sec

    def _blue_at(self, rect, p):
        """A member's blue name over ``p`` on a fresh picture (party_bars.name_near)."""
        try:
            return bool(party_bars.name_near(self.ctx.grabber.grab_bgr(rect), *p))
        except Exception:
            return False

    def _on_body(self, p):
        """A box on a person: the leader's / a member's body column (targeting.on_player), or within MEMBER_HIT_PX of a
        member's party-bar anchor (targeting._team, the probe's member_ban test)."""
        on_player = getattr(self.tg, "on_player", None)
        if callable(on_player) and on_player(p):
            return True
        return any(math.hypot(p[0] - m[0], p[1] - m[1]) <= MEMBER_HIT_PX for m in getattr(self.tg, "_team", ()) or ())

    def _ring(self, k):
        return (getattr(self.scan, "leader_ring_px", 0) or 0) * k

    def _follow_skips(self, hits, k):
        """rc13.11.39 G: a no_target skip (a pet / a player walks) follows its box: the nearest one within SKIP_PX."""
        for i, (rel, until, why, n) in enumerate(self.skips):
            if why not in SKIP_NOT_ZONE:
                continue
            rels = [q for q in (self._rel(p, k) for p in hits) if q is not None]
            q = min(rels, key=lambda q: math.hypot(q[0] - rel[0], q[1] - rel[1]), default=None)
            if q is not None and math.hypot(q[0] - rel[0], q[1] - rel[1]) <= SKIP_PX * k:
                self.skips[i] = (q, until, why, n)

    def spot(self, rect, char):
        """The guard spot: leader_stop_px from the leader's feet on our side (the side we came in from)."""
        c = self._zc(rect.w)
        if c is None:
            return None
        if self.dir is None:
            dx, dy = char[0] - c[0], char[1] - c[1]
            n = math.hypot(dx, dy)
            self.dir, self.stop_k = self._reachable((dx / n, dy / n) if n >= 1.0 else (0.0, 1.0), c, rect, char)
        stop = self.scan.leader_stop_px * self._k(rect) * getattr(self, "stop_k", 1.0)
        return (c[0] + self.dir[0] * stop, c[1] + self.dir[1] * stop)

    def _reachable(self, u, c, rect, char):
        """rc13.11.42 (4): the guard spot must have a minimap way to the leader's feet - else nearer the leader, else
        turned round it (GUARD_SPOT_TRIES) -> (direction, share of leader_stop_px). No minimap / off its box = as is."""
        mm = getattr(self.tg, "minimap", None)
        if mm is None or not callable(getattr(mm, "path", None)):
            return u, 1.0
        stop = self.scan.leader_stop_px * self._k(rect)
        b = mm.to_mm(char, c)
        for f, deg in GUARD_SPOT_TRIES:
            a_ = math.radians(deg)
            v = (u[0] * math.cos(a_) - u[1] * math.sin(a_), u[0] * math.sin(a_) + u[1] * math.cos(a_))
            a = mm.to_mm(char, (c[0] + v[0] * stop * f, c[1] + v[1] * stop * f))
            if not (mm.inside(a) and mm.inside(b)):
                return v, f
            a = mm.nearest_free(a)
            if a is not None and (mm.line_clear(a, b) or mm.path(b, start=a) is not None):
                if (f, deg) != (1.0, 0):
                    self._event("guard_spot_moved", why="no_path", share=f, deg=deg)
                return v, f
        return u, 1.0

    def _clip(self, rect, char, p):
        """A walk click: at most MAX_CLICK_PX from us, inside the play area (off the HUD)."""
        k = self._k(rect)
        dx, dy = p[0] - char[0], p[1] - char[1]
        n = math.hypot(dx, dy)
        if n > MAX_CLICK_PX * k:
            dx, dy = dx * MAX_CLICK_PX * k / n, dy * MAX_CLICK_PX * k / n
        x = min(rect.w - 20 * k, max(140 * k, char[0] + dx))
        y = min(730 * rect.h / 960.0, max(40 * k, char[1] + dy))
        return (x, y)

    def walk(self, rect, char, p, reason):
        """rc13.11.36 (user: "move smoothly"): one ground click toward ``p`` (MAX_CLICK_PX far), again only when the goal
        moved GOAL_MOVED_PX on the ground, we came within NEAR_CLICK_PX of the point clicked, or we stopped (the ground
        still STOPPED_SEC) - never on a fixed pace. Ground points = screen + the slide (vision/drift.Slide)."""
        now, k = time.monotonic(), self._k(rect)
        pos = self.slide.pos
        g = lambda q: (q[0] - pos[0], q[1] - pos[1])  # noqa: E731  a screen point on the ground
        lc = self.last_click
        if lc is not None:
            goal, clicked, ref, ref_t = lc
            if math.hypot(pos[0] - ref[0], pos[1] - ref[1]) > STOPPED_PX * k:
                lc = self.last_click = (goal, clicked, pos, now)
            me, gp = g(char), g(p)
            again = (math.hypot(gp[0] - goal[0], gp[1] - goal[1]) > GOAL_MOVED_PX * k
                     or math.hypot(me[0] - clicked[0], me[1] - clicked[1]) <= NEAR_CLICK_PX * k
                     or now - lc[3] >= STOPPED_SEC)
            if not again or now - self.click_t < CLICK_SEC:
                return False
        if not self.ctx.running:
            return False  # rc13.11.43 (e2e g34): the stop came in this beat - only the stop's own cancel click follows
        q = self._clip(rect, char, p)
        self.ctx.input.click_at(*rect.to_screen(*q))
        self.ctx.note_walk(char, q, rect, reason=reason)
        self.click_t = now
        self.last_click = (g(p), g(q), pos, now)
        return True

    def ground_shift(self, sh):
        """rc13.11.40 bosung2: the ground slid ``sh`` px on a fight beat (combat's own pictures) - every ground point we
        keep (the held leader feet) shows that much further on screen."""
        self.slide.pos = (self.slide.pos[0] + sh[0], self.slide.pos[1] + sh[1])

    def _fresh_slide(self):
        """A fight / trip walked us with its own pictures: the next walk starts a new slide."""
        self.slide.prev, self.last_click = None, None

    def _record(self, rect, char, frame, hits, dies, mobs, lock=None):
        rec = self.ctx.recorder
        if not rec:
            return
        rec.begin_scan()
        k = self._k(rect)
        c = self._zc(rect.w)
        inside = {p for p, _d in mobs}
        extra = self.tg._rec_extra()
        lead = self.lead
        extra["zone"] = {"c": [round(c[0], 1), round(c[1], 1)], "r": round(self.scan.pull_zone_px * k, 1),
                         "stop": round(self.scan.leader_stop_px * k, 1),
                         "crown": list(lead.point) if lead.point else None, "foot_dy": round(MOB_FOOT_DY * k, 1),
                         "guard": False, "lock": list(lock) if lock else None, "ky": 1.0, "state": self.state,
                         "marks": [[round(m["p"][0]), round(m["p"][1])] for m in self.marks],
                         # rc13.11.41 Q: zone boxes on a person's body (hovered: the cursor decides)
                         "on_player": [[round(p[0]), round(p[1])] for p in inside if self._on_body(p)],
                         "mobs": [[round(p[0]), round(foot(p, k)[1]), tuple(p) in inside] for p in hits]}
        rec.frame(frame, hits, char=char, extra=extra)

    def _hp(self):
        return self.ctx.state.get("hp")

    def _leader_hp(self):
        h = getattr(self.lead, "_lead_hp", None)
        return h[-1][1] if h else None

    def _may_pull(self, now):
        sc = self.scan
        if not sc.melee_pull or now < self.pause_until or self.pending is not None:
            return False
        if self.lead.point is None:
            return False  # the crown must be seen now
        hp = self._hp()
        return hp is None or hp >= sc.pull_min_hp

    # -- the beat
    def _zc(self, w=None):
        """rc13.11.40 L: the zone's centre = the leader's feet - the crown read (LeaderHome.zone_center, its own short
        hold included); crown hidden: "beside" (LeaderHome: the leader stands on us) = our spot, else the last real feet,
        kept on the ground by our slide (no time limit: a standing wizard is the guard case; a fight's own slide comes in
        through ground_shift); never seen = our spot."""
        lead = self.lead
        pos = getattr(getattr(self, "slide", None), "pos", None) or (0.0, 0.0)  # bare test doubles have no slide
        # a crown read this picture; LeaderHome's own hold (leader_memory_sec) stays put on screen while we walk - ours slides
        c = lead.zone_center(w) if lead is not None and getattr(lead, "point", None) is not None else None
        if c is not None:
            self._held = (c[0] - pos[0], c[1] - pos[1])
            self.zc_src = "crown"
            return c
        if getattr(self, "_held", None) is not None and getattr(lead, "src", None) != "beside":
            self.zc_src = "held"
            return (self._held[0] + pos[0], self._held[1] + pos[1])
        self.zc_src = "self"
        return getattr(self, "_char", None)

    def tick(self, rect, char):
        """One beat -> True when it acted (fought / walked)."""
        now = time.monotonic()
        self._char = char
        frame, hits, dies, _ms = self._detect(rect, char)
        self.slide.update(frame)
        if self._zc(rect.w) is None:
            return False
        if self.state != TRAPPED:
            self._trail_note(now, char, self._k(rect))
        self._follow_skips(hits, self._k(rect))
        rt = getattr(self.tg, "_read_team", None)
        if callable(rt) and frame is not None:
            rt(frame, char)  # rc13.11.41 Q: the members' bodies (targeting._players) - only the old path read them
        mobs = self.mobs(rect, char, hits, dies)
        self._record(rect, char, frame, hits, dies, mobs)
        self._after_home(now, mobs)
        self._abandoned(now, hits, self._k(rect))
        self._last_hits, self._last_dies = hits, dies
        self._clean(now, frame, mobs or self._body_held(rect, char, hits, dies))
        k = self._k(rect)
        clean_s = None if self.clean_t is None else now - self.clean_t
        if self.state == TRAPPED:
            return self._escape(now, rect, char, hits)
        if mobs:
            self._set(CLEAR, "zone_mob")
            self.stand_t = None
            return self._fight(rect, char, mobs)
        spot = self.spot(rect, char)
        d = math.hypot(spot[0] - char[0], spot[1] - char[1])
        far = (self.scan.move_range or 0) * 20.0 * k
        home = d <= HOME_PX * k or self.zc_src == "self"  # rc13.11.40 L: a spot round our own spot moves with us
        what, _ = decide(mobs, char, clean_s, home and self._may_pull(now), self._clean_need(), self._ring(k))
        if what == "pull":  # from the guard spot only: the trip comes back to it
            target = self._pull_target(rect, hits, dies)
            if target is not None:
                self.stand_t = None
                self._trip(rect, char, target, clean_s)
                return True
        if not home:
            # FOLLOW past move_range steps, kept until the guard spot is reached
            c, lead = self._zc(rect.w), self.lead
            lead_px = math.hypot(c[0] - char[0], c[1] - char[1])
            # rc13.11.39 F: what the follow saw (122124 t 309: the knight was 342 px off its spot after a stuck trip,
            # the wizard had not moved - "leader_far" alone could not tell them apart)
            self._set(FOLLOW if self.state == FOLLOW or d > far else CLEAR, "leader_far" if d > far else "home",
                      leader_steps=round(lead_px / (20.0 * k), 1), crown=list(lead.point) if lead.point else None,
                      feet=[round(c[0]), round(c[1])], spot_px=round(d))
            if self.state == FOLLOW:
                self.ctx.state["next_after"] = "follow"
            self.stand_t = None
            return self.walk(rect, char, spot, "follow" if self.state == FOLLOW else "home")
        self._set(CLEAR, "home")
        self._idle_swing(now, frame, char)
        self._idle(now, rect, char, hits, mobs, "stand" if not self.scan.melee_pull else
                   "pull_paused" if now < self.pause_until else "pull_wait" if self.pending or (clean_s or 0) <
                   self._clean_need() else "no_pull_target")
        return False

    def _clean(self, now, frame, mobs):
        """rc13.11.38 (user: "make sure the zone is clean, only then pull"): the clean time counts only over pictures that
        SHOW the leader (its remembered spot orders a fight, it proves nothing) and no EXP tick; a fight resets it too."""
        exp = getattr(self.combat, "_exp", None)
        ticked = not mobs and frame is not None and exp is not None and exp.observe(exp_watch.crop(frame))
        if mobs or ticked or self.lead.point is None:
            self.clean_t, self.clean_n = None, 0
            return
        self.clean_t = now if self.clean_t is None else self.clean_t
        self.clean_n += 1

    def _idle_swing(self, now, frame, char):
        """rc13.11.40 J: standing home IDLE_SWING_STAND_SEC with no lock / trip = surely still: one SelfActive idle read;
        the reader saying "swinging" on more than scan.swing_false_pct of them = not trusted (event swing_unreliable)."""
        if self.stand_t is None or now - self.stand_t < IDLE_SWING_STAND_SEC or frame is None:
            return
        sa = self.ctx.state.get("self_active")
        if not isinstance(sa, SelfActive):
            sa = self.ctx.state["self_active"] = SelfActive()
        active = sa.read_idle(frame, char, now)
        if active is not None:
            note_still(self.ctx, sa, active, getattr(self.scan, "swing_false_pct", 50))

    def _idle(self, now, rect, char, hits, mobs, why):
        self.stand_t = self.stand_t if self.stand_t is not None else now
        far = [p for p in hits if not in_self(p, char)]
        if far and now - self.stand_t > 1.0 and now - self.idle_log_t >= IDLE_LOG_SEC:
            self.idle_log_t = now
            self._event("idle_detail", s=round(now - self.stand_t, 1), why=why, boxes_in_zone=len(mobs),
                        boxes_on_screen=len(far),
                        nearest_dist=round(min(math.hypot(p[0] - char[0], p[1] - char[1]) for p in far)))

    # -- CLEAR
    def _rel(self, p, k):
        """A box's feet relative to the leader's feet: fixed on the ground while we walk (the screen is not)."""
        c, f = self._zc(), foot(p, k)
        return None if c is None else (f[0] - c[0], f[1] - c[1])

    def _skip(self, p, k, sec=None, why="wall_ban", hovers=0):
        rel = self._rel(p, k)
        if rel is not None:
            if why == "hover_miss":
                now = time.monotonic()
                self.misses = [x for x in getattr(self, "misses", ()) if now - x[1] <= MISS_MEMORY_SEC]
                n = sum(1 for q, _t in self.misses if math.hypot(q[0] - rel[0], q[1] - rel[1]) <= SKIP_PX * k)
                self.misses.append((rel, now))
                cap = MISS_SKIP_MAX_SEC
                if math.hypot(*rel) <= self.scan.pull_zone_px * k:
                    # rc13.11.40 I (220627 t 20-50: the monster 80 px right of us read ground 8 times, 1-2-4-8 s kept it
                    # out 30 s): a zone monster is back after guard_miss_ban_max_sec whatever it missed
                    cap = min(cap, getattr(self.scan, "guard_miss_ban_max_sec", 2.0))
                sec = min(cap, (MISS_SKIP_SEC if sec is None else sec) * 2 ** n)
                # rc13.11.43 B2 (125250 t 541.7: 4 spots hovered round and round, 2 s skips): never under ground_skip_sec
                sec = max(sec, getattr(self.scan, "ground_skip_sec", 3.0))
            self.skips.append((rel, time.monotonic() + (self.scan.wall_ban_sec if sec is None else sec), why, hovers))

    def _hover(self, p, rect, char, k):
        """rc13.11.38: up to scan.hover_tries hovers of one zone box -> (Target or None, tries, s to skip it, why). A corpse
        cursor, or the sword on what is no target (a member, a wrong name), is no miss: not hovered again."""
        cur, n = self.ctx.cursors, max(1, int(getattr(self.scan, "hover_tries", 3)))
        is_corpse = getattr(cur, "is_corpse", lambda c: False)
        for i in range(n):
            if i:
                hits = self.tg._detect(rect, char, play_max_radius(rect.w, rect.h, char[0], char[1]), wait=0)[1]
                near = [q for q in hits if math.hypot(q[0] - p[0], q[1] - p[1]) <= NEWEST_PX * k and not in_self(q, char)
                        and not self._ui(q, rect.w)]
                p = min(near, key=lambda q: math.hypot(q[0] - p[0], q[1] - p[1])) if near else p
            up = (int(p[0]), int(p[1] - UPPER_PX * k))
            self.tg.last_reject = None
            target = self.tg.probe([p if i < 2 or in_self(up, char) else up], rect, spots=not i)
            if target is not None:
                return target, i + 1, 0.0, None
            seen = getattr(self.tg, "last_cursor", None)
            if seen is not None and (is_corpse(seen) or cur.is_attack(seen)):
                if is_corpse(seen):
                    return None, i + 1, None, "corpse"
                rj = getattr(self.tg, "last_reject", None)
                if rj and str(rj[0]).startswith("player_") and not rj[1]:
                    # rc13.11.42 bosung (020142 t 189.51 player_member at (638, 145): 2 boxes there, the zone read clean):
                    # on a body, no blue name = maybe a monster on the member - the zone stays busy, hovered again soon
                    return None, i + 1, getattr(self.scan, "body_hold_sec", 3.0), "body"
                return None, i + 1, getattr(self.scan, "pet_skip_sec", 10.0), "no_target"  # rc13.11.39 G: a pet / player
            if not self.ctx.running:
                break
        q = self._off_body(p, k) if self.ctx.running else None
        if q is not None:  # rc13.11.43 B3: one more hover on the part of a box over a person that is not the person
            self.tg.last_reject = None
            target = self.tg.probe([q], rect, spots=False)
            if target is not None:
                return target, n + 1, 0.0, None
            n += 1
        return None, n, MISS_SKIP_SEC, "hover_miss"

    def _off_body(self, p, k):
        """rc13.11.43 B3: a box on / next to a person (_on_body) -> a point lower in it, scan.body_margin_px steps down to
        BODY_LOW_PX, off the person with body_margin_px to spare; None (no extra hover) for a box on free ground."""
        if not self._on_body(p):
            return None
        m = max(1.0, float(getattr(self.scan, "body_margin_px", 8))) * k
        dy = m
        while dy <= BODY_LOW_PX * k:
            q = (int(p[0]), int(p[1] + dy))
            if not self._on_body(q) and not self._on_body((q[0], q[1] + m)):
                return q
            dy += m
        return None

    def skipped(self, p, k=1.0):
        """A zone box skipped (walled in / no attack cursor) for wall_ban_sec - combat's walk switch asks too."""
        return self._skip_why(p, k) is not None

    def _skip_why(self, p, k=1.0):
        return self._skip_of(p, k)[0]

    def _skip_of(self, p, k=1.0):
        """(why, hovers) of the running skip of a box, (None, 0) without one."""
        now, f = time.monotonic(), self._rel(p, k)
        gr = getattr(self.scan, "ground_skip_px", 30) * k  # rc13.11.43 B2: a ground skip covers its own radius
        return (None, 0) if f is None else next(((why, n) for q, t, why, n in reversed(self.skips) if t > now
                                                 and math.hypot(f[0] - q[0], f[1] - q[1])
                                                 <= (gr if why == "hover_miss" else SKIP_PX * k)), (None, 0))

    def _fight(self, rect, char, mobs):
        now, k = time.monotonic(), self._k(rect)
        self.skips = [x for x in self.skips if x[1] > now]
        self.ctx.state["guard_skip"] = lambda p: self.skipped(p, k)
        self.ctx.state["guard_better"] = lambda p: self._better(rect, char, p)
        self.ctx.state["guard_mark"] = self.mark_tick  # rc13.11.39 bosung: combat hovers the next ones while it fights
        self.ctx.state["guard_shift"] = self.ground_shift  # rc13.11.40 bosung2: the fight's own slide moves our ground
        self.ctx.state["guard_center"] = self._zc  # rc13.11.41 R: combat's detour round the group
        target, via, force, tries, t0 = None, "guard", False, 0, time.time()
        while True:
            ordered = [p for p, _d in order(mobs, char, TIE_PX * k, self._ring(k))]
            if target is None:
                # rc13.11.41 R (235529 t 359.49: the stuck one forced again 0.2 s after approach_stuck, left alive; e2e
                # g34: a member's box forced every beat): no forced drag - a skipped box waits out its skip
                # (zone_stuck_ban_sec / the hover-miss cap), the others are fought meanwhile
                free = [p for p in ordered if not self.skipped(p, k)]
                if not free:
                    return False
                for p in free[:TRY_N]:
                    target, n, skip_sec, skip_why = self._hover(p, rect, char, k)
                    tries += n
                    if target is not None:
                        break
                    if skip_why == "hover_miss" and self._on_body(p):
                        # rc13.11.41 Q: a box on a person's body with no attack cursor is that person (pet_skip_sec,
                        # followed, out of the zone count meanwhile: a member standing in the zone blocks no pull).
                        # rc13.11.42 bosung: only with its blue name read - else "body" (the zone stays busy body_hold_sec)
                        if self._blue_at(rect, p):
                            skip_sec, skip_why = getattr(self.scan, "pet_skip_sec", 10.0), "no_target"
                        else:
                            skip_sec, skip_why = getattr(self.scan, "body_hold_sec", 3.0), "body"
                    self._skip(p, k, skip_sec, skip_why, n)
                    if time.time() - t0 >= HOVER_MAX_SEC:
                        break
                if target is None:
                    return True  # hovered: next beat again
            self._pick_event(rect, char, mobs, ordered, target, via, force, tries, t0)
            # rc13.11.39 bosung: a mark is dragged at once whatever its distance ("kéo ngay"; a drag that does not walk
            # us hands over to the ground walk after DRAG_STILL_SEC - combat.drag_stall)
            self.combat._force_drag = force or via == "mark"
            try:
                self.combat.engage(target, rect, char)
            finally:
                self.combat._force_drag = False
            out = self.combat.last_outcome
            if self.state == TRAPPED:
                self.esc["move_t"] = time.monotonic()  # the attacker fought: the escape leg starts again
                return True
            c = self._zc(rect.w)
            # rc13.11.43 B4 (125250 t 262.1: 3 approach_stuck on monsters 255-370 px off behind the party while we stood
            # 0-96 px from the wizard): a stuck fight counts only while WE stand on the guard spot (leader_stop_px, HOME_PX
            # slack) or farther from its feet
            far = c is None or math.hypot(char[0] - c[0], char[1] - c[1]) > (self.scan.leader_stop_px - HOME_PX) * k
            if far and self.trap.note(out, self._rel(self.combat.last_anchor or target.local, k), self._pos(char),
                                      int(getattr(self.scan, "trap_stuck_n", 3)), TRAP_MOVE_PX * k, SKIP_PX * k):
                self._trapped(time.monotonic(), rect, char)
                return True
            if out in KILL_OUTCOMES:
                self.esc = None  # a kill ends a trap episode: a later trap gets its own clock
            if out in STUCK_OUTCOMES:
                # rc13.11.39 E1: a zone monster we could not reach is tried again soon (scan.zone_stuck_ban_sec)
                self._skip(self.combat.last_anchor or target.local, k,
                           getattr(self.scan, "no_hit_ban_sec", 2.0) if out == "no_hit"  # rc13.11.42 bosung2
                           else getattr(self.scan, "zone_stuck_ban_sec", None))
            if out not in KILL_OUTCOMES and out not in ("stopped", "town", "char_dead"):
                rel = self._rel(self.combat.last_anchor or target.local, k)
                if rel is not None:
                    self.left.append((time.monotonic() + ABANDON_SEC, rel, out))
            self._fresh_slide()
            self.dir = None  # the guard spot is on whatever side the fight left us
            self.clean_t, self.clean_n = None, 0
            self.ctx.state["next_after"] = "stuck" if out in STUCK_OUTCOMES else "fight"  # rc13.11.39 F: kill_next_by
            if out not in KILL_OUTCOMES or not self.ctx.running:
                return True
            # rc13.11.39 bosung: the lock died - mark #1 (proven while it fought) is dragged now, no hover
            rect = self.ctx.rect()
            char = self.ctx.char_pos(rect)
            k = self._k(rect)
            if self._zc(rect.w) is None:
                return True
            dead = self.combat.last_anchor or target.local  # the last detection may still hold its box
            mobs = [m for m in self.mobs(rect, char, getattr(self.tg, "last_monsters", None) or (), ())
                    if math.hypot(m[0][0] - dead[0], m[0][1] - dead[1]) > SKIP_PX * k]
            target = self._take_mark(rect, char, mobs)
            if target is None:
                return True
            via, force, tries, t0 = "mark", False, 0, time.time()

    def _pick_event(self, rect, char, mobs, ordered, target, via, force, tries, t0):
        k = self._k(rect)
        dist = lambda p: math.hypot(p[0] - char[0], p[1] - char[1])  # noqa: E731
        lead_d = dict(mobs)
        d = dist(target.local)
        c, f = self._zc(rect.w), foot(target.local, k)
        ld = math.hypot(f[0] - c[0], f[1] - c[1]) if c is not None else -1
        picked = min(ordered, key=lambda p: math.hypot(p[0] - target.local[0], p[1] - target.local[1]), default=None)
        # rc13.11.38: "leader_order" (was "priority") = nearer us, but farther from the leader: its turn comes later
        why = lambda p: self._skip_why(p, k) or "leader_order"  # noqa: E731
        alive = [x for p, x in mobs if self._skip_why(p, k) != "corpse"]
        ring = self._ring(k)
        self._event("target_pick", via=via, dist=round(d), nearest_dist=round(min([dist(p) for p in ordered] + [d])),
                    zone_n=len(mobs), forced=force, leader_dist=round(ld), hovers=tries,
                    # rc13.11.39 E4: inside the ring every one has the head's rank (leader_nearest = the one picked)
                    leader_nearest=round(ld if 0 <= ld <= ring else min(alive + [ld])),
                    # rc13.11.38: every zone box left before this one - hovered now or in an earlier beat (003310 hid the
                    # monsters left next to the wizard), nearer the leader or nearer us; hovers = its cursor reads
                    skipped=[{"dist": round(dist(p)), "lead": round(lead_d[p]), "why": why(p),
                              "hovers": self._skip_of(p, k)[1]} for p in ordered if p != picked
                             and (self._skip_why(p, k) or lead_d[p] < ld - 1 or dist(p) < d - 1)])
        self.tg.last_phase = {"detect_ms": 0, "probe_ms": round(1000 * (time.time() - t0)), "frame_t": t0,
                              "why": via, "start_t": t0, "end_t": time.time()}  # combat's engage_phase

    # -- marks (rc13.11.39 bosung)
    def _mark_drop(self, m, why):
        self.marks.remove(m)
        self._event("mark_drop", why=why, rel=[round(m["rel"][0]), round(m["rel"][1])],
                    age_ms=round(1000 * (time.time() - m["t"])))

    def _mark_sync(self, mobs, k, now, anchor=None):
        """Every mark to its box in ``mobs`` (feet off the leader's feet: the ground, our walk taken out) within
        PLAN_MATCH_PX; dropped: skipped (ban), on the lock (lock), unseen scan.lock_lost_sec (gone)."""
        for m in list(self.marks):
            best = None
            for p, d in mobs:
                q = self._rel(p, k)
                e = None if q is None else math.hypot(q[0] - m["rel"][0], q[1] - m["rel"][1])
                if e is not None and e <= PLAN_MATCH_PX * k and (best is None or e < best[0]):
                    best = (e, p, d, q)
            if best is not None:
                m.update(rel=best[3], p=best[1], d=best[2], seen=now, checked=False)
            ra = None if anchor is None else self._rel(anchor, k)  # the ground, not the screen (we may walk)
            if ra is not None and math.hypot(m["rel"][0] - ra[0], m["rel"][1] - ra[1]) <= SKIP_PX * k:
                self._mark_drop(m, "lock")  # it is the lock now
            elif self.skipped(m["p"], k):
                self._mark_drop(m, "ban")
            elif now - m["seen"] > (getattr(self.scan, "lock_lost_sec", 1.0) or 1.0):
                self._mark_drop(m, "gone")

    def mark_tick(self, rect, char, anchor):
        """Called by combat.engage every fight beat once the lock is dragged: keep the marks on their boxes, and every
        scan.mark_sec hover ONE box (no click): a mark whose box vanished (a corpse = dead), else the first of the order
        not proven under MARK_REFRESH_SEC. The mouse goes back to the chat drop (where the attack order let go)."""
        n = int(getattr(self.scan, "mark_n", 0) or 0)
        if n <= 0 or self.lead is None or self._zc(rect.w) is None or char is None:
            return
        now, k = time.time(), self._k(rect)
        hits = getattr(self.tg, "last_monsters", None) or ()
        mobs = [m for m in self.mobs(rect, char, hits, ())
                if math.hypot(m[0][0] - anchor[0], m[0][1] - anchor[1]) > SKIP_PX * k]
        self._mark_sync(mobs, k, now, anchor)
        if now - self.mark_t < getattr(self.scan, "mark_sec", 0.3):
            return
        want = [m for m in order(mobs, char, TIE_PX * k, self._ring(k)) if not self.skipped(m[0], k)][:n]
        if want:
            self.mark_cands = getattr(self, "mark_cands", 0) + 1  # rc13.11.40 K: mark_miss no_candidate vs hover failed
        self._mark_order(want, k, now)
        p, mark = None, None
        for m in self.marks:  # its box left the detection: dead (a corpse) or only missed?
            if m["seen"] < now and not m.get("checked"):
                p, mark = m["p"], m
                break
        if p is None:
            for q, _d in want:
                mk = self._mark_at(q)
                if mk is None or now - mk["t"] > MARK_REFRESH_SEC:
                    p, mark = q, mk
                    break
        if p is None:
            return
        self.mark_t = now
        pt = box = (int(p[0]), int(p[1]))
        if mark is not None and mark["seen"] < now:
            self._mark_gone(mark, pt, rect)
            return
        hit = self.tg.probe([pt], rect, spots=False)
        self.ctx.input.move(*self.combat._chat_drop(rect))
        seen = getattr(self.tg, "last_cursor", None)
        cur = self.ctx.cursors
        rec = self.ctx.recorder
        if rec:
            rec.count("mark_hover")
        if hit is not None:
            if mark is None:
                rel = self._rel(box, k)
                if rel is None:
                    return
                d = next((d for q, d in want if q == p), 0.0)
                mark = {"rel": rel, "p": box, "d": d, "seen": now}
                self.marks.append(mark)
                self.mark_tries = [x for x in self.mark_tries if math.hypot(x[0][0] - rel[0], x[0][1] - rel[1])
                                   > PLAN_MATCH_PX * k]
            mark.update(t=now, cursor=seen, checked=False)
            self._mark_order(want, k, now)
            return
        if seen is not None and getattr(cur, "is_corpse", lambda c: False)(seen):
            self._marks_near(box, k, "dead")
            self._skip(box, k, None, "corpse", 1)
            return
        if seen is not None and cur.is_attack(seen):  # a pet / a player under the attack cursor
            self._skip(box, k, getattr(self.scan, "pet_skip_sec", 10.0), "no_target", 1)
            self._marks_near(box, k, "ban")
            return
        if mark is not None and mark["seen"] < now:
            mark["checked"] = True  # only missed by the detector: lock_lost_sec decides
            return
        self.mark_fails = getattr(self, "mark_fails", 0) + 1  # rc13.11.40 K
        rel = self._rel(p, k)
        if rel is None:
            return
        old = next((x for x in self.mark_tries if math.hypot(x[0][0] - rel[0], x[0][1] - rel[1]) <= PLAN_MATCH_PX * k),
                   None)
        tries = (old[1] if old else 0) + 1
        self.mark_tries = [x for x in self.mark_tries if x is not old] + [(rel, tries)]
        if tries >= max(1, int(getattr(self.scan, "hover_tries", 3))):  # rc13.11.38: hover_tries, then the next one
            self._skip(p, k, MISS_SKIP_SEC, "hover_miss", tries)
            if mark is not None and mark in self.marks:
                self._mark_drop(mark, "ban")

    def _mark_gone(self, mark, pt, rect):
        """A mark's box left the detection: a corpse there = dead (the wizard / a member killed it), the attack cursor =
        only missed by the detector, else lock_lost_sec decides (gone)."""
        tg, cur = self.tg, self.ctx.cursors
        dead = getattr(tg, "_is_corpse_blob", lambda p: False)(pt)
        if not dead:
            self.ctx.input.move(*rect.to_screen(*pt))
            seen = tg._hash_after_hover()
            self.ctx.input.move(*self.combat._chat_drop(rect))
            dead = getattr(cur, "is_corpse", lambda c: False)(seen)
            if not dead and cur.is_attack(seen):
                mark["seen"] = time.time()
                return
        if dead:
            self._mark_drop(mark, "dead")
        else:
            mark["checked"] = True

    def _marks_near(self, pt, k, why):
        rel = self._rel(pt, k)
        for m in list(self.marks):
            if rel is not None and math.hypot(m["rel"][0] - rel[0], m["rel"][1] - rel[1]) <= PLAN_MATCH_PX * k:
                self._mark_drop(m, why)

    def _mark_at(self, p):
        return next((m for m in self.marks if tuple(m["p"]) == tuple(p)), None)

    def _mark_order(self, want, k, now):
        """The marks in the order's sequence. A new zone monster scan.leader_switch_px nearer the leader than mark #1
        (both not inside the leader ring) drops #1 (order); a mark the order no longer wants is dropped (order)."""
        if not self.marks:
            return
        rank = {tuple(p): i for i, (p, _d) in enumerate(want)}
        ring, m0 = self._ring(k), self.marks[0]
        if want and m0["seen"] >= now and tuple(m0["p"]) != tuple(want[0][0]):
            head_d, gap = want[0][1], getattr(self.scan, "leader_switch_px", 60) * k
            if m0["d"] - head_d > gap and not (m0["d"] <= ring and head_d <= ring):
                self._mark_drop(m0, "order")
        for m in list(self.marks):
            if m["seen"] >= now and tuple(m["p"]) not in rank:
                self._mark_drop(m, "order")
        self.marks.sort(key=lambda m: rank.get(tuple(m["p"]), len(rank)))

    def _take_mark(self, rect, char, mobs):
        """The lock died: the first mark whose box is in the newest detection and whose proof is under PLAN_FRESH_SEC ->
        its Target (event mark_take {rank, age_ms, ms: from the death}), else event mark_miss {why} and None."""
        if int(getattr(self.scan, "mark_n", 0) or 0) <= 0:
            return None
        now, k = time.time(), self._k(rect)
        self._mark_sync(mobs, k, now)
        death = self.ctx.state.get("death")
        ms = round(1000 * (now - death[0])) if death else None
        head = next((x for x in order(mobs, char, TIE_PX * k, self._ring(k)) if not self.skipped(x[0], k)), None)
        if head is not None and self.marks and self._mark_at(head[0]) is None:
            m0, ring = self.marks[0], self._ring(k)
            if m0["d"] - head[1] > TIE_PX * k and not (m0["d"] <= ring and head[1] <= ring):
                self._event("mark_miss", why="order", lead=round(head[1]), mark_lead=round(m0["d"]))
                return None  # a monster nearer the leader than every mark (the lock not dead after all?): hover it
        for i, m in enumerate(list(self.marks)):
            why = ("gone" if m["seen"] < now else "stale" if now - m["t"] > PLAN_FRESH_SEC
                   else "ban" if self.skipped(m["p"], k) else None)
            if why:
                self._event("mark_miss", why=why, rank=i + 1, age_ms=round(1000 * (now - m["t"])))
                continue
            self.marks.remove(m)
            p = (int(m["p"][0]), int(m["p"][1]))
            self.tg.confirmed = (p, m["t"], m.get("cursor"))  # combat drags it without a cursor read (CONFIRM_FRESH_SEC)
            self._event("mark_take", rank=i + 1, age_ms=round(1000 * (now - m["t"])), ms=ms, point=list(p))
            return Target(p[0], p[1], *rect.to_screen(*p))
        # rc13.11.40 K (220627: 30 mark_miss all "none"): why no mark was there to take
        fails, cands = getattr(self, "mark_fails", 0), getattr(self, "mark_cands", 0)
        self.mark_fails = self.mark_cands = 0
        if self.marks:
            why = "stale"
        elif fails:
            why = "no_mark_hover_failed"
        else:
            why = "no_candidate"
        self._event("mark_miss", why=why, zone_n=len(mobs), hover_fails=fails, candidate_beats=cands)
        return None

    def _better(self, rect, char, p):
        """combat asks before the first hit: a zone monster scan.leader_switch_px nearer the leader than the lock ``p``
        (the newest detection) -> its box, else None."""
        k = self._k(rect)
        c = self._zc(rect.w)
        if c is None:
            return None
        f = foot(p, k)
        lock_us = math.hypot(p[0] - char[0], p[1] - char[1])
        # rc13.11.41 bosung3 (005234 t 626.27: to a monster farther from us, then 4.3 s of walking): never farther from US
        mobs = [m for m in self.mobs(rect, char, getattr(self.tg, "last_monsters", None) or (), ())
                if math.hypot(m[0][0] - p[0], m[0][1] - p[1]) > SKIP_PX * k and not self.skipped(m[0], k)
                and math.hypot(m[0][0] - char[0], m[0][1] - char[1]) <= lock_us]
        q = better_lock(math.hypot(f[0] - c[0], f[1] - c[1]), mobs, getattr(self.scan, "leader_switch_px", 60) * k,
                        self._ring(k))
        if q is None:
            return None
        hit = self.tg.probe([q], rect)  # one hover: a member's / a player's box is no monster (e2e ab chained on them)
        if hit is None:
            self._skip(q, k)
            return None
        return hit.local

    def _abandoned(self, now, hits, k):
        """rc13.11.36: a lock left alive ABANDON_SEC ago with a box still within ABANDON_PX of its spot (feet off the
        leader's feet; shortcut: wrong while the leader walks, a standing leader is the guard case) = abandoned_alive."""
        due = [x for x in self.left if x[0] <= now]
        if not due:
            return
        self.left = [x for x in self.left if x[0] > now]
        rec = self.ctx.recorder
        for _t, rel, out in due:
            near = [p for p in hits if (q := self._rel(p, k)) is not None
                    and math.hypot(q[0] - rel[0], q[1] - rel[1]) <= ABANDON_PX * k]
            if near and rec:
                rec.count("abandoned_alive")
                rec.count(f"abandoned_alive:{out}")
                self._event("abandoned_alive", outcome=out, rel=[round(rel[0]), round(rel[1])])

    # -- PULL
    def _pull_target(self, rect, hits, dies):
        """The box nearest the leader outside the zone, inside the pull frame."""
        from .pull_trip import in_lead_view
        k = self._k(rect)
        c = self._zc(rect.w)
        r = self.scan.pull_zone_px * k
        skip = self._skip_box(rect, dies)
        out = [p for p in hits if not skip(p)
               and math.hypot(foot(p, k)[0] - c[0], foot(p, k)[1] - c[1]) > r
               and in_lead_view(p, c, rect.w, self.scan.pull_view_pct)]
        return min(out, key=lambda p: math.hypot(foot(p, k)[0] - c[0], foot(p, k)[1] - c[1])) if out else None

    def _trip(self, rect, char, target, clean_s=None):
        """OUT to lure_aggro_px of the target, STAND lure_show_sec, BACK to the guard spot - always."""
        sc, k, rec = self.scan, self._k(rect), self.ctx.recorder
        t0 = time.monotonic()
        c = self._zc(rect.w)
        rel = (target[0] - c[0], target[1] - c[1])  # the target relative to the leader's feet (the ground moves both)
        seen = getattr(self.lead, "_feet_t", None)
        self._set(PULL, "zone_clean", clean_frames=self.clean_n, clean_s=round(clean_s or 0.0, 2),
                  leader_seen_s=round(self.lead.clock() - seen[1], 2) if seen else None)
        # rc13.11.42 bosung (3): what the zone held when it read clean - every box in it and why each was left out
        zr = sc.pull_zone_px * k
        inz = [p for p in getattr(self, "_last_hits", None) or () if not in_self(p, char)
               and math.hypot(foot(p, k)[0] - c[0], foot(p, k)[1] - c[1]) <= zr]
        dies = getattr(self, "_last_dies", None) or ()
        skip = self._skip_box(rect, dies, players=False)
        self._event("pull_out", targeted=True, target=[round(target[0]), round(target[1])],
                    dist=round(math.hypot(target[0] - char[0], target[1] - char[1])), zone_n=len(inz),
                    clean_s=round(clean_s or 0.0, 2), clean_need=self._clean_need(),
                    skipped=[{"p": [round(p[0]), round(p[1])], "why": self._skip_why(p, k) or
                              ("crown_or_corpse" if skip(p) else "none")} for p in inz])
        self.ctx.state["pull_trip"] = True
        why, phase, show_t, followers = None, "out", None, 0
        lost, end, best = 0, None, None
        out_ref = (self.slide.pos, t0)  # rc13.11.39 H: our ground position on the way out, and since when
        try:
            while self.ctx.running:
                poll_escape(self.ctx)
                if self.s.health.check_death(rect):  # heals / potions on the way; dead / town = the beat stops
                    why = end = "health"
                    break
                now = time.monotonic()
                frame, hits, dies, _ms = self._detect(rect, char)
                sh = self.slide.update(frame)
                c = self._zc(rect.w)
                if c is None:
                    why, end = why or "crown_lost", "crown_lost"
                    break
                mobs = self.mobs(rect, char, hits, dies)
                tgt = (c[0] + rel[0], c[1] + rel[1])
                self._record(rect, char, frame, hits, dies, mobs, lock=tgt)
                if phase != "back":
                    lhp = self._leader_hp()
                    if mobs:
                        why = "zone_mob"
                    elif lhp is not None and lhp < sc.pull_abort_leader_hp:
                        why = "leader_hp"
                    elif now - t0 >= sc.lure_max_sec:
                        why = "timeout"
                    elif phase == "out" and self._out_stuck(out_ref, now, k):
                        # rc13.11.39 H (122124 t 299-305.5: stood 6.5 s on the way out, home 342 px off = leader_far)
                        why = "out_stuck"
                    if why:
                        phase = "back"
                        if why == "zone_mob" and now - t0 < QUICK_BACK_SEC:
                            self._raise_clean(now - t0)
                        elif why != "zone_mob" and getattr(self, "clean_need", None) is not None:
                            self.clean_need = None  # a trip that went out right: the setting again
                if phase == "out":
                    near = [p for p in hits if math.hypot(p[0] - tgt[0], p[1] - tgt[1]) <= TRACK_PX * k]
                    pos = self.slide.pos
                    if sh is None or math.hypot(pos[0] - out_ref[0][0], pos[1] - out_ref[0][1]) > OUT_STUCK_PX * k:
                        out_ref = (pos, now)
                    if near:
                        p = min(near, key=lambda q: math.hypot(q[0] - tgt[0], q[1] - tgt[1]))
                        rel, tgt, lost = (p[0] - c[0], p[1] - c[1]), p, 0
                    else:
                        lost += 1
                    d = math.hypot(tgt[0] - char[0], tgt[1] - char[1])
                    if d <= (sc.lure_aggro_px + LURE_TOL_PX) * k or lost >= 3:
                        phase, show_t = "show", now
                        self._event("lure_reach", dist=round(d), s=round(now - t0, 1), lost=lost >= 3)
                    else:  # a click lure_aggro_px short of it: the walk stops there, never on the monster (no attack)
                        short = (d - sc.lure_aggro_px * k) / d
                        self.walk(rect, char, (char[0] + (tgt[0] - char[0]) * short,
                                               char[1] + (tgt[1] - char[1]) * short), "pull_trip")
                elif phase == "show":
                    if now - show_t >= sc.lure_show_sec:
                        phase, why = "back", "shown"
                if phase == "back":
                    if self._back_t is None:
                        self._back_t = now
                        self._event("pull_back", why=why, following=0)
                    spot = self.spot(rect, char)
                    err = math.hypot(spot[0] - char[0], spot[1] - char[1])
                    if err <= HOME_PX * k:  # home: what stands next to us came with us
                        followers = sum(1 for p in hits
                                        if not in_self(p, char)
                                        and math.hypot(p[0] - char[0], p[1] - char[1]) <= FOLLOWER_PX * k)
                        end = "home"
                        break
                    if back_end(mobs, char, c, sc.pull_zone_px * k):  # rc13.11.36: we stand in the zone - fight
                        end = "zone_fight"
                        break
                    if best is None or err < best[0] - BACK_STUCK_PX * k:
                        best = (err, now)
                    elif now - best[1] >= BACK_STUCK_SEC:  # rc13.11.36: a monster in the way: CLEAR takes over
                        end = "no_progress"
                        break
                    if now - t0 >= sc.lure_max_sec + OVERRUN_SEC:
                        why, end = "overrun", "overrun"
                        break
                    self.walk(rect, char, spot, "pull_trip")
                self.ctx.sleep(READ_SEC)
        finally:
            self._back_t = None
            self.ctx.state["pull_trip"] = False
            self._fresh_slide()
        end = end or "stopped"  # the hunt stopped on the way
        spot = self.spot(rect, char)
        err = math.hypot(spot[0] - char[0], spot[1] - char[1]) if spot else None
        s = round(time.monotonic() - t0, 1)
        # rc13.11.36: a trip cut short for a fight is not "home" - home_err_px only for one that walked back to the spot
        # (end home / overrun); err_px = where it stopped (CLEAR walks home after the fight)
        self._event("pull_home", home_err_px=round(err) if err is not None and end in ("home", "overrun") else None,
                    err_px=round(err) if err is not None else None, end=end, following=followers, s=s)
        if why == "out_stuck":
            followers = 0
        self.pending = {"t": time.monotonic(), "followers": followers, "s": s, "back_why": why}
        self.ctx.state["next_after"] = "pull"  # rc13.11.39 F: kill_next_by
        self._set(CLEAR, "home")
        self.clean_t, self.clean_n = None, 0
        if rec:
            rec.count("pull_trips_n")

    def _raise_clean(self, after):
        """rc13.11.42 bosung (2): turned back for a zone monster QUICK_BACK_SEC after leaving = pull_clean_sec x 2 (<= 4 s)."""
        old = self._clean_need()
        new = max(old, min(CLEAN_RAISE_MAX_SEC, old * 2 if old > 0 else 0.5))
        if new != old:
            self.clean_need = new
            self._event("pull_clean_raise", frm=old, to=new, after_s=round(after, 2))

    def _out_stuck(self, ref, now, k):
        """rc13.11.39 H: the ground has not slid OUT_STUCK_PX since ref for scan.pull_out_stuck_sec."""
        pos = self.slide.pos
        return (math.hypot(pos[0] - ref[0][0], pos[1] - ref[0][1]) <= OUT_STUCK_PX * k
                and now - ref[1] >= getattr(self.scan, "pull_out_stuck_sec", 1.5))

    def flush(self):
        """The hunt stops: the trip waiting for its followers is written now."""
        if self.esc is not None:
            self._trap_time(time.monotonic())
        if self.pending is not None:
            self._after_home(self.pending["t"] + AFTER_HOME_SEC, [])

    def _after_home(self, now, mobs):
        """AFTER_HOME_SEC after a trip: the monsters that came into the zone count as followers -> event pull_trip,
        the empty-trip streak / pause."""
        p = self.pending
        if p is None:
            return
        if p["back_why"] != "out_stuck":  # rc13.11.39 H: a trip stuck on the way out is empty whatever walks in
            p["followers"] = max(p["followers"], len(mobs))
        if now - p["t"] < AFTER_HOME_SEC:
            return
        self.pending = None
        self._event("pull_trip", s=p["s"], followers=p["followers"], followers_out=p["followers"],
                    back_why=p["back_why"])
        rec = self.ctx.recorder
        if rec:
            rec.count("pull_followers", p["followers"])
        self.empty = 0 if p["followers"] else self.empty + 1
        if self.empty >= self.scan.pull_empty_stop:
            self.empty = 0
            self.pause_until = now + self.scan.pull_pause_sec
            self.ctx.state["lure_paused_until"] = time.time() + self.scan.pull_pause_sec
            self._event("pull_paused", s=self.scan.pull_pause_sec)

    # -- TRAPPED (rc13.11.42)
    def _pos(self, char):
        """Our position on the ground (screen less the slide): fixed while we stand, moves with our walk."""
        pos = self.slide.pos
        return (char[0] - pos[0], char[1] - pos[1])

    def _trail_note(self, now, char, k):
        sec = getattr(self.scan, "trap_trail_sec", 30.0)
        p = self._pos(char)
        if not self.trail or math.hypot(p[0] - self.trail[-1][1][0], p[1] - self.trail[-1][1][1]) >= TRAIL_STEP_PX * k:
            self.trail.append((now, p))
        self.trail = [x for x in self.trail if now - x[0] <= sec]

    def _trail_back(self, pos, k):
        """The trail newest -> oldest in legs >= ESC_LEG_PX, until trap_probe_px x ESC_OUT_SHARE from ``pos``."""
        out, last = [], pos
        far = self.scan.trap_probe_px * k * ESC_OUT_SHARE
        for _t, q in reversed(self.trail):
            if math.hypot(q[0] - last[0], q[1] - last[1]) >= ESC_LEG_PX * k:
                out.append(q)
                last = q
                if math.hypot(q[0] - pos[0], q[1] - pos[1]) >= far:
                    return out
        if self.trail and out and self.trail[0][1] != last:
            out.append(self.trail[0][1])  # the oldest point, a short last leg
        return out

    def _trapped(self, now, rect, char):
        k, pos = self._k(rect), self._pos(char)
        n, spots = self.trap.n, len(self.trap.spots)
        self.trap.reset()
        goals = self._trail_back(pos, k)
        e = self.esc
        # the same spot again before the last escape's clock ran out (no kill since) = one episode, one clock
        t0 = e["t0"] if e is not None and e.get("free_t") and now - e["t0"] < self.scan.trap_escape_max_sec else now
        self.esc = {"t0": t0, "start": now, "pos0": pos, "goals": goals, "mode": "trail" if goals else "dir",
                    "dirs": 0, "leg_from": pos, "move_pos": pos, "move_t": now, "goal": goals[0] if goals else None}
        if not goals:
            self._next_dir(rect, char)
        rec = self.ctx.recorder
        if rec:
            rec.count("self_trapped")
        self._event("self_trapped", n=n, monsters=spots, trail=len(goals), mode=self.esc["mode"],
                    pos=[round(pos[0]), round(pos[1])])
        self.ctx.log(f"WARNING: self_trapped - {n} stuck fights on {spots} monsters, we did not move: escaping "
                     f"({'trail ' + str(len(goals)) + ' legs' if goals else '8 directions'})")
        self._set(TRAPPED, "self_trapped")
        self.ctx.state["next_after"] = "stuck"
        self.last_click = None

    def _next_dir(self, rect, char):
        """The next of the 8 probe directions, the leader's way first, then +-45, +-90 ..."""
        e, k = self.esc, self._k(rect)
        c = self._zc(rect.w) or char
        base = math.atan2(c[1] - char[1], c[0] - char[0]) if c != char else -math.pi / 2
        i = e["dirs"] % 8
        e["dirs"] += 1
        a = base + math.radians(45 * ((i + 1) // 2) * (1 if i % 2 else -1))
        pos = self._pos(char)
        r = self.scan.trap_probe_px * k
        e["mode"], e["leg_from"] = "dir", pos
        e["goal"] = (pos[0] + r * math.cos(a), pos[1] + r * math.sin(a))

    def _escape(self, now, rect, char, hits):
        e, k, sc = self.esc, self._k(rect), self.scan
        if now - e["t0"] >= sc.trap_escape_max_sec:
            return self._trap_stop(now)
        if self.ctx.state.get("hp_falling"):  # the one hitting us within melee_reach_px is fought, no other
            reach = (getattr(sc, "melee_reach_px", 110) or 110) * k
            near = [p for p in hits if not in_self(p, char)
                    and math.hypot(foot(p, k)[0] - char[0], foot(p, k)[1] - char[1]) <= reach]
            if near:
                p = min(near, key=lambda q: math.hypot(q[0] - char[0], q[1] - char[1]))
                self._fight(rect, char, [(p, 0.0)])
                return True
        pos = self._pos(char)
        if math.hypot(pos[0] - e["move_pos"][0], pos[1] - e["move_pos"][1]) > ESC_MOVE_PX * k:
            e["move_pos"], e["move_t"] = pos, now
        # out = trap_probe_px from where we were stuck (a leg that only crosses the trap's own cell is no way out)
        out = math.hypot(pos[0] - e["pos0"][0], pos[1] - e["pos0"][1]) >= sc.trap_probe_px * k
        c = self._zc(rect.w)
        if e["mode"] == "lead":  # on toward the leader's feet, round a wall when the minimap shows one
            if c is None or math.hypot(c[0] - char[0], c[1] - char[1]) <= (sc.leader_stop_px + HOME_PX) * k:
                if out:
                    return self._trap_free(now, "leader")
                return self._leg_fail(now, rect, char, pos)
            how, wp = self.tg.route(c) if callable(getattr(self.tg, "route", None)) else (None, None)
            to = wp if how == "detour" and wp is not None else c
            e["goal"] = (to[0] - self.slide.pos[0], to[1] - self.slide.pos[1])
        goal = e["goal"]
        if math.hypot(goal[0] - pos[0], goal[1] - pos[1]) <= HOME_PX * k:
            if e["mode"] == "trail":
                e["goals"].pop(0)
                if not e["goals"]:
                    if out:
                        return self._trap_free(now, "trail")
                    return self._leg_fail(now, rect, char, pos)
                e["goal"] = e["goals"][0]
            elif e["mode"] == "dir":
                e["mode"] = "lead"
            e["move_t"] = now
        elif now - e["move_t"] >= ESC_STILL_SEC:  # this leg does not move us
            moved = math.hypot(pos[0] - e["leg_from"][0], pos[1] - e["leg_from"][1])
            if e["mode"] == "lead" and out:
                return self._trap_free(now, "lead_stop")  # out of the trap already, the beat takes over
            if e["mode"] == "dir" and moved >= sc.trap_probe_px * k * ESC_DIR_SHARE:
                e["mode"] = "lead"
                e["move_t"] = now
            else:
                return self._leg_fail(now, rect, char, pos)
        g = e["goal"]
        self.walk(rect, char, (g[0] + self.slide.pos[0], g[1] + self.slide.pos[1]), "escape")
        return True

    def _leg_fail(self, now, rect, char, pos):
        e = self.esc
        moved = math.hypot(pos[0] - e["leg_from"][0], pos[1] - e["leg_from"][1])
        self._event("trap_leg_fail", mode=e["mode"], moved=round(moved), dirs=e["dirs"])
        self._next_dir(rect, char)
        e["move_t"], self.last_click = now, None
        return True

    def _trap_time(self, now):
        rec = self.ctx.recorder
        if rec and self.esc is not None and not self.esc.get("free_t"):
            rec.count("trapped_ms", round(1000 * (now - self.esc["start"])))

    def _trap_free(self, now, via):
        e = self.esc
        pos = self._pos(self._char) if self._char else e["pos0"]
        self._trap_time(now)
        e["free_t"] = now
        self._event("trap_free", via=via, s=round(now - e["start"], 1),
                    moved=round(math.hypot(pos[0] - e["pos0"][0], pos[1] - e["pos0"][1])))
        self.dir, self.last_click = None, None  # a guard spot with a way to the leader (spot)
        self._set(CLEAR, "trap_free")
        return True

    def _trap_stop(self, now):
        e = self.esc
        s = round(now - e["t0"])
        self._trap_time(now)
        e["free_t"] = now
        self._event("trap_stop", s=s, mode=e["mode"], dirs=e["dirs"])
        self.ctx.state["self_trapped_stop"] = s
        self.ctx.log(f"WARNING: self_trapped - still stuck after {s} s of escape: the hunt stops, move the character out")
        beep(False)
        self.ctx.request_stop()
        return True
