"""rc13.11.12: the Buff tab = the user's own rows (free name, page:key, kind, every, when, stop under MP %), one queue with
the Support table for a wizard, "Export & clean" for the hard cases.

Evidence: the user's screenshot (prince "Cài đặt skill - Quân Chủ": Cường Hóa Vũ Khí F1:F11 1200 s, Khiên F1:F10 1200 s,
three skills "Đang phát triển"; MP 8/123 while hunting; hard cases 2000/2000, 1023/1024 MB).
Run: python tests/test_rc13_11_12.py
"""
import json
import os
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_support import Party, run, setup  # noqa: E402
from lineage_auto.config.models import AccountSettings, BuffSkillSetting, SupportSpell  # noqa: E402
from lineage_auto.features import buff as bf  # noqa: E402
from lineage_auto.runtime import hard_cases, hunt_metrics  # noqa: E402


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)
    print("ok  ", msg)


class T:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _buff(cls="prince"):
    from test_attack_range import Ctx
    ctx = Ctx(cls)
    ctx.account.ensure_skill_maps()
    clock, pressed = T(), []
    feat = bf.BuffFeature(ctx, clock=clock, icon_present=lambda sid: True, cast_wait=0, cast_gap=0,
                          sleep=lambda s: None)
    feat.read_cursor = lambda: "arrow"
    ctx.press_slot = lambda page, key, double=False: pressed.append(f"{page}:{key}")
    return ctx, feat, clock, pressed


def test_free_row_on_time():
    ctx, feat, clock, pressed = _buff()
    ctx.account.buff_skills["F12"] = BuffSkillSetting(enabled=True, name="Vu khi thanh", page="F1", repeat_sec=600,
                                                      mp_stop_pct=0)
    feat.on_start()
    check(pressed == ["F1:F12"], f"a typed row (no catalog skill, no icon) goes out at the start ({pressed})")
    clock.now = 599
    feat.tick(None)
    check(pressed == ["F1:F12"], "not again before 600 s")
    clock.now = 600
    feat.tick(None)
    check(pressed == ["F1:F12", "F1:F12"], "again at 600 s")
    ev = [e for e in ctx.recorder.events if e["kind"] == "buff_cast"] if hasattr(ctx.recorder, "events") else []
    check(not ev or ev[-1].get("due_wait_s") == 0.0, "buff_cast due_wait_s 0 when on time")


def test_old_config_kept():
    old = {"character_class": "prince", "buff_skills": {
        "F11": {"enabled": True, "skill_id": "385", "duration_sec": 1200, "page": "F1"},
        "F10": {"enabled": True, "skill_id": "391", "duration_sec": 1200, "page": "F1"}}}
    a = AccountSettings.from_dict(old)
    got = {k: (b.enabled, b.page, b.period(), b.skill_id) for k, b in a.buff_skills.items() if b.active}
    check(got == {"F11": (True, "F1", 1200, "385"), "F10": (True, "F1", 1200, "391")},
          f"old 2 rows: page / key / time unchanged ({got})")
    check(a.buff("F11").mp_stop_pct == 30 and a.buff("F11").kind == "self" and a.buff("F11").when == "always",
          "a prince's old rows get 'stop under MP 30 %', kind self, always")
    back = AccountSettings.from_dict(a.to_dict())
    check({k: (b.page, b.period(), b.mp_stop_pct) for k, b in back.buff_skills.items() if b.active}
          == {"F11": ("F1", 1200, 30), "F10": ("F1", 1200, 30)}, "round trip")
    w = AccountSettings.from_dict(dict(old, character_class="wizard"))
    check(w.buff("F11").mp_stop_pct == 0, "a wizard's rows keep 0 (the Support table has its own MP stop)")


def test_mp_stop_waits():
    ctx, feat, clock, pressed = _buff()
    ctx.account.buff_skills["F10"] = BuffSkillSetting(enabled=True, name="Khien", page="F1", repeat_sec=1200,
                                                      mp_stop_pct=30)
    ctx.state["mp_abs"] = (8, 123)
    feat.on_start()
    feat.tick(None)
    check(pressed == [], "MP 8/123 (7 %) < 30 %: the row waits, nothing pressed")
    check(any(e.get("reason") == "mp_stop" for e in ctx.recorder.events if e["kind"] == "skill_skip")
          if hasattr(ctx.recorder, "events") else True, "skill_skip mp_stop")
    ctx.state["mp_abs"] = (60, 123)
    feat.tick(None)
    check(pressed == ["F1:F10"], "MP 49 %: pressed")


def test_when_and_queue():
    ctx, feat, clock, pressed = _buff()
    a = ctx.account
    a.buff_skills["F10"] = BuffSkillSetting(enabled=True, name="fight only", page="F1", repeat_sec=300, when="fight")
    a.buff_skills["F11"] = BuffSkillSetting(enabled=True, name="idle only", page="F1", repeat_sec=300, when="idle")
    a.buff_skills["F12"] = BuffSkillSetting(enabled=True, name="always", page="F1", repeat_sec=300)
    feat.tick(None)
    check(sorted(pressed) == ["F1:F11", "F1:F12"], f"between fights: idle + always rows, not the fight one ({pressed})")
    del pressed[:]
    clock.now = 400
    feat._last_press = None
    feat.tick_fight(None)
    check(len(pressed) == 1, f"in a fight one press a beat ({pressed})")
    queued = [e for e in getattr(ctx.recorder, "events", []) if e["kind"] == "skill_skip" and e.get("reason") == "queued"]
    clock.now = 402
    feat.tick_fight(None)
    check(sorted(pressed) == ["F1:F10", "F1:F12"], f"the queued one goes on the next beat, none dropped ({pressed})")
    check(not hasattr(ctx.recorder, "events") or (queued and "waited_s" in queued[0]),
          "the waiting row says skill_skip queued {waited_s}")


