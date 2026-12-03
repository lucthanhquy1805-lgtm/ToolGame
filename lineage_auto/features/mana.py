"""rc13.10: spells by MP - never press a spell the MP cannot pay for (m6TSP63T/20261204_002259: MP 8-16/142 the
whole hunt, the chat repeating "마법 사용: 불가(MP 부족)").

Every spell key (attack, buff, heal, cure, support) asks ``ok(ctx, page, key, typed)`` right before it is pressed:
- the cost = the cost learned for (page, key) (MP before - MP after, median of the last SAMPLES casts, saved in
  ``AccountSettings.spell_mp``), else the typed "MP cần" (``typed``), else unknown;
- MP now < cost + MARGIN -> not pressed, "waiting for mana" (event spell_wait_mp at most once a WAIT_LOG_SEC per key);
- a press whose MP did not drop within SETTLE_SEC = no mana (event spell_fail): with no known cost the key needs
  MP now + 1, and is pressed again only once the HUD MP reaches that - never again on a timer.
State: ctx.state["mana"] (this hunt), ctx.state["mana_wait"] (keys waiting, for the UI).
The chat line "마법 사용: 불가(MP 부족)" (data/chat/no_mp.png) fails the presses still waiting for settle() at once
(``chat_no_mp``, reason chat_no_mp).
"""
import statistics
import time

MARGIN = 2
WAIT_LOG_SEC = 30.0
SETTLE_SEC = 0.6
SAMPLES = 3


def _slot(page, key):
    return f"{page or ''}:{key}"


def _mp(ctx):
    """(cur, max) MP from the HUD numbers, or None."""
    read = getattr(ctx, "read_hud", None)
    if read is None:
        return None
    try:
        return read(ctx.rect()).get("mp")
    except Exception:
        return None


def _state(ctx):
    return ctx.state.setdefault("mana", {"need": {}, "pending": [], "said": {}, "samples": {}})


def _event(ctx, kind, **data):
    rec = getattr(ctx, "recorder", None)
    if rec is not None:
        rec.event(kind, **data)
        rec.count(kind)


def cost(ctx, page, key, typed=0):
    learned = (getattr(ctx.account, "spell_mp", None) or {}).get(_slot(page, key))
    return int(learned or typed or 0)


def settle(ctx, now=None):
    """Read back the presses older than SETTLE_SEC: MP dropped = a cost sample, else no mana."""
    st = _state(ctx)
    if not st["pending"]:
        return
    now = time.time() if now is None else now
    due = [p for p in st["pending"] if now - p[2] >= SETTLE_SEC]
    if not due:
        return
    st["pending"] = [p for p in st["pending"] if now - p[2] < SETTLE_SEC]
    mp = _mp(ctx)
    if mp is None:
        return
    for slot, before, _t in due:
        drop = before - mp[0]
        if drop > 0:
            samples = st["samples"].setdefault(slot, [])
            samples[:] = (samples + [drop])[-SAMPLES:]
            spell_mp = getattr(ctx.account, "spell_mp", None)
            if spell_mp is not None and len(samples) >= 2:
                spell_mp[slot] = int(statistics.median(samples))
            st["need"].pop(slot, None)
        else:
            _fail(ctx, st, slot, mp[0], "mp_not_dropped")


def _fail(ctx, st, slot, mp, reason):
    page, key = slot.split(":", 1)
    known = cost(ctx, page, key)
    st["need"][slot] = known + MARGIN if known else mp + 1
    _event(ctx, "spell_fail", key=slot, reason=reason, mp=mp, need=st["need"][slot])


def chat_no_mp(ctx, now=None):
    """The chat said "MP 부족": every press not settled yet failed (none = the event without a key)."""
    st = _state(ctx)
    mp = _mp(ctx)
    pending, st["pending"] = st["pending"], []
    if mp is None:
        return
    for slot, _before, _t in pending:
        _fail(ctx, st, slot, mp[0], "chat_no_mp")
    if not pending:
        _event(ctx, "spell_fail", key=None, reason="chat_no_mp", mp=mp[0], need=None)


def ok(ctx, page, key, typed=0, now=None):
    """True = press it now (the press is booked for settle()); False = waiting for mana."""
    now = time.time() if now is None else now
    settle(ctx, now)
    st = _state(ctx)
    slot = _slot(page, key)
    mp = _mp(ctx)
    if mp is None:
        return True  # no HUD numbers: nothing to judge by
    need = cost(ctx, page, key, typed)
    need = max(need + MARGIN if need else 0, st["need"].get(slot, 0))
    waiting = ctx.state.setdefault("mana_wait", [])
    if need and mp[0] < need:
        if slot not in waiting:
            waiting.append(slot)
        if now - st["said"].get(slot, -1e9) >= WAIT_LOG_SEC:
            st["said"][slot] = now
            _event(ctx, "spell_wait_mp", key=slot, mp=mp[0], need=need)
        return False
    if slot in waiting:
        waiting.remove(slot)
    st["pending"].append((slot, mp[0], now))
    return True
