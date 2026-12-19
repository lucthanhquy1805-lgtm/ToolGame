"""Persisted settings.

Settings are per account, not global, so several characters can run side by
side with their own class, cursor hashes and skill layout.
"""

import math
import uuid
from dataclasses import asdict, dataclass, field

from .. import characters, hunt_maps
from ..characters.base import HOTKEYS

# Cursor shapes the bot tells apart. Only "attack" is required.
# PLAN 0.34: "cast" is the aiming ellipse the client shows after a spell hotkey is pressed - seeing it is how
# the bot knows the spell is armed and it may click the monster.
CURSOR_KINDS = ("attack", "corpse", "ground", "npc", "cast")
WEAPONS = ("sword", "bow")  # rc13.5: the two attack cursors (both kind "attack")

# v1/v2 config names for the same cursors.
LEGACY_CURSOR_ALIASES = {
    "sword": "attack",
    "cross": "corpse",
    "normal": "ground",
    "npc": "npc",
}

# Cursor registration hotkeys (PLAN 0.11 v5). Never F1-F12 / ESC / Pause (game + bot keys).
DEFAULT_CURSOR_KEYS = {"attack": "Ctrl+Alt+1", "corpse": "Ctrl+Alt+2", "ground": "Ctrl+Alt+3",
                       "npc": "Ctrl+Alt+4", "cast": "Ctrl+Alt+5"}


@dataclass
class SkillSetting:
    enabled: bool = False
    self_cast: bool = False
    role: str = "attack"

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            enabled=bool(data.get("enabled", False)),
            self_cast=bool(data.get("self_cast", False)),
            role=str(data.get("role", "attack")),
        )


# PLAN 1.6: how the client takes a targeted spell. The user can switch this on the game PC without a rebuild.
# PLAN 0.34, confirmed by the user from the game: press the slot key, the cursor turns into an aiming
# ellipse, then left-click the monster. "key_click" is therefore the default.
CAST_ORDERS = ("key_click", "hover_key_click", "click_key")

# PLAN 0.34: the game has three hotbar pages (F1/F2/F3), each with the eight slots F5-F12. A slot is therefore
# (page, key), not a key: page F1 is full of heal / potions / return scroll / buffs, so attack spells live on F2.
# A config older than v16 has only the key, which always meant the page the player had open: F1.
HOTBAR_PAGES = ("F1", "F2", "F3")


def hotbar_page(value, default=HOTBAR_PAGES[0]):
    page = str(value or "").upper()
    return page if page in HOTBAR_PAGES else default


@dataclass
class AttackSkillSetting:
    """One attack/utility hotkey. PLAN 1.6 adds the gates a spell needs: min MP%, max distance, own cooldown."""

    enabled: bool = False
    skill_id: str = ""
    page: str = HOTBAR_PAGES[0]  # PLAN 0.34: hotbar page this slot sits on
    min_mp: int = 0  # % MP below which this slot is skipped (hand attack instead); 0 = never skip
    range_px: int = 0  # max character->target distance in client px; 0 = any distance
    cooldown: float = 0.0  # s between two uses of this slot; 0 = the class skill_interval
    mp_need: int = 0  # rc13.10: MP this spell costs, typed ("MP cần"); 0 = learned (features/mana.py)

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            enabled=bool(data.get("enabled", False)),
            skill_id=str(data.get("skill_id", "")),
            page=hotbar_page(data.get("page")),
            min_mp=min(100, max(0, int(data.get("min_mp", 0) or 0))),
            range_px=max(0, int(data.get("range_px", 0) or 0)),
            cooldown=max(0.0, float(data.get("cooldown", 0.0) or 0.0)),
            mp_need=min(9999, max(0, int(data.get("mp_need", 0) or 0))),
        )


@dataclass
class BuffSkillSetting:
    """rc13.5: durations in SECONDS (a config before rc13.5 kept minutes: duration_min x 60). ``repeat_sec`` > 0 =
    press again exactly this long after the last press, whatever the icon says; 0 = by the duration."""

    enabled: bool = False
    duration_sec: float = 1200.0
    skill_id: str = ""
    page: str = HOTBAR_PAGES[0]
    repeat_sec: float = 0.0
    mp_need: int = 0  # rc13.10: typed MP cost, 0 = learned
    # rc13.11.12: a user row - free name (skill_id only when picked from the class list: icon proof), "Loại", "Khi nào",
    # "Dừng khi MP dưới %"
    name: str = ""
    kind: str = "self"  # BUFF_KINDS
    when: str = "always"  # BUFF_WHEN
    mp_stop_pct: int = 0

    @classmethod
    def from_dict(cls, data, mp_stop_default=0):
        data = data or {}
        sec = (float(data["duration_sec"]) if "duration_sec" in data
               else 60.0 * float(data.get("duration_min", 20.0)))
        return cls(
            enabled=bool(data.get("enabled", False)),
            duration_sec=min(BUFF_SEC_MAX, max(BUFF_SEC_MIN, sec)),
            skill_id=str(data.get("skill_id", "")),
            page=hotbar_page(data.get("page")),
            repeat_sec=min(BUFF_SEC_MAX, max(0.0, float(data.get("repeat_sec", 0) or 0))),
            mp_need=min(9999, max(0, int(data.get("mp_need", 0) or 0))),
            name=str(data.get("name", "")),
            kind=data.get("kind") if data.get("kind") in BUFF_KINDS else "self",
            when=data.get("when") if data.get("when") in BUFF_WHEN else "always",
            # rc13.11.12: a config without the box gets the class default (30 % for a hand class: MP 8/123 prince)
            mp_stop_pct=min(95, max(0, int(data.get("mp_stop_pct", mp_stop_default) or 0))),
        )

    def period(self):
        """Seconds from one press to the next."""
        return self.repeat_sec or self.duration_sec

    @property
    def active(self):
        """rc13.11.12: an enabled row with a name or a class skill (no catalog skill needed any more)."""
        return self.enabled and bool(self.skill_id or self.name)

    def label(self, catalog=None):
        if self.name or not self.skill_id or catalog is None:
            return self.name or self.skill_id
        return (catalog.get(self.skill_id) or {}).get("name_vi") or self.skill_id


def _empty_attack_map():
    return {key: AttackSkillSetting() for key in HOTKEYS}


def _empty_buff_map():
    return {key: BuffSkillSetting() for key in HOTKEYS}


def _empty_utility_map():
    """Utility slots reuse AttackSkillSetting (enabled + skill_id, no duration)."""
    return {key: AttackSkillSetting() for key in HOTKEYS}


def migrate_legacy_skills(skills_dict):
    """v1/v2 ``{"F5": {"enabled", "self_cast"}}`` -> (attack map, buff map)."""
    attack = _empty_attack_map()
    buff = _empty_buff_map()
    for key, value in (skills_dict or {}).items():
        if key not in attack:
            continue
        raw = value or {}
        enabled = bool(raw.get("enabled", False))
        self_cast = bool(raw.get("self_cast", False))
        if not enabled:
            continue
        if self_cast:
            buff[key] = BuffSkillSetting(enabled=True, duration_sec=1200.0)
        else:
            attack[key] = AttackSkillSetting(enabled=True)
    return attack, buff


# PLAN 1.4: extra potion slots shown in the HP panel (the main potion stays potion_key).
EXTRA_POTION_SLOTS = 3


@dataclass
class PotionSetting:
    """One extra potion: drink `key` when HP or MP is below `pct`, at most every `cooldown` s."""

    COOLDOWN_MAX = 3600.0  # PLAN 1.4b: a mana potion every 10 min (600 s) costs less than one every 1.5 s

    enabled: bool = False
    stat: str = "hp"  # "hp" | "mp"
    key: str = "F7"
    page: str = HOTBAR_PAGES[0]
    pct: int = 50
    cooldown: float = 1.5

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            enabled=bool(data.get("enabled", False)),
            stat="mp" if data.get("stat") == "mp" else "hp",
            key=str(data.get("key", "F7")),
            page=hotbar_page(data.get("page")),
            pct=min(95, max(5, int(data.get("pct", 50)))),
            cooldown=min(cls.COOLDOWN_MAX, max(0.2, float(data.get("cooldown", 1.5)))),
        )


def _potion_slots(items):
    slots = [PotionSetting.from_dict(d) for d in (items or [])[:EXTRA_POTION_SLOTS]]
    return slots + [PotionSetting() for _ in range(EXTRA_POTION_SLOTS - len(slots))]


@dataclass
class HealthSettings:
    threshold_pct: int = 50
    use_skill: bool = True
    skill_key: str = "F5"
    skill_page: str = HOTBAR_PAGES[0]
    use_potion: bool = True
    potion_key: str = "F6"
    potion_page: str = HOTBAR_PAGES[0]
    # PLAN 0.3: exact "HP:x/y" / "MP:x/y" from the HUD text, bar reading as fallback.
    read_hud_numbers: bool = True
    # PLAN 1.3 (A5): return scroll (귀환 주문서) below this HP, then stop. Off = old behaviour.
    return_town: bool = False
    return_pct: int = 35
    return_early: bool = True  # rc13.11.18: also up to 20 % over it (nothing to heal with / HP falling fast)
    return_key: str = "F8"
    return_page: str = HOTBAR_PAGES[0]
    potions: list = field(default_factory=lambda: _potion_slots(None))

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            threshold_pct=int(data.get("threshold_pct", 50)),
            use_skill=bool(data.get("use_skill", True)),
            skill_key=str(data.get("skill_key", "F5")),
            skill_page=hotbar_page(data.get("skill_page")),
            use_potion=bool(data.get("use_potion", True)),
            potion_key=str(data.get("potion_key", "F6")),
            potion_page=hotbar_page(data.get("potion_page")),
            read_hud_numbers=bool(data.get("read_hud_numbers", True)),
            return_town=bool(data.get("return_town", False)),
            return_pct=min(90, max(5, int(data.get("return_pct", 35)))),
            return_early=bool(data.get("return_early", True)),
            return_key=str(data.get("return_key", "F8")),
            return_page=hotbar_page(data.get("return_page")),
            potions=_potion_slots(data.get("potions")),
        )


