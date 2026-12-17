"""rc13.5: how much of a hunt was fighting, and how long the waits were - from events.jsonl alone, so the same numbers
come out of summary.json (Recorder.summary) and out of tests/rc13_5_report.py for recordings made by older builds.

A fight = [fight_end.t - seconds, fight_end.t]. A gap = the time between two fights (and before the first one).
A gap "with boxes" had a box on screen during it: an idle_reason / out_of_range_skip event inside it, or a saved
frame (frames.jsonl) with hits.
"""
import bisect
import math

KILL_ENDS = ("corpse_cursor", "die_box", "frozen", "chat_kill", "vanished", "gone", "gone_hit", "exp_tick")
GAP_LONG = 8.0
SLOW_NEXT_MS = 3000  # rc13.10.4: a kill -> next drag slower than this is counted with its reason


def slow_reason(events, a, b):
    """rc13.10.4: why the wait [a, b] after a kill was long - out_of_range (a box skipped as out of reach), missed (a box
    was taken but its hover / fight failed), else no_box."""
    inside = [e for e in events if a <= e.get("t", -1) <= b]
    if any(e.get("kind") == "out_of_range_skip" for e in inside):
        return "out_of_range"
    if any((e.get("kind") == "idle_reason" and (e.get("why") or {}).get("missed"))
           or (e.get("kind") == "fight_end" and e.get("outcome") not in KILL_ENDS) for e in inside):
        return "missed"
    return "no_box"


NOT_NEAREST_PX = 40  # rc13.11.34 A2: a pick this much farther than a nearer takeable box = picked_not_nearest
NEXT_SLOW_MS = 2000  # rc13.11.33 (9): kill -> next over this = listed in kill_next.over_2s with why


def next_why(events, a, b):
    """rc13.11.33 (9): what the slow wait [a, b] after a kill went on - follow (a follow click / walk), guard (a lure trip
    or the leader's guard), wall (a wall / stuck / banned spot), hover (hovers that found no monster), detect (no
    detection reached the beat), no_target (nothing in range), other."""
    inside = [e for e in events if a <= e.get("t", -1) <= b]
    kinds = {e.get("kind") for e in inside}
    if kinds & {"follow_click", "leader_follow", "leader_return", "follow_stop", "leader_search"}:
        return "follow"
    if kinds & {"pull_out", "pull_trip", "pull_target", "guard_on", "intercept"}:
        return "guard"
    if kinds & {"approach_stuck", "wall"} or any(e.get("kind") == "fight_end" and e.get("outcome") in
                                                 ("wall", "unreachable", "approach_stuck") for e in inside):
        return "wall"
    if any(e.get("kind") == "queue_miss" and e.get("why") == "next_gone" for e in inside) or "target_reject" in kinds:
        return "hover"
    if any(e.get("kind") == "queue_miss" and e.get("why") == "next_stale" for e in inside):
        return "detect"
    if kinds & {"out_of_range_skip", "idle_reason"} or any(e.get("kind") == "queue_miss" for e in inside):
        return "no_target"
    return "other"


def fights(events):
    return sorted((e["t"] - (e.get("seconds") or 0.0), e["t"], e.get("outcome"))
                  for e in events if e.get("kind") == "fight_end")


def gaps(events, duration):
    """[(start, end, outcome of the fight before or None)]."""
    out, prev_end, prev_out = [], 0.0, None
    for start, end, outcome in fights(events):
        if start > prev_end:
            out.append((prev_end, start, prev_out))
        prev_end, prev_out = max(prev_end, end), outcome
    if duration > prev_end:
        out.append((prev_end, duration, prev_out))
    return out


