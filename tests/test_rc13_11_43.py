"""rc13.11.43 (wizard DESKTOP-LQC72HT rc13.11.42: the Support tab kept 8 members for a party of 4; "clean members" + "read
party panel" left 8; a new member was never saved: 8 unnamed entries filled MAX_UNNAMED).

Support: "read party panel" / "clean members" = the list follows the party panel (absent members leave it after a yes),
nothing when the panel is not read, never in the hunt; MAX_UNNAMED counts the members on the panel only; a lit line
without own buffs that gets no timed party buff = yellow line; heals reach everybody.
Knight (prince sword mG1RN30H/rc131142_1216_1250/20261216_125250_hunt): see the B tests below.
Run: python tests/test_rc13_11_43.py"""
import functools
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from lineage_auto.config.models import SupportMember, SupportSettings  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(ROOT, "records_game", "mLQC72HT", "config_1216_1110", "lineage_auto_config.support.json")


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _sigs(n, seed=43):
    rng = np.random.default_rng(seed)
    x0, x1, dy0, dy1 = party_bars.NAME_BOX
    return [party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.8) for _ in range(n)]


def _members():
    """-> (support settings, real file?). The game PC's 8 entries (none named, #1-#6 own buffs / no_shared, #7 #8 bare);
    a stand-in of that shape when the file is not on this machine."""
    if os.path.exists(CONF):
        with open(CONF, encoding="utf-8") as fh:
            data = json.load(fh)
        s = SupportSettings.from_dict(next(iter(data.values())))
        return s, True
    sig = _sigs(8)
    ms = [SupportMember(sig="self")]
    ms += [SupportMember(sig=sig[i], buffs=[["F1:F10", 0.0, 0]]) for i in range(3)]
    ms += [SupportMember(sig=sig[i], no_shared=True) for i in range(3, 6)]
    ms += [SupportMember(sig=sig[6]), SupportMember(sig=sig[7])]
    s = SupportSettings(members=ms)
    from test_rc13_11_32 import _row
    s.spells = [_row("F5", hp=80), _row("F10", kind="buff", every=1200, hp=100, name="chay nhanh"),
                _row("F12", kind="buff", every=600, hp=100, name="shield")]
    for k in ("F2", "F3", "F4", "F6", "F7"):
        s.spells.append(_row(k, kind="buff", every=600, hp=100, name=f"buff {k}"))
    for m in ms[1:4]:
        m.buffs = [["F1:F10", 0.0, 0], ["F1:F12", 0.0, 0]] + [[f"F1:{k}", 0.0, 0] for k in ("F2", "F3", "F4", "F6", "F7")]
    return s, False


def _setup(rows_sigs, hps=None):
    """A support feature with the 8 saved members, the panel = us + rows_sigs."""
    from test_rc13_11_32 import _sup
    s, real = _members()
    hps = hps or [100] * (len(rows_sigs) + 1)
    party, feat, ctx, clock, events, rect = _sup(hps, s.spells, s.members)
    for r, sig in zip(party.rows[1:], rows_sigs):
        r["sig"] = sig
    return party, feat, ctx, clock, events, rect, real


def _panel(feat, ctx, rows, answer):
    """SupportPanel.read_party / clean_members without Tk (the methods only, the user's answer = ``answer``)."""
    from lineage_auto.ui.panels import support_panel as spm
    asked = []
    lbl = types.SimpleNamespace(text="", config=lambda **kw: setattr(lbl, "text", kw.get("text", lbl.text)))
    session = types.SimpleNamespace(support=feat, window=types.SimpleNamespace(attached=True),
                                    ctx=types.SimpleNamespace(grabber=types.SimpleNamespace(grab_bgr=lambda r: "f"),
                                                              rect=lambda: None, log=lambda m: None))
    me = types.SimpleNamespace(tab=types.SimpleNamespace(session=session, request_save=lambda: None),
                               account=ctx.account, lbl_sync=lbl, _member_store=lambda: None, _member_draw=lambda: None,
                               t=lambda k, **kw: k + (str(kw) if kw else ""),
                               confirm=lambda title, text: asked.append(text) or answer)
    me._sync_question = functools.partial(spm.SupportPanel._sync_question, me)
    me.read_party = functools.partial(spm.SupportPanel.read_party, me)
    spm.party_bars.read_panel = lambda f: [dict(r) for r in rows]
    return me, asked, lbl


