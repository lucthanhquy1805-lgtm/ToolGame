"""rc13.11.13: a heal saved as a timed party buff is warned about (never changed), a poisoned member is healed sooner and
before the buffs, heal_idle_s / member_grey_low_s, the real green bars, hover_confirm_rate without the fight probes.

Records: records_game/new_4_ps (wizard: no heal 124-224 s), new_6_ct / new_1_ks (green members in range),
new_video_frames/green (our own green bar, every other member grey).
Run: python tests/test_rc13_11_13.py
"""
import json
import os
import sys
import tempfile

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from lineage_auto.vision import party_bars  # noqa: E402

READ_PANEL = party_bars.read_panel  # test_support's setup() fakes it
from test_rc13_11_5 import _game, _heal, _kinds, _ticks  # noqa: E402
from lineage_auto import monsters  # noqa: E402
from lineage_auto.config.models import AccountSettings, SupportSettings, SupportSpell  # noqa: E402

RG = os.path.join(ROOT, "records_game")


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _frame(*parts):
    path = os.path.join(RG, *parts)
    return cv2.imread(path) if os.path.exists(path) else None


def _bad_row(**kw):
    """new_4_ps skills_loaded: what the heal F1:F5 was saved as."""
    return dict({"role": "buff", "page": "F1", "key": "F5", "target": "party", "repeat_sec": 1300, "hp_below": 70,
                 "mp_stop_pct": 0, "icon": "heal", "enabled": True}, **kw)


# ---------------------------------------------------------------- A1 / A2 the row's type
def test_role_kept():
    row = _bad_row(role="heal")
    for version in (2, 3):
        s = SupportSettings.from_dict({"version": version, "spells": [dict(row)]}).spells[0]
        check(s.role == "heal" and s.repeat_sec == 0 and s.hp_below == 70,
              f"v{version}: a saved heal row with a time stays a heal, the time is dropped")
    s = SupportSettings.from_dict({"version": 2, "spells": [_bad_row()]}).spells[0]
    check(s.role == "buff" and s.hp_below == 70 and s.conflict, "a saved buff stays a buff (only warned about)")
    none = {k: v for k, v in _bad_row().items() if k != "role"}
    check(SupportSpell.from_dict(none).role == "buff", "no saved role: the clock decides, as before")
    acc = AccountSettings.from_dict({"character_class": "wizard", "support": {"version": 3, "spells": [_bad_row()]}})
    check([x.slot for x in acc.support_conflicts()] == ["F1:F5"], "the wizard is warned about F1:F5")
    acc.character_class = "elf"
    check(not acc.support_conflicts(), "another class is not")


def test_panel():
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError:
        print("skipped: no display")
        return
    from types import SimpleNamespace
    from lineage_auto.ui.panels.support_panel import SupportPanel
    root.withdraw()
    acc = AccountSettings.from_dict({"character_class": "wizard", "support": {"version": 3, "spells": [
        _bad_row(), dict(_bad_row(), role="heal", key="F6", repeat_sec=0)]}})
    tab = SimpleNamespace(account=acc, request_save=lambda: None, t=lambda k, **kw: k,
                          session=SimpleNamespace(ctx=SimpleNamespace(state={})))
    panel = SupportPanel.__new__(SupportPanel)
    panel.parent, panel.tab = root, tab
    for name, value in (("account", acc), ("t", tab.t)):
        try:
            setattr(panel, name, value)
        except AttributeError:
            pass  # a property of Panel
    panel.build()
    panel.load()
    v, heal = panel.rows
    state = lambda row, k: str(row[k + "_spin"].cget("state"))  # noqa: E731
    check(v["warn"].cget("text") == panel.t("support_conflict") and state(v, "hp") == "disabled"
          and state(v, "every") == "normal", "an old timed buff with HP < 70: yellow, HP box locked")
    check(state(heal, "every") == "disabled" and state(heal, "hp") == "normal", "a heal: the time box locked")
    panel.store()
    check(acc.support.spells[0].conflict, "the autosave never changes the old row by itself")
    v["kind_box"].current(0)  # the user picks Heal
    panel._picked(0, "kind")
    panel.store()
    s = acc.support.spells[0]
    check((s.role, s.repeat_sec, s.hp_below, s.conflict) == ("heal", 0, 70, False), "picked Heal: by HP, no time")
    v["kind_box"].current(4)  # and back to a party buff
    panel._picked(0, "kind")
    panel.store()
    s = acc.support.spells[0]
    check(s.role == "buff" and s.target == "party" and s.repeat_sec > 0 and s.hp_below == 100 and not s.conflict,
          "picked Buff party: a time, no HP limit")
    v["kind"].set("??")
    check(panel._spells()[0].kind == s.kind == "party" and panel._kind(heal) == "heal", "an unknown text keeps the type")
    heal["kind"].set("??")
    check(panel._spells()[1].role == "heal", "... a heal too (it used to turn into a party buff)")
    root.destroy()


