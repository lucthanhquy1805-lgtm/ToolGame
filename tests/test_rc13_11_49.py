"""rc13.11.49 (bước 2: two accounts on one PC) - unit checks.

    python tests/test_rc13_11_49.py

1 arbiter: one account alone reads no clock and never waits; per op turns, the lease, turn_max, an urgent op first, a
  held button never hands over, waits measured per priority.
2 controller: with another account nothing goes out outside our client, no key without the focus, no spare button up;
  alone everything as before.
3 per account state: CursorProbe last_* per thread, yolox figures per thread, capture mode / upscale per grabber.
4 the stop watch: the bots' own moves never stop it, a person's move off the bots' last point does (2 accounts).
5 config (bosung): a .48 config opens / saves both ways unchanged; two accounts keep different settings (zone 240 / 300,
  knight / wizard) through save -> reopen; a new account copies account 1; pairing by the login e-mail when the hwnd /
  pid changed; one window = one account.
6 "Xếp 2 cửa sổ": the clients where the settings say, the tool window under them, never over a game client.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

FAILS = []
OLD_REV = "646db1e"  # rc13.11.48


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class Ctl:
    """A controller stand-in for the arbiter (what InputController gives it)."""

    def __init__(self, name):
        self.owner_name, self.turns, self.waits, self.longs, self.held = name, [], [], [], False

    def holding_any(self):
        return self.held

    def on_turn(self, kind, other):
        self.turns.append((kind, other))

    def note_wait(self, prio, ms):
        self.waits.append((prio, ms))

    def note_long(self, kind, ms):
        self.longs.append((kind, ms))


# ------------------------------------------------------------------------------------------------ 1 arbiter
def test_solo_no_clock():
    """1: alone = no clock read, no wait, no on_turn (the single-account e2e numbers depend on it)."""
    from lineage_auto.control import arbiter as A
    arb, c = A.InputArbiter(), Ctl("a")
    arb.register(c)
    real, calls = time.monotonic, []
    A.time.monotonic = lambda: calls.append(1) or real()
    try:
        for _ in range(50):
            with arb.turn(c, "move"):
                with arb.turn(c, "read"):
                    pass
    finally:
        A.time.monotonic = real
    check(not calls and not c.waits and not c.turns, f"1: alone: {len(calls)} clock reads, {len(c.waits)} waits, "
                                                     f"{len(c.turns)} on_turn")


def _hold_in_thread(arb, ctl, sec, started, prio_urgent=False):
    def run():
        if prio_urgent:
            with arb.urgent(), arb.turn(ctl, "move"):
                started.set()
                time.sleep(sec)
        else:
            with arb.turn(ctl, "move"):
                started.set()
                time.sleep(sec)
    t = threading.Thread(target=run)
    t.start()
    return t


def test_turns():
    """1: B waits while A is inside an op; within A's lease A keeps it; past the lease / turn_max B gets it."""
    from lineage_auto.control.arbiter import InputArbiter
    arb = InputArbiter(lease_sec=0.05, turn_max_sec=0.2)
    a, b = Ctl("a"), Ctl("b")
    arb.register(a)
    arb.register(b)
    started = threading.Event()
    t = _hold_in_thread(arb, a, 0.15, started)
    started.wait()
    t0 = time.monotonic()
    with arb.turn(b, "move"):
        waited = time.monotonic() - t0
    t.join()
    check(0.1 <= waited <= 0.4, f"1: B waited for A's op ({waited * 1000:.0f} ms)")
    check(b.turns and b.turns[-1] == ("move", True), f"1: B's turn came from another account ({b.turns})")
    # lease: B releases, A asks at once -> A waits for B's lease (B may go on); B asks again inside its lease = kept
    with arb.turn(b, "move"):
        pass
    with arb.turn(b, "read"):
        pass
    check(b.waits[-1] == (1, 0.0), f"1: inside its lease B keeps the mouse without waiting ({b.waits[-1]})")


