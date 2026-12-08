"""3.0-L v2: the hunt start is the party LEADER (scan.home_mode "leader"), read off the minimap every scan.

records_game/mG1RN30H/r232815: right after lure_home the crown was still ~25 steps away - the click-counted
offset (2 steps per walk click, clicks every 0.18 s) read 31.5 -> 0 in 3 s. So whenever the crown is seen
(vision/party_minimap.read) the walk offset is SET from it (offset = character - leader), and everything that
measures "from the start" (range, guard spot, pull_start limit, walk home) measures from the leader.

rc11 (field records m6TSP63T/r010326 elf, mG1RN30H/r010322 prince):
- we are the leader ONLY when the party panel shows the small crown on our own row (party_minimap.self_is_leader,
  LEADER_PANEL_READS reads in a row); the old "the crown walked with us" guess fired wrongly on both machines;
- the crown unseen for longer than LOST_SEC = no walking by counted clicks: ``state["leader_lost"]`` -> a ranged
  class stands, the knight stops luring and fights what comes; until then a walk home goes on toward where the
  crown was last seen (the offset carries on from the last read);
- "there" = ARRIVE_STEPS (2.5) on ARRIVE_READS reads in a row, "away" = LEAVE_STEPS (4): hysteresis
  (the elf's walk home stuck at 2.1 > 2.0 for 21 clicks).
"""
import math
import statistics
import time

from ..config.models import MOVE_RANGE_MELEE
from ..vision import minimap, party_minimap, party_screen
from ..vision.geometry import direction_index

# rc11.1: for EVERY home_mode (exploration.GO_HOME_STOP / GO_HOME_START): m6TSP63T/20261129_023102 walked home
# on the click offset, stopped only at <= 1 step, and each click counts 2 -> W/E/W/E at 1.0-1.1 for 10 s.
ARRIVE_STEPS = 2.0  # rc12.5: stop within 2 steps (the screen crown reads the last steps exactly)
ARRIVE_READS = 2
LEAVE_STEPS = 4.0
LOST_SEC = 3.0
LEADER_PANEL_READS = 2
LOG_SEC = 5.0  # rc12.4: event leader_steps this often (leader_seen fires only when the crown reappears)
# rc12.5 (mG1RN30H/20261130_020417 + 021013): the minimap crown hides under our arrow near the leader.
NEAR_SNAP = 3.0  # crown unseen on the minimap AND on screen right after a read this close = beside us (0 steps)
LEARN_MIN = 5.0  # the minimap read is trusted to learn the leader's bar height only this far out
LEARN_N = 15
EDGE_MM = 12  # minimap px (1280 grid) from the minimap edge = about to lose the crown
# rc13.8: the leader's distance must move with the hunt. The same reading for STALE_SEC while the odometry says
# WE walked STALE_STEPS = the crown read is stale (event leader_stale, summary leader_stale_s).
STALE_SEC = 10.0
STALE_STEPS = 1.0
FOLLOW_SLACK = 2.0  # steps past move_range before the hunt stops to follow the leader
FIGHT_SLACK = 4.0  # rc13.10.1: a fight (or a monster in reach) goes on until the leader is past leash + this
# rc13.9: the odometry carries the last crown position at most ODO_MAX_SEC (then: lost); a leader walking faster than
# MOVING_STEPS_S steps/s (two real reads >= MOVING_GAP_SEC apart, odometry coordinates) is followed at once, past
# ARRIVE_STEPS, between fights (follow()).
ODO_MAX_SEC = 5.0
MOVING_STEPS_S = 1.0
MOVING_GAP_SEC = 1.0
# rc13.10.1 (20261204_031912: the crown read jumped S 11 <-> NE 5 steps every beat, the walk went back and forth): one
# track - a real read more than JUMP_STEPS from the last one is taken only when the next read repeats it (event
# leader_jump otherwise; the old reading stands).
JUMP_STEPS = 4.0
JUMP_FRESH_SEC = 2.0  # only reads this close in time are compared (a pull trip walks 9 steps between two reads)


