"""rc13.11.49 (bước 2) e2e: two accounts on ONE PC - two FakeGames in two 956x717 windows side by side on a fake
1920x1080 screen with ONE mouse and ONE keyboard focus, one InputArbiter, each AccountSession running its real loop in
its own thread on its own fake clock. A scheduler lets the thread with the lowest clock run (discrete events), so the
waits for the shared mouse are measured in game time.

    python tests/test_two_accounts.py [kw kk stop user]

kw   knight (pull guard, g1-like scene) + support wizard (3 members losing HP, heals + buffs): both work, fight_hz /
     heals >= 70 % of each one alone, turn wait p90 <= 300 ms / max <= 1 s, urgent p90 <= 150 ms, no click or key of
     one account lands in the other window, the bots' own mouse never trips the stop watch.
kk   knight + knight (two guard scenes).
stop knight + knight: B dies at 25 s (HUD HP 0) - A keeps killing; B leaves the arbiter (A alone again).
user knight + wizard: a person moves the mouse at 20 s - the watch stops both.
"""

import glob
import json
import math
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import traceback
import types
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_combat_e2e as E  # noqa: E402  (sets ROOT / chdir; FakeGame & co.)

import cv2  # noqa: E402

FAILS = []
VW, VH = 956, 717
WINS = ((0, 31), (964, 31))  # "Xếp 2 cửa sổ" on 1920x1080 (runtime.multi.arrange_layout defaults)
ACT_SEC = 0.03  # fake seconds a window activation costs
_REAL_SLEEP = time.sleep


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)
    return cond


# ------------------------------------------------------------------------------------------------ scheduler
class Sched:
    """One fake clock per thread; a thread that slept past the others waits until it is the earliest again."""

    def __init__(self):
        self.cv = threading.Condition()
        self.t, self.game = {}, {}
        self.t0 = E.REAL_TIME()

    def base(self):
        return min(self.t.values()) if self.t else self.t0

    def add(self, game):
        with self.cv:
            self.t[threading.get_ident()] = self.base()
            self.game[threading.get_ident()] = game

    def remove(self):
        with self.cv:
            self.t.pop(threading.get_ident(), None)
            self.game.pop(threading.get_ident(), None)
            self.cv.notify_all()

    def tick(self):  # never yields: a thread may hold a lock here
        me = threading.get_ident()
        if me not in self.t:
            return self.base()
        self.t[me] += 0.0002
        self.game[me].advance(0.0002)
        return self.t[me]

    def sleep(self, dt):
        me = threading.get_ident()
        if me not in self.t:
            _REAL_SLEEP(min(0.01, max(0.0, float(dt or 0.0))))
            return
        dt = max(0.0, float(dt or 0.0))
        self.t[me] += dt
        self.game[me].advance(dt)
        with self.cv:
            self.cv.notify_all()
            waited = E.REAL_TIME()
            while me in self.t and len(self.t) > 1 and self.t[me] > min(self.t.values()) + 1e-9:
                self.cv.wait(0.2)
                if E.REAL_TIME() - waited > 30:
                    print("SCHED: a thread waited 30 s real time - deadlock?", self.t)
                    for tid, frame in sys._current_frames().items():
                        print("--", tid, "".join(traceback.format_stack(frame)[-6:]))
                    waited = E.REAL_TIME()


class NoGame:
    def advance(self, dt):
        pass


# ------------------------------------------------------------------------------------------------ one screen
class Screen:
    """ONE mouse and ONE focused window for both games. Counts every click / button / key by the account (thread) that
    sent it and the window it landed in."""

    def __init__(self):
        self.mouse, self.focus, self.wins = (1500, 950), None, []
        self.owner = {}  # thread ident -> account index
        self.ops, self.leaks = Counter(), Counter()
        self.lock = threading.Lock()

    def win_at(self, x, y):
        for i, (wx, wy, _g) in enumerate(self.wins):
            if wx <= x < wx + VW and wy <= y < wy + VH:
                return i
        return None

    def note(self, i, what):
        me = self.owner.get(threading.get_ident())
        with self.lock:
            self.ops[(me, what)] += 1
            if me is not None and i is not None and i != me:
                self.leaks[(me, what, i)] += 1

    def cursor(self):
        i = self.win_at(*self.mouse)
        return self.wins[i][2].cursor() if i is not None else None


