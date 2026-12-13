"""rc13.11.15: the CPU guard never cuts the detection for the bot's own CPU, a monster beside a party member is a target, a
village animal's name counts in the village only, a bow never presses / walks without need, buff clocks per member NAME,
"buff only" list, a wizard that does not lead follows. The two-wizard party: tests/test_combat_e2e.py o.

Run: python tests/test_rc13_11_15.py
"""
import glob
import json
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import cv2  # noqa: E402
from test_attack_range import CHAR, Ctx, check  # noqa: E402
from lineage_auto import monsters  # noqa: E402
from lineage_auto.config.models import SupportMember  # noqa: E402
from lineage_auto.features import combat as cb, exploration as ex, targeting as tgm  # noqa: E402
from lineage_auto.features.leader import LeaderHome  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402
from lineage_auto.runtime import detector as det  # noqa: E402
from lineage_auto.vision import party_screen  # noqa: E402
from lineage_auto.vision.name_reader import NameReader  # noqa: E402


# ---------------------------------------------------------------- A
def _detector(gpu=False):
    d = det.DetectorThread.__new__(det.DetectorThread)
    d.ctx = Ctx("elf")
    d.gpu, d.size, d.map_key = gpu, 416, "pirate_island"
    d.fps, d.floor, d.fps_why = {"search": 2, "fight": 6}, {"search": 2, "fight": 6}, {}
    d.threads = {"search": 1, "fight": 1}
    d._night, d._night640, d._ms640 = False, None if gpu else False, []
    return d


def test_cpu_guard():
    d = _detector(gpu=True)
    d.ctx.recorder.count = lambda *a: None
    for pct, own in ((172, 4), (264, 6), (127, 1)):  # 101410: the bot's own work
        check(not d._cpu_guard(pct, own) and d.fps == {"search": 2, "fight": 6}, f"bot {pct} %, detector {own} %: rates kept")
    check("bot's own work" in d.cpu_why, f"detect_stats says why ({d.cpu_why})")
    check(d._cpu_guard(120, 90) and d.fps == {"search": 1, "fight": 5}, "the detector itself is the load: one step down")
    d = _detector(gpu=True)
    d.ctx.state["cpu_pct"] = 170
    check(d.period("search") == 1 / det.SEARCH_FPS_FAST, "GPU: fast search whatever the bot's CPU")
    check(d._slow_down("fight", 60, 6) > det.CPU_SHARE and d.fps["fight"] == 6, "GPU ms are no CPU time")


def test_night_640():
    for ms, size in ((9, 640), (70, 416)):
        d = _detector(gpu=True)
        check(d.night_size(416) == 416, "day: the set size")
        d._night = True
        check(d.night_size(416) == 640, "night on a GPU: 640 until measured")
        for _ in range(det.NIGHT_640_READS):
            d._note_640(640, ms)
        check(d.night_size(416) == size, f"{ms} ms at 640 -> {size}")
        check(d._near_size() <= 416, "the native near crop is never blown up to 640")
    check(_detector().night_size(416) == 416, "no GPU: 416")


def test_thread_cpu():
    if os.name == "nt":
        got = det.thread_cpu()
        check("MainThread" in got and got["MainThread"] > 0, f"CPU seconds by thread ({got})")
    check(cv2.getNumThreads() == 1, "OpenCV runs on one thread")


# ---------------------------------------------------------------- B
def _tg(cls="elf"):
    ctx = Ctx(cls)
    ctx.state["char"] = CHAR
    tg = TargetingFeature(ctx)
    tg.name_reader = NameReader(next(c for c in monsters.load_all() if c.key == "pirate_island"))
    return ctx, tg


def test_member_column():
    _ctx, tg = _tg()
    top = (CHAR[0] + 200, CHAR[1] - 80)
    tg._players = [(top, (top[0], top[1] + 86))]
    check(tg.on_player((top[0] + 4, top[1] + 45)) == "member", "the member's own body")
    for dx in (-45, -30, 30, 45):
        check(tg.on_player((top[0] + dx, top[1] + 45)) is None, f"a monster {dx} px beside the member is a target")
    check(tg._not_monster((top[0], top[1] + 40), tg.ctx.rect()) is None, "a box on a member is hovered (the name decides)")