def test_urgent_first():
    """1: two waiters - the urgent one goes first although the normal one queued earlier."""
    from lineage_auto.control.arbiter import InputArbiter
    arb = InputArbiter(lease_sec=0.0, turn_max_sec=0.2)
    a, b, c = Ctl("a"), Ctl("b"), Ctl("c")
    for x in (a, b, c):
        arb.register(x)
    order, started = [], threading.Event()
    hold = _hold_in_thread(arb, a, 0.2, started)
    started.wait()

    def ask(ctl, urgent):
        if urgent:
            with arb.urgent(), arb.turn(ctl, "key"):
                order.append(ctl.owner_name)
        else:
            with arb.turn(ctl, "key"):
                order.append(ctl.owner_name)
    tb = threading.Thread(target=ask, args=(b, False))
    tb.start()
    time.sleep(0.05)
    tc = threading.Thread(target=ask, args=(c, True))
    tc.start()
    for t in (hold, tb, tc):
        t.join()
    check(order == ["c", "b"], f"1: the urgent op first ({order})")
    check(c.waits and c.waits[-1][0] == 0 and b.waits[-1][0] == 1, f"1: waits by priority (c {c.waits}, b {b.waits})")


def test_held_button():
    """1: a held button (a drag) never hands over, even past the lease and turn_max."""
    from lineage_auto.control.arbiter import InputArbiter
    arb = InputArbiter(lease_sec=0.01, turn_max_sec=0.02)
    a, b = Ctl("a"), Ctl("b")
    arb.register(a)
    arb.register(b)
    with arb.turn(a, "button"):
        a.held = True
    got = []

    def take():
        with arb.turn(b, "move"):
            got.append(time.monotonic())
    t = threading.Thread(target=take)
    t0 = time.monotonic()
    t.start()
    time.sleep(0.15)
    check(not got, "1: B does not get the mouse while A holds the button")
    up_t = time.monotonic()
    a.held = False
    with arb.turn(a, "up"):
        pass
    t.join(1.0)
    check(got and got[0] >= up_t, f"1: B gets it after A's button up ({got and round(got[0] - t0, 3)})")


def test_held_vs_urgent():
    """1: A holds the button (a drag) and asks again while an URGENT B waits: A keeps it (kk e2e hung here)."""
    from lineage_auto.control.arbiter import InputArbiter
    arb = InputArbiter(lease_sec=0.01, turn_max_sec=0.02)
    a, b = Ctl("a"), Ctl("b")
    arb.register(a)
    arb.register(b)
    with arb.turn(a, "button"):
        a.held = True
    got = []

    def take():
        with arb.urgent(), arb.turn(b, "key"):
            got.append(time.monotonic())
    t = threading.Thread(target=take)
    t.start()
    time.sleep(0.05)
    done = threading.Event()

    def drag_on():
        with arb.turn(a, "move"):
            done.set()
    ta = threading.Thread(target=drag_on, daemon=True)
    ta.start()
    check(done.wait(1.0) and not got, "1: the dragging account keeps its turn while an urgent one waits")
    a.held = False
    with arb.turn(a, "up"):
        pass
    t.join(1.0)
    check(bool(got), "1: the urgent one goes after the button up")


def test_long_hold():
    """1: one op longer than hold_warn_sec = note_long (event input_hold_long)."""
    from lineage_auto.control.arbiter import InputArbiter
    arb = InputArbiter(hold_warn_sec=0.05)
    a, b = Ctl("a"), Ctl("b")
    arb.register(a)
    arb.register(b)
    with arb.turn(b, "move"):
        pass
    with arb.turn(a, "drag"):
        time.sleep(0.08)
    check(a.longs and a.longs[-1][0] == "drag" and a.longs[-1][1] >= 50, f"1: long op noted ({a.longs})")


# ------------------------------------------------------------------------------------------------ 2 controller
class Backend:
    name, trusted = "fake", True

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name,) + a)


class Win:
    def __init__(self, front=True):
        self.front, self.brought = front, 0

    def is_foreground(self):
        return self.front

    def bring_front(self, backend=None):
        self.brought += 1
        return False  # Windows refused: the key must not go out


