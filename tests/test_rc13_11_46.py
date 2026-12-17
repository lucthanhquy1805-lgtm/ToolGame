"""rc13.11.46: the knight (melee_guard, a sword with a leader) - two fixes after the real run of .45.2, plus "the one you hit
must die".
- Fix 1: a zone box with a party HP bar / blue name right over its head (melee_guard.person_mark: scan.head_mark_px over the
  box top, HEAD_IN_PX into it, HEAD_COL_PX across) is a person: skipped unhovered (a bad spot that follows its box). Real
  frames of mG1RN30H/rc131145_1217_2057 (pictures not committed: those checks are skipped without them).
- Fix 2: combat._near_switch - a lock not hit yet, no nearer approach_stuck_sec, a zone monster within melee_reach_px of us
  -> near_switch (e2e g40; g6 = no monster next to us: the .45.2 walk).
- hit = fought to death: combat._hit_lost (a hit lock whose box went: a box at it / the attack cursor = on, a corpse = dead,
  ground + no box lock_lost_sec = gone_hit); e2e g41 / g42.
- bow / elf / wizard: their Hunt / Support tab rows as tests/data/hunt_tab_rows_e596930.json; members() unchanged.
- replay estimate: tests/rc13_11_46_replay.py on the 8 records (no record worse than the .45.2 estimate).
Run: python tests/test_rc13_11_46.py"""
import json
import math
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131145_1217_2057")


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def test_settings():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.ui.panels import scan_panel
    check(ScanSettings().head_mark_px == 35, "1: head_mark_px default 35")
    check(ScanSettings.from_dict({}).head_mark_px == 35 and ScanSettings.from_dict({"head_mark_px": 999}).head_mark_px == 200
          and ScanSettings.from_dict({"head_mark_px": -5}).head_mark_px == 0, "1: an old config loads 35, the loader clamps 0-200")
    check("head_mark_px" in scan_panel.SWORD_ONLY, "1: the Hunt tab row is sword only")


def test_tab_rows():
    import test_rc13_11_45 as T45
    with open(T45.ROWS_BASE, encoding="utf-8") as fh:
        base = json.load(fh)
    now = T45._tab_rows()
    for case in ("prince/bow", "elf/default", "wizard/default"):
        check(now[case] == base[case], f"bow / wizard: {case} Hunt / Support tab rows as in e596930")
    for case in ("prince/sword", "knight/default"):
        check("scan_head_mark" in now[case]["adv"], f"1: {case} shows 'Khoảng trên đầu'")


def test_person_mark_units():
    from lineage_auto.features.melee_guard import person_mark
    from lineage_auto.vision.yolox_mobs import Pt
    p = Pt(600, 400, 430)  # top 370
    check(person_mark(p, [(600, 350)], 35) == "bar", "1: a bar 20 px over the box top, same column = a person")
    check(person_mark(p, [(612, 372)], 35) == "bar", "1: a bar 2 px into the top, 12 px across = a person")
    check(person_mark(p, [(630, 350)], 35) is None, "1: a bar 30 px across (the person beside it) = not this box")
    check(person_mark(p, [(600, 330)], 35) is None, "1: a bar 40 px over the top (a person standing behind) = not it")
    check(person_mark(p, [(600, 380)], 35) is None, "1: a bar 10 px INSIDE the box (a person in front of the orc) = not it")
    check(person_mark(p, [(600, 350)], 0) is None, "1: head_mark_px 0 = off (only a bar at the top line itself)"
          if person_mark(p, [(600, 370)], 0) == "bar" else "1: head_mark_px 0 = off")


def test_own_bar():
    """head_bars leaves our own bar out (the blue MP bar under it, or its fixed place) and keeps a member's beside it."""
    import cv2
    from lineage_auto.vision import party_bars
    f = os.path.join(REC, "20261217_231147_hunt", "f_00051.jpg")
    img = cv2.imread(f) if os.path.exists(f) else None
    if img is None:
        print("-- f_00051 not on this machine: skipped")
        return
    bars = party_bars.head_bars(img, (640, 380))
    check(not any(abs(cx - 638) <= 10 and abs(y - 292) <= 10 for cx, y in bars), f"1: our own bar left out ({bars})")
    check(any(abs(cx - 677) <= 5 and abs(y - 281) <= 3 for cx, y in bars), "1: the member's bar 37 px beside ours kept")