MAX_PROBE_POINTS = 6  # PLAN 0.47: was 2 since v14 and silently cut a typed 5 back to 2
INPUT_SIZES = (320, 416, 640)
# PLAN 1.9: steps. A bow reaches ~80 % of the screen (10-25 steps, user 27/11); 25 steps cover 98 % of the play
# area (vision/drift: |dx|/40 + |dy|/20 from the character at 1280x960, minimap / HUD / icon column left out).
ATTACK_RANGE_MAX = 25
MOVE_RANGES = (0, 1, 3, 5, 8, 10, 15, 20, 30)  # Giai đoạn A: walking range in steps; 0 = never walk
SEARCH_RANGE_MAX = 30
BUFF_SEC_MIN, BUFF_SEC_MAX = 6.0, 86400.0  # rc13.5: buff duration / repeat in seconds
BUFF_KINDS = ("self", "self_click")  # rc13.11.12: the Buff tab's "Loại": key only / key + a click on our own name
BUFF_WHEN = ("always", "fight", "idle")  # rc13.11.12: "Khi nào"
BUFF_MP_STOP_HAND = 30  # rc13.11.12: default "Dừng khi MP dưới %" of a non-wizard buff row
GUARD_PX_MIN, GUARD_PX_MAX = 100, 600  # rc13.5: guard zone around the leader, screen px
PULL_ROLES = ("rotate", "always", "guard")  # rc13.11.30 scan.pull_role
MELEE_APPROACHES = ("walk", "drag")  # rc13.11.34 scan.melee_approach
PULL_REV = 1  # rc13.5: configs before it had pull_mode on with home_mode leader (021116 / 005134) -> off once
# rc13.11.36: a config saved before it with the old defaults (lock_lost_sec 0.4, approach_stuck_sec 0.6, melee_approach
# "walk") gets the new ones once (1.0 / 1.5 / "drag": 215233 drag 725 ms vs walk 1916 ms); a value the user changed stays
MELEE_REV = 1
MOVE_RANGE_MELEE = 8  # a knight / prince guards the leader this close when nothing says otherwise
# rc12.4 (mG1RN30H/r235758: 215 boxes skipped at ~177 px with 5): a melee config saved before this rev with the
# old default 5 reads as 8, once (ScanSettings.move_range_rev)
MOVE_RANGE_REV = 2
PROVIDERS = ("auto", "cpu", "gpu")  # PLAN 0.48: ScanSettings.detect_provider
# rc13.11.44: the virtual 1280x960 frame (winapi/window.VIRTUAL_MODES), how pictures are taken (vision/capture) and
# how a smaller client is scaled up (kept here as plain tuples: config never imports cv2 / win32)
VIRTUAL_MODES = ("auto", "on", "off")
CAPTURE_MODES = ("auto", "mss", "bitblt")
UPSCALES = ("linear", "cubic")


def _step_mm(value):
    """PLAN 1.12: a saved step outside minimap.STEP_MM_RANGE (1.8-2.8 minimap px) is a misread -> 0 = the default
    minimap.STEP_MM. 0 / missing = the default too."""
    from ..vision.minimap import STEP_MM_RANGE

    value = float(value or 0.0)
    if value and not STEP_MM_RANGE[0] <= value <= STEP_MM_RANGE[1]:
        msg = f"[STEP] bỏ giá trị đo sai {value} (ngoài {STEP_MM_RANGE[0]}-{STEP_MM_RANGE[1]}), dùng mặc định"
        try:
            print(msg)  # session_log is utf-8; a cp1252 console must not break loading the config
        except UnicodeEncodeError:
            print(msg.encode("ascii", "replace").decode())
        return 0.0
    return value


# rc13.7: the attack drag ends in the chat text (1280x960 px: text x 225-950, y 810-930, typing line ~945)
CHAT_DROP = (590, 865)
CHAT_X, CHAT_Y = (230, 940), (800, 915)


