"""rc12.1 (mSKCU724/r135815: elf 마도활 Lv31, 189 s, 1 kill, client 1324x993 on 26.11.27).

1. GameWindow.resize_client / session.fit_client on a real window made 1324x993 and 1343x1007 -> 1280x960, the
   top-left corner kept; a window that refuses -> start stops with the reason
2. (models: tests/test_monsters.py - orc_v1/v2/v3 on both orc grounds)
3. stand still: the monster we hit leaves the hand reach -> dropped at once; a walk -> fight over, spot skipped
   DRIFT_SKIP_SEC; two walks -> hand reach capped at 0.9 x the nearest; replay of the r135815 fights: no click
   after a walk
4. the ring phantom of r135815 t=145-189 (cursor "attack" on an empty spot 45 px away): the first fight ends on
   the walk within ~2 s, the spot is not taken again within PHANTOM_SEC, the repeat is a "phantom" hard case
   saved without a monster box
5. out of arrows (indirect): 2 walks + 3 near caps in 2 min -> no hand attack, flag for the red UI line
Run: python tests/test_rc12_1.py
"""
import json
import math
import os
import sys
import tempfile
import time
import types
from dataclasses import asdict

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_attack_range import CHAR, Ctx, Rec, Tg, check  # noqa: E402
from lineage_auto import characters  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat as cb  # noqa: E402
from lineage_auto.features.targeting import TargetingFeature  # noqa: E402

REC = os.path.join(ROOT, "records_game", "mSKCU724", "r135815")
PHANTOM = (685, 380)


def test_fit_window():
    if sys.platform != "win32":
        print("skip: Windows only")
        return
    import tkinter as tk
    from lineage_auto.runtime.session import fit_client
    from lineage_auto.winapi.window import GameWindow

    root = tk.Tk()
    try:
        for w, h in ((1324, 993), (1343, 1007)):
            root.geometry(f"{w}x{h}+40+30")
            root.update()
            win = GameWindow(int(root.wm_frame(), 16), "fake game")
            before = win.client_rect()
            check((before.w, before.h) == (w, h), f"fake client {before.w}x{before.h}")
            logs = []
            bad = fit_client(win, logs.append)
            root.update()
            after = win.client_rect()
            check(bad is None and (after.w, after.h) == (1280, 960) and (after.x, after.y) == (before.x, before.y),
                  f"{w}x{h} -> {after.w}x{after.h}, top-left {before.x},{before.y} -> {after.x},{after.y}, {logs}")
            check(logs == [f"game window {w}x{h} -> 1280x960"], "one log line")
            check(fit_client(win, logs.append) is None and len(logs) == 1, "1280x960 already: nothing done")
    finally:
        root.destroy()
    from lineage_auto.runtime.session import fit_client as fc
    from lineage_auto.winapi.window import ClientRect
    stuck = types.SimpleNamespace(client_rect=lambda: ClientRect(0, 0, 1324, 993), resize_client=lambda w, h: None)
    logs = []
    check(fc(stuck, logs.append) == (1324, 993, "the game kept its size") and "FAILED" in logs[0],
          f"a game that keeps its size: refused with the reason {logs}")


def test_fit_access_denied():
    """G1RN30H: the game runs elevated -> SetWindowPos error 5 -> offer a UAC restart, never for other errors."""
    from lineage_auto.ui.panels import window_panel as wp
    calls = []
    app = types.SimpleNamespace(request_save=lambda: calls.append("save"), on_close=lambda: calls.append("close"))
    tab = types.SimpleNamespace(app=app, t=lambda k, **kw: k)
    denied = "(5, 'SetWindowPos', 'Access is denied.')"
    old = (wp.is_admin, wp.relaunch_as_admin, wp.messagebox.askyesno)
    try:
        wp.is_admin, wp.relaunch_as_admin = (lambda: False), (lambda: calls.append("uac") or True)
        wp.messagebox.askyesno = lambda *a: calls.append("ask") or True
        check(wp.offer_admin(tab, denied) and calls == ["ask", "save", "uac", "close"], f"denied: restart {calls}")
        calls.clear()
        check(not wp.offer_admin(tab, "client stays 1324x993") and not calls, "other failure: no offer")
        wp.relaunch_as_admin = lambda: False  # UAC "No"
        check(not wp.offer_admin(tab, denied) and "close" not in calls, "UAC refused: the tool stays open")
        calls.clear()
        wp.is_admin = lambda: True
        check(not wp.offer_admin(tab, denied) and not calls, "already admin: no offer")
    finally:
        wp.is_admin, wp.relaunch_as_admin, wp.messagebox.askyesno = old