def _zone(rec, name):
    import cv2
    p = os.path.join(REC, rec)
    img = cv2.imread(os.path.join(p, name)) if os.path.exists(os.path.join(p, name)) else None
    if img is None:
        return None, None
    with open(os.path.join(p, "frames.jsonl"), encoding="utf-8") as fh:
        e = next(x for x in map(json.loads, fh) if x["file"] == name)
    return img, e


def _marks(img, e):
    from lineage_auto.features.melee_guard import person_mark
    from lineage_auto.vision import party_bars
    from lineage_auto.vision.yolox_mobs import Pt
    bars = party_bars.head_bars(img, e["char"])
    return {tuple(h): person_mark(Pt(h[0], h[1], m[1]), bars, 35, 1.0, img)
            for h, m in zip(e["hits"], e["zone"]["mobs"]) if m[2]}


def test_real_frames():
    """1: the prompt's pictures - persons skipped, the orcs next to the party kept (and still the pick)."""
    from lineage_auto.features import melee_guard as mg
    cases = {("20261217_231147_hunt", "f_00054.jpg"): {"keep": [(606, 497), (474, 372)], "first": (606, 497)},
             ("20261217_231700_hunt", "f_00018.jpg"): {"keep": [(602, 414), (560, 408), (609, 254)]},
             ("20261217_231700_hunt", "f_00015.jpg"): {"keep": [(609, 342)]},  # the orc next to us (t 18.8)
             ("20261217_231700_hunt", "f_00016.jpg"): {"keep": [(647, 522)], "skip": [(637, 454)]},
             ("20261217_231700_hunt", "f_00091.jpg"): {"skip": [(501, 288)]},  # t 105.2: only people in the zone
             ("20261217_231147_hunt", "f_00052.jpg"): {"skip": [(642, 263)]}}  # the blue name 사랑을흥칠됨
    for (rec, name), want in cases.items():
        img, e = _zone(rec, name)
        if img is None:
            print(f"-- {rec}/{name} not on this machine: skipped")
            continue
        m = _marks(img, e)
        for p in want.get("keep", ()):
            check(m.get(p) is None, f"1: {rec[9:15]} {name} {p} (an orc) is not marked ({m.get(p)})")
        for p in want.get("skip", ()):
            check(m.get(p) in ("bar", "name"), f"1: {rec[9:15]} {name} {p} (a person) is marked ({m.get(p)})")
        if "first" in want:
            c = e["zone"]["c"]
            mobs = [(tuple(h), math.hypot(h[0] - c[0], m_[1] - c[1])) for h, m_ in zip(e["hits"], e["zone"]["mobs"])
                    if m_[2] and m[tuple(h)] is None]
            first = mg.order(mobs, e["char"])[0][0]
            check(first == want["first"], f"1: {name}: the orc archer by the party is still the first pick ({first})")


def _guard_stub(frame, hits, feet=(559.0, 470.0)):
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    ev = []
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={}, running=True,
                                  recorder=types.SimpleNamespace(event=lambda kind, **d: ev.append((kind, d))))
    g.tg = types.SimpleNamespace(leader=None, _players=[], _team=[], on_player=lambda p: None)
    g.skips, g.misses, g.zc_src = [], [], "screen"
    g._zc = lambda w=None: feet
    g._frame, g._last_hits = frame, hits
    return g, ev