@dataclass
class ScanSettings:
    """Target scan tuning (PLAN 0.1). Timings in seconds."""

    misses_before_wander: int = 2
    max_probe_points: int = 2  # PLAN 0.31: hover-confirm only the nearest boxes (up to MAX_PROBE_POINTS)
    hover_settle: float = 0.04
    hover_retry: float = 0.04
    hover_reads: int = 4
    miss_ttl: float = 4.0
    detect_conf: float = 0.0  # 0 = the hunt map's YOLOX threshold
    # PLAN 0.46 B2.1: confidence for the extra detect on the native-resolution crop around the character
    # (yolox_mobs.detect_near). 0 = that pass is off. Measured: 0.1 takes recall within 150 px from 90% to
    # 93-94% for 0.13 extra boxes per frame, and those boxes are hover candidates only - never a "crowd".
    near_conf: float = 0.1
    # PLAN 0.27: the hunt map detect_conf was typed for. A value from another map (or from a config
    # older than v12, e.g. 0.5 typed for Dragon Valley) is ignored: the zone's model uses its own conf.
    conf_map: str = ""
    # PLAN 0.31: detector thread rate, ONNX input side (model/<name>_<size>.onnx, 640 if not exported), crop the play
    # area around the character, and the longest melee (target < 70 px + attack cursor) before leaving it.
    # PLAN 0.32: the ROI 416 of v14 saw 1.97 boxes/frame against 4.87 for the full 640 frame (it missed far
    # monsters, e.g. the orc at (1150, 300) of 092741/f_00026) -> full frame 640 again, melee cap 10 s.
    # PLAN 0.33: 5/s of full 640 frames cost ~0.9 core non-stop on the game PC and made the client stutter when
    # 10-17 monsters were on screen. 2/s is the cap now; ``adaptive_detect`` crops to the play area while a fight
    # is running (near boxes only are needed then) and drops the rate further when a detect costs more CPU than
    # CPU_SHARE of one core. ``detect_threads`` is onnxruntime's intra_op threads (1 = one core).
    detect_fps: int = 2
    detect_threads: int = 1  # onnxruntime threads while fighting (the cheap crop, next to the game)
    search_threads: int = 2  # PLAN 0.34: full 640 frame while searching; one thread cannot keep 2/s
    adaptive_detect: bool = True
    input_size: int = 640
    detect_roi: bool = False
    # PLAN 0.48: onnxruntime provider - "auto" (DirectML when it loads, else CPU) / "cpu" / "gpu" (DirectML only)
    detect_provider: str = "auto"
    # rc13.11.44: a client off 1280x960 is seen as 1280x960 virtual px (auto = only when off by > 2 px; never resized)
    virtual_frame: str = "auto"
    capture_mode: str = "auto"  # rc13.11.44: auto = BitBlt of the game window, mss when that reads black
    virtual_upscale: str = "cubic"  # rc13.11.44: docs/MULTI_PC_BUOC1.md (detector 94.9 % box match vs linear 89.9 %)
    # PLAN 1.10: 0 = the class default (CharacterClass.melee_max_sec: elf 25 s, the rest 10 s)
    melee_max_sec: float = 0.0
    # Giai đoạn A (29/11, the customer): three ranges in steps.
    # search_range: only boxes within this many steps of the character on screen (0 = the whole screen).
    # move_range: how far the character may walk, from the leader's crown (else the hunt start); 0 = NEVER walk
    # (elf / wizard default: stand, shoot what comes). Melee: fights only monsters within it, walks home after.
    # (Replaces v21's hunt_range, where 0 meant "no limit" and 1 "stay put" - converted in from_dict.)
    search_range: int = 0
    move_range: int = MOVE_RANGE_MELEE
    move_range_rev: int = MOVE_RANGE_REV
    # rc13.11.23: a follower stands still once it is this many screen px (at 1280) from the leader's crown and walks
    # again only when the leader really left (features/leader.LeaderHome.want_follow)
    leader_stop_px: int = 80
    # the old free hunt (wander the map looking for monsters) - Advanced, off
    roam: bool = False
    # PLAN 1.7 / 0.50: gather trips (features/lure.py) - Advanced, off since Giai đoạn A
    pull_mode: bool = False
    # PLAN 0.50 / 3.0-L: the pull is a GATHER trip (features/lure.py): walk out up to lure_steps, hit every new
    # monster once or twice so it follows, walk home with lure_mobs following (or past lure_steps / lure_max_sec /
    # HP under pull_abort_hp). At home only monsters within guard_steps of the start; a new trip once the start
    # had <= 2 boxes around for lure_idle_sec.
    lure_mobs: int = 10
    lure_steps: int = 10  # 3.0-L v2: steps from the LEADER (max 15: the caster's sight)
    lure_max_sec: float = 60.0
    pull_abort_hp: int = 50
    lure_idle_sec: float = 8.0
    guard_steps: int = 4
    # 3.0-L v2: "leader" = the hunt start is the party leader's crown on the minimap (vision/party_minimap), read
    # every scan, dead reckoning only while it is not seen; "start" = where the hunt began (the old way).
    home_mode: str = "leader"
    # PLAN 1.2: minimap px of one step, measured with the Hunt tab button; 0 = minimap.STEP_MM.
    # (v21rc1 saved client px under "step_px": that key is no longer read.)
    step_mm: float = 0.0
    # PLAN 1.9: hand attack first for every class. attack_range = steps (game cells) the character hits from
    # without walking (0 = the class default: ATTACK_RANGE_DEFAULT), set by the Hunt tab's "measure attack
    # range" button. Spells only with MP >= spell_min_mp_pct, in danger / a crowd, or on a monster outside
    # the hand reach (combat._spell_why).
    attack_range: int = 0
    attack_range_px: int = 0  # PLAN 1.11: measured by the Hunt tab button, px (rc13.10: isometric, targeting.iso_dist)
    attack_range_dxy: list = field(default_factory=list)  # rc13.10: [dx, dy] screen px of the "measure by hand" click
    # rc13.11.8 B1: a bow without a hand measure - the farthest standing kill per screen sector (targeting.SECTORS), px
    reach_sectors: dict = field(default_factory=dict)
    drag_fast: bool = True  # rc13.11.8 B5: the short attack drag (combat.DRAG_FAST); off = the rc13.7 drag
    # 3.0-L v2: 0.9 x the nearest range_walk distance (px) of this character; caps the hand reach. 0 = none yet
    attack_range_px_learned: int = 0
    learn_reach: bool = False  # Giai đoạn A: the learned reach is off (code kept); off = attack_range_px_learned unused
    spell_min_mp_pct: int = 70
    # rc13.2: keep the lock until it dies (no "closer" switch). -1 = class default: on for a melee class hitting
    # from afar (attack_steps > 1), off for elf / wizard. Leaves it only under lock_keep_hp % HP with a monster
    # next to us.
    lock_keep: int = -1
    lock_keep_hp: int = 50
    # rc13.5: a melee guard always fights boxes within this many screen px of the leader's crown (+ NEAR_FIRST_PX of us)
    guard_px: int = 300
    # rc13.7: where an attack drag lets go - inside the chat TEXT (above the typing line), px at 1280x960
    chat_drop_x: int = CHAT_DROP[0]
    chat_drop_y: int = CHAT_DROP[1]
    pull_rev: int = PULL_REV
    # rc13.10 knight = tank (features/tank.py): guard radius around the group, how far a pull may go, pull on/off
    tank_guard_steps: int = 20
    tank_pull_steps: int = 30
    tank_pull: bool = True
    # rc13.11.20 melee pull trip (features/pull_trip.py, sword only; replaces lure / tank.Pull while on): ring R px
    # around the leader, a trip after T s clean, S steps out, M following, K s at the far point
    melee_pull: bool = False  # rc13.11.21: off for every config, on only by hand
    melee_pull_rev: int = 1  # rc13.11.21: a config without it (rc13.11.20 turned the pull on from tank_pull) = off once
    pull_r_px: int = 100
    pull_wait_sec: float = 5.0
    pull_steps: int = 27
    pull_mobs: int = 3
    pull_far_sec: float = 8.0
    # rc13.11.26 (tank pull): ONE stand distance = leader_stop_px (pull_r_px is only the hit radius round us now); boxes
    # within pull_zone_px of the leader are fought there; rc13.11.27 a trip hits nothing - it walks until a monster is
    # within pull_back_px of us, then back to the stop distance (the monster follows into the zone); a trip only when
    # the group is healed (pull_min_hp / pull_party_hp); a burst of damage ends it; pull_leash_px 0 = the crown's screen
    pull_zone_px: int = 400
    pull_back_px: int = 150
    pull_burst_pct: int = 30
    pull_min_hp: int = 80
    pull_party_hp: int = 60
    pull_leash_px: int = 0
    # rc13.11.29 F1: a sword leaves its lock for a monster at the leader's feet while the leader's party bar is under
    # this %; F6: the guard side, 0 auto (the side memory / opposite another melee in the zone), 1 left 2 right 3 up 4 down
    rescue_hp_pct: int = 40
    guard_side: int = 0
    # rc13.11.30: the lure trip (no hit, count followers - pull_back_px is read but ignored), the leader's view frame,
    # faster walks, melee no-damage cap, stop click, follow ahead, idle warning, detector rate range, pull rotation
    pull_follow_wait_sec: float = 1.5  # back: wait this long at most for a follower that lags
    pull_min_gap_px: int = 60  # a lure target must stand past pull_zone_px + this from the leader's feet
    pull_empty_stop: int = 4  # this many trips in a row with 0 followers = no trip for pull_pause_sec
    pull_pause_sec: float = 60.0
    pull_view_pct: int = 85  # the leader's own screen (VIEW_* round its feet) x this % = the trip's frame
    walk_reaim_sec: float = 0.4  # a walk to a monster re-reads the box and clicks again this often
    walk_wall_penalty: float = 6.0  # steps added to a monster's walk cost when the minimap says a fence is in the way
    pull_cluster_px: int = 120  # 2+ monsters within this of each other = a pack, lured first
    melee_hard_cap_sec: float = 40.0  # melee_max_sec is now "no damage sign for N s"; this is the fight's ceiling
    stop_cancel_walk: bool = True  # on stop: one left click on our feet cancels the walk in progress
    follow_lead_sec: float = 0.8  # the leader walking: click where it will be in this many s
    idle_warn_sec: float = 10.0  # standing with boxes on screen this long = red UI line + event idle_warn
    detect_fps_min: int = 2
    detect_fps_max: int = 6
    pull_role: str = "rotate"  # rotate (pull only while another melee guards) / always / guard (never pull)
    pull_jitter_sec: float = 2.0  # rotate: wait a random 0..this before a trip, then look again
    # rc13.11.31 (mG1RN30H/rc131130_1212_2120/20261212_231455_hunt: 80 % of the time "guarding", 0 monsters lured,
    # 40 % standing with monsters on screen, the follow clicks bouncing up and down)
    guard_idle_release_sec: float = 2.0  # guarding with nothing fightable in the zone this long = the zone is clean
    leader_move_px: int = 60  # the leader "walks" = its crown moved this far one way (our own walk taken out) ...
    leader_move_sec: float = 1.0  # ... within this many s
    pull_abort_leader_steps: float = 4.0  # a pull trip turns back for the leader only past this many steps for 1 s
    leader_smooth_reads: int = 3  # the crown a follow decision uses = the median of this many reads
    follow_hyst_px: int = 40  # standing: no follow walk until the crown is past leader_stop_px + this
    follow_reclick_px: int = 50  # no new follow click this close to the last one while that walk still goes on
    band_wait_sec: float = 1.5  # nothing to fight in the zone this long = monsters up to zone + pull_min_gap_px fought
    # rc13.11.32: a living lock out of the zone this close to us is never "fled"; a monster counted in the zone stays
    # in it this long (the zone centre moves with the crown reads)
    lock_keep_near_px: int = 150
    zone_hold_sec: float = 1.5
    wall_ban_sec: float = 3.0  # a target the minimap called walled-in is skipped this long
    rehover_max_sec: float = 1.0  # the hover that keeps the lock gives up after this many s
    # rc13.11.33 (mG1RN30H/rc131132_1213_1429/20261213_161941_hunt): the zone is an ellipse (the game's ground is
    # isometric: a screen dy counts iso_y_factor times), a monster leaves it only past zone_exit_margin_px; a walk to a
    # lock that gets no nearer approach_stuck_sec = the next one; a next box this fresh is dragged without a hover; a
    # lock with no box within lock_track_px for lock_lost_sec (and no attack cursor read on it) = lost, the next one
    iso_y_factor: float = 1.0  # rc13.11.35: the zone is a circle again - the box left the UI, a saved value is ignored
    zone_exit_margin_px: int = 30
    approach_stuck_sec: float = 1.5  # rc13.11.36: our own position, not the screen distance (combat STUCK_MOVE_PX)
    next_box_fresh_ms: int = 300
    lock_track_px: int = 60
    lock_lost_sec: float = 1.0  # rc13.11.36
    # rc13.11.34 (mG1RN30H/rc131133_1213_2144/20261213_232611_hunt): approach_stuck only while walking to a lock farther
    # than melee_reach_px (feet to feet) that shows no sign of being hit; the slow fight checks run every
    # fight_slow_every beats; the Hunt tab warns when the pull frame leaves under pull_room_min_px past the zone on
    # every side; the cluster bonus only breaks ties within near_tie_px. A sword walks to its target by ground clicks
    # ("walk": every walk_reclick_sec, melee_stop_short_px short of its feet) and drags it at melee_engage_px; a box
    # near_switch_px nearer (or hitting us) takes over the walk. "drag" = the old drag from afar.
    melee_reach_px: int = 110
    fight_slow_every: int = 3
    pull_room_min_px: int = 60
    near_tie_px: int = 30
    melee_approach: str = "drag"  # rc13.11.36
    melee_engage_px: int = 70
    # rc13.11.37: a sword monster's feet farther than this from ours = ground clicks first, the drag only within it
    drag_direct_px: int = 150
    # rc13.11.38: a guarding sword drags its lock again when the lock drifted this far from the last drag (our own walk
    # taken out) / this long without a swing of ours (0 = off); hovers of a zone box before it is skipped
    redrag_drift_px: int = 40
    redrag_no_hit_sec: float = 2.0
    hover_tries: int = 3
    leader_memory_sec: float = 3.0  # rc13.11.38: the crown hidden = its last spot this long (fight order, never "clean")
    # rc13.11.39 (122124: 17 approach_stuck next to the wizard, 7 left alive): a ZONE monster we could not reach is skipped
    # this long (one outside the zone: wall_ban_sec); the walk point keeps leader_avoid_px off the leader's feet; every
    # zone monster within leader_ring_px of them is one rank (the nearest US first); a pet / no_attack box skipped
    # pet_skip_sec, followed; mark_n zone monsters hovered every mark_sec during a fight (taken at once on the kill)
    zone_stuck_ban_sec: float = 1.5
    pull_out_stuck_sec: float = 1.5  # rc13.11.39 H: a lure walk OUT not moving us this long = back (melee_guard)
    # rc13.11.40: the leader's feet = its crown read + leader_feet_dy px (at 1280; 122124: 105 on 4 clear frames, the old
    # BAR_DY 137 put them ~32 px low); a zone monster's hover-miss skip at most guard_miss_ban_max_sec; a guarding
    # sword's cursor read waits at least guard_hover_settle_ms after the mouse moved (220627 hover_settle 0: the sword
    # on 54 / 526 hovers = 10 %; 222257 at 40 ms: 283 / 328 = 86 %); swing_false_pct: the swing reader reads 'swinging' on more of the idle reads
    # than this = not trusted (220627: self_active_pct 94.7, redrag no_hit never fired)
    leader_feet_dy: int = 105
    guard_miss_ban_max_sec: float = 2.0
    guard_hover_settle_ms: int = 40
    swing_false_pct: int = 50
    leader_avoid_px: int = 35
    leader_ring_px: int = 80
    pet_skip_sec: float = 10.0
    mark_n: int = 2
    mark_sec: float = 0.3
    melee_stop_short_px: int = 30
    walk_reclick_sec: float = 0.35
    near_switch_px: int = 60
    # rc13.11.36: a guarding sword (melee_guard) switches before the first hit to a zone monster this much nearer the
    # leader's feet than its lock
    leader_switch_px: int = 60
    # rc13.11.41 O (235529: 4 chains of 2 switches in < 2 s, no blow struck): at most this many such switches a fight
    leader_switch_max: int = 1
    # rc13.11.41 R (235529 t 357-361: a monster behind the wizard and 2 members, neither the drag nor the clicks moved us):
    # a guarding sword whose walk to a zone monster stands walks round the group once - a point this far from the
    # leader's feet on the monster's side - then drags it again
    detour_r_px: int = 120
    # rc13.11.42 (013754: 165 approach_stuck, the knight itself shut in a field): this many stuck fights in a row on
    # different monsters while we did not move = WE are stuck; escape back along the trail of the last trap_trail_sec,
    # else trap_probe_px steps in 8 directions; still stuck after trap_escape_max_sec = the bot stops
    trap_stuck_n: int = 3
    trap_trail_sec: float = 30.0
    trap_probe_px: int = 80
    trap_escape_max_sec: float = 30.0
    # rc13.11.42 bosung (020142 t 191.38: a box the hover called "member" left out of the zone count, the zone read clean,
    # the pull went out and turned back in 0.4 s): a zone box skipped as a person's body without a readable blue name
    # keeps the zone "not clean" for the pull this long (then it is hovered again)
    body_hold_sec: float = 3.0
    # rc13.11.42 bosung2 (021539 t 272.8-282.0: 9.5 s on a box over a party member, the knight swung at another orc): no
    # real hit (trusted swing / EXP tick) after this many no_hit orders = the lock is left, its spot banned no_hit_ban_sec;
    # a guarding sword's press point on a person's body moves down its box body_margin_px at a time
    no_hit_redrag_max: int = 2
    no_hit_ban_sec: float = 2.0
    body_margin_px: int = 8
    # rc13.11.43 (125250: 111 hovers at y >= 690 on the bottom HUD, every one ground; a r 300 zone reached y 590 + feet): a
    # box whose centre is on the game's own interface (y >= hud_top_px at 1280x960, the party panel, the minimap, the skill
    # column) is no monster; a box that read ground hover_tries times is skipped ground_skip_sec within ground_skip_px
    hud_top_px: int = 690
    ground_skip_sec: float = 3.0
    ground_skip_px: int = 30
    # rc13.11.45 (one rule for a guarding sword's bad spots, replaces guard_miss_ban_max / zone_stuck_ban / wall_ban /
    # no_hit_ban / ground_skip / body_hold / pet_skip): a spot (bad_spot_px round a box) that hovered ground / a person /
    # no_target, could not be reached or took no damage for melee_max_sec is skipped bad_spot_sec, again there = x 2 up to
    # bad_spot_max_sec; a skipped spot does not keep the zone busy
    bad_spot_sec: float = 3.0
    bad_spot_max_sec: float = 30.0
    bad_spot_px: int = 30
    # rc13.11.46 Fix 1: a party HP bar / blue name from this many px over a zone box's top (to 5 px into it) and within
    # 25 px across = the box is a person: skipped without a hover (melee_guard.person_mark, grid on 526 real hovers)
    head_mark_px: int = 35
    # rc13.11.48: the guard spot is reached within home_px; a walk back that left us standing still home_settle_sec within
    # home_settle_px of it (162234 t 17.4: the click 34 px off landed on our own sprite, 15.8 s standing) = here is the spot
    home_px: int = 30
    home_settle_sec: float = 1.0
    home_settle_px: int = 100
    melee_rev: int = MELEE_REV
    # the lure (melee pull): back for the leader (a fightable monster in its zone / its party bar under this %), who
    # follows on the way home, a trip "works" when a monster from that way enters the zone and dies in
    # pull_success_sec; a monster kind followed < pull_follow_min_pct of 5+ lures is lured no more; walk within
    # lure_aggro_px of the target and stand lure_show_sec before turning home
    pull_abort_on_zone_mob: bool = True
    pull_abort_leader_hp: int = 80
    follow_track_px: int = 40
    pull_success_sec: float = 6.0
    pull_follow_min_pct: int = 20
    lure_aggro_px: int = 80
    lure_show_sec: float = 0.8
    pull_clean_sec: float = 1.0  # rc13.11.35: the zone clean this long before a pull trip (features/melee_guard)
    pull_clean_max_sec: float = 4.0  # rc13.11.47 (B): a trip turned back at once raises pull_clean_sec up to this
    # rc13.11.25 "săn theo bước" (features/pull_trip.Trip(step=True), bow and sword): the whole screen without a
    # monster for STEP_HUNT_WAIT_SEC -> walk step_hunt_steps out (all of it, no fight), back to the leader's ring, then
    # fight what came. Never together with the melee pull / the free hunt (step hunt wins).
    step_hunt: bool = False
    step_hunt_steps: int = 10

    @staticmethod
    def _detect_v15(data):
        """PLAN 0.32: the v14 trio (416 + ROI + 25 s melee) is read back as "not chosen" and reset.

        It cost ~60% of the boxes and held 16 fights of 092741 standing for 25 s; a config saved by v14 carries
        it even on the game PC. Any other value the user typed is kept."""
        size = int(data.get("input_size", 640))
        roi = bool(data.get("detect_roi", False))
        melee = float(data.get("melee_max_sec", 0.0))
        if size == 416 and roi:
            size, roi = 640, False
        # PLAN 1.10: 25.0 was v14's default (reset by 0.32) and 10.0 was v15-v21rc9's - both mean "never
        # chosen", so they read as 0 = the class default. A value typed by hand is kept.
        if melee in (10.0, 25.0):
            melee = 0.0
        return {"input_size": size if size in INPUT_SIZES else 640, "detect_roi": roi,
                "melee_max_sec": 0.0 if not melee else min(120.0, max(5.0, melee))}

    def conf_for(self, map_key):
        """Threshold to pass to detect_centers: 0 (= the map's own conf) unless set for this map."""
        return self.detect_conf if self.detect_conf and self.conf_map == map_key else 0.0

    @staticmethod
    def _ranges_a(data, ranged):
        """Giai đoạn A: move_range / pull_mode from a v21 config (hunt_range: 0 = no limit, 1 = stay put).

        An elf / wizard stands (0) whatever it had; a melee class keeps its range, "stay put" -> 0, "no limit" ->
        MOVE_RANGE_MELEE (it guards the leader now). The gather trips were on by default -> off."""
        if "move_range" in data:
            move = int(data["move_range"])
            if not ranged and move == 5 and int(data.get("move_range_rev", 1)) < MOVE_RANGE_REV:
                move = MOVE_RANGE_MELEE  # rc12.4: the old melee default 5 was too tight
            return move, bool(data.get("pull_mode", False))
        old = int(data.get("hunt_range", 0) or 0)
        move = 0 if ranged or old == 1 else (old or MOVE_RANGE_MELEE)
        return move, False

    @classmethod
    def from_dict(cls, data, ranged=False):
        data = data or {}
        move_range, pull_mode = cls._ranges_a(data, ranged)
        if int(data.get("pull_rev", 0)) < PULL_REV and data.get("home_mode") != "start":
            pull_mode = False  # rc13.5: gather trips off with a leader; switched on again only by hand (warning)
        if int(data.get("melee_rev", 0) or 0) < MELEE_REV:
            old = {"lock_lost_sec": 0.4, "approach_stuck_sec": 0.6, "melee_approach": "walk"}
            data = {k: v for k, v in data.items() if not (k in old and v == old[k])}  # MELEE_REV: old defaults out
        return cls(
            misses_before_wander=max(1, int(data.get("misses_before_wander", 2))),
            max_probe_points=min(MAX_PROBE_POINTS, max(1, int(data.get("max_probe_points", 2)))),
            hover_settle=max(0.0, float(data.get("hover_settle", 0.04))),
            hover_retry=max(0.0, float(data.get("hover_retry", 0.04))),
            hover_reads=max(1, int(data.get("hover_reads", 4))),
            miss_ttl=max(0.0, float(data.get("miss_ttl", 4.0))),
            detect_conf=min(1.0, max(0.0, float(data.get("detect_conf", 0.0)))),
            near_conf=min(1.0, max(0.0, float(data.get("near_conf", 0.1)))),
            conf_map=str(data.get("conf_map", "")),
            # PLAN 0.33: 5 was the v15 default that pinned two cores -> read back as "not chosen".
            detect_fps=min(15, max(1, 2 if int(data.get("detect_fps", 2)) == 5 else int(data.get("detect_fps", 2)))),
            detect_threads=min(8, max(1, int(data.get("detect_threads", 1)))),
            search_threads=min(8, max(1, int(data.get("search_threads", 2)))),
            adaptive_detect=bool(data.get("adaptive_detect", True)),
            search_range=min(SEARCH_RANGE_MAX, max(0, int(data.get("search_range", 0)))),
            move_range=min(MOVE_RANGES[-1], max(0, move_range)),
            leader_stop_px=min(300, max(40, int(data.get("leader_stop_px", 80)))),
            # rc13.11.23: the free hunt and the melee pull trip never run together - the pull wins
            roam=bool(data.get("roam", False)) and not (bool(data.get("melee_pull", False))
                                                        and int(data.get("melee_pull_rev", 0) or 0) >= 1)
            and not bool(data.get("step_hunt", False)),
            pull_mode=pull_mode,
            lure_mobs=min(30, max(1, int(data.get("lure_mobs", 10)))),
            lure_steps=min(15, max(5, int(data.get("lure_steps", 10)))),
            lure_max_sec=min(600.0, max(10.0, float(data.get("lure_max_sec", 60.0)))),
            pull_abort_hp=min(90, max(10, int(data.get("pull_abort_hp", 50)))),
            lure_idle_sec=min(60.0, max(3.0, float(data.get("lure_idle_sec", 8.0)))),
            guard_steps=min(20, max(1, int(data.get("guard_steps", 4)))),
            home_mode="start" if data.get("home_mode") == "start" else "leader",
            step_mm=_step_mm(data.get("step_mm", 0.0)),
            attack_range=min(ATTACK_RANGE_MAX, max(0, int(data.get("attack_range", 0)))),
            # PLAN 1.11: what the "measure the attack range" button really measured, in screen px (0 = never
            # measured). Only shown / recorded - the limit the bot uses is attack_range in steps.
            attack_range_px=max(0, int(data.get("attack_range_px", 0))),
            attack_range_dxy=[int(v) for v in (data.get("attack_range_dxy") or [])][:2],
            reach_sectors={str(k): min(800, max(0, int(v))) for k, v in (data.get("reach_sectors") or {}).items()
                           if str(k) in ("E", "NE", "N", "NW", "W", "SW", "S", "SE")},
            drag_fast=bool(data.get("drag_fast", True)),
            # rc12.3: learning off = no learned reach kept (SKCU724 hunted on a stale 200 px)
            attack_range_px_learned=(max(0, int(data.get("attack_range_px_learned", 0)))
                                     if data.get("learn_reach", False) else 0),
            learn_reach=bool(data.get("learn_reach", False)),
            spell_min_mp_pct=min(100, max(0, int(data.get("spell_min_mp_pct", 70)))),
            lock_keep=min(1, max(-1, int(data.get("lock_keep", -1)))),
            lock_keep_hp=min(90, max(10, int(data.get("lock_keep_hp", 50)))),
            guard_px=min(GUARD_PX_MAX, max(GUARD_PX_MIN, int(data.get("guard_px", 300)))),
            chat_drop_x=min(CHAT_X[1], max(CHAT_X[0], int(data.get("chat_drop_x", CHAT_DROP[0])))),
            chat_drop_y=min(CHAT_Y[1], max(CHAT_Y[0], int(data.get("chat_drop_y", CHAT_DROP[1])))),
            tank_guard_steps=min(40, max(3, int(data.get("tank_guard_steps", 20)))),
            tank_pull_steps=min(50, max(5, int(data.get("tank_pull_steps", 30)))),
            tank_pull=bool(data.get("tank_pull", True)),
            melee_pull=(bool(data.get("melee_pull", False)) and int(data.get("melee_pull_rev", 0) or 0) >= 1
                        and not bool(data.get("step_hunt", False))),
            step_hunt=bool(data.get("step_hunt", False)),
            step_hunt_steps=min(60, max(1, int(data.get("step_hunt_steps", 10)))),
            pull_r_px=min(300, max(50, int(data.get("pull_r_px", 100)))),
            pull_wait_sec=min(60.0, max(1.0, float(data.get("pull_wait_sec", 5.0)))),
            pull_steps=min(60, max(0, int(data.get("pull_steps", 27)))),  # rc13.11.22: 0 = the whole screen
            pull_mobs=min(10, max(1, int(data.get("pull_mobs", 3)))),
            pull_far_sec=min(30.0, max(2.0, float(data.get("pull_far_sec", 8.0)))),
            pull_zone_px=min(1000, max(100, int(data.get("pull_zone_px", 400)))),
            pull_back_px=min(400, max(50, int(data.get("pull_back_px", 150)))),
            pull_burst_pct=min(90, max(5, int(data.get("pull_burst_pct", 30)))),
            pull_min_hp=min(100, max(0, int(data.get("pull_min_hp", 80)))),
            pull_party_hp=min(100, max(0, int(data.get("pull_party_hp", 60)))),
            pull_leash_px=min(2000, max(0, int(data.get("pull_leash_px", 0)))),
            rescue_hp_pct=min(100, max(0, int(data.get("rescue_hp_pct", 40)))),
            guard_side=min(4, max(0, int(data.get("guard_side", 0)))),
            pull_follow_wait_sec=min(10.0, max(0.0, float(data.get("pull_follow_wait_sec", 1.5)))),
            pull_min_gap_px=min(400, max(0, int(data.get("pull_min_gap_px", 60)))),
            pull_empty_stop=min(20, max(1, int(data.get("pull_empty_stop", 4)))),
            pull_pause_sec=min(600.0, max(5.0, float(data.get("pull_pause_sec", 60.0)))),
            pull_view_pct=min(100, max(40, int(data.get("pull_view_pct", 85)))),
            walk_reaim_sec=min(1.5, max(0.2, float(data.get("walk_reaim_sec", 0.4)))),
            walk_wall_penalty=min(30.0, max(0.0, float(data.get("walk_wall_penalty", 6.0)))),
            pull_cluster_px=min(400, max(0, int(data.get("pull_cluster_px", 120)))),
            melee_hard_cap_sec=min(300.0, max(10.0, float(data.get("melee_hard_cap_sec", 40.0)))),
            stop_cancel_walk=bool(data.get("stop_cancel_walk", True)),
            follow_lead_sec=min(3.0, max(0.0, float(data.get("follow_lead_sec", 0.8)))),
            idle_warn_sec=min(120.0, max(3.0, float(data.get("idle_warn_sec", 10.0)))),
            # the old detect_fps is the starting value of the range for a config without one
            detect_fps_min=min(15, max(1, int(data.get("detect_fps_min", data.get("detect_fps", 2) or 2)))),
            detect_fps_max=min(15, max(1, int(data.get("detect_fps_max", max(6, int(data.get("detect_fps", 2) or 2)))))),
            pull_role=data.get("pull_role") if data.get("pull_role") in PULL_ROLES else "rotate",
            pull_jitter_sec=min(10.0, max(0.0, float(data.get("pull_jitter_sec", 2.0)))),
            guard_idle_release_sec=min(30.0, max(0.5, float(data.get("guard_idle_release_sec", 2.0)))),
            leader_move_px=min(400, max(10, int(data.get("leader_move_px", 60)))),
            leader_move_sec=min(5.0, max(0.3, float(data.get("leader_move_sec", 1.0)))),
            pull_abort_leader_steps=min(30.0, max(1.0, float(data.get("pull_abort_leader_steps", 4.0)))),
            leader_smooth_reads=min(9, max(1, int(data.get("leader_smooth_reads", 3)))),
            follow_hyst_px=min(200, max(0, int(data.get("follow_hyst_px", 40)))),
            follow_reclick_px=min(300, max(0, int(data.get("follow_reclick_px", 50)))),
            band_wait_sec=min(30.0, max(0.0, float(data.get("band_wait_sec", 1.5)))),
            lock_keep_near_px=min(600, max(0, int(data.get("lock_keep_near_px", 150)))),
            zone_hold_sec=min(10.0, max(0.0, float(data.get("zone_hold_sec", 1.5)))),
            wall_ban_sec=min(60.0, max(0.0, float(data.get("wall_ban_sec", 3.0)))),
            rehover_max_sec=min(10.0, max(0.2, float(data.get("rehover_max_sec", 1.0)))),
            iso_y_factor=1.0,  # rc13.11.35: always a circle
            zone_exit_margin_px=min(200, max(0, int(data.get("zone_exit_margin_px", 30)))),
            approach_stuck_sec=min(10.0, max(0.2, float(data.get("approach_stuck_sec", 1.5)))),
            next_box_fresh_ms=min(2000, max(0, int(data.get("next_box_fresh_ms", 300)))),
            lock_track_px=min(300, max(10, int(data.get("lock_track_px", 60)))),
            lock_lost_sec=min(5.0, max(0.1, float(data.get("lock_lost_sec", 1.0)))),
            melee_reach_px=min(400, max(40, int(data.get("melee_reach_px", 110)))),
            fight_slow_every=min(10, max(1, int(data.get("fight_slow_every", 3)))),
            pull_room_min_px=min(300, max(0, int(data.get("pull_room_min_px", 60)))),
            near_tie_px=min(200, max(0, int(data.get("near_tie_px", 30)))),
            melee_approach=(data.get("melee_approach") if data.get("melee_approach") in MELEE_APPROACHES else "drag"),
            melee_engage_px=min(200, max(30, int(data.get("melee_engage_px", 70)))),
            drag_direct_px=min(600, max(40, int(data.get("drag_direct_px", 150)))),
            redrag_drift_px=min(300, max(0, int(data.get("redrag_drift_px", 40)))),
            redrag_no_hit_sec=min(30.0, max(0.0, float(data.get("redrag_no_hit_sec", 2.0)))),
            leader_memory_sec=min(15.0, max(0.5, float(data.get("leader_memory_sec", 3.0)))),
            hover_tries=min(5, max(1, int(data.get("hover_tries", 3)))),
            zone_stuck_ban_sec=min(30.0, max(0.0, float(data.get("zone_stuck_ban_sec", 1.5)))),
            pull_out_stuck_sec=min(30.0, max(0.5, float(data.get("pull_out_stuck_sec", 1.5)))),
            leader_feet_dy=min(250, max(40, int(data.get("leader_feet_dy", 105)))),
            guard_miss_ban_max_sec=min(30.0, max(0.5, float(data.get("guard_miss_ban_max_sec", 2.0)))),
            guard_hover_settle_ms=min(300, max(0, int(data.get("guard_hover_settle_ms", 40)))),
            swing_false_pct=min(100, max(10, int(data.get("swing_false_pct", 50)))),
            leader_avoid_px=min(200, max(0, int(data.get("leader_avoid_px", 35)))),
            leader_ring_px=min(400, max(0, int(data.get("leader_ring_px", 80)))),
            pet_skip_sec=min(120.0, max(0.0, float(data.get("pet_skip_sec", 10.0)))),
            mark_n=min(5, max(0, int(data.get("mark_n", 2)))),
            mark_sec=min(2.0, max(0.1, float(data.get("mark_sec", 0.3)))),
            melee_stop_short_px=min(100, max(0, int(data.get("melee_stop_short_px", 30)))),
            walk_reclick_sec=min(2.0, max(0.1, float(data.get("walk_reclick_sec", 0.35)))),
            near_switch_px=min(300, max(0, int(data.get("near_switch_px", 60)))),
            leader_switch_px=min(300, max(0, int(data.get("leader_switch_px", 60)))),
            leader_switch_max=min(5, max(0, int(data.get("leader_switch_max", 1)))),
            detour_r_px=min(400, max(0, int(data.get("detour_r_px", 120)))),
            trap_stuck_n=min(20, max(2, int(data.get("trap_stuck_n", 3)))),
            trap_trail_sec=min(300.0, max(0.0, float(data.get("trap_trail_sec", 30.0)))),
            trap_probe_px=min(400, max(20, int(data.get("trap_probe_px", 80)))),
            trap_escape_max_sec=min(600.0, max(5.0, float(data.get("trap_escape_max_sec", 30.0)))),
            body_hold_sec=min(60.0, max(0.0, float(data.get("body_hold_sec", 3.0)))),
            no_hit_redrag_max=min(10, max(0, int(data.get("no_hit_redrag_max", 2)))),
            no_hit_ban_sec=min(30.0, max(0.0, float(data.get("no_hit_ban_sec", 2.0)))),
            body_margin_px=min(40, max(1, int(data.get("body_margin_px", 8)))),
            hud_top_px=min(960, max(400, int(data.get("hud_top_px", 690)))),
            ground_skip_sec=min(60.0, max(0.0, float(data.get("ground_skip_sec", 3.0)))),
            ground_skip_px=min(200, max(5, int(data.get("ground_skip_px", 30)))),
            bad_spot_sec=min(60.0, max(0.5, float(data.get("bad_spot_sec", 3.0)))),
            bad_spot_max_sec=min(300.0, max(0.5, float(data.get("bad_spot_max_sec", 30.0)))),
            bad_spot_px=min(200, max(5, int(data.get("bad_spot_px", 30)))),
            head_mark_px=min(200, max(0, int(data.get("head_mark_px", 35)))),
            home_px=min(200, max(5, int(data.get("home_px", 30)))),
            home_settle_sec=min(30.0, max(0.0, float(data.get("home_settle_sec", 1.0)))),
            home_settle_px=min(300, max(0, int(data.get("home_settle_px", 100)))),
            melee_rev=MELEE_REV,
            pull_abort_on_zone_mob=bool(data.get("pull_abort_on_zone_mob", True)),
            pull_abort_leader_hp=min(100, max(0, int(data.get("pull_abort_leader_hp", 80)))),
            follow_track_px=min(200, max(5, int(data.get("follow_track_px", 40)))),
            pull_success_sec=min(60.0, max(1.0, float(data.get("pull_success_sec", 6.0)))),
            pull_follow_min_pct=min(100, max(0, int(data.get("pull_follow_min_pct", 20)))),
            lure_aggro_px=min(300, max(20, int(data.get("lure_aggro_px", 80)))),
            lure_show_sec=min(5.0, max(0.0, float(data.get("lure_show_sec", 0.8)))),
            pull_clean_sec=min(30.0, max(0.0, float(data.get("pull_clean_sec", 1.0)))),
            pull_clean_max_sec=min(60.0, max(0.0, float(data.get("pull_clean_max_sec", 4.0)))),
            pull_rev=PULL_REV,
            detect_provider=(data.get("detect_provider") if data.get("detect_provider") in PROVIDERS else "auto"),
            virtual_frame=data.get("virtual_frame") if data.get("virtual_frame") in VIRTUAL_MODES else "auto",
            capture_mode=data.get("capture_mode") if data.get("capture_mode") in CAPTURE_MODES else "auto",
            virtual_upscale=data.get("virtual_upscale") if data.get("virtual_upscale") in UPSCALES else "cubic",
            **cls._detect_v15(data),
        )


