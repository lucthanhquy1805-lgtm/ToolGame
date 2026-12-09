"""rc13.11.21: a crowded party panel and long names (Support tab), and the pull trip's step unit / default.

Real data (records_game, read only): the most crowded party on this machine is 6 rows (us + 5,
mLQC72HT/rc131116_1208/20261208_193955_hunt f_00005), the longest name 따랑해영아 (5 syllables). No 7+ row frame
exists, so the 9-row (and 10-12 member) frames are made from those real rows.

1. Every visible row is read, down to the map-name label (9 rows at 1280x960); more members than that = rows_hidden.
2. Names: the box reaches past the old 206 px end (a 10-syllable name made from two real ones reads whole); a name
   cut at the box's edge matches its own other reads and the old 126 px picture of it; two people sharing a start
   (따랑해영아 / 따랑해형 and the long one / 따랑해영아) <= 0.41.
3. Support feature: a party round reaches 8 members (no 7-row cap), 10 ticked saved members; party_rows_hidden.
4. UI: 12 saved members - the Support page scrolls, pictures shrunk to PIC_W, the typed name is the table label.
5. Pull: drift.iso_steps / steps_px are the one step unit (tank.steps, pull_trip), melee_pull off for old configs.

Run: python tests/test_rc13_11_21.py
"""
import glob
import os
import sys

import cv2
import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lineage_auto.vision import party_bars as pb  # noqa: E402

FAILS = []
READ = pb.read_panel  # the real reader (test_support.setup replaces the module's)
REC = os.path.join(ROOT, "records_game", "mLQC72HT", "rc131116_1208")
CROWDED = os.path.join(REC, "20261208_193955_hunt", "f_00005.jpg")  # 6 rows, 따랑해영아 on row 3


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _frame():
    f = cv2.imread(CROWDED)
    return None if f is None else f


def _strip(i):
    return pb.row_top(i), pb.row_top(i) + pb.PANEL_PITCH


def crowded(rows=9):
    """The real 6-row frame with rows 6.. copied from real rows 1-5 (the panel grows down over the scene)."""
    f = _frame().copy()
    for i in range(6, rows):
        a, b = _strip(1 + (i - 6) % 5)
        c, d = _strip(i)
        if d > f.shape[0]:
            break
        f[c:d, :240] = f[a:b, :240]
    return f


def long_name(f, row=3, rep=2):
    """Row ``row``'s name written ``rep`` times in a row (따랑해영아 x 2 = 10 syllables, past the old 206 px end)."""
    f = f.copy()
    top = pb.row_top(row)
    by = pb.bar_y(row)
    y0, y1 = by - pb.NAME_BOX[2], by - pb.NAME_BOX[3]
    name = f[y0:y1, 80:182].copy()  # 따랑해영아 ends at x ~180
    for k in range(1, rep):
        x = 80 + 102 * k
        if x + 102 > f.shape[1]:
            break
        f[y0:y1, x:x + 102] = name
    assert top < y0
    return f


def _sig(frame, row):
    return next((r["sig"] for r in pb.read_panel(frame) if r["row"] == row), None)


def test_rows():
    f = _frame()
    if f is None:
        print("-- skipped: the frames of", CROWDED, "are not on this machine")
        return
    real = pb.read_panel(f)
    check([r["row"] for r in real] == [0, 1, 2, 3, 4, 5], f"real frame: 6 rows read ({[r['row'] for r in real]})")
    check(not pb.rows_hidden(real, f.shape[0]), "real 6 rows: nothing hidden")
    check(pb.max_rows(960) == 9, f"9 rows fit over the map name at 1280x960 ({pb.max_rows(960)})")
    big = crowded(9)
    rows = pb.read_panel(big)
    check([r["row"] for r in rows] == list(range(9)), f"9-row frame: every row read ({[r['row'] for r in rows]})")
    check(all(r["sig"] for r in rows[1:]), "every member row has a name picture")
    check(pb.rows_hidden(rows, big.shape[0]), "a member on the last row that fits = rows_hidden (10-12 members)")
    for n in (10, 12):  # the panel runs under the HUD: the rows over it are read, never the HUD as a row
        rr = pb.read_panel(crowded(n))
        check(len(rr) == 9 and pb.rows_hidden(rr, 960), f"{n} members: 9 rows read + hidden ({len(rr)})")