def test_no_hover_on_person():
    """1: _person_marks skips the person box (no hover: _fight's candidates leave it out), its skip follows the box."""
    from lineage_auto.vision.yolox_mobs import Pt
    img, e = _zone("20261217_231700_hunt", "f_00091.jpg")
    if img is None:
        print("-- f_00091 not on this machine: skipped")
        return
    hits = [Pt(h[0], h[1], m[1]) for h, m in zip(e["hits"], e["zone"]["mobs"])]
    g, ev = _guard_stub(img, hits)
    g._person_marks([(501, 288)], e["char"], 1.0)
    check(g.skipped((501, 288)), "1: the person box is skipped (never hovered)")
    check(any(k == "person_mark" for k, _d in ev) and any(k == "bad_spot" and d.get("why") == "person_mark" for k, d in ev),
          f"1: events person_mark + bad_spot person_mark ({[k for k, _d in ev]})")
    g._follow_skips([(521, 292)], 1.0)  # the person stepped 20 px
    check(g.skipped((521, 292)), "1: the skip follows the person's box (FOLLOW_SKIPS)")


def test_near_switch_rules():
    """2: combat._near_switch only for a lock not hit (_near_ok), after approach_stuck_sec, with melee_guard's B."""
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features.combat import CombatFeature
    c = CombatFeature.__new__(CombatFeature)
    ev = []
    state = {"guard_near_b": lambda char, anchor, rect: ((620, 400), 50.0)}
    c.ctx = types.SimpleNamespace(state=state, recorder=types.SimpleNamespace(event=lambda k, **d: ev.append(k)),
                                  account=types.SimpleNamespace(scan=ScanSettings()))
    c._event = lambda kind, **d: ev.append(kind)
    rect = types.SimpleNamespace(w=1280, h=960)
    c._near_ok = True
    check(c._near_switch((640, 380), (700, 200), rect, 10.0, 11.0) is None, "2: not before approach_stuck_sec (1.0 < 1.5 s)")
    check(c._near_switch((640, 380), (700, 200), rect, 10.0, 11.6) == ((620, 400), 50.0), "2: after it, B next to us")
    c._near_ok = False
    check(c._near_switch((640, 380), (700, 200), rect, 10.0, 20.0) is None, "2: a lock already hit never switches")
    c._near_ok = True
    state["guard_near_b"] = lambda char, anchor, rect: None
    check(c._near_switch((640, 380), (700, 200), rect, 10.0, 20.0) is None, "2: no monster next to us = no switch (.45.2)")


def test_hit_lost():
    """bosung (1): a hit lock whose box went - a box at it = on, attack = on, corpse = dead, ground lock_lost_sec = gone_hit."""
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features.combat import CombatFeature
    c = CombatFeature.__new__(CombatFeature)
    ev, drags = [], []
    c.ctx = types.SimpleNamespace(state={}, account=types.SimpleNamespace(scan=ScanSettings()),
                                  input=types.SimpleNamespace(move=lambda *a: None))
    c._event = lambda kind, **d: ev.append((kind, d))
    c._chat_drop = lambda rect: (300, 940)
    c._drag_to_chat = lambda x, y, why="": drags.append(why)
    rect = types.SimpleNamespace(w=1280, h=960, to_screen=lambda x, y: (x, y))
    c.targeting = types.SimpleNamespace(last_monsters=[(630, 330)])
    c._hit_ground_t, c._dragged, c._alive_t = None, (1, 1), 0.0
    r = c._hit_lost(rect, (610, 320), 100.0)
    check(r is not None and r[0] == "alive" and r[1] == (630, 330) and drags == ["hit_lost"],
          f"1: a box within lock_track_px = the lock, dragged again ({r})")
    c.targeting.last_monsters = []
    for kind, want in (("attack", "alive"), ("corpse", "corpse_cursor")):
        c._probe_at = lambda rect, p, k=kind: k
        r = c._hit_lost(rect, (610, 320), 100.0)
        check(r is not None and r[0] == want, f"1: no box, the hover reads {kind} -> {want} ({r and r[0]})")
    c._probe_at = lambda rect, p: "ground"
    c._hit_ground_t = None
    check(c._hit_lost(rect, (610, 320), 100.0) is None, "1: ground once = not gone yet")
    check(c._hit_lost(rect, (610, 320), 100.5) is None, "1: ground 0.5 s < lock_lost_sec = not gone yet")
    r = c._hit_lost(rect, (610, 320), 101.05)
    check(r is not None and r[0] == "gone_hit", f"1: ground + no box lock_lost_sec (1.0) = gone_hit ({r})")
    from lineage_auto.features import combat
    check("gone_hit" in combat.DEATH_OUTCOMES and combat.LOCK_LEFT_WHY.get("gone_hit") == "dead"
          and "gone_hit" not in combat.KILL_OUTCOMES, "1: gone_hit = gone (not a kill booked)")