def _fight(point, frames, ctx=None):
    ctx = ctx or Ctx("elf")
    ctx.frames = frames
    ctx.account.melee_max_sec = 3.0
    tg = Tg(ctx, point)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cb.CursorProbe.current_hash = staticmethod(lambda: "sword")
    cf.engage(types.SimpleNamespace(local=point, screen=ctx.rect().to_screen(*point)), ctx.rect(), CHAR)
    return ctx, cf, tg


def test_stand_still():
    from test_attack_range import shifted, texture
    img = texture()
    walk = [img] + [shifted(img, 40 * n, -20 * n) for n in range(1, 8)]
    far = (CHAR[0] + 240, CHAR[1])
    ctx, cf, tg = _fight(far, list(walk))
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    check(clicks and clicks[-1][1:] == ctx.rect().to_screen(*CHAR), "the last click is the stop click on the character")
    check(cf.last_outcome == "range_walk" and not ctx.state.get("drift_cap_px"), "one walk: fight over")
    ctx2, cf2, _ = _fight((CHAR[0] + 210, CHAR[1]), list(walk), ctx=ctx)
    real = TargetingFeature(ctx)
    check(not ctx.state.get("drift_cap_px") and not ctx.recorder.kinds("reach_cap")
          and not real.in_hand_reach((CHAR[0] + 300, CHAR[1]), CHAR)
          and ctx.account.scan.attack_range_px_learned == 189,
          "rc13.10: walks at 240 / 210 px (>= 60 % of 340) cut the reach in use to 0.9 x 210 = 189 px")

    # the monster we hit walks out of the hand reach -> dropped at once, no more clicks
    ctx = Ctx("elf")
    ctx.frames = [img]
    tg = Tg(ctx, (CHAR[0] + 100, CHAR[1]))
    moves = iter([(CHAR[0] + 100, CHAR[1])] * 4 + [(CHAR[0] + 500, CHAR[1])] * 400)  # past 340 x 1.35 (rc13.7)

    def track(rect, anchor, char=None):
        p = next(moves)
        return types.SimpleNamespace(local=p, local_x=p[0], local_y=p[1])
    tg.track_current = track
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf.engage(types.SimpleNamespace(local=tg.point, screen=ctx.rect().to_screen(*tg.point)), ctx.rect(), CHAR)
    end = ctx.recorder.kinds("fight_end")[-1]
    # rc13.11.9 A3: a bow lock out of the reach on 2 detections = out_of_reach_drop (outcome lost, our feet clicked)
    check(end["outcome"] == "lost" and "out of the reach" in end["detail"]
          and ctx.recorder.kinds("out_of_reach_drop"),
          f"left the reach: {end['outcome']} / {end['detail']}")
    clicks = [x for x in ctx.input.log if x[0] == "click"]
    check(all(x[1] - ctx.rect().x < CHAR[0] + 150 for x in clicks), "no click on it out there")


def test_skip_10s():
    ctx = Ctx("elf")
    clock = {"t": 1000.0}
    tg = TargetingFeature(ctx, clock=lambda: clock["t"])
    tg.char = CHAR
    p = (CHAR[0] + 220, CHAR[1])
    tg.block(p, ttl=cb.DRIFT_SKIP_SEC)
    check(tg.is_blocked(p), "skipped right after the walk")
    clock["t"] += cb.DRIFT_SKIP_SEC + 0.1
    check(not tg.is_blocked(p), f"taken again after {cb.DRIFT_SKIP_SEC:.0f} s")


