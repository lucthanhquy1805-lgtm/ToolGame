"""rc13.11.20: the melee pull trip (user 09/12) - a sword knight / prince guards the leader (the crown, usually the
wizard) and brings monsters to it. Replaces the lure trip (lure.py) and the one-monster tank pull (tank.Pull) while
``scan.melee_pull`` is on; a bow never pulls (targeting.tank() is False for it).

1. Guard: R px (``scan.pull_r_px``) around the leader's feet is the ring; boxes in it are fought as usual
   (targeting.out_of_range, tank.order: the group's threats first).
2. The ring clean for T s (``pull_wait_sec``, the session counts it) -> a trip (event pull_wait).
3. Out (``Trip._out``): ONE direction (``Planner.choose``: away from the leader, minimap-clear first, the directions
   whose trips came back short / stuck last), straight ground clicks, every box on the way ignored (pull_skip_mob),
   until S steps (``pull_steps``, clamped to what the leader's screen shows: ``max_steps``, event pull_clamped).
4. Far (``Trip._far``): every box within R of us gets ONE drag (the game walks over and hits; the next drag switches
   the attack, the walk home stops it) - pull_hit - until M follow (``pull_mobs``, targeting's follow_counts) or
   K s (``pull_far_sec``) pass.
5. Back (``Trip._back``): straight to the leader (its feet on screen, else the minimap crown's direction), stop R px
   from it; no fight on the way. Stuck (``STUCK_CLICKS`` clicks without a step) = the detour ladder +-45 / +-90 deg /
   back (pull_stuck / pull_detour).
Abort out / far -> back at once: HP < ``pull_abort_hp``, the trip past ``lure_max_sec``, the leader moving / its crown
lost ``LEADER_LOST_SEC``, a box inside the leader's ring (guard). pull_back {why: enough / timeout / hp / leader /
guard / far_wait}, pull_home {dist_px, following}.

``env`` (the session builds it, tests pass doubles): clock() sleep(s)->bool running() view()->(w, h) char() boxes()
leader()->(feet point or None, steps or None, unit screen direction to it or None) leader_moving() hp() following()
walked()->steps since the last call or None, scores()->{dir: (score, clear)} drag(point)->bool click(point)
event(kind, **data).
"""
import math

from ..vision.geometry import WALK_DIRECTIONS

STEP_PX = 20.0  # isometric px per step at 1280 (tank.STEP_PX)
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
HIT_SAME_PX = 60  # a box this close to a spot already hit is that monster
FAR_TICK = 0.2
LEADER_LOST_SEC = 3.0
BOX_CLEAR_PX = 40  # a walk click this close to a box would land on the monster (= attack it)
SKIP_PX = 120  # a box this close on the way out is reported (pull_skip_mob), never fought
LEADER_CONE_DEG = 67.5  # no trip toward the leader (it would walk through the group) unless monsters are that way
BOX_CONE_DEG = 30.0  # a box seen within this of a walk direction counts for it
BOX_PAST_STEPS = 2.0  # a trip toward seen boxes ends this far past the farthest one (never past S)


def unit(idx):
    dx, dy = WALK_DIRECTIONS[idx % 8]
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def px_per_step(idx, client_w=1280):
    """Screen px one step covers along walk direction ``idx`` (isometric: a screen dy counts double)."""
    ux, uy = unit(idx)
    return STEP_PX * client_w / 1280.0 / math.sqrt(ux * ux + 4 * uy * uy)


def max_steps(idx, client_w=1280):
    """Steps along ``idx`` that keep us on the leader's screen and its crown on ours (VIEW_* around its feet)."""
    ux, uy = unit(idx)
    vert = VIEW_DOWN if uy > 0 else VIEW_UP
    lim = min(VIEW_HALF_W / abs(ux) if ux else 1e9, vert / abs(uy) if uy else 1e9) * client_w / 1280.0
    return int(lim / px_per_step(idx, client_w))


def iso_px(a, b):
    return math.hypot(a[0] - b[0], 2 * (a[1] - b[1]))


