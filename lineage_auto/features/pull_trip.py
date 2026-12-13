"""rc13.11.20 / rc13.11.21 / rc13.11.26: the melee pull trip - a sword knight / prince guards the leader (the crown,
usually the wizard) and brings monsters to it. ``scan.melee_pull`` (off by default since rc13.11.21); a bow never pulls
(targeting.tank() is False for it). The lure trip (lure.py) and the one-monster tank pull (tank.Pull) are not used.

rc13.11.26 (user: "a stop distance of 200 px, but the pull went back to the old R - they fight each other"):
1. ONE distance: the guard spot = ``scan.leader_stop_px`` from the crown (LeaderHome.guard_point, the follow click aims
   at the same point); ``pull_r_px`` is only the hit radius round us at a far spot.
2. Boxes on screen first (session._tank_pull): within ``pull_zone_px`` of the leader = fought there; farther =
   a TARGETED trip (``target``): run there, one hit, back to the guard spot, the fight happens by the leader.
3. A free trip only with the screen clean ``pull_wait_sec``, standing on the guard spot, the group healed.
4. Out (rc13.11.27 lure, ``back_px`` = scan.pull_back_px): NO hit - walk toward the box seen (targeted) or a free walk
   of S steps (``Planner.choose``); a box within back_px of us = back at once ("near", event pull_near), it chases us
   into the zone. back_px 0 (tests only) = the rc13.11.26 hit trip: one drag per monster until M follow.
5. Aborts: HP < ``pull_abort_hp``, a burst (``burst_pct`` HP lost in BURST_SEC), the time cap, the leader moving /
   lost, a box in the leader's guard zone (guard), the crown near our screen's edge or past ``leash_px`` (leash).
6. Back (``Trip._back``): to the guard spot, stop within HOME_TOL_PX of the stop distance (pull_home home_err_px).
   Stuck (``STUCK_CLICKS`` clicks without a step) = the detour ladder +-45 / +-90 deg / back (pull_stuck / pull_detour).

``env`` (the session builds it, tests pass doubles): clock() sleep(s)->bool running() view()->(w, h) char() boxes()
leader()->(feet point or None, steps or None, unit screen direction to it or None) home()->(crown point or None, px to
the crown or None, px off the stop distance or None, guard spot or None) leader_moving() hp() following()
walked()->(steps, (dx, dy) screen px we moved or None) since the last call, or None; drag(point)->bool click(point)
event(kind, **data).
"""
import math
import random

from ..vision.drift import STEP_PX, iso_steps, steps_px
from ..vision.geometry import WALK_DIRECTIONS

# the leader's own screen at 1280x960 seen from its feet (char_anchor ~ (640, 395), the HUD at the bottom):
# half width / half height kept clear of the edges - a trip never goes where the wizard cannot see. Across it is
# also OUR screen's limit for its crown: party_screen.PANEL_X 130 drops a crown left of the party panel's edge
VIEW_HALF_W = 480
VIEW_DOWN = 230  # we go down: the leader's crown (party_screen.BAR_DY 137 over its feet) stays on our screen's top
VIEW_UP = 340  # we go up: its feet stay over the HUD, within the wizard's own half height (~360)
CLICK_PX = 160  # one walk click (exploration.WALK_PX)
CLICK_SEC = 0.7  # one click walked before the next (exploration.HOME_CLICK_SEC)
CLICK_STEPS = 2.0  # what one click walks when nothing measures it (context.CLICK_STEPS)
MOVED_STEPS = 0.5  # a click that walked less = no progress
STUCK_CLICKS = 2  # clicks in a row without progress = stuck
DETOURS = (1, -1, 2, -2, 4)  # walk-direction offsets: +45, -45, +90, -90 deg, straight back
DETOUR_CLICKS = 2  # clicks one detour gets
OUT_STUCK_MAX = 2  # stuck this often on the way out = this spot is the far point
BACK_MAX_SEC = 40.0  # the walk back gives up after this (session leader_return goes on)
HIT_SEC = 0.9  # after a drag: the game walks over and lands a hit, then the next box
HIT_RUN_SHARE = 0.6  # a hit monster runs to us: between two reads it may cover this share of its way ...
TRACK_FIT_PX = 25  # ... and stands within this of that line
EDGE_SLACK_PX = 20  # S 0: a free walk this close to the allowed screen's edge is there
SCENE_MATCH_PX = 120  # a box this close to where it was (we walked one drag's way) is the same one
HIT_SAME_PX = 25  # a box this close to a spot already dragged is that monster (a pack stands 30-40 px apart)
FAR_TICK = 0.2
LEADER_ABORT_HOLD_SEC = 1.0  # rc13.11.31 (hằng số nội bộ): the leader must stay off its spot this long
LEADER_LOST_SEC = 3.0
BOX_CLEAR_PX = 40  # a walk click this close to a box would land on the monster (= attack it)
HOME_TOL_PX = 30  # rc13.11.26: back on the guard spot = within this of the stop distance from the crown
BURST_SEC = 3.0  # rc13.11.26 C2: scan.pull_burst_pct HP lost within this = back at once
LEAD_TRACE_SEC = 0.5  # rc13.11.32: event pull_lead_read (crown on screen, our walk out, leader steps moved) this often
CROWN_EDGE_PX = 80  # rc13.11.26 C5: the leader's crown this close to our screen's edge = no farther out
HUD_TOP = 770  # the HUD's top at 1280x960 (the crown under it is off our play area)
DECAY = 0.9  # rc13.11.26 C4: the direction memory fades this much a trip
EXPLORE = 0.15  # ... and a random allowed way is tried this often
DIRS_FILE = "pull_dirs.json"  # ... saved next to the config (session), "Xoá trí nhớ hướng" deletes it
LEADER_CONE_DEG = 67.5  # a free walk never goes toward the leader (it would walk through the group)
FOLLOW_PX = 150  # targeting.FOLLOW_PX: a box this close to us may be following
CHASE_READS = 1  # ... kept its screen spot over this many walk clicks in a row (a trip is 3-6 clicks out)
MOVE_PX = 15  # a walk shorter than this proves nothing
CHASE_KEEP = 0.5  # a chaser's screen spot moved less than this share of our walk (a standing one: the whole walk)
HURT_PX = 80  # HP fell since the last read: boxes this close are attacking us
TRACK_PX = 70  # the target's next box is within this of where it should be after our walk
TRACK_LOST = 3  # reads without the target's box = it is gone, pick again
# rc13.11.30 lure trip (internal constants): a follower's distance to us grew less than this over a walk read ...
FOLLOW_TOL_PX = 15
LAG_PX = 220  # ... on the way back one farther than this lags (we wait scan.pull_follow_wait_sec at most)
LAG_TICK = 0.25
CROWN_LOST_READS = 2  # the crown missing on this many reads in a row = back (pull_leash crown_lost)
PASS_PX = 40  # a walk click lands this far past the target's feet (through it, never on it)
MIN_CLICK_PX = 20  # a frame-clipped click shorter than this = we stand at the frame's edge
LURE_WHY = {"hp": "hp", "burst": "hp", "timeout": "time", "guard": "guard"}
# rc13.11.33 D (hằng số nội bộ; 20261213_161941 t 74.5 / 5.6 / 325.7: the crown slid 1.4-1.8 x our measured walk with the
# leader standing = 3 false "leader_moving"): the crown's slide ALONG our walk is ours whatever its scale in
# [ODO_K_MIN, ODO_K_MAX] x our measured walk (the learned scale +- ODO_K_TOL once ODO_K_N trips measured it); only what
# is left (across our walk, or past that scale) is the leader's own walk
ODO_K_MIN, ODO_K_MAX = 0.7, 2.5
ODO_K_TOL = 0.35
ODO_K_N = 3
ODO_K_PERP_PX = 40  # a scale sample only when the crown moved at most this much across our walk
FOLLOW_HOME_READS = 3  # rc13.11.33 (11): a follower on the way back = its distance held this many reads in a row