def test_out_of_arrows():
    ctx = Ctx("elf")
    tg = TargetingFeature(ctx)
    cf = cb.CombatFeature(ctx, targeting=tg)
    cf._fight_start = time.time()
    for _ in range(3):
        cf._dist = 45
        cf._finish(None, "cap", (685, 380))
    check(ctx.state.get("no_damage") and ctx.recorder.kinds("no_damage") and not ctx.state.get("out_of_arrows"),
          "3 near caps, no kill line: 'no damage' warning, not out of arrows yet")
    cf._note_drift(221, False)
    check(not ctx.state.get("out_of_arrows"), "one walk is not enough")
    cf._note_drift(248, False)
    check(ctx.state.get("out_of_arrows") and ctx.recorder.kinds("out_of_arrows"),
          "2 walks + 3 near caps within 2 min = out of arrows")
    check(not tg.in_hand_reach((CHAR[0] + 40, CHAR[1]), CHAR), "no hand attack any more, not even next to us")
    knight = Ctx("knight")
    kc = cb.CombatFeature(knight, targeting=TargetingFeature(knight))
    kc._fight_start = time.time()
    for _ in range(3):
        kc._dist = 40
        kc._finish(None, "cap", (680, 380))
    kc._note_drift(150, False)
    kc._note_drift(150, False)
    check(not knight.state.get("out_of_arrows"), "a melee class has no arrows")
    ok = Ctx("elf")
    oc = cb.CombatFeature(ok, targeting=TargetingFeature(ok))
    oc._fight_start = time.time()
    for outcome in ("cap", "cap", "chat_kill", "cap"):
        oc._dist = 45
        oc._finish(None, outcome, (685, 380))
    check(not ok.state.get("no_damage"), "a kill line between the caps: no warning")
    from lineage_auto.ui import i18n
    check(i18n.I18N["vi"]["warn_out_of_arrows"] == "Hết tên – nạp tên rồi bấm săn lại"
          and all(k in i18n.I18N[lang] for lang in ("ko", "en", "vi")
                  for k in ("warn_out_of_arrows", "warn_no_damage", "fit_1280", "fit_fail")),
          "UI lines in vi / ko / en")


def test_phantom_hard_case():
    from lineage_auto.runtime.hard_cases import HardCases
    import numpy as np
    with tempfile.TemporaryDirectory() as d:
        hc = HardCases(d)
        img = np.random.default_rng(3).integers(0, 255, (960, 1280, 3), dtype=np.uint8)
        path = hc.save(img, PHANTOM, kind="phantom", src="idle", map_key="blessed_orc")
        labels = json.load(open(os.path.join(hc.dir, "labels.json"), encoding="utf-8"))["images"]
        row = labels[os.path.basename(path)]
        check(path and row["monster"] == [] and row["boxes"] == [] and row["todo"]
              and open(path[:-4] + ".txt").read() == "", "a phantom is saved for review without a monster box")


class _Rec(Rec):
    def __getattr__(self, name):  # frame / begin_scan / ...: not needed here
        return lambda *a, **k: None


def _replay(rec):
    import test_hunt_records as th
    r = th.Replay(rec, hunt_map="blessed_orc", zone=th.ZONE)
    meta = json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))
    conv = AccountSettings.from_dict({"character_class": "elf", "scan": meta["scan"]}).scan
    for k, v in asdict(conv).items():
        setattr(r.ctx.account.scan, k, v)
    r.ctx.account.character_class = "elf"
    r.ctx.character = characters.get("elf")
    r.ctx.state["offset"] = (0.0, 0.0)
    r.ctx.recorder = _Rec()
    r.targeting.char = th.CHAR
    return r, th


