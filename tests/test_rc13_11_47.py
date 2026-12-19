"""rc13.11.47: the knight (melee_guard) after the real runs of 19/12 (mG1RN30H/rc131146_1219_1308 + _1356).
- (A) the small window (956x717, virtual frame): no bot change. The checks below keep the evidence: the EXP reader ticks on
  exactly the frames whose EXP crop changed (it misses nothing on the upscaled picture), and the bot's own pace (fight_hz,
  probe interval, drags per hit second) is the 1280 one. Pictures not committed: skipped without them.
- (B) the raised "zone clean" wait: scan.pull_clean_max_sec (was CLEAN_RAISE_MAX_SEC 4.0), a kill puts it back to
  pull_clean_sec (e2e g43), a person_mark box is marked before the clean clock reads the zone (e2e g43).
- bow / elf / wizard: their Hunt / Support tab rows as tests/data/hunt_tab_rows_e596930.json.
- replay estimate: tests/rc13_11_47_replay.py on the 11 records (no record worse than the .46 estimate; 134444's five stalls
  with an empty zone become trips).
Run: python tests/test_rc13_11_47.py"""
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []
BASE = os.path.join(ROOT, "records_game", "mG1RN30H")
SMALL = os.path.join(BASE, "rc131146_1219_1308", "20261219_130811_hunt")
BIG = [os.path.join(BASE, "rc131146_1219_1356", x) for x in ("20261219_134444_hunt", "20261219_135251_hunt")]


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _jsonl(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def test_settings():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.ui import i18n
    from lineage_auto.ui.panels import scan_panel
    check(ScanSettings().pull_clean_max_sec == 4.0, "B: pull_clean_max_sec default 4.0 (the old constant)")
    check(ScanSettings.from_dict({}).pull_clean_max_sec == 4.0 and ScanSettings.from_dict(
        {"pull_clean_max_sec": 99}).pull_clean_max_sec == 60.0, "B: an old config loads 4.0, the loader clamps 0-60")
    check("pull_clean_max_sec" in scan_panel.PULL_FIELDS and "pull_clean_max_sec" in [f[0] for f in scan_panel.FIELDS],
          "B: a row in the pull box (sword only)")
    for lang in ("ko", "en", "vi"):
        t = i18n.I18N.get(lang)
        if t is None:
            break
        check(all(k in t for k in ("scan_pull_clean_max", "scan_pull_clean_max_tip")), f"B: {lang} label + tooltip")


def test_raise_and_reset():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    sc.pull_clean_sec = 1.5
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    ev = []
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={}, recorder=None)
    g._event = lambda kind, **d: ev.append((kind, d))
    g.clean_need = None
    seq = []
    for _ in range(3):
        g._raise_clean(0.5)
        seq.append(g._clean_need())
    check(seq == [3.0, 4.0, 4.0], f"B: 1.5 -> 3 -> 4 at the default max ({seq})")
    sc.pull_clean_max_sec, g.clean_need = 6.0, None
    seq = []
    for _ in range(3):
        g._raise_clean(0.5)
        seq.append(g._clean_need())
    check(seq == [3.0, 6.0, 6.0], f"B: pull_clean_max_sec 6 -> 1.5 -> 3 -> 6 ({seq})")
    check(not hasattr(mg, "CLEAN_RAISE_MAX_SEC"), "B: no hidden constant left")


def test_tab_rows():
    import test_rc13_11_45 as T45
    with open(T45.ROWS_BASE, encoding="utf-8") as fh:
        base = json.load(fh)
    now = T45._tab_rows()
    for case in ("prince/bow", "elf/default", "wizard/default"):
        check(now[case] == base[case], f"bow / wizard: {case} Hunt / Support tab rows as in e596930")
    for case in ("prince/sword", "knight/default"):
        check("scan_pull_clean_max" in now[case]["pull"], f"B: {case} shows the max wait in the pull box")


def test_a_exp_reader():
    """(A): on the saved frames the reader ticks exactly where the EXP crop changed - at 956x717 too."""
    import cv2
    import numpy as np
    from lineage_auto.vision import exp_watch
    for d in [SMALL] + BIG:
        if not os.path.exists(os.path.join(d, "f_00001.jpg")):
            print(f"   {os.path.basename(d)}: pictures not on this machine - skipped")
            continue
        w, ticks, raw, prev, n = exp_watch.ExpWatch(), 0, 0, None, 0
        for f in _jsonl(d, "frames.jsonl"):
            img = cv2.imread(os.path.join(d, f["file"]))
            if img is None:
                continue
            c = exp_watch.crop(img)
            n += 1
            ticks += bool(w.observe(c))
            g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(int)
            raw += prev is not None and int(np.count_nonzero(np.abs(g - prev) > 40)) >= exp_watch.TICK_PX
            prev = g
        check(ticks == raw, f"A: {os.path.basename(d)}: reader ticks {ticks} = frames whose EXP crop changed {raw} "
                            f"({n} frames)")


def test_a_same_pace():
    """(A): the bot's own pace in the small window is the 1280 one (the game took longer, not the bot)."""
    if not all(os.path.exists(os.path.join(d, "summary.json")) for d in [SMALL] + BIG):
        print("   records not on this machine - skipped")
        return
    pace = {}
    for d in [SMALL] + BIG:
        with open(os.path.join(d, "summary.json"), encoding="utf-8") as fh:
            sm = json.load(fh)
        ev = _jsonl(d, "events.jsonl")
        probes = [e["t"] for e in ev if e["kind"] == "hover_probe"]
        gaps = sorted(b - a for a, b in zip(probes, probes[1:]) if b - a < 1.0)
        pace[os.path.basename(d)[9:15]] = (sm.get("fight_hz"), round(gaps[len(gaps) // 2], 2), sm.get("self_active_pct"))
    print(f"   (fight_hz, probe gap p50 s, self_active %): {pace}")
    s, bigs = pace["130811"], [v for k, v in pace.items() if k != "130811"]
    check(all(abs(s[0] - b[0]) <= 1.0 and abs(s[1] - b[1]) <= 0.05 and abs(s[2] - b[2]) <= 6 for b in bigs),
          "A: fight_hz / probe interval / own swing share within 1 Hz / 50 ms / 6 points of the 1280 runs")


def test_replay():
    import rc13_11_47_replay as R
    text, res = R.table()
    print(text)
    for key, m in res.items():
        if not m:
            continue
        b, a = m["before"], m["after"]
        worse = [c for c, _n in R.COLS if c in ("stalls", "stall_s", "kill_next_p90", "ground_per_min", "non_nearest")
                 and a[c] is not None and b[c] is not None and a[c] > b[c]]
        check(not worse, f"replay {key}: no column worse than .46 ({worse})")
    m = res.get("134444")
    if m:
        left = [s for s in m["stalls"] if s[2] is None and any(abs(s[0] - t) <= 0.5 for t in (136.3, 163.7, 181.3, 203.7, 284.4))]
        check(not left, f"B: 134444 t 136.3 / 163.7 / 181.3 / 203.7 / 284.4 become trips ({m['stalls']})")


TESTS = [test_settings, test_raise_and_reset, test_tab_rows, test_a_exp_reader, test_a_same_pace, test_replay]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print(f"{len(FAILS)} FAILED" if FAILS else "rc13.11.47 tests OK")
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)  # test_ui's keyboard hook (see test_rc13_11_45)