def metrics(events, duration, kills=None, frames=None):
    duration = max(1e-6, float(duration or 0.0))
    fs = fights(events)
    ends = [e for e in events if e.get("kind") == "fight_end"]
    fight_s = sum(min(end, duration) - max(0.0, start) for start, end, _o in fs)
    box_t = sorted([e["t"] for e in events if e.get("kind") in ("idle_reason", "out_of_range_skip")]
                   + [f["t"] for f in (frames or ()) if f.get("hits")])

    def has_box(a, b):
        i = bisect.bisect_left(box_t, a)
        return i < len(box_t) and box_t[i] <= b

    gs = gaps(events, duration)
    long_ = [b - a for a, b, _o in gs if b - a > GAP_LONG]
    # a gap after a kill that ends with the hunt (no next fight) is the stop, not a wait
    after_kill = [b - a for a, b, o in gs if o in KILL_ENDS and b < duration]
    if kills is None:
        kills = sum(1 for _s, _e, o in fs if o in KILL_ENDS)
    cpu = [e["cpu_pct"] for e in events if e.get("kind") == "detect_stats" and e.get("cpu_pct") is not None]
    next_ms = [e["ms"] for e in events if e.get("kind") == "kill_next" and e.get("ms") is not None]
    slow = {}
    for e in events:
        if e.get("kind") == "kill_next" and (e.get("ms") or 0) > SLOW_NEXT_MS:
            why = slow_reason(events, e["t"] - e["ms"] / 1000.0, e["t"] - 0.01)
            slow[why] = slow.get(why, 0) + 1
    casts, skips = {}, {}
    for e in events:  # rc13.11: the support wizard - casts per skill x target, skill_skip per reason
        if e.get("kind") == "support_cast":
            k = f"{e.get('skill')}>{e.get('target')}"
            casts[k] = casts.get(k, 0) + 1
        elif e.get("kind") == "skill_skip":
            skips[str(e.get("reason"))] = skips.get(str(e.get("reason")), 0) + 1
    signals = {}
    for e in events:
        if e.get("kind") == "kill_next":
            signals[str(e.get("signal"))] = signals.get(str(e.get("signal")), 0) + 1
    drags = sum(1 for e in events if e.get("kind") == "drag_chat")
    lead_d = [e["steps"] for e in events if e.get("kind") == "leader_steps" and e.get("steps") is not None]
    stop_px = [e["px"] for e in events if e.get("kind") == "follow_stop" and e.get("why") == "arrived"
               and e.get("px") is not None]
    picks = [e for e in events if e.get("kind") == "target_pick"]
    buffs = {}
    for e in events:
        if e.get("kind") == "buff_cast":
            buffs[str(e.get("skill"))] = buffs.get(str(e.get("skill")), 0) + 1
    # rc13.11.8: heal latency (first heal of an under-limit stretch) / gap (the next ones), engage / switch timings
    heals = [e for e in events if e.get("kind") == "heal"]
    lat = [e["latency_ms"] for e in heals if e.get("latency_ms") is not None]
    gap = [b["t"] - a["t"] for a, b in zip(heals, heals[1:]) if b.get("latency_ms") is None and "latency_ms" in b]
    phases = [e for e in events if e.get("kind") == "engage_phase"]
    eng = [e["engage_ms"] for e in phases if e.get("engage_ms") is not None]
    sw_ms = [e["switch_ms"] for e in phases if e.get("switch_ms") is not None]
    switches = sum(1 for e in events if e.get("kind") in ("near_threat_switch", "stall_switch", "hit_switch",
                                                                  "approach_switch"))
    recast = [e["ms"] for e in events if e.get("kind") == "recast_drag" and e.get("ms") is not None]
    # rc13.11.33 (9) / B / C: kill -> next with every slow one and why, the next target used, lost lock -> next drag
    over = [{"t": round(e["t"], 1), "ms": e["ms"], "why": next_why(events, e["t"] - e["ms"] / 1000.0, e["t"] - 0.01)}
            for e in events if e.get("kind") == "kill_next" and (e.get("ms") or 0) > NEXT_SLOW_MS]
    for o in over:  # rc13.11.34 (4): a "follow" wait - how many fightable boxes stood in the zone meanwhile
        if o["why"] == "follow":
            zb = [e.get("zone_boxes") for e in events if e.get("kind") in ("follow_click", "follow_stop")
                  and o["t"] - o["ms"] / 1000.0 <= e.get("t", -1) <= o["t"] and e.get("zone_boxes") is not None]
            o["zone_boxes"] = max(zb) if zb else None
    # rc13.11.34: approach_stuck on a lock being hit (target 0), picks past a nearer takeable box, approach time / clicks
    stuck = [e for e in events if e.get("kind") == "approach_stuck"]
    tp = [e for e in events if e.get("kind") == "target_pick" and "skipped" in e]
    not_near = [e for e in tp if any(x.get("why") == "order" and e.get("dist", 0) - x.get("dist", 0) > NOT_NEAREST_PX
                                     for x in e.get("skipped") or ())]
    appr = [e for e in events if e.get("kind") == "approach" and e.get("ms") is not None]
    by_mode = {}
    for e in appr:
        by_mode.setdefault(str(e.get("mode")), []).append(e["ms"])
    room = next((e for e in reversed(events) if e.get("kind") == "room_check"), None)
    loss = [e["ms"] for e in events if e.get("kind") == "switch_after_loss" and e.get("ms") is not None]
    qm_why = {}
    for e in events:
        if e.get("kind") == "queue_miss":
            qm_why[str(e.get("why"))] = qm_why.get(str(e.get("why")), 0) + 1
    # rc13.11.39 F: kill -> next per melee_guard's last step, the seconds in FOLLOW
    by_after = {}
    for e in events:
        if e.get("kind") == "kill_next" and e.get("after") and e.get("ms") is not None:
            by_after.setdefault(str(e["after"]), []).append(e["ms"])
    states = [e for e in events if e.get("kind") == "state"]
    follow_s = sum(b["t"] - a["t"] for a, b in zip(states, states[1:] + [{"t": duration}]) if a.get("to") == "follow")
    return {
        "kill_next": {"p50": _pct(next_ms, 50), "p90": _pct(next_ms, 90), "n": len(next_ms), "over_2s": over[-50:]},
        "kill_next_by": {k: {"p50": _pct(v, 50), "p90": _pct(v, 90), "n": len(v)} for k, v in sorted(by_after.items())},
        "follow_s": round(follow_s, 1),
        "marks": {k: sum(1 for e in events if e.get("kind") == k) for k in ("mark_take", "mark_miss", "mark_drop")},
        "switch_after_loss_ms": {"p50": _pct(loss, 50), "p90": _pct(loss, 90), "n": len(loss)},
        "next_used_pct": (round(100.0 * qh2 / len(next_ms), 1)
                          if (qh2 := sum(1 for e in events if e.get("kind") == "queue_hit")) is not None and next_ms
                          else None),
        "next_miss_why": qm_why,
        "approach_stuck": len(stuck),
        "approach_stuck_while_attacking": sum(1 for e in stuck if e.get("attacked") or (
            e.get("foot") is not None and e["foot"] <= e.get("reach", 110))),
        "picked_not_nearest_pct": round(100.0 * len(not_near) / len(tp), 1) if tp else None,
        "picked_skip_why": dict(sorted({w: sum(1 for e in tp for x in e.get("skipped") or () if x.get("why") == w)
                                        for w in {x.get("why") for e in tp for x in e.get("skipped") or ()}}.items())),
        "approach_ms": {"p50": _pct([e["ms"] for e in appr], 50), "p90": _pct([e["ms"] for e in appr], 90),
                        "n": len(appr), "by_mode": {m: {"p50": _pct(v, 50), "p90": _pct(v, 90), "n": len(v)}
                                                    for m, v in by_mode.items()}},
        "walk_clicks_per_target": (round(sum(e.get("walk_clicks") or 0 for e in appr) / len(appr), 2)
                                   if appr else None),
        "walk_switch": sum(1 for e in events if e.get("kind") == "walk_switch"),
        "idle_detail": [{k: e.get(k) for k in ("t", "s", "why", "boxes_in_zone", "boxes_on_screen", "nearest_dist",
                                               "leader_moving")} for e in events if e.get("kind") == "idle_detail"][-20:],
        "pull_room_px": {k: room.get(k) for k in ("h", "up", "down")} if room else None,
        "pull_abort_leader": sum(1 for e in events if e.get("kind") == "pull_abort_leader"),
        "odo_scale": next((e.get("k") for e in reversed(events) if e.get("kind") == "odo_scale"), None),
        "heal_latency_ms": {"p50": _pct(lat, 50), "p90": _pct(lat, 90), "n": len(lat)},
        "heal_gap_s": {"p50": _pct([round(g, 2) for g in gap], 50), "n": len(gap)},
        "engage_ms": {"p50": _pct(eng, 50), "p90": _pct(eng, 90), "n": len(eng)},
        "switch_ms": {"p50": _pct(sw_ms, 50), "n": len(sw_ms)},
        "engage_phase_ms": {k: _pct([e[k] for e in phases if e.get(k) is not None], 50)
                            for k in ("detect_ms", "probe_ms", "drag_ms", "wait_ms", "pick_ms", "hover_ms",
                                      "settle_ms")},
        # rc13.11.9: key -> drag again (A2), no-attack gaps in fights (A5), drops / stalls / refresh delays / kill time
        "recast_drag_ms": {"p50": _pct(recast, 50), "p90": _pct(recast, 90), "n": len(recast)},
        "no_attack_gaps": _gaps(events, fight_s),
        "out_of_reach_drop": sum(1 for e in events if e.get("kind") == "out_of_reach_drop"),
        "far_stall": sum(1 for e in events if e.get("kind") == "far_stall"),
        "near_scan_hits": sum(1 for e in events if e.get("kind") == "near_scan" and e.get("found")),
        "refresh_gap_ms": _pct([e["refresh_gap_ms"] for e in events if e.get("kind") == "attack_refresh"
                                and e.get("refresh_gap_ms") is not None], 50),
        # rc13.11.10: refresh delay p90, the next target from the fight's queue / plan, "approach" switches
        "refresh_gap_p90_ms": _pct([e["refresh_gap_ms"] for e in events if e.get("kind") == "attack_refresh"
                                    and e.get("refresh_gap_ms") is not None], 90),
        "queue_hit_pct": (round(100.0 * qh / (qh + qm), 1)
                          if (qh := sum(1 for e in events if e.get("kind") == "queue_hit"))
                          + (qm := sum(1 for e in events if e.get("kind") == "queue_miss")) else None),
        "queue_via_plan": sum(1 for e in events if e.get("kind") == "queue_hit" and e.get("via") == "plan"),
        "switch_ms_p90": _pct(sw_ms, 90),
        "foot_force": sum(1 for e in events if e.get("kind") == "force_drag"),
        "kill_s_by_mob": _by_mob(ends),
        "switch_per_kill": round(switches / kills, 2) if kills else None,
        "kills_per_15min": round(900.0 * kills / duration, 1),
        "fight_time_pct": round(100.0 * fight_s / duration, 1),
        "idle_with_boxes_s": round(sum(b - a for a, b, _o in gs if has_box(a, b)), 1),
        "idle_no_box_s": round(sum(b - a for a, b, _o in gs if not has_box(a, b)), 1),  # rc13.11.30 (10)
        "idle_with_boxes_by_why": _idle_by_why(events, [(a, b) for a, b, _o in gs if has_box(a, b)]),  # rc13.11.31
        "band_fights": sum(1 for e in events if e.get("kind") == "band_fight"),  # rc13.11.31
        # rc13.11.30 (4): a melee lock left at the cap with the attack cursor still on it (a living monster dropped)
        "cap_with_attack_cursor": sum(1 for e in ends if e.get("outcome") == "cap" and e.get("cursor_last") == "attack"),
        "leader_follow": _leader_follow(events),  # rc13.11.30 (6)
        "idle_warn_n": sum(1 for e in events if e.get("kind") == "idle_warn"),  # rc13.11.30 (7)
        "stop_cancel_walk": sum(1 for e in events if e.get("kind") == "stop_cancel_walk"),  # rc13.11.30 (5)
        "gaps_over_8s": {"n": len(long_), "s": round(sum(long_), 1), "max": round(max(long_, default=0.0), 1)},
        "gap_after_kill_avg_s": round(sum(after_kill) / len(after_kill), 2) if after_kill else None,
        "buff_casts": buffs,
        "weapon_mismatch": sum(1 for e in events if e.get("kind") == "weapon_mismatch"),
        "leader_return": sum(1 for e in events if e.get("kind") == "leader_return"),
        "cpu_pct": round(sum(cpu) / len(cpu), 1) if cpu else None,
        # rc13.7: death -> next attack (kill_next ms), what told us it died, drags per kill
        "next_target_ms": {"p50": _pct(next_ms, 50), "p90": _pct(next_ms, 90), "n": len(next_ms)},
        "next_target_slow": {"n": sum(slow.values()), "why": slow},  # rc13.10.4: kill -> next > 3 s, why
        "death_signal_counts": signals,
        "support_casts": casts,
        "buff_rounds": _rounds(events),  # rc13.11.4
        "skill_due_wait_s": _due_wait(events),  # rc13.11.12
        "input_lost": _input_lost(events, duration),  # rc13.11.5
        **_owed(events),
        "support_heals": sum(1 for e in events if e.get("kind") == "heal"),
        "support_buffs": sum(1 for e in events if e.get("kind") == "buff_cast"),
        "skill_skip": skips,
        "drags_per_kill": round(drags / kills, 2) if kills else None,
        # rc13.8: how often the hunt had to follow the leader, how far it stood from the crown, stale reads
        "leader_follow_n": sum(1 for e in events if e.get("kind") == "leader_follow"),
        # rc13.11.23: follow walks started, px from the crown where they stopped (arrived)
        "follow_n": sum(1 for e in events if e.get("kind") == "follow_start"),
        "follow_stop_px": {"p50": _pct(stop_px, 50), "p90": _pct(stop_px, 90), "n": len(stop_px)},
        "leader_dist_p50": _pct(lead_d, 50),
        "leader_dist_p90": _pct(lead_d, 90),
        "leader_stale_s": round(sum(e.get("seconds") or 0.0 for e in events
                                    if e.get("kind") == "leader_stale"), 1),
        # rc13.8: picks that took the nearest box (rank 0) - the "far" rule is gone
        "near_first_pct": (round(100.0 * sum(1 for e in picks if e.get("rule") == "near") / len(picks), 1)
                           if picks else None),
        "reanchors": sum(1 for e in events if e.get("kind") == "reanchor"),
        # rc13.9: long fights and why a fight left a living lock
        "fights_over_8s": sum(1 for start, end, _o in fs if end - start > GAP_LONG),
        "max_fight_s": round(max((end - start for start, end, _o in fs), default=0.0), 1),
        "switch_reasons": {
            "near_threat": sum(1 for e in events if e.get("kind") == "near_threat_switch"),
            "stall": sum(1 for e in events if e.get("kind") == "stall_switch"),
            "hit": sum(1 for e in events if e.get("kind") == "hit_switch"),
            "approach": sum(1 for e in events if e.get("kind") == "approach_switch"),
            "leader": sum(1 for e in events if e.get("kind") == "leader_follow" and e.get("during_fight"))},
        # rc13.10: crowd fights (fight_end cluster), drags again, MP waits (events are 1 / key / 30 s)
        "cluster_fights": sum(1 for e in ends if e.get("cluster")),
        "max_fight_s_cluster": round(max((e.get("seconds") or 0.0 for e in ends if e.get("cluster")), default=0.0), 1),
        "attack_refresh_n": sum(1 for e in events if e.get("kind") == "attack_refresh"),
        "spell_fail_n": sum(1 for e in events if e.get("kind") == "spell_fail"),
        # rc13.10 knight: pull trips and how many came back with a monster hit
        "pull_trips": _pull_trips(events),  # rc13.11.20
        **_locks(events),  # rc13.11.29: switch_while_alive / kill_rate_locked / lock_left / guard_s
        **leader_hp(events, duration),  # rc13.11.30 F4
        "pulls_n": (pulls := sum(1 for e in events if e.get("kind") == "pull_start")),
        "pull_success_pct": (round(100.0 * sum(1 for e in events if e.get("kind") == "pull_hit") / pulls, 1)
                             if pulls else None),
    }