@dataclass
class LootSettings:
    """What to do for the drops after each kill (PLAN 1.5, 0.27 / 7).

    mode "auto": the server puts drops straight into the bag ("아데나 (n) 획득: <monster>" in the chat at the kill)
    -> nothing to do (default; the orc server of the game PC). "walk_f4" / "walk_click": drops lie at the corpse ->
    walk there (not farther than max_dist, not behind a wall on the minimap), press ``key`` ``presses`` times or
    click the shining items, then wait up to ``wait`` s for a chat line. ``enabled`` mirrors mode != "auto" for
    configs written before v12 (enabled=True then meant "press F4" -> walk_f4)."""

    enabled: bool = False
    key: str = "F4"
    presses: int = 2
    gap: float = 0.3
    mode: str = "auto"
    max_dist: int = 300  # client px
    wait: float = 2.0

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        enabled = bool(data.get("enabled", False))
        mode = data.get("mode")
        if mode not in LOOT_MODES:
            mode = "walk_f4" if enabled else "auto"
        return cls(
            enabled=mode != "auto",
            key=str(data.get("key", "F4")),
            presses=min(10, max(1, int(data.get("presses", 2)))),
            gap=min(2.0, max(0.05, float(data.get("gap", 0.3)))),
            mode=mode,
            max_dist=min(800, max(50, int(data.get("max_dist", 300)))),
            wait=min(10.0, max(0.0, float(data.get("wait", 2.0)))),
        )