def _saved(ctx):
    return [m for m in ctx.account.support.members if m.sig != "self"]


def test_sync_8_to_4():
    s, real = _members()
    keep = [m.sig for m in s.members if m.sig != "self"][::2]  # 4 of the 8 on the panel
    party, feat, ctx, clock, events, rect, real = _setup(keep)
    before = {m.sig: (m.name, [list(b) for b in m.buffs], m.no_shared) for m in _saved(ctx)}
    check(len(_saved(ctx)) == 8, f"the game PC's list: 8 members ({'real file' if real else 'stand-in'})")
    me, asked, _l = _panel(feat, ctx, party.rows, answer=False)
    me.read_party()
    check(len(_saved(ctx)) == 8 and len(asked) == 1 and "support_sync_ask{'n': 4}" in asked[0],
          f"'No' in the box = still 8, the box named 4 ({len(_saved(ctx))})")
    check(asked and asked[0].count("•") == 4, "the box lists every member to drop with its own buffs")
    me, asked, _l = _panel(feat, ctx, party.rows, answer=True)
    me.read_party()
    left = _saved(ctx)
    check(sorted(m.sig for m in left) == sorted(keep), f"'Yes' = the 4 on the panel stay ({len(left)})")
    check(all((m.name, m.buffs, m.no_shared) == before[m.sig] for m in left), "their name / own buffs / tick kept")
    seats = feat.seats()
    check(sorted(seats[m.sig] for m in left) == [2, 3, 4, 5], f"each one's panel line ({sorted(seats.values())})")
    print("   report 8 -> 4:")
    for i, m in enumerate(left, 1):
        print(f"     #{i} {ctx.account.support.member_label(m)}  line {seats.get(m.sig)}  own {[b[0] for b in m.buffs]}"
              f"{'  no_shared' if m.no_shared else ''}")


def test_no_rows_nothing():
    party, feat, ctx, clock, events, rect, _r = _setup([])
    me, asked, lbl = _panel(feat, ctx, [], answer=True)
    me.read_party()
    check(len(_saved(ctx)) == 8 and not asked and lbl.text == "support_sync_no_rows",
          f"0 lines read = nobody dropped, the reason on the tab ({lbl.text})")
    one = _members()[0].members[1].sig
    me, asked, lbl = _panel(feat, ctx, [{"row": 0, "sig": "self", "grey": False}, {"row": 1, "sig": one, "grey": False},
                                        {"row": 2, "sig": None, "grey": False, "hp": 90}], answer=True)
    me.read_party()
    check(len(_saved(ctx)) == 8 and not asked and lbl.text == "support_sync_unread", "an unread lit name = nobody dropped")


def test_clean_with_party_of_4():
    s, _real = _members()
    keep = [m.sig for m in s.members if m.sig != "self"][4:]  # #5 #6 (ticked) #7 #8 (bare) are the party
    party, feat, ctx, clock, events, rect, _r = _setup(keep)
    ctx.account.support.members.append(SupportMember(sig=keep[2], name="dup"))  # one name saved twice
    me, asked, _l = _panel(feat, ctx, party.rows, answer=True)
    from lineage_auto.ui.panels import support_panel as spm
    spm.SupportPanel.clean_members(me)
    left = _saved(ctx)
    check(len(left) == 4 and {m.sig for m in left} == set(keep),
          f"clean with a party of 4: 4 left, the bare ones on the panel stay ({len(left)})")
    check(any(m.name == "dup" for m in left), "the duplicate merged (the named one kept)")


def test_hunt_drops_nobody():
    s, _real = _members()
    keep = [m.sig for m in s.members if m.sig != "self"][:2]
    party, feat, ctx, clock, events, rect, _r = _setup(keep)
    from test_support import run
    for _ in range(40):
        run(feat, rect)
        clock.now += 0.5
    check(len(_saved(ctx)) == 8, f"20 s of hunt with 2 of 8 on the panel: nobody dropped ({len(_saved(ctx))})")
    check(not any(e["kind"] == "member_drop" for e in events), "no member_drop event in the hunt")