def _idle_by_why(events, spans):
    """rc13.11.31: {reason: s} - each wait with boxes on screen goes to the reason most boxes were skipped for in it
    (idle_reason.why / out_of_range_skip.why sub reasons: zone, crown, hand_reach, wall_ban, member ...)."""
    marks = sorted(((e["t"], e) for e in events if e.get("kind") in ("idle_reason", "out_of_range_skip")),
                   key=lambda m: m[0])
    ts = [t for t, _e in marks]
    out = {}
    for a, b in spans:
        n = {}
        for _t, e in marks[bisect.bisect_left(ts, a):bisect.bisect_right(ts, b)]:
            why = e.get("why")
            if isinstance(why, dict):
                for k, v in why.items():
                    n[k] = n.get(k, 0) + (v or 0)
            elif e.get("kind") == "out_of_range_skip":
                n["out_of_range"] = n.get("out_of_range", 0) + (e.get("n") or 1)
        top = max(n, key=n.get) if n else "unknown"
        out[top] = round(out.get(top, 0.0) + (b - a), 1)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _gaps(events, fight_s):
    """rc13.11.9 A5: {n, total_s, pct_of_fight, why: {reason: s}} of the no_attack_gap events."""
    gs = [e for e in events if e.get("kind") == "no_attack_gap"]
    why = {}
    for e in gs:
        why[str(e.get("why"))] = round(why.get(str(e.get("why")), 0.0) + (e.get("s") or 0.0), 1)
    total = sum(e.get("s") or 0.0 for e in gs)
    return {"n": len(gs), "total_s": round(total, 1),
            "pct_of_fight": round(100.0 * total / fight_s, 1) if fight_s else None,
            "why": dict(sorted(why.items(), key=lambda kv: -kv[1]))}