LOOT_MODES = ("auto", "walk_f4", "walk_click")


SUPPORT_TARGETS = ("self", "party", "both", "self_click")  # rc13.11.4: self_click = key + click our own name
SUPPORT_ROLES = ("heal", "buff", "cure")  # rc13.11.8: cure = a poisoned (green) bar
SUPPORT_ORDERS = ("key_click", "click_key")  # rc13.1: the key arms the spell, then a click on the name (customer)
SUPPORT_KINDS = ("heal", "cure", "self", "self_click", "party", "both")  # rc13.11.3: the "Loại" box = (role, target)
SUPPORT_VERSION = 3
# Giai đoạn B/C: the rows of a brand-new config only (rc13.11.3: no names, no pictures - the user names them).
DEFAULT_SUPPORT_SPELLS = (
    ("heal", "", "F2", "F5", "both"),
    ("buff", "", "F1", "F6", "self"),
    ("buff", "", "F2", "F8", "party"),
)


@dataclass
class SupportSpell:
    """One support skill row (Hỗ trợ tab). rc13.11.3: name = free text for the user only (never changes how it is
    pressed / proven); the row is known by (page, key) = ``slot``; icon = an optional picture (the "capture icon"
    button), "" = none; role + target = the "Loại" box (``kind``). repeat_sec = "every (s)": 0 = by HP (role heal: cast when the target's HP% < hp_below), > 0 = on that clock (role
    buff, and only while HP% < hp_below - 100 = always); mp_stop_pct = not cast while OUR MP% is under it."""

    role: str = "buff"
    icon: str = ""
    name: str = ""  # rc13.11.3
    page: str = "F2"
    key: str = ""
    target: str = "party"
    duration: float = 0.0
    learned: float = 0.0  # seconds measured on our own buff column (kept across runs)
    enabled: bool = True
    order: str = "key_click"
    repeat_sec: float = 0.0  # rc13.5: press again this long after the last press (0 = duration / measured)
    mp_need: int = 0  # rc13.10: typed MP cost, 0 = learned (features/mana.py)
    hp_below: int = 100  # rc13.11
    mp_stop_pct: int = 0  # rc13.11

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        repeat = min(7200.0, max(0.0, float(data.get("repeat_sec", 0) or 0)))
        key = str(data.get("key", "")) if str(data.get("key", "")) in HOTKEYS else ""
        # rc13.11.3: the saved role (the "Loại" box); none = the clock decides (rc13.11)
        role = data.get("role") if data.get("role") in SUPPORT_ROLES else ("buff" if repeat else "heal")
        if role != "buff":
            repeat = 0.0  # rc13.11.13: a heal / cure has no clock
        return cls(
            role=role,
            icon=str(data.get("icon", "")),
            name=str(data.get("name", "")),
            page=hotbar_page(data.get("page"), "F2"),
            key=key,
            target=data.get("target") if data.get("target") in SUPPORT_TARGETS else "party",
            duration=min(7200.0, max(0.0, float(data.get("duration", 0) or 0))) if role == "buff" else 0.0,
            learned=min(7200.0, max(0.0, float(data.get("learned", 0) or 0))),
            enabled=bool(data.get("enabled", True)) and bool(key),  # rc13.11: no key = never on
            order=data.get("order") if data.get("order") in SUPPORT_ORDERS else "key_click",
            repeat_sec=repeat,
            mp_need=min(9999, max(0, int(data.get("mp_need", 0) or 0))),
            hp_below=min(100, max(1, int(data.get("hp_below", 100) or 100))),
            mp_stop_pct=min(95, max(0, int(data.get("mp_stop_pct", 0) or 0))),
        )

    @property
    def slot(self):
        """rc13.11.3: what the row IS - timers, pauses, member lists go by it, never by the name."""
        return f"{self.page}:{self.key}"

    @property
    def label(self):
        return self.name or self.icon or self.slot

    @property
    def kind(self):
        return self.role if self.role in ("heal", "cure") else self.target

    @property
    def conflict(self):
        """rc13.11.13: a timed buff with an HP limit (new_4_ps: the heal F1:F5 saved as a party buff, 1300 s, HP < 70 =
        one heal per member, then nothing for 21 min). Never changed by itself: the user picks the type again."""
        return self.role == "buff" and bool(self.repeat_sec or self.duration) and self.hp_below < 100

    @property
    def is_self(self):
        """rc13.11.4: a row for us only ("self" key only / "self_click" key + our name)."""
        return self.target in ("self", "self_click")

    def refs(self):
        """What a member's buff entry may hold for this row: the slot (rc13.11.3), or the old name (tests / v2)."""
        return {self.slot, self.name or self.icon} - {""}