# ---------------------------------------------------------------- A4 poison
def _buff():
    return SupportSpell(role="buff", name="dex", icon="dex", page="F1", key="F9", target="party", repeat_sec=1300)


def _feat(hps, spells):
    party, feat, ctx, clock, events, rect, hud = _game(hps, spells, mp=(1000, 1000), cost=5)
    for r in party.rows:
        r["status"] = ""
    counts = {}
    ctx.recorder.count = lambda k, n=1: counts.__setitem__(k, counts.get(k, 0) + n)
    return party, feat, ctx, clock, events, rect, counts


def test_poison():
    party, feat, ctx, clock, events, rect, counts = _feat([100, 92, 92, 100], [_heal()])
    party.rows[1]["status"] = "poison"
    _ticks(feat, ctx, rect, clock, 2.0)
    check({e["who"] for e in _kinds(events, "heal")} == {1}, "92 % (limit 80): only the poisoned member is healed")
    party, feat, ctx, clock, events, rect, counts = _feat([100, 90, 100, 100], [_buff(), _heal()])
    party.rows[1]["status"] = "poison"
    party._apply_old = party._apply
    party._apply = lambda spell, target, clk: setattr(party, "cooldown_until", clk.now + 1.0)  # the poison eats it
    _ticks(feat, ctx, rect, clock, 25.0)
    keys = [k for _p, k in party.keys if k in ("F5", "F9")]
    check(keys[0] == "F5", f"the poisoned member before the buffs ({keys[:6]})")
    check(keys.count("F9") >= 3 and keys.count("F5") >= 5, f"and neither stops the other ({keys})")


# ---------------------------------------------------------------- A3 / A5 the measures
def test_heal_idle():
    row = SupportSpell.from_dict(_bad_row())
    party, feat, ctx, clock, events, rect, counts = _feat([100, 60, 100, 100], [row])
    _ticks(feat, ctx, rect, clock, 60.0)
    check(40 < counts.get("heal_idle_s", 0) <= 60, f"a heal saved as a 1300 s buff: heal_idle_s {counts.get('heal_idle_s')}")
    party, feat, ctx, clock, events, rect, counts = _feat([100, 60, 100, 100], [_heal()])
    _ticks(feat, ctx, rect, clock, 60.0)
    check(counts.get("heal_idle_s", 0) < 3, f"a real heal row: heal_idle_s {counts.get('heal_idle_s', 0)}")
    party, feat, ctx, clock, events, rect, counts = _feat([100, 30, 100, 100], [_heal()])
    party.rows[1]["grey"] = True
    party.rows[1]["name_key"] = "a"
    for i in range(30):  # the name_key of a grey row changes all the time
        party.rows[1]["name_key"] = f"x{i}"
        _ticks(feat, ctx, rect, clock, 1.0)
    grey = _kinds(events, "heal_blocked_grey")
    check(len(_kinds(events, "member_grey")) == 1, "one member_grey for one member turning grey")
    check(grey and grey[0]["row"] == 1 and grey[0]["hp"] == 30 and counts["member_grey_low_s"] > 25
          and not counts.get("heal_idle_s"), f"grey and low: heal_blocked_grey x {len(grey)}, not heal_idle_s")


def test_new_4_ps(report=True):
    """The recorded party_hp (one sample every 5.4 s, held between) through _heal_watch; F5 presses = heals."""
    path = os.path.join(RG, "new_4_ps", "events.jsonl")
    if not os.path.exists(path):
        print("skipped: new_4_ps not on this machine")
        return
    ev = [json.loads(x) for x in open(path, encoding="utf-8")]
    for name, spell in (("as recorded (F5 buff)", SupportSpell.from_dict(_bad_row())),
                        ("F5 as a heal, poison + 15", SupportSpell.from_dict(_bad_row(role="heal")))):
        party, feat, ctx, clock, events, rect, counts = _feat([100] * 6, [spell])
        rows, status, t, i = [], {}, 0.0, 0
        while t < 263:
            while i < len(ev) and ev[i]["t"] <= t:
                e = ev[i]
                if e["kind"] == "party_hp":
                    rows = [{"row": k, "hp": hp, "grey": k in e["grey"], "mp": 70, "name_key": f"m{k}"}
                            for k, hp in enumerate(e["hp"])]
                elif e["kind"] == "member_status":
                    status[e["row"]] = e["status"]
                elif e["kind"] == "support_cast" and e["key"] == "F5":
                    feat._heal_t = t
                i += 1
            for r in rows:
                r["status"] = status.get(r["row"], "")
            feat._heal_watch(rows, t)
            feat._last_tick = t
            t += 0.5
        print(f"   new_4_ps {name}: heal_idle_s {counts.get('heal_idle_s', 0):.0f}, "
              f"member_grey_low_s {counts.get('member_grey_low_s', 0):.0f} of 263 s")
        check(counts.get("heal_idle_s", 0) >= 30, "new_4_ps: the wizard stood idle with members to heal")