class ScreenBackend:
    name, trusted = "fake-screen", True

    def __init__(self, screen):
        self.screen = screen
        self.inner = {}

    def _game(self, i):
        g = self.screen.wins[i][2]
        if i not in self.inner:
            self.inner[i] = E.FakeBackend(g)
        return self.inner[i]

    def move(self, x, y):
        sc = self.screen
        sc.mouse = (int(x), int(y))
        i = sc.win_at(*sc.mouse)
        if i is not None:
            wx, wy, g = sc.wins[i]
            g.mouse = (round((x - wx) * E.W / VW), round((y - wy) * E.H / VH))

    def _button(self, what, fn):
        sc = self.screen
        i = sc.win_at(*sc.mouse)
        sc.note(i, what)
        if i is None:
            return
        if what != "up":
            sc.focus = i  # a click activates the window under it (Windows)
        getattr(self._game(i), fn[0])(*fn[1:])

    def click(self, button="left"):
        self._button("click", ("click", button))

    def mouse_down(self, button="left"):
        self._button("down", ("mouse_down", button))

    def mouse_up(self, button="left"):
        self._button("up", ("mouse_up", button))

    def press(self, key):
        sc = self.screen
        sc.note(sc.focus, "key")
        if sc.focus is not None:
            self._game(sc.focus).press(key)

    def key_up(self, key):
        pass


def _win_class():
    from lineage_auto.winapi.window import ClientRect, GameWindow

    class Win(GameWindow):
        def __init__(self, screen, i):
            self.screen, self.i, self.hwnd = screen, i, 100 + i
            self.title = f"Lineage Classic - Login [acc{i}@test.com]"
            self.activations = 0

        def client_rect(self):
            wx, wy, _g = self.screen.wins[self.i]
            return ClientRect(wx, wy, VW, VH, hwnd=self.hwnd)

        def is_alive(self):
            return True

        def is_foreground(self):
            return self.screen.focus == self.i

        def activate(self):
            self.screen.focus = self.i
            return True

        def bring_front(self, backend=None, wait=0.12):
            self.activations += 1
            time.sleep(ACT_SEC)
            self.screen.focus = self.i
            return True

        def __getattr__(self, name):
            return lambda *a, **k: None
    return Win


class WinGrabber:
    """The game's 1280x960 picture shrunk into its 956x717 window (INTER_AREA), cut like BitBlt would, scaled back up."""

    def __init__(self, game, x, y):
        self.game, self.x, self.y = game, x, y
        self.mode = self.upscale = self.on_event = self.last_mode = None
        self.ms = []

    def grab_bgr(self, rect):
        from lineage_auto.vision.capture import fit_virtual
        if E.GRAB_COST_SEC:
            time.sleep(E.GRAB_COST_SEC)
        small = cv2.resize(self.game.frame(), (VW, VH), interpolation=cv2.INTER_AREA)
        m = rect.to_monitor()
        x, y = m["left"] - self.x, m["top"] - self.y
        if (m["width"], m["height"]) == (VW, VH):
            self.game.grabs_full.append(self.game.t)
        return fit_virtual(small[y:y + m["height"], x:x + m["width"]], rect)

    def grab_bgra(self, rect):
        return cv2.cvtColor(self.grab_bgr(rect), cv2.COLOR_BGR2BGRA)

    def grab_gray(self, rect):
        return cv2.cvtColor(self.grab_bgr(rect), cv2.COLOR_BGR2GRAY)

    def close_thread(self):
        pass


class ThreadGame:
    """install_vision patches module functions with ONE game; this one is the calling thread's."""

    def __init__(self, games, default):
        object.__setattr__(self, "_g", games)
        object.__setattr__(self, "_d", default)

    def _cur(self):
        return self._g.get(threading.get_ident(), self._d)

    def __getattr__(self, name):
        return getattr(self._cur(), name)

    def __setattr__(self, name, value):
        setattr(self._cur(), name, value)


