"""PLAN 0.46 B2.3: find a monster the detector cannot see, with the mouse cursor.

Measured on the records (tests/eval_near_recall.py, input 416 = the game PC): even with the native-resolution
near crop, ~5% of the monsters the sword cursor confirms within 150 px have no detection box, and at night the
zone within 100 px was the worst (80% before the crop). The cursor is the only sensor that never misses them.

Two triggers, both rare: HP falling with no box next to us, and standing with no target for a while. One ring
is 8 directions x 2 radii, read like the label grid sweep (ONE cursor read per point, ~0.05 s) and the first
sword point is then confirmed by the full probe before anything is attacked - except within NEAR_NOW_PX,
where the ring read is the attack (PLAN 1.10).
rc13.11.2 (mG1RN30H/20261205_033835 t 139-195: a 블루 테일 20-110 px SE of the bow prince with no box, HP 307 ->
168, 26 rings, 3 ring_hit, 0 clicks - the fight hovered the spot again and the lizard had moved): a hit within
NEAR_NOW_PX or on an hp_falling sweep is attacked at once on THIS read (state["ring_now"], combat drags with the
cursor already read); hp_falling with no box within 150 px sweeps every COOLDOWN_HURT, NEAR_POINTS, then FEET_POINTS
(a low monster hides under the lower half of our sprite), then HURT_RADII - the inner circles even when the CPU is
busy - and those points next to us are never skipped / banned while HP falls (it walks back and forth there).
"""
import math
import time

from ..vision.geometry import BOTTOM_MARGIN, EDGE_MARGIN
from ..winapi.cursor import CursorProbe
from ..winapi.hotkeys import poll_escape
from .base import Feature
from .targeting import NEAR_KEEP, Target

DIRECTIONS = 8
# rc13.9 (201446 f_00023: a green lizard ~110 px from the elf with no box): the ring covers 60-150 px around us,
# 8 directions x (70, 130) px = 16 points (a sprite is ~40 px wide: each circle reads +-25 px of it).
RADII = (70, 130)
# One ring at most this often (the user: max 1 ring / 2 s).
COOLDOWN = 2.0
# rc13.10 (mG1RN30H/20261204_004836: process cpu 86-94 %, 3 cpu_throttle): over CPU_HIGH % the sweep waits
# COOLDOWN_BUSY and reads the inner circle only (8 hovers, not 16)
CPU_HIGH = 85.0
COOLDOWN_BUSY = 6.0
# PLAN 1.10: a sword this close is attacked on the ring read alone. On 20261128_001015 the second read
# (targeting.probe) rejected 21 of 26 ring sightings - swords at 40-60 px, 10.5 s idle, 5 ring_hit in 98 rings -
# and each rejection also blacklisted that very spot through _note_miss.
NEAR_NOW_PX = NEAR_KEEP
# rc12.1 (mSKCU724/r135815 t=145-189): four 10 s caps in a row on the same empty spot 45 px from the elf (the
# frames show no monster; the clicks walked it ~2 steps/s). A ring fight that ends on the cap / a walk without a
# kill line bans its spot for PHANTOM_SEC; a sword again within PHANTOM_R px of such a spot is saved as a
# "phantom" hard case (the cursor read "attack" on nothing - check the cursor classifier there).
PHANTOM_SEC = 60.0
PHANTOM_R = 24
PHANTOM_OUTCOMES = ("cap", "range_walk", "brake")  # rc12.5: brake = the click walked
NO_KILL_OUTCOMES = PHANTOM_OUTCOMES + ("ring_gone", "lost")
NEAR_POINTS = ((-20, 0), (20, 0), (0, -20), (0, 20))  # rc12.2, hit with no box next to us
COOLDOWN_HURT = 0.7  # rc13.11.2; rc13.11.9 A1c: 1.0 -> 0.7
FEET_POINTS = tuple((dx, dy) for dy in (10, 40, 70) for dx in (-40, -5, 30, 60))  # rc13.11.2
SWEEP_MAX_SEC = 1.0  # rc13.11.2: an hp_falling sweep reads this long, the next one goes on where it stopped
HURT_RADII = (35, 70, 130)  # rc13.11.2: busy CPU = the first two


def ring_points(cx, cy, gw, gh, radii=RADII, directions=DIRECTIONS):
    """Points on circles around the character, nearest radius first, inside the play area."""
    points = []
    for r in radii:
        for i in range(directions):
            angle = 2 * math.pi * i / directions
            x, y = int(cx + r * math.cos(angle)), int(cy + r * math.sin(angle))
            if EDGE_MARGIN < x < gw - EDGE_MARGIN and EDGE_MARGIN < y < gh - BOTTOM_MARGIN:
                points.append((x, y))
    return points


