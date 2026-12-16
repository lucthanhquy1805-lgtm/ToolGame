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
from ..vision import minimap, party_bars, party_minimap, party_screen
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
# rc13.10.1 (20261204_031912: the crown read jumped S 11 <-> NE 5 steps every beat) / rc13.11.23
# (m6TSF63T/20261210_022942: 24 leader_jump in 20 s, screen and minimap mixed, 3.5 -> 13.8 -> 6.1 -> 12.0
# steps with the leader standing; the walk ran E / W / NW / S after every number): the crown a decision uses is the
# MEDIAN of the last HIST_N reads of ONE source (screen first, else minimap) within HIST_SEC, each moved by our own
# odometry walk since; a read more than MEDIAN_JUMP_STEPS off it is dropped (leader_jump) until REPEAT_N more reads
# of that source repeat it (a leader that really moved).
HIST_N = 3  # rc13.11.24: 5 lagged a walking leader by ~1 s
HIST_SEC = 3.0
MEDIAN_JUMP_STEPS = 3.0
REPEAT_N = 2
# rc13.11.23 two states: STAND (no ground click at all, whatever else wants one) and FOLLOW (walk straight at the
# crown, stop at once within scan.leader_stop_px). rc13.11.24 (user: "the leader moves, the character moves, always
# 80 px - not after a while"): FOLLOW starts once the filtered crown is past stop_px + FOLLOW_START_SLACK_PX (read
# noise) for FOLLOW_AFTER_SEC - move_range no longer delays it.
FOLLOW_AFTER_SEC = 0.0  # rc13.11.26: the median of 3 reads is the noise filter - no extra wait
STOP_BAND_PX = 15  # rc13.11.26: within +-this of stop_px = on the ring (the crown read wobbles ~10 px)
FOLLOW_START_SLACK_PX = 0  # rc13.11.26 (user: "that distance at ANY time"): past stop_px = follow; the 0.3 s + the
# median absorb the read noise, a follow click ends stop_px / 2 short of the crown (the margin back)
GUARD_FIGHT_SLACK = 1.25  # rc13.11.26: a pull sword's fight holds the follow while the crown is this x the zone near
PULL_QUIET_SEC = 10.0  # rc13.11.26: no step out of the ring this long after a pull trip came home (its monsters come)
# rc13.11.29 (user: "melee leans to PROTECTING the leader, the zone is a radius FROM THE LEADER, no error"): the zone's
# centre = the leader's feet (crown + bar_dy), a monster's point = its box's feet; the last crown read holds the zone
# ZONE_HOLD_SEC after the crown hides (a fight under way is not dropped), past it = no zone.
ZONE_HOLD_SEC = 3.0  # rc13.11.38: the default of scan.leader_memory_sec
# shortcut: the detector gives box centres only (no height) - a monster's feet = centre + MOB_FOOT_DY px (orc boxes
# ~60 px tall at 1280); pass box= when a real box is at hand. Upgrade: carry box bottoms through yolox_mobs.detect.
MOB_FOOT_DY = 30
LEADER_HIT_PX = 60  # a monster's feet this close to the leader's = hitting it
LEADER_HIT_PCT = 3  # the leader's party bar this many % under its best of the last LEADER_HIT_SEC = hit
LEADER_HIT_SEC = 2.0
GUARD_CLEAR_SEC = 2.0
LEADER_HP_EVERY = 0.5
# rc13.11.30 F2: a monster outside the zone coming at the leader (feet-to-feet distance down INTERCEPT_CLOSER_PX over
# INTERCEPT_READS reads within INTERCEPT_SEC, inside the zone within INTERCEPT_ETA_SEC) is met at the zone's edge
# (R - INTERCEPT_IN_PX from the leader on its line); a box is the same monster read to read within TRACK_MATCH_PX.
INTERCEPT_CLOSER_PX = 40
INTERCEPT_READS = 3
INTERCEPT_SEC = 1.5
INTERCEPT_ETA_SEC = 2.0
INTERCEPT_IN_PX = 40
INTERCEPT_WATCH_SEC = 0.6  # a box seen outside the zone is watched this long before a lure trip (it may be coming)
TRACK_MATCH_PX = 60
# rc13.11.30 F3: the side monsters come in from - 8 directions round the leader, +1 per monster entering the zone,
# halved every SIDE_HALF_SEC; the guard spot turns to the best side at most once per SIDE_TURN_SEC, zone clean only
SIDE_HALF_SEC = 600.0
SIDE_TURN_SEC = 60.0
SIDE_MIN_SCORE = 1.0
FIXED_SIDES = {1: (-1.0, 0.0), 2: (1.0, 0.0), 3: (0.0, -1.0), 4: (0.0, 1.0)}  # scan.guard_side left right up down  # rc13.11.30 F4: the leader's party bar read at most this often (read_panel ~3 ms)  # protect ends after the zone stood clean and the leader unhit this long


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
        self.velocity = None  # rc13.11.30 (6): its walk, minimap px / s (odometry), None = unknown
        self._walk = None  # (time, epoch, leader world position) of the read the speed is measured from
        self.bar_dy = party_screen.BAR_DY
        self._bar = []
        self._hist = []  # rc13.11.23: (time, src, vec, (odo epoch, odo pos) or None) of the accepted real reads
        self._seg = None  # rc13.11.24: (crown, our click step) after a follow click without the minimap
        self._pending = []  # rc13.11.23: dropped jump reads of one source waiting for REPEAT_N repeats
        self.mode = "stand"  # rc13.11.23: "stand" / "follow"
        self._stand_dir = None  # rc13.11.28: unit leader -> our stand spot, set on the ring, cleared by a follow
        self._feet_t = None  # rc13.11.29: (leader feet on screen, time) of the last FILTERED screen read (ZONE_HOLD_SEC)
        self._lead_hp = []  # rc13.11.29: (time, leader party bar %) for leader_hit
        self.hp_now, self._hp_read_t = None, -1e9  # rc13.11.30 F1 / F4: the leader's party bar now
        self.guard_on, self.guard_why, self._guard_t, self._guard_since = False, None, None, None
        self.guard_s = 0.0
        self._fight_t = None  # rc13.11.31: last time a box targeting would really fight stood in the zone / at the leader
        self._mv = []  # rc13.11.31: (time, epoch, leader world position) of the real reads (moving())
        self._snaps, self._snap_id = [], None  # rc13.11.30 F2/F3: (time, [(box, feet distance)]) of the last reads
        self.side_mem, self._side_mem_t = [0.0] * 8, None  # rc13.11.30 F3 (session loads / saves it per map)
        self._side, self._side_t = None, -1e9  # unit leader -> the guard spot chosen by F3, None = free
        self._held = []  # rc13.11.32: (monster feet, time) last counted in the zone (scan.zone_hold_sec)
        self.follow_t = None
        self._far_since = None
        self.stand_px = None  # px from the crown when the last follow stopped (summary follow_stop_px)
        self.ctx.state["leader"], self.ctx.state["leader_mode"] = None, False
        self.ctx.state["leader_lost"] = False

    def wanted(self):
        scan = self.ctx.account.scan
        # rc13.10 (mG1RN30H/20261204_004836: a sword prince with move_range 0 read the crown in 0 of 242 frames -
        # never asked): a sword fighter follows the leader whatever move_range says
        # rc13.11.23: every class follows the leader, move_range 0 too (then it follows past leader_stop_px)
        return scan.home_mode == "leader" and not self.self_leader

    def sword(self):
        kind = getattr(self.ctx.account, "weapon_kind", None)
        return callable(kind) and kind() == "sword"

    def wizard(self):
        """rc13.11.15: a support wizard (move_range 0) that does not lead stands with the leader like everybody else."""
        return getattr(self.ctx.account, "character_class", None) == "wizard"

    def feet_dy(self):
        """rc13.11.40: crown read -> the leader's feet, px at 1280 (scan.leader_feet_dy; 122124: 105 on clear frames).
        bar_dy stays the minimap pairing's offset (the point that matches our char point), not the feet."""
        scan = getattr(getattr(getattr(self, "ctx", None), "account", None), "scan", None)  # bare test doubles have no ctx
        return getattr(scan, "leader_feet_dy", None) or self.bar_dy

    def body(self, client_w=None):
        """rc13.10: the leader's feet on screen - ``point`` is the crown over its HP bar, feet_dy() px higher."""
        p = getattr(self, "point", None)
        if p is None:
            return None
        return (p[0], p[1] + self.feet_dy() * (client_w or minimap.BASE_W) / minimap.BASE_W)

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

    def _filter(self, vec, src, odo, now):
        """rc13.11.23: see HIST_N. -> the median crown vector of this source now, or None (a dropped jump)."""
        at = (odo.epoch, tuple(odo.pos)) if odo is not None and odo.pos is not None else None

        def now_vec(h):  # leader = us then + vec then; relative to us now (odometry, same epoch only)
            a = h[3]
            if a is not None and at is not None and a[0] == at[0]:
                return (h[2][0] + a[1][0] - at[1][0], h[2][1] + a[1][1] - at[1][1])
            return h[2]

        hist = [h for h in self._hist if now - h[0] <= HIST_SEC]
        mine = [now_vec(h) for h in hist if h[1] == src]
        # no recent read of this source: the last accepted read of the other one is the sanity check (not the median)
        ref = _median(mine) if mine else (now_vec(hist[-1]) if hist else None)

        def near(p, q):
            return self.steps((p[0] - q[0], p[1] - q[1])) <= MEDIAN_JUMP_STEPS

        ok = ref is None or near(vec, ref)
        seg = getattr(self, "_seg", None)
        if ref is None and seg is not None:
            ref = seg[0]
            ok = self.steps(_off_segment(vec, seg[0], (seg[0][0] - seg[1][0], seg[0][1] - seg[1][1]))) <= MEDIAN_JUMP_STEPS
        if not ok:
            # rc13.11.25: a CHAIN - each read near the one before it (a walking leader moves ~1.6 steps a read: the old
            # "all near the newest" never let it through, e2e t10 waited 3.6 s); a broken chain starts over
            pend = [p for p in self._pending if p[1] == src and now - p[0] <= HIST_SEC]
            pend = pend if pend and near(vec, now_vec(pend[-1])) else []
            if len(pend) < REPEAT_N:
                self._pending = pend + [(now, src, vec, at)]
                self._event("leader_jump", steps=round(self.steps(vec), 1), kept=round(self.steps(ref), 1), src=src)
                return None
            hist = [h for h in hist if h[1] != src] + pend  # repeated: the leader really is there, start over
        self._pending, self._seg = [], None
        hist.append((now, src, vec, at))
        n = self._smooth_n()
        same = [h for h in hist if h[1] == src][-n:]
        self._hist = [h for h in hist if h[1] != src][-n:] + same
        # rc13.11.31 (231455 t 64.9-68.9: the crown y read 390 / 350 / 415 / 425 / 355 / 405 with the leader standing, six
        # follow clicks up and down): the median in FOLLOW too (rc13.11.26 took the newest read there) - when the odometry
        # moves the older reads by our own walk; without it (no minimap) they lag the walk (e2e c: 5.4 / 0.8 -> 3.1 steps)
        if self.mode == "follow" and at is None:
            return vec
        return _median([now_vec(h) for h in same])

    def _smooth_n(self):
        return int(getattr(self.ctx.account.scan, "leader_smooth_reads", HIST_N) or HIST_N)

    def walked(self, step=None):
        """rc13.11.23: we clicked a follow walk - the reads before it are relative to where we stood (no odometry without
        the minimap): the next read starts the track again. rc13.11.24 (e2e c: a crown read that jumps S 11 <-> NE 5
        every read won every other click once the track was wiped = walked back and forth): the first read after the
        click must lie within MEDIAN_JUMP_STEPS of the segment the crown can have moved along by our walk (the crown
        then .. the crown minus the click ``step``, minimap px), else it is a jump like any other."""
        if self.ctx.state.get("minimap") is not True:
            self._hist, self._pending = [], []
            self._seg = (self.vec, step) if self.vec is not None and step is not None else None

    def stop_px(self, client_w=None):
        """rc13.11.23: the stand distance from the crown, client px. rc13.11.26: the ONE distance - the pull trip comes
        home to it too (guard_point), pull_r_px is no stand distance any more."""
        return self.ctx.account.scan.leader_stop_px * (client_w or minimap.BASE_W) / minimap.BASE_W

    def guard_point(self, char, client_w=None, ahead=0.0):
        """rc13.11.26: the guard spot on screen - stop_px from the crown on our side of it (the crown on our own arrow:
        below it); the follow click and the pull trip's walk back both aim here. None without a crown read.
        rc13.11.30 (6): ``ahead`` s = the spot round where a walking leader will be then (its odometry velocity)."""
        if self.vec is None:
            return None
        k = minimap.SCALE * (client_w or minimap.BASE_W) / minimap.BASE_W
        vx, vy = self.vec[0] * k, self.vec[1] * k
        n = math.hypot(vx, vy)
        ux, uy = (-vx / n, -vy / n) if n >= 1.0 else (0.0, 1.0)  # leader -> us
        if ahead and self.moving and self.velocity is not None:  # the same side, shifted along its walk
            vx, vy = vx + self.velocity[0] * k * ahead, vy + self.velocity[1] * k * ahead
        if self._stand_dir is not None:  # rc13.11.28: the spot we stood on
            ux, uy = self._stand_dir
        if self._side is not None:  # rc13.11.30 F3: the side monsters come from
            ux, uy = self._side
        ring = self.stop_px(client_w)
        return (char[0] + vx + ux * ring, char[1] + vy + uy * ring)

    def px(self, client_w=None, vec=None):
        """rc13.11.23: client px from us to the leader (the filtered crown), or None."""
        vec = vec or self.vec
        return None if vec is None else math.hypot(*vec) * minimap.SCALE * (client_w or minimap.BASE_W) / minimap.BASE_W

    def standing(self):
        """rc13.11.23: following a leader and not walking after it = no ground click of any kind."""
        return self.active() and self.mode != "follow"  # never seen this hunt (solo): the old rules

    def stand(self, why, client_w=None):
        if why == "arrived":
            self.ctx.state["leader_arrived"] = True  # summary clicks_after_arrive counts ground clicks from here on
        if self.mode == "follow":
            self.stand_px = self.px(client_w)
            self._event("follow_stop", why=why, px=round(self.stand_px) if self.stand_px is not None else None)
        self.mode, self._far_since = "stand", None

    def want_follow(self, client_w=None, now=None):
        """rc13.11.26 (user: "exactly that distance at any time - under 80 px walks out to 80 too"): the target is a RING
        of stop_px around the crown. STAND while the filtered crown is within STOP_BAND_PX of it; else FOLLOW (screen /
        minimap reads only, not a guess) - toward the crown when too far, away from it when too close. The crown lost =
        STAND. -> True while following."""
        now = self.clock() if now is None else now
        if not self.active() or self.lost() or self.ctx.state.get("leader_lost"):
            self.stand("lost", client_w)
            return False
        d = self.px(client_w)
        if d is None:
            return self.mode == "follow"  # one read missed: keep the state, no click on it
        if self.off_ring(client_w) is None:
            self.stand("arrived", client_w)
            return False
        if self.mode == "follow":
            return True
        err = self.off_ring(client_w)
        hyst = getattr(self.ctx.account.scan, "follow_hyst_px", 0) * (client_w or minimap.BASE_W) / minimap.BASE_W
        if err is not None and abs(err) <= hyst:  # both sides: a dead zone round the ring
            return False  # rc13.11.31: standing, a crown just past the ring is no walk (dead zone follow_hyst_px)
        if self.src not in ("screen", "minimap"):
            self._far_since = None
            return False
        self._far_since = self._far_since if self._far_since is not None else now
        if now - self._far_since < FOLLOW_AFTER_SEC:
            return False
        self.mode, self.follow_t = "follow", now  # follow_t: one walk state per follow (session._fw)
        self._stand_dir = None  # rc13.11.28: the leader left - the new stand spot is on whatever side we come in
        self.ctx.state["leader_arrived"] = False
        self._event("follow_start", px=round(d), steps=round(self.steps(), 1), src=self.src)
        return True

    def off_ring(self, client_w=None):
        """rc13.11.26: client px off the stop_px ring (> 0 too far, < 0 too close), None within STOP_BAND_PX / unread."""
        d = self.px(client_w)
        if d is None:
            return None
        err = d - self.stop_px(client_w)
        band = STOP_BAND_PX * (client_w or minimap.BASE_W) / minimap.BASE_W
        n = math.hypot(*self.vec)
        if abs(err) <= band and n >= 1.0:
            self._stand_dir = (-self.vec[0] / n, -self.vec[1] / n)  # rc13.11.28: on the ring = this is our spot
        if self.ctx.account.scan.melee_pull and self.sword() and self._pull_hold(err, client_w):
            return None
        return None if abs(err) <= band else err

    def zone_center(self, client_w=None, now=None):
        """rc13.11.29: the guard zone's centre = the LEADER's feet (crown + bar_dy, the filtered screen read), never our
        own spot (rc13.11.28 undone). The crown hidden: its last read for ZONE_HOLD_SEC, then None (no zone). Without
        any update() yet (test doubles): ``point`` + bar_dy."""
        held = getattr(self, "_feet_t", None)
        now = self.clock() if now is None else now
        keep = getattr(getattr(getattr(self.ctx, "account", None), "scan", None), "leader_memory_sec", ZONE_HOLD_SEC)
        if held is not None and now - held[1] <= keep:
            return held[0]  # the median of the screen reads (a jump never moves it), held while the crown hides
        p = getattr(self, "point", None)
        if p is None or held is not None:  # hidden past ZONE_HOLD_SEC = no zone
            return None
        return (p[0], p[1] + self.feet_dy() * (client_w or minimap.BASE_W) / minimap.BASE_W)

    def iso_k(self):
        """rc13.11.33: how much a screen dy counts on the isometric ground (scan.iso_y_factor; 2 = targeting.iso_dist)."""
        return float(getattr(self.ctx.account.scan, "iso_y_factor", 2.0) or 1.0)

    def guard_dist(self, p, client_w=None, box=None):
        """px from a monster's feet (mob_foot) to the leader's feet (zone_center), None without a zone. rc13.11.33: on
        the ground - hypot(dx, dy x iso_y_factor): the zone is an ellipse on screen (zone px across, zone / k up-down)."""
        c = self.zone_center(client_w)
        if c is None:
            return None
        f = mob_foot(p, box, client_w)
        return math.hypot(f[0] - c[0], (f[1] - c[1]) * self.iso_k())

    def in_guard(self, p, client_w=None, box=None):
        """rc13.11.29: THE zone test - a monster (box centre ``p``) within scan.pull_zone_px of the leader's feet.
        Every caller (targeting, session pull / kill note, pull_trip, _pull_hold, hunt_metrics) goes through here.
        rc13.11.32 (005742 t 84-86: the centre moved 639 -> 928 px in 2 s, boxes flipped in / out): a monster counted
        in the zone stays in for scan.zone_hold_sec (its feet within TRACK_MATCH_PX of where it was counted)."""
        d = self.guard_dist(p, client_w, box)
        if d is None:
            return False
        now, f = self.clock(), mob_foot(p, box, client_w)
        scan = self.ctx.account.scan
        hold = getattr(scan, "zone_hold_sec", 1.5) or 0.0
        held = [h for h in getattr(self, "_held", ()) if now - h[1] <= hold]
        r = TRACK_MATCH_PX * (client_w or minimap.BASE_W) / minimap.BASE_W
        was = any(math.hypot(h[0][0] - f[0], h[0][1] - f[1]) <= r for h in held)
        # rc13.11.33: in at zone_px; one counted in stays in up to zone_px + zone_exit_margin_px (its hold refreshed),
        # out only after zone_hold_sec past that
        margin = (getattr(scan, "zone_exit_margin_px", 0) or 0) * (client_w or minimap.BASE_W) / minimap.BASE_W
        if d <= self.zone_px(client_w) + 1e-6 or (was and d <= self.zone_px(client_w) + margin):
            if hold:
                self._held = [h for h in held if math.hypot(h[0][0] - f[0], h[0][1] - f[1]) > r] + [(f, now)]
            return True
        self._held = held
        return was

    def in_band(self, p, client_w=None, gap_px=0.0):
        """rc13.11.31: a monster just outside the zone - within zone_px + gap_px (px at 1280) of the leader's feet."""
        d = self.guard_dist(p, client_w)
        return d is not None and d <= self.zone_px(client_w) + gap_px * (client_w or minimap.BASE_W) / minimap.BASE_W

    def on_leader(self, p, client_w=None):
        """rc13.11.29: a monster's feet within LEADER_HIT_PX of the leader's = hitting the leader."""
        d = self.guard_dist(p, client_w)
        return d is not None and d <= LEADER_HIT_PX * (client_w or minimap.BASE_W) / minimap.BASE_W

    def leader_hit(self, now=None):
        """rc13.11.29: the leader's party bar fell LEADER_HIT_PCT under its best of the last LEADER_HIT_SEC."""
        now = self.clock() if now is None else now
        h = [v for t, v in getattr(self, "_lead_hp", ()) if now - t <= LEADER_HIT_SEC]
        return len(h) >= 2 and max(h) - h[-1] >= LEADER_HIT_PCT

    def note_leader_hp(self, hp, now=None):
        """The leader's party bar % (None = not read). rc13.11.30 F4: event leader_hp {hp, drop} on every change (the
        summary's leader_hp_loss_per_min / leader_low_s / leader_hits_n)."""
        now = self.clock() if now is None else now
        prev, self.hp_now = self.hp_now, hp
        if hp is not None and hp != prev:
            drop = max(0, prev - hp) if prev is not None else 0
            self._event("leader_hp", hp=hp, drop=drop)
            stats = getattr(self.ctx, "stats", None)
            if stats is not None:
                stats.bump("leader_hp_loss", drop)  # 0 too: the Stats tab shows the rate once the bar was read
                if drop >= 5:
                    stats.bump("leader_hits_n")
        self._lead_hp = [(t, v) for t, v in self._lead_hp if now - t <= LEADER_HIT_SEC] + ([(now, hp)] if hp is not None
                                                                                          else [])

    def protect(self, client_w=None, now=None):
        """rc13.11.29 B: the leader needs guarding = a monster in the zone or the leader hit (its party bar falls / a
        monster at its feet). While on, the stop ring is off (off_ring None: the fight walks anywhere in the zone, up
        to the leader); off after GUARD_CLEAR_SEC clean. Events guard_on / guard_off {why}, guard_s. -> bool."""
        now = self.clock() if now is None else now
        raw = self.ctx.state.get("mobs_seen") or ()
        # rc13.11.31 (231455: guard_s 240.8 / 301 s; t 79.6-95.2 "leader_hit" 15.6 s from a party member's box at the
        # leader's feet that targeting had member-banned): only boxes targeting would really fight count - the same
        # filters as acquire (out_of_range, bans, players, members, us). ``real`` = everything but the zone rule
        # (the intercept / side tracks follow monsters outside the zone too).
        real_ok, fight_ok = getattr(self, "real_box", None), getattr(self, "fightable", None)
        real = [p for p in raw if real_ok(p)] if callable(real_ok) else list(raw)
        boxes = [p for p in real if fight_ok(p)] if callable(fight_ok) else real
        self._track(real, client_w, now, key=id(raw))
        hit_box = any(self.on_leader(p, client_w) for p in boxes)
        in_zone = hit_box or any(self.in_guard(p, client_w) for p in boxes)
        if in_zone:
            self._fight_t = now
        release = getattr(self.ctx.account.scan, "guard_idle_release_sec", GUARD_CLEAR_SEC) or GUARD_CLEAR_SEC
        # the party bar alone guards `release` s from its first drop, longer only while something fightable stands in
        # the zone (a bar that keeps falling with nothing to hit is no reason to stand: lure / intercept)
        self._bar_since = (getattr(self, "_bar_since", None) or now) if self.leader_hit(now) else None
        last = max(self._fight_t if self._fight_t is not None else -1e9, self._bar_since or -1e9)
        bar_hit = self._bar_since is not None and now - last < release
        why = ("leader_hit" if bar_hit or hit_box else
               "zone" if in_zone else
               "intercept" if self.coming(client_w, now) is not None else None)  # F2: meeting one at the edge
        if why:
            self._guard_t = now
            if not self.guard_on:
                self.guard_on, self.guard_why, self._guard_since = True, why, now
                self._event("guard_on", why=why)
        elif self.guard_on and now - (self._guard_t if self._guard_t is not None else now) >= release:
            held = now - self._guard_since
            self.guard_s += held
            self.guard_on = False
            self._event("guard_off", why=self.guard_why, seconds=round(held, 1))
            rec = getattr(self.ctx, "recorder", None)
            if rec:
                rec.count("guard_s", held)
        self.ctx.state["guard_on"] = self.guard_on
        if not self.guard_on:
            self.update_side(client_w, now)
        return self.guard_on

    # -- rc13.11.30 F2 / F3
    def _track(self, boxes, client_w, now, key=None):
        """One snapshot per new detection (mobs_seen is a new list each time: ``key`` = its id): the chains feed
        coming() and the side memory (a chain that crossed into the zone)."""
        key = id(boxes) if key is None else key
        if key == self._snap_id or self.zone_center(client_w, now) is None:
            return
        self._snap_id = key
        snap = [(tuple(p), self.guard_dist(p, client_w)) for p in boxes]
        self._snaps = [x for x in self._snaps if now - x[0] <= INTERCEPT_SEC] + [(now, snap)]
        zone = self.zone_px(client_w)
        for ch in self._chains(client_w):
            if len(ch) >= 2 and ch[0][2] <= zone < ch[1][2]:
                self._note_side(ch[1][1], client_w, now)

    def _chains(self, client_w=None):
        """Each box of the newest snapshot followed back read by read (nearest within TRACK_MATCH_PX):
        [[(t, box, feet distance), ...] newest first]."""
        if not self._snaps:
            return []
        r = TRACK_MATCH_PX * (client_w or minimap.BASE_W) / minimap.BASE_W
        out = []
        for p, d in self._snaps[-1][1]:
            ch, cur = [(self._snaps[-1][0], p, d)], p
            for t, snap in reversed(self._snaps[:-1]):
                near = [(math.hypot(q[0] - cur[0], q[1] - cur[1]), q, e) for q, e in snap]
                best = min(near, default=None)
                if best is None or best[0] > r:
                    break
                ch.append((t, best[1], best[2]))
                cur = best[1]
            if all(c[2] is not None for c in ch):
                out.append(ch)
        return out

    def coming(self, client_w=None, now=None):
        """F2: (box, the spot to meet it at, eta s) of the monster outside the zone soonest inside it, or None."""
        if self.zone_center(client_w, now) is None:
            return None
        k = (client_w or minimap.BASE_W) / minimap.BASE_W
        zone, best = self.zone_px(client_w), None
        for ch in self._chains(client_w):
            if len(ch) < INTERCEPT_READS:
                continue
            (t1, p, d1), (t0, _q, d0) = ch[0], ch[-1]  # the oldest read of the chain (<= INTERCEPT_SEC old)
            if d1 <= zone or t1 - t0 <= 0 or t1 - t0 > INTERCEPT_SEC or d0 - d1 < INTERCEPT_CLOSER_PX * k:
                continue
            eta = (d1 - zone) / ((d0 - d1) / (t1 - t0))
            if eta <= INTERCEPT_ETA_SEC and (best is None or eta < best[2]):
                best = (p, self.meet_point(p, client_w), eta)
        return best

    def approaching(self, p, client_w=None):
        """F2: the box ``p`` (newest snapshot) got INTERCEPT_IN_PX nearer the leader over its reads - it comes by itself
        (no lure trip at it, session._tank_pull)."""
        k = (client_w or minimap.BASE_W) / minimap.BASE_W
        for ch in self._chains(client_w):
            if math.hypot(ch[0][1][0] - p[0], ch[0][1][1] - p[1]) < 1 and len(ch) >= 2:
                return ch[-1][2] - ch[0][2] >= INTERCEPT_IN_PX * k
        return False

    def watched(self, p, client_w=None):
        """F2: True once the box ``p`` was followed INTERCEPT_READS reads over INTERCEPT_WATCH_SEC (time to see whether
        it comes at the leader)."""
        for ch in self._chains(client_w):
            if math.hypot(ch[0][1][0] - p[0], ch[0][1][1] - p[1]) < 1:
                return len(ch) >= INTERCEPT_READS and ch[0][0] - ch[-1][0] >= INTERCEPT_WATCH_SEC
        return False

    def meet_point(self, p, client_w=None):
        """F2: on the line leader feet -> the monster's feet, R - INTERCEPT_IN_PX from the leader (inside the zone)."""
        c, f = self.zone_center(client_w), mob_foot(p, None, client_w)
        n = math.hypot(f[0] - c[0], (f[1] - c[1]) * self.iso_k()) or 1.0  # rc13.11.33: on the zone's ellipse
        r = max(0.0, self.zone_px(client_w) - INTERCEPT_IN_PX * (client_w or minimap.BASE_W) / minimap.BASE_W)
        return (c[0] + (f[0] - c[0]) / n * r, c[1] + (f[1] - c[1]) / n * r)

    def _decay(self, now):
        t = self._side_mem_t
        if t is not None and now > t:
            f = 0.5 ** ((now - t) / SIDE_HALF_SEC)
            self.side_mem = [v * f for v in self.side_mem]
        self._side_mem_t = now

    def _note_side(self, p, client_w, now):
        """F3: a monster entered the zone from where ``p`` stood -> +1 for that direction round the leader."""
        c, f = self.zone_center(client_w), mob_foot(p, None, client_w)
        idx = direction_index(f[0] - c[0], f[1] - c[1])
        if idx is None:
            return
        self._decay(now)
        self.side_mem[idx] += 1.0
        # rc13.11.33 (11): (when, unit direction from the leader's feet) - session._pull_eval counts a trip's arrivals
        n = math.hypot(f[0] - c[0], f[1] - c[1]) or 1.0
        self.entries = [e for e in getattr(self, "entries", []) if now - e[0] <= 60.0] + [
            (now, ((f[0] - c[0]) / n, (f[1] - c[1]) / n))]

    def update_side(self, client_w=None, now=None):
        """F3: the guard spot's side. scan.guard_side 1-4 = that side at once; 0 = the side monsters came in from most
        - a change at most every SIDE_TURN_SEC, only with the zone clean (called by protect() while not guarding).
        rc13.11.32: the F6 split (half the zone left to another melee) is gone - every box in the zone is ours."""
        now = self.clock() if now is None else now
        fixed = FIXED_SIDES.get(int(getattr(self.ctx.account.scan, "guard_side", 0) or 0))
        why, score, want = "fixed", None, fixed
        c = self.zone_center(client_w, now)
        if want is None and c is not None:
            self._decay(now)
            best = max(range(8), key=lambda i: self.side_mem[i])
            if self.side_mem[best] >= SIDE_MIN_SCORE:
                from .pull_trip import unit  # pull_trip -> leader at import: import at use
                want, why, score = unit(best), "memory", round(self.side_mem[best], 2)
        if want is None or (self._side is not None and math.hypot(want[0] - self._side[0], want[1] - self._side[1]) < 0.3):
            return
        if fixed is None and now - self._side_t < SIDE_TURN_SEC:
            return
        self._side, self._side_t = want, now
        self._event("guard_side", dir=[round(want[0], 2), round(want[1], 2)], score=score, why=why)

    def zone_px(self, client_w=None):
        """rc13.11.27: the guard zone's radius ("Vùng đánh (px)"), client px."""
        return self.ctx.account.scan.pull_zone_px * (client_w or minimap.BASE_W) / minimap.BASE_W

    def _pull_hold(self, err, client_w):
        """rc13.11.26: a pull sword keeps its spot while it fights - a box within pull_zone_px of the leader is
        fought there (no follow out of it), and no step out of the ring while monsters are on screen or within
        PULL_QUIET_SEC of a trip's return (the pulled pack is on its way: stepping out = back and forth)."""
        st = self.ctx.state
        boxes = st.get("mobs_seen") or ()
        if self.protect(client_w):
            return True  # rc13.11.29 B: guarding the leader - no stop ring (no step out, no walk in)
        c, char = self.zone_center(client_w), st.get("char")
        d = math.hypot(char[0] - c[0], char[1] - c[1]) if c is not None and char is not None else None
        if st.get("fight_until", 0.0) > self.clock() and d is not None and d <= self.zone_px(client_w) * GUARD_FIGHT_SLACK:
            return True  # fighting in the zone (the lock on our own sprite is no mobs_seen box): finish it first
        return err < 0 and (bool(boxes) or self.clock() - st.get("pull_home_t", -1e9) < PULL_QUIET_SEC)

    def _read_leader_hp(self, frame, now=None):
        """rc13.11.29 B: the leader's party bar (the panel crown's row; a green poisoned bar reads too) -> note_leader_hp."""
        row = party_minimap.leader_row(frame)
        hp = None
        rows = party_bars.read_panel(frame)
        if row:
            hp = next((r["hp"] for r in rows if r["row"] == row and not r["grey"]), None)
        self.ctx.state["party_rows_n"] = len(rows)  # rc13.11.43: melee_guard.on_ui - the party panel's height
        if rows:  # rc13.11.30 (12): other melee members by their class icon (the pull rotation)
            self.ctx.state["party_melee"] = sum(1 for r in rows[1:] if not r["grey"]
                                                and party_bars.row_class(frame, r["row"]) in party_bars.MELEE_ICONS)
        self.note_leader_hp(hp, now)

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
        dt = now - w[0]
        self.velocity = ((pos[0] - w[2][0]) / dt, (pos[1] - w[2][1]) / dt)  # rc13.11.30 (6): minimap px / s
        self._walk = (now, epoch, pos)

    def _moving_now(self, now):
        """rc13.11.31 (231455: both pull trips turned back "leader_moving" after 2-3.4 s with the leader standing; 53
        leader_jump in 301 s): walking = the leader's world position (crown + our odometry: our own walk taken out)
        moved scan.leader_move_px one way within scan.leader_move_sec - the oldest read of the window that old, the
        newest past the distance, every read between going forward along that line. A read that jumps and comes back
        never counts (the newest is back near the oldest)."""
        scan = self.ctx.account.scan
        span = getattr(scan, "leader_move_sec", MOVING_GAP_SEC) or MOVING_GAP_SEC
        need = (getattr(scan, "leader_move_px", 60) or 60) / minimap.SCALE  # minimap px (the setting is px at 1280)
        if self.world is not None:
            self._mv = [m for m in self._mv if m[1] == self.world[0] and now - m[0] <= 3 * span]
            if not self._mv or self._mv[-1][0] < now:
                self._mv.append((now, self.world[0], self.world[1]))
        old = [m for m in self._mv if now - m[0] >= span]
        if not old or self.world is None:
            return False
        o, p = old[-1], self._mv[-1]  # the newest read at least `span` old .. now
        dx, dy = p[2][0] - o[2][0], p[2][1] - o[2][1]
        d = math.hypot(dx, dy)
        if d < need:
            return False
        ux, uy = dx / d, dy / d
        proj = [((m[2][0] - o[2][0]) * ux + (m[2][1] - o[2][1]) * uy, m[0] >= o[0]) for m in self._mv]
        before = [a for a, after in proj if not after]
        along = [a for a, after in proj if after]
        if len(along) < 3 or along[-2] < need / 2:
            return False  # one read out there is a jump, not a walk
        if any(a > need / 2 for a in before):
            return False  # it stood out there before too: a wobble back and forth (231455 y 350 <-> 425)
        return all(b >= a - need / 2 for a, b in zip(along, along[1:]))  # forward all the way (read noise: need / 2)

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
        if mine and char is not None and party_screen.find(frame, char) is not None:
            mine = False  # rc13.11.30: a crown over ANOTHER character on screen beats the panel
            if self.clock() - getattr(self, "_conflict_t", -1e9) >= LOG_SEC:
                self._conflict_t = self.clock()
                self._event("leader_conflict", source="screen")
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
        # rc13.11.23: the screen crown first (it reads the last steps exactly), never both in one decision
        vec, src = (scr, "screen") if scr is not None else (mm, "minimap") if mm is not None else (None, None)
        if vec is not None:
            vec = self._filter(vec, src, odo, self.clock())
            if vec is None:
                return  # a jump waits for its repeats - nothing changes on this read
        if vec is not None and odo is not None and odo.pos is not None:
            self.world = (odo.epoch, (odo.pos[0] + vec[0], odo.pos[1] + vec[1]))
        now = self.clock()
        if frame is not None and mine is False and now - self._hp_read_t >= LEADER_HP_EVERY:
            self._hp_read_t = now  # rc13.11.30 F4: every class (the summary's leader_hp_loss_per_min)
            self._read_leader_hp(frame, now)
        if vec is None and self._near_snap(odo, now):
            vec, src = (0.0, 0.0), "beside"  # hidden under our own arrow / sprite: we stand on the leader
        if src in ("screen", "minimap"):
            self._speed(now)
            self.moving = self._moving_now(now)
            self.ctx.state["leader_moving"] = self.moving  # rc13.11.30 (8): the detector runs at detect_fps_max
        if (vec is None and self.world is not None and odo is not None and odo.pos is not None
                and odo.epoch == self.world[0] and self._last is not None and now - self._last[1] <= ODO_MAX_SEC):
            vec, src = (self.world[1][0] - odo.pos[0], self.world[1][1] - odo.pos[1]), "odometry"
        if src == "screen" and char is not None:  # rc13.11.29: the zone's centre - the filtered read, never a jump
            k = minimap.SCALE * client_w / minimap.BASE_W
            dy = (self.feet_dy() - self.bar_dy) * client_w / minimap.BASE_W  # rc13.11.40: vec aims at bar_dy, feet at feet_dy
            self._feet_t = ((char[0] + vec[0] * k, char[1] + vec[1] * k + dy), now)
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