def _by_mob(ends):
    """rc13.11.9 B3: {monster: {n, p50_s}} of the fights a kill line ended (fight_end mob)."""
    out = {}
    for e in ends:
        if e.get("mob"):
            out.setdefault(e["mob"], []).append(e.get("seconds") or 0.0)
    return {k: {"n": len(v), "p50_s": _pct(v, 50)} for k, v in out.items()}


def _due_wait(events):
    """rc13.11.12: {"page:key": {p50, max, n}} - due -> pressed seconds of every buff row (target max <= 3 s)."""
    by = {}
    for e in events:
        if e.get("kind") == "buff_cast" and e.get("due_wait_s") is not None:
            by.setdefault(f"{e.get('page') or ''}:{e.get('key')}".lstrip(":"), []).append(e["due_wait_s"])
    return {k: {"p50": _pct(v, 50), "max": max(v), "n": len(v)} for k, v in sorted(by.items())}


def _rounds(events):
    """rc13.11.4: {skill: {n, avg_done_pct}} of the buff_round events."""
    out = {}
    for e in events:
        if e.get("kind") == "buff_round" and e.get("targets"):
            o = out.setdefault(str(e.get("skill")), {"n": 0, "pct": []})
            o["n"] += 1
            o["pct"].append(100.0 * len(e.get("done") or []) / len(e["targets"]))
    return {k: {"n": v["n"], "avg_done_pct": round(sum(v["pct"]) / len(v["pct"]), 1)} for k, v in out.items()}