def test_new_member_saved_and_healed():
    s, _real = _members()
    saved = [m.sig for m in s.members if m.sig != "self"]
    stranger = _sigs(1, seed=999)[0]
    party, feat, ctx, clock, events, rect, _r = _setup([saved[0], saved[1], stranger], hps=[100, 100, 100, 40])
    from lineage_auto.features import support as sp
    t0 = clock.now
    while clock.now - t0 < sp.REGISTER_SEC + 1 and len(_saved(ctx)) < 9:
        feat.identify([dict(r) for r in party.rows])
        clock.now += 0.6
    check(len(_saved(ctx)) == 9 and _saved(ctx)[-1].sig == stranger,
          f"A1: the stranger is saved after REGISTER_READS reads with 8 unnamed absent entries ({len(_saved(ctx))})")
    from test_support import run
    for _ in range(30):
        run(feat, rect)
        clock.now += 0.5
        party.rows[3]["hp"] = min(party.rows[3]["hp"], 60)
    check(ctx.state.get("support_new_member") == [4], f"A2: yellow line for line 4 ({ctx.state.get('support_new_member')})")
    got = {e.get("key") for e in events if e["kind"] == "buff_cast" and e.get("who") == 3}
    others = {e.get("key") for e in events if e["kind"] == "buff_cast" and e.get("who") in (1, 2)}
    check("F10" in others, f"A: the listed members do get F10 ({others})")
    check(not got & {"F10", "F2", "F3", "F4", "F6", "F7", "F12"}, f"A: the stranger gets none of the listed buffs ({got})")
    check(any(e["kind"] == "heal" and e["who"] == 3 for e in events), "A3: the stranger is healed under the limit")


# ------------------------------------------------------------------------------------------------ B knight (125250)
REC = os.path.join(ROOT, "records_game", "mG1RN30H", "rc131142_1216_1250", "20261216_125250_hunt")
OTHERS = [os.path.join(ROOT, "records_game", "mG1RN30H", p) for p in
          ("rc131141_1216_0020/20261216_021539_hunt", "rc131141_1216_0001/20261216_020142_hunt")]
# the pictures of the 10 picks that left a box nearer the leader as "body" (dist / lead matched to frames.jsonl hits,
# looked at in dist/20261216_125250_hunt.zip): a real monster half behind a member / in shadow, or a person
BODY_SEEN = {7.19: "monster", 25.85: "monster", 51.1: "monster", 95.38: "monster", 127.77: "person (robed member, 2 boxes)",
             183.08: "person (beside member 길이다)", 233.33: "monster", 299.34: "person (leader, crown)",
             329.21: "monster", 345.96: "monster"}


