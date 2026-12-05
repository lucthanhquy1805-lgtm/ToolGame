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
rc13.11.1 (wizard m7AJBUJV/20261205_035730: winged_helm learned 318 of MP max ~318 = never pressed, and it blocked
every heal / buff behind it): the typed "MP cần" beats the learned cost; a drop over DROP_MAX_SHARE of max MP (or
over max - 5) is no sample; a saved cost >= max MP is dropped (event spell_mp_reset). ``can_pay`` = the same test as
``ok`` without booking a press, so a caller can skip a spell the MP does not pay for and take the next one.
A failed press is kept in state["mana"]["failed"] (slot -> time) for ``failed()`` (support: retry the booked buff).
rc13.11.3 (m7AJBUJV/20261205_221638: a haste buff pressed 26 times at MP 319/319, every one mp_not_dropped, then
"wait_mp" at a full bar): no MP drop while the MP paid for it (MP >= cost + MARGIN, or a full bar with no known cost) is
``no_effect`` (a speed buff while a speed potion runs...), not mana - no need, no wait; ``reason(ctx, slot)`` says
which. A full bar never waits for mana.
rc13.11.4 (m7AJBUJV/20261205_233032: winged_sword at 279/319, haste at 280/319 read as "no mana", need 280 blocked the
row): with no known cost, MP >= NO_EFFECT_MP_SHARE of the bar is enough for no_effect too; only the chat "MP 부족" or
a lower MP with no known cost is mana. ``forget(ctx, slot)``: a press the caller cancelled is never settled.
"""
import statistics
import time

MARGIN = 2
WAIT_LOG_SEC = 30.0
SETTLE_SEC = 0.6
SAMPLES = 3
DROP_MAX_SHARE = 0.6
NO_EFFECT_MP_SHARE = 0.5  # rc13.11.4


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
    return ctx.state.setdefault("mana", {"need": {}, "pending": [], "said": {}, "samples": {}, "failed": {},
                                         "why": {}, "typed": {}})


def _event(ctx, kind, **data):
    rec = getattr(ctx, "recorder", None)
    if rec is not None:
        rec.event(kind, **data)
        rec.count(kind)


def cost(ctx, page, key, typed=0):
    if typed:
        return int(typed)  # rc13.11.1: the user's number wins - a wrong learned cost could not be fixed from the UI
    return int((getattr(ctx.account, "spell_mp", None) or {}).get(_slot(page, key)) or 0)


def _sane(ctx, slot, mp_max):
    """rc13.11.1: a saved cost the full MP bar cannot pay was learned wrong - forget it."""
    spell_mp = getattr(ctx.account, "spell_mp", None)
    if spell_mp and mp_max and spell_mp.get(slot, 0) >= mp_max:
        _event(ctx, "spell_mp_reset", key=slot, cost=spell_mp.pop(slot), mp_max=mp_max)


def _need(ctx, st, page, key, typed, mp):
    slot = _slot(page, key)
    _sane(ctx, slot, mp[1])
    need = cost(ctx, page, key, typed)
    return max(need + MARGIN if need else 0, st["need"].get(slot, 0))


def reason(ctx, slot):
    """rc13.11.3: why the last press of ``slot`` failed: "no_effect" / "mp_not_dropped" / "chat_no_mp" / None."""
    return _state(ctx).setdefault("why", {}).get(slot)


def forget(ctx, slot):
    """rc13.11.4: drop the unsettled presses of ``slot`` (the caller cancelled it: needs_target)."""
    st = _state(ctx)
    st["pending"] = [p for p in st["pending"] if p[0] != slot]


def failed(ctx, slots):
    """rc13.11.1: {slot: time} of the presses of ``slots`` that failed since the last call (those are cleared;
    rc13.11.2: the others stay for their own feature - support and the old Buff tab press different slots)."""
    st = _state(ctx)
    return {s: st["failed"].pop(s) for s in list(st["failed"]) if s in slots}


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
        if drop > 0 and mp[1] and (drop > DROP_MAX_SHARE * mp[1] or drop > mp[1] - 5):
            _event(ctx, "spell_mp_bad_sample", key=slot, drop=drop, mp_max=mp[1])  # rc13.11.1: a HUD misread
            continue
        if drop > 0:
            samples = st["samples"].setdefault(slot, [])
            samples[:] = (samples + [drop])[-SAMPLES:]
            spell_mp = getattr(ctx.account, "spell_mp", None)
            if spell_mp is not None and len(samples) >= 2:
                spell_mp[slot] = int(statistics.median(samples))
            st["need"].pop(slot, None)
        else:
            page, key = slot.split(":", 1)
            c = cost(ctx, page, key, st.setdefault("typed", {}).get(slot, 0))
            if (c and before >= c + MARGIN) or (not c and mp[1] and before >= NO_EFFECT_MP_SHARE * mp[1]):
                _no_effect(ctx, st, slot, before, now)
            else:
                _fail(ctx, st, slot, mp, "mp_not_dropped", now)


def _no_effect(ctx, st, slot, mp, now=None):
    st["failed"][slot] = time.time() if now is None else now
    st.setdefault("why", {})[slot] = "no_effect"
    _event(ctx, "spell_fail", key=slot, reason="no_effect", mp=mp, need=None)


def _fail(ctx, st, slot, mp, reason, now=None):
    page, key = slot.split(":", 1)
    known = cost(ctx, page, key)
    # rc13.11.1: never more than the full bar (a key that did nothing at full MP must stay pressable)
    st["need"][slot] = known + MARGIN if known else min(mp[0] + 1, mp[1] or mp[0] + 1)
    st["failed"][slot] = time.time() if now is None else now
    st.setdefault("why", {})[slot] = reason
    _event(ctx, "spell_fail", key=slot, reason=reason, mp=mp[0], need=st["need"][slot])


def chat_no_mp(ctx, now=None):
    """The chat said "MP 부족": every press not settled yet failed (none = the event without a key)."""
    st = _state(ctx)
    mp = _mp(ctx)
    pending, st["pending"] = st["pending"], []
    if mp is None:
        return
    for slot, _before, _t in pending:
        _fail(ctx, st, slot, mp, "chat_no_mp", now)
    if not pending:
        _event(ctx, "spell_fail", key=None, reason="chat_no_mp", mp=mp[0], need=None)


def can_pay(ctx, page, key, typed=0):
    """rc13.11.1: True = the MP pays for this spell now (or no HUD numbers). Books nothing, logs nothing; keeps the
    UI's waiting list (state["mana_wait"]) up to date."""
    mp = _mp(ctx)
    if mp is None:
        return True
    need = _need(ctx, _state(ctx), page, key, typed, mp)
    waiting = ctx.state.setdefault("mana_wait", [])
    slot = _slot(page, key)
    pay = not need or mp[0] >= need or bool(mp[1] and mp[0] >= mp[1])  # rc13.11.3: a full bar never waits
    if not pay and slot not in waiting:
        waiting.append(slot)
    elif pay and slot in waiting:
        waiting.remove(slot)
    return pay


def ok(ctx, page, key, typed=0, now=None):
    """True = press it now (the press is booked for settle()); False = waiting for mana."""
    now = time.time() if now is None else now
    settle(ctx, now)
    st = _state(ctx)
    slot = _slot(page, key)
    mp = _mp(ctx)
    if mp is None:
        return True  # no HUD numbers: nothing to judge by
    need = _need(ctx, st, page, key, typed, mp)
    waiting = ctx.state.setdefault("mana_wait", [])
    st.setdefault("typed", {})[slot] = typed
    if need and mp[0] < need and not (mp[1] and mp[0] >= mp[1]):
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
