"""rc13.11.45: the knight (a sword with a leader, features/melee_guard) on ONE rule - the zone monster nearest the leader's
feet, hovered, dragged, fought to death; a bad read / a stuck or no-damage fight = a bad spot (bad_spot_sec 3 s, doubling to
bad_spot_max_sec 30 s within bad_spot_px 30); skipped spots keep the zone clean; no marks / switches / ring / body hold.
Bow archers and wizards must not change: their Hunt / Support tab rows are compared with tests/data/hunt_tab_rows_e596930.json.
Config: a .45 file opens in .41 / .44 and theirs in .45 (the old package from `git archive`, skipped without git).
Knight replay (estimate, json only): tests/rc13_11_45_replay.py on the 6 records of the prompt.
Run: python tests/test_rc13_11_45.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []
OLD_REVS = {"rc13.11.41": "3ef9135", "rc13.11.44": "e596930"}
ROWS_BASE = os.path.join(ROOT, "tests", "data", "hunt_tab_rows_e596930.json")


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _guard(feet=(560.0, 312.0)):
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={"party_rows_n": 4}, recorder=None,
                                  running=True)
    lead = types.SimpleNamespace(zone_center=lambda w=None: feet, point=(feet[0], feet[1] - 105),
                                 feet_dy=lambda: sc.leader_feet_dy)
    g.tg = types.SimpleNamespace(leader=lead, _players=[], _team=[], on_player=lambda p: None)
    g.skips, g.misses = [], []
    g.slide = types.SimpleNamespace(pos=(0.0, 0.0))
    g.zc_src, g.dir = "screen", None
    g._zc = lambda w=None: feet
    return g, sc


def test_settings():
    from lineage_auto.config.models import ScanSettings
    sc = ScanSettings()
    check((sc.bad_spot_sec, sc.bad_spot_max_sec, sc.bad_spot_px) == (3.0, 30.0, 30), "C: defaults 3 s / 30 s / 30 px")
    lo = ScanSettings.from_dict({"bad_spot_sec": 0, "bad_spot_max_sec": 999, "bad_spot_px": 1})
    check((lo.bad_spot_sec, lo.bad_spot_max_sec, lo.bad_spot_px) == (0.5, 300.0, 5), "C: loader clamps")
    from lineage_auto.features import combat, melee_guard as mg
    gone = [n for n in ("better_lock", "MISS_SKIP_SEC", "MISS_MEMORY_SEC") if hasattr(mg, n)]
    gone += [n for n in ("redrag_why", "UNRELIABLE_NO_HIT_MULT", "BODY_LOW_PX") if hasattr(combat, n)]
    gone += [n for n in ("_mark_order", "mark_tick", "_take_mark", "_better", "_body_held", "_blue_at", "_ring")
             if hasattr(mg.MeleeGuard, n)]
    gone += [n for n in ("_may_lead_switch", "_guard_better", "_off_body") if hasattr(combat.CombatFeature, n)]
    check(not gone, f"B / D: marks, switches, ring, body hold, no_hit / drift redrag removed ({gone})")


def test_skip_doubles():
    g, sc = _guard()
    p = (700.0, 330.0)
    secs = []
    for _ in range(6):
        g._skip(p, 1.0, "hover_miss")
        secs.append(round(g.skips[-1][1] - time.monotonic()))
    check(secs == [3, 6, 12, 24, 30, 30], f"C: 3 s, doubled while the same spot fails again, at most 30 s ({secs})")
    check(g.skipped((p[0] + 25, p[1]), 1.0) and not g.skipped((p[0] + 35, p[1]), 1.0),
          "C: 25 px off = the same spot, 35 px off is not (bad_spot_px 30)")
    g2, _ = _guard()
    g2._skip((300.0, 500.0), 1.0, "cap")
    g2._skip(p, 1.0, "approach_stuck")
    left = g2.skips[-1][1] - time.monotonic()
    check(2.9 <= left <= 3.01, f"C: another spot's failure does not double this one ({left:.2f})")


def test_skip_follows_pet():
    g, _ = _guard()
    pet = (600.0, 300.0)
    g._skip(pet, 1.0, "no_target")
    g._follow_skips([(640.0, 300.0)], 1.0)  # the pet walked 40 px
    check(g.skipped((640.0, 300.0), 1.0) and not g.skipped(pet, 1.0), "C: a no_target skip follows its box")
    g._skip((640.0, 300.0), 1.0, "no_target")
    left = g.skips[-1][1] - time.monotonic()
    check(5.9 <= left <= 6.01, f"C: the pet's next skip doubles where it walked to ({left:.2f})")
    g._skip((800.0, 300.0), 1.0, "hover_miss")
    g._follow_skips([(840.0, 300.0)], 1.0)
    check(g.skipped((800.0, 300.0), 1.0), "C: a ground skip stays on its spot (a tree does not walk)")


def test_skipped_zone_is_clean():
    from lineage_auto.features import melee_guard as mg
    g, sc = _guard(feet=(640.0, 450.0))
    rect = types.SimpleNamespace(w=1280, h=960)
    box = (700.0, 400.0)
    mobs = g.mobs(rect, (640, 380), [box], ())
    check([m[0] for m in mobs] == [box], f"the box is a zone monster ({mobs})")
    g._skip(box, 1.0, "hover_miss")
    mobs = g.mobs(rect, (640, 380), [box], ())
    check(mobs == [], f"C: a zone with only skipped spots is clean ({mobs})")
    check(mg.decide(mobs, (640, 380), 1.2, True, 1.0)[0] == "pull", "C: ... and the pull goes out")


def test_order():
    from lineage_auto.features import melee_guard as mg
    lead = (640.0, 450.0)
    near_lead, near_us = (600.0, 400.0), (700.0, 330.0)
    mobs = [(near_us, mg.math.hypot(near_us[0] - lead[0], near_us[1] + 30 - lead[1])),
            (near_lead, mg.math.hypot(near_lead[0] - lead[0], near_lead[1] + 30 - lead[1]))]
    what, p = mg.decide(mobs, (700, 360), None, True, 1.0)
    check(what == "fight" and p == near_lead, f"B: the monster nearest the leader's feet first ({p})")
    check(mg.decide([], (700, 360), 0.5, True, 1.0)[0] == "stand", "B: clean under pull_clean_sec = stand")


def test_hover_verdict():
    """B / C: the first cursor READ decides - ground = a bad spot after ONE hover; no cursor read = hover again."""
    g, sc = _guard()
    rect = types.SimpleNamespace(w=1280, h=960)
    g.ctx.cursors = types.SimpleNamespace(is_attack=lambda c: c == "attack", is_corpse=lambda c: c == "corpse")
    g.tg._detect = lambda *a, **k: (None, [], None, None, 0)
    for read, why in (("ground", "hover_miss"), ("corpse", "corpse"), ("attack", "no_target")):
        probes = []
        g.tg.last_reject = None

        def probe(pts, rect, spots=True, read=read):
            probes.append(pts[0])
            g.tg.last_cursor = read
        g.tg.probe = probe
        out = g._hover((700, 290), rect, (640, 380), 1.0)
        check(out == (None, 1, why) and len(probes) == 1, f"C: a {read} read = {why} after one hover ({out})")
    probes = []

    def unread(pts, rect, spots=True):
        probes.append(pts[0])
        g.tg.last_cursor = None
    g.tg.probe = unread
    out = g._hover((700, 290), rect, (640, 380), 1.0)
    check(len(probes) == int(sc.hover_tries) and out[2] == "hover_miss",
          f"B: no cursor read = hovered hover_tries ({len(probes)}) times")


def test_person_read():
    g, _ = _guard()
    rect = types.SimpleNamespace(w=1280, h=960)
    g.ctx.cursors = types.SimpleNamespace(is_attack=lambda c: True, is_corpse=lambda c: False)

    def probe(pts, rect, spots=True):
        g.tg.last_cursor, g.tg.last_reject = "attack", ("player_name", True)
    g.tg.probe = probe
    out = g._hover((700, 290), rect, (640, 380), 1.0)
    check(out[2] == "person", f"B: the attack cursor on a blue-named person = person ({out})")


def _tab_rows():
    """The Hunt / Support tab rows of each class + weapon (tests/data/hunt_tab_rows_e596930.json made the same way)."""
    import tkinter as tk
    from lineage_auto import app_paths
    from lineage_auto.ui.main_window import MainWindow
    cases = (("prince", "sword"), ("knight", ""), ("prince", "bow"), ("elf", ""), ("wizard", ""))
    res, keep = {}, app_paths.data_path
    try:
        for cls, weapon in cases:
            tmp = tempfile.mkdtemp(prefix="la_rows_")
            app_paths.data_path = lambda name, tmp=tmp: os.path.join(tmp, name)
            with open(os.path.join(tmp, app_paths.CONFIG_FILE), "w", encoding="utf-8") as fh:
                json.dump({"lang": "vi", "accounts": [{"name": "A", "character_class": cls, "weapon": weapon}]}, fh)
            root = tk.Tk()
            tab = MainWindow(root).current_tab
            root.update()
            sc, out = tab.scan, {"basic": [], "pull": [], "adv": []}
            pull_on = sc.pull_box.winfo_manager() == "pack"
            for key, lbl in sc.labels.items():
                if lbl.winfo_manager() != "grid":
                    continue
                where = "pull" if lbl.master is sc.pull_box else "adv" if lbl.master is sc.advanced else "basic"
                if where != "pull" or pull_on:
                    out[where].append(key)
            sp = getattr(tab, "support", None)
            if sp is not None and hasattr(sp, "frame"):
                out["support_widgets"] = sorted(type(w).__name__ + ":" + str(w.cget("text") if "text" in w.keys() else "")
                                                for w in sp.frame.winfo_children())
            res[f"{cls}/{weapon or 'default'}"] = out
            for a in root.tk.call("after", "info"):
                root.after_cancel(a)
            root.destroy()
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        app_paths.data_path = keep
    return res


def test_tab_rows():
    with open(ROWS_BASE, encoding="utf-8") as fh:
        base = json.load(fh)
    now = _tab_rows()
    for case in ("prince/bow", "elf/default", "wizard/default"):
        check(now[case] == base[case], f"A: {case} Hunt / Support tab rows as in rc13.11.44 "
                                       f"({ {k: len(v) for k, v in now[case].items()} })")
    new = ["scan_bad_spot", "scan_bad_spot_max", "scan_bad_spot_px"]
    for case in ("prince/sword", "knight/default"):
        r = now[case]
        # the pull box + the sword part of Advanced (the prompt's list A: 3 rows every class shows + the 3 new ones)
        sword = len(r["pull"]) + len([k for k in r["adv"] if k in new or k in (
            "scan_leader_feet_dy", "scan_redrag_no_hit", "scan_guard_hover_settle")])
        check(all(k in r["adv"] for k in new) and 16 <= sword <= 20,
              f"A: {case}: {sword} sword rows (pull box {len(r['pull'])} + sword advanced), the 3 bad-spot rows shown")
        hidden = [k for k in ("scan_leader_ring", "scan_near_tie", "scan_mark_n", "scan_mark_sec", "scan_leader_switch",
                              "scan_leader_switch_max", "scan_near_switch", "scan_body_hold", "scan_pet_skip",
                              "scan_no_hit_max", "scan_no_hit_ban", "scan_swing_false_pct", "scan_redrag_drift",
                              "scan_body_margin", "scan_ground_skip", "scan_wall_ban", "scan_zone_stuck_ban",
                              "scan_pull_out_stuck", "scan_guard_miss_ban_max") if k in r["adv"] + r["pull"] + r["basic"]]
        check(not hidden, f"A: {case}: no removed rule shown ({hidden})")
    for case in ("prince/bow", "elf/default", "wizard/default"):
        check(not any(k in now[case]["adv"] for k in new), f"A: {case}: no bad-spot rows")


def _old_tree(rev, tmp):
    """lineage_auto/ of an old commit (git archive) -> its folder, None without git / the commit."""
    out = os.path.join(tmp, rev)
    os.makedirs(out, exist_ok=True)
    try:
        tar = subprocess.run(["git", "-C", ROOT, "archive", rev, "lineage_auto"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(out)
    return out


OLD_SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from lineage_auto.config.models import AppSettings
with open(sys.argv[2], encoding="utf-8") as fh:
    s = AppSettings.from_dict(json.load(fh))
sc = s.accounts[0].scan
with open(sys.argv[3], "w", encoding="utf-8") as fh:
    json.dump(s.to_dict(), fh)
print(json.dumps({"pull_zone_px": sc.pull_zone_px, "leader_stop_px": sc.leader_stop_px,
                  "redrag_no_hit_sec": sc.redrag_no_hit_sec}))
"""