@dataclass
class SupportMember:
    """rc13.1: one party member's own buff list, kept by the picture of the NAME (vision.party_bars.name_sig),
    so a member keeps it when the party rows move. sig "self" = us (row 1). heal_pct 0 = the skill's hp_below.
    rc13.11: buffs = [[icon, every_s, hp_below], ...] in order = the ONLY skills cast on this member (empty = every
    party / both skill of the table); every_s / hp_below 0 = the skill's own value.
    rc13.11.32: a skill some member lists is for those members only (empty list = the shared skills nobody lists);
    heal_pct only RAISES a heal row's limit (max of the two)."""

    sig: str = ""
    name: str = ""  # what the user typed (no OCR of the Korean name)
    heal_pct: int = 0
    buffs: list = field(default_factory=list)
    # rc13.11.32: "no shared party skills" - a member without its own list gets no timed party buff (heals still
    # reach it). Replaces rc13.11.15's "only" (any ticked = the shared buffs reach only those), converted on load.
    no_shared: bool = False

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(sig=str(data.get("sig", "")), name=str(data.get("name", "")),
                   heal_pct=min(95, max(0, int(data.get("heal_pct", 0) or 0))),
                   no_shared=bool(data.get("no_shared", False)),
                   buffs=[[str(b[0]), max(0.0, float(b[1] or 0)), min(100, max(0, int(b[2] or 0)))]
                          for b in data.get("buffs") or [] if isinstance(b, (list, tuple)) and len(b) == 3])

    def entry(self, spell):
        """rc13.11: [slot, every_s, hp_below] of this member for a skill (a SupportSpell or the entry's text), None =
        not listed."""
        refs = {spell} if isinstance(spell, str) else spell.refs()
        return next((b for b in self.buffs if b[0] in refs), None)

    def every(self, spell):
        """rc13.5: this member's own repeat (s) for a spell, 0 = none."""
        b = self.entry(spell)
        return float(b[1]) if b else 0.0


def _members_v32(raw):
    """rc13.11.32: the old "buff only the ticked" box (any ticked = the shared timed buffs reach only those) becomes
    no_shared on every member that was NOT ticked - the same people get the same buffs."""
    raw = [d for d in raw or [] if isinstance(d, dict)]
    out = [SupportMember.from_dict(d) for d in raw]
    if any(d.get("only") for d in raw) and not any("no_shared" in d for d in raw):
        for d, m in zip(raw, out):
            m.no_shared = m.sig != "self" and not d.get("only")
    return out


def _default_support_spells():
    return [SupportSpell(role=r, name=i, page=p, key=k, target=t, enabled=False,
                         repeat_sec=0.0 if r == "heal" else DEFAULT_SUPPORT_EVERY,
                         hp_below=70 if r == "heal" else 100, mp_stop_pct=0 if r == "heal" else 30)
            for r, i, p, k, t in DEFAULT_SUPPORT_SPELLS]


DEFAULT_SUPPORT_EVERY = 120.0  # rc13.11: a buff migrated without any time / a new default row


def _support_v3(data):
    """rc13.11.3: v2 -> v3, keys / pages / times untouched: the old picture name becomes the free name (no picture -
    proof never comes from a bundled icon by name), the role stays the saved one (rc13.11.13; none = the clock), a member's entries point
    at the row's slot."""
    spells, slot_of = [], {}
    for d in data.get("spells") or []:
        d = dict(d or {})
        d["name"] = d.get("name") or d.get("icon", "")
        d["icon"] = ""
        if d.get("role") not in SUPPORT_ROLES:
            d["role"] = "buff" if float(d.get("repeat_sec", 0) or 0) else "heal"
        if d["name"] and d.get("key"):
            slot_of.setdefault(d["name"], f"{hotbar_page(d.get('page'), 'F2')}:{d['key']}")
        spells.append(d)
    members = []
    for m in data.get("members") or []:
        m = dict(m or {})
        m["buffs"] = [[slot_of.get(str(b[0]), b[0])] + list(b[1:]) for b in m.get("buffs") or []
                      if isinstance(b, (list, tuple))]
        members.append(m)
    return dict(data, spells=spells, members=members, version=SUPPORT_VERSION)


def migrate_support_v1(data):
    """rc13.11: a v1 Support config (role / duration / learned / repeat, one heal % and "MP % under = heals only")
    -> v2 rows (every s / HP below % / stop under MP %) and member lists [icon, every_s, hp_below]. -> (data, notes)."""
    notes = []
    heal_pct = int(data.get("heal_pct", 70) or 70)
    mp_low = int(data.get("mp_low_pct", 60) if data.get("mp_low_pct") is not None else 60)
    spells = []
    for d in data.get("spells") or []:
        d = dict(d or {})
        if d.get("role") == "heal":
            d.update(repeat_sec=0.0, hp_below=heal_pct, mp_stop_pct=0)
        else:
            every = float(d.get("repeat_sec") or d.get("duration") or d.get("learned") or 0)
            if not every and d.get("enabled", True) and d.get("key"):
                d["enabled"] = False  # rc13.11.3: no time of the user's = no guess turned on (red line)
                d["unsure"] = True
            d.update(repeat_sec=every or DEFAULT_SUPPORT_EVERY, hp_below=100, mp_stop_pct=mp_low)
        spells.append(d)
        notes.append(f"{d.get('page', 'F2')}-{d.get('key') or '?'} {d.get('name') or d.get('icon') or '?'} "
                     f"{d.get('role', 'buff')} -> every {d['repeat_sec']:.0f}s, HP < {d['hp_below']}%, "
                     f"stop MP < {d['mp_stop_pct']}%"
                     + ("" if d.get("key") else " (NO KEY: off)") + (" (NO TIME: OFF, check it)" if d.pop("unsure", 0)
                                                                    else ""))
    members = []
    for m in data.get("members") or []:
        m = dict(m or {})
        m["buffs"] = [[str(b[0]), float(b[2]) if len(b) > 2 else 0.0, 0]
                      for b in m.get("buffs") or [] if isinstance(b, (list, tuple)) and len(b) >= 2 and b[1]]
        members.append(m)
    return dict(data, spells=spells, members=members, version=2), notes


