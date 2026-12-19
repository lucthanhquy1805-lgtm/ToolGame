"""rc13.10.1: end-to-end attack tests - the REAL AccountSession.start() + _run() beat against a fake game.

Unit tests never ran the session loop, so the leader_follow loop of 20261204_031912 / 052106 (126k decisions a run,
the elf stood still, 0 kills) got through. Here the whole hunt runs on a fake clock against FakeGame:
  * a synthetic 1280x960 frame: a noise ground that slides when the character walks (vision/drift, self_active and
    the brake read it for real), monsters = magenta boxes, corpses grey, the leader's crown yellow, the HUD EXP
    text white (vision/exp_watch reads it for real);
  * yolox_mobs.detect finds the magenta boxes, party_screen.find the yellow crown (one track or two jumping
    places), the cursor under the mouse is attack / corpse / ground, the HUD numbers come from the game state;
  * a press on a monster with the attack cursor = the game attacks it until it dies (a bow from its reach, a sword
    walks next to it), a press on the ground walks there unless the wall is in the way;
  * monsters that are hit chase the character (the knight's pull), every kill writes a chat kill line.
Every scenario runs 120 fake seconds; general rules: no event > 20/s, <= 50 beats/s, a full frame every second,
never 3 s idle with a monster in reach, summary.json written at the stop.
Smoke: the f_*.jpg of records_game/20261204_031912_hunt.zip / 052106 as the screen (real YOLOX, real crown reader),
60 fake s: at least one walk click or drag_chat, no loop_stall that lasts.
Usage: python tests/test_combat_e2e.py [scenario ...]   (exit 1 on any failure; build.ps1 runs it first)
"""
import glob
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time
import types
import zipfile
from collections import Counter, defaultdict

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

W, H = 1280, 960
# rc13.11.44: E2E_VIRTUAL=1 = the game in a 956x717 window at (1, 33) (G1RN30H 16/12), seen through the virtual
# 1280x960 frame: every picture is the game's INTER_AREA shrink scaled back up, every press is mapped back to game px
VIRTUAL = os.environ.get("E2E_VIRTUAL") == "1"
VW, VH, VX, VY = 956, 717, 1, 33
HASH = {"attack_bow": "c0c0201818000000", "attack_sword": "c0e0783028000000", "corpse": "f0f0f03800000000",
        "ground": "80e0e0e060000000", "npc": "f0f0602000000000", "cast": "fcfefe3800000000"}
MAGENTA, CROWN = (255, 0, 255), (0, 215, 255)  # BGR
STEP = 20.0  # screen px per step (vision/drift: one step = (20, 10) px at 1280)
SPEED = 90.0  # px/s walking
SWORD_PX = 60
CORPSE_SEC = 2.0
SPELL_MP = 6  # MP a slot press costs when there is enough (regen MP_REGEN / s)
MP_REGEN = 1.0
AGGRO_PX = 80  # an orc comes for a character that walks this close
BLOCK_PX = 35  # rc13.11.36: a Monster.block one stops a ground walk this close
CURSOR_R = 24  # the attack cursor shows over the whole sprite: +-24 px wide, +-36 px tall
CURSOR_H = 36
REAL_TIME = time.time

FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)
    return cond


def _crosses(p, q, a, b):
    """Segment p-q crosses (or touches) segment a-b."""
    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    d1, d2, d3, d4 = side(a, b, p), side(a, b, q), side(p, q, a), side(p, q, b)
    return d1 * d2 <= 0 and d3 * d4 <= 0 and (d1, d2) != (0, 0)


# ------------------------------------------------------------------------------------------------ fake clock
class Clock:
    def __init__(self, game):
        self.now = REAL_TIME()  # record folders get today's stamp
        self.game = game

    def time(self):
        return self.now

    def sleep(self, dt):
        dt = max(0.0, float(dt or 0.0))
        self.now += dt
        self.game.advance(dt)

    def tick(self):  # every read of the clock costs a little: a loop that never sleeps still moves time
        self.now += 0.0002
        self.game.advance(0.0002)
        return self.now


_REAL = {}


def patch_time(clock):
    for name in ("time", "monotonic", "perf_counter", "sleep"):
        _REAL[name] = getattr(time, name)
    time.time = time.monotonic = time.perf_counter = clock.tick
    time.sleep = clock.sleep


def unpatch_time():
    for name, fn in _REAL.items():
        setattr(time, name, fn)


def fake_clocks(root, clock, depth=3, seen=None):
    """Features take ``clock=time.time`` / ``time.monotonic`` as a default argument - bound at import, before
    patch_time. Every such clock reachable from the session goes to the fake one."""
    seen = set() if seen is None else seen
    if depth < 0 or id(root) in seen:
        return
    seen.add(id(root))
    for name, value in list(getattr(root, "__dict__", {}).items()):
        if name == "clock" and value in (_REAL["time"], _REAL["monotonic"]):
            setattr(root, name, clock.tick)
        elif name == "sleep" and value is _REAL["sleep"]:
            setattr(root, name, clock.sleep)
        elif type(value).__module__.startswith("lineage_auto"):
            fake_clocks(value, clock, depth - 1, seen)


# ------------------------------------------------------------------------------------------------ the game
def iso(dx, dy):
    """The ground distance the game measures a reach on (targeting.iso_dist: a screen dy counts double)."""
    return math.hypot(dx, 2 * dy)


class Monster:
    def __init__(self, mid, x, y, hp_sec=3.0, name="오크", plate=None, pet=False, plate_bgr=(255, 255, 255),
                 aggro_px=None):
        self.id, self.x, self.y, self.hp, self.name = mid, float(x), float(y), hp_sec, name
        self.aggro_px = aggro_px  # rc13.11.21: this monster's own aggro distance (None = AGGRO_PX, 0 = only a hit)
        # rc13.11.21: a monster with its own aggro runs as fast as we walk to its own side of us (the real game's
        # chasers stand on different tiles; the old ones walk 70 px/s onto our spot and merge into one box)
        self.chase = None if aggro_px is None else ((50, 0), (-50, 0), (0, 40), (0, -40), (45, 35), (-45, -35))[mid % 6]
        self.dead_t = None
        self.aggro = False
        self.plate = plate  # rc13.10.2: whiteness picture of the name drawn over it (the real name template)
        self.pet = pet  # a pet / chest / player: the attack cursor shows, no aggro, not "a monster in reach"
        self.plate_bgr = plate_bgr  # rc13.10.3: (255, 0, 0) = a player's blue name
        self.hidden = False  # rc13.11.2: never drawn (no box): only the cursor finds it
        self.hit = (CURSOR_R, CURSOR_H)  # rc13.11.2: half width / height where the attack cursor shows
        self.hover_lag, self.hover_t = 0.0, None  # rc13.11.38: ground until this long after the first hover on it
        self.blind_until = 0.0  # rc13.11.38: the cursor reads ground on it until then
        self.silent = False  # rc13.11.38: dies without a kill line and without a corpse (EXP only)
        self.block = False  # rc13.11.36: stands in the way - a ground walk (no attack) never comes within BLOCK_PX of it


class FakeGame:
    """World px: the character's screen position is CHAR, a world point w shows at CHAR + (w - P)."""

    def __init__(self, char, weapon="bow", reach=320, leader=None, crowns=None, wall=None, mp=100, mp_max=100):
        self.char = char
        self.P = [0.0, 0.0]
        self.walk_to = None
        self.weapon, self.reach = weapon, reach
        self.reach_v = None  # rc13.10.4: the bow's real vertical reach (isometric px), None = the iso circle
        # rc13.11: the party panel (rows 2..) for the support wizard - [{"sig", "hp", "dmg", "floor"}]
        self.party, self.party_hits = [], []  # party_hits: [(t, member index, hp)] set when the clock passes t
        self.self_keys, self.heal_keys = set(), set()  # a key cast on us at once / a key that heals
        self.armed, self.page = None, "F1"
        self.casts = []  # (t, key, row): what went out on whom (row 0 = us)
        self.key_t = {}
        self.tick_fn = None  # rc13.11: scenario hook, called every 50 ms step with the game
        self.key_stops = False  # rc13.11.9 A2: a hotbar key stops the auto attack (155800: F5 in a fight)
        self.monsters = []
        self.players = []  # rc13.11.31: party members (world px): the detector sees a box, the cursor reads ground
        self.leader = leader  # world (x, y) of the leader's feet, None = solo
        self.crowns = crowns  # [(x, y), (x, y)]: the crown read jumps between two places (one per read)
        self._crown_i = 0
        self.wall = wall  # x of a vertical fence in world px: the character never crosses it
        self.blockers = []  # rc13.11.39: [(x, y, r)] world px - a body (the wizard) a ground walk never enters
        self.player_names = False  # rc13.11.42 bosung: a blue name drawn over every member (party_bars.name_near)
        self.walls = []  # rc13.11.42: [((x1, y1), (x2, y2))] world px - a fence no walk crosses (ground or drag)
        self.hp, self.mp, self.mp_max, self.mp_regen = 100, mp, mp_max, MP_REGEN
        self.mouse = (0, 0)
        self.down = None  # (screen point, what was under it) at mouse_down
        self.target = None
        self.kills, self.kill_t, self.exp = [], [], 0
        self.lines = []
        self.keys = []  # (t, key)
        self.chat = False  # rc13.11.5: an open chat box swallows every key; Enter closes / opens it
        self.drags = 0
        self.dragged = []  # ids pressed + released on (each drag)
        self.drag_t = []  # rc13.11.35: game time of each drag on a monster
        self.drag_walk_max = None  # rc13.11.37: a drag on a monster farther than this (world px) does not walk us
        self.hide_crown = False  # rc13.11.38: the leader's crown is covered
        self.walk_dead = False  # rc13.11.38: a ground click does not move us (003310 t 56.9 / 58.65)
        self.self_click_px = 0  # rc13.11.48: a ground click this close to us (on our own sprite) does not move us
        self.walk_speed = None  # rc13.11.48 bosung: px/s of a ground walk (None = SPEED): members in the way, a creep
        self.drag_ignore = 0  # rc13.11.37: this many drags on a monster start nothing
        self.always_swing = False  # rc13.11.40: our sprite changes every read, attacking or not (220627 self_active 94.7 %)
        self.safety = False  # rc13.10.2: the HUD label reads "Safety zone" (blue)
        self.walk_clicks = []  # (t, direction index of the click, world point)
        self.t = 0.0
        self.idle = 0.0
        self.idle_max = 0.0
        self.attacking_t = None
        rng = np.random.default_rng(7)
        noise = rng.integers(0, 255, (512, 512, 3), dtype=np.uint8)
        self.ground = cv2.resize(cv2.GaussianBlur(noise, (0, 0), 3), (2048, 2048), interpolation=cv2.INTER_LINEAR)
        self.ground = (self.ground.astype(np.float32) * 0.5 + 40).astype(np.uint8)  # dark: no fake HUD glyphs
        self._frame = None
        self._frame_key = None
        self.grabs_full = []

    # -- geometry
    def screen(self, w):
        return (self.char[0] + w[0] - self.P[0], self.char[1] + w[1] - self.P[1])

    def world(self, s):
        return (s[0] - self.char[0] + self.P[0], s[1] - self.char[1] + self.P[1])

    def alive(self):
        return [m for m in self.monsters if m.dead_t is None]

    def add(self, x, y, **k):
        m = Monster(len(self.monsters), x, y, **k)
        self.monsters.append(m)
        return m

    def in_reach(self, dx, dy, reach):
        """The game's own reach test: an ellipse of isometric axes reach (across) and reach_v (up / down)."""
        v = self.reach_v if (self.weapon == "bow" and self.reach_v) else reach
        return (dx / reach) ** 2 + (2 * dy / v) ** 2 <= 1.0

    # -- time
    def advance(self, dt):
        while dt > 1e-9:
            step = min(dt, 0.05)
            self._step(step)
            dt -= step

    def _move_toward(self, goal, dist_stop):
        dx, dy = goal[0] - self.P[0], goal[1] - self.P[1]
        d = math.hypot(dx, dy)
        if d <= dist_stop:
            return True
        sp = self.walk_speed if self.walk_speed and self.target is None else SPEED
        k = min(1.0, (sp * self._dt) / d)
        nx, ny = self.P[0] + dx * k, self.P[1] + dy * k
        if self.wall is not None and (self.P[0] - self.wall) * (nx - self.wall) <= 0:
            return False  # the fence: stuck where we are
        if any(_crosses(self.P, (nx, ny), a, b) for a, b in self.walls):
            return False  # rc13.11.42: a field / a wall, for every walk
        if self.target is None and any(mo.block and math.hypot(mo.x - nx, mo.y - ny) < BLOCK_PX for mo in self.alive()):
            return False  # rc13.11.36: a monster standing in the way of a ground walk
        hit = next(((bx, by, br) for bx, by, br in self.blockers if math.hypot(bx - nx, by - ny) < br), None)
        if self.target is None and hit is not None:
            # rc13.11.39: a player's body in the way of a ground walk (a drag: the game walks round it). rc13.11.41: the
            # walk slides along the body (the step less its part toward the body's centre); straight at it = stuck
            bx, by, br = hit
            rx, ry = self.P[0] - bx, self.P[1] - by
            rn = math.hypot(rx, ry) or 1.0
            sx, sy = nx - self.P[0], ny - self.P[1]
            inward = min(0.0, (sx * rx + sy * ry) / rn)
            tx, ty = sx - inward * rx / rn, sy - inward * ry / rn
            if math.hypot(tx, ty) < 0.5 * math.hypot(sx, sy):
                return False
            nx, ny = self.P[0] + tx, self.P[1] + ty
            if any(math.hypot(bx2 - nx, by2 - ny) < br2 - 0.5 for bx2, by2, br2 in self.blockers):
                return False
        self.P = [nx, ny]
        return False

    def _step(self, dt):
        self._dt = dt
        self.t += dt
        walking = attacking = False
        m = self.target
        if m is not None and m.dead_t is not None:
            self.target = m = None
        if m is not None:
            reach = self.reach if self.weapon == "bow" else SWORD_PX
            if not self.in_reach(m.x - self.P[0], m.y - self.P[1], reach):
                self._move_toward((m.x, m.y), 1.0)  # the game walks until it is in (isometric) reach
                walking = True
            else:
                attacking = True
                m.aggro = True
                m.hp -= dt
                if m.hp <= 0:
                    m.dead_t = self.t
                    self.kills.append(m.id)
                    self.kill_t.append(self.t)
                    if not m.silent:
                        self.lines.append(m.name)
                    self.exp += 1
                    self.target = None
        elif self.walk_to is not None:
            walking = True
            if self._move_toward(self.walk_to, 2.0):
                self.walk_to = None
        for mo in self.alive():  # a monster that was hit, or that we walked up to, comes for us
            if mo.pet:
                continue
            if math.hypot(mo.x - self.P[0], mo.y - self.P[1]) <= (AGGRO_PX if mo.aggro_px is None else mo.aggro_px):
                mo.aggro = True
            if mo.aggro and mo is not self.target:
                off = mo.chase or (0.0, 0.0)
                dx, dy = self.P[0] + off[0] - mo.x, self.P[1] + off[1] - mo.y
                d = math.hypot(dx, dy)
                if d > (SWORD_PX * 0.8 if mo.chase is None else 2.0):
                    k = min(1.0, (70.0 if mo.chase is None else 110.0) * dt / d)
                    mo.x, mo.y = mo.x + dx * k, mo.y + dy * k
        self.mp = min(self.mp_max, self.mp + self.mp_regen * dt)
        for m in self.party:  # rc13.11: party HP falls (dmg %/s) to a floor; scripted hits
            m["hp"] = max(m.get("floor", 0), m["hp"] - m.get("dmg", 0) * dt)
        if self.tick_fn is not None:
            self.tick_fn(self)
        while self.party_hits and self.party_hits[0][0] <= self.t:
            _t, i, hp = self.party_hits.pop(0)
            self.party[i]["hp"] = hp
        self.attacking_t = self.t if attacking else self.attacking_t
        # idle with a monster in reach
        reach = self.reach if self.weapon == "bow" else 3 * SWORD_PX
        near = any(self.in_reach(mo.x - self.P[0], mo.y - self.P[1], reach) for mo in self.alive() if not mo.pet)
        if near and not walking and not attacking:
            self.idle += dt
            self.idle_max = max(self.idle_max, self.idle)
        else:
            self.idle = 0.0

    # -- what the bot sees
    def frame(self):
        key = (round(self.P[0]), round(self.P[1]), round(self.t, 1), self.exp, self.chat)
        if key == self._frame_key:
            return self._frame
        ox = int(self.P[0] - self.char[0]) % (2048 - W)
        oy = int(self.P[1] - self.char[1]) % (2048 - H)
        img = self.ground[oy:oy + H, ox:ox + W].copy()
        # the character: still = one grey block, attacking = a block that changes every read (self_active)
        cx, cy = int(self.char[0]), int(self.char[1])
        if self.always_swing or (self.attacking_t is not None and self.t - self.attacking_t < 0.3):
            # rc13.11.39: grey noise - coloured noise read as a member's blue name under a hover beside us (marks hover
            # during the attack)
            img[cy - 60:cy + 20, cx - 25:cx + 25] = np.random.default_rng(int(self.t * 20)).integers(
                0, 255, (80, 50, 1), dtype=np.uint8)
        else:
            img[cy - 60:cy + 20, cx - 25:cx + 25] = 90
        for px_, py_ in self.players:  # rc13.11.31: a member's sprite reads as a monster box (231455 member_ban)
            sx, sy = self.screen((px_, py_))
            if 0 <= sx < W and 0 <= sy < H:
                cv2.rectangle(img, (int(sx) - 16, int(sy) - 22), (int(sx) + 16, int(sy) + 22), MAGENTA, -1)
                if self.player_names:
                    cv2.rectangle(img, (int(sx) - 20, int(sy) - 50), (int(sx) + 20, int(sy) - 36), (255, 0, 0), -1)
        for mo in self.monsters:
            sx, sy = self.screen((mo.x, mo.y))
            if not (0 <= sx < W and 0 <= sy < H):
                continue
            color = MAGENTA if mo.dead_t is None else (70, 70, 70)
            if (mo.dead_t is not None and self.t - mo.dead_t > CORPSE_SEC) or mo.hidden:
                continue
            cv2.rectangle(img, (int(sx) - 16, int(sy) - 22), (int(sx) + 16, int(sy) + 22), color, -1)
            if mo.plate is not None and mo.dead_t is None:  # the name, centred, its bottom 30 px over the box
                ph, pw = mo.plate.shape
                x0, y0 = int(sx) - pw // 2, int(sy) - 30 - ph
                if x0 >= 0 and y0 >= 0 and x0 + pw <= W:
                    roi = img[y0:y0 + ph, x0:x0 + pw]
                    roi[mo.plate > 127] = mo.plate_bgr
        if self.safety:
            cv2.putText(img, "Safety zone", (1125, 740), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (240, 170, 80), 2)
        crown = self.crown_point()
        if crown is not None:
            cv2.circle(img, (int(crown[0]), int(crown[1])), 7, CROWN, -1)
        # rc13.11.6: the chat input line (vision/chat_input.LINE): dark when closed, lighter with a caret when open
        img[930:960, 230:930] = (110, 110, 110) if self.chat else (28, 28, 28)
        if self.chat:
            img[937:953, 254:256] = 255
        cv2.rectangle(img, (120, 772), (216, 796), (0, 0, 0), -1)
        cv2.putText(img, f"{(self.exp * 1371) % 99999:05d}", (125, 792), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (255, 255, 255), 1)
        self._frame, self._frame_key = img, key
        return img

    def crown_point(self):
        from lineage_auto.vision import party_screen
        if self.leader is None:
            return None
        lx, ly = self.leader
        if self.crowns:
            lx, ly = self.crowns[self._crown_i % len(self.crowns)]
        sx, sy = self.screen((lx, ly))
        return (sx, sy - party_screen.BAR_DY)

    # -- the party panel (rc13.11)
    def panel_rows(self, frame=None):
        rows = [{"row": 0, "hp": self.hp, "mp": round(100 * self.mp / self.mp_max), "grey": False, "selected": False,
                 "sig": "self", "name_key": "self"}]
        return rows + [{"row": i, "hp": round(m["hp"]), "mp": None, "grey": False, "selected": False, "sig": m["sig"],
                        "name_key": m["sig"]} for i, m in enumerate(self.party, 1)]

    def on_key(self, key):
        if key in ("F1", "F2", "F3"):
            self.page = key
            return
        self.key_t[key] = self.t
        if self.key_stops:
            self.target = None
        if key in self.self_keys:
            self._cast(key, 0)
        elif self.party:
            self.armed = key  # key_click: the picker cursor until a click on a name

    def _cast(self, key, row):
        self.casts.append((self.t, key, row))
        if key in self.heal_keys:
            if row == 0:
                self.hp = min(100, self.hp + 30)
            else:
                self.party[row - 1]["hp"] = min(100, self.party[row - 1]["hp"] + 30)

    def panel_click(self, s, button):
        """True when the click landed on the party panel (it never walks there)."""
        from lineage_auto.vision import party_bars
        if not (party_bars.PANEL_X[0] < s[0] < party_bars.PANEL_X[1] and self.party):
            return False
        if button != "left":
            self.armed = None
            return True
        row = next((r for r in range(len(self.party) + 1) if abs(party_bars.row_click(r)[1] - s[1]) < 8), None)
        if self.armed is not None and row is not None:
            self._cast(self.armed, row)
        self.armed = None
        return True

    def cursor(self):
        if self.armed is not None:
            return HASH["cast"]
        mx, my = self.mouse
        for mo in self.monsters:
            sx, sy = self.screen((mo.x, mo.y))
            if abs(mx - sx) <= mo.hit[0] and abs(my - sy) <= mo.hit[1]:
                if mo.dead_t is None:
                    mo.hover_t = self.t if mo.hover_t is None else mo.hover_t
                    if self.t < max(mo.hover_t + mo.hover_lag, mo.blind_until):
                        return HASH["ground"]
                    return HASH["attack_bow" if self.weapon == "bow" else "attack_sword"]
                if self.t - mo.dead_t <= CORPSE_SEC and not mo.silent:
                    return HASH["corpse"]
        return HASH["ground"]

    def under(self, s):
        for mo in self.alive():
            sx, sy = self.screen((mo.x, mo.y))
            if abs(s[0] - sx) <= mo.hit[0] and abs(s[1] - sy) <= mo.hit[1]:
                return mo
        return None

    # -- input
    def press_at(self, s):
        self.down = (s, self.under(s))

    def release(self):
        if self.down is None:
            return
        s, mo = self.down
        self.down = None
        if mo is not None:
            self.target, self.walk_to = mo, None
            self.drags += 1
            self.dragged.append(mo.id)
            self.drag_t.append(self.t)
            if self.drag_ignore > 0 or (self.drag_walk_max is not None
                                        and math.hypot(mo.x - self.P[0], mo.y - self.P[1]) > self.drag_walk_max):
                self.drag_ignore = max(0, self.drag_ignore - 1)
                self.target = None  # rc13.11.37: the game took the drag but we stand
            return
        if s[1] > 740:  # the chat / HUD: no walk
            return
        self.target = None
        near = math.hypot(s[0] - self.char[0], s[1] - self.char[1]) <= self.self_click_px
        self.walk_to = None if self.walk_dead or near else self.world(s)
        from lineage_auto.vision.geometry import direction_index
        self.walk_clicks.append((self.t, direction_index(s[0] - self.char[0], s[1] - self.char[1]), self.world(s)))


class FakeBackend:
    name, trusted = "fake", True

    def __init__(self, game):
        self.game = game

    def move(self, x, y):
        if VIRTUAL:  # the screen point inside the small window -> the game's own 1280x960 px
            x, y = round((x - VX) * W / VW), round((y - VY) * H / VH)
        self.game.mouse = (x, y)

    def mouse_down(self, button="left"):
        if button == "left":
            self.game.press_at(self.game.mouse)

    def mouse_up(self, button="left"):
        if button == "left":
            self.game.release()

    def click(self, button="left"):
        if self.game.panel_click(self.game.mouse, button):
            return
        if button == "left":
            self.game.press_at(self.game.mouse)
            self.game.release()

    def press(self, key):
        if key == "enter" or self.game.chat:
            self.game.keys.append((self.game.t, f"chat:{key}"))
            self.game.chat = not self.game.chat if key == "enter" else True
            return
        self.game.keys.append((self.game.t, key))
        self.game.on_key(key)
        if key not in ("F1", "F2", "F3"):  # a hotbar slot (not a page): a spell costs MP, the HUD shows it
            self.game.mp = max(0, self.game.mp - SPELL_MP) if self.game.mp >= SPELL_MP else self.game.mp

    def key_up(self, key):
        pass


