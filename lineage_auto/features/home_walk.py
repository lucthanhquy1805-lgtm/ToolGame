"""rc12.4: a melee class walking back to the leader gets STUCK - find out why and get round it, never give up.

mG1RN30H/r235758 t=118-170: 53 walk clicks N, the crown 6.7 steps N on every read, the picture still. f_00099 /
f_00100: 2-3 orcs 50-70 px N of the prince, right between it and the leader - monsters block the way and the old
walk only clicked N again (20 s a go, no fight: the orcs were "out of range" of the crown).

Per homing click (``step``): the ground (vision/drift) or the minimap moved >= MOVED_STEPS, or the crown came
CLOSER_STEPS nearer = progress. STUCK_CLICKS clicks without progress = stuck:
a) a box <= MELEE_DIST, or within BLOCK_PX and BLOCK_DEG of the way home -> fight it (the one on the way first),
   then walk on; surrounded = one after the other until a way opens;
b) no box: try the way home turned 45 / -45 / 90 / -90 deg (one walk direction = 45 deg), TURN_CLICKS each; a turn
   that moves is kept TURN_KEEP clicks more, then straight again; failed turns are not tried again until the crown
   gets nearer; all failed = one click straight back (2 steps), then the other side first.
No click limit. ``warn_due`` says when to log go_home_stuck (every WARN_SEC).
"""
import math
import time

from ..vision import minimap
from ..vision.drift import drift_steps
from ..vision.geometry import WALK_DIRECTIONS
from .targeting import MELEE_DIST

STUCK_CLICKS = 3
MOVED_STEPS = 1.0
CLOSER_STEPS = 0.5
BLOCK_PX = 150
BLOCK_DEG = 60
TURNS = (1, -1, 2, -2)  # walk-direction indexes off the way home: 45 / 90 deg either side
TURN_CLICKS = 2
TURN_KEEP = 1
WARN_SEC = 10.0


def _dir_vec(idx):
    dx, dy = WALK_DIRECTIONS[idx % len(WALK_DIRECTIONS)]
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def blocker(boxes, char, idx):
    """The box in the way home (direction index ``idx``) or right next to us, the one on the way first; None."""
    hx, hy = _dir_vec(idx)
    best = None
    for p in boxes or ():
        dx, dy = p[0] - char[0], p[1] - char[1]
        d = math.hypot(dx, dy)
        if d == 0 or d > BLOCK_PX:
            continue
        ahead = (dx * hx + dy * hy) / d >= math.cos(math.radians(BLOCK_DEG))
        if not ahead and d > MELEE_DIST:
            continue
        key = (not ahead, d)
        if best is None or key < best[0]:
            best = (key, (int(p[0]), int(p[1])))
    return best[1] if best else None


def moved_steps(prev, frame, step_mm=None):
    """Steps walked between two grabs: the larger of the ground and the minimap reads (either one moving = moved)."""
    if prev is None or frame is None:
        return None
    reads = [drift_steps(prev, frame), minimap.walked_steps(prev, frame, step_mm)]
    reads = [r for r in reads if r is not None]
    return max(reads) if reads else None


class Unstick:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.warn_t = None
        self.reset()

    def reset(self):
        self.base = None  # (steps to the leader or None, frame) at the last click
        self.still = 0  # straight clicks in a row without progress
        self.failed = set()  # turns (offsets in TURNS) that did not move, this stuck spot
        self.turn = None  # [offset, clicks made, moved]
        self.side = 1
        self.cause = None
        self.tried = []

    def step(self, away, frame, idx, boxes, char, step_mm=None, seen=True):
        """Before a homing click: -> ("walk", direction index) or ("block", box point).

        ``away`` = steps to the leader (only trusted when ``seen``: a click-counted offset 'gets nearer' standing)."""
        progress, closer, first = False, False, self.base is None
        if not first:
            moved = moved_steps(self.base[1], frame, step_mm)
            closer = seen and away is not None and self.base[0] is not None and self.base[0] - away >= CLOSER_STEPS
            progress = closer or (moved is not None and moved >= MOVED_STEPS)
        self.base = (away if seen else None, frame)
        if closer:
            self.failed.clear()
        if self.turn is not None:  # [offset, clicks made that way, moved]; measured here = the last click
            off, n, ok = self.turn
            ok = ok or progress
            if ok and n >= 1 + TURN_KEEP:
                self.turn, self.still = None, 0  # it moved and walked on a bit: straight home again
                return "walk", idx
            if ok or n < TURN_CLICKS:
                self.turn = [off, n + 1, ok]
                return "walk", (idx + off) % 8
            self.failed.add(off)  # TURN_CLICKS that way without a move
            self.turn = None
            return self._unstick(idx, boxes, char)
        if progress or first:
            self.still = 0
        else:
            self.still += 1
        if self.still >= STUCK_CLICKS:
            return self._unstick(idx, boxes, char)
        return "walk", idx

    def _unstick(self, idx, boxes, char):
        self.still = 0
        p = blocker(boxes() if callable(boxes) else boxes, char, idx)
        if p is not None:
            self.cause = "mob_block"
            return "block", p
        self.cause = "obstacle"
        order = [t * self.side for t in TURNS]
        for off in order:
            if off not in self.failed:
                self.turn = [off, 1, False]
                self.tried.append(off * 45)
                return "walk", (idx + off) % 8
        # every turn failed: one click straight back, then the other side first
        self.failed.clear()
        self.side = -self.side
        self.tried.append(180)
        return "walk", (idx + 4) % 8

    def warn_due(self):
        if self.cause is None:
            return False
        now = self.clock()
        if self.warn_t is None or now - self.warn_t >= WARN_SEC:
            self.warn_t = now
            return True
        return False