@dataclass
class SupportSettings:
    """Giai đoạn B/C: a wizard stands still and heals / buffs the party (list order = priority)."""

    enabled: bool = True  # only a wizard reads it
    heal_pct: int = 70  # rc13.11: v1 only (migrated into the heal rows' hp_below)
    mp_low_pct: int = 30  # rc13.11: v1 only (migrated into the buff rows' mp_stop_pct)
    danger_pct: int = 50  # rc13.11: a member under this = heal before anything; above it buffs get their turn
    buff_between_sec: int = 5  # rc13.11.19: a due buff that waited this long goes between two heals (0 = never)
    heal_miss_warn_sec: float = 3.0  # rc13.11.32: a member under its heal limit this long unhealed = event heal_missed
    buff_dead_retry_sec: float = 5.0  # rc13.11.32: a buff press that did nothing: that member again after this long
    buff_max_wait_sec: float = 8.0  # rc13.11.32: a due buff held back by heals this long goes between two (0 = never)
    version: int = SUPPORT_VERSION
    refresh_sec: float = 10.0  # a party buff with less than this left is cast again
    attack_idle: bool = False  # nothing to do -> shoot monsters in reach like an elf
    return_page: str = "F2"
    spells: list = field(default_factory=_default_support_spells)
    members: list = field(default_factory=list)  # rc13.1: SupportMember per name

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        notes = None
        if isinstance(data.get("spells"), list) and int(data.get("version", 1) or 1) < 2:
            data, notes = migrate_support_v1(data)
        if isinstance(data.get("spells"), list) and int(data.get("version", 1) or 1) < SUPPORT_VERSION:
            data = _support_v3(data)
        spells = data.get("spells")
        out = cls(
            enabled=bool(data.get("enabled", True)),
            heal_pct=min(95, max(5, int(data.get("heal_pct", 70)))),
            mp_low_pct=min(90, max(0, int(data.get("mp_low_pct", 30)))),
            refresh_sec=min(120.0, max(0.0, float(data.get("refresh_sec", 10.0)))),
            attack_idle=bool(data.get("attack_idle", False)),
            return_page=hotbar_page(data.get("return_page"), "F2"),
            spells=[SupportSpell.from_dict(d) for d in spells] if isinstance(spells, list) else
            _default_support_spells(),
            members=_members_v32(data.get("members")),
            danger_pct=min(95, max(0, int(data.get("danger_pct", 50)))),
            buff_between_sec=min(600, max(0, int(data.get("buff_between_sec", 5)))),
            heal_miss_warn_sec=min(60.0, max(0.0, float(data.get("heal_miss_warn_sec", 3.0)))),
            buff_dead_retry_sec=min(120.0, max(1.0, float(data.get("buff_dead_retry_sec", 5.0)))),
            buff_max_wait_sec=min(600.0, max(0.0, float(data.get("buff_max_wait_sec", 8.0)))),
        )
        out.migrated = notes  # rc13.11: not saved - the Support tab's green line + the session log (None = no)
        return out

    def member_label(self, m):
        """rc13.11.32: a member as the Support tab shows it - its typed name, else "#N" (its place in the member list;
        the old sig[:8] read "00000000" for everybody)."""
        if m.name:
            return m.name
        others = [x for x in self.members if x.sig != "self"]
        return f"#{next((i for i, x in enumerate(others, 1) if x is m), 0)}"


OLD_DEFAULT_MAX_FRAMES = 600
MIN_FRAMES = 100  # rc13.7: mSKCU724 had 10 saved = 10-30 s recordings; anything under this is "automatic"


def _max_frames(value):
    """0 = automatic; the old default 600 (v3-v8 configs) and a cap under MIN_FRAMES also become automatic."""
    value = max(0, int(value))
    return 0 if value == OLD_DEFAULT_MAX_FRAMES or value < MIN_FRAMES else value


@dataclass
class RecordSettings:
    """Field data recording on the game PC (PLAN 0.6) + remote-safe stop (PLAN 0.7)."""

    while_hunting: bool = False
    interval_sec: float = 3.0
    # 0 = automatic (PLAN 0.19): auto_stop_min * 60 / interval regular frames, so the cap never ends a
    # recording before the timer (event frames do not count). 600 was the old default and stopped at 10 min.
    max_frames: int = 0
    real_map: str = ""  # where the player really is (Korean name); independent of the model
    no_model: bool = False  # observe mode: frames + cursor only, no YOLOX
    grid_scan: bool = False  # hunt mode: hover a grid when YOLOX finds nothing (labels only, no click)
    grid_step: int = 40
    grid_radius: int = 200
    # Applies to hunting and observing, recording or not (PLAN 0.7). 0 = off = hunt 24/7 (PLAN 0.38 default).
    auto_stop_min: int = 0
    stop_key: str = "Pause"
    # PLAN 0.38: records/ never grows past this; the oldest recordings go first (a long run rotates its
    # recording into a new folder every recorder.ROTATE_SEC).
    max_gb: float = 5.0
    draw_zone: bool = True  # rc13.11.30 F5: a guarding sword saves zone/f_*_zone.jpg with the zone drawn (f_*.jpg stays clean)
    # rc13.11.30: every hunt writes events.jsonl + summary.json + meta.json (no picture) even with while_hunting off;
    # such light records (no f_*.jpg) older than light_keep_days or past light_keep_mb in all are deleted
    light_keep_days: int = 7
    light_keep_mb: int = 200

    def frame_cap(self):
        """Regular frames before the RECORDING stops (PLAN 0.38: a hunt goes on without it). None = no cap."""
        if self.max_frames > 0:
            return self.max_frames
        if self.auto_stop_min > 0:
            return max(1, math.ceil(self.auto_stop_min * 60 / self.interval_sec))
        return None

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            while_hunting=bool(data.get("while_hunting", False)),
            interval_sec=max(0.5, float(data.get("interval_sec", 3.0))),
            max_frames=_max_frames(data.get("max_frames", 0)),
            real_map=str(data.get("real_map", "")).strip(),
            no_model=bool(data.get("no_model", False)),
            grid_scan=bool(data.get("grid_scan", False)),
            grid_step=min(200, max(10, int(data.get("grid_step", 40)))),
            grid_radius=min(600, max(40, int(data.get("grid_radius", 200)))),
            auto_stop_min=min(600, max(0, int(data.get("auto_stop_min", 0)))),
            stop_key=str(data.get("stop_key", "Pause")) if data.get("stop_key") in STOP_KEYS else "Pause",
            max_gb=min(500.0, max(0.5, float(data.get("max_gb", 5.0)))),
            draw_zone=bool(data.get("draw_zone", True)),
            light_keep_days=min(365, max(1, int(data.get("light_keep_days", 7)))),
            light_keep_mb=min(10000, max(10, int(data.get("light_keep_mb", 200)))),
        )


# Second stop key (PLAN 0.7). F5-F12 are excluded: the bot presses them itself.
STOP_KEYS = {"Pause": 0x13, "ScrollLock": 0x91, "Insert": 0x2D}
# Hunting grounds offered in the record panel (typing another name is allowed).
REAL_MAPS = ("오염된 축복의 땅", "풍룡의 상흔", "버림받은자들의 땅", "타락한자의 땅 정령방", "오만의탑")