def test_names():
    f = _frame()
    if f is None:
        return
    rows = {r["row"]: r["sig"] for r in pb.read_panel(f)}
    w = max(pb.sig_width(s) for s in rows.values() if s and s != "self")
    print(f"   longest real name: {w} px (따랑해영아)")
    check(95 <= w <= 110, f"따랑해영아 read to its end ({w} px from x 80: ends at x ~180)")
    other = pb.read_panel(cv2.imread(os.path.join(REC, "20261208_201900_hunt", "f_00001.jpg")))
    same = {r["row"]: r["sig"] for r in other}
    check(pb.sig_similarity(rows[3], same[3]) >= pb.SIG_SAME + 0.1, "따랑해영아 in two hunts: the same")
    check(pb.sig_similarity(rows[3], rows[4]) <= 0.41, f"따랑해영아 / 따랑해형 (shared start): two people "
                                                       f"({pb.sig_similarity(rows[3], rows[4]):.2f})")
    big = long_name(f)
    ls = _sig(big, 3)
    lw = pb.sig_width(ls)
    check(lw >= 200, f"a 10-syllable name reads past the old 206 px end ({lw} px from x 80)")
    big2 = long_name(cv2.imread(os.path.join(REC, "20261208_201900_hunt", "f_00001.jpg")))
    check(pb.sig_similarity(ls, _sig(big2, 3)) >= pb.SIG_SAME, "the long name in another scene: the same")
    check(pb.sig_similarity(ls, rows[3]) <= 0.41, "the long name / 따랑해영아 (its start): two people")
    cut = long_name(f, rep=4)  # 20 syllables: runs past the box
    cs = _sig(cut, 3)
    check(pb.sig_cut(cs) is not None, f"a name past the box is cut at its edge ({pb.sig_cut(cs)})")
    cs2 = _sig(long_name(cv2.imread(os.path.join(REC, "20261208_201900_hunt", "f_00001.jpg")), rep=4), 3)
    check(pb.sig_similarity(cs, cs2) >= pb.SIG_SAME, "the cut name in another scene: the same member")
    old = pb._sig_str(pb.sig_image(cs)[:, :pb.OLD_NAME_W] > 0)  # what an older build saved (126 px)
    check(pb.sig_width(old) > 0 and pb.sig_similarity(old, cs) >= pb.SIG_SAME,
          f"an old 126 px picture of it = the same member ({pb.sig_similarity(old, cs):.2f})")
    check(pb.sig_similarity(old, rows[3]) <= 0.41, "the old picture is not 따랑해영아")
    check(pb.sig_image(old).shape == (pb.NAME_BOX[2] - pb.NAME_BOX[3], pb.NAME_BOX[1] - pb.NAME_BOX[0]),
          "an old picture reads back at the new box size")


def test_round_8_members():
    import test_support as ts
    from lineage_auto.config.models import SupportMember, SupportSpell
    spell = SupportSpell(role="buff", name="chay nhanh", icon="haste", page="F1", key="F6", target="party",
                         repeat_sec=1500, enabled=True, order="key_click")
    rng = np.random.default_rng(21)
    x0, x1, dy0, dy1 = pb.NAME_BOX
    sigs = [None] + [pb._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.75) for _ in range(10)]
    party = ts.Party([100] * 9, sigs=sigs)  # us + 8 on screen (rows 7, 8 were past the old 7-row cap)
    feat, ctx, clock, events, rect = ts.setup(party, spells=[spell])
    ctx.account.support.members = [SupportMember(sig=s, name=f"m{i}", only=True) for i, s in enumerate(sigs[1:], 1)]
    for _ in range(14):
        feat.tick(rect)
        clock.now += 0.5
    who = [e["who"] for e in events if e["kind"] == "buff_cast"]
    check(sorted(who) == list(range(1, 9)), f"10 ticked members, 8 on screen: one round reaches all 8 ({who})")
    rd = [e for e in events if e["kind"] == "buff_round"]
    check(rd and len(rd[0]["done"]) == 8, f"buff_round done 8 ({rd[:1]})")
    # the hidden flag from a real crowded frame
    ctx.state.pop("party_rows_hidden", None)
    big = crowded(9)
    feat._grab = lambda r: big
    pb.read_panel = READ  # test_support.setup fakes it (on the module); the real reader on the real frame
    feat.tick(rect)
    check(ctx.state.get("party_rows_hidden") == 9 and any(e["kind"] == "party_rows_hidden" for e in events),
          f"9 rows on screen: party_rows_hidden ({ctx.state.get('party_rows_hidden')})")


