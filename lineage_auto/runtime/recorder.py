"""Field data recorder (PLAN 0.6): frames + detections (+ hover results) on the game PC.

Layout of one recording, ``records/<YYYYmmdd_HHMMSS>_<mode>/``:
  meta.json      map, threshold, scan settings, window size, mode
  f_00001.jpg    raw client frames (full size), at most one per ``interval``
  frames.jsonl   one line per saved frame: file, t, char, hits, detect_ms, brightness, night, scan,
                 real_map, and (observe) mouse/cursor/hash/md5 of the player's cursor, hp/mp [cur, max],
                 event (corpse / hp0 / kill:<name>), monster_name/monster_class/name_score (name over the
                 monster under an attack cursor, PLAN 0.16), kills (new "아데나 획득" chat lines)
  names/f_xxxxx.png  observe: crop of that monster name (zones with a catalog + name pictures)
  hovers.jsonl   hunt mode: one line per hover: t, scan, frame, point, cursor kind, src (probe/grid), hash
  events.jsonl   hunt mode (PLAN 0.27): t, kind (fight_end / wander / loot), scan, frame + kind's fields
  cursors/<hash>.png  picture of each distinct cursor seen (first time only, PLAN 0.11)
  summary.json   counters and timing averages, written on close
Hovers are free labels: "attack" = real monster, anything else = false detection.
"""

import json
import math
import platform
import os
import shutil
import time
from dataclasses import asdict

import cv2

from .. import BUILD, app_paths, hunt_maps, monsters
from . import hunt_metrics
from ..vision import capture, drift, minimap, yolox_mobs
from ..vision.name_reader import NIGHT_BRIGHTNESS
from ..winapi.cursor import CursorProbe, image_print, save_png

RECORDS_DIR = "records"
JPEG_QUALITY = 92
# 2 = exact-MD5 / nearest-aHash classifier (PLAN 0.11). Older recordings' cursor labels are not trusted.
CURSOR_CLASSIFIER = 2
# PLAN 0.38 (24/7 runs): a long recording is split into one folder per ROTATE_SEC, and records/ is kept under
# RecordSettings.max_gb by deleting the oldest recordings.
SUMMARY_SEC = 60.0  # rc13.10.1: a partial summary.json this often (session._recording_tick)
STORM_RATE = 20  # rc13.10.1: one event kind more often than this per second = a stuck loop (session._storm_check)
SAMPLE_MAX = 4000  # rc13.11.33 A1: values kept per sample name (a 2 h hunt of fight beats is more: the newest win)
ROTATE_SEC = 15 * 60


