"""rc13.10 knight = the party's tank (user 03/12 22:32): fight what is next to the group first, pull only when the
group is clean.

- The group = the leader's crown on screen (the wizard) + the party members' bodies seen on screen
  (party_bars.members anchors + MEMBER_DY). Its centre = the crown, or half way between the crown and the nearest
  member when one is seen.
- Target order (``order``): a box within THREAT_STEPS of a member first (it is hitting them), then by the distance to
  the nearest member, a tie (TIE_STEPS) by the distance to us.
- Pull (``Pull``): only when no box stands within ``scan.tank_guard_steps`` of the centre - the nearest box out to
  ``scan.tank_pull_steps``, ONE drag on it (the game walks there and hits), then walk back to the centre; aborts on
  HP < ABORT_HP %, a new box near the group, the leader walking, or PULL_REACH_SEC without reaching it.
Steps on screen are isometric (targeting.iso_dist / STEP_PX). Events pull_start / pull_hit / pull_back / pull_abort.
"""
import math

from ..vision import drift
from .targeting import MELEE_DIST, MEMBER_DY

STEP_PX = 20.0  # isometric px per step at 1280 (vision/drift: a cell is 40 x 20)
THREAT_STEPS = 2.0
TIE_STEPS = 0.5
ABORT_HP = 50
PULL_REACH_SEC = 6.0
BACK_SEC = 6.0
BACK_CLICK_SEC = 0.7
HOME_STEPS = 2.0  # back = within this of the centre
CHASERS_PX = 120  # boxes this close on the way back follow us


def steps(a, b, client_w=1280):
    return drift.iso_steps(a[0] - b[0], a[1] - b[1], client_w)  # rc13.11.21: the one step unit


def group_points(crown, team):
    """The crown + the members' bodies (anchors of party_bars.members are over the head: + MEMBER_DY)."""
    pts = [tuple(crown)] if crown else []
    return pts + [(m[0], m[1] + MEMBER_DY) for m in (team or ())]


def center(crown, team):
    pts = group_points(crown, team)
    if not pts:
        return None
    if not crown or len(pts) == 1:
        return pts[0]
    other = min(pts[1:], key=lambda p: math.hypot(p[0] - crown[0], p[1] - crown[1]))
    return ((crown[0] + other[0]) / 2.0, (crown[1] + other[1]) / 2.0)


def order(boxes, group, char):
    """Boxes, the group's threats first (see the module doc). No group = nearest us first."""
    if not group:
        return sorted(boxes, key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]))

    def key(p):
        to_group = min(steps(p, g) for g in group)
        return (to_group > THREAT_STEPS, round(to_group / TIE_STEPS), steps(p, char))
    return sorted(boxes, key=key)


def pull_target(boxes, mid, guard_steps, max_steps):
    """The box to pull, or None: nothing may stand within guard_steps of the centre, the nearest one out to
    max_steps is pulled."""
    if mid is None or not boxes:
        return None
    if any(steps(p, mid) <= guard_steps for p in boxes):
        return None
    far = [p for p in boxes if steps(p, mid) <= max_steps]
    return min(far, key=lambda p: steps(p, mid)) if far else None


class Pull:
    """One pull trip, driven by the session for a knight (scan.tank_pull). ``env`` gives what a trip needs; tests pass
    doubles: boxes() / char() / center() / hp() / leader_moving() / drag(point) -> bool / click(point) / sleep(s) /
    event(kind, **data) / clock()."""

    def __init__(self, env, guard_steps, max_steps):
        self.env, self.guard, self.max = env, guard_steps, max_steps

    def _abort(self, reason, target_now=None):
        e = self.env
        if e.hp() is not None and e.hp() < ABORT_HP:
            return "hp"
        mid = e.center()
        if mid is not None and any(steps(p, mid) <= self.guard for p in e.boxes()
                                   if target_now is None or math.hypot(p[0] - target_now[0], p[1] - target_now[1]) > 40):
            return "group_threat"
        if e.leader_moving():
            return "leader_moving"
        return reason

    def run(self):
        """-> "hit" (pulled and back), "abort:<why>" or None (nothing to pull)."""
        e = self.env
        mid, char = e.center(), e.char()
        target = pull_target(e.boxes(), mid, self.guard, self.max)
        if target is None:
            return None
        e.event("pull_start", target_dist_group=round(steps(target, mid), 1), steps=round(steps(target, char), 1))
        if not e.drag(target):
            e.event("pull_abort", reason="no_attack_cursor")
            return "abort:no_attack_cursor"
        t0, hit = e.clock(), False
        while e.clock() - t0 < PULL_REACH_SEC:
            why = self._abort(None)
            if why:
                e.event("pull_abort", reason=why)
                self._back()
                return f"abort:{why}"
            char = e.char()
            near = [p for p in e.boxes() if math.hypot(p[0] - char[0], p[1] - char[1]) <= MELEE_DIST]
            if near:
                hit = True
                e.event("pull_hit")
                break
            e.sleep(0.2)
        if not hit:
            e.event("pull_abort", reason="too_far")
            self._back()
            return "abort:too_far"
        return "hit" if self._back() else "abort:back"

    def _back(self):
        e, t0 = self.env, self.env.clock()
        while e.clock() - t0 < BACK_SEC:
            mid, char = e.center(), e.char()
            if mid is None or steps(char, mid) <= HOME_STEPS:
                chasers = sum(1 for p in e.boxes() if math.hypot(p[0] - char[0], p[1] - char[1]) <= CHASERS_PX)
                e.event("pull_back", s=round(e.clock() - t0, 1), chasers=chasers)
                return True
            e.click(mid)
            e.sleep(BACK_CLICK_SEC)
        e.event("pull_back", s=round(e.clock() - t0, 1), arrived=False)
        return False
