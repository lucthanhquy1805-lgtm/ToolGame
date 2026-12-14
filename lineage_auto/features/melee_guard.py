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
"""
import math
import time

from ..vision import exp_watch
from ..vision.drift import Slide
from ..vision.geometry import play_max_radius
from ..winapi.hotkeys import poll_escape
from .combat import KILL_OUTCOMES
from .leader import MOB_FOOT_DY
from .targeting import in_self

CLEAR, PULL, FOLLOW = "clear", "pull", "follow"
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
UPPER_PX = 18  # the upper half of a box (where 5 of the 003310 retries found the sword)
NEWEST_PX = 60  # the same box in the newest detection
HOVER_MAX_SEC = 1.0  # a beat's hovers: then the next beat (HP, a new picture) goes on with the others
IDLE_LOG_SEC = 5.0
STUCK_OUTCOMES = ("approach_stuck", "unreachable", "wall", "no_progress", "no_sword_lock", "lost")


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


def order(mobs, char, tie_px=TIE_PX):
    """rc13.11.36 (user: "next, the monster pressing closest on the leader"): nearest the leader's feet first (the d of
    zone_mobs); of the ones within ``tie_px`` of the head, the nearest to us."""
    rest, out = sorted(mobs, key=lambda m: m[1]), []
    while rest:
        near = [m for m in rest if m[1] <= rest[0][1] + tie_px]
        m = min(near, key=lambda m: math.hypot(m[0][0] - char[0], m[0][1] - char[1]))
        out.append(m)
        rest.remove(m)
    return out


def better_lock(lock_d, mobs, switch_px):
    """rc13.11.36: before the first hit, a zone monster ``switch_px`` nearer the leader than the lock (``lock_d`` its
    feet to the leader's) -> its box, else None."""
    best = min(mobs, key=lambda m: m[1], default=None)
    return best[0] if best is not None and best[1] <= lock_d - switch_px else None


def back_end(mobs, char, center, r):
    """rc13.11.36: the walk BACK of a trip ends for CLEAR when a monster is in the zone and we stand in it (our point
    within ``r`` of the leader's feet) -> "zone_fight", else None. Pure: tests/test_rc13_11_36.py replays it."""
    if mobs and center is not None and math.hypot(char[0] - center[0], char[1] - center[1]) <= r:
        return "zone_fight"
    return None


def decide(mobs, char, clean_s, may_pull, clean_need):
    """The CLEAR / PULL decision of one beat (pure: tests/test_rc13_11_35_replay.py runs it on real frames).
    -> ("fight", box) | ("pull", None) | ("stand", None)."""
    if mobs:
        return "fight", order(mobs, char)[0][0]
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
        self.last_click = None  # (ground goal, ground point clicked, ground pos when it last moved, when)
        self.left = []  # rc13.11.36: [(due, feet off the leader's, outcome)] locks left alive, checked ABANDON_SEC later

    # -- helpers
    @property
    def scan(self):
        return self.ctx.account.scan

    @property
    def lead(self):
        return getattr(self.tg, "leader", None)

    def active(self, rect, char=None):
        """A sword fighter (not a wizard) following a leader whose feet are known."""
        lead = self.lead
        if lead is None or not callable(getattr(lead, "sword", None)):
            return False
        on = lead.sword() and not lead.wizard() and lead.wanted()
        if on and lead.zone_center(rect.w) is None and char is not None:
            self._detect(rect, char)  # the newest detection reads the crown (the hunt's first beat)
        on = on and lead.zone_center(rect.w) is not None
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

    def _skip_box(self, rect, dies):
        """A member's body / the leader / a corpse: no monster."""
        k = self._k(rect)
        on_player = getattr(self.tg, "on_player", None)

        def skip(p):
            if any(math.hypot(p[0] - d[0], p[1] - d[1]) < 30 * k for d in dies or ()):
                return True
            return bool(callable(on_player) and on_player(p))
        return skip

    def mobs(self, rect, char, hits, dies):
        c = self.lead.zone_center(rect.w)
        return zone_mobs(hits, c, self.scan.pull_zone_px * self._k(rect), char, self._k(rect),
                         self._skip_box(rect, dies))

    def spot(self, rect, char):
        """The guard spot: leader_stop_px from the leader's feet on our side (the side we came in from)."""
        c = self.lead.zone_center(rect.w)
        if c is None:
            return None
        if self.dir is None:
            dx, dy = char[0] - c[0], char[1] - c[1]
            n = math.hypot(dx, dy)
            self.dir = (dx / n, dy / n) if n >= 1.0 else (0.0, 1.0)
        stop = self.scan.leader_stop_px * self._k(rect)
        return (c[0] + self.dir[0] * stop, c[1] + self.dir[1] * stop)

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
        q = self._clip(rect, char, p)
        self.ctx.input.click_at(*rect.to_screen(*q))
        self.ctx.note_walk(char, q, rect, reason=reason)
        self.click_t = now
        self.last_click = (g(p), g(q), pos, now)
        return True

    def _fresh_slide(self):
        """A fight / trip walked us with its own pictures: the next walk starts a new slide."""
        self.slide.prev, self.last_click = None, None

    def _record(self, rect, char, frame, hits, dies, mobs, lock=None):
        rec = self.ctx.recorder
        if not rec:
            return
        rec.begin_scan()
        k = self._k(rect)
        c = self.lead.zone_center(rect.w)
        inside = {p for p, _d in mobs}
        extra = self.tg._rec_extra()
        lead = self.lead
        extra["zone"] = {"c": [round(c[0], 1), round(c[1], 1)], "r": round(self.scan.pull_zone_px * k, 1),
                         "stop": round(self.scan.leader_stop_px * k, 1),
                         "crown": list(lead.point) if lead.point else None, "foot_dy": round(MOB_FOOT_DY * k, 1),
                         "guard": False, "lock": list(lock) if lock else None, "ky": 1.0, "state": self.state,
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
    def tick(self, rect, char):
        """One beat -> True when it acted (fought / walked)."""
        now = time.monotonic()
        frame, hits, dies, _ms = self._detect(rect, char)
        self.slide.update(frame)
        if self.lead.zone_center(rect.w) is None:
            return False
        mobs = self.mobs(rect, char, hits, dies)
        self._record(rect, char, frame, hits, dies, mobs)
        self._after_home(now, mobs)
        self._abandoned(now, hits, self._k(rect))
        self._clean(now, frame, mobs)
        k = self._k(rect)
        clean_s = None if self.clean_t is None else now - self.clean_t
        if mobs:
            self._set(CLEAR, "zone_mob")
            self.stand_t = None
            return self._fight(rect, char, mobs)
        spot = self.spot(rect, char)
        d = math.hypot(spot[0] - char[0], spot[1] - char[1])
        far = (self.scan.move_range or 0) * 20.0 * k
        home = d <= HOME_PX * k
        what, _ = decide(mobs, char, clean_s, home and self._may_pull(now), self.scan.pull_clean_sec)
        if what == "pull":  # from the guard spot only: the trip comes back to it
            target = self._pull_target(rect, hits, dies)
            if target is not None:
                self.stand_t = None
                self._trip(rect, char, target, clean_s)
                return True
        if not home:
            # FOLLOW past move_range steps, kept until the guard spot is reached
            self._set(FOLLOW if self.state == FOLLOW or d > far else CLEAR, "leader_far" if d > far else "home")
            self.stand_t = None
            return self.walk(rect, char, spot, "follow" if self.state == FOLLOW else "home")
        self._set(CLEAR, "home")
        self._idle(now, rect, char, hits, mobs, "stand" if not self.scan.melee_pull else
                   "pull_paused" if now < self.pause_until else "pull_wait" if self.pending or (clean_s or 0) <
                   self.scan.pull_clean_sec else "no_pull_target")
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
        c, f = self.lead.zone_center(), foot(p, k)
        return None if c is None else (f[0] - c[0], f[1] - c[1])

    def _skip(self, p, k, sec=None, why="wall_ban", hovers=0):
        rel = self._rel(p, k)
        if rel is not None:
            self.skips.append((rel, time.monotonic() + (self.scan.wall_ban_sec if sec is None else sec), why, hovers))

    def _hover(self, p, rect, char, k):
        """rc13.11.38: up to scan.hover_tries hovers of one zone box -> (Target or None, tries, s to skip it, why). A corpse
        cursor, or the sword on what is no target (a member, a wrong name), is no miss: not hovered again."""
        cur, n = self.ctx.cursors, max(1, int(getattr(self.scan, "hover_tries", 3)))
        is_corpse = getattr(cur, "is_corpse", lambda c: False)
        for i in range(n):
            if i:
                hits = self.tg._detect(rect, char, play_max_radius(rect.w, rect.h, char[0], char[1]), wait=0)[1]
                near = [q for q in hits if math.hypot(q[0] - p[0], q[1] - p[1]) <= NEWEST_PX * k and not in_self(q, char)]
                p = min(near, key=lambda q: math.hypot(q[0] - p[0], q[1] - p[1])) if near else p
            up = (int(p[0]), int(p[1] - UPPER_PX * k))
            target = self.tg.probe([p if i < 2 or in_self(up, char) else up], rect, spots=not i)
            if target is not None:
                return target, i + 1, 0.0, None
            seen = getattr(self.tg, "last_cursor", None)
            if seen is not None and (is_corpse(seen) or cur.is_attack(seen)):
                return None, i + 1, None, "corpse" if is_corpse(seen) else "no_target"
            if not self.ctx.running:
                break
        return None, n, MISS_SKIP_SEC, "hover_miss"

    def skipped(self, p, k=1.0):
        """A zone box skipped (walled in / no attack cursor) for wall_ban_sec - combat's walk switch asks too."""
        return self._skip_why(p, k) is not None

    def _skip_why(self, p, k=1.0):
        return self._skip_of(p, k)[0]

    def _skip_of(self, p, k=1.0):
        """(why, hovers) of the running skip of a box, (None, 0) without one."""
        now, f = time.monotonic(), self._rel(p, k)
        return (None, 0) if f is None else next(((why, n) for q, t, why, n in reversed(self.skips) if t > now
                                                 and math.hypot(f[0] - q[0], f[1] - q[1]) <= SKIP_PX * k), (None, 0))

    def _fight(self, rect, char, mobs):
        now, k = time.monotonic(), self._k(rect)
        self.skips = [x for x in self.skips if x[1] > now]
        self.ctx.state["guard_skip"] = lambda p: self.skipped(p, k)
        self.ctx.state["guard_better"] = lambda p: self._better(rect, char, p)
        ordered = [p for p, _d in order(mobs, char, TIE_PX * k)]
        free = [p for p in ordered if not self.skipped(p, k)]
        force = not free  # every one could not be reached: drag the first, the game finds the way
        target, t0, tries = None, time.time(), 0
        for p in (free or ordered)[:TRY_N]:
            target, n, skip_sec, skip_why = self._hover(p, rect, char, k)
            tries += n
            if target is not None:
                break
            self._skip(p, k, skip_sec, skip_why, n)
            if time.time() - t0 >= HOVER_MAX_SEC:
                break
        if target is None:
            return True  # hovered: next beat again
        dist = lambda p: math.hypot(p[0] - char[0], p[1] - char[1])  # noqa: E731
        lead_d = dict(mobs)
        d = dist(target.local)
        c, f = self.lead.zone_center(rect.w), foot(target.local, k)
        ld = math.hypot(f[0] - c[0], f[1] - c[1]) if c is not None else -1
        picked = min(ordered, key=lambda p: math.hypot(p[0] - target.local[0], p[1] - target.local[1]))
        # rc13.11.38: "leader_order" (was "priority") = nearer us, but farther from the leader: its turn comes later
        why = lambda p: self._skip_why(p, k) or "leader_order"  # noqa: E731
        alive = [x for p, x in mobs if self._skip_why(p, k) != "corpse"]
        self._event("target_pick", via="guard", dist=round(d), nearest_dist=round(min(dist(p) for p in ordered)),
                    zone_n=len(mobs), forced=force, leader_dist=round(ld), hovers=tries,
                    leader_nearest=round(min(alive + [ld])),
                    # rc13.11.38: every zone box left before this one - hovered now or in an earlier beat (003310 hid the
                    # monsters left next to the wizard), nearer the leader or nearer us; hovers = its cursor reads
                    skipped=[{"dist": round(dist(p)), "lead": round(lead_d[p]), "why": why(p),
                              "hovers": self._skip_of(p, k)[1]} for p in ordered if p != picked
                             and (self._skip_why(p, k) or lead_d[p] < ld - 1 or dist(p) < d - 1)])
        self.tg.last_phase = {"detect_ms": 0, "probe_ms": round(1000 * (time.time() - t0)), "frame_t": t0,
                              "why": "guard", "start_t": t0, "end_t": time.time()}  # combat's engage_phase
        self.combat._force_drag = force
        try:
            self.combat.engage(target, rect, char)
        finally:
            self.combat._force_drag = False
        out = self.combat.last_outcome
        if out in STUCK_OUTCOMES:
            self._skip(self.combat.last_anchor or target.local, k)
        if out not in KILL_OUTCOMES and out not in ("stopped", "town", "char_dead"):
            rel = self._rel(self.combat.last_anchor or target.local, k)
            if rel is not None:
                self.left.append((time.monotonic() + ABANDON_SEC, rel, out))
        self._fresh_slide()
        self.dir = None  # the guard spot is on whatever side the fight left us
        self.clean_t, self.clean_n = None, 0
        return True

    def _better(self, rect, char, p):
        """combat asks before the first hit: a zone monster scan.leader_switch_px nearer the leader than the lock ``p``
        (the newest detection) -> its box, else None."""
        k = self._k(rect)
        c = self.lead.zone_center(rect.w)
        if c is None:
            return None
        f = foot(p, k)
        mobs = [m for m in self.mobs(rect, char, getattr(self.tg, "last_monsters", None) or (), ())
                if math.hypot(m[0][0] - p[0], m[0][1] - p[1]) > SKIP_PX * k and not self.skipped(m[0], k)]
        q = better_lock(math.hypot(f[0] - c[0], f[1] - c[1]), mobs, getattr(self.scan, "leader_switch_px", 60) * k)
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
        c = self.lead.zone_center(rect.w)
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
        c = self.lead.zone_center(rect.w)
        rel = (target[0] - c[0], target[1] - c[1])  # the target relative to the leader's feet (the ground moves both)
        seen = getattr(self.lead, "_feet_t", None)
        self._set(PULL, "zone_clean", clean_frames=self.clean_n, clean_s=round(clean_s or 0.0, 2),
                  leader_seen_s=round(self.lead.clock() - seen[1], 2) if seen else None)
        self._event("pull_out", targeted=True, target=[round(target[0]), round(target[1])],
                    dist=round(math.hypot(target[0] - char[0], target[1] - char[1])))
        self.ctx.state["pull_trip"] = True
        why, phase, show_t, followers = None, "out", None, 0
        lost, end, best = 0, None, None
        try:
            while self.ctx.running:
                poll_escape(self.ctx)
                if self.s.health.check_death(rect):  # heals / potions on the way; dead / town = the beat stops
                    why = end = "health"
                    break
                now = time.monotonic()
                frame, hits, dies, _ms = self._detect(rect, char)
                self.slide.update(frame)
                c = self.lead.zone_center(rect.w)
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
                    if why:
                        phase = "back"
                if phase == "out":
                    near = [p for p in hits if math.hypot(p[0] - tgt[0], p[1] - tgt[1]) <= TRACK_PX * k]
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
        self.pending = {"t": time.monotonic(), "followers": followers, "s": s, "back_why": why}
        self._set(CLEAR, "home")
        self.clean_t, self.clean_n = None, 0
        if rec:
            rec.count("pull_trips_n")

    def flush(self):
        """The hunt stops: the trip waiting for its followers is written now."""
        if self.pending is not None:
            self._after_home(self.pending["t"] + AFTER_HOME_SEC, [])

    def _after_home(self, now, mobs):
        """AFTER_HOME_SEC after a trip: the monsters that came into the zone count as followers -> event pull_trip,
        the empty-trip streak / pause."""
        p = self.pending
        if p is None:
            return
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