def test_controller_guards():
    """2: two accounts - outside the client = not sent, no key without the focus, no spare up; alone = as before."""
    from lineage_auto.control.arbiter import InputArbiter
    from lineage_auto.control.controller import InputController
    from lineage_auto.winapi.window import ClientRect
    arb = InputArbiter()
    be = Backend()
    me, other = InputController(be, arbiter=arb), InputController(Backend(), arbiter=arb)
    events = []
    me.on_event = lambda name, **d: events.append(name)
    me.bounds = lambda: ClientRect(0, 31, 956, 717)
    me.window = Win(front=False)
    arb.register(me)
    # alone: a point outside the client still goes out (rc13.11.48 behaviour), the spare up too
    me.move(1500, 500)
    me.release_left()
    check(("move", 1500, 500) in be.calls and ("mouse_up", "left") in be.calls, "2: alone: as before")
    arb.register(other)
    be.calls.clear()
    me.move(1500, 500)
    me.click_at(1200, 400)
    me.press("F5")
    me.release_left()
    me.release_all()
    sent = [c[0] for c in be.calls]
    check("move" not in sent and "click" not in sent, f"2: outside the client nothing went out ({be.calls})")
    check("press" not in sent and me.no_focus == 1, f"2: no key without the focus ({me.no_focus}, {events})")
    check("mouse_up" not in sent, "2: no spare button up with another account")
    check(me.outside == 2 and events.count("input_outside") == 2 and "window_activate_fail" in events,
          f"2: events ({events})")
    me.window.front = True
    me.move(400, 300)
    check(("move", 400, 300) in be.calls and me.pos == (400, 300), "2: inside the client: sent, position kept")


# ------------------------------------------------------------------------------------------------ 3 per account state
def test_per_thread_state():
    """3: CursorProbe last_* and yolox figures belong to their thread; capture settings to their grabber."""
    import numpy as np
    from lineage_auto.vision import capture, yolox_mobs
    from lineage_auto.winapi.cursor import CursorProbe
    from lineage_auto.winapi.window import ClientRect
    CursorProbe.last_print = "main"
    seen = []

    def other():
        seen.append(CursorProbe.last_print)
        CursorProbe.last_print = "thread"
        yolox_mobs._LAST.fd = (["fig-thread"], [])
        seen.append(yolox_mobs.last_figures()[0])
    yolox_mobs._LAST.fd = (["fig-main"], [])
    t = threading.Thread(target=other)
    t.start()
    t.join()
    check(seen == [None, ["fig-thread"]] and CursorProbe.last_print == "main"
          and yolox_mobs.last_figures()[0] == ["fig-main"], f"3: per thread ({seen}, {CursorProbe.last_print})")
    g1, g2 = capture.ScreenGrabber(), capture.ScreenGrabber()
    g1.upscale, g2.upscale = "cubic", "linear"
    rect = ClientRect(0, 0, 1280, 960, 956, 717)
    img = (np.random.default_rng(1).random((717, 956, 4)) * 255).astype(np.uint8)
    a, b = capture.fit_virtual(img, rect, g1.upscale), capture.fit_virtual(img, rect, g2.upscale)
    check(a.shape[:2] == (960, 1280) and not np.array_equal(a, b), "3: upscale per grabber (cubic vs linear)")
    w1, w2 = capture.WindowGrabber.__new__(capture.WindowGrabber), capture.WindowGrabber.__new__(capture.WindowGrabber)
    capture.ScreenGrabber.__init__(w1)
    capture.ScreenGrabber.__init__(w2)
    w1.fallback = w2.fallback = {}
    w1.mode, w2.mode = "mss", "bitblt"
    check(not w1._use_bitblt(ClientRect(0, 0, 10, 10, hwnd=5)) and w2._use_bitblt(ClientRect(0, 0, 10, 10, hwnd=5)),
          "3: capture mode per grabber")
    check(capture.capture_ms([("mss", 3.0), ("mss", 5.0)])["mss"]["n"] == 2, "3: capture_ms of one grabber's grabs")


def test_detector_child_shared():
    """3: a second account starting keeps the living DirectML child (closing it cut the first account's detector)."""
    from lineage_auto.runtime import detect_proc
    from lineage_auto.vision import yolox_mobs
    closed = []
    old = types.SimpleNamespace(_closed=False, close=lambda: closed.append(1))
    saved = yolox_mobs.REMOTE
    try:
        yolox_mobs.REMOTE = old
        got = detect_proc.install("auto", 1, shared=True)
        check(got is old and not closed and yolox_mobs.REMOTE is old, "3: shared: the living child kept")
        detect_proc.install("cpu", 1, shared=False)
        check(closed == [1] and yolox_mobs.REMOTE is None, "3: alone: the old child closed as before")
    finally:
        yolox_mobs.REMOTE = saved