def test_config_both_ways():
    """3: a config saved by .45 opens in .41 / .44 (same values), one saved by them opens in .45 (bad spots default)."""
    from lineage_auto.config.models import AppSettings
    s = AppSettings.from_dict({"accounts": [{"name": "A", "character_class": "prince", "weapon": "sword"}]})
    sc = s.accounts[0].scan
    sc.pull_zone_px, sc.leader_stop_px, sc.redrag_no_hit_sec = 333, 155, 2.5
    sc.bad_spot_sec, sc.bad_spot_max_sec, sc.bad_spot_px = 4.0, 40.0, 25
    tmp = tempfile.mkdtemp(prefix="la45_cfg_")
    try:
        src = os.path.join(tmp, "new.json")
        with open(src, "w", encoding="utf-8") as fh:
            json.dump(s.to_dict(), fh)
        for name, rev in OLD_REVS.items():
            tree = _old_tree(rev, tmp)
            if tree is None:
                print(f"-- {name} ({rev}): no git / commit here, skipped")
                continue
            back = os.path.join(tmp, f"{rev}.json")
            r = subprocess.run([sys.executable, "-c", OLD_SCRIPT, tree, src, back], capture_output=True, text=True,
                               cwd=tmp)
            vals = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None
            check(vals == {"pull_zone_px": 333, "leader_stop_px": 155, "redrag_no_hit_sec": 2.5},
                  f"3: a .45 config opens in {name} with its values ({vals or r.stderr[-300:]})")
            if vals is None:
                continue
            with open(back, encoding="utf-8") as fh:
                again = AppSettings.from_dict(json.load(fh))
            a = again.accounts[0].scan
            check((a.pull_zone_px, a.leader_stop_px, a.bad_spot_sec, a.bad_spot_max_sec, a.bad_spot_px)
                  == (333, 155, 3.0, 30.0, 30),
                  f"3: the file {name} saved opens in .45 (values kept, bad spots at their defaults)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_replay():
    """2 (estimate): every record no worse on stalls / kill_next p90 / non-nearest picks / ground share of the choice."""
    import rc13_11_45_replay as R
    text, res = R.table()
    print(text)
    for key, m in res.items():
        if m is None:
            print(f"-- {key}: {R.RECORDS[key]} not on this machine, NOT replayed")
            continue
        b, a = m["before"], m["after"]
        worse = [c for c in ("stalls", "stall_s", "kill_next_p90", "non_nearest", "ground_pct", "ground_per_min")
                 if a[c] is not None and b[c] is not None and a[c] > b[c]]
        check(not worse, f"2: {key} no worse ({worse or 'all equal or better'})")
        if key == "235812":
            f = next((d for t, d in m["fights"].items() if 152.0 <= t <= 154.0), None)
            o = (f or {}).get("orders_after") or []
            gaps = [y - x for x, y in zip(o + [f["end_after"]] if f else [], (o + [f["end_after"]])[1:] if f else [])]
            check(f is not None and all(g <= 2.5 for g in gaps[:-1]) and max(gaps, default=0) < 3.0,
                  f"2: 235812 fight 153: the order again <= 2.5 s, no 3 s without one ({o})")
            # bosung2 (3): the 28.9 s kill at t 193.8 is not cut at melee_max (the cap check reads the attack cursor)
            f = next((d for t, d in m["fights"].items() if 193.0 <= t <= 194.5), None)
            check(f is not None and f["end_after"] == f["end_before"] and f["outcome_before"] in ("corpse_cursor",
                                                                                                  "chat_kill"),
                  f"2: 235812 t 193.8: fought until it died ({f and (f['end_after'], f['end_before'], f['outcome_before'])})")
        if key == "021539":
            f = next((d for t, d in m["fights"].items() if 272.0 <= t <= 273.5), None)
            check(f is not None and f["end_after"] <= m["melee_max"] + 0.5,
                  f"2: 021539 t 272.8: the lock on a body left within melee_max + 0.5 s ({f and f['end_after']})")
        if key == "124648":
            n = a["ground_spot_30s"][0]
            check(n <= 3, f"2: 124648 no spot hovered to the ground more than 3 times in 30 s ({a['ground_spot_30s']})")


TESTS = [test_settings, test_skip_doubles, test_skip_follows_pet, test_skipped_zone_is_clean, test_order,
         test_hover_verdict, test_person_read, test_config_both_ways, test_replay, test_tab_rows]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print(f"{len(FAILS)} FAILED" if FAILS else "rc13.11.45 tests OK")
    # test_ui / --ui-check: the keyboard package's hook stays in; os._exit avoids 0xC000041D at shutdown
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)