# ------------------------------------------------------------------------------------------------ one account
class Rig:
    """One account: its FakeGame, settings and session (built like test_combat_e2e.Run, without running)."""

    def __init__(self, i, cls, weapon, setup, leader_px=None, leader_dir=(-1, 0), move_range=3, seconds=60.0):
        from lineage_auto.config.models import AccountSettings
        from lineage_auto.vision.geometry import char_anchor
        from lineage_auto.vision.party_screen import BAR_DY
        self.i, self.cls, self.seconds = i, cls, seconds
        self.char = char_anchor(E.W, E.H)
        self.game = game = E.FakeGame(self.char, weapon=weapon, reach=320)
        if leader_px is not None:
            n = math.hypot(*leader_dir)
            game.leader = E.Run.leader_at(None, E._px_steps(leader_px), leader_dir[0] / n, leader_dir[1] / n)
        acc = AccountSettings(character_class=cls)
        acc.name = f"acc{i}_{cls}"
        acc.login_email = f"acc{i}@test.com"
        acc.weapon = weapon if cls != "wizard" else ""
        acc.hunt_map = "blessed_orc"
        acc.scan.move_range = move_range
        acc.scan.attack_range_px = 0
        acc.scan.home_mode = "leader" if leader_px is not None else acc.scan.home_mode
        acc.record.while_hunting = False  # light records: events + summary + meta
        acc.health.read_hud_numbers = True
        acc.cursor_hashes.update(attack=f"{E.HASH['attack_bow']},{E.HASH['attack_sword']}", corpse=E.HASH["corpse"],
                                 ground=E.HASH["ground"], npc=E.HASH["npc"], cast=E.HASH["cast"])
        acc.scan.iso_y_factor = 1.0
        acc.scan.melee_approach = "drag"
        acc.scan.leader_feet_dy = BAR_DY
        self.m = {}
        if setup:
            setup(acc, game, self)
        self.acc = acc
        self.logs, self.beats = [], []
        self.started, self.error, self.stop_t = False, None, None