class FakeGrabber:
    def __init__(self, game, frames=None):
        self.game, self.frames = game, frames

    def _full(self):
        if self.frames:
            i = int(self.game.t // 1.0) % len(self.frames)
            return self.frames[i]
        return self.game.frame()

    def grab_bgr(self, rect):
        if GRAB_COST_SEC:
            time.sleep(GRAB_COST_SEC)  # rc13.11.34 (2): the patched clock - a picture costs the beat that takes it
        img = self._full()
        if VIRTUAL:
            from lineage_auto.vision.capture import fit_virtual
            m = rect.to_monitor()
            small = cv2.resize(img, (VW, VH), interpolation=cv2.INTER_AREA)  # what the small window shows
            x, y = m["left"] - VX, m["top"] - VY
            if (m["width"], m["height"]) == (VW, VH):
                self.game.grabs_full.append(self.game.t)
            return fit_virtual(small[y:y + m["height"], x:x + m["width"]], rect)
        if rect is not None and (rect.w, rect.h) != (W, H):
            x, y = int(rect.x), int(rect.y)
            return img[y:y + int(rect.h), x:x + int(rect.w)].copy()
        self.game.grabs_full.append(self.game.t)
        return img

    def grab_bgra(self, rect):
        return cv2.cvtColor(self.grab_bgr(rect), cv2.COLOR_BGR2BGRA)

    def grab_gray(self, rect):
        return cv2.cvtColor(self.grab_bgr(rect), cv2.COLOR_BGR2GRAY)

    def close_thread(self):
        pass


def _window_base():
    from lineage_auto.winapi.window import GameWindow
    return GameWindow if VIRTUAL else object  # rc13.11.44: ctx.rect() puts the virtual frame over a GameWindow only


class FakeWindow(_window_base()):
    attached, hwnd, title = True, 1, "fake"

    def __init__(self):
        self.hwnd, self.title = 1, "fake"

    def client_rect(self):
        from lineage_auto.winapi.window import ClientRect
        return ClientRect(VX, VY, VW, VH) if VIRTUAL else ClientRect(0, 0, W, H)

    def is_alive(self):
        return True

    def is_foreground(self):
        return True

    def activate(self):
        return True

    def __getattr__(self, name):  # resize / admin helpers: nothing to do
        return lambda *a, **k: None


class FakeKills:
    readable, fail_reason, magic_fail, no_mp, no_arrows, available = True, None, 0, 0, 0, True

    def __init__(self, game):
        self.game = game

    def update(self, frame):
        out, self.game.lines = list(self.game.lines), []
        return out

    def __getattr__(self, name):
        return lambda *a, **k: None


# ------------------------------------------------------------------------------------------------ vision patches
DETECT_COST_SEC = 0.0  # rc13.11.33 A: fake seconds one detection costs (0 = free, the old harness)
GRAB_COST_SEC = 0.0  # rc13.11.34 (2): fake seconds one screen picture costs (0 = free, the old harness)
READ_COST_SEC = 0.0  # rc13.11.35: fake seconds one cursor read costs (0 = free)
FAKE_DET_FPS = 0  # rc13.11.34 (2): > 0 = a detector THREAD at this rate (its own time: the beat never pays a detection)


SELF_BOXES = ()  # rc13.11.38: (dx, dy) of boxes the detector always gives on our own sprite


def fake_detect(frame_bgr, cx, cy, radius, *a, **k):
    if frame_bgr is None or frame_bgr.size == 0:
        return [], [], []
    if DETECT_COST_SEC:
        time.sleep(DETECT_COST_SEC)  # the patched clock: the model's time passes in the fight beat
    mask = cv2.inRange(frame_bgr[:, :, :3], np.array(MAGENTA), np.array(MAGENTA))
    n, _lab, stats, cent = cv2.connectedComponentsWithStats(mask)
    pts = [(int(cent[i][0]), int(cent[i][1])) for i in range(1, n) if stats[i][4] >= 80]
    pts = [p for p in pts if math.hypot(p[0] - cx, p[1] - cy) <= radius] + [(cx + dx, cy + dy) for dx, dy in SELF_BOXES]
    pts.sort(key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
    return pts, [], []


def install_vision(game, real_vision=False):
    from lineage_auto.vision import minimap, party_bars, party_minimap, party_screen, yolox_mobs
    from lineage_auto.winapi import cursor as wcursor, hotkeys
    from lineage_auto.runtime import session as sess_mod

    saved = []

    def setp(obj, name, value):
        saved.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def cursor():
        if READ_COST_SEC:
            time.sleep(READ_COST_SEC)  # rc13.11.35: the patched clock - a cursor read costs the beat
        return game.cursor()
    setp(wcursor.CursorProbe, "_current_hash", staticmethod(cursor))
    setp(hotkeys, "escape_is_down", lambda: False)
    setp(hotkeys, "own_window_focused", lambda: False)
    setp(sess_mod, "fit_client", lambda *a, **k: None)
    setp(sess_mod, "session_device", lambda *a, **k: "fake")
    setp(sess_mod, "DetectorThread", (lambda ctx: FakeDetector(game, ctx)) if FAKE_DET_FPS else _no_detector)
    setp(sess_mod.detect_proc, "install", lambda *a, **k: None)  # rc13.11.11: no detector child process here
    setp(sess_mod, "threading", types.SimpleNamespace(Thread=_NoThread, Lock=__import__("threading").Lock))
    if not real_vision:
        setp(yolox_mobs, "detect", fake_detect)
        setp(yolox_mobs, "model_path", lambda *a, **k: None)
        setp(sess_mod, "ensure_session", lambda *a, **k: None)

        def find(frame, char=None):
            p = None if game.hide_crown else game.crown_point()
            if game.crowns:
                game._crown_i += 1  # 031912: the crown read jumped between two places, read after read
            return p if p is not None and 0 <= p[0] < W and 0 <= p[1] < 760 else None
        setp(party_screen, "find", find)
        setp(minimap, "read", lambda *a, **k: None)
        setp(party_minimap, "read", lambda *a, **k: None)
        setp(party_minimap, "self_is_leader", lambda *a, **k: False)
        # rc13.11.31: the members' HP bar anchors (targeting: the box sits MEMBER_DY under it)
        setp(party_bars, "members", lambda *a, **k: [(game.screen(p)[0], game.screen(p)[1] - 40) for p in game.players])
        setp(party_bars, "own_class", lambda *a, **k: None)
        setp(sess_mod, "own_class", lambda *a, **k: None)
        if game.party:  # rc13.11: the support wizard reads the fake party panel / hotbar page / countdown
            from lineage_auto.vision import buff_column, hotbar
            setp(party_bars, "read_panel", game.panel_rows)
            setp(hotbar, "open_page", lambda f: game.page)
            setp(hotbar, "slot_ready", lambda f, key, icon: game.t - game.key_t.get(key, -9.0) >= 1.0)
            setp(buff_column, "has", lambda f, icon: False)
    return saved


def restore(saved):
    for obj, name, value in reversed(saved):
        setattr(obj, name, value)


class FakeDetector:
    """rc13.11.34 (2): runtime.detector.DetectorThread on the fake clock - a new detection every 1 / FAKE_DET_FPS s, made
    in its own thread (no cost to the beat); newest() waits (fake time) up to ``wait`` for one newer than seen_seq."""

    def __init__(self, game, ctx):
        self.game, self.ctx, self.latest = game, ctx, None

    def __getattr__(self, name):
        return lambda *a, **k: None

    def describe(self):
        return f"fake thread {FAKE_DET_FPS}/s"

    def _make(self, seq):
        if self.latest is not None and self.latest.seq == seq:
            return self.latest
        from lineage_auto.runtime.detector import Detection
        frame = self.game.frame()
        char = self.ctx.char_pos(self.ctx.rect())
        hits, figs, dies = fake_detect(frame, char[0], char[1], 4000)
        self.latest = Detection(seq=seq, t=time.time(), frame=frame, char=tuple(char), hits=hits, figures=figs,
                                dies=dies, ms=70.0)
        return self.latest

    def newest(self, seen_seq, wait=0.0):
        period = 1.0 / FAKE_DET_FPS
        seq = int(time.time() / period)
        if seq <= seen_seq and wait > 0:
            time.sleep(min(wait, max(0.0, (seen_seq + 1) * period - time.time()) + 1e-4))
            seq = int(time.time() / period)
        return self._make(seq)


def _no_detector(ctx):
    raise RuntimeError("e2e: detect in the loop")


class _NoThread:
    def __init__(self, *a, **k):
        pass

    def start(self):
        pass

    def is_alive(self):
        return True


# ------------------------------------------------------------------------------------------------ one run
class Run:
    def __init__(self, cls="elf", weapon="bow", move_range=1, reach=320, leader_steps=None, leader_dir=(-1, -1),
                 crowns=None, wall=None, mp=100, real_frames=None, setup=None, seconds=120.0, quiet=True,
                 hunt_map="blessed_orc"):
        from lineage_auto.config.models import AccountSettings
        from lineage_auto.control.arbiter import InputArbiter
        from lineage_auto.runtime import session as sess_mod
        from lineage_auto.runtime.recorder import Recorder
        from lineage_auto.vision.geometry import char_anchor

        random.seed(11)  # walk clicks are jittered: the same run every time
        self.char = char_anchor(W, H)
        self.game = game = FakeGame(self.char, weapon=weapon, reach=reach, wall=wall, mp=mp)
        if leader_steps is not None:
            n = math.hypot(*leader_dir)
            game.leader = self.leader_at(leader_steps, leader_dir[0] / n, leader_dir[1] / n)
        if crowns:
            game.crowns = [self.leader_at(s, dx / math.hypot(dx, dy), dy / math.hypot(dx, dy))
                           for s, (dx, dy) in crowns]
            game.leader = game.crowns[0]
        self.clock = clock = Clock(game)
        self.tmp = tempfile.mkdtemp(prefix="e2e_")
        acc = AccountSettings(character_class=cls)
        acc.name = f"e2e_{cls}"
        acc.weapon = weapon if cls != "wizard" else ""
        acc.hunt_map = hunt_map
        acc.scan.move_range = move_range
        acc.scan.attack_range_px = reach if weapon == "bow" else 0
        acc.scan.home_mode = "leader" if (leader_steps is not None or crowns) else acc.scan.home_mode
        acc.record.while_hunting = True
        acc.record.interval_sec = 1.0
        acc.health.read_hud_numbers = True
        acc.cursor_hashes.update(attack=f"{HASH['attack_bow']},{HASH['attack_sword']}", corpse=HASH["corpse"],
                                 ground=HASH["ground"], npc=HASH["npc"], cast=HASH["cast"])
        # rc13.11.33 (7): the zone is an ellipse hypot(dx, dy x iso_y_factor) by default (2); the scenarios written before
        # it laid their zones out as circles - they keep 1.0, the rc13.11.33 ones set 2.0 themselves
        acc.scan.iso_y_factor = 1.0
        # rc13.11.34 B: a sword walks to its target by default ("walk"); the scenarios written before it keep the drag
        # from afar they were measured with - the rc13.11.34 ones set "walk" themselves
        acc.scan.melee_approach = "drag"
        # rc13.11.40: FakeGame draws the crown BAR_DY over the leader's feet (the real game: leader_feet_dy 105)
        from lineage_auto.vision.party_screen import BAR_DY
        acc.scan.leader_feet_dy = BAR_DY
        if setup:
            setup(acc, game, self)
        self.acc = acc
        self.real_frames = real_frames
        self.saved = install_vision(game, real_vision=real_frames is not None)
        patch_time(clock)
        self.saved.append((sess_mod, "Recorder", sess_mod.Recorder))
        self.rec_t0 = 0.0

        def recorder(account, mode, rect=None, **k):
            self.rec_t0 = game.t  # events.jsonl "t" = game.t - rec_t0
            return Recorder(account, mode, rect=rect, root=self.tmp, clock=time.time)
        sess_mod.Recorder = recorder
        self.logs = []
        try:
            from lineage_auto.runtime.session import AccountSession
            self.s = s = AccountSession(acc, FakeBackend(game), FakeGrabber(game, real_frames), InputArbiter())
            s.ctx.window = FakeWindow()
            s.ctx.sleep = lambda t: (clock.sleep(t), s.ctx.running)[1]
            s.ctx.log = (lambda m: self.logs.append((round(game.t, 2), m))) if quiet else print
            s.ctx.hud = types.SimpleNamespace(available=True, read=lambda f: {
                "hp": (game.hp, 100), "mp": (int(game.mp), game.mp_max)})
            fake_clocks(s, clock)
            self.beats = []
            tick = s._recording_tick  # called once at the top of every beat
            end = clock.now + seconds

            self._stop_n = None

            def counted():
                self.beats.append(game.t)
                if clock.now >= end:
                    if self._stop_n is None:
                        self._stop_n = len(game.walk_clicks)
                    s.ctx.request_stop()
                return tick()
            s._recording_tick = counted
            self.started = s.start()
            if self.started:
                if real_frames is None:
                    s.targeting.kill_watch = FakeKills(game)
                s._run()
                # rc13.11.30 (5): the stop's one click on our feet is not a walk of the hunt
                n = self._stop_n if self._stop_n is not None else len(game.walk_clicks)
                self.stop_clicks = game.walk_clicks[n:]
                del game.walk_clicks[n:]
        finally:
            unpatch_time()
            restore(self.saved)
        self.read_record()

    def leader_at(self, steps, ux, uy):
        """World feet of a leader ``steps`` away along (ux, uy), as LeaderHome measures it (minimap px / step)."""
        from lineage_auto.vision import minimap
        k = minimap.SCALE  # client px per minimap px at 1280
        px = steps * minimap.STEP_MM * k
        return (ux * px, uy * px)

    def read_record(self):
        dirs = sorted(glob.glob(os.path.join(self.tmp, "*_hunt")))
        self.events, self.summary = [], None
        for d in dirs:
            p = os.path.join(d, "events.jsonl")
            if os.path.exists(p):
                self.events += [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
            sp = os.path.join(d, "summary.json")
            if os.path.exists(sp):
                self.summary = json.load(open(sp, encoding="utf-8"))
        self.kinds = Counter(e["kind"] for e in self.events)

    # -- measures
    def max_event_rate(self):
        per = defaultdict(Counter)
        for e in self.events:
            if e["kind"] in ("skills_loaded",):
                continue
            per[int(e["t"])][e["kind"]] += 1
        worst = max(((n, k) for c in per.values() for k, n in c.items()), default=(0, None))
        return worst

    def max_beats(self):
        c = Counter(int(t) for t in self.beats)
        return max(c.values(), default=0)

    def frame_gap(self):
        t = sorted(self.game.grabs_full)
        if not t:
            return 999.0
        return max([b - a for a, b in zip(t, t[1:])] + [t[0] - 0.0])

    def general(self, name):
        rate, kind = self.max_event_rate()
        res = dict(kills=len(self.game.kills), max_rate=rate, rate_kind=kind, beats=self.max_beats(),
                   frame_gap=round(self.frame_gap(), 2), idle=round(self.game.idle_max, 1),
                   loop_stall=self.kinds.get("loop_stall", 0), summary=self.summary is not None)
        check(rate <= 20, f"{name}: no event > 20/s (max {rate} {kind})")
        check(res["beats"] <= 50, f"{name}: <= 50 beats/s ({res['beats']})")
        check(res["frame_gap"] <= 1.5, f"{name}: a frame every second (longest gap {res['frame_gap']} s)")
        check(res["summary"], f"{name}: summary.json written")
        stops = self.kinds.get("stop_cancel_walk", 0)  # rc13.11.30 (5): one click on our feet at the stop, then none
        check(stops == 1 and len(getattr(self, "stop_clicks", ())) <= 1,
              f"{name}: stop = exactly one cancel click ({stops} events, {len(getattr(self, 'stop_clicks', ()))} clicks)")
        return res

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def back_and_forth(clicks):
    """How many times the walk turned round (a click opposite +-1 of the one before)."""
    n = 0
    dirs = [d for _t, d, _w in clicks if d is not None]
    for a, b in zip(dirs, dirs[1:]):
        if (b - a) % 8 in (3, 4, 5):
            n += 1
    return n


RESULTS = {}


def idle_ok(name, r, limit=3.0):
    return check(r.game.idle_max <= limit, f"{name}: never idle > {limit:.0f} s with a monster in reach "
                                           f"({r.game.idle_max:.1f} s)")


# ------------------------------------------------------------------------------------------------ scenarios
def sc_a():
    """Elf bow, leader 7.6 steps, move_range 1, 3 monsters in reach of the leader's spot."""
    def setup(acc, game, run):
        lx, ly = game.leader
        for dx, dy in ((80, -40), (-90, 30), (40, 90)):
            game.add(lx + dx, ly + dy)
    r = Run("elf", "bow", move_range=1, leader_steps=7.6, setup=setup)
    res = r.general("a")
    d = math.hypot(r.game.P[0] - r.game.leader[0], r.game.P[1] - r.game.leader[1]) / STEP
    check(r.game.walk_clicks, f"a: walked toward the leader ({len(r.game.walk_clicks)} clicks, ends {d:.1f} steps)")
    check(len(r.game.kills) >= 3, f"a: kills >= 3 ({len(r.game.kills)})")
    check(r.kinds.get("loop_stall", 0) == 0, f"a: no loop_stall ({r.kinds.get('loop_stall', 0)})")
    idle_ok("a", r)
    return r, res


def sc_b():
    """As a, but a fence between us and the leader: follow_blocked <= 3, monsters in reach are still shot."""
    def setup(acc, game, run):
        lx, ly = game.leader
        for dx, dy in ((80, -40), (-90, 30), (40, 90)):
            game.add(lx + dx, ly + dy)
    r = Run("elf", "bow", move_range=1, leader_steps=7.6, wall=-40, setup=setup)
    res = r.general("b")
    nb = r.kinds.get("follow_blocked", 0)
    res["follow_blocked"] = nb
    check(1 <= nb <= 3, f"b: follow_blocked 1..3 ({nb})")
    check(len(r.game.kills) >= 2, f"b: kills >= 2 ({len(r.game.kills)})")
    idle_ok("b", r)  # rc13.11.26: a paused follow (follow_blocked) no longer ends every fight as leader_far
    return r, res


def sc_c():
    """The crown read jumps S 11 <-> NE 5 steps every read (031912), move_range 10."""
    r = Run("elf", "bow", move_range=10, crowns=[(11, (0, 1)), (5, (1, -1))])
    res = r.general("c")
    turns = back_and_forth(r.game.walk_clicks)
    res["turns"] = turns
    check(turns <= 2, f"c: no walking back and forth (turned {turns} times, {len(r.game.walk_clicks)} clicks)")
    check(r.kinds.get("leader_jump", 0) > 0, f"c: leader_jump logged ({r.kinds.get('leader_jump', 0)})")
    return r, res


def sc_d():
    """A crowd of 4 by the leader: the next one is attacked within 2 s of a kill, no capped fight."""
    def setup(acc, game, run):
        lx, ly = game.leader
        for dx, dy in ((30, -20), (-30, 20), (10, 30), (-20, -30)):
            game.add(lx + dx, ly + dy, hp_sec=4.0)
    r = Run("elf", "bow", move_range=3, leader_steps=4.0, leader_dir=(1, -1), setup=setup)
    res = r.general("d")
    idle_ok("d", r)
    drags = sorted(e["t"] for e in r.events if e["kind"] == "drag_chat")
    gaps = []  # kill (game clock) -> the next drag_chat (recorder clock), the last kill has no next
    for k in r.game.kill_t[:-1]:
        nxt = [d for d in drags if d >= k - r.rec_t0]
        if nxt:
            gaps.append(nxt[0] - (k - r.rec_t0))
    worst = max(gaps, default=99.0)
    res["kill_to_next"] = round(worst, 2)
    caps = sum(1 for e in r.events if e["kind"] == "fight_end" and "cap" in str(e.get("outcome", "")))
    check(len(r.game.kills) >= 3 and worst <= 2.0, f"d: next attack <= 2 s after a kill (worst {worst:.2f} s, "
                                                   f"{len(r.game.kills)} kills)")
    check(caps == 0, f"d: no capped fight ({caps})")
    return r, res


def sc_e():
    """MP under the spell's cost: the spell key is never pressed, hand attacks go on."""
    def setup(acc, game, run):
        slot = acc.attack("F5")
        game.mp_regen = 0.0  # MP stays under the cost the whole hunt
        slot.enabled, slot.skill_id, slot.page, slot.min_mp = True, "386", "F1", 0
        if hasattr(slot, "mp_need"):
            slot.mp_need = 50
        lx, ly = game.leader
        for dx, dy in ((80, -40), (-90, 30), (40, 90)):
            game.add(lx + dx, ly + dy)
    r = Run("elf", "bow", move_range=3, leader_steps=2.0, mp=10, setup=setup)
    res = r.general("e")
    f5 = [k for _t, k in r.game.keys if k == "F5"]
    res["spell_keys"] = len(f5)
    check(not f5, f"e: 0 presses of the spell key ({len(f5)})")
    check(len(r.game.kills) >= 2, f"e: hand attacks still kill ({len(r.game.kills)})")
    return r, res


def sc_f():
    """Sword prince standing by the leader (rc13.11.23): monsters 214-347 px off are never walked to; one that walks up
    to us is killed; no reach learning."""
    def setup(acc, game, run):
        acc.scan.tank_guard_steps, acc.scan.melee_pull = 20, False  # rc13.11.20: the 20-step guard = pull off
        for ang, d in ((0.2, 214), (3.0, 280), (-0.15, 347)):  # isometric: 347 px across = 17-18 steps
            game.add(math.cos(ang) * d, math.sin(ang) * d, aggro_px=0)
        game.add(-60.0, -260.0, aggro_px=400)  # comes to us
    r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup)
    res = r.general("f")
    learned = r.kinds.get("reach_learn", 0)
    killed = [m.id for m in r.game.monsters if m.dead_t is not None]
    check(killed == [3], f"f: only the monster that came is killed ({killed})")
    _stand_check("f", r)
    check(learned == 0, f"f: no reach_learn ({learned})")
    return r, res


def sc_f2():
    """The f monsters with the pull trip on: the trips go where the boxes are seen (E / W), never blind."""
    def setup(acc, game, run):
        acc.scan.melee_pull = True  # rc13.11.21: off by default
        for ang, d in ((0.2, 214), (3.0, 280), (-0.15, 347)):
            game.add(math.cos(ang) * d, math.sin(ang) * d)
    r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup)
    res = r.general("f2")
    outs = [e.get("dir") for e in r.events if e["kind"] == "pull_out"]
    res["dirs"] = outs[:6]
    check(len(r.game.kills) >= 2, f"f2: pull on, monsters seen 214-347 px off: >= 2 kills ({len(r.game.kills)}, dirs {outs[:6]})")
    return r, res


def sc_g():
    """Knight, the pull trip off (rc13.11.20: tank.Pull is gone): a monster 24 steps out is never pulled."""
    def setup(acc, game, run):
        acc.scan.melee_pull, acc.scan.tank_pull = False, True
        lx, ly = game.leader
        game.add(lx + 24 * STEP * 0.7, ly + 24 * STEP * 0.5, hp_sec=3.0)
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=40.0)
    res = r.general("g")
    pulls = [e["kind"] for e in r.events if e["kind"].startswith("pull_") and e["kind"] != "pull_settings"]
    res["pull"] = pulls[:4]
    check(not pulls and not r.game.drags, f"g: pull off - no trip, no drag ({pulls[:4]}, {r.game.drags} drags)")
    return r, res


LURE_ZONE_PX, LURE_BACK_PX, LURE_AGGRO_PX = 160, 100, 130  # rc13.11.27: zone / turn-home px, the fake aggro


def _pull_run(name, extra=None, weapon="sword", seconds=120.0):
    """rc13.11.20: prince, leader 1 step NW, 2 monsters 100 px off the line NE at 12 / 20 steps, 4 at 27 steps within
    R; the fake game's aggro shortened to 30 px so only a hit (or walking onto one) pulls."""
    global AGGRO_PX
    old = AGGRO_PX
    AGGRO_PX = LURE_AGGRO_PX  # rc13.11.27: a lure trip only brings monsters that chase (aggro past pull_back_px)

    from lineage_auto.features import pull_trip
    way = pull_trip.Planner().choose({}, to_leader=(-0.7071, -0.7071), steps=27)  # NE: E / SE / S clamped
    ux, uy = pull_trip.unit(way)
    px = pull_trip.px_per_step(way)

    def along(steps, side=0.0):
        return (ux * steps * px + uy * side, uy * steps * px - ux * side)

    def setup(acc, game, run):
        acc.scan.melee_pull = True
        acc.scan.pull_zone_px, acc.scan.pull_back_px = LURE_ZONE_PX, LURE_BACK_PX
        for st, side in ((12, 100), (20, -100)):
            game.add(*along(st, side), hp_sec=6.0)
        for dx, dy in ((70, 0), (-70, 0), (0, -55), (0, 55)):  # apart: the fake detector merges touching boxes
            x, y = along(27)
            game.add(x + dx, y + dy, hp_sec=6.0)
        if extra:
            extra(acc, game, run)
    try:
        r = Run("prince", weapon, move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=seconds)
    finally:
        AGGRO_PX = old
    res = r.general(name)
    seq = [e for e in r.events if e["kind"].startswith("pull_") and e["kind"] != "pull_settings"]
    res["pull"] = Counter(e["kind"] for e in seq)
    res["back"] = [e.get("why") for e in seq if e["kind"] == "pull_back"]
    res["home"] = [e.get("dist_px") for e in seq if e["kind"] == "pull_home"]
    return r, res, seq


def sc_r():
    """rc13.11.27 pull: the monsters on screen outside the zone (160 px round the leader) -> lure trips (walk toward one,
    no hit, back at 100 px from it, it chases), home within 30 px of 80 px, all die by the
    leader, no step out of the ring after a return."""
    from lineage_auto.features import pull_trip
    r, res, seq = _pull_run("r")
    kinds = [e["kind"] for e in seq]
    # rc13.11.30: no pull_near - the monster that follows (pull_follow) sends us back
    i = kinds.index("pull_follow") if "pull_follow" in kinds else -1
    ok_order = i > 0 and "pull_out" in kinds[:i] and "pull_back" in kinds[i:] and "pull_home" in kinds[i:] and (
        kinds.index("pull_back", i) < kinds.index("pull_home", i))
    check(ok_order, f"r: out -> a monster follows -> back -> home ({kinds[:12]})")
    check("pull_hit" not in kinds, "r: a lure trip hits nothing")
    check(not res["pull"].get("pull_skip_mob"), f"r: no monster skipped on the way ({res['pull']})")
    check(any(e["kind"] == "pull_screen_far" for e in r.events), "r: monsters seen on screen first: a targeted trip")
    homes = [e for e in seq if e["kind"] == "pull_home"]
    errs = [e.get("home_err_px") for e in homes]
    check(homes and all(x is not None and abs(x) <= pull_trip.HOME_TOL_PX for x in errs),
          f"r: every trip home on the stop distance 80 +- 30 px (err {errs})")
    lx, ly = r.game.leader
    by = [round(math.hypot(m.x - lx, m.y - ly)) for m in r.game.monsters if m.dead_t is not None]
    check(len(by) == len(r.game.monsters) and max(by) <= 12 * STEP,
          f"r: every monster dies by the leader (px from it {by}, kills {r.game.kills})")
    pt = (r.summary or {}).get("hunt", r.summary or {}).get("pull_trips") if r.summary else None
    res["summary"] = pt
    check(bool(pt) and pt.get("on") and pt.get("n", 0) >= 1 and pt.get("pull_over_m") == 0
          and pt.get("step_out_after_home") == 0 and (pt.get("fights_near_leader_pct") or 0) >= 80,
          f"r: summary pull_trips ({pt})")
    return r, res


def sc_r2():
    """Pull trip aborts: HP falls on the way out -> back (hp); a monster by the leader -> back (guard)."""
    def hp_low(acc, game, run):
        acc.scan.pull_abort_hp = 60

        def tick(g):
            if g.P[0] > 8 * STEP and not getattr(g, "_hit_done", False):
                g.hp, g._hit_done = 55, True
        game.tick_fn = tick
    r, res, seq = _pull_run("r2a", hp_low, seconds=40.0)
    check("hp" in res["back"], f"r2: HP 55 < 60 on the way -> back hp ({res['back']})")
    r.cleanup()

    def guard(acc, game, run):
        def tick(g):
            if g.P[0] > 8 * STEP and not getattr(g, "_spawned", False):
                g._spawned = True
                g.add(g.leader[0] + 30, g.leader[1] + 10, hp_sec=3.0)
        game.tick_fn = tick
    r, res2, seq = _pull_run("r2b", guard, seconds=60.0)  # rc13.11.33: the lure stops at aggro distance - a 2nd trip
    check("guard" in res2["back"], f"r2: a monster in the leader's ring -> back guard ({res2['back']})")
    ab = [e for e in r.events if e["kind"] == "pull_abort_leader"]
    spawned = r.game.monsters[-1]
    check(ab and ab[0].get("why") == "zone_mob" and spawned.dead_t is not None,
          f"r2: rc13.11.33 (10) pull_abort_leader zone_mob, then that monster killed ({ab[:1]}, dead {spawned.dead_t})")
    # rc13.11.23: after the trip it stands at its guard spot - that monster is fought only if it comes (no step to it)
    trips, t0 = [], None
    for e in seq:
        if e["kind"] in ("pull_wait", "pull_screen_far"):  # rc13.11.26: a targeted trip starts without a wait
            t0 = r.rec_t0 + e["t"]
        elif e["kind"] == "pull_trip" and t0 is not None:
            trips.append((t0, r.rec_t0 + e["t"]))
            t0 = None
    fol = [r.rec_t0 + e["t"] for e in r.events if e["kind"] in ("follow_click", "intercept")]  # rc13.11.25 / .29 F2
    outside = [round(t, 1) for t, _d, _w in r.game.walk_clicks if not any(a - 0.1 <= t <= b + 0.1 for a, b in trips)
               and not any(abs(t - f) <= 0.1 for f in fol)]
    check(not outside, f"r2: no ground click outside the trips but the follow ({outside[:6]})")
    res.update(back_guard=res2["back"])
    return r, res


def sc_r3():
    """Pull trip: a fence ~8 steps out -> stuck, detours, still home; a bow never pulls."""
    def fence(acc, game, run):
        game.wall = 100.0
        game.monsters.clear()  # rc13.11.26: a monster on screen = a targeted trip; the free trip meets the fence
    r, res, seq = _pull_run("r3", fence, seconds=60.0)
    check(res["pull"].get("pull_stuck", 0) >= 1 and res["pull"].get("pull_detour", 0) >= 1,
          f"r3: stuck + detour ({res['pull']})")
    check(any(h is not None and h <= 120 for h in res["home"]), f"r3: home after the fence ({res['home']})")
    r.cleanup()
    r, res2, seq = _pull_run("r3b", weapon="bow", seconds=40.0)
    check(not seq, f"r3: a bow never pulls ({[e['kind'] for e in seq][:4]})")
    res.update(bow_pull=len(seq))
    return r, res


def _far_run(name, mobs, seconds=40.0, band=False):
    """rc13.11.21: prince, leader 1 step NW, pull on; ``mobs`` = [(x, y, aggro_px)] (aggro_px 0 = passive: only a hit
    pulls it). -> (run, summary, pull events). rc13.11.31: ``band`` False = no band fights (these runs check the pull)."""
    def setup(acc, game, run):
        acc.scan.melee_pull = True
        if not band:
            acc.scan.band_wait_sec = 1e9
        acc.scan.pull_zone_px, acc.scan.pull_back_px = LURE_ZONE_PX, LURE_BACK_PX
        for x, y, ag in mobs:
            game.add(x, y, hp_sec=6.0, aggro_px=max(ag, LURE_AGGRO_PX))  # rc13.11.27: lured = it must chase
    r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=seconds)
    res = r.general(name)
    seq = [e for e in r.events if e["kind"].startswith("pull_") and e["kind"] != "pull_settings"]
    res["pull"] = Counter(e["kind"] for e in seq)
    res["back"] = [e.get("why") for e in seq if e["kind"] == "pull_back"]
    return r, res, seq


def _sw(steps, side=0.0):
    """A point ``steps`` iso steps SW of us (12.6 px a step that way), ``side`` px across the line."""
    from lineage_auto.features import pull_trip
    ux, uy = pull_trip.unit(3)
    d = steps * pull_trip.px_per_step(3)
    return ux * d - uy * side, uy * d + ux * side


def _pull_ok(name, r, seq, min_kills, near_pct=80):
    """rc13.11.26: the rules every pull run keeps - no monster skipped, never more than M brought, every arrival within
    HOME_TOL_PX of the stop distance, the kills by the leader, no step out of the ring after a return."""
    from lineage_auto.features import pull_trip
    errs = [e.get("home_err_px") for e in seq if e["kind"] == "pull_home"]
    pt = (r.summary or {}).get("hunt", r.summary or {}).get("pull_trips") or {}
    check(not any(e["kind"] == "pull_skip_mob" for e in seq), f"{name}: no monster skipped on the way")
    check(errs and all(x is not None and abs(x) <= pull_trip.HOME_TOL_PX for x in errs),
          f"{name}: home on the stop distance (err {errs})")
    check(pt.get("pull_over_m") == 0 and pt.get("step_out_after_home") in (0, None), f"{name}: summary ({pt})")
    check(len(r.game.kills) >= min_kills and (pt.get("fights_near_leader_pct") or 0) >= near_pct,
          f"{name}: >= {min_kills} kills, >= {near_pct} % by the leader ({r.game.kills}, "
          f"{pt.get('fights_near_leader_pct')})")


def sc_s():
    """rc13.11.26: monsters N / E / S and a pack SW, all past the guard zone: each pulled by a targeted trip (nearest
    first, one hit each, the pack round it within R), fought by the leader."""
    far = (-330.0, -20.0)  # rc13.11.30 (2): W, inside the leader's 85 % frame (SW 22 steps sat 250 px under its feet)
    mobs = [(*far, 0), (far[0] + 60, far[1] - 30, 0), (far[0] - 65, far[1] - 25, 0),  # the pack (R 100, apart)
            (*_sw(13, 45), 0), (*_sw(17, -45), 0),  # passive, next to the way
            (40.0, -180.0, 0), (280.0, 30.0, 0), (60.0, 190.0, 0)]  # N / E / S, nearer than the pack
    r, res, seq = _far_run("s", mobs, seconds=90.0)
    check(any(e["kind"] == "pull_screen_far" for e in seq), "s: targeted trips at the monsters seen")
    _pull_ok("s", r, seq, 6)
    return r, res


def sc_s2():
    """rc13.11.26: the farthest 23 steps W, 3 aggressive monsters on the way: never more than M brought, the kills by
    the leader."""
    r, res, seq = _far_run("s2", [(-23 * STEP, 0, 0), (-8 * STEP, -30, 60), (-11 * STEP, 30, 60), (-14 * STEP, -30, 60)],
                           seconds=60.0)
    _pull_ok("s2", r, seq, 3, near_pct=40)  # aggressive ones catch us mid-fight 160-230 px off (zone 2 x 80)
    return r, res


def sc_s3():
    """rc13.11.26: the farthest 23 steps W, 2 aggressive on the way: every monster pulled and killed by the leader."""
    r, res, seq = _far_run("s3", [(-23 * STEP, 0, 0), (-8 * STEP, -30, 60), (-11 * STEP, 30, 60)], seconds=60.0)
    _pull_ok("s3", r, seq, 3, near_pct=40)
    return r, res


def sc_u():
    """rc13.11.26 tests 1 / 3 / 6: knight, leader_stop_px 200, leader W, pull on. Two monsters 1.5 x 200 px off the
    leader (inside its guard zone) are fought there first, no trip; one 3 x 200 px off is pulled by a targeted trip
    after them and dies inside the zone; every return lands 200 +- 30 px from the crown, no step out after it."""
    from lineage_auto.features import pull_trip
    holder = {}

    def setup(acc, game, run):
        acc.scan.melee_pull, acc.scan.leader_stop_px = True, 200
        acc.scan.pull_back_px = LURE_BACK_PX
        lx, ly = game.leader
        # rc13.11.30 (2): B inside the leader's 85 % frame (480 x 0.85 = 408 px across), past zone 340 + gap 40
        acc.scan.pull_zone_px, acc.scan.pull_min_gap_px = 340, 40
        for dx, dy in ((300.0, 60.0), (200.0, -150.0), (400.0, -120.0)):  # A, A2 (in the zone), B (past it)
            holder.setdefault("i", []).append(len(game.monsters))
            game.add(lx + dx, ly + dy, hp_sec=6.0, aggro_px=LURE_AGGRO_PX if dx > 350 else 0)
    # the leader W: NW at 200 px puts its crown (137 px over the feet) under the screen's top band, off the reader
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(200), leader_dir=(-1, 0), setup=setup, seconds=90.0)
    res = r.general("u")
    seq = [e for e in r.events if e["kind"].startswith("pull_") and e["kind"] != "pull_settings"]
    a, a2, b = holder["i"]
    mons = r.game.monsters
    far = [e for e in seq if e["kind"] == "pull_screen_far"]
    dead_a = max(mons[a].dead_t or 1e9, mons[a2].dead_t or 1e9) - r.rec_t0
    check(mons[a].dead_t is not None and mons[a2].dead_t is not None, "u: both monsters in the guard zone die")
    check(far and all(e["t"] >= dead_a - 0.5 for e in far),
          f"u: no trip while a monster stands in the zone (trips at {[e['t'] for e in far]}, zone clear {dead_a:.1f})")
    lx, ly = r.game.leader
    check(mons[b].dead_t is not None and math.hypot(mons[b].x - lx, mons[b].y - ly) <= 400,
          f"u: the 3 x one pulled, dies in the zone ({round(math.hypot(mons[b].x - lx, mons[b].y - ly))} px)")
    errs = [e.get("home_err_px") for e in seq if e["kind"] == "pull_home"]
    check(errs and all(x is not None and abs(x) <= pull_trip.HOME_TOL_PX for x in errs),
          f"u: home on 200 +- 30 px (err {errs})")
    pt = (r.summary or {}).get("hunt", r.summary or {}).get("pull_trips") or {}
    check(pt.get("fights_near_leader_pct") == 100.0 and pt.get("step_out_after_home") in (0, None),
          f"u: every kill by the leader, no step out after a return ({pt})")
    res.update(home_err=errs, pulls=len(far))
    return r, res