def in_lead_view(p, feet, client_w=1280, pct=100):
    """rc13.11.30: screen point ``p`` inside the leader's own screen (VIEW_* round its FEET x pct %)."""
    k = client_w / 1280.0 * pct / 100.0
    dx, dy = p[0] - feet[0], p[1] - feet[1]
    return abs(dx) <= VIEW_HALF_W * k and (dy <= VIEW_DOWN * k if dy > 0 else -dy <= VIEW_UP * k)


def unit(idx):
    dx, dy = WALK_DIRECTIONS[idx % 8]
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def px_per_step(idx, client_w=1280):
    """Screen px one step covers along walk direction ``idx``."""
    return steps_px(1.0, *unit(idx), client_w)


def max_steps_vec(ux, uy, client_w=1280):
    """Steps along the unit screen direction (ux, uy) that keep us on the leader's screen and its crown on ours."""
    vert = VIEW_DOWN if uy > 0 else VIEW_UP
    lim = min(VIEW_HALF_W / abs(ux) if abs(ux) > 1e-9 else 1e9, vert / abs(uy) if abs(uy) > 1e-9 else 1e9)
    return int(lim * client_w / 1280.0 / steps_px(1.0, ux, uy, client_w))


def in_view(dx, dy, client_w=1280):
    """rc13.11.22 (S 0 = the whole screen): a screen offset from us the leader's screen still shows, and its crown
    ours (the party panel's side included: VIEW_HALF_W keeps it off PANEL_X), in px."""
    k = client_w / 1280.0
    return abs(dx) <= VIEW_HALF_W * k and (dy <= VIEW_DOWN * k if dy > 0 else -dy <= VIEW_UP * k)


def pull_room(view_pct, zone_px, ky, margin_px):
    """rc13.11.34 (3): px at 1280 the pull frame (VIEW_* x view_pct round the leader's feet) reaches past the zone + its
    exit margin on each side ({"h", "up", "down"}; the zone is an ellipse: zone / ky up and down). <= 0 = no room."""
    k, ky = view_pct / 100.0, max(1.0, float(ky))
    return {"h": round(VIEW_HALF_W * k - zone_px - margin_px), "up": round(VIEW_UP * k - zone_px / ky - margin_px),
            "down": round(VIEW_DOWN * k - zone_px / ky - margin_px)}


def view_px(ux, uy, client_w=1280):
    """Screen px along the unit direction (ux, uy) up to the edge of in_view."""
    k = client_w / 1280.0
    vert = VIEW_DOWN if uy > 0 else VIEW_UP
    return k * min(VIEW_HALF_W / abs(ux) if abs(ux) > 1e-9 else 1e9, vert / abs(uy) if abs(uy) > 1e-9 else 1e9)


def crown_kept(crown, spot, char, client_w=1280, client_h=960):
    """rc13.11.26 C5: standing at ``spot`` (screen now) keeps the leader's ``crown`` CROWN_EDGE_PX inside our screen
    (over the HUD) - else a fight / a pull there would lose the leader."""
    k = client_w / 1280.0
    x, y = crown[0] - (spot[0] - char[0]), crown[1] - (spot[1] - char[1])
    return CROWN_EDGE_PX * k < x < client_w - CROWN_EDGE_PX * k and CROWN_EDGE_PX * k < y < (HUD_TOP - CROWN_EDGE_PX) * k


def max_steps(idx, client_w=1280):
    return max_steps_vec(*unit(idx), client_w)


def nearest_dir(ux, uy):
    return max(range(8), key=lambda i: unit(i)[0] * ux + unit(i)[1] * uy)


def iso_px(a, b):
    return math.hypot(a[0] - b[0], 2 * (a[1] - b[1]))


class Planner:
    """Which way a free walk goes (no monster seen); kept by the session across trips. rc13.11.26 C4: ``mem`` = per
    direction [monsters met, stuck] fading DECAY a trip (session saves it per hunt map / minimap cell)."""

    def __init__(self, mem=None, explore=EXPLORE, rng=None):
        self.bad = [0] * 8  # trips from that way that came back short / stuck, minus the good ones
        self.last = -1
        self.mem = mem if mem is not None else [[0.0, 0.0] for _ in range(8)]
        self.explore, self.rng = explore, rng or random.Random()

    def choose(self, scores=None, to_leader=None, steps=0, client_w=1280):
        """A direction index: not toward the leader, the whole S on the leader's screen, minimap-clear, the fewest bad
        trips, the remembered monsters minus the stuck ones, the best exploration score, then the next one round;
        EXPLORE of the time a random one of the allowed ways."""
        scores = scores or {}

        def key(i):
            score, clear = scores.get(i, (0.0, None))
            toward = False
            if to_leader is not None:
                ux, uy = unit(i)
                toward = ux * to_leader[0] + uy * to_leader[1] > math.cos(math.radians(LEADER_CONE_DEG))
            return (toward, max_steps(i, client_w) < steps, clear is False, self.bad[i],
                    -round(self.mem[i][0] - 2 * self.mem[i][1], 1), -score, (i - self.last - 1) % 8)
        ranked = sorted(range(8), key=key)
        allowed = [i for i in ranked if key(i)[:3] == key(ranked[0])[:3]]
        known = any(m[0] or m[1] for m in self.mem)  # nothing remembered yet: the round robin explores already
        self.last = (self.rng.choice(allowed) if known and len(allowed) > 1 and self.rng.random() < self.explore
                     else ranked[0])
        return self.last

    def result(self, idx, good, mobs=0, stuck=0):
        self.bad[idx] = max(0, self.bad[idx] - 1) if good else self.bad[idx] + 1
        for m in self.mem:
            m[0], m[1] = m[0] * DECAY, m[1] * DECAY
        self.mem[idx][0] += mobs
        self.mem[idx][1] += stuck