class Planner:
    """Which way the next trip goes; kept by the session across trips."""

    def __init__(self):
        self.bad = [0] * 8  # trips from that way that came back short / stuck, minus the good ones
        self.last = -1
        self.reach = 0.0

    def choose(self, scores=None, to_leader=None, steps=0, client_w=1280, boxes=(), char=None):
        """A direction index: the most boxes seen that way (BOX_CONE_DEG), not toward the leader, the whole S on the
        leader's screen, minimap-clear, the fewest bad trips, the best exploration score, then the next one round.
        ``self.reach``: iso steps to the farthest of those boxes (the trip need not go past it), 0 = none."""
        scores = scores or {}
        seen = [[] for _ in range(8)]
        if char is not None:
            for p in boxes or ():
                d = math.hypot(p[0] - char[0], p[1] - char[1])
                if d < 1:
                    continue
                for i in range(8):
                    ux, uy = unit(i)
                    if ((p[0] - char[0]) * ux + (p[1] - char[1]) * uy) / d >= math.cos(math.radians(BOX_CONE_DEG)):
                        seen[i].append(iso_px(p, char) / (STEP_PX * client_w / 1280.0))

        def key(i):
            score, clear = scores.get(i, (0.0, None))
            toward = False
            if to_leader is not None:
                ux, uy = unit(i)
                toward = ux * to_leader[0] + uy * to_leader[1] > math.cos(math.radians(LEADER_CONE_DEG))
            near = [s for s in seen[i] if s <= max(steps, 1)]
            return (-len(near), toward, max_steps(i, client_w) < steps, clear is False, self.bad[i], -score,
                    (i - self.last - 1) % 8)
        self.last = min(range(8), key=key)
        near = [s for s in seen[self.last] if s <= max(steps, 1)]
        self.reach = max(near) if near else 0.0
        return self.last

    def result(self, idx, good):
        self.bad[idx] = max(0, self.bad[idx] - 1) if good else self.bad[idx] + 1


