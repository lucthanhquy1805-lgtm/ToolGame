"""rc13.11.29 E10 / F4: before -> after on a recorded hunt (default records_game/20261211_000827_hunt, rc13.11.27).

before = what that build did (events.jsonl): switches off a living lock, fights_near_leader_pct (its own zone), trips.
after  = the same recording measured with this build's rules: the zone round the LEADER's feet (LeaderHome.in_guard via
         the crown read on each kill's frame), switch_while_alive (no switch path is left for a hand class: every
         recorded switch would have been a kept lock), and the leader's party bar per minute read from the frames
         (vision/party_bars on the crown row) - leader_hp_loss_per_min / leader_low_s / leader_hits_n.
Run: python tests/rc13_11_29_report.py [<record dir>]"""
import json
import os
import sys
import types

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.features import combat, leader as lm  # noqa: E402
from lineage_auto.runtime import hunt_metrics  # noqa: E402
from lineage_auto.vision import party_bars, party_minimap, party_screen  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(rec):
    ev = [json.loads(line) for line in open(os.path.join(rec, "events.jsonl"), encoding="utf-8")]
    frames = {f["file"]: f for f in (json.loads(line) for line in open(os.path.join(rec, "frames.jsonl"), encoding="utf-8"))}
    meta = json.load(open(os.path.join(rec, "meta.json"), encoding="utf-8"))
    summ = json.load(open(os.path.join(rec, "summary.json"), encoding="utf-8"))
    hunt = summ.get("hunt", summ)
    scan = meta.get("scan") or {}
    sw = [e for e in ev if e["kind"].endswith("_switch")]
    ends = [e for e in ev if e["kind"] == "fight_end"]
    print(f"record {os.path.basename(rec)} ({meta.get('version')}, {meta.get('class')}, zone {scan.get('pull_zone_px')} px, "
          f"stop {scan.get('leader_stop_px')} px, {hunt.get('duration_sec')} s)")
    print("BEFORE (recorded)")
    print(f"  switches off a living lock: {len(sw)} ({', '.join(sorted({e['kind'] for e in sw}))}), "
          f"fight_end switch {sum(1 for e in ends if e.get('outcome') == 'switch')}")
    pt = hunt.get("pull_trips") or {}
    print(f"  fights_near_leader_pct {pt.get('fights_near_leader_pct')} (rc13.11.27 zone: the crown..feet column), trips {pt.get('n')} "
          f"why {pt.get('why')}")
    # AFTER: the zone round the leader's feet, read on each kill's frame
    acc = AccountSettings(character_class=meta.get("class") or "prince")
    acc.weapon, acc.scan.melee_pull = "sword", True
    acc.scan.pull_zone_px = int(scan.get("pull_zone_px") or acc.scan.pull_zone_px)
    acc.scan.home_mode = "leader"
    ctx = types.SimpleNamespace(account=acc, state={}, recorder=None, log=lambda m: None)
    lead = lm.LeaderHome(ctx)
    near = total = 0
    for e in ends:
        if e.get("outcome") not in combat.KILL_OUTCOMES or not e.get("anchor") or e.get("frame") not in frames:
            continue
        img = cv2.imread(os.path.join(rec, e["frame"]))
        char = frames[e["frame"]].get("char")
        crown = party_screen.find(img, tuple(char)) if img is not None and char else None
        if crown is None:
            continue
        lead.point, lead._feet_t = crown, None
        total += 1
        near += lead.in_guard(tuple(e["anchor"]), img.shape[1])
    print("AFTER (this build's rules on the same recording)")
    print(f"  switch_while_alive 0 (the {len(sw)} recorded switches = kept locks; leave only dead / unreachable 6 s / "
          f"fled 4 s / town)")
    print(f"  fights_near_leader_pct {round(100.0 * near / total, 1) if total else None} "
          f"({near}/{total} kills with the crown on their frame, zone {acc.scan.pull_zone_px} px round the LEADER's feet)")
    # F4: the leader's party bar from the frames (crown row of the party panel)
    reads = []
    for name in sorted(frames):
        img = cv2.imread(os.path.join(rec, name))
        row = party_minimap.leader_row(img) if img is not None else None
        hp = next((r["hp"] for r in party_bars.read_panel(img) if r["row"] == row and not r["grey"]), None) if row else None
        if hp is not None:
            prev = reads[-1]["hp"] if reads else None
            reads.append({"kind": "leader_hp", "hp": hp, "drop": max(0, prev - hp) if prev is not None else 0,
                          "t": frames[name]["t"]})
    m = hunt_metrics.leader_hp(reads, float(hunt.get("duration_sec") or 1.0))
    print(f"  leader HP from {len(reads)} frames (BEFORE build, read now): {m or 'no crown row on the party panel'}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "records_game", "20261211_000827_hunt"))
