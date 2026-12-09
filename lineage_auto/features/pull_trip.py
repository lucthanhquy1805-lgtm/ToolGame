"""rc13.11.20 / rc13.11.21: the melee pull trip - a sword knight / prince guards the leader (the crown, usually the
wizard) and brings monsters to it. ``scan.melee_pull`` (off by default since rc13.11.21); a bow never pulls
(targeting.tank() is False for it). The lure trip (lure.py) and the one-monster tank pull (tank.Pull) are not used.

1. Guard: R px (``scan.pull_r_px``) around the leader's feet is the ring; boxes in it (and next to us) are fought as
   usual (targeting.out_of_range, tank.order: the group's threats first).
2. The ring clean for T s (``pull_wait_sec``, the session counts it) -> a trip (event pull_wait).
3. Target (rc13.11.21, user: "go to the farthest monster"): the FARTHEST box on screen outside the leader's ring,
   within S steps (``pull_steps``, drift.iso_steps) and the leader's view (``max_steps``) -> pull_target. None seen =
   a free walk (``Planner.choose``: not toward the leader, minimap-clear, the next way round) of at most S steps that
   takes the farthest box as soon as one shows.
4. Out: straight ground clicks toward it, kept off every box (a click on a monster attacks it); the monsters on the way
   are NOT hit. One that chases us (within FOLLOW_PX of us on CHASE_READS reads in a row while we walk, or a box next to
   us while HP falls) counts: M chasing (``pull_mobs``) = back at once (pull_back enough_on_way).
5. Far: within R of the target -> ONE drag on it and on every other box within R of it (pull_hit each; the game walks
   over and hits, the next drag switches the attack, the walk home stops it), then back (hit_far) - sooner when M
   follow (enough), at most K s (``pull_far_sec``: far_wait).
6. Back (``Trip._back``): straight to the leader (its feet on screen, else the minimap crown's direction), stop R px
   from it; no fight on the way. Stuck (``STUCK_CLICKS`` clicks without a step) = the detour ladder +-45 / +-90 deg /
   back (pull_stuck / pull_detour).
Abort out / far -> back at once: HP < ``pull_abort_hp``, the trip past ``lure_max_sec``, the leader moving / its crown
lost ``LEADER_LOST_SEC``, a box inside the leader's ring (guard). A free walk that reaches S with nothing seen = empty.

``env`` (the session builds it, tests pass doubles): clock() sleep(s)->bool running() view()->(w, h) char() boxes()
leader()->(feet point or None, steps or None, unit screen direction to it or None) leader_moving() hp() following()
walked()->(steps, (dx, dy) screen px we moved or None) since the last call, or None; drag(point)->bool click(point)
event(kind, **data).
"""
import math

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
LEADER_LOST_SEC = 3.0
BOX_CLEAR_PX = 40  # a walk click this close to a box would land on the monster (= attack it)
SKIP_PX = 120  # a box this close on the way out is reported (pull_skip_mob), never fought
LEADER_CONE_DEG = 67.5  # a free walk never goes toward the leader (it would walk through the group)
FOLLOW_PX = 150  # targeting.FOLLOW_PX: a box this close to us may be following
CHASE_READS = 1  # ... kept its screen spot over this many walk clicks in a row (a trip is 3-6 clicks out)
MOVE_PX = 15  # a walk shorter than this proves nothing
CHASE_KEEP = 0.5  # a chaser's screen spot moved less than this share of our walk (a standing one: the whole walk)
HURT_PX = 80  # HP fell since the last read: boxes this close are attacking us
TRACK_PX = 70  # the target's next box is within this of where it should be after our walk
TRACK_LOST = 3  # reads without the target's box = it is gone, pick again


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


def view_px(ux, uy, client_w=1280):
    """Screen px along the unit direction (ux, uy) up to the edge of in_view."""
    k = client_w / 1280.0
    vert = VIEW_DOWN if uy > 0 else VIEW_UP
    return k * min(VIEW_HALF_W / abs(ux) if abs(ux) > 1e-9 else 1e9, vert / abs(uy) if abs(uy) > 1e-9 else 1e9)


def max_steps(idx, client_w=1280):
    return max_steps_vec(*unit(idx), client_w)


def nearest_dir(ux, uy):
    return max(range(8), key=lambda i: unit(i)[0] * ux + unit(i)[1] * uy)


def iso_px(a, b):
    return math.hypot(a[0] - b[0], 2 * (a[1] - b[1]))