def _input_lost(events, duration):
    """rc13.11.5: {n, total_s, recovered_by: {step: n}} of the input_lost episodes (one open at the end counts to the
    end of the record)."""
    n, total, by, start = 0, 0.0, {}, None
    for e in events:
        if e.get("kind") == "input_lost" and e.get("step") == "detect":
            n, start = n + 1, e.get("t", 0.0)
        elif e.get("kind") == "input_recover":
            total += e.get("seconds") or 0.0
            by[str(e.get("step"))] = by.get(str(e.get("step")), 0) + 1
            start = None
    if start is not None:
        total += max(0.0, duration - start)
    return {"n": n, "total_s": round(total, 1), "recovered_by": by}


def _owed(events):
    """rc13.11.5: buff_round_done_pct (done + owed members paid before the row's next round, over the targets) and
    owed_open_at_end (["skill:rowN"] still owed by the last round of each row)."""
    rounds, paid, secs = [], {}, {}
    for e in events:
        if e.get("kind") == "buff_round" and e.get("targets"):
            rounds.append(e)
            paid[id(e)] = set()
            secs[id(e)] = e.get("round_s")
        elif e.get("kind") == "buff_owed_cast":
            last = next((r for r in reversed(rounds) if r.get("skill") == e.get("skill")), None)
            if last is not None:
                paid[id(last)].add(e.get("row"))
                secs[id(last)] = e.get("round_s", secs[id(last)])
    pct = [100.0 * (len(set(r.get("done") or [])) + len(paid[id(r)] & set(r.get("owed") or []))) / len(set(r["targets"]))
           for r in rounds]
    last = {}
    for r in rounds:
        last[r.get("skill")] = r
    open_ = [f"{k}:row{row}" for k, r in last.items() for row in sorted(set(r.get("owed") or []) - paid[id(r)])]
    took = [s for s in secs.values() if s is not None]  # rc13.11.19: first -> last member pressed, the debts paid too
    return {"buff_round_done_pct": round(sum(pct) / len(pct), 1) if pct else None, "owed_open_at_end": open_,
            "buff_round_s": {"p50": _pct(took, 50), "max": max(took), "n": len(took)} if took else None,
            "buff_interleave_n": sum(1 for e in events if e.get("kind") == "buff_interleave")}