# ---------------------------------------------------------------- A6 the real green bars
GREEN = {"v2_114s": 88, "v2_120s": 86, "v2_130s": 82}  # our own HP by eye (panel x2)


def test_green_video():
    for name, hp in GREEN.items():
        im = _frame("new_video_frames", "green", f"{name}.jpg")
        if im is None:
            print("skipped: new_video_frames not on this machine")
            return
        rows = READ_PANEL(im)
        check([r["row"] for r in rows] == list(range(6)) and rows[0]["status"] == "poison"
              and abs(rows[0]["hp"] - hp) <= 3 and not rows[0]["grey"],
              f"{name}: 6 rows, ours green {rows[0]['hp']} % (eye {hp})")
        check(all(r["grey"] and r["status"] == "" for r in rows[1:]), f"{name}: the grey members are grey, not poisoned")
    for name in ("v1_23s", "v1_143s", "v1_236s"):
        rows = READ_PANEL(_frame("new_video_frames", "green", f"{name}.jpg"))
        check(len(rows) == 6 and all(r["status"] == "" for r in rows), f"{name}: every bar is red in this picture")


def test_green_members():
    """The party as another machine saw it: the same member with a white, then a green name."""
    n = 0
    for rec, row, white, green in (("new_1_ks", 3, "f_00017.jpg", "f_00029.jpg"), ("new_6_ct", 1, "f_00033.jpg", "f_00041.jpg"),
                                   ("new_6_ct", 4, "f_00029.jpg", "f_00041.jpg"), ("new_6_ct", 5, "f_00041.jpg", "f_00049.jpg"),
                                   ("new_6_ct", 3, "f_00057.jpg", "f_00061.jpg")):
        a, b = _frame(rec, white), _frame(rec, green)
        if a is None or b is None:
            print(f"skipped: {rec} not on this machine")
            continue
        ra, rb = READ_PANEL(a), READ_PANEL(b)
        sim = party_bars.sig_similarity(ra[row]["sig"], rb[row]["sig"])
        other = max(party_bars.sig_similarity(rb[row]["sig"], x["sig"]) for x in ra[1:] if x["row"] != row)
        n += 1
        check(len(rb) == 6 and rb[row]["status"] == "poison" and not rb[row]["grey"] and ra[row]["status"] == ""
              and sim >= party_bars.SIG_SAME > other,
              f"{rec} {green} row {row + 1}: poison {rb[row]['hp']} %, the same member (name {sim:.2f}, others <= {other:.2f})")
    return n


# ---------------------------------------------------------------- B hover_confirm_rate / C catalog
def test_hover_rate():
    from lineage_auto.runtime.recorder import Recorder
    r = Recorder(AccountSettings(), "hunt", root=tempfile.mkdtemp())
    for k, n in (("hover_attack", 45), ("hover_ground", 10), ("hover_probe", 475)):
        r.count(k, n)
    s = r.summary()
    check(s["hover_confirm_rate"] == 0.818 and s["hover_not_monster"] == 10,
          f"new_6_ct: 45 of 55 hovers were monsters ({s['hover_confirm_rate']}), the 475 fight probes do not count")


def test_catalog():
    cat = monsters.for_real_map("해적섬")
    names = {m["name"] if isinstance(m, dict) else m.name for m in cat.monsters}
    want = {"곰", "열혈토끼", "해적 라쿤", "멧돼지", "와일드 팡", "맘보토끼졸개", "와일드 매직", "와일드 베놈", "블루 테일", "키위 패롯",
            "매드 리자드맨", "하이 리자드맨", "헤비 리자드맨", "맘보토끼"}
    check(want <= names, f"the 14 monsters of 해적섬 선착장 are in the catalog ({want - names})")


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.11.13: all ok")