def run_pair(rigs, name, watch=None, user_at=None, solo=False):
    """Run the rigs' sessions together (one arbiter, one screen) -> dict of results per rig. ``watch`` = run the stop
    watch (CursorWatch with the manager's rule); ``user_at`` = a person moves the mouse from that game second for 1 s."""
    from lineage_auto.control import controller
    from lineage_auto.control.arbiter import InputArbiter, thread_turn
    from lineage_auto.runtime import session as sess_mod
    from lineage_auto.runtime.recorder import Recorder
    from lineage_auto.winapi import hotkeys
    from lineage_auto.winapi.cursor import CursorProbe

    random.seed(11)
    sched, screen = Sched(), Screen()
    games = {}
    for k, r in enumerate(rigs):
        wx, wy = WINS[r.i]
        screen.wins.append((wx, wy, r.game))
        r.k = k
    for k, r in enumerate(rigs):
        screen.wins[k] = (WINS[r.i][0], WINS[r.i][1], r.game)
    default = next((r.game for r in rigs if r.game.party), rigs[0].game)
    proxy = ThreadGame(games, default)
    saved = E.install_vision(proxy)
    clock = types.SimpleNamespace(tick=sched.tick, sleep=sched.sleep)
    E.patch_time(clock)

    def current_hash():  # the real current_hash's turn, then the screen's cursor (no RLock across a fake sleep)
        with thread_turn("read"):
            if E.READ_COST_SEC:
                time.sleep(E.READ_COST_SEC)
            return screen.cursor()
    saved.append((CursorProbe, "current_hash", CursorProbe.__dict__["current_hash"]))
    CursorProbe.current_hash = staticmethod(current_hash)
    tmp = tempfile.mkdtemp(prefix="e2e2_")
    saved.append((sess_mod, "Recorder", sess_mod.Recorder))

    def recorder(account, mode, rect=None, **k):
        r = next(x for x in rigs if x.acc is account)
        r.rec_t0 = r.game.t
        return Recorder(account, mode, rect=rect, root=tmp, clock=time.time, **k)
    sess_mod.Recorder = recorder
    if E.FAKE_DET_FPS:
        sess_mod.DetectorThread = lambda ctx: E.FakeDetector(proxy, ctx)
    from lineage_auto.config.models import InputSettings
    ins = InputSettings()  # the app's defaults (SessionManager builds its arbiter from settings.input)
    ins.lease_ms = int(os.environ.get("TWO_LEASE_MS", ins.lease_ms))
    ins.turn_max_ms = int(os.environ.get("TWO_TURN_MS", ins.turn_max_ms))
    arbiter = InputArbiter(**ins.arbiter_args())
    backend = ScreenBackend(screen)
    Win = _win_class()
    try:
        for k, r in enumerate(rigs):
            s = r.s = sess_mod.AccountSession(r.acc, backend, WinGrabber(r.game, screen.wins[k][0], screen.wins[k][1]),
                                              arbiter)
            s.accounts = 1 if solo else len(rigs)
            s.ctx.window = Win(screen, k)
            s.ctx.sleep = (lambda s_: (lambda t: (sched.sleep(t), s_.ctx.running)[1]))(s)
            s.ctx.log = (lambda r_: (lambda m: r_.logs.append((round(r_.game.t, 2), m))))(r)
            s.ctx.hud = types.SimpleNamespace(available=True, read=(lambda g: (lambda f: {
                "hp": (g.hp, 100), "mp": (int(g.mp), g.mp_max)}))(r.game))
            E.fake_clocks(s, clock)
            tick = s._recording_tick

            def counted(r_=r, tick_=tick):
                r_.beats.append(r_.game.t)
                if r_.game.t >= r_.seconds:
                    r_.s.ctx.request_stop()
                return tick_()
            s._recording_tick = counted

        def body(r):
            sched.add(r.game)
            games[threading.get_ident()] = r.game
            screen.owner[threading.get_ident()] = r.k
            try:
                r.started = r.s.start()
                if r.started:
                    r.s.targeting.kill_watch = E.FakeKills(r.game)
                    r.s._run()
            except Exception:
                r.error = traceback.format_exc()
            finally:
                r.stop_t = r.game.t
                sched.remove()

        watched = {"fired": None, "at": None}

        def watcher():
            sched.add(NoGame())
            cw = hotkeys.CursorWatch()
            try:
                while any(r.s.running or not r.started for r in rigs) and sched.base() < sched.t0 + 600:
                    time.sleep(0.02)
                    now = time.monotonic()
                    gt = min(r.game.t for r in rigs)
                    if user_at is not None and user_at <= gt <= user_at + 1.0:  # a person's hand on the mouse
                        x, y = screen.mouse
                        screen.mouse = (x + 7 if x < 1800 else x - 7, y)
                    if watch and watched["fired"] is None:
                        # the manager's rules (SessionManager.last_bot_move / bot_moves) on these sessions
                        inps = [r.s.ctx.input for r in rigs if r.s.ctx.input.last_move_t is not None]
                        last_t = max((x.last_move_t for x in inps), default=None)
                        n = sum(1 for r in rigs if r.s.running)
                        why = cw.update(now, screen.mouse, last_t, moves=controller.moves() if n >= 2 else None)
                        if why:
                            watched["fired"], watched["at"] = why, gt
                            for r in rigs:
                                r.s.ctx.request_stop()
            finally:
                sched.remove()

        threads = [threading.Thread(target=body, args=(r,), name=f"acc{r.k}") for r in rigs]
        if watch or user_at is not None:
            threads.append(threading.Thread(target=watcher, name="watch"))
        t0 = E.REAL_TIME()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        wall = E.REAL_TIME() - t0
    finally:
        E.unpatch_time()
        E.restore(saved)
    out = {"wall_s": round(wall, 1), "leaks": dict(screen.leaks), "ops": dict(screen.ops), "watch": watched,
           "tmp": tmp, "arbiter_members": len(arbiter._members)}
    for r in rigs:
        d = sorted(glob.glob(os.path.join(tmp, f"*{r.acc.name}*_hunt")) if not solo
                   else glob.glob(os.path.join(tmp, "*_hunt")))
        r.events, r.summary, r.meta = [], {}, {}
        for p in d:
            ev = os.path.join(p, "events.jsonl")
            if os.path.exists(ev):
                r.events += [json.loads(x) for x in open(ev, encoding="utf-8") if x.strip()]
            for name_, attr in (("summary.json", "summary"), ("meta.json", "meta")):
                f = os.path.join(p, name_)
                if os.path.exists(f):
                    setattr(r, attr, json.load(open(f, encoding="utf-8")))
        r.dirs = d
        if r.error:
            print(r.error)
        check(r.started and not r.error, f"{name} {r.acc.name}: started, no error")
    return out


# ------------------------------------------------------------------------------------------------ scenes
def knight(i, monsters, seconds=60.0, hurt_every=0.0):
    """rc13.11.35 guard knight (pull on), real delays (E.real: 30 ms picture / 70 ms detection / 30 ms cursor)."""
    def setup(acc, game, rig):
        sc = acc.scan
        sc.melee_pull, sc.leader_stop_px, sc.pull_zone_px, sc.melee_approach = True, E.G_STOP, E.G_ZONE, "walk"
        sc.lure_max_sec, sc.pull_empty_stop, sc.pull_pause_sec, sc.lure_aggro_px = E.G_LURE_MAX, 2, 60.0, 80
        sc.lure_show_sec, sc.pull_clean_sec, sc.pull_min_hp = 0.8, 1.0, 50
        for dx, dy in monsters:
            E._feet(game, dx, dy, hp_sec=2.0, aggro_px=0)
        if hurt_every:
            nxt = [hurt_every]

            def tick(g):  # a hit now and then: HP 45 % (heal threshold 50, town 35) - the heal / potion is urgent
                if g.t >= nxt[0]:
                    nxt[0] += hurt_every
                    g.hp = 45
            game.tick_fn = tick
    return Rig(i, "prince", "sword", setup, leader_px=140, seconds=seconds)


