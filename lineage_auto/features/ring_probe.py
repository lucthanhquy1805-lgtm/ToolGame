"""PLAN 0.46 B2.3: find a monster the detector cannot see, with the mouse cursor.

Measured on the records (tests/eval_near_recall.py, input 416 = the game PC): even with the native-resolution
near crop, ~5% of the monsters the sword cursor confirms within 150 px have no detection box, and at night the
zone within 100 px was the worst (80% before the crop). The cursor is the only sensor that never misses them.

Two triggers, both rare: HP falling with no box next to us, and standing with no target for a while. One ring
is 8 directions x 2 radii, read like the label grid sweep (ONE cursor read per point, ~0.05 s) and the first
sword point is then confirmed by the full probe before anything is attacked - except within NEAR_NOW_PX,
where the ring read is the attack (PLAN 1.10).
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

    def on_start(self):
        self._banned, self._duds = [], []

    def after_fight(self, point, outcome):
        """rc12.1: the session reports how a ring fight ended."""
        if outcome in NO_KILL_OUTCOMES:
            self._duds.append(tuple(point))
        if outcome in PHANTOM_OUTCOMES:
            self._banned.append((point[0], point[1], self.clock() + PHANTOM_SEC))
            self._event("ring_ban", point=list(point), outcome=outcome, sec=PHANTOM_SEC)

    def _near(self, spots, x, y):
        return any(math.hypot(x - sx, y - sy) <= PHANTOM_R for sx, sy, *_ in spots)

    def busy(self):
        return (self.ctx.state.get("cpu_pct") or 0.0) > CPU_HIGH

    def ready(self):
        return self.clock() - self._last >= (COOLDOWN_BUSY if self.busy() else COOLDOWN)

    def sweep(self, rect, char, why):
        """Hover a ring around the character; returns a confirmed Target or None.

        The quick pass reads the cursor once per point (the full probe is ~0.2 s per miss, which is far too
        slow while something is hitting us); the first sword point is then re-read by targeting.probe, which
        is what every other attack path uses, so nothing is ever attacked on one cursor read alone."""
        if self.targeting is None or not self.ready():
            return None
        self._last = self.clock()
        now = self.clock()
        self._banned = [b for b in self._banned if b[2] > now]
        points = ring_points(char[0], char[1], rect.w, rect.h, radii=RADII[:1] if self.busy() else RADII)
        if why == "hp_falling":  # rc12.2: a monster standing ON the character is closer than the 45 px circle
            points = [(char[0] + dx, char[1] + dy) for dx, dy in NEAR_POINTS] + points
        points = [p for p in points if not self._near(self._banned, *p)]
        settle = self.account.scan.hover_settle
        self.input.release_left()
        found = None
        banned = getattr(self.targeting, "is_banned", None)
        for x, y in points:
            poll_escape(self.ctx)
            if not self.ctx.running:
                break
            if callable(banned) and banned((x, y)):
                continue  # rc13.10.2: a refused name (pet / chest) / a wall spot is not swept again
            self.input.move(*rect.to_screen(x, y))
            time.sleep(settle)
            if self.ctx.cursors.is_attack(CursorProbe.current_hash()):
                found = (x, y)
                break
        self._event("ring_probe", why=why, points=len(points), found=bool(found))
        if found is None:
            return None
        dist = math.hypot(found[0] - char[0], found[1] - char[1])
        if dist <= NEAR_NOW_PX:
            target = Target(found[0], found[1], *rect.to_screen(*found))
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