def sc_h():
    """Wizard with 3 buff skills: each pressed on its schedule, never a drag."""
    every = {"F7": 20.0, "F10": 30.0, "F12": 40.0}

    def setup(acc, game, run):
        # the three self buffs of the 031912 / 052106 elf (skills_loaded): 385 / 397 / 391
        run.buff_keys = {}
        for (key, sec), skill in zip(every.items(), ("385", "397", "391")):
            slot = acc.buff(key)
            slot.enabled, slot.skill_id, slot.page, slot.repeat_sec, slot.duration_sec = True, skill, "F1", sec, sec
            run.buff_keys[key] = sec
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(80), setup=setup)
    res = r.general("h")
    # the game's own key log (the opening casts run before the recorder exists): a double press = one cast
    casts = Counter()
    last = {}
    for t, k in r.game.keys:
        if t - last.get(k, -9.0) > 0.5:
            casts[k] += 1
        last[k] = t
    ok = bool(getattr(r, "buff_keys", None))
    detail = {}
    for key, sec in (getattr(r, "buff_keys", None) or {}).items():
        n = casts.get(key, 0)  # a buff key goes out as a double press: count the casts
        want = int(120 // sec)
        detail[key] = n
        ok = ok and want <= n <= want + 1
    res["buff_presses"] = detail
    check(ok, f"h: 3 buffs pressed on schedule ({detail}, every {every})")
    check(r.game.drags == 0 and r.kinds.get("drag_chat", 0) == 0, f"h: no drag_chat ({r.game.drags})")
    return r, res


def _support_party(game, n, hps, **kw):
    """rc13.11: n party members with made-up name pictures (party_bars.sig_similarity tells them apart)."""
    from lineage_auto.vision import party_bars
    rng = np.random.default_rng(5)
    x0, x1, dy0, dy1 = party_bars.NAME_BOX
    game.party = [dict(sig=party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.75), hp=float(hp), **kw)
                  for hp in hps[:n]]
    return [m["sig"] for m in game.party]


def _spell(icon, key, target, every, hp=100, mp_stop=0):
    from lineage_auto.config.models import SupportSpell
    return SupportSpell.from_dict({"icon": icon, "page": "F2", "key": key, "target": target, "repeat_sec": every,
                                   "hp_below": hp, "mp_stop_pct": mp_stop, "mp_need": SPELL_MP, "enabled": True})


def _presses(game):
    """{(key, row): [t, ...]} of what the fake game saw go out."""
    out = {}
    for t, key, row in game.casts:
        out.setdefault((key, row), []).append(round(t, 1))
    return out


def sc_h2():
    """rc13.11 Support tab: wizard, 3 members, heal both < 70 %, pinwheel party 120 s, shield 300 s for one member,
    ray_sword self 600 s; MP low 420-520 s = buffs stop, heals go on. 600 fake s."""
    from lineage_auto.config.models import SupportMember

    def setup(acc, game, run):
        sigs = _support_party(game, 3, (100, 100, 100))
        acc.support.spells = [_spell("heal", "F5", "both", 0, hp=70), _spell("pinwheel", "F9", "party", 120, mp_stop=40),
                              _spell("shield", "F6", "party", 300, mp_stop=40),
                              _spell("ray_sword", "F8", "self", 600, mp_stop=40)]
        acc.support.members = [SupportMember(sig=sigs[0], name="m1", buffs=[["pinwheel", 0.0, 0]]),
                               SupportMember(sig=sigs[1], name="m2", buffs=[["pinwheel", 0.0, 0]]),
                               SupportMember(sig=sigs[2], name="m3", buffs=[["pinwheel", 0.0, 0], ["shield", 0.0, 0]])]
        game.self_keys, game.heal_keys, game.mp_regen = {"F8"}, {"F5"}, 5.0
        game.party_hits = [(100.0, 0, 50), (250.0, 1, 65), (330.0, 2, 60), (450.0, 0, 40), (470.0, 2, 55)]

        def mp_window(g):
            if 420 <= g.t < 520:
                g.mp, g.mp_regen = min(g.mp, 30), 0.0
            elif g.t >= 520 and g.mp_regen == 0.0:
                g.mp, g.mp_regen = 100, 5.0
        game.tick_fn = mp_window
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=600.0)
    res = r.general("h2")
    p = _presses(r.game)
    res["casts"] = {f"{k}>{row}": len(v) for (k, row), v in sorted(p.items())}
    check(r.game.drags == 0 and r.kinds.get("drag_chat", 0) == 0, "h2: no drag_chat")
    check({row for (k, row) in p if k == "F9"} == {1, 2, 3} and {row for (k, row) in p if k == "F6"} == {3}
          and {row for (k, row) in p if k == "F8"} == {0}, f"h2: every buff on its targets only ({res['casts']})")
    late = []
    for (key, row), ts in p.items():
        every = {"F9": 120, "F6": 300, "F8": 600}.get(key)
        if every is None:
            continue
        check(ts[0] <= 15, f"h2: {key} -> row {row} first at {ts[0]} s")
        for a, b in zip(ts, ts[1:]):
            if b < 420 or a >= 520:
                # rc13.11.4: a party row's clock runs from its round's start, the first press may queue behind
                # another round (shield waited ~2 s for pinwheel's 3 presses)
                late += [] if abs(b - a - every) <= 3 else [(key, row, a, b)]
    check(not late, f"h2: every buff on its clock +-3 s ({late})")
    buff_in_low = [(t, k) for t, k, _r in r.game.casts if k != "F5" and 421 <= t < 520]
    heal_in_low = [t for t, k, _r in r.game.casts if k == "F5" and 420 <= t < 520]
    check(not buff_in_low and heal_in_low, f"h2: MP low 420-520 s: no buff ({buff_in_low}), heals {heal_in_low}")
    check(any(k == "F9" and t >= 520 for t, k, _r in r.game.casts), "h2: buffs back after the MP came back")
    heals = [e for e in r.events if e["kind"] == "heal"]
    check(heals and all(e["hp_before"] < 70 for e in heals), f"h2: heals only under 70 % "
                                                             f"({[e['hp_before'] for e in heals]})")
    skips = Counter(e["reason"] for e in r.events if e["kind"] == "skill_skip")
    res.update(heals=len(heals), skips=dict(skips))
    check(skips.get("mp_low", 0) >= 1, f"h2: skill_skip mp_low logged ({dict(skips)})")
    return r, res


def sc_h3():
    """rc13.11 (0b, m7AJBUJV: 19 heals, 0 buffs): 3 members swinging 55-79 % all the time (heal under 80 %), 4 buffs
    every 120 s - each buff goes out <= 20 s after it is due, heals go on."""
    def setup(acc, game, run):
        _support_party(game, 3, (60, 70, 79), dmg=3.0, floor=55.0)
        acc.support.spells = [_spell("heal", "F5", "both", 0, hp=80), _spell("pinwheel", "F9", "party", 120),
                              _spell("winged_sword", "F10", "party", 120), _spell("haste", "F7", "party", 120),
                              _spell("ray_sword", "F8", "self", 120)]
        acc.support.members = []
        game.self_keys, game.heal_keys, game.mp_regen = {"F8"}, {"F5"}, 5.0  # 5 x mana.SETTLE_SEC < SPELL_MP: a press shows
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=300.0)
    res = r.general("h3")
    p = _presses(r.game)
    worst, first, n = 0.0, 0.0, 0
    for (key, row), ts in p.items():
        if key == "F5":
            continue
        first, n, due = max(first, ts[0]), n + 1, ts[0] + 120  # t=0: all 10 presses due at once (start burst)
        for t in ts[1:]:
            worst, n, due = max(worst, t - due), n + 1, t + 120
        if r.game.t - due > 10:  # due before the end and never pressed
            worst = max(worst, r.game.t - due)
    heals = sum(len(ts) for (k, _r), ts in p.items() if k == "F5")
    res.update(buff_casts=n, worst_delay_s=round(worst, 1), start_burst_s=round(first, 1), heals=heals)
    check(n >= 3 * 3 * 3 + 3, f"h3: 3 party buffs x 3 members + ray_sword, every 120 s ({n} casts)")
    # rc13.11.19: 10 buffs due at once, a heal between every two of them (was 10 s: buffs back to back)
    # rc13.11.32: 25 s (was 20). One buff between two heals while somebody needs one = ~3.6 s a buff here; the old 16.8 s
    # and 22.8 s differ by nothing but a 10 ms shift at the first heal (every fake clock read costs 0.2 ms), same rules
    check(worst <= 25.0, f"h3: every buff pressed <= 25 s after it was due (worst {worst:.1f} s)")
    check(first <= 15.0, f"h3: the start burst (10 presses due at t=0) done by {first:.1f} s")
    check(heals >= 30, f"h3: heals go on ({heals})")
    return r, res


def sc_n():
    """rc13.11.13 (new_4_ps: F5 heal + F9 party buff 1300 s): 3 members losing HP all the time for 200 s - F5 again each
    time one is under 70 %, F9 once for each, heal_idle_s under 5 %."""
    def setup(acc, game, run):
        _support_party(game, 3, (100, 95, 90), dmg=2.0)
        acc.support.spells = [_spell("heal", "F5", "party", 0, hp=70), _spell("dex", "F9", "party", 1300, mp_stop=30)]
        acc.support.members = []
        game.heal_keys, game.mp_regen = {"F5"}, 5.0
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=200.0)
    res = r.general("n")
    p = _presses(r.game)
    heals = {row: len(ts) for (k, row), ts in p.items() if k == "F5"}
    res.update(heals=heals, f9={row: ts for (k, row), ts in p.items() if k == "F9"},
               low=round(min(m["hp"] for m in r.game.party)), heal_idle_s=r.summary.get("heal_idle_s"))
    # 2 %/s x 200 s = 400 % lost each, 30 % a heal
    check(set(heals) == {1, 2, 3} and min(heals.values()) >= 10, f"n: every member healed again and again ({heals})")
    check(all(m["hp"] > 50 for m in r.game.party), f"n: nobody under 50 % at the end ({res['low']})")
    check(sorted(res["f9"]) == [1, 2, 3] and all(len(ts) == 1 and ts[0] <= 15 for ts in res["f9"].values()),
          f"n: F9 one round at the start, then its 1300 s ({res['f9']})")
    check((r.summary.get("heal_idle_s") or 0) < 0.05 * 200 and r.summary.get("heal_casts", 0) >= 30,
          f"n: heal_idle_s {r.summary.get('heal_idle_s')} < 5 %, heal_casts {r.summary.get('heal_casts')}")
    return r, res


def sc_o():
    """rc13.11.15: two support wizards in one party of 6 that a prince leads, each with its own "buff only" list; the panel
    rows move at 50 / 130 / 200 s, the leader stands 14 steps off. Every member gets each buff once per 60 s, none is
    missed, nobody is buffed by the other wizard, both wizards walk to the prince."""
    from lineage_auto.config.models import SupportMember
    log, runs = {"A": [], "B": []}, []
    for wiz, mine in (("A", (0, 1, 2)), ("B", (3, 4))):
        def setup(acc, game, run):
            sigs = _support_party(game, 5, (100,) * 5)
            run.sigs = sigs
            acc.scan.home_mode = "leader"
            acc.support.spells = [_spell("heal", "F5", "party", 0, hp=70), _spell("shield", "F9", "party", 60),
                                  _spell("haste", "F10", "party", 60)]
            acc.support.members = [SupportMember(sig=s, name=f"m{i}", no_shared=i not in mine) for i, s in enumerate(sigs)]
            game.heal_keys, game.mp_regen = {"F5"}, 8.0
            game.party_hits = [(90.0, 2 if wiz == "A" else 0, 40)]  # somebody on the OTHER wizard's list: still healed
            real, moves = game._cast, [50.0, 130.0, 200.0]

            def cast(key, row):
                if row:
                    log[wiz].append((game.t, key, game.party[row - 1]["sig"]))
                real(key, row)

            def reorder(g):
                if moves and g.t >= moves[0]:
                    moves.pop(0)
                    g.party[:] = g.party[2:] + g.party[:2]
            game._cast, game.tick_fn = cast, reorder
        r = Run("wizard", "", move_range=0, leader_steps=14.0, setup=setup, seconds=250.0)
        res = r.general("o" + wiz)
        runs.append(r)
        check(r.kinds.get("leader_return", 0) >= 1 and r.game.drags == 0, f"o {wiz}: walked after the prince, no drag")
        sigs = r.sigs
        check(any(k == "F5" and sigs.index(s) not in mine for _t, k, s in log[wiz]), f"o {wiz}: heals reach everybody")
    sigs, bad = runs[0].sigs, []
    for key in ("F9", "F10"):
        for i, sig in enumerate(sigs):
            ts = sorted(t for w in log for t, k, s in log[w] if k == key and s == sig)
            if len(ts) not in (4, 5) or ts[0] > 25 or any(not 50 <= b - a <= 80 for a, b in zip(ts, ts[1:])):
                bad.append((key, i, [round(t) for t in ts]))
    check(not bad, f"o: every member, every buff, once per 60 s, whatever the rows do ({bad})")
    res["casts"] = {w: len(v) for w, v in log.items()}
    runs[0].cleanup()
    return runs[1], res


def sc_p():
    """rc13.11.17: a wizard, 6 members, 3 ticked "buff only": F12 due -> exactly those 3, the other 3 say why.
    rc13.11.32: the same config as the other 3 ticked "no shared party skills" (SupportMember.no_shared)."""
    from lineage_auto.config.models import SupportMember

    def setup(acc, game, run):
        sigs = _support_party(game, 6, (100,) * 6)
        acc.support.spells = [_spell("shield", "F12", "party", 1199, mp_stop=30)]
        acc.support.members = [SupportMember(sig=s, no_shared=i not in (0, 2, 5)) for i, s in enumerate(sigs)]
    r = Run("wizard", "", move_range=0, leader_steps=None, setup=setup, seconds=60.0)
    res = r.general("p")
    rows = sorted(row for (key, row) in _presses(r.game) if key == "F12")
    skips = sorted(e["member"] for e in r.events if e["kind"] == "skill_skip" and e["reason"] == "no_shared")
    check(rows == [1, 3, 6], f"p: F12 on the 3 ticked members ({rows})")
    check(skips == ["row3", "row5", "row6"], f"p: no_shared (rc13.11.32, was not_in_only_list) for the other 3 ({skips})")
    return r, res


def sc_q():
    """rc13.11.19 (mLQC72HT/20261208_214335): heal < 80 %, danger 80 %, N = 5; 6 members, 4 ticked, 2 of them always at
    60-79 %: all 4 get F12 in one round between the heals, never two buffs in a row; N = 0 = not one buff."""
    from lineage_auto.config.models import SupportMember

    def scenario(gap):
        def setup(acc, game, run):
            sigs = _support_party(game, 6, (70, 65, 100, 100, 100, 100))
            acc.support.spells = [_spell("heal", "F5", "both", 0, hp=80), _spell("shield", "F12", "party", 1199)]
            acc.support.members = [SupportMember(sig=s, no_shared=i not in (0, 1, 2, 4)) for i, s in enumerate(sigs)]
            acc.support.danger_pct, acc.support.buff_between_sec = 80, gap
            game.heal_keys, game.mp_regen = {"F5"}, 5.0

            def hurt(g):  # healed, but never up to 80 %
                for i, m in enumerate(g.party[:2]):
                    m["hp"] = 60 + (g.t * 4 + 9 * i) % 19
            game.tick_fn = hurt
        return Run("wizard", "", move_range=0, leader_steps=None, setup=setup, seconds=90.0)
    r = scenario(5)
    res = r.general("q")
    keys = [(round(t, 1), k, row) for t, k, row in r.game.casts if k in ("F5", "F12")]
    buffs = [c for c in keys if c[1] == "F12"]
    check(sorted(c[2] for c in buffs) == [1, 2, 3, 5], f"q: F12 once on each of the 4 ticked members ({buffs})")
    pairs = [(a, b) for a, b in zip(keys, keys[1:]) if a[1] == b[1] == "F12"]
    check(not pairs, f"q: never two buffs in a row while somebody needs a heal ({pairs})")
    took = ((r.summary or {}).get("buff_round_s") or {}).get("max")
    heals = [t for t, k, _row in keys if k == "F5"]
    press = float(np.median(np.diff(heals)))  # one press, from the game's own pace
    limit = 4 * (5 + press)
    check(took is not None and took <= limit, f"q: buff_round_s {took} <= 4 x (5 + {press:.1f}) = {limit:.1f}")
    check(max(np.diff(heals)) <= 5 and len(heals) >= 20, f"q: heals go on ({len(heals)}, longest gap "
                                                        f"{max(np.diff(heals)):.1f} s)")
    check(r.summary.get("buff_round_done_pct") == 100.0 and r.summary.get("buff_interleave_n") == 4,
          f"q: done {r.summary.get('buff_round_done_pct')} %, buff_interleave_n {r.summary.get('buff_interleave_n')}")
    r0 = scenario(0)
    r0.general("q0")
    n0 = Counter(k for _t, k, _row in r0.game.casts)
    check(n0["F12"] == 0 and n0["F5"] >= 20, f"q: N = 0: no buff while a member needs a heal ({dict(n0)})")
    s0 = r0.summary
    check(s0.get("buff_round_done_pct") == 0.0 and len(s0.get("owed_open_at_end") or []) == 4,
          f"q: N = 0: the open round shows 4 owed ({s0.get('buff_round_done_pct')}, {s0.get('owed_open_at_end')})")
    r0.cleanup()
    res.update(buff_round_s=took, buffs=buffs, heals=len(heals))
    return r, res


def sc_l():
    """rc13.11.5 (m7AJBUJV/20261206_001308: no spell went out from 230 s): a chat box opens at 40 s and swallows every
    key - input_lost, the ladder's Enter (never ESC) brings the heals / buffs back, nothing paused, the hunt goes on."""
    def setup(acc, game, run):
        _support_party(game, 3, (60, 70, 79), dmg=3.0, floor=55.0)
        acc.support.spells = [_spell("heal", "F5", "both", 0, hp=80), _spell("pinwheel", "F9", "party", 60)]
        acc.support.members = []
        game.heal_keys, game.mp_regen = {"F5"}, 5.0

        def chat_at_40(g):
            if 40.0 <= g.t and not getattr(g, "chat_done", False):
                g.chat = g.chat_done = True
        game.tick_fn = chat_at_40
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=120.0)
    res = r.general("l")
    lost = [e for e in r.events if e["kind"] == "input_lost"]
    rec = [e for e in r.events if e["kind"] == "input_recover"]
    res.update(input_lost=len(lost), recover=[(e["step"], e["seconds"]) for e in rec],
               summary_lost=(r.summary or {}).get("input_lost"))
    # rc13.11.6: steps a, b, c 5 s apart; Enter only because the chat line READ open
    check(lost and rec and rec[0]["step"] == "c" and rec[0]["seconds"] <= 20, f"l: input_lost, Enter brought it back {rec}")
    enters = [t for t, k in r.game.keys if k == "chat:enter"]
    check(len(enters) == 1, f"l: one Enter ({enters})")
    check(not r.kinds.get("spell_paused") and not r.kinds.get("target_fail"), "l: no spell_paused, no target_fail")
    check(not any("esc" in str(k).lower() for _t, k in r.game.keys) and not r.game.chat, "l: no ESC sent, chat closed")
    t_back = rec[0]["t"] + r.rec_t0
    after = [t for t, k, _row in r.game.casts if t > t_back]
    check(any(k == "F5" for t, k, _row in r.game.casts if t > t_back) and len(after) >= 5,
          f"l: heals / buffs go on after the recovery ({len(after)} casts)")
    check((r.summary or {}).get("input_lost", {}).get("recovered_by") == {"c": 1}, f"l: summary {res['summary_lost']}")
    return r, res


def sc_k():
    """rc13.11.2 (033835): bow prince standing, a lizard with NO box 50 px under us walking around us at 25 px/s
    and hitting us - the cursor ring finds it and the first drag goes out within 3 s, no 0-click ring_gone."""
    def setup(acc, game, run):
        m = game.add(0, 50, hp_sec=6.0, name="블루 테일")
        m.hidden, m.hit = True, (16, 12)  # a low lizard under our sprite: a small cursor spot

        def circle(g):
            if m.dead_t is not None:
                return
            a = math.pi / 2 + 0.5 * g.t  # 25 px/s of arc on a 50 px circle
            m.x, m.y = g.P[0] + 50 * math.cos(a), g.P[1] + 50 * math.sin(a)
            g.hp = max(30.0, g.hp - 4.0 * g._dt)
        game.tick_fn = circle
    r = Run("prince", "bow", move_range=0, setup=setup, seconds=30.0)
    res = r.general("k")
    drags = [e for e in r.events if e["kind"] == "drag_chat"]
    first = drags[0]["t"] if drags else None
    zero = [e for e in r.events if e["kind"] == "fight_end" and e.get("outcome") == "ring_gone" and not e.get("clicks")]
    res.update(first_drag=first, ring_hits=r.kinds.get("ring_hit", 0), ring_follow=r.kinds.get("ring_follow", 0),
               hurt_no_target_s=(r.summary or {}).get("hurt_no_target_s"))
    check(first is not None and first <= 3.0, f"k: first drag within 3 s ({first})")
    check(len(r.game.kills) == 1, f"k: the hidden lizard killed ({r.game.kills})")
    check(not zero, f"k: no ring_gone with 0 clicks ({len(zero)})")
    return r, res


def _plate(cls):
    return cv2.imread(os.path.join(ROOT, "lineage_auto", "data", "monsters", "names", "pirate_island", f"{cls}.png"),
                      cv2.IMREAD_GRAYSCALE)


def sc_i():
    """해적섬 (strict_names): a pet / chest / player with the attack cursor is never dragged - i1 a 슬라임 pet + a
    작은 상자 nearer than a 와일드 베놈 (that one dies), i2 a Safety zone with two unnamed boxes (players)."""
    def setup1(acc, game, run):
        acc.record.real_map = "해적섬"
        run.pets = [game.add(-110, 40, plate=_plate("slime_pet"), pet=True, hp_sec=999).id,
                    game.add(130, -30, plate=_plate("small_box"), pet=True, hp_sec=999).id]
        game.add(60, 120, plate=_plate("wild_venom"))  # iso 247 px: in the bow reach
    r = Run("elf", "bow", move_range=1, setup=setup1, hunt_map="pirate_island")
    res = r.general("i1")
    pet_drags = sum(1 for i in r.game.dragged if i in r.pets)
    rej = Counter(e.get("why") for e in r.events if e["kind"] == "name_reject")
    check(pet_drags == 0, f"i1: 0 drags on the pet / chest ({pet_drags})")
    check(rej.get("name_not_monster", 0) >= 2, f"i1: name_reject name_not_monster for both ({dict(rej)})")
    check(len(r.game.kills) >= 1, f"i1: the 와일드 베놈 is still killed ({len(r.game.kills)})")
    if os.environ.get("E2E_KEEP"):
        print(f"   record kept (i1): {r.tmp}")
    else:
        r.cleanup()

    def setup2(acc, game, run):
        acc.record.real_map = "해적섬"
        game.safety = True
        game.add(-120, 30, pet=True, hp_sec=999)
        game.add(150, -20, pet=True, hp_sec=999)
    r2 = Run("elf", "bow", move_range=1, setup=setup2, hunt_map="pirate_island", seconds=60.0)
    res2 = r2.general("i2")
    rej2 = Counter(e.get("why") for e in r2.events if e["kind"] == "name_reject")
    check(r2.game.drags == 0, f"i2: Safety zone, unnamed boxes: 0 drags ({r2.game.drags})")
    check(rej2.get("safety_zone", 0) >= 1, f"i2: name_reject safety_zone ({dict(rej2)})")

    def setup3(acc, game, run):  # rc13.10.3: outside the village a player (any name glyphs drawn blue) nearer than the monster
        acc.record.real_map = "해적섬"
        run.pets = [game.add(-90, 50, plate=_plate("mad_lizardman"), plate_bgr=(255, 0, 0), pet=True, hp_sec=999).id]
        game.add(60, 120, plate=_plate("wild_fang"))
    r3 = Run("elf", "bow", move_range=1, setup=setup3, hunt_map="pirate_island", seconds=60.0)
    res3 = r3.general("i3")
    player_drags = sum(1 for i in r3.game.dragged if i in r3.pets)
    rej3 = Counter(e.get("why") for e in r3.events if e["kind"] == "name_reject")
    check(player_drags == 0, f"i3: a blue-named player outside the village: 0 drags ({player_drags})")
    check(rej3.get("player_name", 0) >= 1, f"i3: name_reject player_name ({dict(rej3)})")
    check(len(r3.game.kills) >= 1, f"i3: the 와일드 팡 is still killed ({len(r3.game.kills)})")
    r3.cleanup()
    res.update(pet_drags=pet_drags, name_reject=dict(rej), safety_drags=r2.game.drags,
               safety_reject=dict(rej2), player_drags=player_drags, player_reject=dict(rej3),
               max_rate=max(res["max_rate"], res2["max_rate"], res3["max_rate"]))
    return r2, res


def sc_j():
    """rc13.10.4: elf measured by hand 487 px ACROSS, monsters only up / down 365-502 px (the game reaches them)."""
    def setup(acc, game, run):
        acc.scan.attack_range_dxy = [487, 0]
        game.reach_v = 1120  # the bow reaches 560 px straight up / down on screen
        for dx, dy in ((0, -365), (-180, 330), (250, -370), (-300, 340), (350, -360)):
            game.add(dx, dy)
    r = Run("elf", "bow", move_range=1, reach=487, setup=setup)
    res = r.general("j")
    drags = [e["t"] for e in r.events if e["kind"] == "drag_chat"]
    walks = r.kinds.get("range_walk", 0) + r.kinds.get("brake", 0)
    res.update(first_drag=round(drags[0], 1) if drags else None, walks=walks)
    check(drags and drags[0] <= 2.0, f"j: the first drag within 2 s ({res['first_drag']})")
    check(len(r.game.kills) >= 4, f"j: kills >= 4 ({len(r.game.kills)})")
    check(walks == 0 and not r.game.walk_clicks, f"j: no walk ({walks} range_walk / brake, "
                                                 f"{len(r.game.walk_clicks)} walk clicks)")
    idle_ok("j", r, limit=2.0)

    def setup2(acc, game, run):  # 003436: no dx / dy saved -> rc13.11.8 the sector reach takes them at once
        game.reach_v = 1120
        for dx, dy in ((-200, 297), (210, -290), (-150, 300)):
            game.add(dx, dy)
    r2 = Run("elf", "bow", move_range=1, reach=487, setup=setup2)
    res2 = r2.general("j2")
    drags = [e["t"] for e in r2.events if e["kind"] == "drag_chat"]
    probes = [e for e in r2.events if e["kind"] == "reach_probe"]
    walks2 = r2.kinds.get("range_walk", 0) + r2.kinds.get("brake", 0) + len(r2.game.walk_clicks)
    res.update(j2_first_drag=round(drags[0], 1) if drags else None, j2_probes=len(probes), j2_walks=walks2)
    check(drags and drags[0] <= 2.5, f"j2: probed within 2.5 s ({res['j2_first_drag']})")
    check(not probes or not probes[0]["walked"], f"j2: rc13.11.8 sector reach, no probe walked ({probes[:1]})")
    check(len(r2.game.kills) >= 3 and walks2 == 0, f"j2: kills >= 3 ({len(r2.game.kills)}), no walk ({walks2})")
    r2.cleanup()

    def setup3(acc, game, run):  # the vertical starts too wide (2 x 487): the game reaches only the iso circle
        acc.scan.attack_range_dxy = [487, 0]
        for dx, dy in ((0, 300), (280, 240)):  # iso 600 / 556: each drag walks us (move_range 0 = a brake)
            game.add(dx, dy)
        for dx, dy in ((-380, 20), (400, -30), (-420, 0)):  # across, in reach
            game.add(dx, dy)
    r3 = Run("elf", "bow", move_range=0, reach=487, setup=setup3)
    res3 = r3.general("j3")
    brakes = [e["t"] for e in r3.events if e["kind"] in ("brake", "range_walk")]
    kills_after = [t for t in r3.game.kill_t if brakes and t - r3.rec_t0 > brakes[min(1, len(brakes) - 1)]]
    res.update(j3_walks=[round(t, 1) for t in brakes], j3_kills=len(r3.game.kills), j3_kills_after=len(kills_after),
               j3_bans=r3.kinds.get("dir_ban", 0))
    # rc13.11.8: B2 order + aggro - the second up / down monster may come into reach by itself: one walk is enough
    check(len(brakes) >= 1, f"j3: a walk braked ({res['j3_walks']})")
    check(len(r3.game.kills) >= 3 and kills_after, f"j3: kills >= 3 ({len(r3.game.kills)}), "
                                                   f"{len(kills_after)} after the walk - the hand attack goes on")
    check(not r3.kinds.get("walk_on_attack"), "j3: no walk_on_attack")
    r3.cleanup()
    return r, res


def _at(r, kind):
    return [e for e in r.events if e["kind"] == kind]