# ------------------------------------------------------------------------------------------------ 4 stop watch
def test_watch():
    """4: the bots' moves never stop (2 accounts); cursor travel between two bot moves >= CURSOR_DRIFT in 1 s = a person."""
    from lineage_auto.control import controller as C
    from lineage_auto.winapi.hotkeys import CursorWatch
    cw, t, why = CursorWatch(), 100.0, None
    # two bots taking turns every 0.03 s across both windows; the watch reads every 0.01 s, sometimes mid-move
    for i in range(300):
        if i % 3 == 0:
            with C._MOVE:
                mid = C.moves()
                why = why or cw.update(t, (1500, 300) if i % 2 else (100, 300), t, moves=mid)  # read inside a move
        pos = (100, 300) if (i // 3) % 2 else (1500, 300)
        why = why or cw.update(t + 0.005, pos, t, moves=C.moves())
        t += 0.01
    check(why is None, f"4: bots alternating (reads mid-move too) never trip the watch ({why})")
    # a person: 7 px per read while the bots keep moving every 3rd read
    x = 600
    for i in range(100):
        if i % 3 == 0:
            with C._MOVE:
                pass
            x = 600  # the bot put the mouse back
        x += 7
        why = cw.update(t, (x, 400), t, moves=C.moves())
        t += 0.01
        if why:
            break
    check(why is not None and i < 60, f"4: a person's hand between the bots' moves stops within 0.6 s ({i}, {why})")
    from lineage_auto.runtime.manager import SessionManager
    m = SessionManager.__new__(SessionManager)
    run = lambda: types.SimpleNamespace(running=True, state="running")  # noqa: E731
    m._sessions = {"a": run()}
    check(m.bot_moves() is None, "4: one account: no travel rule (the rc13.11.10 anchor alone)")
    m._sessions["b"] = run()
    check(m.bot_moves() == C.moves(), "4: two accounts: the move order of every controller")


# ------------------------------------------------------------------------------------------------ 5 config
OLD_SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from lineage_auto.config.models import AppSettings
with open(sys.argv[2], encoding="utf-8") as fh:
    s = AppSettings.from_dict(json.load(fh))
with open(sys.argv[3], "w", encoding="utf-8") as fh:
    json.dump(s.to_dict(), fh)
"""


def _old_tree(rev, tmp):
    out = os.path.join(tmp, rev)
    os.makedirs(out, exist_ok=True)
    try:
        tar = subprocess.run(["git", "-C", ROOT, "archive", rev, "lineage_auto"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(out, filter="data")
    return out


def _old_save(tree, src, dst, tmp):
    r = subprocess.run([sys.executable, "-c", OLD_SCRIPT, tree, src, dst], capture_output=True, text=True, cwd=tmp)
    return r.returncode == 0, r.stderr[-400:]


NEW_KEYS = ("input", "arrange", "multi")


def test_config_both_ways():
    """5: a .48 config opens in .49 with every value; .49 saves it; .48 opens that with every value again."""
    from lineage_auto.config.models import AppSettings
    tmp = tempfile.mkdtemp(prefix="la49_cfg_")
    try:
        tree = _old_tree(OLD_REV, tmp)
        if tree is None:
            print(f"-- {OLD_REV}: no git / commit here, skipped")
            return
        seed = os.path.join(tmp, "seed.json")
        acc = {"name": "Hiệp sĩ", "character_class": "knight", "weapon": "sword", "window_title": "Lineage (956x717) [lc.exe:1]",
               "scan": {"pull_zone_px": 240, "leader_stop_px": 150, "virtual_frame": "on"}}
        with open(seed, "w", encoding="utf-8") as fh:
            json.dump({"lang": "vi", "accounts": [acc]}, fh, ensure_ascii=False)
        old1 = os.path.join(tmp, "old1.json")
        ok, err = _old_save(tree, seed, old1, tmp)  # what .48 writes
        check(ok, f"5: .48 saves the seed ({err})")
        if not ok:
            return
        with open(old1, encoding="utf-8") as fh:
            old = json.load(fh)
        new = AppSettings.from_dict(old).to_dict()
        kept = {k: v for k, v in new.items() if k not in NEW_KEYS}
        kept["accounts"] = [{k: v for k, v in a.items() if k != "login_email"} for a in kept["accounts"]]
        check(kept == old, "5: a .48 config opens in .49 with every value (new keys only added)")
        check(new["multi"] is False and new["accounts"][0]["login_email"] == "", "5: one account, as before")
        new_path, old2 = os.path.join(tmp, "new.json"), os.path.join(tmp, "old2.json")
        with open(new_path, "w", encoding="utf-8") as fh:
            json.dump(new, fh, ensure_ascii=False)
        ok, err = _old_save(tree, new_path, old2, tmp)
        with open(old2, encoding="utf-8") as fh:
            back = json.load(fh) if ok else None
        check(ok and back == old, f"5: the file .49 saved opens in .48 unchanged ({err})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_two_accounts_kept():
    """5: two accounts with different settings survive save -> reopen; add_account copies account 1."""
    from lineage_auto.config.models import AppSettings
    from lineage_auto.config.store import ConfigStore
    s = AppSettings.from_dict({"accounts": [{"name": "K", "character_class": "knight", "weapon": "sword"}]})
    s.accounts[0].scan.pull_zone_px, s.accounts[0].login_email = 240, "jimbae55502@gmail.com"
    s.accounts[0].health.threshold_pct = 61
    b = s.add_account()
    check(b.id != s.accounts[0].id and b.scan.pull_zone_px == 240 and b.health.threshold_pct == 61
          and b.login_email == "" and b.window_title == "", "5: a new account = a copy of account 1 (own id, no window)")
    b.character_class, b.scan.pull_zone_px, b.login_email, b.name = "wizard", 300, "mage@x.com", "W"
    s.multi = True
    s.arrange.client_w, s.input.lease_ms = 900, 80
    tmp = tempfile.mkdtemp(prefix="la49_two_")
    try:
        path = os.path.join(tmp, "cfg.json")
        store = ConfigStore.__new__(ConfigStore)
        ConfigStore.__init__(store, path) if "path" in ConfigStore.__init__.__code__.co_varnames else None
        if getattr(store, "path", None) != path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(s.to_dict(), fh)
            with open(path, encoding="utf-8") as fh:
                again = AppSettings.from_dict(json.load(fh))
        else:
            store.save(s)
            again = store.load()
        a1, a2 = again.accounts
        check((a1.character_class, a1.scan.pull_zone_px, a1.login_email) == ("knight", 240, "jimbae55502@gmail.com")
              and (a2.character_class, a2.scan.pull_zone_px, a2.login_email) == ("wizard", 300, "mage@x.com"),
              "5: two accounts keep their own class / zone / e-mail through save -> reopen")
        check(again.multi and again.arrange.client_w == 900 and again.input.lease_ms == 80,
              "5: app-wide multi / arrange / input settings kept")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_pairing():
    """5: Start pairs by the login e-mail - a new hwnd / pid still finds it; missing / doubled / no e-mail reported."""
    from lineage_auto.runtime.multi import pair_windows, title_email
    acc = lambda i, mail: types.SimpleNamespace(id=f"a{i}", login_email=mail)  # noqa: E731
    check(title_email("Lineage Classic - Login [JimBae55502@gmail.com] (956x717) [lc.exe:4412]")
          == "jimbae55502@gmail.com", "5: the e-mail read from the title")
    before = {"Login [a@x.com] (956x717) [lc.exe:100]": 1001, "Login [b@y.com] (956x717) [lc.exe:200]": 1002}
    after = {"Login [b@y.com] (956x717) [lc.exe:777]": 5002, "Login [a@x.com] (956x717) [lc.exe:888]": 5001}
    accs = [acc(1, "a@x.com"), acc(2, "b@y.com")]
    p1, _ = pair_windows(accs, before)
    p2, probs = pair_windows(accs, after)
    check(p1["a1"][1] == 1001 and p2["a1"][1] == 5001 and p2["a2"][1] == 5002 and not probs,
          "5: the game reopened (new hwnd / pid): each account finds its own window by e-mail")
    _, probs = pair_windows([acc(1, "c@z.com"), acc(2, ""), acc(3, "a@x.com")],
                            dict(after, **{"Login [a@x.com] (956x717) [lc.exe:999]": 6001}))
    check([w for _a, w in probs] == ["not_found", "no_email", "two_windows"], f"5: problems named ({probs})")


def test_window_owner_and_strings():
    """5: one window = one account (window_owner); the new strings exist in ko / en / vi."""
    from lineage_auto.ui.i18n import I18N
    from lineage_auto.ui.main_window import MainWindow
    t1 = types.SimpleNamespace(account=types.SimpleNamespace(id="a", window_title="L [lc.exe:1]", name="A"))
    t2 = types.SimpleNamespace(account=types.SimpleNamespace(id="b", window_title="", name="B"))
    app = types.SimpleNamespace(tabs=[t1, t2])
    check(MainWindow.window_owner(app, "L [lc.exe:1]", exclude="b") is t1
          and MainWindow.window_owner(app, "L [lc.exe:1]", exclude="a") is None, "5: window_owner blocks a second tab")
    keys = ("multi_mode", "arrange_btn", "arrange_tip", "warn_window_taken", "warn_pair_not_found", "start_all",
            "arrange_w_tip", "warn_pair_two_windows", "warn_pair_no_email", "warn_pair_taken")
    check(all(k in I18N[lang] for k in keys for lang in ("ko", "en", "vi")), "5: VI / EN / KR strings")


# ------------------------------------------------------------------------------------------------ 6 arrange
def test_arrange():
    """6: 1920x1080 (taskbar 48): clients (0, 31) / (964, 31) 956x717, the tool in the strip under them, no overlap."""
    from lineage_auto.config.models import ArrangeSettings
    from lineage_auto.runtime.multi import BORDER, TITLE_H, arrange_layout, overlaps
    from lineage_auto.ui.main_window import MainWindow
    work = (0, 0, 1920, 1032)
    a = ArrangeSettings()
    clients, tool = arrange_layout(a.client_w, a.client_h, a.left, a.top, a.gap, work)
    check(clients == [(0, 31, 956, 717), (964, 31, 956, 717)], f"6: clients {clients}")
    outer = [(x - BORDER, y - TITLE_H, w + 2 * BORDER, h + TITLE_H + BORDER) for x, y, w, h in clients]
    check(tool is not None and not any(overlaps(tool, c) for c in clients) and tool[1] >= clients[0][1] + 717
          and tool[1] + tool[3] <= work[3], f"6: the tool {tool} under both clients, inside the work area")
    check(not overlaps(outer[0], clients[1]) and not overlaps(outer[1], clients[0]),
          "6: neither window's frame / invisible border reaches the other client")
    _, none = arrange_layout(956, 717, 0, -1, 8, (0, 0, 1920, 900))
    check(none is None, "6: no room under the games (900 px work area) = the tool is minimized")
    # the button on fake windows / a fake Tk root
    placed, geo = [], []

    def tab(name):
        win = types.SimpleNamespace(attached=True, place_client=lambda *r: placed.append((name,) + r))
        ctx = types.SimpleNamespace(log=lambda m: None)
        return types.SimpleNamespace(session=types.SimpleNamespace(window=win, ctx=ctx), account=types.SimpleNamespace(name=name),
                                     window=types.SimpleNamespace(_update_info=lambda: None))
    root = types.SimpleNamespace(geometry=lambda g: geo.append(g), iconify=lambda: geo.append("iconify"),
                                 winfo_rooty=lambda: 31, winfo_y=lambda: 0)
    app = types.SimpleNamespace(settings=types.SimpleNamespace(arrange=a), tabs=[tab("A"), tab("B")], root=root,
                                _store_arrange=lambda: None, request_save=lambda: None, work_area=lambda: work)
    clients2, tool2, errors = MainWindow.arrange_windows(app, work=work)
    check(placed == [("A", 0, 31, 956, 717), ("B", 964, 31, 956, 717)] and not errors, f"6: placed {placed}")
    check(geo and geo[0] == f"{tool[2]}x{tool[3] - 31}+{tool[0]}+{tool[1]}", f"6: the tool window {geo}")


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    for t in tests:
        print(f"-- {t.__name__}: {t.__doc__.strip().splitlines()[0]}")
        t()
    print(f"rc13.11.49: {len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