def wizard(i, seconds=60.0):
    """sc_h3's support wizard: 3 members swinging 55-79 % (heal < 80 %), party buffs every 120 s."""
    def setup(acc, game, rig):
        E._support_party(game, 3, (60, 70, 79), dmg=3.0, floor=55.0)
        acc.support.spells = [E._spell("heal", "F5", "both", 0, hp=80), E._spell("pinwheel", "F9", "party", 120),
                              E._spell("winged_sword", "F10", "party", 120), E._spell("haste", "F7", "party", 120),
                              E._spell("ray_sword", "F8", "self", 120)]
        acc.support.members = []
        game.self_keys, game.heal_keys, game.mp_regen = {"F8"}, {"F5"}, 5.0
    return Rig(i, "wizard", "", setup, leader_px=80, move_range=0, seconds=seconds)


K1 = ((0, -230), (0, 225), (-200, 0), (150, -150), (-150, 150), (120, 180), (330, 0))
K2 = ((-60, -200), (40, 210), (-210, 40), (160, -120), (-120, 170), (200, 60), (-330, 0))


def heals(r):
    return sum(1 for _t, k, _row in r.game.casts if k == "F5")


def stats(r):
    sm = r.summary or {}
    iw = sm.get("input_wait") or {}
    return {"kills": len(r.game.kills), "fight_hz": sm.get("fight_hz"), "heals": heals(r),
            "wait": iw.get("all"), "urgent": iw.get("urgent"), "normal": iw.get("normal"),
            "activate": iw.get("activate_ms"), "outside": iw.get("outside"), "no_focus": iw.get("key_no_focus"),
            "long": iw.get("long_holds"), "wait_s": iw.get("wait_s"), "activate_s": iw.get("activate_s"),
            "restores": iw.get("restores"),
            "loop": {k: (v or {}).get("p50") for k, v in (sm.get("fight_loop_ms") or {}).items()},
            "fight_s": round(r.s.ctx.recorder.counts.get("fight_ms", 0) / 1000.0, 1) if r.s.ctx.recorder else None,
            "beats": r.s.ctx.recorder.counts.get("fight_beats") if r.s.ctx.recorder else None}


def real_costs():
    E.GRAB_COST_SEC, E.DETECT_COST_SEC, E.READ_COST_SEC = 0.03, 0.07, 0.03


def _pair_checks(name, rigs, out, solo):
    leaks = sum(out["leaks"].values())
    check(leaks == 0, f"{name}: no click / button / key of one account in the other window ({out['leaks']})")
    check(out["watch"]["fired"] is None, f"{name}: the bots' own mouse never tripped the stop watch "
                                         f"({out['watch']})")
    for r in rigs:
        st, so = stats(r), solo[r.i]
        w, u = st["wait"] or {}, st["urgent"] or {}
        print(f"   {r.acc.name}: together {st}\n   {'':{len(r.acc.name)}}  alone    {so}")
        if r.cls == "wizard":
            check(st["heals"] >= 0.7 * so["heals"], f"{name} {r.acc.name}: heals {st['heals']} >= 70 % of alone "
                                                    f"({so['heals']})")
        else:
            check(st["kills"] >= 1 and so["fight_hz"] and st["fight_hz"] and st["fight_hz"] >= 0.7 * so["fight_hz"],
                  f"{name} {r.acc.name}: kills {st['kills']}, fight_hz {st['fight_hz']} >= 70 % of alone "
                  f"({so['fight_hz']})")
        check(w and w["p90"] <= 300 and w["max"] <= 1000, f"{name} {r.acc.name}: turn wait p90 <= 300 ms, max <= 1 s "
                                                          f"({w})")
        if u:
            check(u["p90"] <= 150, f"{name} {r.acc.name}: urgent wait p90 <= 150 ms ({u})")
        check(r.meta.get("accounts") == 2 and r.acc.name in os.path.basename(r.dirs[-1]) if r.dirs else False,
              f"{name} {r.acc.name}: own record folder + meta accounts 2 ({[os.path.basename(d) for d in r.dirs]})")
        check(not st["outside"] and not st["no_focus"], f"{name} {r.acc.name}: nothing refused outside the client / "
                                                        f"without the focus ({st['outside']}, {st['no_focus']})")
    return any(stats(r)["urgent"] for r in rigs)