def test_members_unchanged():
    """members() (bow / wizard support / every class) gives the same anchors on real frames after the _red_bars split."""
    import cv2
    from lineage_auto.vision import party_bars
    f = os.path.join(REC, "20261217_231147_hunt", "f_00051.jpg")
    img = cv2.imread(f) if os.path.exists(f) else None
    if img is None:
        print("-- f_00051 not on this machine: skipped")
        return
    # 99f5ec7's members() on this picture (run on a worktree of that commit)
    check(party_bars.members(img, (640, 380)) == [(180, 466), (441, 397), (481, 498), (561, 451)],
          f"members() as in 99f5ec7 on 231147 f_00051 ({party_bars.members(img, (640, 380))})")


def test_replay():
    """3: no record worse than the .45.2 estimate; the prompt's points."""
    import rc13_11_46_replay as R
    text, res = R.table()
    print(text)
    print(R.hit_table(res))
    for key, m in res.items():
        if m is None:
            print(f"-- {key}: not on this machine, NOT replayed")
            continue
        b, a = m["before"], m["after"]
        worse = [c for c, _n in R.COLS if a[c] is not None and b[c] is not None and a[c] > b[c]]
        check(not worse, f"3: {key} no worse than 99f5ec7 ({worse or 'all equal or better'})")
        print(f"   {key}: Fix 1 dropped {len(m['dropped'])} hovers on people, orcs it would skip {m['wrong_marks']}, "
              f"Fix 2 {len(m['switched'])} switches")
    m = res.get("231700")
    if m:
        sw = next((v for k, v in m["switched"].items() if 21.0 <= k <= 22.5), None)
        check(sw is not None, f"3: 231700 t 18.8: the orc next to us fought after approach_stuck_sec ({sw})")
        left = [x for x in m["dropped"] if 105.0 <= x[0] <= 116.0]
        print(f"   231700 t 105.2: {len(left)} hovers on people dropped, gap after {m['gaps_after'].get(105.2)} s")
    m = res.get("231147")
    if m:
        print(f"   231147 t 57.9: gap after {m['gaps_after'].get(57.9)} s (target <= 1.5 s)")
    for key, m in res.items():
        bad = [r for r in (m or {}).get("hit_not_dead", []) if not (r["after"].startswith(("fought on", "gone_hit", "the same",
                                                                                            "cap (person")))]
        check(not bad, f"bosung: {key}: every hit fight dies / is fought on / ends gone_hit ({bad})")
    m = res.get("235812")
    if m:
        f = next((d for t, d in m["fights"].items() if 193.0 <= t <= 194.5), None)
        check(f is not None and f["end_after"] == f["end_before"], f"3: 235812 t 193.8 fought to its death ({f})")
    m = res.get("021539")
    if m:
        f = next((d for t, d in m["fights"].items() if 272.0 <= t <= 273.5), None)
        check(f is not None and f["end_after"] <= m["melee_max"] + 0.5, f"3: 021539 t 272.8 left <= 9.5 s ({f and f['end_after']})")


TESTS = [test_settings, test_person_mark_units, test_own_bar, test_real_frames, test_no_hover_on_person,
         test_near_switch_rules, test_hit_lost, test_members_unchanged, test_replay, test_tab_rows]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print(f"{len(FAILS)} FAILED" if FAILS else "rc13.11.46 tests OK")
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)  # test_ui's keyboard hook (see test_rc13_11_45)