def _pull_trips(events):
    """rc13.11.20 melee pull trips (pull_trip event per trip): count, monsters brought / trip, trip s p50/p90, share
    that came back with M following, stuck / freed, empty trips; ``on`` = pull_settings.on (kills_per_15min on vs off
    across hunts)."""
    sets = [e for e in events if e.get("kind") == "pull_settings"]
    trips = [e for e in events if e.get("kind") == "pull_trip"]
    mobs = sets[-1].get("mobs") if sets else None
    secs = [e.get("s") or 0.0 for e in trips]
    out = {"on": bool(sets[-1].get("on")) if sets else None, "n": len(trips)}
    if trips:
        brought = [e.get("mobs") or 0 for e in trips]
        why = {}
        for e in trips:
            why[str(e.get("why"))] = why.get(str(e.get("why")), 0) + 1
        out.update(mobs_avg=round(sum(brought) / len(trips), 2), s_p50=_pct(secs, 50), s_p90=_pct(secs, 90),
                   enough_pct=(round(100.0 * sum(1 for e in trips if (e.get("following_out") or 0) >= mobs)
                                     / len(trips), 1) if mobs else None),
                   stuck=sum(e.get("stuck") or 0 for e in trips), freed=sum(e.get("freed") or 0 for e in trips),
                   empty=sum(1 for b in brought if not b), why=why,
                   dist_px=[e.get("dist_px") for e in trips][-50:],  # rc13.11.22: the real distance out of each trip
                   steps_set=sets[-1].get("steps") if sets else None)
        # rc13.11.26: one stop distance - how far from it each trip came home, targeted trips, over M, hits, memory
        err = [abs(e["home_err_px"]) for e in trips if e.get("home_err_px") is not None]
        hits = [e.get("hits") or 0 for e in trips]
        out.update(pull_home_err_px={"p50": _pct(err, 50), "p90": _pct(err, 90), "n": len(err)},
                   screen_far_pulls=sum(1 for e in trips if e.get("targeted")),
                   pull_over_m=sum(1 for e in trips if e.get("over_m")),
                   hits_p50=_pct(hits, 50), mobs_p50=_pct(brought, 50),
                   pull_dir_scores=trips[-1].get("dir_scores"))
    res = [e for e in events if e.get("kind") == "pull_result"]  # rc13.11.33 (11): the trips' verdicts
    if res:
        ok = [e for e in res if e.get("success")]
        ent = sum(e.get("entered_zone") or 0 for e in res)
        secs_ok = sum(e.get("s") or 0.0 for e in res)
        out.update(success_pct=round(100.0 * len(ok) / len(res), 1), success_n=len(ok), results_n=len(res),
                   entered_per_trip=round(ent / len(res), 2), s_per_mob=round(secs_ok / ent, 1) if ent else None,
                   followers_home_avg=round(sum(e.get("followers_home") or 0 for e in res) / len(res), 2))
        by = {}
        for e in res:
            if e.get("mob"):
                b = by.setdefault(e["mob"], [0, 0])
                b[0] += 1
                b[1] += int(bool(e.get("followers_out") or e.get("followers_home") or e.get("aggro")))
        out["by_mob"] = {m: {"n": n, "follow_pct": round(100.0 * f / n)} for m, (n, f) in by.items()}
    out["lure_no_aggro"] = sum(1 for e in events if e.get("kind") == "lure_no_aggro")
    out["type_skip"] = sum(1 for e in events if e.get("kind") == "pull_type_skip")
    kills = [e for e in events if e.get("kind") == "pull_kill"]
    if kills:
        out.update(fights_near_leader_pct=round(100.0 * sum(1 for e in kills if e.get("near")) / len(kills), 1),
                   screen_kills_before_pull=sum(1 for e in kills if not e.get("after_trip")))
    stop = sets[-1].get("stop_px") if sets else None
    homes = [e.get("t") or 0.0 for e in events if e.get("kind") == "pull_home" and e.get("arrived") is not False]
    if stop and homes:  # the ring rule stepping OUT within 10 s of a trip's return (back and forth; must be 0)
        outs = [e.get("t") or 0.0 for e in events if e.get("kind") == "follow_start" and (e.get("px") or 0) < stop]
        out["step_out_after_home"] = sum(1 for t in outs if any(0 <= t - h <= 10.0 for h in homes))
    blocked = {}  # rc13.11.31: why _tank_pull did not walk, seconds (pull_blocked events)
    for e in events:
        if e.get("kind") == "pull_blocked":
            blocked[str(e.get("why"))] = round(blocked.get(str(e.get("why")), 0.0) + (e.get("s") or 0.0), 1)
    out["blocked"] = dict(sorted(blocked.items(), key=lambda kv: -kv[1]))
    holds = [e for e in events if e.get("kind") == "pull_hold"]
    if holds:
        out["pull_hold"] = len(holds)
    # rc13.11.30 (13): the lure trip - followers per trip, why it turned, empty streaks / pauses, rotation skips
    hist, streak, best = {}, 0, 0
    for e in trips:
        n = int(e.get("following_out") or 0)
        hist[str(n)] = hist.get(str(n), 0) + 1
        streak = 0 if n else streak + 1
        best = max(best, streak)
    homes_t = [e.get("t") or 0.0 for e in events if e.get("kind") == "pull_home"]
    out.update(mobs_hist=hist, empty_streak_max=best,
               paused_n=sum(1 for e in events if e.get("kind") == "pull_paused"),
               aborted_guard_0_steps=sum(1 for e in trips if e.get("why") == "guard" and not (e.get("steps") or 0)),
               avg_trip_s=round(sum(secs) / len(secs), 1) if secs else None,
               kills_after_trip=sum(1 for e in kills if e.get("after_trip")),
               skip_no_guard=sum(1 for e in events if e.get("kind") == "pull_skip_no_guard"),
               skip_other_out=sum(1 for e in events if e.get("kind") == "pull_skip_other_out"),
               leash=sum(1 for e in events if e.get("kind") == "pull_leash"),
               homes=len(homes_t))
    return out