def _solo(make):
    rig = make()
    out = run_pair([rig], f"alone {rig.acc.name}", solo=True)
    shutil.rmtree(out["tmp"], ignore_errors=True)
    return stats(rig)


def sc_kw():
    """knight + support wizard."""
    real_costs()
    mk = (lambda: knight(0, K1, hurt_every=7.0), lambda: wizard(1))
    solo = {0: _solo(mk[0]), 1: _solo(mk[1])}
    rigs = [mk[0](), mk[1]()]
    out = run_pair(rigs, "kw", watch=True)
    urgent = _pair_checks("kw", rigs, out, solo)
    check(urgent, "kw: urgent turns were measured (heals / potions)")
    print(f"   kw wall {out['wall_s']} s, ops {out['ops']}")
    shutil.rmtree(out["tmp"], ignore_errors=True)
    return out


def sc_kk():
    """knight + knight."""
    real_costs()
    mk = (lambda: knight(0, K1, hurt_every=9.0), lambda: knight(1, K2, hurt_every=11.0))
    solo = {0: _solo(mk[0]), 1: _solo(mk[1])}
    rigs = [mk[0](), mk[1]()]
    out = run_pair(rigs, "kk", watch=True)
    _pair_checks("kk", rigs, out, solo)
    print(f"   kk wall {out['wall_s']} s, ops {out['ops']}")
    shutil.rmtree(out["tmp"], ignore_errors=True)
    return out


def sc_stop():
    """knight + knight: B dies at 25 s - A goes on."""
    real_costs()
    a, b = knight(0, K1 + ((90, -90), (-90, -90)), seconds=60.0), knight(1, K2, seconds=60.0)
    prev = b.game.tick_fn

    def die(g):
        if prev:
            prev(g)
        if g.t >= 25.0:
            g.hp = 0
    b.game.tick_fn = die
    out = run_pair([a, b], "stop", watch=True)
    check(out["watch"]["fired"] is None, f"stop: B's stop / death never tripped A's stop watch ({out['watch']})")
    kills_after = [t for t in a.game.kill_t if t > b.stop_t + 1.0]
    check(b.stop_t is not None and b.stop_t < 35, f"stop: B stopped at {b.stop_t and round(b.stop_t, 1)} s (dead)")
    check(a.stop_t >= 59 and kills_after, f"stop: A ran to the end ({round(a.stop_t, 1)} s) and killed after B stopped "
                                          f"({[round(t, 1) for t in kills_after]})")
    check(out["arbiter_members"] == 0, f"stop: both left the arbiter at the end ({out['arbiter_members']})")
    shutil.rmtree(out["tmp"], ignore_errors=True)
    return out


def sc_user():
    """a person moves the mouse at 20 s: both stop."""
    real_costs()
    rigs = [knight(0, K1, seconds=60.0), wizard(1, seconds=60.0)]
    out = run_pair(rigs, "user", watch=True, user_at=20.0)
    w = out["watch"]
    check(w["fired"] is not None and 20.0 <= w["at"] <= 21.5, f"user: the watch fired at {w['at']} ({w['fired']})")
    check(all(r.stop_t is not None and r.stop_t <= 23.0 for r in rigs),
          f"user: both stopped ({[r.stop_t and round(r.stop_t, 1) for r in rigs]})")
    shutil.rmtree(out["tmp"], ignore_errors=True)
    return out


SCENARIOS = {"kw": sc_kw, "kk": sc_kk, "stop": sc_stop, "user": sc_user}


def main():
    import faulthandler
    faulthandler.dump_traceback_later(int(os.environ.get("TWO_HANG_SEC", 1200)), exit=True)  # a hang = stacks + exit
    want = sys.argv[1:] or list(SCENARIOS)
    t0 = E.REAL_TIME()
    for name in want:
        print(f"-- {name}: {SCENARIOS[name].__doc__.strip()}")
        SCENARIOS[name]()
    print(f"two accounts: {len(FAILS)} failure(s) in {E.REAL_TIME() - t0:.0f} s")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