def sc_m():
    """rc13.11.9 (155800, bow prince standing): a monster next to us beats the far lock (box: <= 0.6 s, ring only: <= 1.6
    s), the far one is taken back wounded; a key stops the game's attack -> dragged again <= 200 ms; a lock that walks
    out of the reach is dropped with no walk; a 450 px lock that never comes = far_stall at ~4 s, no 25 s cap."""
    res = {}
    # m1: far lock (300 px), at t 6 an orc walks in at 60 px with a box
    def setup1(acc, game, run):
        far = game.add(300, 0, hp_sec=5.0)  # rc13.11.30: dies before far_stall (6 s without coming = no hit)
        game.far = far

        def appear(g):
            far.x, far.y = 300.0, 0.0  # it stays where it was shot (one that comes at us is "near" anyway)
            if g.t >= 2.0 and not getattr(g, "near_added", False):
                g.near_added = g.t
                g.add(g.P[0] - 30, g.P[1] + 52, hp_sec=3.0)
        game.tick_fn = appear
    r = Run("prince", "bow", move_range=0, reach=360, setup=setup1, seconds=40.0)
    res.update(r.general("m1"))
    g = r.game
    t0 = g.near_added - r.rec_t0
    # rc13.11.30 F (user: "the one you hit must die"): no switch - the far orc dies first, then the near one
    sw = [e for e in _at(r, "near_threat_switch") if e["t"] >= t0]
    check(not sw and g.kills[:2] == [g.far.id, g.far.id + 1],
          f"m1: no near_threat switch, the far lock killed first, then the near orc ({len(sw)}, {g.kills})")
    check((r.summary or {}).get("switch_while_alive") == 0, f"m1: switch_while_alive 0 ({(r.summary or {}).get('switch_while_alive')})")
    gaps = (r.summary or {}).get("no_attack_gaps")
    res["no_attack_gaps"] = gaps
    check(isinstance(gaps, dict) and "pct_of_fight" in gaps, f"m1: summary no_attack_gaps ({gaps})")
    ph = _at(r, "engage_phase")
    bad = [e for e in ph if e.get("engage_ms") is not None and None not in (e.get("wait_ms"), e.get("settle_ms"))
           and abs(e["wait_ms"] + e["pick_ms"] + e["hover_ms"] + e["settle_ms"] + e["drag_ms"] - e["engage_ms"]) > 20]
    check(ph and not bad, f"m1: engage_phase wait + pick + hover + settle + drag = engage_ms +-20 ({bad[:2]})")
    r.cleanup()
    # m2: the same with the near orc hidden (no box: only the ring finds it)
    def setup2(acc, game, run):
        game.far = game.add(300, 0, hp_sec=14.0)

        def appear(g):
            if g.t >= 6.0 and not getattr(g, "near_added", False):
                g.near_added = g.t
                m = g.add(g.P[0] + 50, g.P[1], hp_sec=3.0)
                m.hidden = True
        game.tick_fn = appear
    r = Run("prince", "bow", move_range=0, reach=360, setup=setup2, seconds=20.0)
    t0 = r.game.near_added - r.rec_t0
    sw = [e for e in _at(r, "near_threat_switch") if e["t"] >= t0]
    check(not sw and r.game.far.id in r.game.kills,
          f"m2: ring-only near orc: no switch, the far lock killed ({len(sw)}, {r.game.kills})")
    r.cleanup()
    # m3: every hotbar key stops the attack; HP 40 % falling -> the HP potion goes out in the fight
    def setup3(acc, game, run):
        from lineage_auto.config.models import PotionSetting
        game.add(250, 0, hp_sec=20.0)
        game.key_stops = True
        acc.health.potions = [PotionSetting(enabled=True, stat="hp", key="F8", pct=30, cooldown=3.0)]

        def hurt(g):
            if 5.0 <= g.t <= 12.0:
                g.hp = max(35.0, g.hp - 8.0 * g._dt)
        game.tick_fn = hurt
    r = Run("prince", "bow", move_range=0, reach=360, setup=setup3, seconds=20.0)
    rd = _at(r, "recast_drag")
    res["recast_ms"] = [e["ms"] for e in rd]
    check(rd and max(e["ms"] for e in rd) <= 200, f"m3: a key in the fight -> dragged again <= 200 ms ({res['recast_ms']})")
    check(any(k == "F8" for _t, k in r.game.keys), "m3: HP < 50 % and falling: the HP potion (set at 30 %) went out")
    r.cleanup()
    # m4: the lock walks off out of the reach; a second orc stands in reach
    def setup4(acc, game, run):
        a = game.add(200, 0, hp_sec=30.0)
        game.add(-150, 20, hp_sec=3.0)
        game.add(-220, -40, hp_sec=3.0)

        def walk_off(g):
            if g.t >= 5.0 and a.dead_t is None and a.x < 700 and (g.target is a or a.x > 200):
                a.x += 150 * g._dt  # walks off to 700 px (past every pick / probe bound) and stays there
        game.tick_fn = walk_off
    # the game's reach (600) past the bot's keep bound (sector E 471 x 1.17 = 551): the drop must come first
    r = Run("prince", "bow", move_range=0, reach=600, setup=setup4, seconds=20.0)
    # rc13.11.30 F: out of the reach FLED_SEC (4 s, the game stopped by a click on our feet) = fled, never at once
    drop = [e for e in _at(r, "fight_end") if e["outcome"] == "fled"]
    wait = _at(r, "out_of_reach_wait")
    res["m4_ends"] = [(e["t"], e["outcome"], e["dist"]) for e in _at(r, "fight_end")][:6]
    nxt = [e for e in _at(r, "drag_chat") if drop and e["t"] > drop[0]["t"]]
    res["drop_to_next_ms"] = round(1000 * (nxt[0]["t"] - drop[0]["t"])) if drop and nxt else None
    check(drop and wait and 0 < drop[0]["t"] - wait[0]["t"] <= 4.5
          and not any(e["outcome"] in ("gone", "vanished") for e in _at(r, "fight_end")),
          f"m4: left as fled (its box gone / 4 s out of the reach, never counted dead) "
          f"{round(drop[0]['t'] - wait[0]['t'], 1) if drop and wait else None} s after it left the reach")
    res["m4_walked_px"] = round(math.hypot(*r.game.P))
    check(res["m4_walked_px"] <= 40, f"m4: the character did not walk after it ({res['m4_walked_px']} px, "
                                     f"clicks {r.game.walk_clicks[:3]})")
    check(res["drop_to_next_ms"] is not None and res["drop_to_next_ms"] <= 300,
          f"m4: the next orc dragged <= 300 ms after the drop ({res['drop_to_next_ms']})")
    r.cleanup()
    # m5: a 450 px lock that never dies or comes -> far_stall ~4 s, not the 25 s cap
    def setup5(acc, game, run):
        game.add(450, 0, hp_sec=999.0)
    r = Run("prince", "bow", move_range=0, reach=520, setup=setup5, seconds=15.0)
    st = _at(r, "far_stall")
    ends = [e for e in _at(r, "fight_end")]
    res["far_stall_s"] = st[0]["seconds"] if st else None
    check(st and 5.5 <= st[0]["seconds"] <= 7.0 and not any(e["outcome"] == "cap" for e in ends),
          f"m5: far_stall after ~6 s (rc13.11.30 F: 6 s without a hit sign), no cap ({res['far_stall_s']}, {[e['outcome'] for e in ends][:4]})")
    r.cleanup()
    return r, res


def sc_v():
    """rc13.11.29 E8: a monster in the leader's zone = no pull trip, it is fought; the zone clean pull_wait_sec -> a trip
    of the user's S steps (pull_out steps = scan.pull_steps)."""
    def extra(acc, game, run):
        lx, ly = game.leader
        game.zone_mob = game.add(lx + 40, ly + 30, hp_sec=4.0, aggro_px=0)
    r, res, seq = _pull_run("v", extra, seconds=60.0)
    m = r.game.zone_mob
    died = None if m.dead_t is None else m.dead_t - r.rec_t0
    outs = [e for e in seq if e["kind"] == "pull_out"]
    res["zone_mob_dead"] = None if died is None else round(died, 1)
    check(died is not None and outs and outs[0]["t"] > died,
          f"v: the monster in the zone dies before any trip (dead {res['zone_mob_dead']}, first out "
          f"{outs[0]['t'] if outs else None})")
    check(outs and all(e.get("steps") in (r.acc.scan.pull_steps, "screen") or isinstance(e.get("steps"), int)
                       and e["steps"] <= r.acc.scan.pull_steps for e in outs),
          f"v: trips of the user's S ({r.acc.scan.pull_steps}) ({[e.get('steps') for e in outs][:4]})")
    return r, res


def _hurt_by(mob, floor=40.0, rate=6.0):
    """A tick that drops our HP while ``mob`` is alive and within 70 px of us (it hits us)."""
    def tick(g):
        if mob["m"] is not None and mob["m"].dead_t is None and math.hypot(mob["m"].x - g.P[0], mob["m"].y - g.P[1]) <= 70:
            g.hp = max(floor, g.hp - rate * g._dt)
    return tick


def sc_w():
    """rc13.11.29 E9 (knight, pull zone on): fighting A 150 px off, B comes to 40 px and hits us -> A to death first,
    then B (switch_while_alive 0); w2: A runs out of the zone and stays -> left (rc13.11.32: fled, or leader_far
    while we chase and hit it), B killed."""
    res = {}
    def setup(acc, game, run):
        acc.scan.melee_pull = True
        game.A = game.add(150, 0, hp_sec=8.0, aggro_px=0)
        hold = {"m": None}

        def tick(g):
            if g.target is g.A and getattr(g, "b_t", None) is None and g.t >= 1.0:
                g.b_t = g.t
                hold["m"] = g.B = g.add(g.P[0] - 40, g.P[1] + 5, hp_sec=3.0, aggro_px=400)
            _hurt_by(hold)(g)
        game.tick_fn = tick
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=40.0)
    res.update(r.general("w"))
    g = r.game
    s = r.summary or {}
    res["kills"] = list(g.kills)
    check(getattr(g, "b_t", None) is not None and g.kills[:2] == [g.A.id, g.B.id],
          f"w: A killed first, then B ({g.kills})")
    check(s.get("switch_while_alive") == 0, f"w: switch_while_alive 0 ({s.get('switch_while_alive')}, {s.get('lock_left')})")
    r.cleanup()

    def setup2(acc, game, run):
        acc.scan.melee_pull = True
        game.A = game.add(150, 0, hp_sec=60.0, aggro_px=0)
        game.B = game.add(-60, 60, hp_sec=3.0, aggro_px=0)

        def tick(g):
            if g.target is g.A and getattr(g, "run_t", None) is None:
                g.run_t = g.t
            if getattr(g, "run_t", None) is not None and g.A.x < 900:
                g.A.x += 200 * g._dt  # out of the zone (400 px round the leader) and it stays there
        game.tick_fn = tick
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup2, seconds=40.0)
    ends = [(e["outcome"], e.get("seconds")) for e in _at(r, "fight_end")]
    fled = [e for e in _at(r, "lock_left") if e.get("why") == "fled"]
    res["w2_ends"] = ends[:5]
    # rc13.11.32: a lock we chase and hit is never "fled" (combat._fled_hold near / damage) - A is let go by the
    # leader's leash (leader_far) once we followed it too far, or fled once it outruns us
    # rc13.11.33 (8): a lock that runs faster than we walk is approach_stuck (no nearer in approach_stuck_sec) as well
    left = fled or [e for e in _at(r, "fight_end") if e["outcome"] in ("leader_far", "approach_stuck")]
    check(left and r.game.B.id in r.game.kills, f"w2: A left (fled / leader_far), B killed ({ends[:5]}, "
                                                f"{r.game.kills})")
    return r, res


def sc_x():
    """rc13.11.30 F (bow prince): shooting A 350 px off, B comes to 60 px and hits us -> A to death, then B; no
    switch event, switch_while_alive 0 (A out of the reach 5 s = left: m4)."""
    def setup(acc, game, run):
        game.A = game.add(350, 0, hp_sec=5.0, aggro_px=0)  # dies before far_stall (6 s with no sign of a hit)
        hold = {"m": None}

        def tick(g):
            g.A.x, g.A.y = 350.0, 0.0
            if g.target is g.A and getattr(g, "b_t", None) is None and g.t >= 1.5:
                g.b_t = g.t
                hold["m"] = g.B = g.add(g.P[0] + 60, g.P[1], hp_sec=3.0, aggro_px=0)
            _hurt_by(hold)(g)
        game.tick_fn = tick
    r = Run("prince", "bow", move_range=0, reach=420, setup=setup, seconds=40.0)
    res = r.general("x")
    g = r.game
    sw = [e for e in r.events if e["kind"].endswith("_switch")]
    check(getattr(g, "b_t", None) is not None and g.kills[:2] == [g.A.id, g.B.id] and not sw,
          f"x: A killed first, then B, no switch ({g.kills}, {[e['kind'] for e in sw]})")
    check((r.summary or {}).get("switch_while_alive") == 0, f"x: switch_while_alive 0 ({(r.summary or {}).get('lock_left')})")
    return r, res


def sc_y():
    """rc13.11.30 F2 (knight, zone 400): a monster 600 px from the leader walking at it -> met at the zone's edge
    (intercept), killed before it reaches the leader."""
    def setup(acc, game, run):
        acc.scan.melee_pull = True
        lx, ly = game.leader
        game.M = game.add(lx + 600, ly + 40, hp_sec=3.0, aggro_px=0)

        def tick(g):
            m = g.M
            if m.dead_t is None and not m.aggro:
                dx, dy = lx - m.x, ly - m.y
                d = math.hypot(dx, dy)
                if d > 30:
                    m.x, m.y = m.x + dx / d * 100 * g._dt, m.y + dy / d * 100 * g._dt
        game.tick_fn = tick
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(80), setup=setup, seconds=30.0)
    res = r.general("y")
    g = r.game
    lx, ly = g.leader
    icpt = _at(r, "intercept")
    res["dead_from_leader"] = round(math.hypot(g.M.x - lx, g.M.y - ly)) if g.M.dead_t is not None else None
    check(icpt, f"y: intercept ({len(icpt)})")
    check(res["dead_from_leader"] is not None and res["dead_from_leader"] > 60,
          f"y: killed before it reaches the leader ({res['dead_from_leader']} px from it)")
    check(((r.summary or {}).get("intercepts") or 0) >= 1, f"y: summary intercepts ({(r.summary or {}).get('intercepts')})")
    return r, res


def _stand_check(name, r, after=0.0, until=None):
    """rc13.11.23: no ground click from ``after`` (game s) on, clicks_after_arrive 0 in the summary."""
    late = [round(t, 1) for t, _d, _w in r.game.walk_clicks if t >= after and (until is None or t < until)]
    s = r.summary or {}
    check(not late, f"{name}: no ground click from {after:.0f} s ({late[:6]})")
    check(s.get("clicks_after_arrive", 0) == 0, f"{name}: clicks_after_arrive 0 ({s.get('clicks_after_arrive')}, "
                                                f"walk_reason {s.get('walk_reason')})")
    return late


def _px_steps(px):
    """Leader steps (minimap px / STEP_MM) of ``px`` client px at 1280."""
    from lineage_auto.vision import minimap
    return px / (minimap.STEP_MM * minimap.SCALE)


def sc_t1():
    """rc13.11.23: 022942 t=135-155 - the crown read jumps 13.8 / 11.8 / 6.1 / 5.3 / 12.0 / 10.4 / 6.8 / 3.5 steps E / W / S /
    SW between true reads (leader standing 2.5 steps SW, move_range 3) -> 0 ground clicks."""
    sw, e, w, s_ = (-1, 1), (1, 0), (-1, 0), (0, 1)
    true = (_px_steps(80), sw)  # rc13.11.26: on the 80 px ring (022942: 2.5 steps = 57 px, now "too close")
    seq = [true, (13.8, e), true, (11.8, e), true, true, (6.1, e), true, (5.3, w), (5.3, w), true, (12.0, s_), true,
           (10.4, s_), (10.4, s_), true, (6.8, sw), true, true, (3.5, e)]
    r = Run("elf", "bow", move_range=3, crowns=seq, seconds=60.0)
    res = r.general("t1")
    _stand_check("t1", r)
    jumps = (r.summary or {}).get("leader_jump_n", 0)
    res["leader_jump_n"] = jumps
    check(jumps > 0, f"t1: the jumps were dropped (leader_jump_n {jumps})")
    return r, res


def sc_t2():
    """rc13.11.23: the leader stands 60 px off (0 clicks), 150 px with move_range 7 (rc13.11.24: follows at once, stops
    within 80 px, then 0 clicks); then
    walks 10 steps E and stops -> we follow, stop within 80 px, 0 clicks after that."""
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(80), leader_dir=(-1, 1), seconds=60.0)
    res = r.general("t2a")
    _stand_check("t2a", r)
    r.cleanup()
    # rc13.11.26: started 30 px from the leader = too close -> steps out to the 80 px ring (+-15), then stands
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(30), leader_dir=(-1, 1), seconds=40.0)
    r.general("t2d")
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    d_end = math.hypot(r.game.leader[0] - r.game.P[0], r.game.leader[1] - r.game.P[1])
    check(r.game.walk_clicks and stops and abs(d_end - 80) <= 20,
          f"t2d: 30 px -> walked out ({len(r.game.walk_clicks)} clicks), ends {d_end:.0f} px from the leader")
    if stops:
        _stand_check("t2d", r, after=r.rec_t0 + stops[-1]["t"] + 0.05)
    res["t2d_end_px"] = round(d_end)
    r.cleanup()
    # rc13.11.24: 150 px is past 80 + 20 whatever move_range says -> follow at once, stop within 80, then stand
    r = Run("elf", "bow", move_range=7, leader_steps=_px_steps(150), leader_dir=(1, 0), seconds=60.0)
    r.general("t2b")
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    clicks = [t for t, _d, _w in r.game.walk_clicks]
    check(clicks and min(clicks) <= 1.5 and stops and abs(stops[0]["px"] - 80) <= 15,
          f"t2b: 150 px -> follows at once ({[round(t, 1) for t in clicks][:4]}), stops within 80 px "
          f"({[e['px'] for e in stops]})")
    if stops:
        _stand_check("t2b", r, after=r.rec_t0 + stops[0]["t"] + 0.05)
    r.cleanup()
    step_px = 1.0 / _px_steps(1.0)

    def walks(acc, game, run):
        def tick(g):
            if 10.0 <= g.t < 13.0:  # 10 steps E in 3 s
                g.leader = (g.leader[0] + 10 * step_px * g._dt / 3.0, g.leader[1])
        game.tick_fn = tick
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(80), leader_dir=(-1, 1), setup=walks, seconds=80.0)
    res.update(r.general("t2c"))
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    clicks = [t for t, _d, _w in r.game.walk_clicks]
    check(clicks and min(clicks) >= 10.0, f"t2c: no click before the leader walked ({[round(t, 1) for t in clicks][:6]})")
    check(stops and abs(stops[-1]["px"] - 80) <= 15, f"t2c: the follow stopped within 80 px ({[e['px'] for e in stops]})")
    arrive = r.rec_t0 + stops[-1]["t"] if stops else 0.0
    _stand_check("t2c", r, after=arrive + 0.05)
    s = r.summary or {}
    res.update(follow_clicks=len(clicks), stop_px=[e["px"] for e in stops], walk_reason=s.get("walk_reason"))
    check(set(s.get("walk_reason") or {}) <= {"follow"}, f"t2c: every ground click was the follow ({s.get('walk_reason')})")
    return r, res


from lineage_auto.config.models import ScanSettings  # noqa: E402

HYST = ScanSettings().follow_hyst_px  # rc13.11.31: no follow inside stop_px + this (the 231455 up / down clicks)


def sc_t7():
    """rc13.11.24 (user: "the leader moves, the character moves, always 80 px - straight, not after a while, not in
    circles"): the leader walks E at 60 px/s for 20 s (we walk 90) -> the first follow click within 1 s of the leader
    passing 100 px, every click straight at the crown (no +-45 deg turn on an open field), the distance never past
    160 px once following, the follow stops within 80 px after the leader stops and 0 clicks after that."""
    seen = {"d": [], "past": None}

    def walks(acc, game, run):
        def tick(g):
            if 5.0 <= g.t < 25.0:
                g.leader = (g.leader[0] + 60.0 * g._dt, g.leader[1])
            d = math.hypot(g.leader[0] - g.P[0], g.leader[1] - g.P[1])
            seen["d"].append((g.t, d))
            if seen["past"] is None and d > 80.0 + HYST:  # rc13.11.31: the dead zone stop + follow_hyst_px
                seen["past"] = g.t
        game.tick_fn = tick
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(80), leader_dir=(1, 0), setup=walks, seconds=40.0)
    res = r.general("t7")
    clicks = [t for t, _d, _w in r.game.walk_clicks]
    first = min(clicks) if clicks else None
    check(first is not None and seen["past"] is not None and first - seen["past"] <= 1.0,
          f"t7: first follow click {first} s, the leader past 80 px at {seen['past']} s")
    fc = [e for e in r.events if e["kind"] == "follow_click"]
    bent = []
    for e in fc:
        a = math.atan2(e["to"][1] - e["frm"][1], e["to"][0] - e["frm"][0])
        b = math.atan2(e["lead"][1] - e["frm"][1], e["lead"][0] - e["frm"][0])
        if abs(math.degrees((a - b + math.pi) % (2 * math.pi) - math.pi)) > 10:
            bent.append(e)
    check(fc and not bent, f"t7: {len(fc)} follow clicks, all straight at the crown ({bent[:2]})")
    walk_d = [d for t, d in seen["d"] if first is not None and first + 2.0 <= t < 25.0]
    check(walk_d and max(walk_d) <= 160.0 + HYST, f"t7: distance while the leader walks <= {160 + HYST:.0f} px "
                                                   f"(max {max(walk_d or [0]):.0f})")
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    check(stops and abs(stops[-1]["px"] - 80) <= 15, f"t7: stopped within 80 px ({[e['px'] for e in stops]})")
    if stops:
        _stand_check("t7", r, after=max(r.rec_t0 + stops[-1]["t"] + 0.05, r.rec_t0 + 26.0))
    res.update(first_click_after_s=round(first - seen["past"], 2) if first and seen["past"] else None,
               follow_clicks=len(fc), max_walk_px=round(max(walk_d or [0])),
               mean_walk_px=round(sum(walk_d) / len(walk_d)) if walk_d else None)
    return r, res


def sc_t8():
    """rc13.11.25 (user: "while fighting, follow the leader at once too"): a tough monster (hp 30 s) 150 px off, the
    leader 60 px off walks W 300 px at 60 px/s from t 8 -> the fight ends as leader_far within 1 s of the leader passing
    100 px, the first follow click within 1.5 s of it, no click toward the monster, the follow stops within 80 px."""
    seen = {"past": None}

    def setup(acc, game, run):
        game.add(game.P[0] + 150, game.P[1] + 20, hp_sec=30.0, aggro_px=0)

        def tick(g):
            if 8.0 <= g.t < 13.0:
                g.leader = (g.leader[0] - 60.0 * g._dt, g.leader[1])
            if g.t >= 8.0 and seen["past"] is None and math.hypot(g.leader[0] - g.P[0], g.leader[1] - g.P[1]) > 80:
                seen["past"] = g.t
        game.tick_fn = tick
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(80), leader_dir=(-1, 0), setup=setup, seconds=30.0)
    res = r.general("t8")
    drags = [e for e in r.events if e["kind"] == "drag_chat"]
    check(drags and r.rec_t0 + drags[0]["t"] < 8.0, f"t8: the monster was being shot before the leader left ({len(drags)})")
    lf = [e for e in r.events if e["kind"] == "fight_end" and e.get("outcome") == "leader_far"]
    past = seen["past"]
    check(lf and past is not None and r.rec_t0 + lf[0]["t"] - past <= 1.0,
          f"t8: fight ends leader_far within 1 s of the leader passing 80 px "
          f"({[round(r.rec_t0 + e['t'] - past, 2) for e in lf] if past else None})")
    clicks = [t for t, _d, _w in r.game.walk_clicks if t >= 8.0]
    check(clicks and past is not None and min(clicks) - past <= 1.5,
          f"t8: first follow click {round(min(clicks) - past, 2) if clicks and past else None} s after 80 px")
    east = [w for t, _d, w in r.game.walk_clicks if w[0] > 40]  # we start at x 0, the monster is at x 150
    check(not east, f"t8: no click toward the monster ({east[:3]})")
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    check(stops and abs(stops[-1]["px"] - 80) <= 15, f"t8: stopped within 80 px ({[e['px'] for e in stops]})")
    res.update(fight_end_after_s=round(r.rec_t0 + lf[0]["t"] - past, 2) if lf and past else None,
               first_click_after_s=round(min(clicks) - past, 2) if clicks and past else None)
    return r, res


def sc_t9():
    """rc13.11.25 (user: "does the character stand absolutely still while the leader does not move?"): the leader stands
    60 px off for 120 s; monsters in reach, past the reach (never aggro) and chasers that come to us. Bow and sword:
    0 ground clicks; the character's own path (what the game walked it, attack walks included) 0 px with a bow, a few
    px with a sword (the game steps next to the monster it hits)."""
    res = {}
    for weapon, cls in (("bow", "elf"),):  # rc13.11.35: a sword by the leader clears its zone (sc_g1..g6)
        path = {"px": 0.0, "last": None, "moves": []}

        def setup(acc, game, run):
            if weapon == "bow":
                acc.scan.attack_range_dxy = [320, 0]
            near = (200, -40) if weapon == "bow" else (45, 20)
            game.add(near[0], near[1], hp_sec=3.0, aggro_px=0)  # in reach
            game.add(-480, 120, hp_sec=3.0, aggro_px=0)  # past any reach, never comes
            game.add(0, 420, hp_sec=3.0, aggro_px=0)
            game.add(260, 200, hp_sec=3.0, aggro_px=400)  # sees us and comes
            game.add(-300, -150, hp_sec=3.0, aggro_px=400)

            def tick(g):
                p = (g.P[0], g.P[1])
                if path["last"] is not None:
                    d = math.hypot(p[0] - path["last"][0], p[1] - path["last"][1])
                    if d > 0:
                        path["px"] += d
                        path["moves"].append(round(g.t, 1))
                path["last"] = p
            game.tick_fn = tick
        r = Run(cls, weapon, move_range=3, reach=320 if weapon == "bow" else SWORD_PX, leader_steps=_px_steps(80),
                leader_dir=(-1, 1), setup=setup, seconds=120.0)
        name = f"t9_{weapon}"
        g = r.general(name)
        for k in ("kills", "max_rate", "idle", "loop_stall"):
            res[k] = max(res.get(k, 0), g.get(k, 0)) if k != "kills" else res.get(k, 0) + g.get(k, 0)
        _stand_check(name, r)
        # a sword has to touch the monster: the GAME steps us next to it when we hit one a few px out of contact
        # (49-70 px here, contact SWORD_PX 60) - no ground click, about one step per fight; a bow never moves
        limit = 5.0 if weapon == "bow" else 60.0
        check(path["px"] <= limit, f"{name}: the character's own path {path['px']:.0f} px <= {limit:.0f} (walked at "
                                   f"{sorted(set(path['moves']))[:8]})")
        res[f"{name}_path_px"] = round(path["px"])
        res[f"{name}_kills"] = len(r.game.kills)
        r.cleanup()
    return r, res


def sc_t10():
    """rc13.11.26 (user: "the wizard stands still"): a support wizard starts 30 px from the leader -> steps out to the
    80 px ring; the leader walks E 60 px/s for 10 s -> the wizard follows (first click within 2 s of 95 px), keeps
    <= 160 px while it walks, ends on the ring, then 0 clicks."""
    seen = {"d": [], "past": None}

    def setup(acc, game, run):
        def tick(g):
            if 10.0 <= g.t < 20.0:
                g.leader = (g.leader[0] + 60.0 * g._dt, g.leader[1])
            d = math.hypot(g.leader[0] - g.P[0], g.leader[1] - g.P[1])
            seen["d"].append((g.t, d))
            if g.t >= 10.0 and seen["past"] is None and d > 80.0 + HYST:
                seen["past"] = g.t
        game.tick_fn = tick
    r = Run("wizard", "", move_range=0, leader_steps=_px_steps(30), leader_dir=(1, 0), setup=setup, seconds=40.0)
    res = r.general("t10")
    d9 = [d for t, d in seen["d"] if 8.0 <= t < 10.0]
    check(d9 and all(abs(d - 80) <= 20 for d in d9), f"t10: on the ring before the leader walks ({min(d9 or [0]):.0f}"
                                                     f"..{max(d9 or [0]):.0f} px)")
    clicks = [t for t, _d, _w in r.game.walk_clicks if t >= 10.0]
    past = seen["past"]
    # a support beat (heals / buffs / the panel read) is slower than a bow's: 1.6 s measured, 2 s allowed
    check(clicks and past is not None and min(clicks) - past <= 2.0,
          f"t10: first follow click {round(min(clicks) - past, 2) if clicks and past else None} s after 95 px")
    walk_d = [d for t, d in seen["d"] if (min(clicks) if clicks else 99) + 1.0 <= t < 20.0]
    check(walk_d and max(walk_d) <= 160 + HYST, f"t10: <= {160 + HYST:.0f} px while the leader walks "
                                                 f"(max {max(walk_d or [0]):.0f})")
    stops = [e for e in r.events if e["kind"] == "follow_stop" and e.get("why") == "arrived"]
    if stops:
        _stand_check("t10", r, after=max(r.rec_t0 + stops[-1]["t"] + 0.05, 22.0))
    d_end = seen["d"][-1][1]
    check(abs(d_end - 80) <= 20, f"t10: ends {d_end:.0f} px from the leader")
    res.update(max_walk_px=round(max(walk_d or [0])), end_px=round(d_end),
               first_click_after_s=round(min(clicks) - past, 2) if clicks and past else None)
    return r, res


def sc_t11():
    """rc13.11.25 "săn theo bước" (bow and sword): the leader on the ring, nothing on screen -> a walk of 8 steps out
    (all of it), no drag on the way, back to the ring; a monster that saw us (aggro 400) is fought only once home."""
    res = {}
    for weapon, cls in (("bow", "elf"),):  # rc13.11.35: a sword with a leader runs melee_guard (no step hunt)
        def setup(acc, game, run):
            acc.scan.step_hunt, acc.scan.step_hunt_steps = True, 8
            if weapon == "bow":
                acc.scan.attack_range_dxy = [320, 0]
            game.add(-700, 0, hp_sec=3.0, aggro_px=600)  # off screen W: wakes when a walk W comes within 600 px
        r = Run(cls, weapon, move_range=3, reach=320 if weapon == "bow" else SWORD_PX, leader_steps=_px_steps(80),
                leader_dir=(1, 0), setup=setup, seconds=90.0)
        name = f"t11_{weapon}"
        g = r.general(name)
        for k in ("kills", "max_rate", "idle", "loop_stall"):
            res[k] = max(res.get(k, 0), g.get(k, 0)) if k != "kills" else res.get(k, 0) + g.get(k, 0)
        trips = [e for e in r.events if e["kind"] == "step_trip"]
        waits = [e for e in r.events if e["kind"] == "step_wait"]
        check(trips, f"{name}: a step-hunt walk ran ({len(trips)})")
        check(all(e.get("why") in ("walked", "hp", "leader") for e in trips) and trips
              and trips[0]["steps"] >= 8 * 0.85, f"{name}: walked the whole 8 steps "
                                                 f"({[(e.get('why'), e.get('steps')) for e in trips]})")
        check(trips and all(e.get("home") is not None and abs(e["home"] - 80) <= 30 for e in trips[:1]),
              f"{name}: back on the leader's ring ({[e.get('home') for e in trips]})")
        spans = [(r.rec_t0 + w["t"], r.rec_t0 + t["t"]) for w, t in zip(waits, trips)]
        drags_on_trip = [e for e in r.events if e["kind"] == "drag_chat"
                         and any(a <= r.rec_t0 + e["t"] <= b for a, b in spans)]
        check(not drags_on_trip, f"{name}: no attack during the walk ({len(drags_on_trip)})")
        s = r.summary or {}
        check("step_hunt" in (s.get("walk_reason") or {}), f"{name}: walk_reason {s.get('walk_reason')}")
        if trips:
            back_t = r.rec_t0 + trips[0]["t"]
            first_drag = min((r.rec_t0 + e["t"] for e in r.events if e["kind"] == "drag_chat"), default=None)
            check(r.game.kills and first_drag is not None and first_drag >= back_t - 0.1,
                  f"{name}: the monster that came is fought once home ({len(r.game.kills)} kills, first attack "
                  f"{first_drag and round(first_drag, 1)} s, home {round(back_t, 1)} s)")
        res[f"{name}_trips"] = [(e.get("why"), e.get("steps"), e.get("home")) for e in trips][:3]
        res[f"{name}_kills"] = len(r.game.kills)
        r.cleanup()
    return r, res