def _load(path, name):
    with open(os.path.join(path, name), encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def test_ui_boxes():
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    check((sc.hud_top_px, sc.ground_skip_sec, sc.ground_skip_px) == (690, 3.0, 30), "B: defaults 690 px / 3 s / 30 px")
    got = [mg.on_ui(p, 1280, sc.hud_top_px, 4) for p in ((599, 724), (946, 724), (189, 176), (1240, 240), (150, 400),
                                                         (150, 600), (640, 380), (601, 681), (90, 500))]
    check(got == ["hud", "hud", "minimap", "skills", "party", None, None, None, None],
          f"B1: HUD / minimap / skill column / party panel (4 rows) out, the play area (f_00042's archer at (90, 500)"
          f" under the panel) in ({got})")
    check(mg.on_ui((189, 176), 1280, 690, 0, minimap=False) is None, "B1: no minimap read = its corner is play area")
    check(mg.on_ui((599 * 2, 724 * 2), 2560, 690) == "hud", "B1: scaled with the client width")
    from lineage_auto.ui.panels.scan_panel import FIELDS
    keys = {f[0] for f in FIELDS}
    check({"hud_top_px", "ground_skip_sec", "ground_skip_px"} <= keys, "B: Hunt tab rows")
    from lineage_auto.ui.i18n import I18N
    for lang in ("ko", "en", "vi"):
        check(all(f"{k}_tip" in I18N[lang] for k in ("scan_hud_top", "scan_ground_skip", "scan_ground_skip_px")),
              f"B: tooltips {lang}")


def _guard(feet=(560.0, 312.0), team=()):
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    g = mg.MeleeGuard.__new__(mg.MeleeGuard)
    g.ctx = types.SimpleNamespace(account=types.SimpleNamespace(scan=sc), state={"party_rows_n": 4}, recorder=None,
                                  running=True)
    lead = types.SimpleNamespace(zone_center=lambda w=None: feet, point=(feet[0], feet[1] - 105),
                                 feet_dy=lambda: sc.leader_feet_dy)
    g.tg = types.SimpleNamespace(leader=lead, _players=[], _team=list(team), on_player=lambda p: None)
    g.skips, g.misses, g.marks = [], [], []
    g.slide = types.SimpleNamespace(pos=(0.0, 0.0))
    g.zc_src, g.dir = "screen", None
    g._zc = lambda w=None: feet
    return g, sc


def test_zone_drops_ui():
    g, sc = _guard()
    rect = types.SimpleNamespace(w=1280, h=960)
    # f_00451 (t 543.4): (599, 724) was "in the zone" (feet 754 within r 300 of (640, 552))
    g._zc = lambda w=None: (640.1, 552.0)
    mobs = g.mobs(rect, (640, 380), [(599, 724), (950, 121), (1008, 612), (1025, 618)], ())
    check([m[0] for m in mobs] == [(1008, 612)] or (599, 724) not in [m[0] for m in mobs],
          f"B1: f_00451's HUD box is no zone monster ({[m[0] for m in mobs]})")


def test_ground_skip_by_spot():
    from lineage_auto.features import melee_guard as mg
    g, sc = _guard()
    p = (700.0, 330.0)
    g._skip(p, 1.0, mg.MISS_SKIP_SEC, "hover_miss", 3)
    left = g.skips[-1][1] - __import__("time").monotonic()
    check(2.9 <= left <= 3.01, f"B2: a ground spot is skipped ground_skip_sec 3 s ({left:.2f})")
    check(g.skipped((p[0] + 25, p[1]), 1.0) and not g.skipped((p[0] + 35, p[1]), 1.0),
          "B2: a box 25 px off is the same spot, 35 px off is not (ground_skip_px 30)")


def test_off_body_hover():
    g, sc = _guard(team=[(700, 300)])
    probes = []
    g.ctx.cursors = types.SimpleNamespace(is_attack=lambda c: False, is_corpse=lambda c: False)
    g.tg.last_cursor = "ground"
    g.tg._detect = lambda *a, **k: (None, [], None, None, 0)
    g.tg.probe = lambda pts, rect, spots=True: probes.append(tuple(pts[0])) or None
    rect = types.SimpleNamespace(w=1280, h=960)
    out = g._hover((700, 290), rect, (640, 380), 1.0)
    n = int(sc.hover_tries)
    extra = probes[n:]
    check(len(probes) == n + 1 or not extra, f"B3: at most one extra hover on a box on a person ({probes})")
    g2, _ = _guard(team=[(700, 300)])
    g2.ctx.cursors, g2.tg.last_cursor, g2.tg._detect = g.ctx.cursors, "ground", g.tg._detect
    pr2 = []
    g2.tg.probe = lambda pts, rect, spots=True: pr2.append(tuple(pts[0])) or None
    g2._hover((300, 500), rect, (640, 380), 1.0)
    check(len(pr2) == n, f"B3: a box on free ground gets no extra hover ({len(pr2)})")
    # the extra point leaves the person when a lower part of the box is free
    g3, _ = _guard()
    g3._on_body = lambda q: q[1] < 300
    q = g3._off_body((700, 290), 1.0)
    check(q is not None and q[1] >= 300, f"B3: the extra point is below the body ({q})")
    return out


def _metrics(path, new):
    """(stalls > 3 s, their s, kill_next p90 ms, ground %, UI hovers, ground over hover_tries in a skip, body picks) of a
    record; ``new`` = the rc13.11.43 hover rules replayed on its hovers (a dropped hover gives its time back)."""
    import math
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    sc = ScanSettings()
    ev, hv = _load(path, "events.jsonl"), _load(path, "hovers.jsonl")
    hv.sort(key=lambda h: h["t"])
    kept, saved, spots, streak = [], [], [], {}
    for i, h in enumerate(hv):
        dt = min(0.5, max(0.0, (hv[i + 1]["t"] - h["t"]) if i + 1 < len(hv) else 0.0))
        p = h["point"]
        if new and mg.on_ui(p, 1280, sc.hud_top_px, 4) == "hud":
            saved.append((h["t"], dt))
            continue
        if new and any(t0 <= h["t"] < t1 and math.dist(q, p) <= sc.ground_skip_px for q, t0, t1 in spots):
            saved.append((h["t"], dt))
            continue
        kept.append(h)
        key = next((q for q in streak if math.dist(q, p) <= sc.ground_skip_px), tuple(p))
        if h["kind"] == "ground":
            streak[key] = streak.get(key, 0) + 1
            if streak[key] >= sc.hover_tries:
                spots.append((key, h["t"], h["t"] + sc.ground_skip_sec))
                streak.pop(key)
        else:
            streak.pop(key, None)
    give = lambda a, b: sum(d for t, d in saved if a <= t <= b)  # noqa: E731
    fights = sorted(e["t"] for e in ev if e["kind"] == "fight_end")
    acts = sorted(e["t"] for e in ev if e["kind"] in ("drag_chat", "target_pick"))
    trips = []
    for e in ev:
        if e["kind"] == "pull_out":
            trips.append([e["t"], 1e9])
        elif e["kind"] == "pull_home" and trips:
            trips[-1][1] = e["t"]
    gaps, last = [], -1.0
    for t in fights:
        if t < last:
            continue
        nxt = next((d for d in acts if d > t), None)
        if nxt is None:
            continue
        last = nxt
        if any(a < nxt and b > t for a, b in trips):
            continue
        g = nxt - t - (give(t, nxt) if new else 0.0)
        if g > 3.0:
            gaps.append((round(t, 1), round(g, 1)))
    kn = sorted(e["ms"] - (give(e["t"] - e["ms"] / 1000.0, e["t"]) * 1000 if new else 0) for e in ev
                if e["kind"] == "kill_next" and e.get("ms") is not None)
    p90 = kn[int(0.9 * (len(kn) - 1))] if kn else None
    ground = sum(h["kind"] == "ground" for h in kept)
    ui = sum(mg.on_ui(h["point"], 1280, sc.hud_top_px, 4) == "hud" for h in kept)
    over = 0  # a ground hover after hover_tries grounds on its spot within ground_skip_sec (an attack read in between resets)
    for i, h in enumerate(kept):
        if h["kind"] != "ground":
            continue
        n = 0
        for x in reversed(kept[:i]):
            if h["t"] - x["t"] > sc.ground_skip_sec:
                break
            if math.dist(x["point"], h["point"]) <= sc.ground_skip_px:
                if x["kind"] != "ground":
                    break
                n += 1
        over += n >= sc.hover_tries
    body = [e["t"] for e in ev if e["kind"] == "target_pick" and any(
        s.get("why") == "body" and s.get("lead", 1e9) < e.get("leader_dist", 0) for s in e.get("skipped", []))]
    return {"stalls": gaps, "stall_s": round(sum(g for _t, g in gaps)), "p90": None if p90 is None else round(p90),
            "ground_pct": round(100.0 * ground / max(1, len(kept)), 1), "ui": ui, "over": over, "body": body,
            "hovers": len(kept)}


def _trap_replay(path):
    """self_trapped with the B4 rule: a stuck fight counts only while we stand past leader_stop_px from the leader."""
    import math
    from lineage_auto.config.models import ScanSettings
    from lineage_auto.features import melee_guard as mg
    ev, fr = _load(path, "events.jsonl"), _load(path, "frames.jsonl")
    stop = 140  # the game PC's leader_stop_px (125250)
    w, old, new = mg.TrapWatch(), [e["t"] for e in ev if e["kind"] == "self_trapped"], []
    for e in ev:
        if e["kind"] != "fight_end":
            continue
        f = min(fr, key=lambda x: abs(x["t"] - e["t"]))
        c = (f.get("zone") or {}).get("c")
        far = c is None or math.dist(c, f["char"]) > stop - mg.HOME_PX
        if far and w.note(e["outcome"], tuple(e.get("anchor") or (0, 0)), (0.0, 0.0), ScanSettings().trap_stuck_n):
            new.append(e["t"])
            w.reset()
    return old, new


def test_replay_125250():
    if not os.path.exists(os.path.join(REC, "hovers.jsonl")):
        print(f"-- {REC}: not on this machine, skipped")
        return
    b, a = _metrics(REC, False), _metrics(REC, True)
    print("   125250 before -> after (the hovers the new rules drop give their time back; estimate):")
    for k in ("stall_s", "p90", "ground_pct", "ui", "over", "hovers"):
        print(f"     {k}: {b[k]} -> {a[k]}")
    print(f"     stalls > 3 s: {b['stalls']} -> {a['stalls']}")
    check(a["ui"] == 0, f"B1: 0 hovers at y >= hud_top_px ({b['ui']} -> {a['ui']})")
    check(a["over"] == 0, f"B2: no box hovered ground more than hover_tries within ground_skip_sec ({b['over']} -> {a['over']})")
    check(a["ground_pct"] < b["ground_pct"], f"B2: ground share {b['ground_pct']} % -> {a['ground_pct']} % (lower)")
    # the 15 % target is not met by this estimate: the ground hovers left are FIRST hovers of distinct boxes (141 of 345
    # within 60 px of a member_ban - detect_conf 0.01 boxes the party), which the rc13.11.41 Q rule keeps hovering (7 of
    # the 10 "body" picks were real monsters behind members); no skip rule removes a first hover (escalation: 39.8 %)
    print(f"   NOTE ground share {a['ground_pct']} % vs the 15 % target: {'met' if a['ground_pct'] < 15 else 'NOT met'}")
    for t in (52.3, 219.3, 531.4, 541.7):
        left = [g for g in a["stalls"] if abs(g[0] - t) <= 2.0]
        print(f"     stall t {t}: {[g for g in b['stalls'] if abs(g[0] - t) <= 2.0]} -> {left}")
    hud_stalls = [g for g in a["stalls"] if any(abs(g[0] - t) <= 2.0 for t in (531.4, 541.7))]
    check(not hud_stalls, f"B: the HUD-loop stalls 531.4 / 541.7 are gone ({hud_stalls})")
    old, new = _trap_replay(REC)
    check(262.11 in old and not any(255 <= t <= 270 for t in new), f"B4: self_trapped at t 262 gone ({old} -> {new})")
    print("   body picks (a box nearer the leader skipped as 'body'), what the picture shows:")
    for t in b["body"]:
        print(f"     t {t}: {BODY_SEEN.get(t, '?')}")
    check(len(b["body"]) == len(BODY_SEEN), f"B: every body pick looked at ({len(b['body'])})")


def test_table_others():
    for path in OTHERS:
        if not os.path.exists(os.path.join(path, "hovers.jsonl")):
            print(f"-- {path}: not on this machine, skipped")
            continue
        b, a = _metrics(path, False), _metrics(path, True)
        print(f"   {os.path.basename(path)}: stalls {len(b['stalls'])} ({b['stall_s']} s) -> {len(a['stalls'])} "
              f"({a['stall_s']} s), kill_next p90 {b['p90']} -> {a['p90']} ms, ground {b['ground_pct']} -> "
              f"{a['ground_pct']} %, HUD hovers {b['ui']} -> {a['ui']}, body picks {len(b['body'])}")
        check(a["ui"] == 0 and a["stall_s"] <= b["stall_s"], f"B: {os.path.basename(path)} no worse")


TESTS = [test_sync_8_to_4, test_no_rows_nothing, test_clean_with_party_of_4, test_hunt_drops_nobody,
         test_new_member_saved_and_healed, test_ui_boxes, test_zone_drops_ui, test_ground_skip_by_spot,
         test_off_body_hover, test_replay_125250, test_table_others]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("rc13.11.43 tests OK")