class Trip:
    def __init__(self, env, r_px, steps, mobs, far_sec, abort_hp, max_sec, step=False, guard_px=None, target=None,
                 burst_pct=0, leash_px=0, back_px=0, lure=False, view_pct=0, follow_wait_sec=0.0, cluster_px=0,
                 wall_penalty=0.0, reaim_sec=None, leader_abort_steps=0.0, abort_zone=True, abort_leader_hp=0,
                 follow_tol_px=FOLLOW_TOL_PX, aggro_px=0, show_sec=0.0, odo=None, target_name=None):
        self.env = env
        # rc13.11.33 (10): a fightable monster in the leader's zone (abort_zone) / the leader's party bar under
        # abort_leader_hp % = back at once (event pull_abort_leader); (11) follow_tol_px = scan.follow_track_px;
        # E: a lure walks to aggro_px of its target and stands show_sec (lure_reach / lure_no_aggro); D: ``odo`` =
        # the session's {"k": learned crown-slide scale or None, "samples": [...]} shared by every trip
        self.abort_zone, self.abort_leader_hp, self.follow_tol = abort_zone, abort_leader_hp, follow_tol_px
        self.aggro_px, self.show_sec, self.target_name = aggro_px, show_sec, target_name
        self.odo = odo if odo is not None else {"k": None, "samples": []}
        self._c0 = self._o0 = None
        self._res, self._k_now = (0.0, 0.0), None
        self.aggro = None  # E2: the lure target came at us (True) / not (False) / never reached (None)
        self.followers_home = 0
        # rc13.11.31 (231455: both trips back "leader_moving" after 2 / 3.4 s, the leader standing - the odometry crown
        # jumped while WE walked): the leader left its spot when crown + our own walk (out_vec) moved this many iso
        # steps from where it stood at the start, for LEADER_ABORT_HOLD_SEC. 0 = the old env.leader_moving() rule.
        self.leader_abort_steps, self._lw0, self._lmove_t = leader_abort_steps, None, None
        # rc13.11.30 (user: "walk close and they attack and follow - no hit needed"): lure = never a drag, count the
        # monsters following us, back once ``mobs`` follow / at the leader's view frame (view_pct % of VIEW_* round
        # its feet) / the time cap / HP / the crown lost / the leader moving; wait follow_wait_sec for a lagging one
        self.lure, self.view_pct, self.follow_wait = lure, view_pct, follow_wait_sec
        self.cluster_px, self.wall_penalty, self.reaim_sec = cluster_px, wall_penalty, reaim_sec
        self._feet, self._crown_miss, self.following_now = None, 0, 0
        # rc13.11.27 (user: "walk to find monsters, hit nothing, a monster coming near = back to the leader"): back_px > 0
        # = a lure trip - no drag at all, a box within back_px of us (outside the guard zone) turns it home ("near")
        self.back_px = back_px
        # rc13.11.26: the leader's guard zone (px round its feet: fought there, not pulled), a targeted trip (a box seen
        # outside it: one hit, back), the burst / leash aborts
        self.guard_px, self.targeted = guard_px if guard_px is not None else r_px, target is not None
        self.burst_pct, self.leash_px, self._hp_hist = burst_pct, leash_px, []
        self._lead_pts = []
        self.mine = []  # the monsters hit / chasing us, followed read to read (never dragged again)
        # rc13.11.25 "săn theo bước" (user: not a pull - walk the set distance, all of it, no fight, back to the leader,
        # then attack): no target, no hit, no early turn for chasers / a box by the leader; only HP / the leader moving
        # or lost / the time cap turn it back. r_px = the leader's stand ring.
        self.step = step
        self.r_px, self.steps, self.mobs = r_px, steps, mobs
        self.far_sec, self.abort_hp, self.max_sec = far_sec, abort_hp, max_sec
        self.stuck = self.freed = 0
        self.detail = None  # why "leader": lost / moving
        self.hits, self.tried = [], []  # spots hit / spots dragged at all (a miss is never tried again)
        self.clamped = None  # (S, the steps the screen allows) when S was cut
        self.target = target  # screen point of the box we walk to (rc13.11.26: the nearest not hit yet)
        self.out_vec = (0.0, 0.0)  # rc13.11.22: screen px walked out from the start (the real trip distance)
        self._prev, self._last_vec, self._hp, self.chasers = [], None, None, 0

    # -- helpers
    def _k(self):
        return self.env.view()[0] / 1280.0

    def _r(self):
        return self.r_px * self._k()

    def _event(self, kind, **data):
        self.env.event(kind, **data)

    def _abort(self):
        """Why the trip turns for home now, or None."""
        e = self.env
        hp, now = e.hp(), e.clock()
        if hp is not None and hp < self.abort_hp:
            return "hp"
        if hp is not None and self.burst_pct:  # C2: a burst of damage = back with what follows
            self._hp_hist = [(t, h) for t, h in self._hp_hist if now - t <= BURST_SEC] + [(now, hp)]
            if max(h for _t, h in self._hp_hist) - hp >= self.burst_pct:
                return "burst"
        if now - self.t0 >= self.max_sec:
            return "timeout"
        feet, _steps, _dir = e.leader()
        crown, d, _err, _goal = e.home()
        self._lead_pts = [feet] if feet is not None else []  # fallback zone of envs without in_zone (test doubles)
        self._crown_miss = 0 if feet is not None else self._crown_miss + 1
        if feet is not None:
            self._feet = feet
        if self.lure and self.view_pct:
            if self._crown_miss >= CROWN_LOST_READS:
                self.detail = "crown_lost"
                self._event("pull_leash", why="crown_lost")
                return "leash"
            if feet is not None and not in_lead_view(e.char(), feet, e.view()[0], self.view_pct):
                self.detail = "out_of_view"
                self._event("pull_leash", why="out_of_view")
                return "leash"
        if feet is not None:
            self._seen_t = now
            char = e.char()
            follow = self._r() + 60 * self._k()
            # a box in the leader's guard zone that is not one of ours following us = go and guard
            # rc13.11.33 (10): scan.pull_abort_on_zone_mob (the leader's safety before the trip), event pull_abort_leader
            zone_mob = (next((p for p in e.boxes() if self._in_guard(p)
                              and math.hypot(p[0] - char[0], p[1] - char[1]) > follow), None)
                        if not self.step and self.abort_zone else None)
            lhp = getattr(e, "leader_hp", lambda: None)()
            if zone_mob is not None or (not self.step and self.abort_leader_hp and lhp is not None
                                        and lhp < self.abort_leader_hp):
                self.detail = "zone_mob" if zone_mob is not None else "leader_hp"
                self._event("pull_abort_leader", why=self.detail, leader_hp=lhp,
                            mob_px=None if zone_mob is None else round(math.hypot(zone_mob[0] - feet[0],
                                                                                  zone_mob[1] - feet[1])))
                return "guard"
        elif now - self._seen_t >= LEADER_LOST_SEC and _dir is None:
            self.detail = "lost"
            return "leader"
        if self._leader_left(crown, now) if self.leader_abort_steps else e.leader_moving():
            self.detail = "moving"
            return "leader"
        w, h = e.view()
        k = self._k()
        if crown is not None and (crown[0] <= CROWN_EDGE_PX * k or crown[0] >= w - CROWN_EDGE_PX * k
                                  or crown[1] <= CROWN_EDGE_PX * k or crown[1] >= (HUD_TOP - CROWN_EDGE_PX) * k
                                  or (self.leash_px and d is not None and d > self.leash_px * k)):
            # rc13.11.32: "crown_screen_edge" = the leader's crown at OUR screen's edge (was "edge")
            self.detail = ("crown_screen_edge" if not (self.leash_px and d is not None and d > self.leash_px * k)
                           else "leash_px")
            self._event("pull_leash_stop", crown=[round(crown[0]), round(crown[1])], px=None if d is None else round(d),
                        detail=self.detail)
            return "leash"
        return None

    def _k_range(self):
        k = self.odo.get("k")
        if k is None:
            return ODO_K_MIN, ODO_K_MAX
        return max(ODO_K_MIN, k * (1 - ODO_K_TOL)), min(ODO_K_MAX, k * (1 + ODO_K_TOL))

    def _leader_left(self, crown, now):
        """rc13.11.31: the leader left its spot past leader_abort_steps, held LEADER_ABORT_HOLD_SEC. rc13.11.33 D: read by
        read, a step where we did not walk adds the crown's whole move; a step where we walked splits the crown's move
        along / across our walk - along it at any scale in _k_range is ours (our measured walk ran 1.4-1.8 x short), the
        rest is the leader's. The sum of what is left is the leader's walk. With a minimap (env.leader_minimap not
        None) the leader walks only when its minimap spot moved too."""
        if crown is None:
            return False
        if getattr(self, "_c0", None) is None:  # (a test builds a Trip without __init__)
            self.odo = getattr(self, "odo", None) or {"k": None, "samples": []}
            self._c0, self._o0, self._res = crown, self.out_vec, (0.0, 0.0)
            return False
        w = self.env.view()[0]
        dc = (crown[0] - self._c0[0], crown[1] - self._c0[1])
        do = (self.out_vec[0] - self._o0[0], self.out_vec[1] - self._o0[1])
        self._c0, self._o0 = crown, self.out_vec
        n = math.hypot(*do)
        if n < MOVE_PX * self._k() / 3.0:  # we stood: all of it is the leader's (or the read's noise)
            step = dc
        else:
            u = (do[0] / n, do[1] / n)
            along = -(dc[0] * u[0] + dc[1] * u[1])
            kk = along / n
            perp = math.hypot(dc[0] + along * u[0], dc[1] + along * u[1])
            if n >= MOVE_PX * self._k() and perp <= ODO_K_PERP_PX * self._k() and ODO_K_MIN <= kk <= ODO_K_MAX:
                self._k_now = kk
            lo, hi = self._k_range()
            k = min(hi, max(lo, kk))
            step = (dc[0] + k * do[0], dc[1] + k * do[1])
        self._res = (self._res[0] + step[0], self._res[1] + step[1])
        steps = iso_steps(self._res[0], self._res[1], w)
        if now - getattr(self, "_lread_t", -1e9) >= LEAD_TRACE_SEC and hasattr(self.env, "event"):  # rc13.11.32
            self._lread_t = now
            self._event("pull_lead_read", crown=[round(crown[0]), round(crown[1])],
                        out=[round(self.out_vec[0]), round(self.out_vec[1])], steps=round(steps, 1),
                        k=None if self._k_now is None else round(self._k_now, 2))
        mm = getattr(self.env, "leader_minimap", None)
        mm = mm() if callable(mm) else None
        if steps <= self.leader_abort_steps or mm is False:
            self._lmove_t = None
            return False
        self._lmove_t = now if self._lmove_t is None else self._lmove_t
        return now - self._lmove_t >= LEADER_ABORT_HOLD_SEC

    def _learn_k(self):
        """rc13.11.33 D: the trip's last clean along-walk scale is a sample; the median of the last 9 is the scale in
        use once ODO_K_N are in (event odo_scale {k, n} when it moves 5 %)."""
        if self._k_now is None or self.detail == "moving":
            return
        sm = (self.odo.setdefault("samples", []) + [self._k_now])[-9:]
        self.odo["samples"] = sm
        if len(sm) >= ODO_K_N:
            k = sorted(sm)[len(sm) // 2]
            if self.odo.get("k") is None or abs(k - self.odo["k"]) > 0.05 * self.odo["k"]:
                self.odo["k"] = k
                self._event("odo_scale", k=round(k, 2), n=len(sm))

    def _pick_lure(self, boxes, char):
        """rc13.11.30: the cheapest box to walk to - iso steps + ``wall_penalty`` when the minimap says the way is
        blocked (env.blocked), a cluster (2+ within cluster_px) first; never banned (env.banned), in the zone, passed
        or following, nor outside the leader's view frame."""
        w = self.env.view()[0]
        blocked = getattr(self.env, "blocked", None)
        banned = getattr(self.env, "banned", None)
        best = None
        for p in boxes:
            if self._in_guard(p) or self._ours(p) or (banned is not None and banned(p)):
                continue
            if self._feet is not None and self.view_pct and not in_lead_view(p, self._feet, w, self.view_pct):
                continue
            dx, dy = p[0] - char[0], p[1] - char[1]
            if math.hypot(dx, dy) < 1:
                continue
            cost = iso_steps(dx, dy, w) + (self.wall_penalty if blocked is not None and blocked(p) else 0.0)
            lone = not (self.cluster_px and any(q is not p and math.hypot(q[0] - p[0], q[1] - p[1]) <= self.cluster_px
                                                * self._k() for q in boxes))
            key = (lone, cost)
            if best is None or key < best[0]:
                best = (key, p)
        return None if best is None else (float(best[1][0]), float(best[1][1]))

    def _clip(self, char, vec, px):
        """rc13.11.30: px cut so the click point stays inside the leader's view frame (None without a frame)."""
        if self._feet is None or not self.view_pct:
            return px
        w = self.env.view()[0]
        while px >= MIN_CLICK_PX * self._k():
            if in_lead_view((char[0] + vec[0] * px, char[1] + vec[1] * px), self._feet, w, self.view_pct):
                return px
            px *= 0.8
        return 0.0

    def _pick(self, boxes, char):
        """rc13.11.26: the NEAREST box not hit yet (not tried, not one of ours), outside the leader's guard zone, within
        S steps and the leader's view; None."""
        w = self.env.view()[0]
        best = None
        for p in boxes:
            if self._in_guard(p):
                continue
            if self._ours(p):
                continue
            dx, dy = p[0] - char[0], p[1] - char[1]
            n = math.hypot(dx, dy)
            if n < 1:
                continue
            if not self.steps:  # rc13.11.22: S 0 = the whole allowed screen, in px (no step conversion)
                if not in_view(dx, dy, w):
                    continue
            elif iso_steps(dx, dy, w) > self.steps or iso_steps(dx, dy, w) > max_steps_vec(dx / n, dy / n, w) + 1:
                continue
            if best is None or n < best[0]:
                best = (n, p)
        return None if best is None else (float(best[1][0]), float(best[1][1]))

    def _in_guard(self, p):
        """rc13.11.29: in the leader's guard zone - env.in_zone = LeaderHome.in_guard (the one zone test); doubles
        without it: guard_px round the leader's feet as last read by _abort."""
        zone = getattr(self.env, "in_zone", None)
        if zone is not None:
            return zone(p)
        return any(math.hypot(p[0] - q[0], p[1] - q[1]) <= self.guard_px * self._k() for q in self._lead_pts)

    def _ours(self, p):
        """A box already dragged (its spot), one we hit / that chases us: no second hit."""
        k = self._k()
        return (any(math.hypot(p[0] - t[0], p[1] - t[1]) <= HIT_SAME_PX * k for t in self.tried)
                or any(math.hypot(p[0] - m[0], p[1] - m[1]) < 1 for m in self.mine)
                or any(math.hypot(p[0] - b[0], p[1] - b[1]) < 1 for b, streak in self._prev if streak >= CHASE_READS))

    def _count(self):
        return self.chasers + len(self.hits)

    def _chase(self, boxes, char, need=CHASE_READS, keep=True):
        """Monsters chasing us: a box within FOLLOW_PX that kept its screen spot over our last walk (one standing slides
        back by the whole walk) on ``need`` reads in a row, or a box next to us while HP falls. rc13.11.33 (11): the
        distance tolerance is scan.follow_track_px; keep False = the walk back's count (self.chasers stays the out's)."""
        vec = self._last_vec
        prev, self._prev = self._prev, []
        mv = math.hypot(*vec) if vec is not None else 0.0
        moving = mv >= MOVE_PX * self._k()
        n = 0
        for b in boxes:
            d = math.hypot(b[0] - char[0], b[1] - char[1])
            streak = 0

            def gap(q):  # the box as a monster standing (slid back by our walk) or keeping up with us
                return min(math.hypot(q[0][0] - b[0], q[0][1] - b[1]),
                           math.hypot(q[0][0] - (vec[0] if vec else 0) - b[0], q[0][1] - (vec[1] if vec else 0) - b[1]))
            p = min(prev, key=gap, default=None)
            if p is not None and gap(p) <= TRACK_PX * self._k() and d <= FOLLOW_PX * self._k():
                streak = p[1]
                if moving:  # kept up with us (a standing monster slides back by the whole walk)
                    stay = math.hypot(p[0][0] - b[0], p[0][1] - b[1])
                    # rc13.11.30: or its distance to us did not grow while a standing one's would have
                    d0 = math.hypot(p[0][0] - char[0], p[0][1] - char[1])
                    d_stand = math.hypot(p[0][0] - vec[0] - char[0], p[0][1] - vec[1] - char[1])
                    closing = d <= d0 + self.follow_tol * self._k() < d_stand
                    streak = p[1] + 1 if stay <= CHASE_KEEP * mv or closing else 0
            self._prev.append((b, streak))
            n += streak >= need
        self._last_vec = None
        hp = self.env.hp()
        if hp is not None and self._hp is not None and hp < self._hp:
            n = max(n, sum(1 for p in boxes if math.hypot(p[0] - char[0], p[1] - char[1]) <= HURT_PX * self._k()))
        self._hp = hp if hp is not None else self._hp
        if keep:
            self.chasers = max(self.chasers, n)
        return n

    def _walk(self, vec, px, boxes=(), sec=None):
        """One click ``px`` screen px along the unit vector ``vec``; -> (steps walked, (dx, dy) or None) or None on a
        stop. A click on a monster attacks it: the point moves along the line off every box (BOX_CLEAR_PX)."""
        e = self.env
        char = e.char()
        ux, uy = vec
        tries = (px, px * 0.75, px * 0.5) if sec is not None else (px, CLICK_PX * self._k(), px * 0.5,
                                                                      CLICK_PX * self._k() * 1.5)
        for n in tries:
            pt = (round(char[0] + ux * n), round(char[1] + uy * n))
            if all(math.hypot(pt[0] - b[0], pt[1] - b[1]) > BOX_CLEAR_PX * self._k() for b in boxes):
                break
        else:
            pt = (round(char[0] + ux * px), round(char[1] + uy * px))
        # rc13.11.33 D: no zeroing here - the walk goes on while we read boxes / the crown between two clicks, and that
        # part was lost (the trip's out_vec ran 1.4-1.8 x short): walked() counts since its last call (run() starts it)
        e.click(pt)
        if not e.sleep(CLICK_SEC if sec is None else sec):
            return None
        w = e.walked()
        if w is None:
            w = CLICK_STEPS * min(1.0, px / CLICK_PX) * (1.0 if sec is None else min(1.0, sec / CLICK_SEC))
        steps, vec = w if isinstance(w, tuple) else (w, None)
        if vec is None:  # no ground shift read: we moved along the click by what the steps say
            d = steps_px(steps, ux, uy, e.view()[0])
            vec = (ux * d, uy * d)
        return steps, vec

    def _ladder(self, idx, phase, at):
        """Stuck: try the detours in order, each DETOUR_CLICKS clicks; -> the steps the detour that freed us walked
        (rc13.11.32: counted in the trip's walk - 005742 t 115.1 said 0.1 steps after a 7.3 s trip), 0.0 = none did."""
        self.stuck += 1
        self._event("pull_stuck", phase=phase, at_steps=round(at, 1))
        for off in DETOURS:
            moved = 0.0
            for _ in range(DETOUR_CLICKS):
                w = self._walk(unit((idx + off) % 8), CLICK_PX * self._k())
                if w is None:
                    return False
                moved += w[0]
                self._shift(w[1])
            ok = moved >= MOVED_STEPS * DETOUR_CLICKS
            self._event("pull_detour", phase=phase, deg=(off * 45 if off != 4 else 180), ok=ok)
            if ok:
                self.freed += 1
                return moved
        return 0.0

    def _shift(self, vec):
        """We moved ``vec`` screen px: the target's spot on screen moves the other way."""
        if vec is not None:
            self._last_vec = vec
            # rc13.11.32 (005742 t 16.3 -> 18.5: a detour walk missing here read as the leader walking 4 steps =
            # pull_back leader_moving): every walk of the trip, detours included, is the trip's distance out
            self.out_vec = (self.out_vec[0] + vec[0], self.out_vec[1] + vec[1])
            self.tried = [(t[0] - vec[0], t[1] - vec[1]) for t in self.tried]
        if self.target is not None and vec is not None:
            self.target = (self.target[0] - vec[0], self.target[1] - vec[1])

    def _track(self, boxes):
        """The target's box now (nearest the predicted spot), the spot kept for TRACK_LOST reads without one."""
        if self.target is None:
            return
        near = [p for p in boxes if math.hypot(p[0] - self.target[0], p[1] - self.target[1]) <= TRACK_PX * self._k()]
        if near:
            self.target, self._lost = min(near, key=lambda p: math.hypot(p[0] - self.target[0],
                                                                         p[1] - self.target[1])), 0
        else:
            self._lost += 1
            if self._lost >= TRACK_LOST:
                self.target = None

    # -- the trip
    def run(self, idx):
        """``idx`` = the free-walk direction when no monster is seen. -> {"why", "mobs", "s", "stuck", "freed",
        "dir", "steps", "home", "home_err_px", "hits", "target", ...}."""
        e = self.env
        self.t0 = self._seen_t = e.clock()
        self._lost = 0
        e.walked()  # rc13.11.33 D: the trip's walk is measured from here on, every call since the one before
        why, walked = self._out(idx)
        following = self._count()
        self._learn_k()
        self._event("pull_back", why=why, detail=self.detail, following=following, steps=round(walked, 1),
                    s=round(e.clock() - self.t0, 1), hits=len(self.hits))
        home, err = self._back(idx) if e.running() else (None, None)
        return {"why": why, "mobs": e.following(), "following_out": following, "s": round(e.clock() - self.t0, 1),
                "followers_out": following, "followers_home": self.followers_home, "aggro": self.aggro,
                "stuck": self.stuck, "freed": self.freed, "dir": idx, "steps": round(walked, 1), "home": home,
                "home_err_px": err, "hits": len(self.hits), "over_m": following > self.mobs and not self.step,
                "dist_px": self._out_px(), "s_set": self.steps or "screen", "targeted": self.targeted,
                "target": self.targeted or bool(self.hits)}

    def _out(self, idx):
        """Out: one hit on every monster seen (the nearest first) until M follow, else a free walk; -> (why, steps
        walked)."""
        e = self.env
        w = e.view()[0]
        walked, still, stuck_n = 0.0, 0, 0
        lim_px = view_px(*unit(idx), w)  # S 0: the free walk ends at the allowed screen's edge, measured in px
        s_free = min(self.steps, max_steps(idx, w)) if self.steps else None
        if s_free is not None and s_free < self.steps:
            self.clamped = (self.steps, s_free)
            self._event("pull_clamped", dir=idx, steps=self.steps, max=s_free)
        self._event("pull_out", dir=idx, steps=s_free if s_free is not None else "screen", targeted=self.targeted)
        announced = self.target is None
        while e.running():
            why = self._abort()
            if why and self.lure:
                why = LURE_WHY.get(why) or ("leash" if self.detail in ("lost", "crown_lost", "out_of_view", "crown_screen_edge",
                                                                         "leash_px") else "leader_moving")
            if why:
                return why, walked
            char = e.char()
            boxes = e.boxes()
            if self.lure:  # rc13.11.30: no hit at all - count who follows, back once enough do
                n = self._chase(boxes, char)
                if n != self.following_now:
                    self.following_now = n
                    self._event("pull_follow", following=n, walked=round(walked, 1))
                if n >= self.mobs:
                    return "enough", walked
                self._track(boxes)
                if self.target is not None and self._feet is not None and self.view_pct and not in_lead_view(
                        self.target, self._feet, w, self.view_pct):
                    return self._edge("target_out_of_lead_view"), walked  # the target left the leader's view frame
                if self.target is None:
                    self.target = self._pick_lure(boxes, char)
                    if self.target is not None:
                        self._event("pull_target", point=[round(self.target[0]), round(self.target[1])],
                                    steps=round(iso_steps(self.target[0] - char[0], self.target[1] - char[1], w), 1),
                                    walked=round(walked, 1))
                if self.target is not None:
                    d = math.hypot(self.target[0] - char[0], self.target[1] - char[1])
                    if self.aggro_px and d <= self.aggro_px * self._k():  # rc13.11.33 E1: close enough to be seen
                        return self._show(d), walked
                    if not self.aggro_px and d <= self._r():  # walked through it: it follows or not, the next one
                        self.tried.append(self.target)
                        self.target = None
                        continue
                    vec = ((self.target[0] - char[0]) / d, (self.target[1] - char[1]) / d)
                    # E1: the click lands half the aggro distance short of it (never on the monster: that attacks)
                    px = (d - 0.5 * self.aggro_px * self._k()) if self.aggro_px else d + PASS_PX * self._k()
                else:
                    vec = unit(idx)
                    if s_free is not None and walked >= s_free:
                        return self._edge("steps"), walked
                    px = CLICK_PX * self._k()
                    if not self.view_pct:
                        left = lim_px - math.hypot(*self.out_vec)
                        if left <= EDGE_SLACK_PX * self._k():
                            return self._edge("screen"), walked
                        px = min(px, left)
                px = self._clip(char, vec, px)
                if px < MIN_CLICK_PX * self._k():
                    return self._edge("click_clipped_lead_view"), walked
                step = self._walk(vec, px, boxes, sec=self.reaim_sec)
                if step is None:
                    break
                walked += step[0]
                self._shift(step[1])
                short = min(1.0, self.reaim_sec / CLICK_SEC) if self.reaim_sec else 1.0
                still = still + 1 if step[0] < MOVED_STEPS * short else 0
                if still >= STUCK_CLICKS * 2:
                    still = 0
                    stuck_n += 1
                    got = self._ladder(nearest_dir(*vec), "out", walked)
                    walked += got
                    if not got or stuck_n >= OUT_STUCK_MAX:
                        return self._edge("stuck"), walked
                continue
            if self.back_px:
                near = [p for p in boxes if not self._in_guard(p)
                        and math.hypot(p[0] - char[0], p[1] - char[1]) <= self.back_px * self._k()]
                if near:
                    self._event("pull_near", n=len(near), px=round(min(math.hypot(p[0] - char[0], p[1] - char[1])
                                                                     for p in near)), walked=round(walked, 1))
                    return "near", walked
            elif not self.step:
                self.mine = self._follow(self.mine, boxes)
                self._chase([b for b in boxes if b not in self.mine], char)  # a hit one running to us counts once
                if self._count() >= self.mobs:  # C2: M follow = no more hits, home
                    return ("enough" if self.hits else "enough_on_way"), walked
            self._track(boxes)
            if self.target is None and not self.step and not self.back_px:
                if self.targeted and self.hits:
                    return "hit", walked  # C1: the box seen from the guard spot is hit - the fight is by the leader
                self.target = self._pick(boxes, char)
                announced = False
            if self.target is not None and not announced:
                announced = True
                self._event("pull_target", point=[round(self.target[0]), round(self.target[1])],
                            steps=round(iso_steps(self.target[0] - char[0], self.target[1] - char[1], w), 1),
                            walked=round(walked, 1))
            if self.target is not None:
                d = math.hypot(self.target[0] - char[0], self.target[1] - char[1])
                if d <= self._r() and not self.back_px:
                    self._hit_round(self.target)  # it and what stands round it, one drag each
                    self.target = None
                    continue
                vec = ((self.target[0] - char[0]) / d, (self.target[1] - char[1]) / d)
                px = min(CLICK_PX * self._k(), max(40 * self._k(), d - (self.back_px * self._k() * 0.5 if self.back_px
                                                                        else self._r() * 0.5)))
            elif self.targeted:
                return ("hit" if self.hits else "lost"), walked
            else:
                vec = unit(idx)
                left = (steps_px(s_free - walked, *vec, w) if s_free is not None
                        else lim_px - math.hypot(*self.out_vec))
                if left <= EDGE_SLACK_PX * self._k() if s_free is None else walked >= s_free:
                    self._event("pull_far", steps=round(walked, 1), target=None, dist_px=self._out_px())
                    return ("walked" if self.step else "far_end" if self.hits else "empty"), walked
                # S 0: never a click past the allowed screen's edge (the leader's crown would leave ours)
                px = min(CLICK_PX * self._k(), left if s_free is None else max(40 * self._k(), left))
            step = self._walk(vec, px, boxes)
            if step is None:
                break
            walked += step[0]
            self._shift(step[1])  # rc13.11.22: out_vec = the real distance out, px (summary pull_trips.dist_px)
            still = still + 1 if step[0] < MOVED_STEPS else 0
            if still >= STUCK_CLICKS:
                still = 0
                stuck_n += 1
                got = self._ladder(nearest_dir(*vec), "out", walked)
                walked += got
                if not got or stuck_n >= OUT_STUCK_MAX:
                    break  # this spot is as far as the ground lets us
        self._event("pull_far", steps=round(walked, 1), target=self.target is not None, dist_px=self._out_px())
        return ("walked" if self.step else "hit_far" if self.hits else "stuck"), walked

    def _show(self, d):
        """rc13.11.33 E1 / E2: stand show_sec within aggro_px of the lure target, reading the boxes (3 reads at least):
        the target coming at us = aggro (pull_follow counts it), none = event lure_no_aggro {mob, dist}. -> "shown"."""
        e = self.env
        t0, reads, first, last = e.clock(), 0, d, d
        self._event("lure_reach", dist=round(d), s=round(t0 - self.t0, 1), mob=self.target_name)
        tick = max(0.05, self.show_sec / 3.0)
        char0 = e.char()
        start = [(p, math.hypot(p[0] - char0[0], p[1] - char0[1])) for p in e.boxes()]
        while e.running() and (reads < 3 or e.clock() - t0 < self.show_sec):
            if not e.sleep(tick):
                break
            char, boxes = e.char(), e.boxes()
            # standing: a box that came MOVE_PX nearer us than where it stood when we stopped = chasing us
            n = 0
            for b in boxes:
                s0 = min(start, key=lambda q: math.hypot(q[0][0] - b[0], q[0][1] - b[1]), default=None)
                d = math.hypot(b[0] - char[0], b[1] - char[1])
                n += (s0 is not None and math.hypot(s0[0][0] - b[0], s0[0][1] - b[1]) <= TRACK_PX * self._k()
                      and d <= FOLLOW_PX * self._k() and d <= s0[1] - MOVE_PX * self._k())
            self.chasers = max(self.chasers, n)
            if n != self.following_now:
                self.following_now = n
                self._event("pull_follow", following=n, walked=None)
            self._track(boxes)
            if self.target is not None:
                last = math.hypot(self.target[0] - char[0], self.target[1] - char[1])
            reads += 1
        self.aggro = bool(self.chasers) or first - last >= MOVE_PX * self._k()
        if not self.aggro:
            self._event("lure_no_aggro", mob=self.target_name, dist=round(last))
        return "shown"

    def _edge(self, which):
        """rc13.11.32: why "edge" - target_out_of_lead_view / click_clipped_lead_view (the leader's view frame,
        pull_view_pct), screen (our screen's allowed edge, view_pct 0), steps (pull_steps walked), stuck (the ground)."""
        self.detail = which
        return "edge"

    def _out_px(self):
        return round(math.hypot(*self.out_vec))

    def _hit_round(self, spot):
        """ONE drag on the box at ``spot``, then on every other box within R of it not hit yet, while fewer than M
        follow, at most far_sec (a drag that never lands is not tried again)."""
        e = self.env
        assert not self.lure, "rc13.11.30: a lure trip never drags"
        t0 = e.clock()
        while e.running() and self._count() < self.mobs and e.clock() - t0 < self.far_sec:
            char = e.char()
            boxes = e.boxes()
            self.mine = self._follow(self.mine, boxes)
            fresh = [p for p in boxes if math.hypot(p[0] - spot[0], p[1] - spot[1]) <= self._r() and not self._ours(p)]
            if not fresh:
                return
            p = min(fresh, key=lambda q: math.hypot(q[0] - spot[0], q[1] - spot[1]))  # the target itself first
            self.tried.append(p)
            e.walked()
            if e.drag(p):
                self.hits.append(p)
                self.mine.append(p)
                self._event("pull_hit", n=len(self.hits), dist=round(math.hypot(p[0] - char[0], p[1] - char[1])),
                            target=math.hypot(p[0] - spot[0], p[1] - spot[1]) < 1)
                e.sleep(HIT_SEC)
                self._event("pull_follow", following=self._count())
            w = e.walked()  # the game walked us over to it: every spot we keep slides back by that
            v = w[1] if isinstance(w, tuple) else None
            if v is None:  # no ground read: the boxes that stood still say it
                v = self._scene_walk([q for q in boxes if q is not p], e.boxes())
            if v is not None:
                spot = (spot[0] - v[0], spot[1] - v[1])
                self.tried = [(t[0] - v[0], t[1] - v[1]) for t in self.tried]
                self.mine = [(m[0] - v[0], m[1] - v[1]) for m in self.mine]

    def _scene_walk(self, old, new):
        """Our walk between two reads from the boxes that stood (the median move of each old box to its nearest new one,
        reversed); None with fewer than 2 pairs."""
        moves = []
        for o in old:
            n = min(new, key=lambda q: math.hypot(q[0] - o[0], q[1] - o[1]), default=None)
            if n is not None and math.hypot(n[0] - o[0], n[1] - o[1]) <= SCENE_MATCH_PX * self._k():
                moves.append((n[0] - o[0], n[1] - o[1]))
        if len(moves) < 2:
            return None
        xs, ys = sorted(m[0] for m in moves), sorted(m[1] for m in moves)
        return -xs[len(xs) // 2], -ys[len(ys) // 2]

    def _follow(self, mine, boxes):
        """Our monsters' boxes now: each the nearest box within TRACK_PX + the way to us (it runs to us)."""
        char, out, left = self.env.char(), [], list(boxes)
        for m in mine:
            def off(q, m=m):  # from the segment between where it was and where it runs (us)
                ax, ay = char[0] - m[0], char[1] - m[1]
                n2 = ax * ax + ay * ay or 1.0
                u = max(0.0, min(HIT_RUN_SHARE, ((q[0] - m[0]) * ax + (q[1] - m[1]) * ay) / n2))
                return math.hypot(q[0] - m[0] - u * ax, q[1] - m[1] - u * ay)
            b = min(left, key=off, default=None)
            if b is None or off(b) > TRACK_FIT_PX * self._k():
                # rc13.11.26: it got to us (it stands next to us, any side): the nearest box within HURT_PX of us
                b = min((q for q in left if math.hypot(q[0] - char[0], q[1] - char[1]) <= HURT_PX * self._k()),
                        key=lambda q: math.hypot(q[0] - char[0], q[1] - char[1]), default=None)
            if b is not None:
                out.append(b)
                left.remove(b)
        return out

    def _back(self, idx):
        """rc13.11.26: walk to the guard spot (LeaderHome.guard_point: stop px from the crown on our side - the follow
        rule aims at the same point); -> (px to the crown, px off the stop distance) on arrival, (None, None) when it
        never got there."""
        e = self.env
        t0, still, last = e.clock(), 0, None
        home_dir = (idx + 4) % 8  # until the crown says where it is: the way we came
        k = self._k()
        waited, bring = 0.0, self.chasers if self.lure else 0
        while e.running() and e.clock() - t0 < BACK_MAX_SEC:
            crown, d, err, goal = e.home()
            char = e.char()
            if bring and waited < self.follow_wait:  # rc13.11.30: one of ours lags - let it catch up (at most this)
                near = sum(1 for p in e.boxes() if math.hypot(p[0] - char[0], p[1] - char[1]) <= LAG_PX * k)
                if near < bring:
                    waited += LAG_TICK
                    if not e.sleep(LAG_TICK):
                        break
                    continue
            to = e.leader()[2]
            if goal is not None and err is not None:
                last = (d, err)
                if abs(err) <= HOME_TOL_PX * k:
                    self._event("pull_home", dist_px=round(d), home_err_px=round(err), following=e.following(),
                                s=round(e.clock() - t0, 1), stuck=self.stuck, freed=self.freed)
                    return round(d), round(err)
                g = math.hypot(goal[0] - char[0], goal[1] - char[1])
                to = ((goal[0] - char[0]) / g, (goal[1] - char[1]) / g) if g >= 1 else to
                px = max(10 * k, min(CLICK_PX * k * 1.5, g))  # the last click lands on the spot itself
            else:
                px = CLICK_PX * k
            if to is not None:
                home_dir = nearest_dir(*to)
                vec = to
            else:
                vec = unit(home_dir)
            e.walked()
            e.click((round(char[0] + vec[0] * px), round(char[1] + vec[1] * px)))
            if not e.sleep(CLICK_SEC):
                break
            w = e.walked()
            if self.lure and isinstance(w, tuple):  # rc13.11.33 (11): who keeps its distance to us on the way back
                self._last_vec = w[1] if w[1] is not None else (vec[0] * steps_px(w[0], *vec, e.view()[0]),
                                                                vec[1] * steps_px(w[0], *vec, e.view()[0]))
                # ... or the session's own follower count (targeting.follow_counts: the same boxes, held over reads)
                self.followers_home = max(self._chase(e.boxes(), e.char(), need=FOLLOW_HOME_READS, keep=False),
                                          e.following() or 0)
            w = w[0] if isinstance(w, tuple) else w
            still = still + 1 if (w is not None and w < MOVED_STEPS and px > 40 * k) else 0
            if still >= STUCK_CLICKS:
                still = 0
                self._ladder(home_dir, "back", 0.0)
        self._event("pull_home", dist_px=None if last is None else round(last[0]),
                    home_err_px=None if last is None else round(last[1]), arrived=False,
                    following=e.following(), s=round(e.clock() - t0, 1), stuck=self.stuck, freed=self.freed)
        return None, None


# kept for callers that measure in the trip's unit
__all__ = ["STEP_PX", "Planner", "Trip", "iso_px", "max_steps", "max_steps_vec", "px_per_step", "unit"]