def sc_t3():
    """rc13.11.23: a fence between us and the leader: every follow click ends nearer the leader than we stood; 6 s
    without getting nearer = stand (follow_blocked), no click in its pause."""
    r = Run("elf", "bow", move_range=1, leader_steps=7.6, wall=-40, seconds=60.0)
    res = r.general("t3")
    fc = [e for e in r.events if e["kind"] == "follow_click"]
    bad = [e for e in fc if math.hypot(e["to"][0] - e["lead"][0], e["to"][1] - e["lead"][1]) >= e["px"]]
    check(fc and not bad, f"t3: {len(fc)} follow clicks, none ends farther from the leader ({bad[:2]})")
    fb = [e for e in r.events if e["kind"] == "follow_blocked"]
    check(fb, f"t3: follow_blocked ({len(fb)})")
    if fb:
        t0 = r.rec_t0 + fb[0]["t"]
        _stand_check("t3", r, after=t0 + 0.05, until=t0 + fb[0]["pause_s"])
    res["follow_clicks"], res["follow_blocked"] = len(fc), len(fb)
    return r, res


def sc_t4():
    """rc13.11.23: the crown gone for 20 s (the leader stood 60 px off) -> 0 ground clicks, no walk to the Start spot."""
    def gone(acc, game, run):
        spot = game.leader

        def tick(g):
            g.leader = None if 5.0 <= g.t < 25.0 else spot
        game.tick_fn = tick
    r = Run("elf", "bow", move_range=3, leader_steps=_px_steps(80), leader_dir=(1, -1), setup=gone, seconds=25.0)
    res = r.general("t4")
    _stand_check("t4", r)
    return r, res


def sc_t5():
    """rc13.11.23: bow standing - a monster past the reach is never walked to; rc13.11.35: sword (pull off) - a monster
    110 px off, in the leader's zone, is walked to and killed."""
    def far_mob(acc, game, run):
        acc.scan.attack_range_dxy = [320, 0]  # measured by hand: the reach is 320 px (not the sector defaults)
        game.add(450.0, 0.0, aggro_px=0)
    r = Run("elf", "bow", move_range=3, reach=320, leader_steps=_px_steps(80), leader_dir=(-1, 1), setup=far_mob,
            seconds=30.0)
    res = r.general("t5a")
    _stand_check("t5a", r)
    check(not r.game.drags, f"t5a: the monster past the reach is not dragged ({r.game.drags})")
    r.cleanup()

    def near_mob(acc, game, run):
        acc.scan.melee_pull = False
        game.add(110.0, 0.0, aggro_px=0)
    r = Run("prince", "sword", move_range=3, leader_steps=_px_steps(80), leader_dir=(-1, 1), setup=near_mob,
            seconds=30.0)
    r.general("t5b")
    moved = math.hypot(*r.game.P)
    # rc13.11.35 (user: "clear every monster round the leader"): a sword, pull on or off, kills what stands in the zone
    check(r.game.kills == [0], f"t5b: the sword walks to the monster in the leader's zone and kills it ({r.game.kills})")
    res["sword_moved_px"] = round(moved)
    return r, res


def sc_t6():
    """rc13.11.23: pull on - the trip runs and comes back to the guard spot; no other ground click."""
    r, res, seq = _pull_run("t6", seconds=90.0)
    trips = []
    for e in seq:
        if e["kind"] in ("pull_wait", "pull_screen_far"):  # rc13.11.26: a targeted trip starts without a wait
            trips.append([r.rec_t0 + e["t"], None])
        elif e["kind"] == "pull_trip" and trips:
            trips[-1][1] = r.rec_t0 + e["t"]
    # rc13.11.26: a follow click back to the ring (a fight pushed us out of it) is the rule, not a stray click
    fol = [r.rec_t0 + e["t"] for e in r.events if e["kind"] in ("follow_click", "intercept")]  # rc13.11.29 F2: meeting one
    outside = [round(t, 1) for t, _d, _w in r.game.walk_clicks
               if not any(a - 0.1 <= t <= (b if b is not None else 1e9) + 0.1 for a, b in trips)
               and not any(abs(t - f) <= 0.1 for f in fol)]
    check(trips, f"t6: a pull trip ran ({len(trips)})")
    check(not outside, f"t6: no ground click outside the trips but the follow ({outside[:6]})")
    s = r.summary or {}
    check(s.get("clicks_after_arrive", 0) == 0 and set(s.get("walk_reason") or {}) <= {"pull_trip", "follow", "brake", "intercept"},
          f"t6: walk_reason {s.get('walk_reason')}, clicks_after_arrive {s.get('clicks_after_arrive')}")
    res["walk_reason"] = s.get("walk_reason")
    return r, res


def sc_z():
    """rc13.11.31 (231455: 80 % guarding, 0 monsters lured): knight, pull on, zone 250 / gap 40 / stop 140, six party
    members standing in the zone (two at the leader's feet: their boxes read as monsters), one monster 310 px from the
    leader's feet inside its frame -> a lure trip within 3 s, no guard_on for the members."""
    hold = {}

    def setup(acc, game, run):
        acc.scan.melee_pull, acc.scan.leader_stop_px = True, 140
        acc.scan.pull_zone_px, acc.scan.pull_min_gap_px, acc.scan.pull_view_pct = 250, 40, 85
        lx, ly = game.leader
        game.players = [(lx + 30, ly - 10), (lx - 35, ly + 5), (lx + 120, ly + 60), (lx - 140, ly - 40),
                        (lx + 60, ly - 120), (lx - 90, ly + 110)]
        foot = 22 + 30  # the fake box centre -> the zone's feet (box bottom 22 px, + leader.MOB_FOOT_DY when no box)
        hold["m"] = game.add(lx + 300, ly - foot + 60, hp_sec=4.0, aggro_px=LURE_AGGRO_PX)
    r = Run("knight", "sword", move_range=0, leader_steps=_px_steps(140), leader_dir=(-1, 0), setup=setup,
            seconds=30.0)
    res = r.general("z")
    out = [e for e in r.events if e["kind"] in ("pull_out", "pull_screen_far")]
    guards = [e.get("why") for e in r.events if e["kind"] == "guard_on"]
    blocked = Counter(e.get("why") for e in r.events if e["kind"] == "pull_blocked")
    res.update(first_trip_t=out[0]["t"] if out else None, guard_on=guards, blocked=dict(blocked))
    check(out and out[0]["t"] <= 3.0, f"z: a pull trip within 3 s ({res['first_trip_t']}, blocked {dict(blocked)})")
    check(not any(g in ("zone", "leader_hit") for g in guards[:1]) or (out and out[0]["t"] <= 3.0),
          f"z: the members in the zone hold no guard ({guards})")
    check(bool(blocked), "z: pull_blocked carries the reasons before the trip")
    return r, res


def _zone_scene(name, lead_off, mob_feet, players, seconds=40.0, hp_sec=3.0, iso=None, extra=None, checks=True):
    """rc13.11.32: knight-style sword prince, pull on (zone 250 / stop 140 / rotate), the leader's feet ``lead_off`` px
    from us, standing monsters whose FEET are ``mob_feet`` px from the leader's feet (the record's green dots), party
    members ``players`` (px from the leader's feet) -> every one of them killed, nothing skipped as "half"."""
    hold = {}

    def setup(acc, game, run):
        acc.scan.melee_pull, acc.scan.leader_stop_px, acc.scan.pull_role = True, 140, "rotate"
        acc.scan.pull_zone_px, acc.scan.pull_min_gap_px, acc.scan.pull_mobs = 250, 0, 2
        lx, ly = game.leader
        game.players = [(lx + dx, ly + dy) for dx, dy in players]
        foot = 30  # leader.MOB_FOOT_DY: the fake detector gives box centres only
        hold["mobs"] = [game.add(lx + dx, ly + dy - foot, hp_sec=hp_sec, aggro_px=0) for dx, dy in mob_feet]
        if iso is not None:
            acc.scan.iso_y_factor = iso
        if extra:
            extra(acc, game, run, hold)
    d = math.hypot(*lead_off)
    r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(d), leader_dir=lead_off, setup=setup,
            seconds=seconds)
    res = r.general(name)
    mobs = hold["mobs"]
    dead = [m.id for m in mobs if m.dead_t is not None]
    halves = sum((e.get("why") or {}).get("half", 0) for e in r.events if e["kind"] == "idle_reason")
    fled = [e for e in r.events if e["kind"] == "lock_left" and e.get("why") == "fled"]
    s = r.summary or {}
    res.update(dead=f"{len(dead)}/{len(mobs)}", idle_zone=s.get("idle_with_zone_mob_s"), fled=len(fled))
    if not checks:
        return r, res
    check(len(dead) == len(mobs), f"{name}: every monster in the zone killed ({len(dead)}/{len(mobs)}, kills {r.game.kills})")
    check(halves == 0 and not fled, f"{name}: none skipped as 'half', no lock left 'fled' ({halves}, {len(fled)})")
    check(s.get("idle_with_zone_mob_s") is not None and s["idle_with_zone_mob_s"] <= 5.0,
          f"{name}: summary idle_with_zone_mob_s small ({s.get('idle_with_zone_mob_s')})")
    return r, res


def sc_aa():
    """rc13.11.32 f_00049 (005742 t 77.2): the leader's feet 162 px NE, 4 monsters in the zone (one 37 px from us, one
    at the leader's feet), 7 members round the leader -> all 4 killed."""
    return _zone_scene("aa", (158, -35), [(-165, -116), (64, -131), (-190, 45), (2, 63)],
                       [(-25, -60), (40, -40), (-80, -20), (90, 10), (-40, 50), (60, 70), (0, -110)])


def sc_ab():
    """rc13.11.32 f_00075 (005742 t 120.4): the leader's crown near the top edge of our screen, 4 monsters in the zone
    (two fighting members side by side next to the leader) -> all 4 killed (no 'crown' skip inside the zone)."""
    # the record's 4th green dot (568, 144) sat 15 px under the crown (559, 132): the leader's own sprite, rightly no
    # target (targeting._not_monster "leader") - a monster by the members in its place
    return _zone_scene("ab", (-81, -115), [(-27, 217), (123, -67), (-150, 40), (-85, -125)],
                       [(-50, -95), (65, -85), (-60, 20), (70, 10), (-30, 60), (30, 60), (175, -60)])  # side by side


def sc_ac():
    """rc13.11.32: a crowded party (6 ranged + 1 knight) round the leader 140 px west, monsters on its 4 sides inside
    the zone -> all killed, no side left out."""
    return _zone_scene("ac", (-140, 0), [(0, -180), (190, 0), (0, 170), (-200, 0)],
                       [(-50, -30), (50, -30), (-60, 40), (60, 40), (0, -60), (0, 60), (90, 0)], seconds=50.0)


def _speed(r, res):
    s = r.summary or {}
    res.update(fight_hz=s.get("fight_hz"), engage_ms=(s.get("engage_ms") or {}).get("p50"),
               kill_next=s.get("kill_next"), loop=s.get("fight_loop_ms"), loss=s.get("switch_after_loss_ms"))


def sc_ad():
    """rc13.11.33 (9) / B: 5 monsters in the leader's zone (ellipse k 2), one after the other: kill -> next p50 < 600 ms,
    p90 < 1500 ms, engage p50 <= 350 ms."""
    r, res = _zone_scene("ad", (120, 0), [(-170, 0), (150, -30), (40, -70), (-60, 60), (200, 40)], [],
                         seconds=40.0, hp_sec=2.0, iso=2.0)
    _speed(r, res)
    kn = res["kill_next"] or {}
    check(kn.get("n", 0) >= 4 and (kn.get("p50") or 1e9) < 600 and (kn.get("p90") or 1e9) < 1500,
          f"ad: kill -> next p50 < 600 / p90 < 1500 ms ({kn})")
    check((res["engage_ms"] or 1e9) <= 350, f"ad: engage_ms p50 <= 350 ({res['engage_ms']})")
    return r, res


def sc_ae():
    """rc13.11.33 C: the lock vanishes while the game walks us to it (another player's kill / it left the screen):
    the next monster in the zone is dragged within 400 ms (lock_lost_sec 0.4 is the cap)."""
    mark = {}

    def extra(acc, game, run, hold):
        def tick(g):
            a = hold["mobs"][0]
            if "t" not in mark and g.target is a and math.hypot(a.x - g.P[0], a.y - g.P[1]) > SWORD_PX + 20:
                mark["t"], mark["d0"] = g.t, g.drags
                a.x, g.target = a.x - 5000.0, None  # gone off the screen alive: no kill line, no corpse, no box
            elif "t" in mark and "t2" not in mark and g.drags > mark["d0"]:
                mark["t2"] = g.t
        game.tick_fn = tick
    r, res = _zone_scene("ae", (100, 0), [(-230, -10), (150, 20)], [], seconds=25.0, hp_sec=2.0, iso=2.0,
                         extra=extra, checks=False)
    _speed(r, res)
    ms = round(1000 * (mark["t2"] - mark["t"])) if "t2" in mark else None
    res["vanish_to_drag_ms"] = ms
    check(ms is not None and ms <= 400, f"ae: lock gone while walking to it -> next drag in {ms} ms (<= 400)")
    b = r.game.monsters[1]
    check(b.dead_t is not None, "ae: the other monster is killed")
    check(not any(e["kind"] == "fight_end" and e.get("outcome") in ("cap", "unreachable") for e in r.events),
          "ae: no cap / 6 s unreachable on the vanished lock")
    loss = res["loss"] or {}
    check(loss.get("n", 0) >= 1 and (loss.get("p50") or 1e9) <= 400, f"ae: summary switch_after_loss_ms ({loss})")
    return r, res


def sc_ag():
    """rc13.11.33 (11) / E3: two monsters past the zone that chase what comes near: one lure trip, both follow, both
    enter the zone from the trip's way and die there = pull_result success, entered_zone 2; the first drag after home
    within 600 ms."""
    global AGGRO_PX
    old = AGGRO_PX
    AGGRO_PX = LURE_AGGRO_PX

    def setup(acc, game, run):
        acc.scan.melee_pull = True
        # 220: the ellipse (k 2) - the followers are fought at our side of the leader, 150-180 iso px from its feet
        acc.scan.pull_zone_px, acc.scan.pull_back_px = 220, LURE_BACK_PX
        acc.scan.iso_y_factor = 2.0
        lx, ly = game.leader
        for _ in range(2):  # ids 0 / 1 are gone: the followers take the chase slots over / under us (Monster.chase) -
            game.add(lx - 5000, ly, hp_sec=0.1).dead_t = 0.0  # the slot 50 px toward the leader is our own body box
        game.add(lx - 330, ly - 10, hp_sec=3.0, aggro_px=LURE_AGGRO_PX)
        game.add(lx - 350, ly + 30, hp_sec=3.0, aggro_px=LURE_AGGRO_PX)
    try:
        r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(80), leader_dir=(1.0, 0.0), setup=setup,
                seconds=45.0)
    finally:
        AGGRO_PX = old
    res = r.general("ag")
    _speed(r, res)
    pr = [e for e in r.events if e["kind"] == "pull_result"]
    res["pull_result"] = pr[:2]
    check(pr and pr[0].get("success") and pr[0].get("entered_zone", 0) >= 2,
          f"ag: 2 followers = success, entered_zone 2 ({pr[:1]})")
    check(all(m.dead_t is not None for m in r.game.monsters[2:]), f"ag: both killed ({r.game.kills})")
    home = [e["t"] for e in r.events if e["kind"] == "pull_home"]
    drag = [e["t"] for e in r.events if e["kind"] == "drag_chat" and home and e["t"] >= home[0]]
    gap = round(1000 * (drag[0] - home[0])) if home and drag else None
    res["home_to_drag_ms"] = gap
    check(gap is not None and gap <= 600, f"ag: E3 first drag {gap} ms after the trip came home (<= 600)")
    pt = (r.summary or {}).get("pull_trips") or {}
    check(pt.get("success_pct") is not None, f"ag: summary pull_trips success_pct ({pt.get('success_pct')})")
    return r, res


def sc_ah():
    """rc13.11.33 A: a detection costs 70 ms (the game PC's DML) - the fight loop still beats >= 5 times a second
    (fight_hz), summary fight_loop_ms per step."""
    global DETECT_COST_SEC
    DETECT_COST_SEC = 0.07
    try:
        r, res = _zone_scene("ah", (120, 0), [(-170, 0), (150, -30), (40, -70)], [], seconds=30.0, hp_sec=4.0, iso=2.0,
                             checks=False)
    finally:
        DETECT_COST_SEC = 0.0
    _speed(r, res)
    check((res["fight_hz"] or 0) >= 5.0, f"ah: fight_hz >= 5 with a 70 ms detection ({res['fight_hz']})")
    check(bool(res["loop"]) and "track" in res["loop"], f"ah: summary fight_loop_ms ({res['loop']})")
    return r, res


def _mob_at(lead_off, cx, cy):
    """_zone_scene's mob_feet entry (feet from the leader's feet) of a monster whose CENTRE is (cx, cy) px from us."""
    return (cx - lead_off[0], cy + 30 - lead_off[1])


def sc_ai():
    """rc13.11.34 (1) (232611: 38 approach_stuck, 36 with the attack cursor, 14 at 72-98 px): the game hits from 95 px
    (centre 90 px, feet 95 px: past MELEE_DIST 70) and the distance never changes -> no approach_stuck, hit to death."""
    global SWORD_PX
    old, SWORD_PX = SWORD_PX, 95
    lead = (120, 0)
    try:
        r, res = _zone_scene("ai", lead, [_mob_at(lead, -90, 0)], [], seconds=20.0, hp_sec=4.0, checks=False)
    finally:
        SWORD_PX = old
    st = [e for e in r.events if e["kind"] == "approach_stuck"]
    m = r.game.monsters[0]
    res.update(approach_stuck=len(st), drags=r.game.drags)
    check(not st, f"ai: no approach_stuck on a lock being hit at 90 px ({st[:2]})")
    check(m.dead_t is not None and r.game.drags <= 2, f"ai: killed with {r.game.drags} drag(s)")
    s = r.summary or {}
    check(s.get("approach_stuck_while_attacking") == 0,
          f"ai: summary approach_stuck_while_attacking 0 ({s.get('approach_stuck_while_attacking')})")
    return r, res


def sc_ai2():
    """rc13.11.34 (1): a monster 200 px away behind a fence, never hit -> approach_stuck (attacked false)."""
    lead = (120, 0)

    def extra(acc, game, run, hold):
        game.wall = 60.0
    r, res = _zone_scene("ai2", lead, [_mob_at(lead, 200, 0)], [], seconds=10.0, extra=extra, checks=False)
    st = [e for e in r.events if e["kind"] == "approach_stuck"]
    res["approach_stuck"] = len(st)
    check(st and not any(e.get("attacked") for e in st), f"ai2: approach_stuck behind the fence, never 'attacked' "
                                                         f"({[(e['dist'], e.get('attacked')) for e in st[:3]]})")
    return r, res


def _speed_run(name, old):
    """sc_aj: 3 monsters, a picture costs 30 ms, the detector thread 6/s; ``old`` = the rc13.11.33 beat (a picture per
    reader, every check every beat, the track waiting for a new detection)."""
    global GRAB_COST_SEC, FAKE_DET_FPS
    from lineage_auto.features import combat
    from lineage_auto.features.targeting import DETECT_WAIT
    from lineage_auto.vision import capture
    saved = (combat.FIGHT_TRACK_WAIT_SEC, capture.BeatGrabber.begin)
    GRAB_COST_SEC, FAKE_DET_FPS = 0.03, 6
    if old:
        combat.FIGHT_TRACK_WAIT_SEC, capture.BeatGrabber.begin = DETECT_WAIT, lambda self: None

    def extra(acc, game, run, hold):
        acc.scan.fight_slow_every = 1 if old else 3
    try:
        r, res = _zone_scene(name, (120, 0), [(-170, 0), (150, -30), (40, -70)], [], seconds=30.0, hp_sec=4.0,
                             iso=2.0, extra=extra, checks=False)
    finally:
        GRAB_COST_SEC, FAKE_DET_FPS = 0.0, 0
        combat.FIGHT_TRACK_WAIT_SEC, capture.BeatGrabber.begin = saved
    _speed(r, res)
    return r, res


def sc_aj():
    """rc13.11.34 (2) (232611: fight_hz 4.1 - checks 40 / dead 34 / body 25 / rest 33 ms + track 100 ms a beat): a picture
    costs 30 ms, the detector is a 6/s thread -> fight_hz >= 6 (the rc13.11.33 beat measured on the same scene)."""
    r0, old = _speed_run("aj_old", True)
    r0.cleanup()
    r, res = _speed_run("aj", False)
    res.update(old_fight_hz=old["fight_hz"], old_loop={k: v["p50"] for k, v in (old["loop"] or {}).items()},
               loop={k: v["p50"] for k, v in (res["loop"] or {}).items()}, old_engage_ms=old["engage_ms"])
    print(f"   aj: fight_hz {old['fight_hz']} -> {res['fight_hz']}; loop p50 ms before {res['old_loop']}")
    print(f"   aj: loop p50 ms after {res['loop']}")
    check((res["fight_hz"] or 0) >= 6.0, f"aj: fight_hz >= 6 with 30 ms pictures ({old['fight_hz']} -> {res['fight_hz']})")
    check(all(m.dead_t is not None for m in r.game.monsters), f"aj: all 3 killed ({r.game.kills})")
    return r, res


def sc_ak():
    """rc13.11.34 A (232611: 16 picks past a takeable nearer box): one monster 60 px from us, a pack of 3 at ~200 px ->
    the near one is dragged first; summary picked_not_nearest_pct < 10. (60 px: off our own body, targeting.in_self)"""
    lead = (120, 0)
    feet = [_mob_at(lead, -60, 8), _mob_at(lead, 190, -60), _mob_at(lead, 215, -40), _mob_at(lead, 200, -95)]

    def extra(acc, game, run, hold):
        acc.scan.melee_approach = "walk"
    r, res = _zone_scene("ak", lead, feet, [], seconds=30.0, hp_sec=2.0, extra=extra, checks=False)
    first = r.game.dragged[0] if r.game.dragged else None
    pct = (r.summary or {}).get("picked_not_nearest_pct")
    res.update(first_dragged=first, picked_not_nearest_pct=pct)
    check(first == 0, f"ak: the monster 60 px away is dragged first (dragged {r.game.dragged[:4]})")
    check(pct is not None and pct < 10, f"ak: picked_not_nearest_pct < 10 ({pct})")
    check(all(m.dead_t is not None for m in r.game.monsters), f"ak: all 4 killed ({r.game.kills})")
    return r, res


def _walk_run(name, mode):
    lead = (-120, 0)

    def extra(acc, game, run, hold):
        acc.scan.melee_approach = mode
    return _zone_scene(name, lead, [_mob_at(lead, -220, 0), _mob_at(lead, -60, -190)], [], seconds=25.0, hp_sec=2.0,
                       extra=extra, checks=False)


def sc_al():
    """rc13.11.34 B: a monster 220 px away, melee_approach walk -> ground clicks and no drag before it is within
    melee_engage_px (70 feet to feet), then the drag; the same scene with "drag" -> approach_ms of both."""
    r0, res0 = _walk_run("al_drag", "drag")
    a0 = ((r0.summary or {}).get("approach_ms") or {})
    r0.cleanup()
    r, res = _walk_run("al", "walk")
    a1 = (r.summary or {}).get("approach_ms") or {}
    drags = [e for e in r.events if e["kind"] == "drag_chat" and e.get("why") == "first"]
    first_drag_t = (r.rec_t0 + drags[0]["t"]) if drags else None
    clicks = [t for t, _d, _w in r.game.walk_clicks if first_drag_t is None or t < first_drag_t]
    res.update(approach_walk=a1, approach_drag=a0, walk_clicks_first=len(clicks),
               walk_clicks_per_target=(r.summary or {}).get("walk_clicks_per_target"),
               first_drag_dist=drags[0]["dist"] if drags else None)
    print(f"   al: approach_ms walk {a1.get('p50')} / drag {a0.get('p50')} (p50); walk p90 {a1.get('p90')} / "
          f"drag p90 {a0.get('p90')}")
    check(len(clicks) >= 1, f"al: {len(clicks)} ground click(s) before the first drag")
    check(drags and drags[0]["dist"] <= 100, f"al: the first drag at {drags[0]['dist'] if drags else None} px (<= 100)")
    check(all(m.dead_t is not None for m in r.game.monsters), f"al: both killed ({r.game.kills})")
    check(a1.get("n", 0) >= 2 and a0.get("n", 0) >= 2, f"al: approach_ms measured both ways ({a1}, {a0})")
    return r, res


def sc_am():
    """rc13.11.34 B3: walking to A 200 px away, B shows up 55 px from us -> the walk switches to B (walk_switch), B is
    dragged first."""
    lead = (-120, 0)
    hold2 = {}

    def extra(acc, game, run, hold):
        acc.scan.melee_approach = "walk"

        def tick(g):
            if "b" not in hold2 and g.walk_clicks:
                hold2["b"] = g.add(g.P[0] + 55, g.P[1] + 12, hp_sec=2.0, aggro_px=0)
        game.tick_fn = tick
    r, res = _zone_scene("am", lead, [_mob_at(lead, -200, 0)], [], seconds=20.0, hp_sec=2.0, extra=extra, checks=False)
    b = hold2.get("b")
    sw = [e for e in r.events if e["kind"] == "walk_switch"]
    res.update(walk_switch=len(sw), dragged=r.game.dragged[:3])
    check(b is not None and sw, f"am: walk_switch to the near one ({sw[:1]})")
    check(b is not None and r.game.dragged and r.game.dragged[0] == b.id, f"am: B dragged first ({r.game.dragged[:3]})")
    return r, res


def sc_an():
    """rc13.11.34 B3: walking to A, A vanishes (another player's kill) -> the lock is let go at lock_lost_sec and the
    next action (walk click / drag) toward B comes <= 400 ms after that, no stop."""
    lead = (-120, 0)
    mark = {}

    def extra(acc, game, run, hold):
        acc.scan.melee_approach = "walk"

        def tick(g):
            a = hold["mobs"][0]
            if "t" not in mark and g.walk_clicks and a.dead_t is None:
                mark["t"], mark["n"], mark["d"] = g.t, len(g.walk_clicks), g.drags
                a.x = a.x - 5000.0
        game.tick_fn = tick
    r, res = _zone_scene("an", lead, [_mob_at(lead, -150, 0), _mob_at(lead, -40, 200)], [], seconds=20.0, hp_sec=2.0,
                         extra=extra, checks=False)
    gone = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "fight_end" and e.get("outcome") == "gone"]
    # rc13.11.45: right after a fight's end the next one is dragged at once (melee_guard NEXT_DRAG_SEC) - a drag counts
    nxt = sorted([t for t, _d, _w in r.game.walk_clicks[mark.get("n", 0):]] + list(r.game.drag_t))
    t_lost = gone[0] if gone else None
    after = [t for t in nxt if t_lost is not None and t >= t_lost]
    ms = round(1000 * (after[0] - t_lost)) if after else None
    res.update(lost_to_action_ms=ms, vanish_to_lost_ms=round(1000 * (t_lost - mark["t"])) if t_lost and "t" in mark
               else None)
    check(ms is not None and ms <= 400, f"an: lock lost -> next walk click / drag toward B in {ms} ms (<= 400)")
    check(r.game.monsters[1].dead_t is not None, "an: B killed")
    return r, res


def sc_ao():
    """rc13.11.34 (4) (231747: kill -> next 19.2 / 19.1 / 8.8 s "follow"): the leader walks W at 50 px/s, a monster stands
    in its zone ahead -> it is killed while the leader still walks (the follow stops for it); the detector is a thread."""
    global FAKE_DET_FPS
    FAKE_DET_FPS = 6

    def walks(acc, game, run):
        acc.scan.melee_pull, acc.scan.leader_stop_px, acc.scan.pull_zone_px = True, 140, 250
        acc.scan.melee_approach = "walk"
        game.add(game.leader[0] - 260, game.leader[1] - 30, hp_sec=3.0, aggro_px=0)

        def tick(g):
            if 2.0 <= g.t < 16.0:
                g.leader = (g.leader[0] - 50.0 * g._dt, g.leader[1])
        game.tick_fn = tick
    try:
        r = Run("prince", "sword", move_range=0, leader_steps=_px_steps(140), leader_dir=(-1, 0), setup=walks,
                seconds=24.0)
    finally:
        FAKE_DET_FPS = 0
    res = r.general("ao")
    m = r.game.monsters[0]
    res.update(kill_t=round(m.dead_t, 1) if m.dead_t else None)
    check(m.dead_t is not None and m.dead_t < 16.0, f"ao: the monster in the zone killed while the leader walks "
                                                    f"(t {res['kill_t']})")
    return r, res


# ------------------------------------------------------------------------------------------------ rc13.11.35 guard
G_ZONE, G_STOP, G_LURE_MAX = 250, 140, 20.0  # the user's knight (194817: zone 250 / stop 140)
CHECK_RECORD = r"C:\Tool\check_record.py"


def _g_zone(g):
    """Alive monsters whose feet (centre + 30) stand within G_ZONE of the leader's feet (world px)."""
    lx, ly = g.leader
    return [m for m in g.alive() if not m.pet and math.hypot(m.x - lx, m.y + 30 - ly) <= G_ZONE]