def _leader_follow(events):
    """rc13.11.30 (6): follows started, fights broken off for one, seconds following, the stop px p50 / p90."""
    starts = [e for e in events if e.get("kind") == "follow_start"]
    stops = [e for e in events if e.get("kind") == "follow_stop"]
    secs, i = 0.0, 0
    for a in starts:
        b = next((e for e in stops[i:] if e.get("t", 0) >= a.get("t", 0)), None)
        if b is not None:
            secs += b["t"] - a["t"]
            i = stops.index(b) + 1
    px = [e["px"] for e in stops if e.get("px") is not None]
    return {"n": len(starts), "fight_breaks": sum(1 for e in events if e.get("kind") == "leader_follow"
                                                  and e.get("during_fight")),
            "follow_s": round(secs, 1), "px_p50": _pct(px, 50), "px_p90": _pct(px, 90)}


LEADER_LOW_PCT = 50
LEADER_HIT_DROP = 5


def leader_hp(events, duration):
    """rc13.11.30 F4 (the main guard number): from the leader's party bar (event leader_hp {hp, drop}) - % lost per
    minute, seconds under LEADER_LOW_PCT, drops of LEADER_HIT_DROP % or more; {} when the bar was never read."""
    reads = [e for e in events if e.get("kind") == "leader_hp" and e.get("hp") is not None]
    if not reads:
        return {}
    low = sum(min(b["t"], duration) - a["t"] for a, b in zip(reads, reads[1:] + [{"t": duration}])
              if a["hp"] < LEADER_LOW_PCT and b["t"] > a["t"])
    loss = sum(e.get("drop") or 0 for e in reads)
    return {"leader_hp_loss_per_min": round(60.0 * loss / max(duration, 1e-6), 2), "leader_low_s": round(max(0.0, low), 1),
            "leader_hits_n": sum(1 for e in reads if (e.get("drop") or 0) >= LEADER_HIT_DROP)}


