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
        self._hist = []  # rc13.11.23: (time, src, vec, (odo epoch, odo pos) or None) of the accepted real reads
        self._seg = None  # rc13.11.24: (crown, our click step) after a follow click without the minimap
        self._pending = []  # rc13.11.23: dropped jump reads of one source waiting for REPEAT_N repeats
        self.mode = "stand"  # rc13.11.23: "stand" / "follow"
        self._stand_dir = None  # rc13.11.28: unit leader -> our stand spot, set on the ring, cleared by a follow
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
        same = [h for h in hist if h[1] == src][-HIST_N:]
        self._hist = [h for h in hist if h[1] != src][-HIST_N:] + same
        if self.mode == "follow":
            # rc13.11.26: walking, the median lags our own walk (no odometry without the minimap) and the click goal
            # overshot the ring (66 / 90 / 68 px, then a step back): the newest accepted read, the jump check stays
            return vec
        return _median([now_vec(h) for h in same])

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

    def guard_point(self, char, client_w=None):
        """rc13.11.26: the guard spot on screen - stop_px from the crown on our side of it (the crown on our own arrow:
        below it); the follow click and the pull trip's walk back both aim here. None without a crown read."""
        if self.vec is None:
            return None
        k = minimap.SCALE * (client_w or minimap.BASE_W) / minimap.BASE_W
        vx, vy = self.vec[0] * k, self.vec[1] * k
        n = math.hypot(vx, vy)
        ux, uy = (-vx / n, -vy / n) if n >= 1.0 else (0.0, 1.0)  # leader -> us
        if self._stand_dir is not None:  # rc13.11.28: the spot we stood on - the pull zone's centre stays put
            ux, uy = self._stand_dir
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

    def zone_center(self, char=None, client_w=None):
        """rc13.11.28 (user: "zone 200 but it walked 400 px out"): the pull zone is round OUR stand spot (guard_point:
        stop_px from the crown, on the side we stood), no longer round the leader - with stop 300 / zone 200 every
        monster on the leader's far side was walked to. None without a crown on screen."""
        if getattr(self, "point", None) is None:
            return None
        char = char if char is not None else self.ctx.state.get("char")
        return None if char is None else self.guard_point(char, client_w)

    def guard_dist(self, p, client_w=None, char=None):
        """px from ``p`` to the pull zone's centre (zone_center), None without a crown on screen."""
        c = self.zone_center(char, client_w)
        return None if c is None else math.hypot(p[0] - c[0], p[1] - c[1])

    def in_guard(self, p, client_w=None, char=None):
        """rc13.11.26 C1 / rc13.11.28: within scan.pull_zone_px of our stand spot = fought there (else lured)."""
        d = self.guard_dist(p, client_w, char)
        return d is not None and d <= self.zone_px(client_w)

    def zone_px(self, client_w=None):
        """rc13.11.27: the guard zone's radius ("Vùng đánh (px)"), client px."""
        return self.ctx.account.scan.pull_zone_px * (client_w or minimap.BASE_W) / minimap.BASE_W

    def _pull_hold(self, err, client_w):
        """rc13.11.26: a pull sword keeps its spot while it fights - a box within pull_zone_px of the leader is
        fought there (no follow out of it), and no step out of the ring while monsters are on screen or within
        PULL_QUIET_SEC of a trip's return (the pulled pack is on its way: stepping out = back and forth)."""
        st, scan = self.ctx.state, self.ctx.account.scan
        boxes = st.get("mobs_seen") or ()
        zone = self.zone_px(client_w)
        if any(self.in_guard(p, client_w) for p in boxes):
            return True
        d = self.guard_dist(st["char"], client_w) if st.get("char") is not None else None
        if st.get("fight_until", 0.0) > self.clock() and d is not None and d <= zone * GUARD_FIGHT_SLACK:
            return True  # fighting in the zone (the lock on our own sprite is no mobs_seen box): finish it first
        return err < 0 and (bool(boxes) or self.clock() - st.get("pull_home_t", -1e9) < PULL_QUIET_SEC)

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
        # rc13.11.23: the screen crown first (it reads the last steps exactly), never both in one decision
        vec, src = (scr, "screen") if scr is not None else (mm, "minimap") if mm is not None else (None, None)
        if vec is not None:
            vec = self._filter(vec, src, odo, self.clock())
            if vec is None:
                return  # a jump waits for its repeats - nothing changes on this read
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