def _guard_run(name, scene, seconds=60.0, real=False, move_range=3, mode="walk", abandon_ok=False, det_fps=0,
               record_ok=True, idle_max=1.5, lead_px=140, spot_px=G_STOP):
    """rc13.11.35: knight-style sword prince, pull on, the leader's feet 140 px W of us, zone 250 / stop 140, walk
    approach. ``scene(acc, game, run, m)`` adds monsters / a tick hook. ``real`` = 30 ms a picture, 70 ms a detection,
    30 ms a cursor read. -> (run, res, m): m["idle_max"] = the longest time with a monster in the zone and neither a
    fight nor a walk; m["dist"] = [(t, our px from the leader's feet)]."""
    global GRAB_COST_SEC, DETECT_COST_SEC, READ_COST_SEC, FAKE_DET_FPS
    m = {"idle": 0.0, "idle_max": 0.0, "zone_n": [], "dist": []}

    def setup(acc, game, run):
        sc = acc.scan
        sc.melee_pull, sc.leader_stop_px, sc.pull_zone_px, sc.melee_approach = True, G_STOP, G_ZONE, mode
        sc.lure_max_sec, sc.pull_empty_stop, sc.pull_pause_sec, sc.lure_aggro_px = G_LURE_MAX, 2, 60.0, 80
        sc.lure_show_sec, sc.pull_clean_sec, sc.pull_min_hp = 0.8, 1.0, 50
        scene(acc, game, run, m)
        prev = game.tick_fn

        def tick(g):
            if prev:
                prev(g)
            z = _g_zone(g)
            if z and g.target is None and g.walk_to is None:
                m["idle"] += g._dt
                m["idle_max"] = max(m["idle_max"], m["idle"])
            else:
                m["idle"] = 0.0
            m["zone_n"].append((g.t, len(z)))
            m["dist"].append((g.t, math.hypot(g.P[0] - g.leader[0], g.P[1] - g.leader[1])))
        game.tick_fn = tick
    old = (GRAB_COST_SEC, DETECT_COST_SEC, READ_COST_SEC, FAKE_DET_FPS)
    if real:
        GRAB_COST_SEC, DETECT_COST_SEC, READ_COST_SEC = 0.03, 0.07, 0.03
    FAKE_DET_FPS = det_fps
    try:
        r = Run("prince", "sword", move_range=move_range, leader_steps=_px_steps(lead_px), leader_dir=(-1, 0),
                setup=setup, seconds=seconds)
    finally:
        GRAB_COST_SEC, DETECT_COST_SEC, READ_COST_SEC, FAKE_DET_FPS = old
    res = r.general(name)
    g = r.game
    acts = sorted(g.drag_t + [t for t, _d, _w in g.walk_clicks])
    zone_at = lambda t: next((n for tt, n in m["zone_n"] if tt >= t + 0.05), 0)  # noqa: E731
    kn = sorted(min((a for a in acts if a > kt), default=kt + 99) - kt for kt in g.kill_t if zone_at(kt))
    p90 = kn[int(0.9 * (len(kn) - 1))] if kn else 0.0
    trips = [e for e in r.events if e["kind"] == "pull_home"]
    dist_at = lambda t: next((d for tt, d in m["dist"] if tt >= t), None)  # noqa: E731
    # rc13.11.36: a trip cut short for a fight (end zone_fight / no_progress) is checked by the scenario, not here
    homes = [(e.get("home_err_px"), e.get("s"), round(abs(dist_at(r.rec_t0 + e["t"]) - spot_px)), e.get("end"))
             for e in trips]
    sm = r.summary or {}
    fights = sum((sm.get("fight_end_by_outcome") or {}).values())
    res.update(zone_idle_max=round(m["idle_max"], 2), kill_next_p90=round(p90, 2), trips=len(trips),
               homes=homes, states=Counter(e["to"] for e in r.events if e["kind"] == "state"),
               abandoned_alive=sm.get("abandoned_alive"), abandoned_by=sm.get("abandoned_alive_by"),
               outcomes=sm.get("fight_end_by_outcome"),
               refresh_per_fight=round(r.kinds.get("attack_refresh", 0) / fights, 2) if fights else None)
    check(m["idle_max"] <= idle_max, f"{name}: never {idle_max} s idle with a monster in the zone ({m['idle_max']:.2f} s)")
    check(p90 <= 1.5, f"{name}: kill -> next p90 <= 1.5 s ({p90:.2f} s, {[round(x, 2) for x in kn]})")
    check(all(h[0] is not None and h[0] <= 40 and h[1] <= G_LURE_MAX + 5 and h[2] <= 40 for h in homes
              if h[3] in (None, "home", "overrun")),
          f"{name}: every trip home within 40 px of the guard spot, under lure_max_sec + 5 (err, s, world err {homes})")
    # rc13.11.40 M: melee_guard is the only one that picks a target - no old path joins in
    vias = Counter(e.get("via") for e in r.events if e["kind"] == "target_pick")
    old = Counter(e["kind"] for e in r.events if e["kind"] in ("ring_probe", "plan_ready") or e["kind"].startswith("queue_")
                  or (e["kind"] == "out_of_range_skip" and "standing" in str(e.get("limit"))))
    check(set(vias) <= {"guard", "mark"} and not old, f"{name}: only melee_guard picks (via {dict(vias)}, old {dict(old)})")
    if not abandon_ok:
        check(sm.get("abandoned_alive") == 0, f"{name}: abandoned_alive 0 ({sm.get('abandoned_alive')} "
                                              f"{sm.get('abandoned_alive_by')})")
    res["check_record"] = _check_record(r, name)
    if record_ok:
        check(res["check_record"] is not False, f"{name}: check_record.py ĐẠT")
    return r, res, m


def _check_record(r, name):
    """C: the user's check_record.py on this run's record -> its verdict line."""
    import subprocess
    d = sorted(glob.glob(os.path.join(r.tmp, "*_hunt")))
    if not d or not os.path.exists(CHECK_RECORD):
        print(f"   {name}: check_record skipped ({'no script' if d else 'no record'})")
        return None
    out = subprocess.run([sys.executable, CHECK_RECORD, d[-1]], capture_output=True, text=True, encoding="utf-8",
                         env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
    tail = out[out.find("== KẾT LUẬN"):] if "== KẾT LUẬN" in out else out[-600:]
    print("   check_record " + name + ":\n      " + tail.strip().replace("\n", "\n      "))
    return "=> ĐẠT" in out


def _feet(g, dx, dy, **k):
    """A monster whose FEET are (dx, dy) px from the leader's feet."""
    return g.add(g.leader[0] + dx, g.leader[1] + dy - 30, **k)


def sc_g1():
    """rc13.11.35 B1 (real delays: 30 ms picture / 70 ms detection / 30 ms cursor): 6 passive monsters round the leader -
    200-240 px straight above and below it too - all killed before the first pull trip (a 7th waits outside)."""
    def scene(acc, game, run, m):
        for dx, dy in ((0, -230), (0, 225), (-200, 0), (150, -150), (-150, 150), (120, 180)):
            _feet(game, dx, dy, hp_sec=2.0, aggro_px=0)
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)  # outside: the lure target afterwards
    r, res, m = _guard_run("g1", scene, seconds=60.0, real=True)
    six = r.game.monsters[:6]
    first_out = min((r.rec_t0 + e["t"] for e in r.events if e["kind"] == "pull_out"), default=None)
    dead = [mo.dead_t for mo in six]
    ok = all(t is not None for t in dead) and (first_out is None or max(dead) <= first_out)
    res.update(dead=sum(t is not None for t in dead), last_kill=round(max(t or 999 for t in dead), 1),
               first_pull=first_out and round(first_out, 1))
    check(ok, f"g1: all 6 killed before the first pull ({dead}, first pull_out {first_out})")
    return r, res


def sc_g2():
    """rc13.11.35 B2: an aggressive monster outside the zone -> OUT -> STAND -> BACK, it follows, killed in the zone."""
    def scene(acc, game, run, m):
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=120)
    r, res, m = _guard_run("g2", scene, seconds=40.0)
    mo, g = r.game.monsters[0], r.game
    kinds = [e["kind"] for e in r.events if e["kind"] in ("pull_out", "lure_reach", "pull_back", "pull_home")]
    fol = [e.get("followers") for e in r.events if e["kind"] == "pull_trip"]
    where = None
    if mo.dead_t is not None:
        where = round(math.hypot(mo.x - g.leader[0], mo.y + 30 - g.leader[1]))
    res.update(seq=kinds[:4], followers=fol, died_px_from_leader=where)
    check(kinds[:4] == ["pull_out", "lure_reach", "pull_back", "pull_home"], f"g2: out -> stand -> back -> home ({kinds})")
    check(fol and fol[0] >= 1, f"g2: the monster followed ({fol})")
    check(where is not None and where <= G_ZONE + 30, f"g2: killed in the zone ({where} px from the leader's feet)")
    return r, res


def sc_g3():
    """rc13.11.35 B3: passive monsters outside -> every trip comes back to the guard spot; after pull_empty_stop (2)
    empty trips no trip for pull_pause_sec; a monster in the zone then is still killed."""
    def scene(acc, game, run, m):
        for dy in (-60, 60):
            _feet(game, 330, dy, hp_sec=2.0, aggro_px=0)

        def tick(g):
            if g.t >= 30.0 and not getattr(g, "_late", False):
                g._late = True
                _feet(g, -120, -120, hp_sec=2.0, aggro_px=0)
        game.tick_fn = tick
    r, res, m = _guard_run("g3", scene, seconds=60.0)
    outs = [round(r.rec_t0 + e["t"], 1) for e in r.events if e["kind"] == "pull_out"]
    paused = [round(r.rec_t0 + e["t"], 1) for e in r.events if e["kind"] == "pull_paused"]
    late = r.game.monsters[-1]
    res.update(pull_out=outs, paused=paused, late_dead=late.dead_t)
    check(len(outs) >= 2 and paused and not [t for t in outs if t > paused[0]],
          f"g3: 2 empty trips, then paused and no trip after ({outs}, paused {paused})")
    check(late.dead_t is not None, "g3: a zone monster during the pause is killed")
    return r, res


def sc_g4():
    """rc13.11.35 B4: a monster enters the zone while we walk OUT -> back at once, then that one is killed (the lure
    target, aggressive, is pulled by the next trip)."""
    def scene(acc, game, run, m):
        _feet(game, 380, 0, hp_sec=2.0, aggro_px=120)  # the lure target: it follows once we come near

        def tick(g):
            if g.P[0] > 40 and not getattr(g, "_late", False):  # walking out (east)
                g._late = True
                g._late_m = _feet(g, -60, -200, hp_sec=2.0, aggro_px=0)
        game.tick_fn = tick
    r, res, m = _guard_run("g4", scene, seconds=40.0)
    backs = [e.get("why") for e in r.events if e["kind"] == "pull_back"]
    late = getattr(r.game, "_late_m", None)
    res.update(back=backs, late_dead=late and late.dead_t, lured_dead=r.game.monsters[0].dead_t)
    check(backs and backs[0] == "zone_mob", f"g4: back at once for the zone monster ({backs})")
    check(late is not None and late.dead_t is not None, "g4: then it is killed")
    return r, res


def sc_g5():
    """rc13.11.35 B5: the leader walks off 80 px/s -> FOLLOW; a monster enters its zone on the way -> CLEAR, then FOLLOW
    again, the guard spot reached at the end."""
    def scene(acc, game, run, m):
        def tick(g):
            if 3.0 <= g.t < 14.0:
                g.leader = (g.leader[0] - 80.0 * g._dt, g.leader[1])
            guard = getattr(getattr(run, "s", None), "guard", None)
            if g.t >= 5.0 and guard is not None and guard.state == "follow" and not getattr(g, "_late", False):
                g._late = True
                g._late_m = _feet(g, -90, -120, hp_sec=2.0, aggro_px=0)
        game.tick_fn = tick
    r, res, m = _guard_run("g5", scene, seconds=30.0, move_range=1)
    seq = [(e["to"], e.get("why")) for e in r.events if e["kind"] == "state"]
    late = r.game._late_m
    end = m["dist"][-1][1]
    i = next((k for k, (to, _w) in enumerate(seq) if to == "follow"), None)
    j = next((k for k in range(i + 1, len(seq)) if seq[k] == ("clear", "zone_mob")), None) if i is not None else None
    again = j is not None and any(to == "follow" for to, _w in seq[j + 1:])
    res.update(states=seq[:8], late_dead=late.dead_t, end_px=round(end))
    check(i is not None and j is not None and again, f"g5: follow -> clear (zone_mob) -> follow ({seq[:8]})")
    check(late.dead_t is not None, "g5: the monster in the walking zone is killed")
    check(abs(end - G_STOP) <= 40, f"g5: back on the guard spot at the end ({end:.0f} px from the leader, stop {G_STOP})")
    return r, res


def sc_g6():
    """rc13.11.35 B6: a zone monster behind a fence -> skipped wall_ban_sec, tried again; the others killed; never
    3 s standing with a monster in the zone."""
    def scene(acc, game, run, m):
        game.wall = 10.0  # world x: we (0) never cross it; the sword reaches 60 px
        _feet(game, 240, 40, hp_sec=2.0, aggro_px=0)  # 100 px E of us, 90 px behind the fence, in the zone
        _feet(game, -150, -120, hp_sec=2.0, aggro_px=0)
        _feet(game, -120, 150, hp_sec=2.0, aggro_px=0)
    r, res, m = _guard_run("g6", scene, seconds=40.0, abandon_ok=True)  # the fenced one: rule 3, left alive
    g = r.game
    walled = g.monsters[0]
    stuck = r.kinds.get("approach_stuck", 0)
    st = [(e.get("mode"), e.get("s")) for e in r.events if e["kind"] == "approach_stuck"]
    res.update(others_dead=sum(mo.dead_t is not None for mo in g.monsters[1:]), approach_stuck=stuck, stuck_ev=st)
    check(all(mo.dead_t is not None for mo in g.monsters[1:]), "g6: the reachable ones killed")
    left = [e.get("outcome") for e in r.events if e["kind"] == "lock_left"
            and e.get("outcome") in ("approach_stuck", "no_sword_lock", "cap", "unreachable")]
    # rc13.11.45 bosung2: how every fight on the fenced one ended (outcome, s, detour tried)
    res.update(fenced_left=left, fenced_fights=[(e.get("outcome"), e.get("seconds")) for e in r.events if e["kind"] ==
                                                "fight_end" and e.get("outcome") in ("approach_stuck", "no_sword_lock",
                                                                                     "cap", "unreachable")],
               no_reach=[(e.get("s"), e.get("detoured")) for e in r.events if e["kind"] == "no_reach"])
    # rc13.11.37: the retry (melee_guard's forced drag, 90 px = in reach) ends after 3 re-drags without a swing
    # rc13.11.38: in reach it is never approach_stuck and never left without a drag (the walk 1.5 s, then the drags)
    no_drag = [x for x in _fight_ends(r) if not x[1]]
    # rc13.11.45 C / D: the fenced one is left at approach_stuck or the no-damage cap, its spot skipped 3 / 6 / 12 s
    secs = [e.get("sec") for e in r.events if e["kind"] == "bad_spot" and e.get("why") in ("cap", "approach_stuck", "unreachable")]
    res.update(bad_spot_sec=secs)
    check(not no_drag and len(left) >= 2 and "cap" not in left and all(b > a for a, b in zip(secs, secs[1:])),
          f"g6: the fenced one left by a walk, tried again after a doubling skip, never the cap ({left}, {secs})")
    check(all(m_ == "walk" and (s_ or 0) >= 1.5 for m_, s_ in st),
          f"g6: approach_stuck only on a ground walk, after 1.5 s without a move ({st})")
    check(not r.kinds.get("near_switch"), f"g6: no monster next to us = no near_switch, the .45.2 walk ({r.kinds.get('near_switch')})")
    return r, res


def _lead_d(g, mo):
    """A monster's feet (centre + 30) to the leader's feet, world px."""
    return math.hypot(mo.x - g.leader[0], mo.y + 30 - g.leader[1])


def sc_g7():
    """rc13.11.36 (215233 t 322.6: 16.3 s walking home past 1-4 zone monsters, real delays): a pull trip, 2 aggressive
    monsters follow; on the way BACK they enter the zone and stop in the way (Monster.block) -> once we stand in the zone
    the first is hit within 0.6 s, never 1.5 s in the zone with a zone monster and no fight, both die in the zone, then
    the guard spot (<= 40 px)."""
    w = {"t_in": None, "idle": 0.0, "idle_max": 0.0}

    def scene(acc, game, run, m):
        a = _feet(game, 330, -40, hp_sec=2.0, aggro_px=120)
        b = _feet(game, 330, 40, hp_sec=2.0, aggro_px=120)

        def tick(g):
            guard = getattr(getattr(run, "s", None), "guard", None)
            back = guard is not None and guard._back_t is not None
            inside = math.hypot(g.P[0] - g.leader[0], g.P[1] - g.leader[1]) <= G_ZONE
            zone = [mo for mo in (a, b) if mo.dead_t is None and _lead_d(g, mo) <= G_ZONE]
            for mo in zone:  # in the zone on the way back: they stop and stand in the way
                if back and inside and not mo.block:
                    mo.block, mo.aggro, mo.aggro_px = True, False, 0
            if zone and inside and (back or w["t_in"] is not None):
                w["t_in"] = w["t_in"] if w["t_in"] is not None else g.t
                if g.target is None:
                    w["idle"] += g._dt
                    w["idle_max"] = max(w["idle_max"], w["idle"])
                else:
                    w["idle"] = 0.0
            else:
                w["idle"] = 0.0
        game.tick_fn = tick
    r, res, m = _guard_run("g7", scene, seconds=40.0, real=True)
    g = r.game
    a, b = g.monsters[:2]
    first_hit = min((t for t in g.drag_t if w["t_in"] is not None and t >= w["t_in"]), default=None)
    ends = [e.get("end") for e in r.events if e["kind"] == "pull_home"]
    where = [round(_lead_d(g, mo)) if mo.dead_t is not None else None for mo in (a, b)]
    end_px = m["dist"][-1][1]
    res.update(t_in=w["t_in"] and round(w["t_in"], 2), first_hit_s=first_hit and round(first_hit - w["t_in"], 2),
               zone_no_fight_max=round(w["idle_max"], 2), pull_home_end=ends, died_px_from_leader=where,
               end_px=round(end_px))
    check(w["t_in"] is not None, "g7: on the way back we stood in the zone with a zone monster")
    check(first_hit is not None and first_hit - w["t_in"] <= 0.6,
          f"g7: the first hit <= 0.6 s after we stood in the zone ({res['first_hit_s']} s)")
    check(w["idle_max"] <= 1.5, f"g7: never 1.5 s in the zone with a zone monster and no fight ({w['idle_max']:.2f} s)")
    check(ends[:1] == ["zone_fight"], f"g7: pull_home end zone_fight ({ends})")
    check(all(x is not None and x <= G_ZONE + 10 for x in where), f"g7: both died in the zone ({where} px)")
    check(abs(end_px - G_STOP) <= 40, f"g7: back on the guard spot at the end ({end_px:.0f} px, stop {G_STOP})")
    return r, res


def sc_g8():
    """rc13.11.36: a passive monster 250 px off, the screen slides with us at 120 px/s, detections 3/s (real delays):
    walked to (walk and drag) and killed - the lock is never lost, abandoned_alive 0."""
    global SPEED
    out = {}
    for mode in ("walk", "drag"):
        def scene(acc, game, run, m):
            _feet(game, -60, -120, hp_sec=3.0, aggro_px=0)  # its centre (-200, -150): 250 px from us
        old = SPEED
        SPEED = 120.0
        try:
            r, res, m = _guard_run(f"g8_{mode}", scene, seconds=20.0, real=True, mode=mode, det_fps=3)
        finally:
            SPEED = old
        mo = r.game.monsters[0]
        lost = {o: n for o, n in (res["outcomes"] or {}).items() if o in ("gone", "vanished", "lost", "approach_stuck")}
        ap = [e for e in r.events if e["kind"] == "approach"]
        out[mode] = dict(dead=mo.dead_t and round(mo.dead_t, 1), lost=lost, approach_ms=[e.get("ms") for e in ap],
                         refresh_per_fight=res["refresh_per_fight"])
        check(mo.dead_t is not None and not lost, f"g8 {mode}: killed, never lost ({out[mode]})")
        r.cleanup()
    return r, dict(res, g8=out)


def sc_g9():
    """rc13.11.36 (215233: 5 fights cut by "hard cap 8s" under the attack cursor): a monster that takes 20 s to kill
    is not cut at 8 s - it dies at ~20 s, one fight."""
    def scene(acc, game, run, m):
        _feet(game, -40, -150, hp_sec=20.0, aggro_px=0)
    r, res, m = _guard_run("g9", scene, seconds=40.0, real=True)
    mo = r.game.monsters[0]
    ends = [(e.get("outcome"), e.get("seconds")) for e in r.events if e["kind"] == "fight_end"]
    res.update(dead_t=mo.dead_t and round(mo.dead_t, 1), fight_ends=ends)
    check(mo.dead_t is not None and 18.0 <= mo.dead_t <= 26.0, f"g9: killed at ~20 s ({res['dead_t']})")
    check(len(ends) == 1, f"g9: one fight to the kill ({ends})")
    # rc13.11.38: 20 s of normal attacking = no new attack order every redrag_no_hit_sec
    res.update(redrags=[e.get("why") for e in r.events if e["kind"] == "redrag"])
    check("no_hit" not in res["redrags"], f"g9: attacking normally = never dragged again for no_hit ({res['redrags']})")
    return r, res


def sc_g10():
    """rc13.11.36: fighting A (hit), B appears nearer us AND the leader -> no switch until A dies, then B."""
    def scene(acc, game, run, m):
        game._a = _feet(game, 100, -170, hp_sec=6.0, aggro_px=0)

        def tick(g):
            a = g._a
            if a.hp < 5.0 and not getattr(g, "_b", None):  # A has taken a second of hits
                g._b = _feet(g, 30, -120, hp_sec=2.0, aggro_px=0)  # 124 px from the leader (A 197), ~70 from us
                g._b_t = g.t
        game.tick_fn = tick
    r, res, m = _guard_run("g10", scene, seconds=30.0)
    g = r.game
    a, b = g._a, getattr(g, "_b", None)
    on_b = [t for t, i in zip(g.drag_t, g.dragged) if b is not None and i == b.id]
    res.update(a_dead=a.dead_t and round(a.dead_t, 1), b_first_drag=on_b and round(on_b[0], 1),
               b_dead=b and b.dead_t and round(b.dead_t, 1))
    check(b is not None and a.dead_t is not None and on_b and on_b[0] >= a.dead_t,
          f"g10: B dragged only after A died (A {res['a_dead']}, first drag on B {res['b_first_drag']})")
    check(b is not None and b.dead_t is not None, "g10: then B killed")
    return r, res


def sc_g11():
    """rc13.11.36 (user: "next the one pressing closest on the leader"): A 76 px from us / 219 px from the leader, B 182
    px from us / 40 px from the leader -> B first, then A."""
    def scene(acc, game, run, m):
        game._b = _feet(game, -40, 0, hp_sec=2.0, aggro_px=0)
        game._a = _feet(game, 215, 40, hp_sec=2.0, aggro_px=0)
    r, res, m = _guard_run("g11", scene, seconds=20.0)
    g = r.game
    order = [i for i in g.kills]
    res.update(kill_order=["B" if i == g._b.id else "A" for i in order],
               first_drag="B" if g.dragged and g.dragged[0] == g._b.id else "A")
    check(order[:2] == [g._b.id, g._a.id] and res["first_drag"] == "B", f"g11: B then A ({res['kill_order']}, "
                                                                        f"first drag {res['first_drag']})")
    return r, res


def sc_g12():
    """rc13.11.36: on the way to A (not hit yet) C shows at the leader's feet (>= 60 px nearer the leader) -> C at once
    (< 0.5 s, drag approach), then A; the same C after A was hit -> A to its death first."""
    out = {}
    for case in ("before_hit", "after_hit"):
        def scene(acc, game, run, m, case=case):
            game._a = _feet(game, 180, -140, hp_sec=3.0, aggro_px=0)  # 228 px from the leader's feet

            def tick(g):
                a = g._a
                if getattr(g, "_c", None) is None and g.target is a and (
                        (case == "before_hit" and a.hp >= 3.0 and math.hypot(a.x - g.P[0], a.y - g.P[1]) > 120)
                        or (case == "after_hit" and a.hp < 2.5)):
                    g._c, g._c_t = _feet(g, 20, 20, hp_sec=2.0, aggro_px=0), g.t
            game.tick_fn = tick
        r, res, m = _guard_run(f"g12_{case}", scene, seconds=25.0, real=True, mode="drag")
        g = r.game
        a, c = g._a, getattr(g, "_c", None)
        on_c = [t for t, i in zip(g.drag_t, g.dragged) if c is not None and i == c.id]
        gap = on_c[0] - g._c_t if on_c else None
        out[case] = dict(c_shown=c and round(g._c_t, 2), gap_s=gap and round(gap, 2), kills=[
            "C" if c is not None and i == c.id else "A" for i in g.kills], a_hp_at_c=None)
        if case == "before_hit":
            check(c is not None and gap is not None and gap < 0.5 and g.kills[:2] == [c.id, a.id],
                  f"g12 before the hit: C dragged at once (< 0.5 s), C then A ({out[case]})")
        else:
            check(c is not None and on_c and a.dead_t is not None and on_c[0] >= a.dead_t,
                  f"g12 after the hit: A killed before C is dragged ({out[case]})")
        r.cleanup()
    return r, dict(res, g12=out)


def _still_watch(game, w):
    """rc13.11.37: the longest time we neither moved nor attacked while a monster lives (w["max"])."""
    prev = game.tick_fn
    w.update(max=0.0, cur=0.0, p=None)

    def tick(g):
        if prev:
            prev(g)
        p = tuple(g.P)
        hitting = g.attacking_t is not None and g.t - g.attacking_t < 0.06
        if g.alive() and not hitting and w["p"] is not None and math.hypot(p[0] - w["p"][0], p[1] - w["p"][1]) < 0.5:
            w["cur"] += g._dt
            w["max"] = max(w["max"], w["cur"])
        else:
            w["cur"] = 0.0
        w["p"] = p
    game.tick_fn = tick


def sc_g13():
    """rc13.11.37 (rc131136_1214_2119: 17 drags that never walked us, then approach_stuck): a drag on a monster farther than
    180 px does not walk us; one stands 305 px off -> walked to by ground clicks, dragged once near, killed; no
    approach_stuck, abandoned_alive 0, never standing > 1.0 s."""
    w = {}

    def scene(acc, game, run, m):
        game.drag_walk_max = 180.0
        _feet(game, -60, -200, hp_sec=2.0, aggro_px=0)  # centre (-200, -230) from us: 305 px; feet 209 px from the leader
        _still_watch(game, w)
    r, res, m = _guard_run("g13", scene, seconds=20.0, real=True, mode="drag")
    mo = r.game.monsters[0]
    ap = [e.get("ms") for e in r.events if e["kind"] == "approach"]
    res.update(dead=mo.dead_t and round(mo.dead_t, 1), approach_ms=ap, still_max=round(w["max"], 2),
               walk_clicks=len(r.game.walk_clicks), stuck=r.kinds.get("approach_stuck", 0))
    check(mo.dead_t is not None, f"g13: walked to and killed ({res['dead']})")
    check(not res["stuck"], f"g13: no approach_stuck ({res['stuck']})")
    check(w["max"] <= 1.0, f"g13: never standing > 1.0 s ({w['max']:.2f} s)")
    return r, res


def sc_g14():
    """rc13.11.37 (t 38.73: feet 55 px, reach 110, left as approach_stuck): a monster 60 px off whose first drag starts
    nothing -> dragged again, killed, no approach_stuck."""
    def scene(acc, game, run, m):
        game.drag_ignore = 1

        def tick(g):  # shows at t 1 s: the hunt's own start-up is not this test's idle time
            if g.t >= 1.0 and not g.monsters:
                _feet(g, 80, 30, hp_sec=2.0, aggro_px=0)  # centre (-60, 0) from us
        game.tick_fn = tick
    r, res, m = _guard_run("g14", scene, seconds=15.0, real=True, mode="drag")
    mo = r.game.monsters[0]
    res.update(dead=mo.dead_t and round(mo.dead_t, 1), redrag=r.kinds.get("redrag", 0),
               stuck=r.kinds.get("approach_stuck", 0), drags=r.game.drags)
    check(mo.dead_t is not None and res["redrag"] >= 1, f"g14: dragged again and killed ({res})")
    check(not res["stuck"], f"g14: no approach_stuck ({res['stuck']})")
    return r, res


def _fight_ends(r):
    return [(e.get("outcome"), e.get("clicks"), e.get("walk_clicks")) for e in r.events if e["kind"] == "fight_end"]


def sc_g15():
    """rc13.11.38 A: one monster 330 px off and no clear ground to click (_walk_point None) -> dragged at once, the game
    walks us, killed; never standing > 1.0 s."""
    from lineage_auto.features.combat import CombatFeature
    w = {}

    def scene(acc, game, run, m):
        _feet(game, -188, 0, hp_sec=2.0, aggro_px=0)  # its centre 330 px W of us, its feet 188 px from the leader's
        _still_watch(game, w)
    old = CombatFeature._walk_point
    CombatFeature._walk_point = lambda self, char, anchor, client_w: None
    try:
        r, res, m = _guard_run("g15", scene, seconds=20.0, real=True, mode="drag")
    finally:
        CombatFeature._walk_point = old
    mo = r.game.monsters[0]
    res.update(dead=mo.dead_t and round(mo.dead_t, 1), still_max=round(w["max"], 2), ends=_fight_ends(r))
    check(mo.dead_t is not None and not r.kinds.get("approach_stuck"), f"g15: dragged at once and killed ({res['ends']})")
    check(w["max"] <= 1.0, f"g15: never standing > 1.0 s ({w['max']:.2f} s)")
    return r, res


def sc_g16():
    """rc13.11.38 B (003310: the first hover after a fight read ground in 19 of 21 picks): 2 monsters near the leader whose
    cursor shows the sword only 0.15 s after the first hover, one 330 px from us -> the 2 near ones first."""
    def scene(acc, game, run, m):
        _feet(game, -188, 0, hp_sec=1.5, aggro_px=0)
        for dx, dy in ((10, 70), (50, 120)):
            _feet(game, dx, dy, hp_sec=1.5, aggro_px=0).hover_lag = 0.15
    # rc13.11.45 C: the first cursor READ decides - a ground read (the 0.15 s lag here) is a bad spot for bad_spot_sec, the
    # far one is fought meanwhile (124648: a tree box hovered 3 x every 3.5 s; since rc13.11.40 guard_hover_settle_ms reads
    # the sword on 89 % of the real first hovers). check_record.py counts the far pick as "not the nearest the leader".
    r, res, m = _guard_run("g16", scene, seconds=25.0, real=True, mode="drag", record_ok=False)
    g = r.game
    res.update(kills=list(g.kills), dragged=list(g.dragged), hovers=[e.get("hovers") for e in r.events
                                                                    if e["kind"] == "target_pick"])
    skips = [e.get("why") for e in r.events if e["kind"] == "bad_spot"]
    check(sorted(g.kills) == [0, 1, 2] and skips[:2] == ["hover_miss", "hover_miss"],
          f"g16: the 2 lagging ones skipped once (bad spot), all 3 killed (dragged {g.dragged}, killed {g.kills}, {skips})")
    return r, res