def test_member_name_decides():
    ctx, tg = _tg()
    top = (CHAR[0] + 200, CHAR[1] - 80)
    tg._players = [(top, (top[0], top[1] + 86))]
    p = (top[0] + 4, top[1] + 45)
    ctx.grabber = types.SimpleNamespace(grab_bgr=lambda r: None)
    real = tgm.party_bars.name_near
    tgm.party_bars.name_near = lambda *a: False
    try:
        tg.name_reader.read_near = lambda f, m: None
        n0 = len(ctx.recorder.kinds("target_reject"))
        check(tg._not_target(p, ctx.rect()) == "member" and len(ctx.recorder.kinds("target_reject")) == n0 + 1,
              "no monster's name under the attack cursor: the member")
        check(not tg.is_banned(p), "no ban for it")
        tg.name_reader.read_near = lambda f, m: {"name": "곰", "class": "bear", "score": 0.6}
        check(tg._not_target(p, ctx.rect()) == "member", "a one-syllable read (곰, out of scenery) proves nothing")
        tg.name_reader.read_near = lambda f, m: {"name": "와일드 팡", "class": "wild_fang", "score": 0.9}
        check(tg._not_target(p, ctx.rect()) is None, "attack cursor + a monster's name: fought, member or not")
        check(tg.on_player(p) is None, "the drag right after passes too")
        tg._name_ok = (p, time.time() - 5)
        check(tg.on_player(p) == "member", "for 1.5 s only")
    finally:
        tgm.party_bars.name_near = real


def test_village_names():
    ctx, tg = _tg()
    tg._zone_reads = ["other", "other"]
    ctx.grabber = types.SimpleNamespace(grab_bgr=lambda r: None)
    real = tgm.party_bars.name_near
    tgm.party_bars.name_near = lambda *a: False
    try:
        for name in ("늑대", "돼지", "도일의 개"):
            tg.name_reader.read_near = lambda f, m, name=name: {"name": name, "class": "x", "score": 0.6}
            ctx.state["safety_zone"] = False
            check(tg.name_gate((700, 300), ctx.rect(), "f") is None, f"{name} out in the field: a misread boar, fought")
            ctx.state["safety_zone"] = True
            check(tg.name_gate((700, 300), ctx.rect(), "f") == "name_not_monster", f"{name} in the village: refused")
        tg.name_reader.read_near = lambda f, m: {"name": "작은 상자", "class": "small_box", "score": 0.8}
        ctx.state["safety_zone"] = False
        check(tg.name_gate((700, 300), ctx.rect(), "f") == "name_not_monster", "a chest is refused everywhere")
    finally:
        tgm.party_bars.name_near = real


def test_rejects_replayed():
    """The player_member / wolf rejects of the two recordings: old circle (45 px) vs the column of this build."""
    for rec in ("20261207_101410_hunt", "new_8_pc03"):
        found = glob.glob(os.path.join(ROOT, "records_game", rec, "**", "events.jsonl"), recursive=True)
        if not found:
            print(f"SKIP {rec} not on this machine")
            continue
        folder = os.path.dirname(found[0])
        ev = [json.loads(x) for x in open(found[0], encoding="utf-8")]
        fr = [json.loads(x) for x in open(os.path.join(folder, "frames.jsonl"), encoding="utf-8")]
        rej = [e for e in ev if e["kind"] == "target_reject" and e["why"] == "player_member"]
        still = near = 0
        for e in rej:
            f = min(fr, key=lambda x: abs(x["t"] - e["t"]))
            name = f.get("file") or f.get("frame")
            img = cv2.imread(os.path.join(folder, name)) if isinstance(name, str) else None
            if img is None or abs(f["t"] - e["t"]) > 2:
                continue
            near += 1
            _ctx, tg = _tg()
            tg.leader.point = party_screen.find(img, CHAR)
            tg._read_team(img, CHAR)
            still += tg.on_player(tuple(e["point"])) is not None
        print(f"   {rec}: {len(rej)} player_member rejects, {near} with a frame, {still} still on the member's column")
        # pc03: 11 of the 21 are the poisoned member itself (t 73-95)
        most = {"20261207_101410_hunt": 10, "new_8_pc03": 21}[rec]
        check(still <= most, f"{rec}: {still} of {near} left (rc13.11.14: all)")