def test_longest_overdue_first():
    ctx, feat, clock, pressed = _buff()
    a = ctx.account
    a.buff_skills["F10"] = BuffSkillSetting(enabled=True, name="a", page="F1", repeat_sec=100)
    a.buff_skills["F11"] = BuffSkillSetting(enabled=True, name="b", page="F1", repeat_sec=50)
    feat.last_cast[feat._slot("F10")] = 0.0
    feat.last_cast[feat._slot("F11")] = 0.0
    check(feat._due(120) == ["F11", "F10"], "F11 due at 50 (70 s late) before F10 due at 100 (20 s late)")


def _wizard(rows_buff, spells):
    party = Party([100, 100])
    feat, ctx, clock, events, rect = setup(party, spells=spells)
    a = ctx.account
    a.support.enabled = True
    a.ensure_skill_maps()
    for key, b in rows_buff.items():
        a.buff_skills[key] = b
    ctx.input.press = lambda k: party.key(k, clock, feat.table())
    feat._ref = lambda spell, frame=None: "ready"  # no pictures here: the faked countdown is the proof
    return party, feat, ctx, clock, events, rect


def test_wizard_one_queue():
    spells = [SupportSpell(role="buff", name="support 1300", page="F2", key="F7", target="self", repeat_sec=1300)]
    party, feat, ctx, clock, events, rect = _wizard(
        {"F10": BuffSkillSetting(enabled=True, name="buff tab 1200", page="F1", repeat_sec=1200)}, spells)
    check(bf.BuffFeature(ctx).enabled_keys() == [], "the wizard's Buff tab presses nothing itself")
    t0 = clock.now
    run(feat, rect, 2)
    casts = [(e["key"], round(clock.now - t0, 2)) for e in events if e["kind"] == "buff_cast"]
    keys = [c[0] for c in casts]
    check(sorted(keys) == ["F10", "F7"], f"both due at t0: both pressed, none dropped ({casts})")
    check(clock.now - t0 <= 2 * 0.6 + 2.5, f"within 2 x MIN_GAP (+ the countdown wait) ({clock.now - t0:.2f} s)")
    check(any(e["kind"] == "skill_skip" and e.get("reason") == "queued" for e in events), "the second one: queued")


def test_wizard_heal_first():
    spells = [SupportSpell(role="heal", name="heal", page="F2", key="F5", target="both", hp_below=80),
              SupportSpell(role="buff", name="support 1300", page="F2", key="F7", target="self", repeat_sec=1300)]
    party, feat, ctx, clock, events, rect = _wizard(
        {"F10": BuffSkillSetting(enabled=True, name="buff tab 1200", page="F1", repeat_sec=1200)}, spells)
    party.rows[1]["hp"] = 30  # under danger_pct
    run(feat, rect, 5)
    order = [e["kind"] if e["kind"] == "heal" else e["key"] for e in events if e["kind"] in ("heal", "buff_cast")]
    check(order[:1] == ["heal"] and {"F10", "F7"} <= set(order), f"urgent heal first, then both buffs ({order})")


def test_same_slot_merged():
    spells = [SupportSpell(role="buff", name="shield", page="F1", key="F10", target="self", repeat_sec=1300)]
    party, feat, ctx, clock, events, rect = _wizard(
        {"F10": BuffSkillSetting(enabled=True, name="Khien", page="F1", repeat_sec=1200)}, spells)
    table = [(s.slot, s.repeat_sec) for s in feat.table() if s.enabled]
    check(table == [("F1:F10", 1200)], f"F1:F10 in both tables = one row, the shorter time ({table})")
    check(ctx.state["skill_dup_slots"] == ["F1:F10"], "yellow 'merged' line")
    run(feat, rect, 3)
    check(party.keys.count(("F1", "F10")) == 1, f"pressed once ({party.keys})")


def test_due_wait_summary():
    ev = [{"kind": "buff_cast", "key": "F10", "page": "F1", "due_wait_s": w} for w in (0.0, 1.0, 2.5)]
    m = hunt_metrics._due_wait(ev)
    check(m == {"F1:F10": {"p50": 1.0, "max": 2.5, "n": 3}}, f"summary skill_due_wait_s {m}")


def test_export_and_clean():
    tmp = tempfile.mkdtemp(prefix="hc_")
    d = hard_cases.hard_dir(tmp)
    os.makedirs(d, exist_ok=True)
    for i in range(3):
        open(os.path.join(d, f"hc_{i}.jpg"), "wb").write(b"x" * 100)
        open(os.path.join(d, f"hc_{i}.txt"), "w").write("")
    json.dump({"images": {}}, open(os.path.join(d, "labels.json"), "w"))
    archive, info, gone = hard_cases.export_and_clean(tmp, os.path.join(tmp, "out.zip"))
    names = zipfile.ZipFile(archive).namelist()
    check(gone == 3 and "hc_0.jpg" in names and not [n for n in os.listdir(d) if n.endswith(".jpg")],
          f"exported 3 pictures, then deleted them ({gone}, {sorted(names)})")


TESTS = [test_free_row_on_time, test_old_config_kept, test_mp_stop_waits, test_when_and_queue,
         test_longest_overdue_first, test_wizard_one_queue, test_wizard_heal_first, test_same_slot_merged,
         test_due_wait_summary, test_export_and_clean]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for t in TESTS:
        print("--", t.__name__)
        t()
    print("rc13.11.12 tests OK")