def sc_g17():
    """rc13.11.38 C (003310 t 13.74: 26.7 s, 3 EXP ticks, 1 re-drag): A dies without a line or a corpse, B stands 40 px from
    it and is attacked only on a drag of its own; SelfActive always reads "swinging" -> B dragged <= 0.5 s after A's EXP."""
    from lineage_auto.features.self_active import SelfActive

    def scene(acc, game, run, m):
        game._a = _feet(game, 60, -20, hp_sec=2.0, aggro_px=0)  # nearest the leader: first
        game._b = _feet(game, 60, -60, hp_sec=2.0, aggro_px=0)
        game._a.silent = True

    def read(self, frame, char, now, since_drag=None):
        self.last_active = self.last_swing = now
        return 50.0
    old = SelfActive.read, SelfActive.calibrated
    SelfActive.read, SelfActive.calibrated = read, lambda self: True
    try:
        r, res, m = _guard_run("g17", scene, seconds=20.0, real=True, mode="drag")
    finally:
        SelfActive.read, SelfActive.calibrated = old
    g = r.game
    a, b = g._a, g._b
    nxt = min((t for t, i in zip(g.drag_t, g.dragged) if a.dead_t is not None and i == b.id and t >= a.dead_t), default=None)
    res.update(a_dead=a.dead_t, b_drag_s=nxt and round(nxt - a.dead_t, 2), b_dead=b.dead_t, ends=_fight_ends(r),
               redrag=[e.get("why") for e in r.events if e["kind"] == "redrag"])
    check(nxt is not None and nxt - a.dead_t <= 0.5, f"g17: B dragged <= 0.5 s after A's EXP tick ({res['b_drag_s']} s)")
    check(b.dead_t is not None, f"g17: B killed ({res['ends']}, redrag {res['redrag']})")
    return r, res


def sc_g20():
    """rc13.11.38: what 003310 really showed at t 56.9 / 58.65 - ground clicks do not move us, a drag does -> the drag
    takes over, killed, no approach_stuck, never standing > 1.4 s (pick + 0.6 s of clicks + the drag). And t 85.78: a walk over 2 s, the sword missing when
    we arrive -> not "box gone" on the first beat, the same fight kills it."""
    out = {}
    def fence(acc, game, run, m):
        game.wall = -20.0  # we (0) never cross it, the monster stands 310 px behind it
        _feet(game, -188, 0, hp_sec=2.0, aggro_px=0)
    r, res, m = _guard_run("g20_fence", fence, seconds=12.0, real=True, mode="drag", abandon_ok=True)
    ends = [(e["outcome"], e["clicks"], e["walk_clicks"], e["seconds"]) for e in r.events if e["kind"] == "fight_end"]
    check(bool(ends) and ends[0][0] == "approach_stuck" and ends[0][1] and ends[0][2] and ends[0][3] <= 5.0,
          f"g20 fence: approach_stuck only after the clicks AND a drag did not move us ({ends[:2]})")
    r.cleanup()
    for case in ("dead_clicks", "late_sword"):
        w = {}

        def scene(acc, game, run, m, case=case):
            game.walk_dead = case == "dead_clicks"

            def tick(g):
                if g.t < 1.0:  # the hunt's own start-up is not this test's standing
                    return
                mo = g.monsters[0] if g.monsters else _feet(g, -188, 0, hp_sec=2.0, aggro_px=0)
                if case == "late_sword" and not mo.blind_until and math.hypot(mo.x - g.P[0], mo.y - g.P[1]) < 180:
                    mo.blind_until = g.t + 0.6
            game.tick_fn = tick
            _still_watch(game, w)
        r, res, m = _guard_run(f"g20_{case}", scene, seconds=20.0, real=True, mode="drag")
        mo = r.game.monsters[0]
        out[case] = dict(dead=mo.dead_t and round(mo.dead_t, 1), still=round(w["max"], 2), ends=_fight_ends(r))
        check(mo.dead_t is not None and len(out[case]["ends"]) == 1 and w["max"] <= 1.4 and not
              r.kinds.get("approach_stuck"), f"g20 {case}: one fight to the kill, never standing > 1.4 s ({out[case]})")
        r.cleanup()
    return r, dict(res, g20=out)


def sc_g18():
    """rc13.11.38 D: 3 zone monsters 40 / 110 / 160 px from the leader, the 160 one next to us while our HP falls ->
    killed 40, 110, 160; the one outside is pulled only after that and pull_clean_sec of an empty zone."""
    def scene(acc, game, run, m):
        _feet(game, 40, 10, hp_sec=2.0, aggro_px=0)
        _feet(game, -60, 92, hp_sec=2.0, aggro_px=0)
        hitter = _feet(game, 120, 106, hp_sec=2.0, aggro_px=0)  # its centre 78 px from us
        # it follows to our right side (straight above us = on our own sprite, no box there)
        _feet(game, 340, 0, hp_sec=2.0, aggro_px=120).chase = (50, 0)

        def tick(g):
            if hitter.dead_t is None:
                g.hp = max(80, g.hp - 2.0 * g._dt)
        game.tick_fn = tick
    r, res, m = _guard_run("g18", scene, seconds=40.0, real=True, mode="drag")
    g = r.game
    out = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "pull_out"]
    st = next((e for e in r.events if e["kind"] == "state" and e["to"] == "pull"), {})
    last = max((mo.dead_t or 99.0) for mo in g.monsters[:3])
    res.update(kills=list(g.kills), clean_wait=out and round(out[0] - last, 2), pull_state=st)
    check(g.kills[:3] == [0, 1, 2], f"g18: killed by the distance to the leader ({g.kills})")
    check(bool(out) and out[0] >= last + 1.0 and st.get("clean_s", 0) >= 1.0 and st.get("clean_frames", 0) >= 2
          and st.get("leader_seen_s") is not None, f"g18: pulled {res['clean_wait']} s after the last kill ({st})")
    return r, res


def sc_g19():
    """rc13.11.38 D: the leader's crown covered for 2 s from the first kill -> the fight goes on by its last spot, no pull
    trip before it is seen again pull_clean_sec long."""
    w = {"hid": None}

    def scene(acc, game, run, m):
        for dx, dy in ((60, 20), (20, 110)):
            _feet(game, dx, dy, hp_sec=0.6, aggro_px=0)
        _feet(game, 340, 0, hp_sec=2.0, aggro_px=120)

        def tick(g):
            if w["hid"] is None and g.kills:
                w["hid"] = g.t
            g.hide_crown = w["hid"] is not None and g.t < w["hid"] + 2.0
        game.tick_fn = tick
    r, res, m = _guard_run("g19", scene, seconds=30.0, real=True, mode="drag")
    g = r.game
    out = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "pull_out"]
    b = g.monsters[1].dead_t
    res.update(hidden_from=w["hid"], second_dead=b, pull_out=out[:1])
    check(b is not None and b <= w["hid"] + 2.0, f"g19: the second one killed while the leader is hidden ({b}, {w['hid']})")
    check(bool(out) and out[0] >= w["hid"] + 2.0 + 1.0, f"g19: no pull before the leader is seen again ({out[:1]})")
    return r, res


def sc_g21():
    """rc13.11.38: the detector always gives 2 boxes on OUR sprite (its centre, its chest 35 px up), one monster stands 35 px
    beside us -> the monster is killed; the mouse never stops on our own boxes, nothing is ever pressed on our body."""
    global SELF_BOXES
    from lineage_auto.features.targeting import in_self
    pressed, stops = [], []

    def scene(acc, game, run, m):
        _feet(game, 175, 30, hp_sec=3.0, aggro_px=0).hit = (16, 26)  # its centre (35, 0) from us, narrow: off our middle
        own = [(round(game.char[0] + dx), round(game.char[1] + dy)) for dx, dy in SELF_BOXES]
        press, cursor = game.press_at, game.cursor

        def press_at(s):
            if game.alive():  # (the stop of the hunt clicks our feet once: no monster alive then)
                pressed.append((round(s[0]), round(s[1])))
            press(s)

        def read():
            p = (round(game.mouse[0]), round(game.mouse[1]))
            if any(math.hypot(p[0] - q[0], p[1] - q[1]) <= 5 for q in own):
                stops.append(p)
            return cursor()
        game.press_at, game.cursor = press_at, read
    SELF_BOXES = ((0, 0), (0, -35))
    try:
        r, res, m = _guard_run("g21", scene, seconds=15.0, real=True, mode="drag")
    finally:
        SELF_BOXES = ()
    mo, char = r.game.monsters[0], r.game.char
    on_us = [p for p in pressed if in_self(p, char)]
    res.update(dead=mo.dead_t and round(mo.dead_t, 1), pressed=pressed, hover_on_us=len(stops), press_on_us=on_us)
    check(mo.dead_t is not None, f"g21: the monster 35 px beside us is killed ({res['dead']})")
    check(not on_us and not stops, f"g21: our own sprite never pressed ({on_us}) nor hovered ({stops[:3]})")
    return r, res


def _slime():
    """The 슬라임 pet's name picture (blessed_orc catalog: no_attack)."""
    return cv2.imread(os.path.join(ROOT, "lineage_auto", "data", "monsters", "names", "blessed_orc", "slime_pet.png"),
                      cv2.IMREAD_GRAYSCALE)


def _at_t(game, t, fn):
    """Calls fn(game) once when the game clock passes t (the hunt's own start-up is no test time)."""
    prev = game.tick_fn

    def tick(g):
        if prev:
            prev(g)
        if g.t >= t and not getattr(fn, "_done", False):
            fn._done = True
            fn(g)
    game.tick_fn = tick


def _reads(game, mos):
    """Every cursor read with the mouse on one of ``mos`` -> list [(t, monster id)]."""
    seen, cursor = [], game.cursor

    def read():
        for mo in mos:
            sx, sy = game.screen((mo.x, mo.y))
            if abs(game.mouse[0] - sx) <= mo.hit[0] and abs(game.mouse[1] - sy) <= mo.hit[1]:
                seen.append((game.t, mo.id))
        return cursor()
    game.cursor = read
    return seen


def _hover_runs(reads, gap=0.3):
    """Cursor reads within ``gap`` s of each other = one hover."""
    out = []
    for t, _i in reads:
        if not out or t - out[-1][-1] > gap:
            out.append([t, t])
        else:
            out[-1][-1] = t
    return [a for a, _b in out]


def sc_g22():
    """rc13.11.39 E (122124 f_00294 / t 330.4: the knight clicked the ground behind the wizard, the party shut the way, the
    monster 48 px from the wizard was left): A 30 px from the leader's feet on its FAR side, B 62 px on ours, the wizard's
    body stops a ground walk -> B first (the leader ring: nearest us), then A (walked round / dragged); no abandoned_alive,
    never standing > 1.0 s."""
    w = {}

    def scene(acc, game, run, m):
        lx, ly = game.leader
        game.blockers = [(lx, ly - 20, 30)]

        def add(g):
            g._a = _feet(g, -30, 5, hp_sec=2.0, aggro_px=0)
            g._b = _feet(g, 60, 15, hp_sec=2.0, aggro_px=0)
        _at_t(game, 1.0, add)
        _still_watch(game, w)
    r, res, m = _guard_run("g22", scene, seconds=20.0, real=True, mode="drag")
    a, b = r.game._a, r.game._b
    picks = [(e.get("leader_dist"), e.get("via")) for e in r.events if e["kind"] == "target_pick"]
    res.update(a_dead=a.dead_t and round(a.dead_t, 1), b_dead=b.dead_t and round(b.dead_t, 1), picks=picks,
               still_max=round(w["max"], 2), stuck=r.kinds.get("approach_stuck", 0), ends=_fight_ends(r))
    check(b.dead_t is not None and a.dead_t is not None and b.dead_t < a.dead_t,
          f"g22: B (our side) killed first, then A ({res['b_dead']}, {res['a_dead']})")
    check(w["max"] <= 1.0, f"g22: never standing > 1.0 s ({w['max']:.2f} s)")
    return r, res


def sc_g27():
    """rc13.11.39 H (122124 t 292.6: the lure walk OUT stood 6.5 s, came home 342 px off = follow leader_far, 22.6 s lost):
    the lure target behind a body that stops a ground walk -> pull_back out_stuck <= pull_out_stuck_sec after we stop,
    home within 60 px of the guard spot, an empty trip, no follow for leader_far afterwards."""
    def scene(acc, game, run, m):
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)
        game.blockers = [(game.P[0] + 50, game.P[1], 25)]
    r, res, m = _guard_run("g27", scene, seconds=15.0)
    ev = lambda k: [e for e in r.events if e["kind"] == k]  # noqa: E731
    outs, backs, homes, trips = ev("pull_out"), ev("pull_back"), ev("pull_home"), ev("pull_trip")
    g = r.game
    # when our walk stopped on the way out (the fake game's own position), and when the bot turned back
    pos = [(t, d) for t, d in m["dist"] if outs and t >= r.rec_t0 + outs[0]["t"]]
    stop_t = next((t for (t, d), (_t2, d2) in zip(pos, pos[1:]) if abs(d2 - d) < 0.01), None)
    back_t = r.rec_t0 + backs[0]["t"] if backs else None
    leader_far = [e for e in ev("state") if e.get("to") == "follow" and e.get("why") == "leader_far"
                  and outs and e["t"] > outs[0]["t"]]
    err = homes[0].get("err_px") if homes else None
    res.update(back_why=[e.get("why") for e in backs], stop_t=stop_t and round(stop_t, 2),
               back_t=back_t and round(back_t, 2), home_err=err, ends=[e.get("end") for e in homes],
               followers=[e.get("followers") for e in trips], leader_far=len(leader_far))
    check(backs and backs[0].get("why") == "out_stuck", f"g27: pull_back out_stuck ({res['back_why']})")
    check(stop_t is not None and back_t is not None and back_t - stop_t <= 1.5 + 0.35,
          f"g27: back <= 1.5 s after the walk stopped (stopped {res['stop_t']}, back {res['back_t']})")
    check(err is not None and err <= 60 and homes[0].get("end") == "home", f"g27: home within 60 px ({err}, {res['ends']})")
    check(trips and trips[0].get("followers") == 0, f"g27: an empty trip ({res['followers']})")
    check(not leader_far, f"g27: no follow for leader_far after the trip ({len(leader_far)})")
    return r, res


def sc_g29():
    """rc13.11.40 J (220627: self_active 94.7 %, 25 s next to a monster with 1 re-order): our sprite reads "swinging" all
    the time, a monster is hit only after a NEW attack order (the first drag starts nothing) -> swing_unreliable while
    we stand at home, then the order again redrag_no_hit_sec after the first (rc13.11.42 bosung2: no x3 any more), killed."""
    def scene(acc, game, run, m):
        game.always_swing = True

        def add(g):
            g.drag_ignore = 1
            g._a = _feet(g, 100, 40, hp_sec=2.0, aggro_px=0)
        _at_t(game, 7.0, add)
    # the first order starts nothing by design: we stand until the order goes again (redrag_no_hit_sec 2 s)
    r, res, m = _guard_run("g29", scene, seconds=20.0, mode="drag", record_ok=False, idle_max=6.5)
    g = r.game
    unrel = [e for e in r.events if e["kind"] == "swing_unreliable"]
    drags = [t for t, mid in zip(g.drag_t, g.dragged) if mid == g._a.id]
    redrag = [e for e in r.events if e["kind"] == "redrag"]
    res.update(unreliable=[(round(r.rec_t0 + e["t"], 2), e.get("on"), e.get("idle_pct")) for e in unrel],
               drags=[round(t, 2) for t in drags], redrag=[e.get("why") for e in redrag],
               dead=g._a.dead_t and round(g._a.dead_t, 2),
               idle_pct=(r.summary or {}).get("self_active_idle_pct"))
    check(unrel and unrel[0].get("on") and r.rec_t0 + unrel[0]["t"] < 7.0,
          f"g29: swing_unreliable before the monster came ({res['unreliable']})")
    check(len(drags) >= 2 and 1.9 <= drags[1] - drags[0] <= 2.5,
          f"g29: the order again redrag_no_hit_sec 2 s after the first (+0.5) ({res['drags']})")
    check(g._a.dead_t is not None, f"g29: killed ({res['dead']})")
    check((res["idle_pct"] or 0) > 50, f"g29: summary self_active_idle_pct ({res['idle_pct']})")
    return r, res


def sc_g30():
    """rc13.11.40 L (222257 t 33.7-40.1: the wizard stood on the knight, its crown hidden; the old "hand_reach (standing by
    the leader)" kept 0 of 4-7 monsters at 73-102 px for 6.4 s): the leader 40 px from us, its crown hidden 6 s from the
    start, 3 monsters 80-120 px from us -> all 3 killed, never > 1.0 s standing, no pull trip before the crown shows."""
    def scene(acc, game, run, m):
        game.leader = (game.P[0] - 40, game.P[1])
        for dx, dy in ((120, 30), (40, 130), (-20, -70)):  # feet 80 / 100 / 120 px from ours
            _feet(game, dx, dy, hp_sec=0.8, aggro_px=0)

        def tick(g):
            g.hide_crown = g.t < 6.0
        game.tick_fn = tick
    r, res, m = _guard_run("g30", scene, seconds=14.0, mode="drag", idle_max=1.0)
    g = r.game
    out = [round(r.rec_t0 + e["t"], 2) for e in r.events if e["kind"] == "pull_out"]
    dead = [mo.dead_t and round(mo.dead_t, 2) for mo in g.monsters[:3]]
    res.update(dead=dead, pull_out=out[:2])
    check(all(d is not None and d < 6.0 for d in dead), f"g30: all 3 killed while the crown is hidden ({dead})")
    check(not out or out[0] >= 6.0, f"g30: no pull trip before the crown shows ({out[:2]})")
    return r, res


def sc_g31():
    """rc13.11.40 bosung2: the crown hidden with the leader 120 px off (no "beside"), the knight walks ~80 px to a monster
    and back - the zone centre (the held feet, slid with our walk in and out of the fight) stays within 20 px of the
    leader's real feet all along."""
    w = {"err": [], "moved": 0.0, "p0": None}

    def scene(acc, game, run, m):
        game.leader = (game.P[0] - 120, game.P[1])

        def tick(g):
            g.hide_crown = 2.0 <= g.t < 12.0
            guard = getattr(getattr(run, "s", None), "guard", None)
            if w["p0"] is None:
                w["p0"] = tuple(g.P)
            w["moved"] = max(w["moved"], math.hypot(g.P[0] - w["p0"][0], g.P[1] - w["p0"][1]))
            if guard is None or not (2.3 <= g.t < 12.0):
                return
            c = guard._zc(W)
            if c is not None:
                f = g.screen(g.leader)
                w["err"].append((round(g.t, 2), round(math.hypot(c[0] - f[0], c[1] - f[1]), 1), guard.zc_src))
        game.tick_fn = tick

        def add(g):
            g._a = g.add(g.P[0] - 40, g.P[1] - 110, hp_sec=1.5, aggro_px=0)  # 116 px up, in the zone: a walk of ~80 px
        _at_t(game, 3.0, add)  # after tick_fn: _at_t chains the one before it
    r, res, m = _guard_run("g31", scene, seconds=14.0, mode="drag")
    a = r.game._a
    worst = max(w["err"], key=lambda x: x[1], default=None)
    res.update(dead=a.dead_t and round(a.dead_t, 2), moved=round(w["moved"]), worst=worst, n=len(w["err"]),
               srcs=Counter(x[2] for x in w["err"]))
    check(a.dead_t is not None and a.dead_t < 12.0, f"g31: the monster killed while the crown is hidden ({res['dead']})")
    check(w["moved"] >= 75, f"g31: we walked ~80 px to it ({res['moved']} px)")
    check(w["err"] and worst[1] <= 20 and set(res["srcs"]) == {"held"},
          f"g31: the zone centre within 20 px of the real feet while hidden (worst {worst}, {res['n']} beats, {res['srcs']})")
    return r, res


def sc_g23():
    """rc13.11.39 G (122124 t 533: a 슬라임 pet alone in the zone, hovered 18 times in 0.5 s, kill_next 12.1 s): a pet
    nearest the leader beside 2 monsters -> the pet hovered once in 10 s (no_target, followed), both monsters killed,
    the second dragged <= 1.0 s after the first died."""
    w = {}

    def scene(acc, game, run, m):
        def add(g):
            # (the fake game draws every name all the time: the monsters stand clear of the pet's name)
            g._pet = _feet(g, 10, -40, plate=_slime(), pet=True, hp_sec=999)
            g._m1 = _feet(g, 20, 70, hp_sec=2.0, aggro_px=0)
            g._m2 = _feet(g, 130, 50, hp_sec=2.0, aggro_px=0)
            w["reads"] = _reads(g, [g._pet])

            def walk(g2):  # the pet strolls 40 px with its owner
                g2._pet.x += 40
            _at_t(g, g.t + 3.0, walk)
        _at_t(game, 1.0, add)
    # the pet stands in the zone all along: check_record.py counts it as a monster left (it has no names)
    r, res, m = _guard_run("g23", scene, seconds=11.0, real=True, mode="drag", record_ok=False)
    g = r.game
    hov = _hover_runs(w["reads"])
    first = [t for t in hov if t < hov[0] + 10.0] if hov else []
    m1, m2 = g._m1, g._m2
    nxt = min((t for t, i in zip(g.drag_t, g.dragged) if m1.dead_t is not None and i == m2.id and t >= m1.dead_t),
              default=None)
    gap = nxt and round(nxt - m1.dead_t, 2)
    res.update(pet_hovers=[round(t, 2) for t in hov], m1=m1.dead_t, m2=m2.dead_t, next_s=gap,
               pet_drags=sum(i == g._pet.id for i in g.dragged),
               reject=[e.get("why") for e in r.events if e["kind"] == "target_reject"])
    # rc13.11.45 C: the pet's spot is a bad spot of bad_spot_sec (3 s) doubling while it fails again (3, 6, 12 s) - the
    # rc13.11.39 pet_skip_sec 10 is gone: at most 3 hover runs in 10 s, each gap longer than the one before
    gaps = [b - a for a, b in zip(first, first[1:])]
    check(len(first) <= 3 and all(b > a for a, b in zip(gaps, gaps[1:])) and res["pet_drags"] == 0,
          f"g23: the pet skipped 3 / 6 / 12 s (<= 3 hovers in 10 s), never dragged ({res['pet_hovers']})")
    check(m1.dead_t is not None and m2.dead_t is not None, f"g23: both monsters killed ({m1.dead_t}, {m2.dead_t})")
    check(gap is not None and gap <= 1.0, f"g23: the second dragged <= 1.0 s after the first died ({gap})")
    return r, res


def _mark_run(name, mark_n=2, extra=None, seconds=20.0, record_ok=True):
    """rc13.11.39 bosung: A (nearest the leader, fought first), B, C in the zone; ``extra(game, w)`` adds a twist.
    -> (r, res, w): w["reads"] cursor reads on A / B / C / D."""
    w = {}

    def scene(acc, game, run, m):
        acc.scan.mark_n = mark_n

        def add(g):
            g._a = _feet(g, 15, 15, hp_sec=3.0, aggro_px=0)
            g._b = _feet(g, 100, 40, hp_sec=2.0, aggro_px=0)
            g._c = _feet(g, -110, 90, hp_sec=2.0, aggro_px=0)
            w["mos"] = [g._a, g._b, g._c]
            if extra:
                extra(g, w)
            w["reads"] = _reads(g, w["mos"])
        _at_t(game, 1.0, add)
    r, res, m = _guard_run(name, scene, seconds=seconds, real=True, mode="drag", record_ok=record_ok)
    g = r.game
    a = g._a
    a_drag = min((t for t, i in zip(g.drag_t, g.dragged) if i == a.id), default=None)
    nxt = min(((t, i) for t, i in zip(g.drag_t, g.dragged) if a.dead_t is not None and t >= a.dead_t and i != a.id),
              default=(None, None))
    w.update(a_fight=a.dead_t and a_drag and round(a.dead_t - a_drag, 2), next_s=nxt[0] and round(nxt[0] - a.dead_t, 2),
             next_id=nxt[1], reads_after=sum(1 for t, _i in w["reads"] if a.dead_t and a.dead_t <= t < (nxt[0] or 0)),
             walks_in_a=sum(1 for t, _d, _p in g.walk_clicks if a_drag and a.dead_t and a_drag <= t <= a.dead_t),
             drags_in_a=[i for t, i in zip(g.drag_t, g.dragged) if a_drag and a.dead_t and a_drag < t < a.dead_t],
             marked=sorted({i for t, i in w["reads"] if a_drag and a.dead_t and a_drag < t < a.dead_t and i != a.id}),
             ev={k: [{x: e.get(x) for x in ("why", "rank", "age_ms", "ms") if e.get(x) is not None}
                     for e in r.events if e["kind"] == k] for k in ("mark_take", "mark_miss", "mark_drop")})
    res.update({k: v for k, v in w.items() if k not in ("reads", "mos")})
    return r, res, w


def sc_g24():
    """rc13.11.39 bosung g24: A fought, B and C in the zone -> both hovered (marked) during A's fight with no click and no
    walk, A's fight not slower than with marks off; A dies -> B dragged <= 0.3 s later with no hover in between."""
    off, res0, w0 = _mark_run("g24_off", mark_n=0, record_ok=False)  # the "before": every next one is hovered
    off.cleanup()
    r, res, w = _mark_run("g24")
    g = r.game
    res["a_fight_off"] = w0["a_fight"]
    check(set(w["marked"]) >= {g._b.id, g._c.id}, f"g24: B and C hovered during A's fight ({w['marked']})")
    check(not w["walks_in_a"] and not w["drags_in_a"], f"g24: no click during A's fight ({w['walks_in_a']} walks, "
                                                       f"drags {w['drags_in_a']})")
    check(w["a_fight"] is not None and w0["a_fight"] is not None and w["a_fight"] <= w0["a_fight"] + 0.15,
          f"g24: A's fight with marks {w['a_fight']} s, without {w0['a_fight']} s")
    check(w["next_id"] == g._b.id and w["next_s"] is not None and w["next_s"] <= 0.3 and not w["reads_after"]
          and w["ev"]["mark_take"], f"g24: B dragged {w['next_s']} s after A died, {w['reads_after']} hovers between "
                                    f"({w['ev']['mark_take']})")
    return r, res


def sc_g25():
    """rc13.11.39 bosung g25: B (mark #1) is killed by the wizard during A's fight -> mark_drop dead; A dies -> C (#2)
    dragged at once, never a drag on B's corpse."""
    def extra(g, w):
        a, b = g._a, g._b

        def kill_b(g2):
            if b.dead_t is None:
                b.dead_t = g2.t  # the wizard's kill: no line in OUR chat
        prev = g.tick_fn

        def tick(g2):  # 1.2 s into A's fight (B and C are marked by then)
            if prev:
                prev(g2)
            if a.id in g2.dragged and b.dead_t is None and g2.t >= g2.drag_t[g2.dragged.index(a.id)] + 1.2:
                kill_b(g2)
        g.tick_fn = tick
    r, res, w = _mark_run("g25", extra=extra)
    g = r.game
    drops = [e.get("why") for e in r.events if e["kind"] == "mark_drop"]
    check("dead" in drops, f"g25: mark_drop dead ({w['ev']['mark_drop']})")
    check(g._b.id not in g.dragged, f"g25: B's corpse never dragged ({g.dragged})")
    check(w["next_id"] == g._c.id and w["next_s"] is not None and w["next_s"] <= 0.3,
          f"g25: C dragged {w['next_s']} s after A died ({w['ev']})")
    return r, res


def sc_g26():
    """rc13.11.39 bosung g26: B marked (feet 108 px from the leader's), D walks in 40 px from the leader during A's
    fight -> mark_drop order, D marked first; A dies -> D dragged."""
    def extra(g, w):
        a = g._a
        prev = g.tick_fn

        def tick(g2):
            if prev:
                prev(g2)
            if a.id in g2.dragged and not hasattr(g2, "_d") and g2.t >= g2.drag_t[g2.dragged.index(a.id)] + 1.2:
                g2._d = _feet(g2, -35, 20, hp_sec=2.0, aggro_px=0)
                w["mos"].append(g2._d)
        g.tick_fn = tick
    r, res, w = _mark_run("g26", extra=extra)
    g = r.game
    drops = [e.get("why") for e in r.events if e["kind"] == "mark_drop"]
    check("order" in drops, f"g26: mark_drop order ({w['ev']['mark_drop']})")
    check(hasattr(g, "_d") and w["next_id"] == g._d.id, f"g26: D dragged after A ({w['next_id']}, {w['ev']})")
    return r, res


# ------------------------------------------------------------------------------------------------ rc13.11.41
def _orc_plate():
    """A readable monster name (오크 전사, 4 syllables): the hover's name proof for a box on a person's body."""
    return cv2.imread(os.path.join(ROOT, "lineage_auto", "data", "monsters", "names", "blessed_orc", "orc_warrior.png"),
                      cv2.IMREAD_GRAYSCALE)


def _fight_spans(r):
    """[(start, end)] record-time of every fight: target_pick .. its fight_end."""
    out, start = [], None
    for e in r.events:
        if e["kind"] == "target_pick" and start is None:
            start = e["t"]
        elif e["kind"] == "fight_end" and start is not None:
            out.append((start, e["t"]))
            start = None
    return out


def _switches_per_fight(r):
    sw = [e["t"] for e in r.events if e["kind"] == "leader_switch"
          or (e["kind"] == "walk_switch" and e.get("why") == "leader")]
    return [sum(1 for t in sw if a <= t <= b) for a, b in _fight_spans(r)]


def sc_g32():
    """rc13.11.41 O (235529: 4 chains of 2 leader_switch in < 2 s, 2.7 s without a blow): 3 monsters come in 0.5 s apart,
    each 70 px nearer the leader than the one before and not farther from us -> at most 1 switch a fight, all 3 killed."""
    def scene(acc, game, run, m):
        for i, (t, dx, dy) in enumerate(((2.0, 60, -220), (2.5, 40, -150), (3.0, 20, -82))):
            _at_t(game, t, (lambda dx, dy: lambda g: _feet(g, dx, dy, hp_sec=2.0, aggro_px=0))(dx, dy))
    # rc13.11.45 B / C: the monster walking through the leader's body reads "person" on its hover = a bad spot, the next
    # one taken; check_record.py counts that pick as "not the nearest the leader"
    r, res, m = _guard_run("g32", scene, seconds=25.0, mode="drag", record_ok=False)
    g = r.game
    per = _switches_per_fight(r)
    dead = [mo.dead_t is not None for mo in g.monsters[:3]]
    res.update(switches_per_fight=per, dead=dead)
    check(per and max(per) <= 1, f"g32: at most 1 leader switch a fight ({per})")
    check(len(g.monsters) >= 3 and all(dead), f"g32: all 3 killed ({dead})")
    return r, res