def _locks(events):
    """rc13.11.29 D: a sword fighter's locks (lock_left) - switch_while_alive (left alive for another box: must be 0;
    unreachable / fled / town are no switch), kill_rate_locked (% killed), the guard time (guard_off seconds)."""
    left = [e for e in events if e.get("kind") == "lock_left"]
    out = {}
    if left:
        why = {}
        for e in left:
            why[str(e.get("why"))] = why.get(str(e.get("why")), 0) + 1
        out.update(switch_while_alive=why.get("switch", 0), lock_left=why,
                   kill_rate_locked=round(100.0 * why.get("dead", 0) / len(left), 1))
    icpt = [e["t"] for e in events if e.get("kind") == "intercept" and e.get("first")]
    if icpt:  # rc13.11.30 F2: monsters met at the zone's edge, the leader's bar falling within 5 s after one
        hits = [e["t"] for e in events if e.get("kind") == "leader_hp" and (e.get("drop") or 0) > 0]
        out.update(intercepts=len(icpt),
                   hits_on_leader_after_intercept=sum(1 for t in hits if any(0 <= t - i <= 5.0 for i in icpt)))
    guard = [e for e in events if e.get("kind") == "guard_off"]
    if guard or any(e.get("kind") == "guard_on" for e in events):
        out["guard_s"] = round(sum(e.get("seconds") or 0.0 for e in guard), 1)
    return out


def _pct(values, q):
    """Nearest-rank percentile of ``values`` (None when empty)."""
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, math.ceil(q / 100.0 * len(v)) - 1))]


# rc13.11.30 (10): the Stats tab's report of the run just stopped - thresholds of the automatic hints (internal)
HINT_CAP_SHARE = 0.2
HINT_EMPTY_SHARE = 0.5
HINT_IDLE_SHARE = 0.2


def report(summary, t):
    """-> (lines, hints) for the Stats tab from a run's summary.json dict; ``t(key, **kw)`` = the UI's strings."""
    s = summary or {}
    dur = max(1e-6, float(s.get("duration_sec") or 0.0))
    nxt = s.get("next_target_ms") or {}
    pt = s.get("pull_trips") or {}
    fol = s.get("leader_follow") or {}
    groups = s.get("fights") if isinstance(s.get("fights"), dict) else {}
    ends = sum((g.get("n") or 0) for g in groups.values() if isinstance(g, dict))
    hist = pt.get("mobs_hist") or {}
    idle = (s.get("idle_no_box_s") or 0.0) + (s.get("idle_with_boxes_s") or 0.0)
    lines = [
        t("rep_kpm", v=s.get("kills_per_min", "-"), kills=s.get("kills_total", "-")),
        t("rep_next", p50=nxt.get("p50", "-"), p90=nxt.get("p90", "-")),
        t("rep_trips", n=pt.get("n", 0), hist=", ".join(f"{k}:{v}" for k, v in sorted(hist.items(), key=lambda kv: int(kv[0])))
          or "-"),
        t("rep_cap", n=s.get("cap_with_attack_cursor", 0)),
        t("rep_idle", none=s.get("idle_no_box_s", 0), boxes=s.get("idle_with_boxes_s", 0)),
        t("rep_follow", n=fol.get("fight_breaks", 0), follows=fol.get("n", 0)),
    ]
    if pt.get("results_n"):  # rc13.11.33 (11)
        lines.append(t("rep_pull_success", pct=pt.get("success_pct", "-"), ok=pt.get("success_n", 0),
                       n=pt["results_n"], mobs=pt.get("entered_per_trip", "-"), sec=pt.get("s_per_mob") or "-"))
    if pt.get("by_mob"):
        lines.append(t("rep_pull_mobs", table=", ".join(f"{m} {v['follow_pct']}% ({v['n']})"
                                                        for m, v in sorted(pt["by_mob"].items()))))
    hints = []
    fights = ends
    if fights and (s.get("cap_with_attack_cursor") or 0) / fights > HINT_CAP_SHARE:
        hints.append(t("hint_cap"))
    if pt.get("n") and int(hist.get("0", 0)) / pt["n"] > HINT_EMPTY_SHARE:
        hints.append(t("hint_empty"))
    if idle / dur > HINT_IDLE_SHARE:
        hints.append(t("hint_idle"))
    return lines, hints
