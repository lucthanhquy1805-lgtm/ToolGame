"""rc12.2: how long from a monster's death to the first click on the next one (median / p90).

  recorded: the record's own events.jsonl - died = fight_end t (minus box_seen_last_s unless a kill line /
            the corpse cursor ended it), next = the next melee_attack / spell_cast event.
  replay:   this code on the record's saved frames, a session-like loop (rehover -> quick_next -> acquire ->
            engage) on the fake clock of tests/test_hunt_records.Replay; next = the first click / hold after
            the fight ended. Run it in an old checkout too for a before/after on the same harness.

Run: python tests/kill_next.py [--replay] [<record dir> ...]   (default: the three rc12.2 records)
"""
import json
import math
import os
import statistics
import sys
from dataclasses import asdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

RECORDS = {"mSKCU724/r135815": "elf", "m6TSP63T/r010326": "elf", "mG1RN30H/r010322": "prince"}
DEATHS = ("corpse_cursor", "die_box", "frozen", "chat_kill", "vanished", "gone")
AT_ONCE = ("chat_kill", "corpse_cursor")  # died when the fight ended, not when the box was last seen


def stats(lags):
    if not lags:
        return "-"
    lags = sorted(lags)
    p90 = lags[min(len(lags) - 1, math.ceil(0.9 * len(lags)) - 1)]
    return f"n={len(lags)} median {statistics.median(lags):.2f} s  p90 {p90:.2f} s"


def recorded(rec, split=None):
    ev = [json.loads(line) for line in open(os.path.join(rec, "events.jsonl"), encoding="utf-8")]
    lags = []
    for i, e in enumerate(ev):
        if e["kind"] != "fight_end" or e["outcome"] not in DEATHS:
            continue
        died = e["t"] - (0.0 if e["outcome"] in AT_ONCE else e.get("box_seen_last_s") or 0.0)
        nxt = next((f["t"] for f in ev[i + 1:] if f["kind"] in ("melee_attack", "spell_cast")), None)
        if nxt is not None:
            lags.append(nxt - died)
            if split is not None:
                split.append((e["t"] - died, nxt - e["t"]))
    return lags


def replay(rec, cls):
    import test_hunt_records as th
    from lineage_auto import characters, hunt_maps
    from lineage_auto.config.models import AccountSettings

    meta = json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))
    hm = hunt_maps.get(meta.get("hunt_map") or "blessed_orc")
    r = th.Replay(rec, hunt_map=hm.key, zone=hm.name_ko)
    conv = AccountSettings.from_dict({"character_class": cls, "scan": meta["scan"]}).scan
    for k, v in asdict(conv).items():
        setattr(r.ctx.account.scan, k, v)
    r.ctx.account.character_class = cls
    r.ctx.character = characters.get(cls)
    r.ctx.state["offset"] = (0.0, 0.0)
    r.targeting.char = th.CHAR
    clock, ctx, tg, cb = r.clock, r.ctx, r.targeting, r.combat
    clicks, deaths = [], []
    click, hold = ctx.input.click_at, ctx.input.hold_left
    ctx.input.click_at = lambda x, y: (clicks.append(clock.now), click(x, y))
    ctx.input.hold_left = lambda: (clicks.append(clock.now), hold())
    finish = cb._finish

    def _finish(target, outcome, *a, **k):
        out = finish(target, outcome, *a, **k)
        if outcome in DEATHS:
            deaths.append((clock.now - (0.0 if outcome in AT_ONCE else cb._box_gone or 0.0), clock.now, outcome))
        return out
    cb._finish = _finish
    start = min(h["t"] for h in r.hovers if h["kind"] == "attack")
    end = r.times[-1]
    clock.now = start
    orig_sleep = clock.sleep

    def sleep(dt):
        orig_sleep(dt)
        if clock.now >= end:
            ctx.running = False
    clock.sleep = ctx.sleep = sleep
    ctx.running = True
    quick = getattr(tg, "quick_next", lambda rect: None)  # an old checkout has none
    while ctx.running and clock.now < end:
        target = tg.rehover_last(r.rect) or quick(r.rect) or tg.acquire(r.rect, th.CHAR)
        if target is not None:
            cb.engage(target, r.rect, th.CHAR)
        sleep(0.05)  # session.IDLE_PAUSE
    lags, split = [], []
    for died, ended, _o in deaths:
        nxt = next((t for t in clicks if t > ended), None)
        if nxt is not None:
            lags.append(nxt - died)
            split.append((ended - died, nxt - ended))
    return lags, deaths, split


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    recs = {a: RECORDS.get(a, "elf") for a in args} if args else RECORDS
    every, parts = [], []
    for name, cls in recs.items():
        rec = name if os.path.isdir(name) else os.path.join(ROOT, "records_game", name)
        if not os.path.isdir(rec):
            print(f"skip {name}: not on this machine")
            continue
        if "--replay" in sys.argv:
            lags, deaths, split = replay(rec, cls)
            parts += split
            print(f"{name} replay ({cls}): {stats(lags)}  outcomes {[o for *_x, o in deaths]}  "
                  f"lags {[round(x, 2) for x in lags]}", flush=True)
        else:
            split = []
            lags = recorded(rec, split)
            parts += split
            print(f"{name} recorded: {stats(lags)}  lags {[round(x, 2) for x in lags]}", flush=True)
        every += lags
    print(f"all: {stats(every)}")
    print(f"  death -> fight end: {stats([a for a, _b in parts])}")
    print(f"  fight end -> next click: {stats([b for _a, b in parts])}")


if __name__ == "__main__":
    main()