def sc_g33():
    """rc13.11.41 Q (235529 t 177.7: a box on the wizard's body column under the crown was no monster to melee_guard):
    a monster right behind the wizard - its box 30 px under the crown, in the crown -> feet column -> hovered (the sword +
    its name), killed; the zone is never clean (no pull trip) while it lives."""
    from lineage_auto.vision.party_screen import BAR_DY

    def scene(acc, game, run, m):
        def add(g):
            g._a = _feet(g, 0, -(BAR_DY - 30) + 30, hp_sec=2.0, aggro_px=0, plate=_orc_plate())
        _at_t(game, 2.0, add)
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)  # outside: a lure target once the zone is clean
    r, res, m = _guard_run("g33", scene, seconds=20.0, mode="drag")
    a = r.game._a
    fj = sorted(glob.glob(os.path.join(r.tmp, "*_hunt", "frames.jsonl")))
    rows = [json.loads(x) for x in open(fj[-1], encoding="utf-8") if x.strip()] if fj else []
    zone = [e for e in rows if (e.get("zone") or {}).get("on_player")]
    outs = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "pull_out"]
    res.update(dead=a.dead_t and round(a.dead_t, 2), on_player_frames=len(zone), pull_out=[round(t, 2) for t in outs[:2]])
    check(a.dead_t is not None, f"g33: the monster behind the wizard killed ({res['dead']})")
    check(not any(2.0 <= t < (a.dead_t or 99) for t in outs), f"g33: no pull trip while it lives ({res['pull_out']})")
    # zone.on_player itself: tests/test_rc13_11_41.py (a frame is saved once a second, the fight's beats save none)
    return r, res


def sc_g34():
    """rc13.11.41 Q: a party member stands in the zone (its box reads ground) -> never pressed on, the zone still goes
    clean (the lure trip to the monster outside happens), the zone monster is killed."""
    w = {"on_member": 0}

    def scene(acc, game, run, m):
        lx, ly = game.leader
        game.players = [(lx + 60, ly - 70)]
        game.player_names = True  # rc13.11.42 bosung: a member whose blue name reads does not keep the zone busy
        _feet(game, -120, 90, hp_sec=2.0, aggro_px=0)
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)
        press = game.press_at

        def press_at(s_):
            ms = game.screen(game.players[0])
            if math.hypot(s_[0] - ms[0], s_[1] - ms[1]) <= 30:
                w["on_member"] += 1
            press(s_)
        game.press_at = press_at
    # record_ok False: C:\Tool\check_record.py counts every box in the zone (the member's too) as a monster
    r, res, m = _guard_run("g34", scene, seconds=25.0, mode="drag", record_ok=False)
    outs = [e for e in r.events if e["kind"] == "pull_out"]
    res.update(on_member=w["on_member"], pull_out=len(outs), zone_dead=r.game.monsters[0].dead_t is not None)
    check(w["on_member"] == 0, f"g34: no press on the member ({w['on_member']})")
    check(res["zone_dead"], "g34: the zone monster killed")
    check(outs, f"g34: the member does not keep the zone 'busy' - a lure trip went out ({len(outs)})")
    return r, res


def sc_g35():
    """rc13.11.41 R (235529 t 357-361: a monster behind the wizard and 2 members, neither the drag nor the clicks moved us,
    approach_stuck, the same one forced again 0.2 s later, left alive): a row of 3 bodies between us and it, a drag from
    that far does not walk us -> a detour round the group, then the drag from its side kills it; no stuck re-pick."""
    def scene(acc, game, run, m):
        lx, ly = game.leader
        # the row of 3 = one body 90 px across (three touching circles leave notches the fake walk sticks in: FakeGame
        # slides round one body, it does not find a way)
        game.blockers = [(lx + 70, ly, 45)]
        game.drag_walk_max = 170

        def add(g):
            g._a = _feet(g, -90, 0, hp_sec=2.0, aggro_px=0)
        _at_t(game, 2.0, add)
    r, res, m = _guard_run("g35", scene, seconds=20.0, mode="drag", idle_max=2.5)
    a = r.game._a
    det = [e for e in r.events if e["kind"] == "detour"]
    stuck = [e["t"] for e in r.events if e["kind"] == "approach_stuck"]
    repick = [t for t in stuck if any(e["kind"] == "target_pick" and t < e["t"] <= t + 1.4 for e in r.events)]
    res.update(dead=a.dead_t and round(a.dead_t, 2), detours=[(e.get("moved"), e.get("arrived")) for e in det],
               stuck=len(stuck), repick=len(repick))
    check(det and det[0].get("moved", 0) > 10, f"g35: a detour round the group that moved us ({res['detours']})")
    check(a.dead_t is not None, f"g35: killed ({res['dead']})")
    check(not repick, f"g35: nothing re-picked within 1.4 s of an approach_stuck ({stuck})")
    return r, res


def sc_g36():
    """rc13.11.41 S (235529: 11 of 15 leader_switch AFTER the fight's first melee_attack, t 71.11: one blow on A, then B,
    A left alive): A hit, then B walks in next to the leader -> no switch, A dies first, then B."""
    def scene(acc, game, run, m):
        def add_a(g):
            g._a = _feet(g, 110, -40, hp_sec=4.0, aggro_px=0)

        def add_b(g):
            if g._a.aggro and not hasattr(g, "_b"):
                g._b = _feet(g, -10, 10, hp_sec=2.0, aggro_px=0)
        _at_t(game, 2.0, add_a)
        prev = game.tick_fn

        def tick(g):
            if prev:
                prev(g)
            if hasattr(g, "_a") and g.t >= 3.0:
                add_b(g)
        game.tick_fn = tick
    r, res, m = _guard_run("g36", scene, seconds=20.0, mode="drag")
    g = r.game
    a, b = g._a, getattr(g, "_b", None)
    sw = [e["t"] for e in r.events if e["kind"] == "leader_switch"]
    res.update(a_dead=a.dead_t and round(a.dead_t, 2), b_dead=b and b.dead_t and round(b.dead_t, 2), switches=len(sw))
    check(b is not None and a.dead_t is not None and b.dead_t is not None and a.dead_t < b.dead_t,
          f"g36: A (hit first) dies before B ({res['a_dead']}, {res['b_dead']})")
    check(not sw, f"g36: no leader_switch after the first blow ({sw})")
    return r, res


def _pocket(game, open_e=True):
    """rc13.11.42: walls round the guard spot (world (0, 0)) x -40..60, y -40..40; open to the E (or shut)."""
    n, s_, w = ((-40, -40), (60, -40)), ((-40, 40), (60, 40)), ((-40, -40), (-40, 40))
    game.walls = [n, s_, w] + ([] if open_e else [((60, -40), (60, 40))])


def _trap_monsters(g):
    """Two zone monsters N of the pocket (feet 180 / 205 px from the leader's): straight walks from inside hit the wall."""
    g._b = _feet(g, 60, -170, hp_sec=2.0, aggro_px=0)
    g._a = _feet(g, 140, -150, hp_sec=2.0, aggro_px=0)


def sc_g37():
    """rc13.11.42 (013754: 165 approach_stuck, the knight shut in a field): we walked into a pocket shut on 3 sides, the
    zone monsters stand outside -> self_trapped, back out along the trail, both killed; no endless stuck loop."""
    def scene(acc, game, run, m):
        _pocket(game)
        game.P = [game.leader[0] + 300, game.leader[1]]  # E of the pocket: the follow walks in through its mouth
        _at_t(game, 4.0, lambda g: _trap_monsters(g))
    r, res, m = _guard_run("g37", scene, seconds=40.0, mode="drag", abandon_ok=True, idle_max=3.0)
    g = r.game
    tr = [e for e in r.events if e["kind"] == "self_trapped"]
    fr = [e for e in r.events if e["kind"] == "trap_free"]
    stuck_after = [e for e in r.events if e["kind"] == "approach_stuck" and fr and e["t"] > fr[0]["t"]]
    sm = r.summary or {}
    res.update(trapped=[(round(e["t"], 1), e.get("mode"), e.get("trail")) for e in tr],
               free=[(round(e["t"], 1), e.get("via"), e.get("moved")) for e in fr],
               a_dead=g._a.dead_t and round(g._a.dead_t, 1), b_dead=g._b.dead_t and round(g._b.dead_t, 1),
               stuck_after=len(stuck_after), self_trapped_n=sm.get("self_trapped_n"), trapped_s=sm.get("trapped_s"))
    check(tr and tr[0].get("mode") == "trail", f"g37: self_trapped, escape by the trail ({res['trapped']})")
    check(fr and fr[0].get("via") == "trail", f"g37: out along the trail ({res['free']})")
    check(g._a.dead_t is not None and g._b.dead_t is not None, f"g37: both killed ({res['a_dead']}, {res['b_dead']})")
    check(len(tr) == 1 and not stuck_after, f"g37: trapped once, no stuck fight after ({len(tr)}, {len(stuck_after)})")
    check(sm.get("self_trapped_n") == 1 and (sm.get("trapped_s") or 0) > 0, f"g37: summary {sm.get('self_trapped_n')} "
                                                                            f"/ {sm.get('trapped_s')} s")
    return r, res


def sc_g38():
    """rc13.11.42: shut in on every side -> self_trapped, 8 directions tried, trap_escape_max_sec later the hunt stops
    (event trap_stop, red line), no endless loop."""
    def scene(acc, game, run, m):
        _pocket(game, open_e=False)
        _at_t(game, 2.0, lambda g: _trap_monsters(g))
    r, res, m = _guard_run("g38", scene, seconds=90.0, mode="drag", abandon_ok=True, idle_max=99.0, record_ok=False)
    g = r.game
    tr = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "self_trapped"]
    st = [e for e in r.events if e["kind"] == "trap_stop"]
    stuck_after = [e for e in r.events if e["kind"] == "approach_stuck" and tr and r.rec_t0 + e["t"] > tr[0]]
    fails = [e for e in r.events if e["kind"] == "trap_leg_fail"]
    sm = r.summary or {}
    stop_t = r.rec_t0 + st[0]["t"] if st else None
    res.update(trapped=[round(t, 1) for t in tr], stop=stop_t and round(stop_t, 1), end=round(g.t, 1),
               leg_fails=len(fails), stuck_after=len(stuck_after), red=r.s.ctx.state.get("self_trapped_stop"),
               trapped_s=sm.get("trapped_s"))
    check(len(tr) == 1 and st and 29 <= stop_t - tr[0] <= 32, f"g38: trap_stop {res['stop']} ~30 s after self_trapped "
                                                               f"{res['trapped']}")
    check(g.t < 60.0, f"g38: the hunt ended (game clock {g.t:.1f} s of 90)")
    check(len(fails) >= 8 and not stuck_after, f"g38: 8+ directions tried ({len(fails)}), no stuck fight while "
                                               f"escaping ({len(stuck_after)})")
    check(res["red"], f"g38: the red UI line state ({res['red']})")
    return r, res


def sc_g39():
    """rc13.11.42 bosung T (020142 t 189.51 / 191.38: a box on a member read "player", left out of the zone count, the pull
    went out and turned back 0.4 s later): a zone monster stands on a member's body (no blue name), its first hovers read
    ground -> the zone stays busy (body_hold_sec), no pull trip while it lives, hovered again and killed."""
    def scene(acc, game, run, m):
        lx, ly = game.leader
        game.players = [(lx + 60, ly - 100)]

        def add(g):
            g._a = g.add(lx + 60, ly - 100, hp_sec=2.0, aggro_px=0, plate=cv2.imread(os.path.join(
                ROOT, "lineage_auto", "data", "monsters", "names", "blessed_orc", "orc_warrior.png"), cv2.IMREAD_GRAYSCALE))
            g._a.blind_until = g.t + 2.5  # the first hovers read ground (020142: "player_member")
        _at_t(game, 2.0, add)
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)  # outside: the lure target
    r, res, m = _guard_run("g39", scene, seconds=30.0, mode="drag", record_ok=False, idle_max=5.5)  # body_hold_sec 3 s + the hovers
    a = r.game._a
    outs = [r.rec_t0 + e["t"] for e in r.events if e["kind"] == "pull_out"]
    early = [t for t in outs if 2.0 <= t < (a.dead_t or 99)]
    body = sum(1 for e in r.events if e["kind"] == "target_pick" and any(x.get("why") == "body" for x in e.get("skipped")
                                                                          or ()))
    res.update(dead=a.dead_t and round(a.dead_t, 2), pull_out=[round(t, 2) for t in outs[:3]], early=early,
               picks_with_body_skip=body)
    check(a.dead_t is not None, f"g39: the monster on the member killed ({res['dead']})")
    check(not early, f"g39: no pull trip while it lives ({res['pull_out']})")
    return r, res


def sc_g40():
    """rc13.11.46 Fix 2 (231700 t 18.8): A, the monster nearest the leader, behind a fence; B next to us (feet 78 px) ->
    after approach_stuck_sec without getting nearer A (never hit) the knight fights B at once (near_switch); the fence goes
    when B dies, A is killed after."""
    w = {}

    def scene(acc, game, run, m):
        w["a"] = _feet(game, 40, -150, hp_sec=2.0, aggro_px=0)
        w["b"] = _feet(game, 200, 50, hp_sec=2.0, aggro_px=0)
        game.walls = [((-300.0, -12.0), (40.0, -12.0))]  # world px: just over our start (0, 0) - not one step toward A

        def tick(g):
            if w["b"].dead_t is not None and g.walls:
                g.walls = []
        game.tick_fn = tick
    r, res, m = _guard_run("g40", scene, seconds=30.0, real=True, mode="drag")
    a, b, g = w["a"], w["b"], r.game
    ns = [e for e in r.events if e["kind"] == "near_switch"]
    a_pick = next((r.rec_t0 + e["t"] for e in r.events if e["kind"] in ("drag_chat", "target_pick")), None)
    b_drag = min((t for t, mid in zip(g.drag_t, g.dragged) if mid == b.id), default=None)
    res.update(near_switch=len(ns), a_dead=a.dead_t and round(a.dead_t, 1), b_dead=b.dead_t and round(b.dead_t, 1),
               b_first_drag=b_drag and round(b_drag - (a_pick or 0), 2))
    check(ns and b_drag is not None and a_pick is not None and b_drag - a_pick <= 1.5 + 1.0,
          f"g40: B (next to us) dragged within approach_stuck_sec + 1 s of the pick of A ({res['b_first_drag']} s, "
          f"{len(ns)} near_switch)")
    check(b.dead_t is not None and a.dead_t is not None and b.dead_t < a.dead_t, f"g40: B killed, then A ({b.dead_t}, {a.dead_t})")
    return r, res


def sc_g43():
    """rc13.11.47 (B) (134444 t 108 / 118: two trips turned back at once, the wait raised 1.5 -> 3 -> 4 and never lowered,
    no trip in the last 280 s): trips 1-2 turned back by a monster that walks off unfought (1.5 -> 3 -> 4), trip 3 by one
    that is killed -> the wait is 1.5 again and trip 4 goes out after it; a member hopping 60 px in the zone every 1.2 s
    (person_mark) never resets the clean clock."""
    w = {"trip": 0, "out": False, "spawn": [], "on_member": 0}

    def scene(acc, game, run, m):
        acc.scan.pull_clean_sec, acc.scan.pull_empty_stop = 1.5, 10
        lx, ly = game.leader
        spots = [(lx - 60, ly - 70), (lx, ly - 70)]
        game.players = [spots[0]]
        game.player_names = True
        _feet(game, 330, 0, hp_sec=2.0, aggro_px=0)  # outside, passive: the lure target of every trip
        press = game.press_at

        def press_at(s_):
            ms = game.screen(game.players[0])
            if math.hypot(s_[0] - ms[0], s_[1] - ms[1]) <= 30:
                w["on_member"] += 1
            press(s_)
        game.press_at = press_at

        def tick(g):
            g.players[0] = spots[int(g.t / 1.2) % 2]
            d = math.hypot(g.P[0] - lx, g.P[1] - ly)
            if not w["out"] and d > G_STOP + 50 and g.target is None:
                w["out"], w["trip"] = True, w["trip"] + 1
                if w["trip"] <= 3:  # a monster walks into the zone right after we left
                    w["spawn"].append((_feet(g, -80, 90, hp_sec=2.0, aggro_px=0), g.t, w["trip"]))
            elif w["out"] and d < G_STOP + 20:
                w["out"] = False
            for mo, t0, n in w["spawn"]:
                if n <= 2 and mo.dead_t is None and g.t - t0 >= 0.8 and mo.x < 3000:
                    mo.x += 5000  # walked off: never fought
        game.tick_fn = tick
    r, res, m = _guard_run("g43", scene, seconds=60.0, mode="drag")
    raises = [(e.get("frm"), e.get("to")) for e in r.events if e["kind"] == "pull_clean_raise"]
    reset = next((e["t"] for e in r.events if e["kind"] == "pull_clean_reset"), None)
    outs = [(round(e["t"], 1), e.get("clean_need"), e.get("clean_s")) for e in r.events if e["kind"] == "pull_out"]
    after = [o for o in outs if reset is not None and o[0] > reset]
    marks = sum(1 for e in r.events if e["kind"] == "person_mark")
    third = w["spawn"][2][0] if len(w["spawn"]) > 2 else None
    res.update(raises=raises, reset=reset and round(reset, 1), outs=outs, person_marks=marks, on_member=w["on_member"])
    check(raises[:2] == [(1.5, 3.0), (3.0, 4.0)], f"g43: two quick turn-backs raise the wait 1.5 -> 3 -> 4 ({raises})")
    check(third is not None and third.dead_t is not None and reset is not None,
          f"g43: the 3rd zone monster killed, the wait back to the setting (reset {reset})")
    check(after and after[0][1] == 1.5 and after[0][2] < 3.0,
          f"g43: after the kill a trip goes out on the 1.5 s wait ({after[:2]})")
    check(marks >= 1 and w["on_member"] == 0, f"g43: the member is person-marked, never pressed ({marks}, "
                                              f"{w['on_member']})")
    return r, res


def sc_g44():
    """rc13.11.48 (162234 t 17.4: 34 px past the guard spot, the click on our own sprite, 15.8 s standing, no pull, no
    log): we start 175 px from the leader's feet (spot 140), a passive monster outside the zone. stuck = clicks within
    45 px do not move us -> guard_spot_settle after home_settle_sec, then a pull trip; walks = clicks move us -> back on
    the spot, no settle; no_settle (home_settle_px 20) = we stay, idle_detail why not_home with the distance; creep (bosung,
    162234 t 117.5: 86 -> 53 px in 7 s) = 200 px off, the ground walk at 5 px/s for 4 s -> settles too, a trip follows."""
    out = {}
    for case in ("stuck", "walks", "no_settle", "creep"):
        def scene(acc, game, run, m, case=case):
            game.self_click_px = 45 if case in ("stuck", "no_settle") else 0
            if case == "no_settle":
                acc.scan.home_settle_px = 20
            if case == "creep":
                game.walk_speed = 5.0
                prev = game.tick_fn

                def tick(g):
                    if prev:
                        prev(g)
                    if g.t > 4.0:
                        g.walk_speed = None
                game.tick_fn = tick
            _feet(game, 330, -60, hp_sec=2.0, aggro_px=0)  # outside the zone: the lure target
        # stuck: the settled spot is where we stand (175 px), the trips come back to it
        lead = 200 if case == "creep" else 175
        spot = {"stuck": 175, "creep": 195}.get(case, G_STOP)
        r, res, m = _guard_run(f"g44_{case}", scene, seconds=15.0, lead_px=lead, spot_px=spot)
        settle = [e for e in r.events if e["kind"] == "guard_spot_settle"]
        outs = [round(e["t"], 1) for e in r.events if e["kind"] == "pull_out"]
        idle = [(e.get("why"), e.get("spot_px")) for e in r.events if e["kind"] == "idle_detail"]
        t_out = r.rec_t0 + next((e["t"] for e in r.events if e["kind"] == "pull_out"), 3.0)
        d0 = next((round(d) for t, d in m["dist"] if t >= t_out), None)  # where the first trip left from
        out[case] = dict(settle=[(e.get("spot_px"), e.get("no_progress_s")) for e in settle], pull_out=outs[:2], idle=idle[:3],
                         dist_out=d0)
        if case == "stuck":
            check(settle and 25 <= settle[0]["spot_px"] <= 45 and outs and outs[0] - settle[0]["t"] <= 2.5,
                  f"g44 stuck: the spot settles here, a pull trip follows ({out[case]})")
        elif case == "creep":
            check(settle and 40 <= settle[0]["spot_px"] <= 60 and outs and outs[0] - settle[0]["t"] <= 2.5,
                  f"g44 creep: no progress home_settle_sec -> the spot settles here, a pull trip follows ({out[case]})")
        elif case == "walks":
            check(not settle and d0 is not None and abs(d0 - G_STOP) <= 30,
                  f"g44 walks: back on the guard spot, no settle ({out[case]})")
        else:
            check(not settle and not outs and any(w == "not_home" and 25 <= (px or 0) <= 45 for w, px in idle),
                  f"g44 no_settle: no trip, idle_detail not_home with the distance ({out[case]})")
        if case != "creep":
            r.cleanup()
    return r, dict(res, g44=out)


def _hit_then(name, fn, hp=4.0):
    """rc13.11.46 bosung: A next to us (hp ``hp`` s); ``fn(g, a)`` runs every step once A has taken 1 s of hits."""
    w = {}

    def scene(acc, game, run, m):
        w["a"] = _feet(game, 200, 40, hp_sec=hp, aggro_px=0)

        def tick(g):
            if w["a"].hp <= hp - 1.0:
                fn(g, w["a"], w)
        game.tick_fn = tick
    r, res, m = _guard_run(name, scene, seconds=25.0, real=True, mode="drag")
    a = w["a"]
    ends = [(e.get("outcome"), e.get("seconds")) for e in r.events if e["kind"] == "fight_end"]
    res.update(a_dead=a.dead_t and round(a.dead_t, 1), a_by_us=a.id in r.game.kills, fights=ends[:4])
    return r, res, w


def sc_g41():
    """rc13.11.46 bosung (3): A hit, then a monster appears next to us, nearer the leader -> A fought to its death first."""
    def spawn(g, a, w):
        if "b" not in w:
            w["b"] = _feet(g, 110, -40, hp_sec=2.0, aggro_px=0)
    r, res, w = _hit_then("g41", spawn)
    a, b = w["a"], w.get("b")
    res.update(b_dead=b and b.dead_t and round(b.dead_t, 1), near_switch=r.kinds.get("near_switch", 0))
    check(a.dead_t is not None and a.id in r.game.kills and b is not None and b.dead_t is not None and a.dead_t < b.dead_t,
          f"g41: A killed before the newcomer ({res['a_dead']}, {res['b_dead']})")
    check(res["fights"] and res["fights"][0][0] in ("chat_kill", "corpse_cursor", "exp_tick", "die_box", "frozen")
          and not res["near_switch"], f"g41: A's fight ended by its death, no switch ({res['fights']})")
    return r, res


def sc_g42():
    """rc13.11.46 bosung (1): A hit, then its box flickers out 2 s (the detector misses it) -> not left, A dies."""
    def hide(g, a, w):
        if "t" not in w:
            w["t"] = g.t
            a.hidden = True
        elif g.t - w["t"] >= 2.0:
            a.hidden = False
    r, res, w = _hit_then("g42", hide)
    a = w["a"]
    check(a.dead_t is not None and a.id in r.game.kills, f"g42: A killed by us ({res['a_dead']})")
    check(res["fights"] and res["fights"][0][0] in ("chat_kill", "corpse_cursor", "exp_tick", "die_box", "frozen"),
          f"g42: A's fight ended by its death, not gone / cap ({res['fights']})")
    return r, res


SCENARIOS = {"g44": sc_g44, "g43": sc_g43, "g40": sc_g40, "g41": sc_g41, "g42": sc_g42, "g37": sc_g37, "g38": sc_g38, "g32": sc_g32, "g33": sc_g33, "g34": sc_g34, "g35": sc_g35, "g36": sc_g36, "g23": sc_g23, "g27": sc_g27, "g29": sc_g29, "g30": sc_g30, "g31": sc_g31, "g21": sc_g21, "g15": sc_g15, "g16": sc_g16, "g17": sc_g17, "g18": sc_g18, "g19": sc_g19, "g20": sc_g20, "g13": sc_g13, "g14": sc_g14, "g1": sc_g1, "g2": sc_g2, "g3": sc_g3, "g4": sc_g4, "g5": sc_g5, "g6": sc_g6, "g7": sc_g7, "g8": sc_g8,
             "g9": sc_g9, "g10": sc_g10, "g11": sc_g11, "t11": sc_t11, "t10": sc_t10, "t7": sc_t7, "t8": sc_t8, "t9": sc_t9, "m": sc_m, "a": sc_a, "b": sc_b, "c": sc_c, "d": sc_d, "e": sc_e, "g": sc_g, "h": sc_h, "h2": sc_h2, "h3": sc_h3, "n": sc_n, "i": sc_i, "k": sc_k, "l": sc_l, "o": sc_o, "p": sc_p, "q": sc_q,
             "j": sc_j, "f2": sc_f2,
             "t1": sc_t1, "t2": sc_t2, "t3": sc_t3, "t4": sc_t4, "t5": sc_t5,
             "x": sc_x,
             "aa": sc_aa, "ab": sc_ab, "ac": sc_ac, "ad": sc_ad, "ah": sc_ah, "ai": sc_ai, "ai2": sc_ai2, "aj": sc_aj, "al": sc_al, "an": sc_an,
             "ao": sc_ao}
# rc13.11.35: the sword-with-leader rules these checked (STAND by the leader, lure trips with M followers / step S /
# pull_blocked / intercept / pull_result / the old pull aborts) left the decision - features/melee_guard replaced them
# (sc_g1..g6). Still runnable by name: python tests/test_combat_e2e.py r
RETIRED = {"f": sc_f, "u": sc_u, "r": sc_r, "r2": sc_r2, "r3": sc_r3, "s": sc_s, "s2": sc_s2, "s3": sc_s3, "t6": sc_t6,
           "v": sc_v, "y": sc_y, "z": sc_z, "ag": sc_ag,
           # rc13.11.36 (fight to death, order by the leader): w2 left a lock that fled the zone, ae wanted the next drag
           # 400 ms after a loss (lock_lost_sec is 1.0 now), ak took the box nearest US first, am the walk_switch
           # "nearer" - g8..g12 check the new rules
           "w": sc_w, "ae": sc_ae, "ak": sc_ak, "am": sc_am,
           # rc13.11.45 (one rule for the knight): g12 wanted the leader_switch before the first hit, g22 the leader ring
           # (leader_ring_px), g24 / g25 / g26 the marks (hover of the next ones during a fight, mark_take / mark_drop), g39
           # the body hold (body_hold_sec: a box on a body keeps the zone busy) - all removed (B / C)
           "g12": sc_g12, "g22": sc_g22, "g24": sc_g24, "g25": sc_g25, "g26": sc_g26, "g39": sc_g39}


# ------------------------------------------------------------------------------------------------ smoke replays
def smoke(stamp):
    z = os.path.join(ROOT, "records_game", f"20261204_{stamp}_hunt.zip")
    if not os.path.exists(z):
        print(f"skip smoke {stamp}: {z} not on this machine")
        return None
    meta = json.loads(zipfile.ZipFile(z).read("meta.json").decode("utf-8"))
    frames = []
    with zipfile.ZipFile(z) as zf:
        for name in sorted(n for n in zf.namelist() if n.startswith("f_") and n.endswith(".jpg")):
            frames.append(cv2.imdecode(np.frombuffer(zf.read(name), np.uint8), cv2.IMREAD_COLOR))
    scan = meta.get("scan") or {}

    def setup(acc, game, run):
        for k in ("move_range", "attack_range_px", "home_mode", "detect_provider", "input_size"):
            if k in scan:
                setattr(acc.scan, k, scan[k])
        acc.scan.detect_provider = "cpu"
        acc.hunt_map = meta.get("hunt_map") or acc.hunt_map
    r = Run(meta.get("class") or "elf", "bow", move_range=scan.get("move_range", 1), real_frames=frames,
            setup=setup, seconds=60.0)
    acted = len(r.game.walk_clicks) + r.kinds.get("drag_chat", 0)
    stalls = r.kinds.get("loop_stall", 0)
    lr = r.kinds.get("leader_return", 0)
    check(r.started, f"smoke {stamp}: the hunt started")
    check(acted >= 1, f"smoke {stamp}: a walk click or drag_chat ({len(r.game.walk_clicks)} walks, "
                      f"{r.kinds.get('drag_chat', 0)} drags)")
    check(stalls <= 2 and lr <= 60, f"smoke {stamp}: no lasting loop (loop_stall {stalls}, leader_return {lr} in 60 s)")
    rate, kind = r.max_event_rate()
    check(rate <= 20, f"smoke {stamp}: no event > 20/s (max {rate} {kind})")
    r.cleanup()
    return dict(walks=len(r.game.walk_clicks), drags=r.kinds.get("drag_chat", 0), loop_stall=stalls,
                leader_return=lr, max_rate=rate)


def main():
    want = sys.argv[1:] or list(SCENARIOS) + ["smoke"]
    t0 = REAL_TIME()
    table = []
    for name in want:
        if name == "smoke":
            for stamp in ("031912", "052106"):
                RESULTS[f"smoke_{stamp}"] = smoke(stamp)
            continue
        fn = SCENARIOS.get(name) or RETIRED[name]
        print(f"-- scenario {name}: {fn.__doc__.strip()}")
        start = REAL_TIME()
        r, res = fn()
        res["wall_s"] = round(REAL_TIME() - start, 1)
        RESULTS[name] = res
        table.append((name, res))
        if os.environ.get("E2E_KEEP"):
            with open(os.path.join(r.tmp, "log.txt"), "w", encoding="utf-8") as fh:
                fh.writelines(f"{t:8.2f} {m}\n" for t, m in r.logs)
            print(f"   record kept: {r.tmp}")
        else:
            r.cleanup()
        print(f"   {res}")
    print("\n| sc | kills | max event/s | longest idle s | loop_stall | extra |")
    for name, res in table:
        extra = {k: v for k, v in res.items() if k not in ("kills", "max_rate", "rate_kind", "idle", "loop_stall",
                                                           "beats", "frame_gap", "summary", "wall_s")}
        print(f"| {name} | {res['kills']} | {res['max_rate']} | {res['idle']} | {res['loop_stall']} | {extra} |")
    for k, v in RESULTS.items():
        if k.startswith("smoke"):
            print(f"{k}: {v}")
    print(f"e2e: {len(FAILS)} failure(s) in {REAL_TIME() - t0:.0f} s")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
