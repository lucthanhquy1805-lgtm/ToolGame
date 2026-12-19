"""rc13.11.48: the knight (melee_guard) standing off its guard spot (mG1RN30H/rc131147_1219_1611/20261219_162234_hunt, json).
- diagnosis: after a fight melee_guard.spot() puts the spot on the line leader feet -> us at leader_stop_px; at t 17.4-33.2 we
  stood 34 px past it toward the leader's feet, so the walk click (the spot itself, under MAX_CLICK_PX) lay on our own
  sprite (targeting.in_self) in every frame - the game does not walk there, the crown never moved.
- fix: scan.home_px (was HOME_PX 30), home_settle_sec 1.0 / home_settle_px 100: walk clicks since we left the spot and the
  ground still that long within that far = the spot moves here (event guard_spot_settle, e2e g44); standing off the spot
  logs idle_detail why not_home + spot_px.
- bow / elf / wizard: their Hunt / Support tab rows as tests/data/hunt_tab_rows_e596930.json.
- replay estimate: tests/rc13_11_48_replay.py on the 12 records (no column worse than .47; 162234 t 17.4 / 117.1 / 143.7 end
  in a trip or <= 3 s, fewer empty-zone gaps off the spot; 134444 keeps its 5 trips).
Run: python tests/test_rc13_11_48.py"""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131147_1219_1611", "20261219_162234_hunt")


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _jsonl(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def test_settings():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    from lineage_auto.ui import i18n
    from lineage_auto.ui.panels import scan_panel
    d, old = ScanSettings(), ScanSettings.from_dict({})
    check((d.home_px, d.home_settle_sec, d.home_settle_px) == (mg.HOME_PX, 1.0, 100) == (
        old.home_px, old.home_settle_sec, old.home_settle_px), "defaults 30 / 1.0 / 100, an old config loads them")
    big = ScanSettings.from_dict({"home_px": 999, "home_settle_sec": 99, "home_settle_px": -5})
    check((big.home_px, big.home_settle_sec, big.home_settle_px) == (200, 30.0, 0), "the loader clamps them")
    names = [f[0] for f in scan_panel.FIELDS]
    check(all(n in names and n in scan_panel.SWORD_ONLY for n in ("home_px", "home_settle_sec", "home_settle_px")),
          "Hunt tab rows, sword only")
    for lang in ("ko", "en", "vi"):
        t = i18n.I18N.get(lang)
        if t is None:
            break
        check(all(k in t for k in ("scan_home_px", "scan_home_px_tip", "scan_home_settle", "scan_home_settle_tip",
                                   "scan_home_settle_px", "scan_home_settle_px_tip")), f"{lang} labels + tooltips")


def test_tab_rows():
    import test_rc13_11_45 as T45
    with open(T45.ROWS_BASE, encoding="utf-8") as fh:
        base = json.load(fh)
    now = T45._tab_rows()
    for case in ("prince/bow", "elf/default", "wizard/default"):
        check(now[case] == base[case], f"bow / wizard: {case} Hunt / Support tab rows as in e596930")
    for case in ("prince/sword", "knight/default"):
        check("scan_home_settle" in json.dumps(now[case], ensure_ascii=False), f"{case} shows the settle rows")


def test_diagnosis():
    """t 17.4-33.2: the guard spot (on the line to us) is on our own sprite in every frame, the crown never moved."""
    if not os.path.exists(os.path.join(REC, "frames.jsonl")):
        print("   162234 not on this machine - skipped")
        return
    from lineage_auto.features.targeting import in_self
    rows = []
    for f in _jsonl(REC, "frames.jsonl"):
        z = f.get("zone") or {}
        if not (17.4 < f["t"] < 33.2) or not z.get("c"):
            continue
        ch, c, stop = f["char"], z["c"], z["stop"]
        n = math.dist(ch, c)
        spot = (c[0] + (ch[0] - c[0]) * stop / n, c[1] + (ch[1] - c[1]) * stop / n)
        rows.append((f["t"], round(n - stop, 1), [round(spot[0]), round(spot[1])], in_self(spot, ch), z.get("crown"),
                     any(m[2] for m in z.get("mobs") or ())))
    print(f"   (t, px past the spot, click point, on our sprite, crown, zone monster): {rows[:3]} ... {len(rows)} frames")
    check(rows and all(r[3] and 30 < r[1] < 40 and not r[5] for r in rows),
          "162234 t 17.4-33.2: zone empty, 30-40 px off the spot, the click point on our own sprite in every frame")
    check(len({tuple(r[4]) for r in rows if r[4]}) <= 3, "... and the crown stood still (we never moved)")


def test_replay():
    import rc13_11_48_replay as R
    text, res = R.table()
    print(text)
    for key, m in res.items():
        if not m:
            continue
        b, a = m["before"], m["after"]
        worse = [c for c, _n in R.R47.COLS if a[c] is not None and b[c] is not None and a[c] > b[c]]
        check(not worse, f"replay {key}: no column worse than .47 ({worse})")
        check(len(m["gaps_after"]) <= len(m["gaps_before"]), f"replay {key}: empty-zone gaps off the spot not more "
                                                             f"({len(m['gaps_before'])} -> {len(m['gaps_after'])})")
    m = res.get("162234")
    if m:
        for t0 in (17.4, 117.1, 143.7):
            s = next((s for s in m["stalls_after"] if abs(s[0] - t0) <= 0.5), None)
            g = next((g for g in m["gaps_after"] if abs(g[0] - t0) <= 0.5), None)
            check((s is not None and s[2] is not None) or (s is None and g is None),
                  f"162234 t {t0}: a trip or <= 3 s (stall (t, gap, trip at) {s}, empty gap {g})")
        check(len(m["gaps_after"]) < len(m["gaps_before"]), f"162234: fewer empty-zone gaps off the spot "
                                                            f"({len(m['gaps_before'])} -> {len(m['gaps_after'])})")
    m = res.get("134444")
    if m:
        left = [s for s in m["stalls_after"] if s[2] is None and any(abs(s[0] - t) <= 0.5 for t in
                                                                      (136.3, 163.7, 181.3, 203.7, 284.4))]
        check(not left, f"134444 keeps the .47 trips ({m['stalls_after']})")


TESTS = [test_settings, test_tab_rows, test_diagnosis, test_replay]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print(f"{len(FAILS)} FAILED" if FAILS else "rc13.11.48 tests OK")
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)  # test_ui's keyboard hook (see test_rc13_11_45)
