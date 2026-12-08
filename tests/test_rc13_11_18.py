"""rc13.11.18: the early return to town stays within return_pct + 20 %, can be turned off, and every return says why.

Run: python tests/test_rc13_11_18.py
"""
import sys

from test_rc13_11_17 import Game, check, sv, _town
from lineage_auto.config.models import HealthSettings
from lineage_auto.ui.i18n import I18N


def _dry(hps, early=True, pct=30):
    """No MP, no potion."""
    real = Game.can_cast, Game.feature, Game.read_mp

    def feature(g):
        h = g.account.health
        h.use_potion, h.return_early = False, early
        return real[1](g)
    Game.can_cast, Game.feature, Game.read_mp = lambda *_a: False, feature, lambda *_a: 0
    try:
        return _town(hps, pct=pct)
    finally:
        Game.can_cast, Game.feature, Game.read_mp = real


def _why(g):
    return (g.state.get("town_reason") or {}).get("reason")


def test_emergency():
    g, f, _i = _dry([93, 68, 68, 68])  # mG1RN30H 00:04: -25 % in 2 s
    check(f.danger and not f.returned and "F8" not in g.keys, "limit 30: danger at 68 % with nothing to heal: no town")
    g, f, i = _dry([70, 45])
    check(f.returned and _why(g) == "emergency_no_heal", f"danger at 45 %: town ({g.state.get('town_reason')})")
    check(g.state["town_reason"] == {"reason": "emergency_no_heal", "hp": 45, "mp": 0, "limit": 30}
          and g.recorder.town == g.state["town_reason"], "HP / MP / limit with it, in the summary too")
    g, f, _i = _dry([100, 79, 79], pct=90)
    check(_why(g) == "under_limit", "a limit of 90: its own rule first")


def test_early_off():
    g, f, _i = _dry([70, 45, 44, 31], early=False)
    check(not f.returned and "F8" not in g.keys, "box off: 45 / 31 % stay")
    g, f, _i = _dry([70, 45, 29], early=False)
    check(f.returned and _why(g) == "under_limit", "box off: under 30 % = town")
    check(HealthSettings.from_dict({}).return_early and not HealthSettings.from_dict({"return_early": False}).return_early,
          "on for an old config, saved")


def test_predicted():
    g, f, _i = _town([62, 56, 48], pct=40)
    check(f.returned and _why(g) == "predicted", f"48 %, -14 % in 1 s, limit 40: town ({_why(g)})")
    g, f, _i = _town([100, 80, 61], pct=40)
    check(not f.returned, "61 % >= 40 + 20: stay whatever the forecast")


def test_no_heal_line():
    g, f, _i = _dry([90] * 20)
    check(not g.state.get("no_heal"), "9.5 s: no line yet")
    g, f, _i = _dry([90] * 25)
    check(g.state.get("no_heal"), "over 10 s without a way to heal: the orange line")
    g, f, _i = _town([90] * 25)
    check(not g.state.get("no_heal"), "with MP: no line")


def test_texts():
    for lang, t in I18N.items():
        for why in ("under_limit", "emergency_no_heal", "predicted"):
            t[f"town_{why}"].format(hp=68, mp=2, limit=30, reason=why)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print("all ok")
