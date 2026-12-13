"""rc13.11: the Support tab (wizard) - skill rows like the Skills tab + buffs per member, buffs never starved by heals.

Evidence: records_game/m7AJBUJV (wizard, rc13.2, 3 hunts 20261205_0041-0046): 19 heal events, 0 buffs - the heal row
won every beat (someone was always under the 80 % heal line) and "MP % under 60 = heals only" stopped the rest.
The machine's config is not in the records: rebuilt from the prompt's section 0 (heal ticked, the buff rows not,
"Buff cross F2" without a key, MP low 60, heal 80).
Run: python tests/test_rc13_11.py   (e2e: python tests/test_combat_e2e.py h2 h3)
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_support import Party, run, setup  # noqa: E402
from lineage_auto.config.models import AccountSettings, SupportMember, SupportSettings, SupportSpell  # noqa: E402

V1_7AJBUJV = {  # rc13.2 layout: role / duration / repeat, one heal %, one "MP % under = heals only"
    "enabled": True, "heal_pct": 80, "mp_low_pct": 60,
    "spells": [
        {"role": "heal", "icon": "heal", "page": "F2", "key": "F5", "target": "both", "enabled": True},
        {"role": "buff", "icon": "ray_sword", "page": "F2", "key": "F6", "target": "self", "enabled": False,
         "duration": 600},
        {"role": "buff", "icon": "winged_helm", "page": "F2", "key": "F7", "target": "self", "enabled": False},
        {"role": "buff", "icon": "winged_sword", "page": "F2", "key": "F8", "target": "party", "enabled": False,
         "repeat_sec": 300},
        {"role": "buff", "icon": "pinwheel", "page": "F2", "key": "F9", "target": "party", "enabled": False},
        {"role": "buff", "icon": "shield", "page": "F1", "key": "F10", "target": "both", "enabled": False},
        {"role": "buff", "icon": "cross", "page": "F2", "key": "", "target": "party", "enabled": True},
    ],
    "members": [{"sig": "abc", "name": "길이", "heal_pct": 0, "buffs": [["pinwheel", True, 0], ["shield", False, 0]]}],
}


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


def _spell(icon, key, target, every, hp=100, mp_stop=0):
    return SupportSpell.from_dict({"icon": icon, "page": "F2", "key": key, "target": target, "repeat_sec": every,
                                   "hp_below": hp, "mp_stop_pct": mp_stop, "enabled": True})


def test_migrate_7ajbujv():
    s = SupportSettings.from_dict(V1_7AJBUJV)
    by = {x.name: x for x in s.spells}  # rc13.11.3: the old picture name is the free name, no picture
    print("   migration notes:\n     " + "\n     ".join(s.migrated))
    check(s.version == 3 and len(s.migrated) == 7 and not any(x.icon for x in s.spells),
          "v1 -> v3, one note per row, no picture by name")
    heal = by["heal"]
    check(heal.enabled and heal.repeat_sec == 0 and heal.hp_below == 80 and heal.mp_stop_pct == 0
          and heal.target == "both" and (heal.page, heal.key) == ("F2", "F5"),
          "heal: by HP under the old heal 80 %, never stopped by MP, page / key / target kept")
    check(all(not by[i].enabled and by[i].mp_stop_pct == 60 and by[i].hp_below == 100
              for i in ("ray_sword", "winged_helm", "winged_sword", "pinwheel", "shield")),
          "the unticked buffs stay off; stop under MP 60 % (the old box), HP 100 = whatever the HP")
    check(by["ray_sword"].repeat_sec == 600 and by["winged_sword"].repeat_sec == 300 and by["pinwheel"].repeat_sec == 120,
          "every = the old repeat, else the duration, else 120 s")
    check(by["shield"].target == "both" and by["shield"].page == "F1", "target / page kept")
    check(not by["cross"].enabled and by["cross"].key == "", "\"Buff cross F2\" without a key: off")
    check(s.members[0].buffs == [["F2:F9", 0.0, 0]], "member: the ticked buff kept as its slot, every / HP = the skill's")
    a = AccountSettings.from_dict({"character_class": "wizard", "support": V1_7AJBUJV})
    b = AccountSettings.from_dict(a.to_dict())
    check(b.support.migrated is None and [x.name for x in b.support.spells] == [x.name for x in s.spells],
          "saved again: v3, not migrated twice")


def test_hp_gate():
    party = Party([100, 75, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=[_spell("heal", "F5", "both", 0, hp=70)])
    run(feat, rect, 3)
    check(not party.keys, "every 0 + HP below 70: nobody under 70 (75) - no press")
    party.rows[1]["hp"] = 65
    run(feat, rect)
    heals = [e for e in events if e["kind"] == "heal"]
    check(len(heals) == 1 and heals[0]["who"] == 1, "HP 65 -> one heal on that member")


def test_mp_stop():
    spells = [_spell("pinwheel", "F9", "party", 120, mp_stop=40)]
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, mp=(105, 300), spells=spells)  # 35 %
    run(feat, rect, 3)
    skips = [e for e in events if e["kind"] == "skill_skip"]
    check(not party.keys and skips and skips[0]["reason"] == "mp_low" and len(skips) == 1,
          f"stop under MP 40 %: MP 35 % = no press, one skill_skip mp_low ({skips})")
    st = ctx.state["support_status"][0]
    check(st[3] == "mp", f"status line: waiting for mana ({st})")
    ctx.state["mp_abs"] = (135, 300)  # 45 %
    run(feat, rect, 3)
    check([e for e in events if e["kind"] == "buff"], "MP 45 %: pressed")


def test_member_choices():
    from lineage_auto.ui.panels.support_panel import member_skill_choices
    spells = [_spell("heal", "F5", "both", 0), _spell("ray_sword", "F8", "self", 600),
              _spell("pinwheel", "F9", "party", 120), _spell("shield", "F6", "both", 300)]
    check(member_skill_choices(spells) == ["F2:F9 pinwheel", "F2:F6 shield"],
          "member dropdown: party / both buffs only, as slot + name (rc13.11.3; a heal reaches every member)")


def test_member_override():
    spells = [_spell("heal", "F5", "both", 0, hp=70), _spell("pinwheel", "F9", "party", 120),
              _spell("shield", "F6", "party", 300)]
    party = Party([100, 100, 100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=spells)
    ctx.account.support.members = [SupportMember(sig="m1", name="a", buffs=[["pinwheel", 300.0, 90]]),
                                   SupportMember(sig="m2", name="b", heal_pct=50)]
    pin, heal = spells[1], spells[0]
    check(feat.every(pin, "m1") == 300 and feat.every(pin, "m2") == 120 and feat.every(pin, "m3") == 120,
          "pinwheel every 300 s for member a only, the skill's 120 s for the rest")
    row = lambda i: party.rows[i]  # noqa: E731
    check(feat.hp_limit(pin, row(1)) == 90 and feat.hp_limit(pin, row(2)) == 100, "HP below 90 % for a only")
    # rc13.11.32: the member's box only raises the row's limit (b's 50 under the row's 70 = 70)
    check(feat.hp_limit(heal, row(2)) == 70 and feat.hp_limit(heal, row(1)) == 70, "member b's 50 % does not lower 70 %")
    run(feat, rect, 30)
    got = sorted((e["spell"], e["who"]) for e in events if e["kind"] == "buff")
    check(("shield", 1) not in got and ("pinwheel", 1) not in got and ("shield", 2) in got,
          f"a has its own list (pinwheel under 90 % only, HP 100 = not now) - no shield; b gets the table ({got})")
    party.rows[1]["hp"] = 85
    run(feat, rect, 5)
    check(any(e["kind"] == "buff" and e["spell"] == "pinwheel" and e["who"] == 1 for e in events),
          "a at 85 % (< 90): pinwheel")


def test_interleave():
    """0b: between danger (50 %) and the heal line, a buff that waited 5 s goes first; at most 3 heals in a row."""
    spells = [_spell("heal", "F5", "both", 0, hp=80), _spell("pinwheel", "F9", "party", 120)]
    party = Party([100, 60, 60, 60])
    feat, ctx, clock, events, rect = setup(party, spells=spells)

    def hurt():
        for r in party.rows[1:]:
            r["hp"] = min(r["hp"], 60)
    order = []
    for _ in range(14):
        hurt()
        run(feat, rect)
        order = [e["kind"] for e in events if e["kind"] in ("heal", "buff")]
    runs, n = [], 0
    for k in order:
        n = n + 1 if k == "heal" else 0
        runs.append(n)
    check("buff" in order and max(runs[:order.index("buff") + 1]) <= 3,
          f"buffs get their turn among heals, never > 3 heals in a row before one ({order})")
    check(any(e["kind"] == "skill_skip" and e["reason"] == "heal_first" for e in events), "skill_skip heal_first")
    for r in party.rows[1:]:
        r["hp"] = 40
    feat._due_t.clear()
    n0 = len(order)
    run(feat, rect)
    order = [e["kind"] for e in events if e["kind"] in ("heal", "buff")]
    check(order[n0:n0 + 1] == ["heal"], "under danger 50 %: the heal first")


TESTS = [test_migrate_7ajbujv, test_hp_gate, test_mp_stop, test_member_choices, test_member_override, test_interleave]

if __name__ == "__main__":
    for fn in TESTS:
        print(f"-- {fn.__name__}")
        fn()
    print("rc13.11 tests OK")