def test_ui_12():
    import json
    import tempfile
    import tkinter as tk
    from lineage_auto import app_paths
    from lineage_auto.config.models import SupportMember
    tmp = tempfile.mkdtemp(prefix="la_ui21_")
    app_paths.data_path = lambda name: os.path.join(tmp, name)
    json.dump({"lang": "vi", "accounts": [{"name": "A", "character_class": "wizard"}]},
              open(os.path.join(tmp, app_paths.CONFIG_FILE), "w", encoding="utf-8"))
    from lineage_auto.ui.main_window import MainWindow
    from lineage_auto.ui.panels import support_panel
    root = tk.Tk()
    try:
        app = MainWindow(root)
        tab = app.current_tab
        rng = np.random.default_rng(3)
        x0, x1, dy0, dy1 = pb.NAME_BOX
        wide = np.zeros((dy0 - dy1, x1 - x0), bool)
        wide[3:20, 2:245] = rng.random((17, 243)) > 0.5  # a name across the whole new box
        tab.account.support.members = [SupportMember(sig=pb._sig_str(wide if i == 0 else rng.random(wide.shape) > 0.8),
                                                     name=f"Tên {i}") for i in range(12)]
        tab.notebook.select(UI_INDEX(tab))
        tab.support._member_draw()
        root.geometry("1000x700")
        root.update()
        body = tab.pages["support"]
        canvas = body.master
        check(len(tab.support.mvars) == 12, f"12 members drawn ({len(tab.support.mvars)})")
        check(body.winfo_reqheight() > canvas.winfo_height() > 1 and
              float(str(canvas.cget("scrollregion")).split()[3]) >= body.winfo_reqheight(),
              f"the Support page scrolls ({body.winfo_reqheight()} px in {canvas.winfo_height()})")
        check(all(p is None or p.width() <= support_panel.PIC_W for p in tab.support._pics),
              f"name pictures shrunk to {support_panel.PIC_W} px ({max(p.width() for p in tab.support._pics if p)})")
        tab.session.ctx.state["party_rows_hidden"] = 9
        tab.support.set_busy(False)
        check("9" in tab.support.lbl_hidden.cget("text"), "orange line: the panel ran out of screen")
    finally:
        root.destroy()


def UI_INDEX(tab):
    from lineage_auto.config.models import UI_TABS
    return list(UI_TABS).index("support")


def test_who_typed_name():
    import test_support as ts
    from lineage_auto.config.models import SupportMember
    sigs = [None, pb._sig_str(np.random.default_rng(1).random((25, 250)) > 0.7)]
    party = ts.Party([100, 100], sigs=sigs)
    feat, ctx, clock, events, rect = ts.setup(party, spells=[])
    ctx.account.support.members = [SupportMember(sig=sigs[1], name="Hiệp sĩ")]
    rows = feat.identify([dict(r) for r in party.rows])
    check(feat._who(rows[1]) == "Hiệp sĩ", f"the typed name labels the member x buff table ({feat._who(rows[1])})")


def test_pull_steps():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import pull_trip, tank
    from lineage_auto.vision import drift
    check(abs(drift.iso_steps(200, 0) - 10) < 1e-9 and abs(drift.iso_steps(0, 100) - 10) < 1e-9,
          "1 step = 20 px across / 10 px up-down (iso_steps)")
    check(abs(drift.steps_px(27, 1, 0) - 540) < 1e-6 and abs(drift.steps_px(27, 0, 1) - 270) < 1e-6,
          "S 27 = 540 px across / 270 px up-down (steps_px)")
    check(abs(tank.steps((0, 0), (200, 100)) - drift.iso_steps(200, 100)) < 1e-9, "tank.steps = iso_steps")
    check(abs(pull_trip.px_per_step(0) - 20) < 1e-9, "pull_trip.px_per_step = steps_px")
    check(not ScanSettings.from_dict({"melee_pull": True, "tank_pull": True}).melee_pull,
          "an rc13.11.20 config with the pull on: off (rc13.11.21 default)")
    check(ScanSettings.from_dict({"melee_pull": True, "melee_pull_rev": 1}).melee_pull, "turned on by hand: kept")
    check(ScanSettings.from_dict({"pull_steps": 60}).pull_steps == 60, "S up to 60")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print(f"{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)