def test_bow_never_forced():
    ctx, tg = _tg("elf")
    ctx.state["hp_falling"] = True
    ctx.recorder.hover = lambda *a, **k: None
    real = cb.CursorProbe.current_hash
    cb.CursorProbe.current_hash = staticmethod(lambda: "ground")
    try:
        foot = (CHAR[0], CHAR[1] + 33)
        check(tg.probe([foot], ctx.rect()) is None and not getattr(tg, "force_drag", None), "bow: no foot_force target")
        cf = cb.CombatFeature(ctx, targeting=tg)
        tg.force_drag = (foot, time.time(), "ground")
        check(not cf._drag_to_chat(*ctx.rect().to_screen(*foot)) and not any(x[0] == "hold" for x in ctx.input.log),
              "bow: no press without the attack cursor")
    finally:
        cb.CursorProbe.current_hash = real


def test_bow_anchor():
    ctx, _tg_ = _tg("elf")
    e = ex.ExplorationFeature.__new__(ex.ExplorationFeature)
    e.ctx = ctx
    grabs = []
    e._grab = lambda rect: grabs.append(1)
    e._spot_frame, e._anchor_n = None, 0
    e.targeting = types.SimpleNamespace(leader=None, reach_in_use=lambda r: 400)
    e.anchor_vec = lambda: (74.0, 10.0)  # 101410 t 130: "3.7 steps off" -> 2 anchor clicks, the screen slid 160 px
    check(e._anchor(ctx.rect(), CHAR) is False and not grabs, "3.7 steps off, reach 400 px: the bow stands")
    e.anchor_vec = lambda: (450.0, 0.0)
    e._anchor(ctx.rect(), CHAR)
    check(grabs, "past the reach: the anchor rule looks again")


# ---------------------------------------------------------------- D
def _support(n=4, **kw):
    from test_rc13_11_4 import Party, _party_buff, setup
    party = Party([100] * n, **kw)
    return party, setup(party, spells=[_party_buff()])


def test_rows_move():
    from test_rc13_11_4 import _ticks
    party, (feat, ctx, clock, events, rect) = _support()
    _ticks(feat, rect, clock, 6)
    got = lambda n=0: [e["who"] for e in events[n:] if e["kind"] == "buff_cast"]  # noqa: E731
    check(sorted(got()) == [1, 2, 3], f"one round for all ({got()})")
    a, b = party.rows[1], party.rows[2]
    a["row"], b["row"] = 2, 1
    party.rows[1], party.rows[2] = b, a
    n = len(events)
    clock.now += 60
    _ticks(feat, rect, clock, 6)
    check(not got(n), f"two rows swapped: nobody again in the same cycle ({got(n)})")
    table = dict(ctx.state["support_members"])
    check(len(table) == 3 and all(c[0][1] == "left" for c in table.values()), f"tab: 3 members x time left ({table})")


def test_buff_only():
    from test_rc13_11_4 import _ticks
    party, (feat, ctx, clock, events, rect) = _support()
    key = feat.identify([dict(r) for r in party.rows])[2]["name_key"]
    # rc13.11.32: "buff only" -> no_shared: the ticked member gets no shared buff, the rest do
    feat.settings.members = [SupportMember(sig=key, name="B", no_shared=True)]
    _ticks(feat, rect, clock, 8)
    who = sorted(e["who"] for e in events if e["kind"] == "buff_cast")
    check(who == [1, 3], f"the ticked member gets no shared buff ({who})")
    check([c[0][1] for _n, c in ctx.state["support_members"]] == ["left", "other", "left"], "tab: B = not for it")
    from lineage_auto.config.models import _members_v32
    old = _members_v32([{"sig": "self"}, {"sig": "x", "only": True}, {"sig": "y"}])
    check([m.no_shared for m in old] == [False, False, True] and not _members_v32([{"sig": "x"}])[0].no_shared,
          "an old config: the members NOT ticked \"buff only\" become no_shared (same people buffed); none ticked = none")


def test_wizard_follows():
    ctx = Ctx("wizard")
    ctx.account.scan.home_mode, ctx.account.scan.move_range = "leader", 0
    lead = LeaderHome(ctx)
    check(lead.wanted() and lead.leash() > 0, "a wizard (move_range 0) follows the crown")
    lead.self_leader = True
    check(not lead.wanted(), "the crown on our own row: we lead, nobody to follow")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            fn()
    print("all ok")