def test_replay_r135815():
    if not os.path.exists(os.path.join(REC, "frames.jsonl")):
        print("skip: r135815 not on this machine")
        return
    r, th = _replay(REC)
    clicks = []
    click = r.ctx.input.click_at
    clicks_cap = []
    r.ctx.input.click_at = lambda x, y: (clicks.append((r.clock.now, (x, y))),
                                         clicks_cap.append((r.clock.now, (x, y), r.ctx.state.get("drift_cap_px"))),
                                         click(x, y))
    windows = r.fights(ranged=True)
    walks = r.ctx.recorder.kinds("range_walk")
    ends = r.ctx.recorder.kinds("fight_end")
    print(f"   {len(windows)} fights, outcomes {[o for _a, _b, o in windows]}, {len(walks)} walks, "
          f"cap {r.ctx.state.get('drift_cap_px')}")
    after = 0
    for a, b, o in windows:
        if o == "range_walk":
            stop = max(t for t, _p in clicks if a <= t <= b)  # the stop click on the character comes last
            after += sum(1 for t, p in clicks if a <= t <= b and t > stop)
    check(after == 0, "0 clicks after a walk")
    check(not r.ctx.recorder.kinds("reach_cap"), "rc12.4: no reach cap")


def test_ring_phantom():
    if not os.path.exists(os.path.join(REC, "frames.jsonl")):
        print("skip: r135815 not on this machine")
        return
    from lineage_auto.features import ring_probe as rp
    from lineage_auto.features import targeting as tgm
    r, th = _replay(REC)
    mouse = r.mouse
    orig = mouse.update

    def cursor():  # the game PC's cursor: "attack" on the empty spot 45 px right of the elf
        xy = mouse["xy"]
        return "attack" if xy and math.hypot(xy[0] - PHANTOM[0], xy[1] - PHANTOM[1]) <= 10 else "ground"
    cb.CursorProbe.current_hash = tgm.CursorProbe.current_hash = rp.CursorProbe.current_hash = staticmethod(cursor)
    saved = []
    r.ctx.hard_case = lambda rect, p, kind="cursor", src="": saved.append(kind)
    r.ctx.account.scan.hover_settle = 0.0
    ring = rp.RingProbeFeature(r.ctx, clock=lambda: r.clock.now)
    ring.targeting = r.targeting
    points = rp.ring_points  # rc13.9: the ring is (70, 130) px now - this replay's phantom stood at 45 px
    rp.ring_points = lambda cx, cy, gw, gh, **_k: points(cx, cy, gw, gh, radii=(45, 90))
    ring.after_fight(PHANTOM, "ring_gone")  # recorded at t=90.5 and 123: ring_gone at the same spot
    clicks = []
    r.ctx.input.click_at = lambda x, y: clicks.append((round(r.clock.now, 1), (x, y)))
    r.ctx.input.move = lambda x, y: orig(xy=(x, y))
    fights = []
    r.clock.now = 145.1
    while r.clock.now < 189.3:
        r.ctx.running = True
        target = ring.sweep(r.rect, th.CHAR, "idle")
        if target is not None:
            start = r.clock.now
            r.combat.engage_ranged(target, r.rect, th.CHAR, ring=True)
            ring.after_fight(target.local, r.combat.last_outcome)
            fights.append((round(start, 1), round(r.clock.now - start, 1), r.combat.last_outcome))
        r.clock.now += rp.COOLDOWN
    rp.ring_points = points
    print(f"   ring fights {fights}, hard cases {saved}, clicks {len(clicks)}")
    check(len(fights) == 1 and fights[0][2] in ("range_walk", "brake") and fights[0][1] <= 4.0,
          "one fight on the phantom, ended by the walk within 4 s (recorded: 4 caps of 10 s; rc12.5: each "
          "click waits 0.3 s for the brake read)")
    check(saved == ["phantom"], "the repeat is saved as a phantom hard case")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"== {name}")
            fn()
    print("rc12.1 tests OK")


if __name__ == "__main__":
    main()