def draw_zone(frame_bgr, zone, hits):
    """rc13.11.30 F5: a COPY of the frame with the guard zone (circle R round the leader's feet), the stop ring (dashed,
    round the crown), every monster's feet (green in the zone, red out), the lock's box and a line of text."""
    img = frame_bgr.copy()
    c = (int(round(zone["c"][0])), int(round(zone["c"][1])))
    r = int(round(zone["r"]))
    ky = float(zone.get("ky") or 1.0)  # rc13.11.33: the zone is an ellipse (r across, r / iso_y_factor up-down)
    cv2.ellipse(img, c, (r, int(round(r / ky))), 0, 0, 360, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.drawMarker(img, c, (0, 255, 255), cv2.MARKER_CROSS, 12, 1)
    crown = zone.get("crown")
    if crown and zone.get("stop"):
        for a in range(0, 360, 20):  # dashed: 10 deg drawn, 10 deg not
            cv2.ellipse(img, (int(crown[0]), int(crown[1])), (int(zone["stop"]), int(zone["stop"])), 0, a, a + 10,
                        (255, 200, 0), 1, cv2.LINE_AA)
    dy = zone.get("foot_dy") or 0
    # rc13.11.32: "mobs" = [foot x, foot y, in the zone] as the decision saw them (box bottom feet + zone_hold_sec);
    # older records: the frame's hits + foot_dy
    mobs = zone.get("mobs")
    if mobs is None:
        mobs = [(x, y + dy, math.hypot(x - zone["c"][0], (y + dy - zone["c"][1]) * ky) <= zone["r"]) for x, y in hits or ()]
    for x, y, inside in mobs:
        cv2.circle(img, (int(round(x)), int(round(y))), 4, (0, 200, 0) if inside else (0, 0, 255), -1)
    lock = zone.get("lock")
    text = f"R {r}px  guard {'on' if zone.get('guard') else 'off'}"
    if lock:
        cv2.rectangle(img, (int(lock[0]) - 30, int(lock[1]) - 40), (int(lock[0]) + 30, int(lock[1]) + 40), (255, 0, 255), 1)
        text += f"  lock-leader {math.hypot(lock[0] - zone['c'][0], (lock[1] + dy - zone['c'][1]) * ky):.0f}px"
    view = zone.get("view")  # rc13.11.30 (13): the leader's screen x pull_view_pct round its feet
    if view:
        cv2.rectangle(img, (c[0] - view[0], c[1] - view[1]), (c[0] + view[0], c[1] + view[2]), (200, 200, 200), 1)
    tgt = zone.get("pull_target")
    if tgt:
        cv2.drawMarker(img, (int(tgt[0]), int(tgt[1])), (255, 0, 255), cv2.MARKER_TILTED_CROSS, 18, 2)
    for p in zone.get("on_player") or ():  # rc13.11.41 Q: a zone box on a person's body, hovered to decide
        cv2.rectangle(img, (int(p[0]) - 14, int(p[1]) - 14), (int(p[0]) + 14, int(p[1]) + 14), (255, 128, 0), 1)
    for i, p in enumerate(zone.get("followers") or (), 1):
        cv2.putText(img, str(i), (int(p[0]) + 6, int(p[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 165, 255), 2)
    cv2.putText(img, text, (140, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
    return img


def _pct(v):
    v = sorted(v)
    return {"p50": v[len(v) // 2], "p90": v[min(len(v) - 1, int(len(v) * 0.9))], "max": v[-1], "n": len(v)}


def input_wait(ctl):
    """rc13.11.49: summary input_wait - ms waited for a turn of the shared mouse, all / per priority, plus window
    activations / ops refused (outside the client, a key without the focus) / long turns. None with one account."""
    waits = list(getattr(ctl, "waits", ()) or ())
    act = list(getattr(ctl, "activate_ms", ()) or ())
    if not waits and not act:
        return None
    out = {"all": _pct([ms for _p, ms in waits])} if waits else {}
    for prio, name in ((0, "urgent"), (1, "normal")):
        v = [ms for p, ms in waits if p == prio]
        if v:
            out[name] = _pct(v)
    if act:
        out["activate_ms"] = _pct(act)
    out.update(wait_s=round(sum(ms for _p, ms in waits) / 1000.0, 1), activate_s=round(sum(act) / 1000.0, 1),
               restores=getattr(ctl, "restores", 0),
               activate_fail=getattr(ctl, "activate_fail", 0), outside=getattr(ctl, "outside", 0),
               key_no_focus=getattr(ctl, "no_focus", 0), long_holds=getattr(ctl, "long_holds", 0))
    return out


def records_root():
    return app_paths.data_path(RECORDS_DIR)


def latest_record(root=None):
    """Newest recording folder, or None."""
    root = root or records_root()
    if not os.path.isdir(root):
        return None
    # Recordings are named <stamp>_<mode>; skip helper folders such as deaths/.
    dirs = [d for d in sorted(os.listdir(root)) if d[:1].isdigit() and os.path.isdir(os.path.join(root, d))]
    return os.path.join(root, dirs[-1]) if dirs else None


def save_snapshot(frame_bgr, folder, root=None, prefix="", png=False):
    """One full frame to records/<folder>/<prefix><stamp>.jpg (e.g. the death screen).

    PLAN 0.3: ``png`` writes the raw picture instead (no JPEG blocks) - the death window is read later."""
    target = os.path.join(root or records_root(), folder)
    os.makedirs(target, exist_ok=True)
    path = os.path.join(target, prefix + time.strftime("%Y%m%d_%H%M%S") + (".png" if png else ".jpg"))
    cv2.imwrite(path, frame_bgr) if png else cv2.imwrite(path, frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return path


def _size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(d, f)) for d, _s, files in os.walk(path) for f in files)


def prune_records(max_bytes, keep=None, root=None):
    """Delete the oldest recordings (<stamp>_* folders and their .zip, in records/ only) until the recordings
    weigh at most ``max_bytes``. ``keep`` (the one being written) is never deleted. Returns the deleted paths."""
    root = root or records_root()
    if not os.path.isdir(root):
        return []
    keep = os.path.normcase(os.path.abspath(keep)) if keep else None
    items = sorted(os.path.join(root, d) for d in os.listdir(root) if d[:1].isdigit())  # stamp order = age
    sizes = {p: _size(p) for p in items}
    total, deleted = sum(sizes.values()), []
    for path in items:
        if total <= max_bytes:
            break
        if os.path.normcase(os.path.abspath(path)) == keep:
            continue
        try:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        except OSError:
            continue
        total -= sizes[path]
        deleted.append(path)
    return deleted


def prune_light(days, max_mb, keep=None, root=None, now=None):
    """rc13.11.30 (9): delete LIGHT recordings (meta.json "light": true, no f_*.jpg) older than ``days`` or, oldest
    first, past ``max_mb`` in all. A record with pictures, hard_cases or ``keep`` is never touched. -> deleted paths."""
    root = root or records_root()
    if not os.path.isdir(root):
        return []
    now = time.time() if now is None else now
    keep = os.path.normcase(os.path.abspath(keep)) if keep else None
    light = []
    for d in sorted(os.listdir(root)):  # stamp order = age
        path = os.path.join(root, d)
        if not (d[:1].isdigit() and os.path.isdir(path)) or os.path.normcase(os.path.abspath(path)) == keep:
            continue
        try:
            with open(os.path.join(path, "meta.json"), encoding="utf-8") as fh:
                if not json.load(fh).get("light"):
                    continue
            if any(n.endswith(".jpg") or n.endswith(".png") for n in os.listdir(path)) or "hard_cases" in path:
                continue
        except (OSError, ValueError):
            continue
        light.append((path, _size(path), os.path.getmtime(path)))
    total, deleted = sum(sz for _p, sz, _t in light), []
    for path, sz, mtime in light:
        if now - mtime <= days * 86400 and total <= max_mb * 1024 ** 2:
            continue
        try:
            shutil.rmtree(path)
        except OSError:
            continue
        total -= sz
        deleted.append(path)
    return deleted


def zip_record(path):
    """Zip one recording next to it; returns the .zip path."""
    return shutil.make_archive(path, "zip", root_dir=path)


def _member_buffs(counts):
    """rc13.11.32: counts "mb|member|skill|field" -> {member: {skill: {due_s, done, dead, wait_heal_s}}}."""
    out = {}
    for k, v in counts.items():
        if k.startswith("mb|") and k.count("|") == 3:
            _mb, who, skill, field = k.split("|")
            cell = out.setdefault(who, {}).setdefault(skill, {"due_s": 0.0, "done": 0, "dead": 0, "wait_heal_s": 0.0})
            cell[field] = round(v, 1) if isinstance(v, float) else v
    return out

class Recorder:
    def __init__(self, account, mode, rect=None, root=None, clock=time.time, prior_frames=0, light=False, grabber=None,
                 accounts=1, input_ctl=None):
        self.clock = clock
        # rc13.11.49: this account's grabber (meta capture, summary capture_ms), how many accounts run, its controller
        # (summary input_wait / window_activate_ms); with 2+ accounts the folder carries the account name
        self.grabber, self.accounts, self.input_ctl = grabber, accounts, input_ctl
        # rc13.11.30 (9): light = events.jsonl + summary.json + meta.json only, no picture (the "record while hunting"
        # box off) - prune_light deletes them by age / size, never a record with pictures
        self.light = light
        self.mode = mode
        self.interval = account.record.interval_sec
        self.max_frames = account.record.frame_cap()
        self.prior_frames = prior_frames  # PLAN 0.38: regular frames of the earlier folders of this run
        self.event_frames = 0  # corpse / kill / HP 0 frames: outside the regular cap (PLAN 0.19)
        self.real_map = account.record.real_map
        self.draw_zone = bool(getattr(account.record, "draw_zone", False))  # rc13.11.30 F5
        self.real_map_hud = None  # the map name read on the HUD (session._watch_map), None until read
        self.started = clock()
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(self.started))
        name = f"{stamp}_{mode}"
        if accounts > 1:
            safe = "".join(c if c.isalnum() or c in "-._@" else "-" for c in str(account.name or account.id))[:40]
            name = f"{stamp}_{safe}_{mode}"  # still matches *_hunt
        self.path = os.path.join(root or records_root(), name)
        os.makedirs(self.path, exist_ok=True)
        self.frames = 0
        self.scan = 0
        self._last_frame_t = None
        self._scan_frame = None
        self.counts = {}
        self._fights = {}  # outcome -> [n, seconds, is_kill] (PLAN 0.28)
        self._timings = {}
        self._samples = {}  # rc13.11.33 A1: name -> the last SAMPLE_MAX values (summary fight_loop_ms p50 / p90)
        self._cursors_saved = set()
        self.minimap_off = False  # rc13.8: the game minimap was off in at least one scan (meta.minimap_off)
        hunt = hunt_maps.get(account.hunt_map)
        self._write_json("meta.json", {
            "mode": mode,
            "light": light,
            "started": stamp,
            "account": account.name,
            "accounts": accounts,  # rc13.11.49: 2 = two clients on this PC (bước 2)
            "window_title": getattr(getattr(input_ctl, "window", None), "title", None),
            "class": account.character_class,
            "version": BUILD,  # rc13.1: which build wrote this record
            "python": platform.python_version(),  # rc13.9: the interpreter the build was made with (must be 3.12)
            "support_enabled": account.character_class == "wizard" and account.support.enabled,
            "lock_keep_enabled": account.lock_keep_on(),  # rc13.2
            "hunt_map": hunt.key,
            "model": None if mode == "observe" and account.record.no_model else hunt.key,
            "real_map": self.real_map,
            "zone": getattr(monsters.for_real_map(self.real_map), "key", None),  # PLAN 0.37: the monster catalog
            "channels": hunt.channels,
            "conf": account.scan.conf_for(hunt.key) or hunt.conf,  # the threshold really used (PLAN 0.27)
            "config_path": app_paths.data_path(app_paths.CONFIG_FILE),  # rc12.3: old copies read their own config
            "scan": asdict(account.scan),  # detect_fps / input_size / detect_roi (PLAN 0.31)
            "record": asdict(account.record),
            "window": [rect.w, rect.h] if rect is not None else None,
            # rc13.11.44: the real client under the virtual 1280x960 frame, its scale and how pictures were taken
            "client_real": ([getattr(rect, "rw", 0) or rect.w, getattr(rect, "rh", 0) or rect.h]
                            if rect is not None else None),
            "virtual": bool(getattr(rect, "virtual", False)),
            "scale": [round(v, 4) for v in getattr(rect, "scale", (1.0, 1.0))],
            "capture": (getattr(grabber, "last_mode", None) if grabber is not None else capture.LAST_MODE)
                       or account.scan.capture_mode,
            "upscale": account.scan.virtual_upscale if getattr(rect, "virtual", False) else None,
            "cursor_classifier": CURSOR_CLASSIFIER,
            "provider": yolox_mobs.LAST_DEVICE,  # PLAN 0.48: where the model really runs (scan has the choice)
            # PLAN 1.10: the range the bot really used, in steps AND px (scan.attack_range 0 reads as the class
            # default, which is what 20261128_001015's "attack_range: 0" hid).
            "attack_range": {
                "steps": account.attack_steps(),
                # PLAN 1.11: the reach on SCREEN (steps * 20 px, vision/drift.reach_px - the old figure here
                # read the MINIMAP step), plus whatever the "measure the attack range" button last measured.
                "px": round(drift.reach_px(account.attack_steps(), rect.w if rect is not None else None)),
                "measured_px": account.scan.attack_range_px or None,
                "from": "config" if account.scan.attack_range else f"class {account.character.key}",
            },
            "melee_max_sec": account.melee_cap(),  # PLAN 1.10: 0 in scan = the class default
            "provider_probe": {os.path.basename(p): ms for p, ms in yolox_mobs.PROBES.items()},  # (DML, CPU) ms
        })

    @property
    def regular_frames(self):
        """Regular frames of the whole run (this folder + the folders it rotated from)."""
        return self.prior_frames + self.frames - self.event_frames

    @property
    def full(self):
        return self.max_frames is not None and self.regular_frames >= self.max_frames

    @property
    def due_rotation(self):
        return self.clock() - self.started >= ROTATE_SEC

    def count(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n

    def sample(self, name, value):
        """rc13.11.33 A1: one measured value (ms) kept for percentiles."""
        vals = self._samples.setdefault(name, [])
        vals.append(value)
        if len(vals) > SAMPLE_MAX:
            del vals[: len(vals) - SAMPLE_MAX]

    def _loop_ms(self):
        """rc13.11.33 A1: {step: {p50, p90, n}} of the fight beat's steps (combat._Laps), "beat" = their sum."""
        out = {}
        for name, vals in self._samples.items():
            if name.startswith("loop:") and vals:
                v = sorted(vals)
                out[name[5:]] = {"p50": round(v[len(v) // 2], 1), "p90": round(v[min(len(v) - 1, int(len(v) * 0.9))], 1),
                                 "n": len(v)}
        return out

    def timing(self, name, ms):
        total, n = self._timings.get(name, (0.0, 0))
        self._timings[name] = (total + ms, n + 1)

    def fight(self, outcome, seconds, kill=False):
        """One finished fight: summary "fights" = count + mean length per ending, and per group."""
        n, total, _k = self._fights.get(outcome, (0, 0.0, kill))
        self._fights[outcome] = (n + 1, total + seconds, kill)

    def credit(self, attacked, finisher):
        """rc12.3: per fight - did we attack at all, and who finished it (self / team / none / unknown)."""
        self.count("credit_attacked" if attacked else "credit_no_attack")
        self.count(f"credit_{finisher}")

    def credit_summary(self):
        c = self.counts
        return {"attacked": c.get("credit_attacked", 0), "no_attack": c.get("credit_no_attack", 0),
                "killed_by_us": c.get("credit_self", 0), "killed_by_team": c.get("credit_team", 0),
                "unknown": c.get("credit_unknown", 0), "not_killed": c.get("credit_none", 0)}

    def fight_summary(self):
        per = {k: {"n": n, "avg_s": round(t / n, 1)} for k, (n, t, _kill) in self._fights.items()}
        groups = {}
        kill_kind = {"chat_kill": "kill_chat", "corpse_cursor": "kill_corpse_cursor"}  # PLAN 0.30 / 1
        for k, (n, t, kill) in self._fights.items():
            if kill:
                g = kill_kind.get(k, "kill_fall")  # die_box / vanished / frozen: the body fell / vanished
            else:
                g = k if k in ("gone", "unreachable", "wall", "danger", "no_progress", "cap", "lost", "switch") else "other"
            gn, gt = groups.get(g, (0, 0.0))
            groups[g] = (gn + n, gt + t)
        return per, {g: {"n": n, "avg_s": round(t / n, 1)} for g, (n, t) in groups.items()}

    def begin_scan(self):
        """New detection pass; hovers until the next call belong to it."""
        self.scan += 1
        self._scan_frame = None
        self.count("scans")

    def frame(self, frame_bgr, hits, char=None, detect_ms=None, force=False, extra=None):
        """Save the frame if ``interval`` passed (or force). Returns the file name or None.

        ``extra`` is merged into the frames.jsonl row (cursor label, event, grid sweep)."""
        if detect_ms is not None:
            self.timing("detect_ms", detect_ms)
        if (extra or {}).get("minimap") is False:
            self.minimap_off = True  # rc13.8: the crown on screen is the only way to follow the leader then
        self.count("det_frames")  # rc13.2: boxes per detection, saved or not
        self.count("det_boxes", len(hits or ()))
        now = self.clock()
        if self.full or frame_bgr is None or self.light:
            return None
        if not force and self._last_frame_t is not None and now - self._last_frame_t < self.interval:
            return None
        self._last_frame_t = now
        self.frames += 1
        self.event_frames += bool((extra or {}).get("event"))
        name = f"f_{self.frames:05d}.jpg"
        cv2.imwrite(os.path.join(self.path, name), frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        self._scan_frame = name
        zone = (extra or {}).get("zone")
        if zone and getattr(self, "draw_zone", False):
            os.makedirs(os.path.join(self.path, "zone"), exist_ok=True)  # never next to f_*.jpg: training globs them
            cv2.imwrite(os.path.join(self.path, "zone", name[:-4] + "_zone.jpg"), draw_zone(frame_bgr, zone, hits),
                        [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        self._save_cursor((extra or {}).get("hash"))
        brightness = round(float(frame_bgr.mean()), 1)
        self._append("frames.jsonl", {
            "file": name,
            "t": round(now - self.started, 2),
            "scan": self.scan,
            "char": list(char) if char else None,
            "hits": [list(h) for h in hits],
            "detect_ms": round(detect_ms, 1) if detect_ms is not None else None,
            "brightness": brightness,
            "night": brightness < NIGHT_BRIGHTNESS,
            "real_map": self.real_map,
            "real_map_hud": self.real_map_hud,
            **(extra or {}),
        })
        return name

    def snap(self, frame_bgr, why):
        """rc13.11.5: a picture a feature needs whatever the cap / interval (an event frame: outside the cap)."""
        if self.light:
            return None
        self.frames += 1
        self.event_frames += 1
        name = f"f_{self.frames:05d}.jpg"
        cv2.imwrite(os.path.join(self.path, name), frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        self._append("frames.jsonl", {"file": name, "t": round(self.clock() - self.started, 2), "scan": self.scan,
                                      "event": why})
        return name

    def hover(self, local_xy, kind, src="probe", cursor=None, weapon=None):
        """One hover result. kind: attack / corpse / ground / npc / unknown; src: probe or grid."""
        # Grid hovers get their own counters so hover_confirm_rate stays about YOLOX detections.
        self.count(f"{'hover' if src == 'probe' else src}_{kind}")
        self._save_cursor(cursor)
        self._append("hovers.jsonl", {
            "t": round(self.clock() - self.started, 2),
            "scan": self.scan,
            "frame": self._scan_frame,
            "point": [int(local_xy[0]), int(local_xy[1])],
            "kind": kind,
            "src": src,
            "hash": cursor,
            **({"weapon": weapon} if weapon else {}),  # rc13.5: sword / bow
        })

    def event(self, kind, **data):
        """One decision of the hunt (fight end, wander direction, loot) for later measuring (PLAN 0.27).
        rc13.10.1: one kind more than STORM_RATE times within a second sets ``storm`` = (kind, rate) once per second;
        session._storm_check reacts (loop_stall, pause, branch lock)."""
        now = self.clock()
        rate = getattr(self, "_rate", None)
        if rate is None:
            rate = self._rate = {}
        w = rate.get(kind)
        if w is None or now - w[0] >= 1.0:
            rate[kind] = [now, 1]
        else:
            w[1] += 1
            if w[1] == STORM_RATE + 1 and kind != "loop_stall" and getattr(self, "storm", None) is None:
                self.storm = (kind, w[1])
        self._append("events.jsonl", {"t": round(self.clock() - self.started, 2), "kind": kind, "scan": self.scan,
                                      "frame": self._scan_frame, **data})

    def _save_cursor(self, cursor_hash):
        """cursors/<hash>.png once per hash, from the probe read that produced the hash."""
        if not cursor_hash or cursor_hash in self._cursors_saved:
            return
        with CursorProbe.lock:
            image = CursorProbe.last_image if CursorProbe.last_print == cursor_hash else None
        if image_print(image) != cursor_hash:  # PLAN 0.17: never store another cursor's picture
            return
        if save_png(os.path.join(self.path, "cursors", f"{cursor_hash}.png"), image):
            self._cursors_saved.add(cursor_hash)

    def summary(self):
        # rc13.11.13: without "hover_probe" (the is-it-dead reads of a fight: new_6_ct 475 of them made 45/55 read 0.085)
        hovers = sum(v for k, v in self.counts.items() if k.startswith("hover_") and k != "hover_probe")
        attack = self.counts.get("hover_attack", 0)
        return {
            "mode": self.mode,
            "duration_sec": round(self.clock() - self.started, 1),
            "frames_saved": self.frames,
            "counts": dict(self.counts),
            "hover_confirm_rate": round(attack / hovers, 3) if hovers else None,
            # rc13.2: detection quality (no model change): boxes per frame, hovers that said "not a monster",
            # a lock's box lost then seen again, and keep-lock against switches
            "boxes_per_frame": (round(self.counts.get("det_boxes", 0) / self.counts["det_frames"], 2)
                                if self.counts.get("det_frames") else None),
            "hover_not_monster": hovers - attack - self.counts.get("hover_corpse", 0),
            "lock_flicker": self.counts.get("lock_flicker", 0),
            "member_ban": self.counts.get("member_ban", 0),  # rc13.2: members banned after a "ground" hover
            "member_ban_skip": self.counts.get("member_ban_skip", 0),  # boxes on a banned member not probed
            "lock_keep": self.counts.get("lock_keep", 0),
            "switch": self._fights.get("switch", (0,))[0],
            "fight_fps": (round(self.counts["fight_det_n"] / self.counts["fight_det_s"], 2)
                          if self.counts.get("fight_det_s") else None),  # real detections/s while fighting
            "fights": self.fight_summary()[1],
            # rc13.3: hand attack pace (214113: 2.3 s a click, 13.1 s and 5.7 clicks a kill)
            # (counts hand_clicks / kill_clicks from combat._finish; kill fights from fight())
            "clicks_per_min": round(60 * self.counts.get("hand_clicks", 0) / max(1e-6, self.clock() - self.started), 1),
            "kill_fight_avg_s": (round(sum(t for n, t, k in self._fights.values() if k) / kill_n, 1)
                                 if (kill_n := sum(n for n, _t, k in self._fights.values() if k)) else None),
            "clicks_per_kill": round(self.counts.get("kill_clicks", 0) / kill_n, 1) if kill_n else None,
            # rc13.4: kills a minute, fights a kill, why a lock was left (non-kill outcomes)
            "kills_per_min": round(60 * kill_n / max(1e-6, self.clock() - self.started), 2),
            "fights_per_kill": (round(sum(n for n, _t, _k in self._fights.values()) / kill_n, 2)
                                if kill_n else None),
            "lock_leave": {o: n for o, (n, _t, k) in self._fights.items() if not k},
            # rc13.11.36: every ending; a lock left alive with its box still there 2 s later (melee_guard; goal 0)
            "fight_end_by_outcome": {o: n for o, (n, _t, _k) in self._fights.items()},
            "abandoned_alive": self.counts.get("abandoned_alive", 0),
            # rc13.11.42: melee_guard found WE are stuck (not the monster) / seconds spent getting out
            "self_trapped_n": self.counts.get("self_trapped", 0),
            "trapped_s": round(self.counts.get("trapped_ms", 0) / 1000.0, 1),
            "abandoned_alive_by": {k.split(":", 1)[1]: v for k, v in self.counts.items()
                                   if k.startswith("abandoned_alive:")},
            # rc13.7: hand attacks are drags into the chat - share of those fights that ended in a kill, walks
            "hold_kill_pct": (round(100 * self.counts.get("hold_kill_fights", 0) / self.counts["hold_fights"], 1)
                              if self.counts.get("hold_fights") else None),
            "hold_walks": self.counts.get("hold_walks", 0),
            "fight_hz": (round(1000 * self.counts["fight_beats"] / self.counts["fight_ms"], 1)
                         if self.counts.get("fight_ms") else None),  # rc13.7: fight loop beats a second (>= 5)
            "fight_endings": self.fight_summary()[0],
            "fight_credit": self.credit_summary(),  # rc12.3: our kills vs the party's vs unknown
            "chat_kill_lines": self.counts.get("chat_kill_lines", 0),  # every kill line the chat showed
            # PLAN 0.31 / 3: kills = one per kill line + one per body/cursor kill no line confirmed
            "kills_chat": self.counts.get("kills_chat", 0),
            "kills_corpse_only": self.counts.get("kills_corpse_only", 0),
            "kills_total": self.counts.get("kills_chat", 0) + self.counts.get("kills_corpse_only", 0),
            "detections_per_min": round(60 * self.counts.get("detections", 0) / max(1e-6, self.clock() - self.started), 1),
            "avg_ms": {k: round(total / n, 1) for k, (total, n) in self._timings.items() if n},
            "fight_loop_ms": self._loop_ms(),  # rc13.11.33 A1
            "capture_ms": capture.capture_ms(getattr(self.grabber, "ms", None)),  # rc13.11.44 / .49: this account's grabs
            "input_wait": input_wait(self.input_ctl),  # rc13.11.49: waits for the shared mouse (2+ accounts)
            # rc13.10: our sprite moving after a drag (self_active), drags again, spells held / failed for MP
            "self_active_pct": (round(100 * self.counts.get("self_active_reads", 0) / self.counts["self_reads"], 1)
                                if self.counts.get("self_reads") else None),
            # rc13.11.40 J: the swing reader's "swinging" share while we surely stood still (should be near 0)
            "self_active_idle_pct": (round(100 * self.counts.get("self_idle_active", 0) / self.counts["self_idle_reads"], 1)
                                     if self.counts.get("self_idle_reads") else None),
            # rc13.11.41 N: the same counters the J rule reads - it needs self_active.IDLE_MIN_READS of them
            "self_active_idle_reads": self.counts.get("self_idle_reads", 0),
            "attack_refresh_n": self.counts.get("attack_refresh", 0),
            "spell_wait_mp_n": self.counts.get("spell_wait_mp", 0),
            "spell_fail_n": self.counts.get("spell_fail", 0),
            "mp_low_s": round(self.counts.get("mp_low_s", 0), 1),
            "support_due_not_cast_s": round(self.counts.get("support_due_not_cast_s", 0), 1),  # rc13.11.1
            # rc13.11.2: hit with no fight (seconds), ring hits that never clicked
            "hurt_no_target_s": round(self.counts.get("hurt_no_target_s", 0), 1),
            "idle_with_zone_mob_s": round(self.counts.get("idle_with_zone_mob_s", 0), 1),  # rc13.11.32: target ~ 0
            # rc13.11.9 A1 / A4: a box within 120 px while the lock stood farther; locks left alive and not taken back
            "self_walk_s": round(self.counts.get("self_walk_s", 0), 1),  # rc13.11.15
            # rc13.11.23: every ground click by why (follow / pull_trip / attack_walk / home / anchor / wander / detour /
            # brake), ground clicks after the follower stood within leader_stop_px (must stay 0), dropped crown reads
            "walk_reason": {k[6:]: v for k, v in sorted(self.counts.items()) if k.startswith("walkr_")},
            "clicks_after_arrive": self.counts.get("clicks_after_arrive", 0),
            "leader_jump_n": self.counts.get("leader_jump", 0),
            "near_reject_member_n": self.counts.get("near_reject_member_n", 0),
            "near_missed_s": round(self.counts.get("near_missed_s", 0), 1),
            "abandoned_unkilled": self.counts.get("abandoned_unkilled", 0),
            "resume_wounded": self.counts.get("resume_wounded", 0),
            "ring_hit_no_click": self.counts.get("ring_hit_no_click", 0),
            # rc13.11.17: return scroll presses, stops in town, scrolls that did nothing
            "town_press_n": self.counts.get("town_press_n", 0),
            "town_ok": self.counts.get("town_ok", 0),
            "town_reason": getattr(self, "town", None),  # rc13.11.18: {reason, hp, mp, limit} of the last scroll
            "town_fail": self.counts.get("town_fail", 0),
            "group_threat_kills": self.counts.get("group_threat_kills", 0),  # rc13.10 knight
            # rc13.11.8 A1 / A2: a member's bar green (poison), each row's seconds under its heal limit
            "poisoned_s": round(self.counts.get("poisoned_s", 0), 1),
            # rc13.11.13: a member in range under its heal limit with the MP to heal, no heal for HEAL_IDLE_SEC; a
            # grey (out of range) member under it; heals that went out (buff_casts = the buffs per row)
            "heal_idle_s": round(self.counts.get("heal_idle_s", 0), 1),
            "member_grey_low_s": round(self.counts.get("member_grey_low_s", 0), 1),
            "heal_casts": self.counts.get("heal", 0),
            "hp_under_limit_s": {k[len("hp_under_limit_s_"):]: round(v, 1) for k, v in self.counts.items()
                                 if k.startswith("hp_under_limit_s_")},
            # rc13.11.32: per party row - unhealed past SupportSettings.heal_miss_warn_sec / grey under its limit
            "heal_missed_s": {k[len("heal_missed_s_"):]: round(v, 1) for k, v in self.counts.items()
                              if k.startswith("heal_missed_s_")},
            "member_grey_low_s_by_row": {k[len("member_grey_low_s_"):]: round(v, 1) for k, v in self.counts.items()
                                         if k.startswith("member_grey_low_s_")},
            "member_buffs": _member_buffs(self.counts),  # rc13.11.32
        }

    def _jsonl(self, name):
        rows = []
        try:
            with open(os.path.join(self.path, name), encoding="utf-8") as fh:
                for line in fh:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        return rows

    def snapshot(self):
        """rc13.10.1 (052106: a stuck run killed by hand left no summary.json): the counters so far, every
        SUMMARY_SEC from session._recording_tick; close() overwrites it with the full summary."""
        try:  # rc13.11.10 (180121 closed without close()): the metrics too, not only the counters
            self._write_json("summary.json", dict(self._full_summary(), partial=True))
        except Exception:
            pass

    def close(self):
        if self.minimap_off:  # rc13.8: written at the end - the hunt only knows it once it has run
            try:
                meta = json.load(open(os.path.join(self.path, "meta.json"), encoding="utf-8"))
                meta["minimap_off"] = True
                self._write_json("meta.json", meta)
            except Exception:
                pass
        summary = self._full_summary()
        self._write_json("summary.json", summary)
        return summary

    def _full_summary(self):
        summary = self.summary()
        try:  # rc13.5: fight time %, waits, buffs ... (runtime/hunt_metrics) from what this recording wrote
            summary.update(hunt_metrics.metrics(self._jsonl("events.jsonl"), summary["duration_sec"],
                                                kills=summary["kills_total"], frames=self._jsonl("frames.jsonl")))
        except Exception as exc:
            summary["metrics_error"] = repr(exc)
        return summary

    def _append(self, name, row):
        with open(os.path.join(self.path, name), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _write_json(self, name, data):
        with open(os.path.join(self.path, name), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