class Planner:
    """Which way a free walk goes (no monster seen); kept by the session across trips."""

    def __init__(self):
        self.bad = [0] * 8  # trips from that way that came back short / stuck, minus the good ones
        self.last = -1

    def choose(self, scores=None, to_leader=None, steps=0, client_w=1280):
        """A direction index: not toward the leader, the whole S on the leader's screen, minimap-clear, the fewest bad
        trips, the best exploration score, then the next one round."""
        scores = scores or {}

        def key(i):
            score, clear = scores.get(i, (0.0, None))
            toward = False
            if to_leader is not None:
                ux, uy = unit(i)
                toward = ux * to_leader[0] + uy * to_leader[1] > math.cos(math.radians(LEADER_CONE_DEG))
            return (toward, max_steps(i, client_w) < steps, clear is False, self.bad[i], -score,
                    (i - self.last - 1) % 8)
        self.last = min(range(8), key=key)
        return self.last

    def result(self, idx, good):
        self.bad[idx] = max(0, self.bad[idx] - 1) if good else self.bad[idx] + 1


class Trip:
    def __init__(self, env, r_px, steps, mobs, far_sec, abort_hp, max_sec, step=False):
        self.env = env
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
        self.target = None  # screen point of the farthest box we walk to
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
        """Why the trip turns for home now (out / far), or None."""
        e = self.env
        hp = e.hp()
        if hp is not None and hp < self.abort_hp:
            return "hp"
        if e.clock() - self.t0 >= self.max_sec:
            return "timeout"
        feet, _steps, _dir = e.leader()
        if feet is not None:
            self._seen_t = e.clock()
            char = e.char()
            follow = self._r() + 60 * self._k()
            # a box in the leader's ring that is not one of ours following us = go and guard
            if not self.step and any(math.hypot(p[0] - feet[0], p[1] - feet[1]) <= self._r()
                   and math.hypot(p[0] - char[0], p[1] - char[1]) > follow for p in e.boxes()):
                return "guard"
        elif e.clock() - self._seen_t >= LEADER_LOST_SEC and _dir is None:
            self.detail = "lost"
            return "leader"
        if e.leader_moving():
            self.detail = "moving"
            return "leader"
        return None

    def _pick(self, boxes, char):
        """The farthest box outside the leader's ring, within S steps and the leader's view; None."""
        w = self.env.view()[0]
        feet = self.env.leader()[0]
        best = None
        for p in boxes:
            if feet is not None and math.hypot(p[0] - feet[0], p[1] - feet[1]) <= self._r():
                continue
            dx, dy = p[0] - char[0], p[1] - char[1]
            n = math.hypot(dx, dy)
            if n < 1:
                continue
            if not self.steps:  # rc13.11.22: S 0 = the whole allowed screen, in px (no step conversion)
                if not in_view(dx, dy, w):
                    continue
                d = iso_px((dx, dy), (0, 0))
            else:
                d = iso_steps(dx, dy, w)
                if d > self.steps or d > max_steps_vec(dx / n, dy / n, w) + 1:
                    continue
            if best is None or d > best[0]:
                best = (d, p)
        return None if best is None else (float(best[1][0]), float(best[1][1]))

    def _chase(self, boxes, char):
        """Monsters chasing us: a box within FOLLOW_PX that kept its screen spot over our last walk (one standing slides
        back by the whole walk) on CHASE_READS reads in a row, or a box next to us while HP falls."""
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
                    streak = p[1] + 1 if stay <= CHASE_KEEP * mv else 0
            self._prev.append((b, streak))
            n += streak >= CHASE_READS
        self._last_vec = None
        hp = self.env.hp()
        if hp is not None and self._hp is not None and hp < self._hp:
            n = max(n, sum(1 for p in boxes if math.hypot(p[0] - char[0], p[1] - char[1]) <= HURT_PX * self._k()))
        self._hp = hp if hp is not None else self._hp
        self.chasers = max(self.chasers, n)
        return n

    def _walk(self, vec, px, boxes=()):
        """One click ``px`` screen px along the unit vector ``vec``; -> (steps walked, (dx, dy) or None) or None on a
        stop. A click on a monster attacks it: the point moves along the line off every box (BOX_CLEAR_PX)."""
        e = self.env
        char = e.char()
        ux, uy = vec
        for n in (px, CLICK_PX * self._k(), px * 0.5, CLICK_PX * self._k() * 1.5):
            pt = (round(char[0] + ux * n), round(char[1] + uy * n))
            if all(math.hypot(pt[0] - b[0], pt[1] - b[1]) > BOX_CLEAR_PX * self._k() for b in boxes):
                break
        else:
            pt = (round(char[0] + ux * px), round(char[1] + uy * px))
        e.walked()  # zero the counter: only this click is measured
        e.click(pt)
        if not e.sleep(CLICK_SEC):
            return None
        w = e.walked()
        if w is None:
            w = CLICK_STEPS * min(1.0, px / CLICK_PX)
        steps, vec = w if isinstance(w, tuple) else (w, None)
        if vec is None:  # no ground shift read: we moved along the click by what the steps say
            d = steps_px(steps, ux, uy, e.view()[0])
            vec = (ux * d, uy * d)
        return steps, vec

    def _ladder(self, idx, phase, at):
        """Stuck: try the detours in order, each DETOUR_CLICKS clicks; -> True when one walked."""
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
                return True
        return False

    def _shift(self, vec):
        """We moved ``vec`` screen px: the target's spot on screen moves the other way."""
        if vec is not None:
            self._last_vec = vec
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
        "dir", "steps", "home", "target"}."""
        e = self.env
        self.t0 = self._seen_t = e.clock()
        self._lost = 0
        why, walked = self._out(idx)
        if why is None:
            why = "walked" if self.step else self._far()
        following = self.chasers + len(self.hits)
        self._event("pull_back", why=why, detail=self.detail, following=following, steps=round(walked, 1),
                    s=round(e.clock() - self.t0, 1), hits=len(self.hits))
        home = self._back(idx) if e.running() else None
        return {"why": why, "mobs": e.following(), "following_out": following, "s": round(e.clock() - self.t0, 1),
                "stuck": self.stuck, "freed": self.freed, "dir": idx, "steps": round(walked, 1), "home": home,
                "dist_px": self._out_px(), "s_set": self.steps or "screen",
                "target": self.target is not None or bool(self.hits)}

    def _out(self, idx):
        """Toward the farthest box (or a free walk); -> (abort why or None at the target, steps walked)."""
        e = self.env
        w = e.view()[0]
        walked, still, stuck_n = 0.0, 0, 0
        lim_px = view_px(*unit(idx), w)  # S 0: the free walk ends at the allowed screen's edge, measured in px
        s_free = min(self.steps, max_steps(idx, w)) if self.steps else None
        if s_free is not None and s_free < self.steps:
            self.clamped = (self.steps, s_free)
            self._event("pull_clamped", dir=idx, steps=self.steps, max=s_free)
        self._event("pull_out", dir=idx, steps=s_free if s_free is not None else "screen")
        announced = False
        while e.running():
            why = self._abort()
            if why:
                return why, walked
            char = e.char()
            boxes = e.boxes()
            if not self.step and self._chase(boxes, char) >= self.mobs:
                return "enough_on_way", walked
            self._track(boxes)
            if self.target is None and not self.step:
                self.target = self._pick(boxes, char)
                announced = False
            if self.target is not None and not announced:
                announced = True
                self._event("pull_target", point=[round(self.target[0]), round(self.target[1])],
                            steps=round(iso_steps(self.target[0] - char[0], self.target[1] - char[1], w), 1),
                            walked=round(walked, 1))
            if self.target is not None:
                d = math.hypot(self.target[0] - char[0], self.target[1] - char[1])
                if d <= self._r():
                    break  # there: hit it and what stands round it
                vec = ((self.target[0] - char[0]) / d, (self.target[1] - char[1]) / d)
                px = min(CLICK_PX * self._k(), max(40 * self._k(), d - self._r() * 0.5))
            else:
                vec = unit(idx)
                left = (steps_px(s_free - walked, *vec, w) if s_free is not None
                        else lim_px - math.hypot(*self.out_vec))
                if left <= EDGE_SLACK_PX * self._k() if s_free is None else walked >= s_free:
                    self._event("pull_far", steps=round(walked, 1), target=None, dist_px=self._out_px())
                    return (None if self.step else "empty"), walked
                # S 0: never a click past the allowed screen's edge (the leader's crown would leave ours)
                px = min(CLICK_PX * self._k(), left if s_free is None else max(40 * self._k(), left))
            near = [p for p in boxes if math.hypot(p[0] - char[0], p[1] - char[1]) <= SKIP_PX * self._k()
                    and (self.target is None or math.hypot(p[0] - self.target[0], p[1] - self.target[1]) > 1)]
            if near:
                self._event("pull_skip_mob", n=len(near), at_steps=round(walked, 1))
            step = self._walk(vec, px, boxes)
            if step is None:
                break
            walked += step[0]
            self._shift(step[1])
            if step[1] is not None:  # rc13.11.22: the real distance out, px (summary pull_trips.dist_px)
                self.out_vec = (self.out_vec[0] + step[1][0], self.out_vec[1] + step[1][1])
            still = still + 1 if step[0] < MOVED_STEPS else 0
            if still >= STUCK_CLICKS:
                still = 0
                stuck_n += 1
                if not self._ladder(nearest_dir(*vec), "out", walked) or stuck_n >= OUT_STUCK_MAX:
                    break  # this spot is as far as the ground lets us
        self._event("pull_far", steps=round(walked, 1), target=self.target is not None, dist_px=self._out_px())
        return None, walked

    def _out_px(self):
        return round(math.hypot(*self.out_vec))

    def _far(self):
        """ONE drag on the target, then on every box within R of it, once each; -> the pull_back why. A monster hit
        (or chasing us) is followed from read to read and never dragged again; following = chasers + hits."""
        e = self.env
        t_far = e.clock()
        mine = [b for b, streak in self._prev if streak >= CHASE_READS]  # the chasers we brought here

        def count():  # targeting's follow_counts also counts the pack standing round the far point: not used here
            return self.chasers + len(self.hits)
        while e.running():
            if self.hits and count() >= self.mobs:
                return "enough"
            why = self._abort()
            if why:
                return why
            if e.clock() - t_far >= self.far_sec:
                return "far_wait"
            char = e.char()
            boxes = e.boxes()
            if not self.hits:  # once hit it walks to us: the spot where it stood is where the others are
                self._track(boxes)
            spot = self.target or char
            mine = self._follow(mine, boxes)
            fresh = [p for p in boxes if math.hypot(p[0] - spot[0], p[1] - spot[1]) <= self._r()
                     and not any(math.hypot(p[0] - m[0], p[1] - m[1]) < 1 for m in mine)
                     and all(math.hypot(p[0] - h[0], p[1] - h[1]) > HIT_SAME_PX * self._k() for h in self.tried)]
            if not fresh:
                if self.hits:
                    return "enough" if count() >= self.mobs else "hit_far"
                e.sleep(FAR_TICK)
                continue
            p = min(fresh, key=lambda q: math.hypot(q[0] - spot[0], q[1] - spot[1]))  # the target itself first
            self.tried.append(p)
            e.walked()
            if e.drag(p):
                self.hits.append(p)
                mine.append(p)
                self._event("pull_hit", n=len(self.hits), dist=round(math.hypot(p[0] - char[0], p[1] - char[1])),
                            target=bool(self.target) and math.hypot(p[0] - spot[0], p[1] - spot[1]) < 1)
                e.sleep(HIT_SEC)
                self._event("pull_follow", following=count())
            w = e.walked()  # the game walked us over to it: every spot we keep slides back by that
            v = w[1] if isinstance(w, tuple) else None
            if v is None:  # no ground read: the boxes that stood still say it
                v = self._scene_walk([q for q in boxes if q is not p], e.boxes())
            if v is not None:
                self.target = None if self.target is None else (self.target[0] - v[0], self.target[1] - v[1])
                self.tried = [(t[0] - v[0], t[1] - v[1]) for t in self.tried]
                mine = [(m[0] - v[0], m[1] - v[1]) for m in mine]
        return "stop"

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
            if b is not None and off(b) <= TRACK_FIT_PX * self._k():
                out.append(b)
                left.remove(b)
        return out

    def _back(self, idx):
        """Walk to R px of the leader; -> the screen distance px when we stopped, None if it never came in sight."""
        e = self.env
        t0, still, last = e.clock(), 0, None
        home_dir = (idx + 4) % 8  # until the crown says where it is: the way we came
        while e.running() and e.clock() - t0 < BACK_MAX_SEC:
            feet, _steps, to = e.leader()
            char = e.char()
            if feet is not None:
                d = math.hypot(feet[0] - char[0], feet[1] - char[1])
                last = d
                if d <= self._r() * 1.15:
                    self._event("pull_home", dist_px=round(d), following=e.following(),
                                s=round(e.clock() - t0, 1), stuck=self.stuck, freed=self.freed)
                    return round(d)
                to = ((feet[0] - char[0]) / d, (feet[1] - char[1]) / d)
                # rc13.11.25: a step hunt ends ON the leader's ring - its last click may be short (40 px went inside it)
                px = max((20 if self.step else 40) * self._k(), min(CLICK_PX * self._k() * 1.5, d - self._r()))
            else:
                px = CLICK_PX * self._k()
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
            w = w[0] if isinstance(w, tuple) else w
            still = still + 1 if (w is not None and w < MOVED_STEPS) else 0
            if still >= STUCK_CLICKS:
                still = 0
                self._ladder(home_dir, "back", 0.0)
        self._event("pull_home", dist_px=None if last is None else round(last), arrived=False,
                    following=e.following(), s=round(e.clock() - t0, 1), stuck=self.stuck, freed=self.freed)
        return None


# kept for callers that measure in the trip's unit
__all__ = ["STEP_PX", "Planner", "Trip", "iso_px", "max_steps", "max_steps_vec", "px_per_step", "unit"]