def mob_foot(p, box=None, client_w=None):
    """rc13.11.29: a monster's feet on screen - the bottom middle of its box (x1, y1, x2, y2), else centre + MOB_FOOT_DY."""
    if box is not None:
        return ((box[0] + box[2]) / 2.0, float(box[3]))
    if getattr(p, "foot", None) is not None:  # rc13.11.30: a detection carries its box bottom (yolox_mobs.Pt)
        return (p[0], float(p.foot))
    return (p[0], p[1] + MOB_FOOT_DY * (client_w or minimap.BASE_W) / minimap.BASE_W)


def _off_segment(p, a, b):
    """(dx, dy) from ``p`` to the nearest point of the segment a..b."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    L = (bx - ax) ** 2 + (by - ay) ** 2
    u = 0.0 if L <= 0 else max(0.0, min(1.0, ((p[0] - ax) * (bx - ax) + (p[1] - ay) * (by - ay)) / L))
    return (p[0] - (ax + u * (bx - ax)), p[1] - (ay + u * (by - ay)))


def _median(vecs):
    return (statistics.median(v[0] for v in vecs), statistics.median(v[1] for v in vecs))


def standing(targeting):
    """rc13.11.23: the follower's STAND state (LeaderHome.standing) - every ground click but the follow walk and the
    melee pull trip is off. Doubles without a real LeaderHome never stand."""
    lead = getattr(targeting, "leader", None)
    return isinstance(lead, LeaderHome) and lead.standing()