class Trip:
    def __init__(self, env, r_px, steps, mobs, far_sec, abort_hp, max_sec):
        self.env = env
        self.r_px, self.steps, self.mobs = r_px, steps, mobs
        self.far_sec, self.abort_hp, self.max_sec = far_sec, abort_hp, max_sec
        self.stuck = self.freed = 0
        self.detail = None  # why "leader": lost / moving
        self.hits, self.tried = [], []  # spots hit / spots dragged at all (a miss is never tried again)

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
            if any(math.hypot(p[0] - feet[0], p[1] - feet[1]) <= self._r()
                   and math.hypot(p[0] - char[0], p[1] - char[1]) > follow for p in e.boxes()):
                return "guard"
        elif e.clock() - self._seen_t >= LEADER_LOST_SEC and _dir is None:
            self.detail = "lost"
            return "leader"
        if e.leader_moving():
            self.detail = "moving"
            return "leader"
        return None

    def _walk(self, idx, px, boxes=()):
        """One click ``px`` screen px along ``idx``; -> steps walked (measured, else CLICK_STEPS x share).
        A click on a monster attacks it: the point moves along the line off every box (BOX_CLEAR_PX)."""
        e = self.env
        char = e.char()
        ux, uy = unit(idx)
        for n in (px, CLICK_PX, px * 0.5, CLICK_PX * 1.5):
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
        return w if w is not None else CLICK_STEPS * min(1.0, px / CLICK_PX)

    def _ladder(self, idx, phase, at):
        """Stuck: try the detours in order, each DETOUR_CLICKS clicks; -> True when one walked."""
        self.stuck += 1
        self._event("pull_stuck", phase=phase, at_steps=round(at, 1))
        for off in DETOURS:
            moved = 0.0
            for _ in range(DETOUR_CLICKS):
                w = self._walk((idx + off) % 8, CLICK_PX)
                if w is None:
                    return False
                moved += w
            ok = moved >= MOVED_STEPS * DETOUR_CLICKS
            self._event("pull_detour", phase=phase, deg=(off * 45 if off != 4 else 180), ok=ok)
            if ok:
                self.freed += 1
                return True
        return False

    # -- the trip
    def run(self, idx):
        """-> {"why", "mobs", "s", "stuck", "freed", "dir", "steps"}."""
        e = self.env
        self.t0 = self._seen_t = e.clock()
        w = e.view()[0]
        s_eff = min(self.steps, max_steps(idx, w))
        if s_eff < self.steps:
            self._event("pull_clamped", dir=idx, steps=self.steps, max=s_eff)
        self._event("pull_out", dir=idx, steps=s_eff)
        why, walked = self._out(idx, s_eff)
        if why is None:
            why = self._far(walked)
        following = e.following()
        self._event("pull_back", why=why, detail=self.detail, following=following, steps=round(walked, 1),
                    s=round(e.clock() - self.t0, 1))
        home = self._back(idx) if e.running() else None
        return {"why": why, "mobs": e.following(), "following_out": following, "s": round(e.clock() - self.t0, 1),
                "stuck": self.stuck, "freed": self.freed, "dir": idx, "steps": round(walked, 1), "home": home}

    def _out(self, idx, s_eff):
        """Straight out; -> (abort why or None at the far point, steps walked)."""
        e = self.env
        walked, still, stuck_n = 0.0, 0, 0
        start = e.leader()[1] or 0.0  # we start ~R px off the leader: S counts from here
        while e.running():
            why = self._abort()
            if why:
                return why, walked
            _feet, lsteps, _dir = e.leader()
            if walked >= s_eff or (lsteps is not None and lsteps >= s_eff + start):  # odometry short: the crown says
                break
            char = e.char()
            boxes = e.boxes()
            near = [p for p in boxes if math.hypot(p[0] - char[0], p[1] - char[1]) <= SKIP_PX * self._k()]
            if near:
                self._event("pull_skip_mob", n=len(near), at_steps=round(walked, 1))
            left = (s_eff - walked) * px_per_step(idx, e.view()[0])
            w = self._walk(idx, min(CLICK_PX, max(left, 40)), boxes)
            if w is None:
                break
            walked += w
            still = still + 1 if w < MOVED_STEPS else 0
            if still >= STUCK_CLICKS:
                still = 0
                stuck_n += 1
                if not self._ladder(idx, "out", walked) or stuck_n >= OUT_STUCK_MAX:
                    break  # this spot is as far as the ground lets us
        self._event("pull_far", steps=round(walked, 1), target=s_eff)
        return None, walked

    def _far(self, walked):
        """Hit what stands within R of us once each until M follow or K s; -> the pull_back why."""
        e = self.env
        t_far = e.clock()
        while e.running():
            # boxes next to us count only once we hit as many (an unhit monster standing by is no follower)
            if min(e.following(), len(self.hits)) >= self.mobs:
                return "enough"
            why = self._abort()
            if why:
                return why
            if e.clock() - t_far >= self.far_sec:
                return "far_wait"
            char = e.char()
            fresh = [p for p in e.boxes() if math.hypot(p[0] - char[0], p[1] - char[1]) <= self._r()
                     and all(math.hypot(p[0] - h[0], p[1] - h[1]) > HIT_SAME_PX for h in self.tried)]
            if not fresh:
                e.sleep(FAR_TICK)
                continue
            p = min(fresh, key=lambda q: math.hypot(q[0] - char[0], q[1] - char[1]))
            self.tried.append(p)
            if e.drag(p):
                # shortcut: a hit spot is remembered in screen px; the camera follows us when we step to it, so a
                # monster that moved > HIT_SAME_PX may get a second drag (harmless: it already follows)
                self.hits.append(p)
                self._event("pull_hit", n=len(self.hits), dist=round(math.hypot(p[0] - char[0], p[1] - char[1])))
                e.sleep(HIT_SEC)
                self._event("pull_follow", following=e.following())
        return "stop"

    def _back(self, idx):
        """Walk to R px of the leader; -> the iso distance px when we stopped, None if it never came in sight."""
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
                px = max(40 * self._k(), min(CLICK_PX * self._k() * 1.5, d - self._r()))
            else:
                px = CLICK_PX * self._k()
            if to is not None:
                home_dir = max(range(8), key=lambda i: unit(i)[0] * to[0] + unit(i)[1] * to[1])
                ux, uy = to
            else:
                ux, uy = unit(home_dir)
            e.walked()
            e.click((round(char[0] + ux * px), round(char[1] + uy * px)))
            if not e.sleep(CLICK_SEC):
                break
            w = e.walked()
            still = still + 1 if (w is not None and w < MOVED_STEPS) else 0
            if still >= STUCK_CLICKS:
                still = 0
                self._ladder(home_dir, "back", 0.0)
        self._event("pull_home", dist_px=None if last is None else round(last), arrived=False,
                    following=e.following(), s=round(e.clock() - t0, 1), stuck=self.stuck, freed=self.freed)
        return None