@dataclass
class AccountSettings:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "Account 1"
    window_title: str = ""
    # rc13.11.49 (bước 2): the login e-mail read from the game window title ("Login [x@y]") - the account's settings
    # follow it, not the hwnd (a new one every time the game opens)
    login_email: str = ""
    character_class: str = characters.DEFAULT_CLASS_KEY
    hunt_map: str = hunt_maps.DEFAULT_MAP_KEY
    cursor_hashes: dict = field(default_factory=lambda: {k: "" for k in CURSOR_KINDS})
    health: HealthSettings = field(default_factory=HealthSettings)
    scan: ScanSettings = field(default_factory=ScanSettings)
    loot: LootSettings = field(default_factory=LootSettings)
    record: RecordSettings = field(default_factory=RecordSettings)
    attack_skills: dict = field(default_factory=_empty_attack_map)
    buff_skills: dict = field(default_factory=_empty_buff_map)
    utility_skills: dict = field(default_factory=_empty_utility_map)
    buff_vision: dict = field(default_factory=dict)
    cursor_keys: dict = field(default_factory=lambda: dict(DEFAULT_CURSOR_KEYS))
    cast_order: str = CAST_ORDERS[0]  # PLAN 1.6
    # PLAN 0.35: the game PC measured the aiming ellipse appearing a good second after the slot key (v16
    # waited 0.3 s and threw every cast away). Seconds to keep polling the cursor before clicking anyway.
    aim_wait_sec: float = 1.8
    # PLAN 0.34: page to go back to when a fight ends (the page with heal / potions). "" = stay where we are.
    home_page: str = HOTBAR_PAGES[0]
    support: SupportSettings = field(default_factory=SupportSettings)  # Giai đoạn B/C (wizard)
    # rc13.5: which attack picture is the sword (melee) and which the arrow (bow): {aHash: "sword" | "bow"}
    weapon_cursors: dict = field(default_factory=dict)
    # rc13.10: MP each spell slot "page:key" costs, learned in the hunt (features/mana.py)
    spell_mp: dict = field(default_factory=dict)
    # rc13.6: the weapon held - "bow" (stand and shoot) / "sword" (melee); "" = the class default (elf bow, else sword)
    weapon: str = ""

    def __post_init__(self):
        for kind in CURSOR_KINDS:
            self.cursor_hashes.setdefault(kind, "")
        self.hunt_map = hunt_maps.get(self.hunt_map).key
        self.ensure_skill_maps()
        self.enforce_skill_exclusivity()

    @property
    def character(self):
        """The class, with the combat style of the weapon picked on the Main tab (rc13.6; the wizard keeps its own)."""
        c = characters.get(self.character_class)
        if self.weapon in WEAPONS and c.key != "wizard":
            from dataclasses import replace
            from ..characters.base import CombatStyle
            bow = self.weapon == "bow"
            if (c.style != CombatStyle.MELEE) != bow:
                c = replace(c, style=CombatStyle.HYBRID if bow else CombatStyle.MELEE,
                            attack_range=characters.get("elf").attack_range if bow else 1)
        return c

    def weapon_kind(self):
        """rc13.6: "bow" / "sword" (None for the wizard: spells)."""
        if self.character_class == "wizard":
            return None
        return self.weapon if self.weapon in WEAPONS else ("bow" if self.character_class == "elf" else "sword")

    def melee_cap(self):
        """PLAN 1.10: seconds one fight may last - scan.melee_max_sec, or the class default when it is 0."""
        return self.scan.melee_max_sec or self.character.melee_max_sec

    def attack_steps(self):
        """PLAN 1.10: steps this character hits from by hand - scan.attack_range, or the class default."""
        return self.scan.attack_range or self.character.attack_range or 1

    def lock_keep_on(self):
        """rc13.2: keep the lock until it dies - scan.lock_keep, or the class default. rc13.5: every class that
        attacks by hand (prince / knight / elf), not the wizard (034542: 17 switches, 7 kills)."""
        if self.scan.lock_keep >= 0:
            return bool(self.scan.lock_keep)
        return self.character_class != "wizard"

    def ensure_skill_maps(self):
        for key in HOTKEYS:
            if key not in self.attack_skills:
                self.attack_skills[key] = AttackSkillSetting()
            if key not in self.buff_skills:
                self.buff_skills[key] = BuffSkillSetting()
            if key not in self.utility_skills:
                self.utility_skills[key] = AttackSkillSetting()

    def attack(self, key):
        self.ensure_skill_maps()
        return self.attack_skills[key]

    def buff(self, key):
        self.ensure_skill_maps()
        return self.buff_skills[key]

    def support_keys(self):
        """rc13.11.1: the (page, key) slots the Support table presses (a wizard with support on) - the old Buff tab
        leaves them alone (035730: both pressed F1-F6 / F1-F10, timers and MP samples mixed)."""
        if not self.buffs_in_support():
            return set()
        return {(s.page, s.key) for s in self.support.spells if s.enabled and s.key}

    def support_conflicts(self):
        """rc13.11.13: the Support rows that look like a heal saved as a timed buff (SupportSpell.conflict)."""
        return [s for s in self.support.spells if s.enabled and s.key and s.conflict] if self.buffs_in_support() else []

    def buffs_in_support(self):
        """rc13.11.12: a wizard with support on runs the Buff tab rows in the Support queue (one scheduler)."""
        return self.character_class == "wizard" and self.support.enabled

    def utility(self, key):
        self.ensure_skill_maps()
        return self.utility_skills[key]

    def clear_attack(self, key):
        self.attack(key).enabled = False

    def clear_buff(self, key):
        self.buff(key).enabled = False

    def clear_utility(self, key):
        self.utility(key).enabled = False

    def enforce_skill_exclusivity(self):
        """One hotbar SLOT may only be enabled in one of attack / buff / utility.

        PLAN 0.34: a slot is (page, key), so F5 on page F1 (heal) and F5 on page F2 (a spell) live side by side.
        Priority when conflicts exist: buff keeps, then utility, attack cleared.
        """
        for key in HOTKEYS:
            self.ensure_skill_maps()
            enabled = [
                name
                for name, mapping in (
                    ("buff", self.buff_skills),
                    ("utility", self.utility_skills),
                    ("attack", self.attack_skills),
                )
                if mapping[key].enabled
            ]
            pages = {
                name: mapping[key].page
                for name, mapping in (("buff", self.buff_skills), ("utility", self.utility_skills),
                                      ("attack", self.attack_skills))
            }
            enabled = [name for name in enabled if sum(pages[n] == pages[name] for n in enabled) > 1]
            if len(enabled) <= 1:
                continue
            keep = enabled[0]
            if keep != "attack":
                self.attack_skills[key].enabled = False
            if keep != "utility":
                self.utility_skills[key].enabled = False
            if keep != "buff":
                self.buff_skills[key].enabled = False

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "window_title": self.window_title,
            "login_email": self.login_email,
            "character_class": self.character_class,
            "hunt_map": self.hunt_map,
            "cursor_hashes": dict(self.cursor_hashes),
            "health": asdict(self.health),
            # PLAN 1.12: step_mm 0 = the default, not written (only a measured step is saved)
            "scan": {k: v for k, v in asdict(self.scan).items() if k != "step_mm" or v},
            "loot": asdict(self.loot),
            "record": asdict(self.record),
            "attack_skills": {k: asdict(v) for k, v in self.attack_skills.items()},
            "buff_skills": {k: asdict(v) for k, v in self.buff_skills.items()},
            "utility_skills": {k: asdict(v) for k, v in self.utility_skills.items()},
            "buff_vision": dict(self.buff_vision),
            "cursor_keys": dict(self.cursor_keys),
            "cast_order": self.cast_order,
            "aim_wait_sec": self.aim_wait_sec,
            "home_page": self.home_page,
            "support": asdict(self.support),
            "weapon_cursors": dict(self.weapon_cursors),
            "spell_mp": dict(self.spell_mp),
            "weapon": self.weapon,
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        hashes = {}
        for raw_key, value in (data.get("cursor_hashes") or {}).items():
            hashes[LEGACY_CURSOR_ALIASES.get(raw_key, raw_key)] = value or ""

        if data.get("attack_skills") or data.get("buff_skills") or data.get("utility_skills"):
            attack_skills = {
                k: AttackSkillSetting.from_dict(v)
                for k, v in (data.get("attack_skills") or {}).items()
                if k in HOTKEYS
            }
            stop = 0 if str(data.get("character_class", "")) == "wizard" else BUFF_MP_STOP_HAND
            buff_skills = {
                k: BuffSkillSetting.from_dict(v, stop)
                for k, v in (data.get("buff_skills") or {}).items()
                if k in HOTKEYS
            }
            utility_skills = {
                k: AttackSkillSetting.from_dict(v)
                for k, v in (data.get("utility_skills") or {}).items()
                if k in HOTKEYS
            }
        elif data.get("skills"):
            attack_skills, buff_skills = migrate_legacy_skills(data.get("skills"))
            utility_skills = _empty_utility_map()
        else:
            attack_skills = _empty_attack_map()
            buff_skills = _empty_buff_map()
            utility_skills = _empty_utility_map()

        hunt_map = hunt_maps.get(data.get("hunt_map")).key

        account = cls(
            id=str(data.get("id") or uuid.uuid4().hex[:8]),
            name=str(data.get("name", "Account 1")),
            window_title=str(data.get("window_title", "")),
            login_email=str(data.get("login_email", "") or "").strip().lower(),
            character_class=str(data.get("character_class", characters.DEFAULT_CLASS_KEY)),
            hunt_map=hunt_map,
            cursor_hashes=hashes,
            health=HealthSettings.from_dict(data.get("health")),
            scan=ScanSettings.from_dict(data.get("scan"), ranged=_ranged(data.get("character_class"))),
            loot=LootSettings.from_dict(data.get("loot")),
            record=RecordSettings.from_dict(data.get("record")),
            attack_skills=attack_skills,
            buff_skills=buff_skills,
            utility_skills=utility_skills,
            buff_vision=dict(data.get("buff_vision") or {}),
            cursor_keys={k: str((data.get("cursor_keys") or {}).get(k) or v) for k, v in DEFAULT_CURSOR_KEYS.items()},
            cast_order=(str(data.get("cast_order", "")) if str(data.get("cast_order", "")) in CAST_ORDERS
                        else CAST_ORDERS[0]),
            aim_wait_sec=max(0.0, min(5.0, float(data.get("aim_wait_sec", 1.8) or 0.0))),
            home_page=("" if data.get("home_page") == "" else hotbar_page(data.get("home_page"))),
            support=SupportSettings.from_dict(data.get("support")),
            weapon_cursors={str(k): v for k, v in (data.get("weapon_cursors") or {}).items() if v in WEAPONS},
            spell_mp={str(k): int(v) for k, v in (data.get("spell_mp") or {}).items()
                      if isinstance(v, (int, float)) and 0 < v < 10000},
            weapon=str(data.get("weapon") or "") if data.get("weapon") in WEAPONS else "",
        )
        if data.get("hunt_map") in hunt_maps.BLOCKED:
            account.map_blocked = data["hunt_map"]  # rc13.6: loaded as the ground's default model (red line)
        return account


def _ranged(class_key):
    from ..characters.base import CombatStyle
    return characters.get(class_key or characters.DEFAULT_CLASS_KEY).style != CombatStyle.MELEE


UI_TABS = ("main", "hunt", "heal", "skills", "support", "cursor", "data", "stats")  # v21 "stats", B/C "support"
RUN_MODES = ("hunt", "observe")


@dataclass
class UiSettings:
    """Window state (UI v7): open tab, geometry "WxH+X+Y", always-on-top, Start button mode."""

    tab: str = "main"
    geometry: str = ""
    topmost: bool = False
    mode: str = "hunt"

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            tab=data.get("tab") if data.get("tab") in UI_TABS else "main",
            geometry=str(data.get("geometry") or ""),
            topmost=bool(data.get("topmost", False)),
            mode=data.get("mode") if data.get("mode") in RUN_MODES else "hunt",
        )


@dataclass
class InputSettings:
    """rc13.11.49: how the accounts share ONE mouse / keyboard (control.arbiter) - app-wide, there is one mouse."""

    lease_ms: int = 30  # after an op the account keeps the mouse this long (a hover and its cursor read stay together)
    turn_max_ms: int = 250  # ... at most this long in a row while another account waits
    hold_warn_ms: int = 1000  # one op holding the mouse longer = event input_hold_long
    # a hover / cursor read on the other account's turn also brings its window to the front (off: only keys / clicks do;
    # turn on if the game shows no attack cursor over a window that is not in front)
    activate_hover: bool = False

    def arbiter_args(self):
        return {"lease_sec": max(0, self.lease_ms) / 1000.0, "turn_max_sec": max(10, self.turn_max_ms) / 1000.0,
                "hold_warn_sec": max(50, self.hold_warn_ms) / 1000.0, "activate_hover": bool(self.activate_hover)}

    @classmethod
    def from_dict(cls, data):
        data = data or {}

        def num(key, lo, hi, default):
            try:
                return int(min(hi, max(lo, int(data.get(key, default)))))
            except (TypeError, ValueError):
                return default
        return cls(lease_ms=num("lease_ms", 0, 500, 30), turn_max_ms=num("turn_max_ms", 10, 3000, 250),
                   hold_warn_ms=num("hold_warn_ms", 50, 20000, 1000),
                   activate_hover=bool(data.get("activate_hover", False)))


@dataclass
class ArrangeSettings:
    """rc13.11.49 "Xếp 2 cửa sổ": two clients side by side, the tool in the strip under them (app-wide)."""

    client_w: int = 956
    client_h: int = 717
    left: int = 0  # screen x of account 1's client
    top: int = -1  # screen y of the clients; -1 = right under the work area's top + the title bar
    gap: int = 8  # px between the two clients (the windows' invisible resize borders must not reach the other client)

    @classmethod
    def from_dict(cls, data):
        data = data or {}

        def num(key, lo, hi, default):
            try:
                return int(min(hi, max(lo, int(data.get(key, default)))))
            except (TypeError, ValueError):
                return default
        return cls(client_w=num("client_w", 320, 3840, 956), client_h=num("client_h", 240, 2160, 717),
                   left=num("left", -4000, 8000, 0), top=num("top", -1, 4000, -1), gap=num("gap", 0, 400, 8))


@dataclass
class AppSettings:
    lang: str = "ko"
    accounts: list = field(default_factory=list)
    ui: UiSettings = field(default_factory=UiSettings)
    # rc13.11.49: app-wide (one mouse, one screen) - everything else lives in each AccountSettings
    input: InputSettings = field(default_factory=InputSettings)
    arrange: ArrangeSettings = field(default_factory=ArrangeSettings)
    multi: bool = False  # several account tabs (bước 2); off = the one-account UI of rc13.11.48

    def __post_init__(self):
        if not self.accounts:
            self.accounts = [AccountSettings()]

    def find(self, account_id):
        for account in self.accounts:
            if account.id == account_id:
                return account
        return None

    def add_account(self, name=None, copy_from=None):
        """rc13.11.49: a new account starts as a copy of ``copy_from`` (the first account by default) - its own id,
        name, no window / e-mail; the user changes what differs."""
        src = copy_from if copy_from is not None else (self.accounts[0] if self.accounts else None)
        name = name or f"Account {len(self.accounts) + 1}"
        if src is None:
            account = AccountSettings(name=name)
        else:
            data = src.to_dict()
            data.update(id=uuid.uuid4().hex[:8], name=name, window_title="", login_email="")
            account = AccountSettings.from_dict(data)
        self.accounts.append(account)
        return account

    def by_email(self, email):
        email = (email or "").strip().lower()
        return next((a for a in self.accounts if email and a.login_email == email), None)

    def remove_account(self, account_id):
        if len(self.accounts) <= 1:
            return False
        self.accounts = [a for a in self.accounts if a.id != account_id]
        return True

    def to_dict(self):
        return {
            "version": 3,
            "lang": self.lang,
            "ui": asdict(self.ui),
            "input": asdict(self.input),
            "arrange": asdict(self.arrange),
            "multi": self.multi,
            "accounts": [a.to_dict() for a in self.accounts],
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        accounts = [AccountSettings.from_dict(a) for a in (data.get("accounts") or [])]
        lang = data.get("lang") if data.get("lang") in ("ko", "en", "vi") else "ko"
        return cls(lang=lang, accounts=accounts, ui=UiSettings.from_dict(data.get("ui")),
                   input=InputSettings.from_dict(data.get("input")), arrange=ArrangeSettings.from_dict(data.get("arrange")),
                   multi=bool(data.get("multi", False)))