class RingProbeFeature(Feature):
    key = "ring"

    def __init__(self, ctx, clock=time.monotonic):
        super().__init__(ctx)
        self.clock = clock
        self._last = 0.0
        self.targeting = None  # set by the session (probe + hard cases live there)
        self._banned = []  # rc12.1: (x, y, until) client points of ring fights that found nothing
        self._duds = []  # rc12.1: (x, y) ring hits that ended without a kill, this hunt
        self._no_ban = None  # rc13.11.2: the last hit was a point next to us while HP fell
        self._resume = 0  # rc13.11.2: where the next hp_falling sweep starts

    def on_start(self):
        self._banned, self._duds = [], []

    def after_fight(self, point, outcome):
        """rc12.1: the session reports how a ring fight ended."""
        if self._no_ban is not None and tuple(point) == self._no_ban:
            return  # rc13.11.2: next to us while hit - the monster comes back to that very spot
        if outcome in NO_KILL_OUTCOMES:
            self._duds.append(tuple(point))
        if outcome in PHANTOM_OUTCOMES:
            self._banned.append((point[0], point[1], self.clock() + PHANTOM_SEC))
            self._event("ring_ban", point=list(point), outcome=outcome, sec=PHANTOM_SEC)

    def _near(self, spots, x, y):
        return any(math.hypot(x - sx, y - sy) <= PHANTOM_R for sx, sy, *_ in spots)

    def busy(self):
        return (self.ctx.state.get("cpu_pct") or 0.0) > CPU_HIGH

    def ready(self, urgent=False):
        gap = COOLDOWN_HURT if urgent else (COOLDOWN_BUSY if self.busy() else COOLDOWN)
        return self.clock() - self._last >= gap

    def sweep(self, rect, char, why, urgent=False):
        """Hover a ring around the character; returns a confirmed Target or None.

        The quick pass reads the cursor once per point (the full probe is ~0.2 s per miss, which is far too
        slow while something is hitting us); the first sword point is then re-read by targeting.probe, which
        is what every other attack path uses, so nothing is ever attacked on one cursor read alone."""
        if self.targeting is None or not self.ready(urgent):
            return None
        self._last = self.clock()
        now = self.clock()
        self._banned = [b for b in self._banned if b[2] > now]
        free = []
        if why == "hp_falling":  # rc12.2: a monster standing ON the character is closer than the 45 px circle
            free = [(char[0] + dx, char[1] + dy) for dx, dy in NEAR_POINTS + FEET_POINTS]
            radii = HURT_RADII[:2] if self.busy() else HURT_RADII
        else:
            radii = RADII[:1] if self.busy() else RADII
        points = free + ring_points(char[0], char[1], rect.w, rect.h, radii=radii)
        from .leader import standing
        if standing(self.targeting) and not self.targeting.ranged():
            # rc13.11.23: a sword standing by the leader hits only what is next to it (a 130 px ring hit walked 23 px)
            points = [p for p in points if self.targeting.in_hand_reach(p, char, rect)]
        # hit: the points within NEAR_NOW_PX of us are never skipped for a ban (it walks back and forth there)
        close = {p for p in points if free and math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_NOW_PX}
        points = [p for p in points if p in close or not self._near(self._banned, *p)]
        if free:
            start = self._resume if self._resume < len(points) else 0
            points = points[start:]
        t0, done = time.monotonic(), 0
        settle = self.account.scan.hover_settle
        self.input.release_left()
        found = cursor = None
        banned = getattr(self.targeting, "is_banned", None)
        on_player = getattr(self.targeting, "on_player", None)
        for x, y in points:
            poll_escape(self.ctx)
            if not self.ctx.running:
                break
            if (x, y) not in close and callable(banned) and banned((x, y)):
                continue  # rc13.10.2: a refused name (pet / chest) / a wall spot is not swept again
            if callable(on_player) and on_player((x, y)):
                continue  # rc13.11.11 B1: the attack cursor on the leader / a member
            self.input.move(*rect.to_screen(x, y))
            time.sleep(settle)
            cursor = CursorProbe.current_hash()
            done += 1
            if self.ctx.cursors.is_attack(cursor):
                found = (x, y)
                break
            if free and time.monotonic() - t0 >= SWEEP_MAX_SEC:
                break  # the beat goes on (HP, frames); the next sweep starts at the next point
        if free:
            self._resume = 0 if found or done >= len(points) else start + done
        self._event("ring_probe", why=why, points=len(points), found=bool(found))
        if found is None:
            return None
        dist = math.hypot(found[0] - char[0], found[1] - char[1])
        self._no_ban = found if found in close else None
        if dist <= NEAR_NOW_PX or why == "hp_falling":
            target = Target(found[0], found[1], *rect.to_screen(*found))
            self.ctx.state["ring_now"] = (found, cursor)  # rc13.11.2: combat drags on this read, no hover first
        else:
            target = self.targeting.probe([found], rect)
            if target is None:
                return None
        self.log(f"cursor ring found a monster at {found} ({dist:.0f}px, {why})")
        self._event("ring_hit", point=list(found), dist=round(dist), why=why)
        hard = getattr(self.ctx, "hard_case", None)
        if hard is not None:
            hard(rect, found, kind="phantom" if self._near(self._duds, *found) else "ring", src=why)
        return target

    def _event(self, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count(kind)
            rec.event(kind, **data)