class LeaderHome:
    def __init__(self, ctx, clock=time.monotonic):
        self.ctx = ctx
        self.clock = clock
        self.on_start()

    def on_start(self):
        self.vec = None  # (dx, dy) minimap px to the leader on the last read, None = not seen
        self.seen = False  # seen at least once this hunt
        self.self_leader = False
        self._seen_t = None
        self._near = 0
        self._panel = 0  # reads in a row with the panel crown on our own row
        self._log_t = None
        self._last = None  # the last real read (minimap or screen), never cleared by a miss
        self.src = None  # where self.vec came from: screen / minimap / beside / odometry
        self.point = None  # rc13.8: the crown's client px when it was read ON SCREEN (targeting skips boxes there)
        self.stale_s = 0.0  # rc13.8: seconds the reading stood still while we walked
        self._same = None  # (steps, since when, odometry position then)
        self.world = None  # (odometry epoch, leader position in odometry minimap px) at the last real read
        self.moving = False  # rc13.9: the leader walks > MOVING_STEPS_S steps/s
        self._walk = None  # (time, epoch, leader world position) of the read the speed is measured from
        self.bar_dy = party_screen.BAR_DY
        self._bar = []
        self._jump = None  # rc13.10.1: a far read waiting for its repeat
        self.ctx.state["leader"], self.ctx.state["leader_mode"] = None, False
        self.ctx.state["leader_lost"] = False

    def wanted(self):
        scan = self.ctx.account.scan
        # rc13.10 (mG1RN30H/20261204_004836: a sword prince with move_range 0 read the crown in 0 of 242 frames -
        # never asked): a sword fighter follows the leader whatever move_range says
        return scan.home_mode == "leader" and (scan.move_range > 0 or self.sword() or self.wizard()) and not self.self_leader

    def sword(self):
        kind = getattr(self.ctx.account, "weapon_kind", None)
        return callable(kind) and kind() == "sword"

    def wizard(self):
        """rc13.11.15: a support wizard (move_range 0) that does not lead stands with the leader like everybody else."""
        return getattr(self.ctx.account, "character_class", None) == "wizard"

    def body(self, client_w=None):
        """rc13.10: the leader's feet on screen - ``point`` is the crown over its HP bar, bar_dy px higher."""
        p = getattr(self, "point", None)
        if p is None:
            return None
        return (p[0], p[1] + self.bar_dy * (client_w or minimap.BASE_W) / minimap.BASE_W)

    def leash(self):
        """Steps from the leader before the hunt stops to follow: move_range, a sword with 0 = MOVE_RANGE_MELEE."""
        return self.ctx.account.scan.move_range or (MOVE_RANGE_MELEE if self.sword() or self.wizard() else 0)

    def active(self):
        return self.wanted() and self.seen

    def lost(self):
        """Seen once, not for LOST_SEC: stand, never walk by counted clicks."""
        return self.active() and self.vec is None and self.clock() - self._seen_t > LOST_SEC

    def steps(self, vec=None):
        vec = vec or self.vec
        return None if vec is None else math.hypot(*vec) / (self.ctx.account.scan.step_mm or minimap.STEP_MM)

    def arrived(self):
        return self._near >= ARRIVE_READS

    def _event(self, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.event(kind, **data)
            rec.count(kind)

    def _check_stale(self, vec, odo, now):
        """rc13.8: the same distance for STALE_SEC while the odometry walked STALE_STEPS - the read is not
        following the hunt (024358: 8.0 steps for 200 s). Event leader_stale, once per episode."""
        steps = self.steps(vec)
        pos = odo.pos if odo is not None and odo.pos is not None else None
        if steps is None:
            self._same = None
            return
        if self._same is None or abs(self._same[0] - steps) > 0.3:
            self._same = (steps, now, pos)
            return
        walked = (self.steps((pos[0] - self._same[2][0], pos[1] - self._same[2][1]))
                  if pos is not None and self._same[2] is not None else None)
        held = now - self._same[1]
        if held >= STALE_SEC and (walked or 0.0) >= STALE_STEPS:
            self.stale_s += held
            self._event("leader_stale", steps=round(steps, 1), seconds=round(held, 1),
                        walked=round(walked, 1), src=self.src)
            self._same = (steps, now, pos)

    def far(self, slack=FOLLOW_SLACK):
        """rc13.8: steps past move_range + ``slack`` the leader is, or None (not seen / not following)."""
        if not self.active() or self.vec is None:
            return None
        steps = self.steps()
        limit = self.leash() + slack
        return steps if steps is not None and steps > limit else None

    def follow(self):
        """rc13.9: steps to walk toward the leader before the next target, or None: far(), or the leader walking
        away (moving) and farther than ARRIVE_STEPS."""
        far = self.far()
        if far is not None or not self.moving or not self.active() or self.vec is None:
            return far
        steps = self.steps()
        return steps if steps is not None and steps > ARRIVE_STEPS else None

    def _one_track(self, vec, src):
        """rc13.10.1: True = this real read is JUMP_STEPS off the last accepted one and is held back (event
        leader_jump) until the next read repeats it.
        shortcut: compares reads relative to us (no odometry correction) - a click walks < JUMP_STEPS between reads."""
        old = self._seen_t is None or self.clock() - self._seen_t > JUMP_FRESH_SEC
        if (vec is None or self.vec is None or old
                or self.steps((vec[0] - self.vec[0], vec[1] - self.vec[1])) <= JUMP_STEPS):
            self._jump = None
            return False
        if self._jump is not None and self.steps((vec[0] - self._jump[0], vec[1] - self._jump[1])) <= JUMP_STEPS:
            self._jump = None  # the same far place twice in a row: the leader really is there
            return False
        self._jump = vec
        self._event("leader_jump", steps=round(self.steps(vec), 1), kept=round(self.steps(), 1), src=src)
        return True

    def _speed(self, now):
        """rc13.9: the leader's own speed from two real reads in odometry coordinates -> self.moving."""
        if self.world is None:
            return
        epoch, pos = self.world
        w = self._walk
        if w is None or w[1] != epoch:
            self._walk = (now, epoch, pos)
            return
        if now - w[0] < MOVING_GAP_SEC:
            return
        self.moving = self.steps((pos[0] - w[2][0], pos[1] - w[2][1])) / (now - w[0]) > MOVING_STEPS_S
        self._walk = (now, epoch, pos)

    def _near_snap(self, odo, now):
        """The last real read was within NEAR_SNAP and we have not walked off since (odometry), or - without it -
        it is under LOST_SEC old."""
        if self._last is None or self.steps(self._last[0]) > NEAR_SNAP:
            return False
        at = self._last[2]
        if at is not None and odo is not None and odo.pos is not None and odo.epoch == at[0]:
            return self.steps((odo.pos[0] - at[1][0], odo.pos[1] - at[1][1])) <= NEAR_SNAP
        return now - self._last[1] <= LOST_SEC

    def update(self, frame, client_w, minimap_on=True, char=None, odo=None):
        """One picture: read the panel and the crown; when the crown is there, offset = character - leader.

        rc13.5: the minimap crown first, the crown over the leader's HP bar on screen else (rc12.5 had it the other
        way round); neither -> right next to us when the last read was within NEAR_SNAP, else the last position + the
        odometry (``odo``); nothing at all -> not seen (lost after LOST_SEC)."""
        if not self.wanted():
            return
        mine = party_minimap.self_is_leader(frame) if frame is not None else None
        self._panel = self._panel + 1 if mine else 0
        if self._panel >= LEADER_PANEL_READS:
            self.self_leader = True
            self.ctx.state["leader"], self.ctx.state["leader_mode"], self.ctx.state["leader_lost"] = None, False, False
            self.ctx.state["offset"] = (0.0, 0.0)  # we are where the group is
            self.ctx.log("the party panel shows the crown on our own row: we lead - home = where we stand now")
            self._event("leader_self", source="party_panel")
            return
        mm = party_minimap.read(frame) if frame is not None and minimap_on else None
        self.point = party_screen.find(frame, char) if frame is not None and char is not None else None
        scr = party_screen.vec_of(self.point, char, frame.shape[1], self.bar_dy) if self.point else None
        if mm is not None and scr is not None and self.steps(mm) >= LEARN_MIN:
            self._bar = (self._bar + [self.bar_dy + (mm[1] - scr[1]) * minimap.SCALE])[-LEARN_N:]
            self.bar_dy = statistics.median(self._bar)  # this leader's sprite height (px at 1280)
        # rc13.5: the minimap crown first (034542: 134 of 140 reads came from the screen crown, 5 from the minimap)
        vec, src = (mm, "minimap") if mm is not None else (scr, "screen") if scr is not None else (None, None)
        if self._one_track(vec, src):
            return  # rc13.10.1: a jump waits for its repeat - nothing changes on this read
        if vec is not None and odo is not None and odo.pos is not None:
            self.world = (odo.epoch, (odo.pos[0] + vec[0], odo.pos[1] + vec[1]))
        now = self.clock()
        if vec is None and self._near_snap(odo, now):
            vec, src = (0.0, 0.0), "beside"  # hidden under our own arrow / sprite: we stand on the leader
        if src in ("screen", "minimap"):
            self._speed(now)
        if (vec is None and self.world is not None and odo is not None and odo.pos is not None
                and odo.epoch == self.world[0] and self._last is not None and now - self._last[1] <= ODO_MAX_SEC):
            vec, src = (self.world[1][0] - odo.pos[0], self.world[1][1] - odo.pos[1]), "odometry"
        if src in ("screen", "minimap"):
            self._last = (vec, now, (odo.epoch, odo.pos) if odo is not None and odo.pos is not None else None)
        self._check_stale(vec, odo, now)
        if self._log_t is None or now - self._log_t >= LOG_SEC:
            self._log_t = now  # rc12.4: proof that every scan reads the crown afresh (r235758: 2 leader_seen in 310 s)
            self._event("leader_steps", steps=round(self.steps(vec), 1) if vec is not None else None, src=src)
        self.src = src
        if vec is None:
            self.vec, self._near = None, 0
            self.ctx.state["leader"] = None
            self.ctx.state["leader_lost"] = self.lost()
            if self.ctx.state["leader_lost"]:
                self.ctx.state["offset"] = (0.0, 0.0)  # rc12.5: nothing known - move_range around ourselves
            return
        steps = self.steps(vec)
        if self.vec is None:
            from .exploration import NAMES  # exploration -> targeting -> here: import at use
            idx = direction_index(*vec)
            self._event("leader_seen", steps=round(steps, 1), dir=NAMES[idx] if idx is not None else "-")
        k = minimap.SCALE * client_w / minimap.BASE_W  # client px per minimap px
        self.vec, self.seen, self._seen_t = vec, True, self.clock()
        self._near = self._near + 1 if steps <= ARRIVE_STEPS else 0
        self.ctx.state["offset"] = (-vec[0] * k, -vec[1] * k)
        self.ctx.state["leader"], self.ctx.state["leader_mode"], self.ctx.state["leader_lost"] = vec, True, False
