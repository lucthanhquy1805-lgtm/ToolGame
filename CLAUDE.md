# Lineage Classic Auto — v3.0.0 (reconstructed source)

Screen-reading hunting bot for Lineage Classic (Windows only). Python 3.12, Tkinter UI,
YOLOX-tiny ONNX for monster detection, Interception driver for input.

## Provenance — read first
This tree was rebuilt from the compiled `main.exe` (PyInstaller, CPython 3.12) because the
original source was lost. Verification done at reconstruction time:
- every one of the 653 functions/classes/modules was recompiled with CPython 3.12 and compared
  with the original bytecode instruction by instruction: names, constants, locals, arguments,
  defaults and opcode streams match (the only difference is the print order of one frozenset);
- all docstrings are the originals;
- `#` comments are NOT original (CPython drops them). The few comments present were written
  during reconstruction to explain intent. Treat them as notes, not as the author's words.
- `main.spec`, `requirements.txt`, `tests/`, this file and `README.md` are new.

Behaviour therefore equals the shipped v3.0.0 build. When you change behaviour you are changing
the product, not fixing a decompiler artefact.

## Plan
See `PLAN.md` (Vietnamese): current backlog and the deferred deployment to the game machine.
Real game screenshots (1280x960, from the user's recording) are in `docs/game_reference/` — use them for ROIs and vision tests.
The dev machine has no game; the bot will run on a separate game PC.

## Run / test
- Run (Windows, from repo root): `python main.py`. stdout/stderr go to `session_log.txt`
  (see `logging_setup.py`), not the console. Settings: `lineage_auto_config.json`.
- Offline test (any OS, Windows APIs stubbed): `python tests/smoke_test.py`.
  Needs numpy, opencv(-headless), onnxruntime and `model/*.onnx`.
- Cursor classifier unit test (PLAN 0.11, real game hashes): `python tests/test_cursor.py`.
- Cursor registration (PLAN 0.11 v5): button, hotkeys (`winapi/hotkeys.HotkeyListener`, `AccountSettings.cursor_keys`)
  and the "cursors seen" collection (`runtime/cursor_collection.py`, fed by recordings). Duplicate kinds are
  cleared at startup after a config backup. `runtime/__init__` is lazy so offline tools avoid `control/`.
- UI: `python tests/test_ui.py`; preview pictures of every tab: `python tests/ui_screenshots.py` → docs/ui_v7/.
- Monster catalogs / name reading / labels / export (PLAN 0.14-0.16): `python tests/test_monsters.py`.
  New zone or monster: `docs/ADD_NEW_MAP.md` (catalog `lineage_auto/data/monsters/<key>.json` + name pictures).
- Long tests: run `tests/test_hunt_records.py` and `tests/test_near_miss.py` as two parallel processes with `python -u`;
  both print `-- <record> ... done in N s` and pin themselves to the P-cores (`pin_fast_cores`, Windows hybrid CPUs:
  a background process on the E-cores ran 2.6x slower, 27/11).
- Real hunt replays (PLAN 0.27/0.28/0.31/0.32): `python tests/test_hunt_records.py` (engage/targeting/exploration on
  the saved frames of records_game/20261124_183803_hunt + 190646 + 223510 + 20261125_092741_hunt with a fake clock;
  a recording whose frames are not on this machine is skipped. Minimap reader on 183803 frames 511-654; the 54 s
  melee fight of 190646 ends at the melee cap scan.melee_max_sec; 223510: no melee fight ends no_progress, candidates
  nearest first without the character's own box, every chat kill line counted once; 092741: no fight keeps a lock
  whose box has been gone longer than `combat.BOX_GONE_SEC`, no fight reaches the cap; 20261126_001245_hunt: purple
  orcs / fences, `Replay(rec, hunt_map=, zone=)`, unreachable avg <= 3.5 s; 20261126_101941_hunt (PLAN 0.40,
  minimap on in every frame): unreachable under 15% of the fights; `check_idle_101941` (PLAN 0.41): simulated
  idle gaps with the game PC's spell before/after the crowd rule `combat.CROWD_SPELL_N`; `check_walls_225217` (PLAN 0.42): the character arrow's dark outline is not a fence
  (`minimap.ARROW_R` 10), nothing under `combat.WALL_MIN_DIST` 250 px ends as `wall`).
  PLAN 1.2 (`check_range` on the 101941 frames): `scan.move_range` (v21 `hunt_range`) steps from the hunt start
  (`ctx.state["home"]`, first odometry position; 1 step = `scan.step_mm` minimap px, measured with the Hunt tab's
  "measure a step" button, else `minimap.STEP_MM` 2.3; 1 walk click = 2 steps) - `targeting.out_of_range`
  drops far boxes, wander stays inside the circle and walks back (why `go_home`), 1 step = no walking,
  no minimap = no range (UI warning).
  PLAN 1.2c "stay put" (hunt_range 1, `targeting.in_place`): reach is measured on screen from the character -
  `IN_PLACE_SHOT_PX` 350 for a ranged class (style != MELEE: wizard, elf), MELEE_DIST for melee; a ranged class
  fights through `combat.engage_ranged` (spells only, never a hold / plain click), waits when no spell is ready,
  walks home only past `exploration.IN_PLACE_DRIFT` steps, stands still without the minimap
  (`check_in_place_101941`).
  Zone for chat/names at hunt start: `session._zone_catalog` (map name on screen > saved real_map > hunt map's zone).
- Party leader home (3.0-L v2, rc11): `python tests/test_leader.py` — `vision/party_minimap.read` (the crown's 3 points
  + dark outline, drawn ON the leader's marker - on OUR arrow when the leader stands by; recall printed over every
  frame of m6TSP63T/r010326 + mG1RN30H/r010322 + r232815), `self_is_leader` (party panel crown on row 1 = us),
  `features/leader.LeaderHome` sets the walk offset from the crown (`scan.home_mode` leader/start), crown unseen
  > 3 s = `state["leader_lost"]` (stand), arrive 2.5 / leave 4 steps, ranged `_walk_home` <= 5 clicks, lure
  `leader_range` + a trip only once 0 boxes stood within guard_steps of the leader, 0.7 s per walk click, elf hand
  clicks only on the attack cursor (`combat.HOVER_SPOTS`), `scan.attack_range_px_learned` caps `in_hand_reach`.
- rc11.1 hotfix: `python tests/test_rc11_1.py` — `hard_case` event key `hc_kind` (never `kind=` in `rec.event`), the
  learned reach needs 2 range_walks 30 s apart (-15 % max, 200 px floor, +5 % back), home dead zone 2.5 / 4 steps
  for every home_mode, a hunt refuses a client that is not 1280x960 (+-2 px).
- Giai đoạn A (rc12): `python tests/test_phase_a.py` — `scan.search_range` / `move_range` / `attack_range` (steps; move 0 =
  never walk; v21 `hunt_range` converted by `ScanSettings._ranges_a`), elf / wizard always `targeting.in_place`
  (0 walk clicks on the 023102 / r010326 replays), melee `targeting.guard` (boxes within move_range of the leader,
  nearest the leader first), `scan.roam` = the old free hunt, `scan.learn_reach` off, hard cases 2000 / 1 GB +
  near-duplicate drop + `warn_hard_full`.
- rc12.1: `python tests/test_rc12_1.py` — `GameWindow.resize_client` / `session.fit_client` (Start resizes a client
  off 1280x960 first; Main tab button; SetWindowPos error 5 = elevated game -> `window_panel.offer_admin` UAC restart), orc_v1/v2/v3 selectable on both orc grounds (`hunt_maps` variants), standing
  hand attack: the lock leaving the hand reach ends the fight, a walk = skip `combat.DRIFT_SKIP_SEC` + 2 walks cap
  the reach at 0.9 x the nearest (`state["drift_cap_px"]`, this hunt only), ring fights check drift under
  NEAR_KEEP too; `ring_probe` bans a ring spot that ended cap / walk for `PHANTOM_SEC` and saves a repeat as a
  "phantom" hard case without a box; `no_damage` (3 near caps, no kill line) / `out_of_arrows` (2 walks + 3 near
  caps in 2 min: no hand attack) red UI lines. Replays mSKCU724/r135815.
- rc12.2: `python tests/test_rc12_2.py` — after a kill: box gone `combat.BOX_GONE_FAST` 0.4 s + no attack cursor at
  the lock (or a die box) = dead; `targeting.preselect_next` picks the next box from the fight's last detection,
  `quick_next` confirms it with ONE cursor read before acquire; a ranged fight switches to a box <= MELEE_DIST
  while HP falls; HP falling with no box <= DEFEND_PX = ring first (+ `ring_probe.NEAR_POINTS`); log/event
  `kill→next X ms (tín hiệu: chat/cursor/box)` at the next first click. Measure: `python tests/kill_next.py
  [--replay]` (recorded events / this code on the frames of r135815, r010326, r010322).
- rc12.3: `python tests/test_rc12_3.py` — config saved through a temp file + `MainWindow._autosave` (every UI poll,
  idle only), `settings:` log line + meta `config_path`; learn_reach off drops `attack_range_px_learned`
  (`targeting.hand_reach_px` = the Hunt tab's "in use" px); move_range 0 checks drift in EVERY fight (no NEAR_KEEP
  exception, plus drift from the fight's first frame), `session.DRIFT_WARN_STEPS` = warning only;
  `ctx.note_arrival(stop=)` counts only the px walked; crown on the leader's orange dot (`party_minimap._glow`);
  `vision/party_bars.members` (party HP bars: monsters have none) -> ranged classes take a monster a member stands on
  last (`targeting.TEAM_PX`), fight_end `clicks`/`finisher`/`mob_hp: null`, summary `fight_credit`; UAC restart
  (`window_panel.offer_admin`), installer shortcut "Run as administrator".
- rc12.4: `python tests/test_rc12_4.py` (m6TSP63T/r235802 elf, mG1RN30H/r235758 prince) — no party-aware order
  (party_bars = fight_end `finisher` only); no in-hunt reach cap (`drift_cap_px` / `reach_cap` gone): a range_walk =
  `RANGE_WALK_READS` 2 reads in a row >= `RANGE_WALK_STEPS` 1.9, vetoed when `minimap.walked_steps` < `combat.MM_STILL`,
  ends that fight + bans the box `DRIFT_SKIP_SEC`; a ring spot is hit by hand (`combat._hand_reach`); melee
  `MOVE_RANGE_MELEE` 8 (a saved 5 reads 8 once, `scan.move_range_rev`); melee walk home never gives up:
  `features/home_walk.Unstick` (3 clicks without ground / minimap / crown progress = stuck -> box in the way =
  `session._home_fight` "mob_block" (`targeting.next_points`, `state["home_fight"]` lifts out_of_range within
  `HOME_FIGHT_PX`), else turns +-45 / +-90 deg 2 clicks each, then a step back), `go_home_stuck` every 10 s, a
  cut walk goes on next beat (`state["go_home"]`, `_melee_home`); `leader_steps` event every 5 s.
- rc12.5: `python tests/test_rc12_5.py` (m6TSP63T/20261130_020425 elf, mG1RN30H/20261130_020417 + 021013 prince) —
  elf hand click only when the cursor read right before it is still the sword (`sword_gone` skip); move_range 0:
  `combat._brake` (`BRAKE_SEC` 0.3 after a click, minimap >= `BRAKE_STEPS` 0.3 / ground >= 1 = a walk -> click
  our own feet, ban `DRIFT_SKIP_SEC`, event `brake`), `exploration._anchor` (idle, odometry >= 1 step off the Start
  spot twice -> one exact click back); `tests/bow_range.py` (first-click px vs walked: no distance limit found);
  chat `data/chat/no_arrows.png` (not cut yet) -> `out_of_arrows`. Leader: `vision/party_screen` (crown over the
  leader's HP bar on screen, bar `BAR_DY` 137 px over the wizard, learned from minimap pairs) before the minimap
  crown; unseen after a read <= `NEAR_SNAP` 3 steps = 0 steps; else last position + odometry
  (`LeaderHome.update(odo=)`), else lost -> offset 0; `ARRIVE_STEPS` 2; home clicks as long as the way
  (`HOME_STOP_STEPS` 1 short, `HOME_MAX_STEPS` 8); `targeting.see_home` in the walk-home loop; E then W = there;
  a box inside move_range on the way home = `_home_fight("in_range")`.
- rc12.6: `python tests/test_rc12_6.py` (mSKCU724/20261130_093335 elf, mG1RN30H/20261130_113557 prince) — a ranged
  hand attack (`engage_ranged`, elf / wizard) is ONE click, then wait; again only `combat.RECLICK_SEC` 1 s later on a
  box that stayed within `SAME_SPOT_PX` (093335: 13-24 clicks a fight at 0.6 s = 23 walks); `_no_spell` never falls
  back to hold+drag melee; fight_end `melee` false for these classes; brake reads at `BRAKE_SEC` 0.15 and 0.3 s;
  `WALK_ON_ATTACK_N` 2 brakes in 60 s = `state["walk_on_attack"]` (no hand attack; removed in rc13.10.4). Anchor:
  minimap AND ground (`_spot_frame` vs now, `vision/drift`) >= `ANCHOR_STEPS` 1.5, click >= `ANCHOR_MIN_PX` 60,
  `ANCHOR_CLICKS` 2 per try, opposite direction = fail, `ANCHOR_FAILS` 3 = new anchor here (`anchor_fail` /
  `anchor_reset` events), wander `home_dist` = the anchor's odometry.
- rc12.7: `python tests/test_rc12_7.py` (mG1RN30H/20261201_011014 prince, m6TSP63T/20261201_011015 elf) — a wall /
  unreachable spot is banned `targeting.BAN_SEC` 15 s within `BAN_PX` 40, next to the character too (`targeting.ban`,
  `combat.BAN_OUTCOMES`; `session._in_range_box` / the unstick box list / `quick_next` / acquire skip it: 011014 picked
  one wall box 56 times in 11 s, 0 clicks). `idle_gap` ignores fights (`_busy_end`; a melee hold / one elf click sends
  no input for 10-20 s: every 011014 gap overlapped a fight) and ends when a beat engages. `loop_stall` event + log
  when a beat step (not engage / walk_home / wander / support) takes > `session.STALL_SEC` 2 s, with every step's s.
  detect_stats search fps is per mode over the minute (fight + search ~= 2/s): a low search fps = mostly fighting.
- rc13.4: `python tests/test_rc13_4.py` (elf m6TSP63T/20261202_005257: 6 of 11 fights no_damage_lock at 8 s, the
  dropped orc died 4 clicks later) — `LOCK_NO_DAMAGE_SEC` only for fights without a hand click (spells); an elf
  (`engage_ranged` bow) keeps the lock: kill / corpse, box gone `_gone_sec(keep=True)` + `rehover_last` None, out of
  reach, `_keep_lock(force=True)` (HP < lock_keep_hp + monster <= MELEE_DIST), `RANGED_CAP_BOW_SEC` 25;
  `NO_SWORD_LOCK_N` 6 hovers without the sword = `no_sword_lock` + ban `NO_SWORD_BAN_SEC` 5; event `lock_move`
  > `LOCK_MOVE_PX` 40; summary kills_per_min / fights_per_kill / lock_leave. Wizard keeps 12 s cap / 3 hovers.
- rc13.5: `python tests/test_rc13_5.py` (034542 knight / arrow, 190245 support shield simulated) + before -> after
  estimate `python tests/rc13_5_report.py` (runtime/hunt_metrics on events.jsonl: fight_time_pct, gaps_over_8s,
  gap_after_kill_avg_s, idle_with_boxes_s - also written to summary.json). `features/weapon.py`: sword c0e07830 /
  arrow c0c02018 (both kind attack, `AccountSettings.weapon_cursors`, Cursor tab rows attack_sword / attack_bow),
  5 mismatched attack hovers = `state["weapon_mismatch"]`; `party_bars.own_class` (class icon on our party row,
  data/class_icons) -> `state["class_suspect"]`. Melee = ONE click (`combat._hold_and_drag` clicks, never holds):
  again only past `RECLICK_MOVE_PX` 12 / `RECLICK_IDLE_SEC` 2 s without a sign (body motion at the lock, walking
  closer, a spell) / after a buff (`_reclick_now`); ranged `scan.attack_click_sec` 0 (default) = the same rule.
  `lock_keep_on` default = every class but the wizard (melee cap `MELEE_CAP_KEEP_SEC` 20, `NO_SWORD_KEEP_SEC`);
  detector FIGHT_FPS_KEEP only for reach melee. `targeting.NEAR_FIRST_PX` 150: nearest the character first, a melee
  guard always takes boxes that close; `guard_zone` = `scan.guard_px` (300 screen px) around the leader crown;
  `session._leader_return` (> move_range steps: walk back first, crown lost: stand), `_idle_reason` every 5 s, no
  idle ring / wander while `last_monsters` (not roam). Crown read on the minimap first. pull_mode off for an old
  config with home_mode leader (`scan.pull_rev`). Buffs in SECONDS (`BuffSkillSetting.duration_sec` /
  `repeat_sec` / `period()`), cleared at start, schedule anchored at the due time, `tick_fight` = one press a fight
  beat; support: target "self" = key only, a timed buff is booked at the key press (`_booked`, `buff_unconfirmed`),
  `RECAST_MIN_SEC` 10, `FAIL_PAUSE_N` 3 -> spell paused 60 s, `SupportMember.buffs` [icon, on, every_s].
- rc13.6: `python tests/test_rc13_6.py` (elf mSKCU724/20261202_203819 + 203905, 202835, 003555) — ONE click: never again
  because the lock moved (203819: 6 clicks / fight on a walking archer, 0 kills); again only after `combat.RECLICK_IDLE_SEC`
  3 s without a sign or "retarget" (a hover at the moved lock lost the attack cursor, then found it: `_sword_read`),
  event `reclick {why}`; a bow ignores scan.melee_max_sec (`RANGED_CAP_BOW_SEC` 25). `AccountSettings.weapon` bow / sword
  ("" = class default; Main tab) overrides the class style (`character` property, `weapon_kind()`; wizard: none).
  `party_bars.own_class` needs 0.75 + a 0.2 margin; `icon_fits` (the flask = wizard OR elf: 마도활 shows it) - the
  Main tab class is final. Reach: `scan.attack_range_px` (measured / typed in px on the Hunt tab) beats steps x 20;
  a range_walk / brake at >= `WALK_LEARN_SHARE` 60 % of it sets the reach in use to dist - 20 (always, floor 60 % - 20);
  a bow does not start unmeasured (`warn_need_range`). `targeting.far_first` (bow standing): within NEAR_FIRST_PX
  nearest first, then the FARTHEST in hand reach (`pick_order`, event `target_pick`). `range_probe.measure` goes far ->
  near (brake, next nearer); `watch_clicks` / `manual_result` = "measure by hand" (the player's own clicks: px, walked,
  attack; reach = farthest standing click). move_range 0 turns roam off at start; `hunt_maps.BLOCKED`
  fallen_blessed_v1 (orc_v1 on purple orcs) -> loads fallen_blessed + `map_blocked` red line.
- rc13.7: `python tests/test_rc13_7.py` (225134 elf 240 px: 26 lost at 241-252 px -> 0, idle with boxes 258 -> ~138 s;
  003555 / 090350 hand fights = one drag) - every hand attack, bow and sword, is ONE `combat._drag_to_chat`: attack
  cursor read, button down on the box, `DRAG_STEPS` moves over `DRAG_MOVE_SEC` to `scan.chat_drop_x/_y` (px at
  1280x960, Hunt tab "Điểm thả (chat)" + "Chọn điểm"), button up - the game attacks until it dies; never again on that
  lock (click pace / reclick / DRAG_OFFSET / `_keep_lock` gone). Death < 1 s (`_dead_after_drag`): `hover_probe`
  every `PROBE_SEC` 0.18 (mouse on the lock, no button, back to the drop; `probe_kind`: attack / corpse / ground x
  `PROBE_GROUND_N` 2 incl. the nearest box within 40 px / aim skipped), chat kill line, HUD EXP % change
  (`vision/exp_watch`, crop x 120-216 y 772-796, outcome `exp_tick` unless a probe still sees the attack cursor),
  box gone `BOX_GONE_SEC` 0.3 with no attack probe for `PROBE_ALIVE_SEC`. Keys after the drop need nothing
  (`cast_after_drop {key, ok}`); `InputController.press` lets a held button go first. Reach hysteresis
  (`targeting.REACH_PICK` 1.15 to pick, `REACH_KEEP` 1.35 to keep, `in_hand_reach(keep=)` / `out_of_range(keep=)`;
  none past a learned reach). Switch only on HP falling + nearer than `SWITCH_HURT_SHARE` 0.5 x the lock.
  `session.attacks()`: a wizard runs support only (no attack_idle). `session._reach_step`: 3 s no pick + boxes past
  the reach -> 2 steps toward the nearest if the leader crown stays within move_range. Detector search >= 416.
  record.max_frames < 100 = automatic. Summary next_target_ms p50/p90, death_signal_counts, drags_per_kill, fight_hz.
- rc13.8: `python tests/test_rc13_8.py` (20261203_024358 elf night / no minimap, 20261203_055832 knight bow) —
  a monster is never dropped alive: a `hover_probe` reading ground runs `combat._ground_check` (the near detector
  on a `REANCHOR_CROP` 320 crop at `REANCHOR_SIZE` 416 around the anchor -> the nearest box within `REANCHOR_PX`
  120 becomes the lock, event `reanchor`; the new anchor, the old one and `_ahead` (the lock's own direction) are
  probed), and "gone" needs ground on all of them, no box and `GONE_HOLD_SEC` 0.8 s (replay 055832: 40 -> 8 gone).
  A monster that hits us only takes the lock's place in the first half of `KILL_EXPECT_SEC` 8 s. Targets are
  ALWAYS nearest first (`targeting.far_first` gone, `pick_order` sorts by distance, event `target_pick {rule,
  rank}`); the miss cache is `MISS_RADIUS` 20 px and counts next to the character too; `_not_monster` drops boxes
  in the HUD column (`HUD_LEFT_PX` 130) and on the leader's crown (`CROWN_PX`) before any hover. The hand reach is
  the MEASURED px (`set_reach_px`; unmeasured = `BOW_REACH_PX` 260 / `SWORD_REACH_PX` 90, steps x 20 is gone) and a
  bow picks nothing past `BOW_PICK_MAX_PX` 300 (a lock is still kept to x REACH_KEEP); the Hunt tab turns orange
  when the steps convert to more than the measured px. `session._reach_step` refuses a box past
  `REACH_STEP_MAX_PX` 360 or `reach_in_use + REACH_STEP_SLACK_PX` 60 (055832: 20 steps toward 441-625 px). Leader:
  `LeaderHome.far()` (move_range + `FOLLOW_SLACK` 2 steps) drives `session._leader_return` for EVERY hand class,
  a fight gets `LEADER_ABORT_SEC` 2 s then ends as `leader_far`, events `leader_follow {dist, src, during_fight}`
  and `leader_stale` (the same reading for `STALE_SEC` 10 s while the odometry walked); `party_screen.PANEL_X`
  130 keeps the party panel's own crown out, `leader.point` is the crown on screen. Detector: no elf fight-rate
  cap, the whole frame at most `FULL_EVERY` 1 Hz in a fight (the crop in between), `night_size` lifts the fight
  and near crops to `NIGHT_MIN_SIZE` 416 at night (`is_night_frame` every `NIGHT_CHECK_SEC` 30), `detect_stats`
  carries fight_size / night / fight_hz / probe_interval_ms. `PROBE_SEC` 0.2 and the probe comes before the EXP
  grab. A hover that is no monster counts as `not_monster_<cursor>` and saves a negative hard case for orc_v5
  (`ctx.hard_case(negative=True)`, `hard_cases.NEG_MAX` 300 a hunt, no label line). Summary leader_follow_n /
  leader_dist_p50/p90 / leader_stale_s / near_first_pct / reanchors; `meta.minimap_off` + the UI line
  "Mở minimap để bám trưởng nhóm tốt hơn".
- rc13.9: `python tests/test_rc13_9.py` (units for 201446, which is not on the dev machine, + the 024358 / 055832
  before/after table) — a ranged hand fight leaves a living lock only by `combat.switch_rule`, checked every
  `SWITCH_CHECK_SEC` 1 s with the other box hover-confirmed (`_confirm_switch`): near_threat (a box <=
  `NEAR_THREAT_PX` 120 from us or the crown, lock > `NEAR_THREAT_LOCK_PX` 200), stall (lock > `STALL_FAR_PX` 180 at
  `STALL_FAR_SEC` 6 s or any at `STALL_ANY_SEC` 10 s, a box <= `STALL_SHARE` 0.6 x the lock), hit (`HealthFeature.hp_drop`
  >= `HIT_DROP_PCT` 10 in 2 s, a box <= `HIT_PX` 80); near_threat / stall block the old lock `SWITCH_BAN_SEC` 5;
  events `<why>_switch`, summary fights_over_8s / max_fight_s / switch_reasons. exp_tick is read before a probe
  "gone". (rc13.10 removed the 320 px bow sanity cap.) Leader:
  `LeaderHome.follow()` (far() or `moving` > 1 step/s past ARRIVE_STEPS, session._leader_return), odometry guess
  <= `ODO_MAX_SEC` 5 s. Ring RADII (70, 130); `session._missed_near` (HP falling, no box <= 150 px = hard case
  `missed_near`, no label, jsonl `crop`); `survival.MP_OUT_PCT` 10 for 30 s = `state["mp_out"]` red line + `mp_low`.
  meta `python`; build only with `.venv` (3.12) on DESKTOP-S9B3N7M, zip carries a BUILD file.
- rc13.10: `python tests/test_rc13_10.py` (m6TSP63T/20261203_225311 elf, measured by hand 487 px; 20261204_002259 elf
  night crowd: a 25.4 s cap standing still, MP 8-16/142) —
  Reach: no BOW_SANE_MAX_PX / BOW_PICK_MAX_PX; the reach = `scan.attack_range_px` (hand measure, else bow 260 / sword
  90) on the isometric `targeting.iso_dist` sqrt(dx^2 + (2 dy)^2); "measure by hand" saves px (iso) +
  `scan.attack_range_dxy`; orange "Đo tầm lại" only past `targeting.REMEASURE_PX` 700; search_range never cuts a hand
  reach of attack_steps > 1. A drag that walked = `combat.REACH_WALK_SHARE` 0.9 x d (under WALK_LEARN_SHARE 60 % of the
  set reach = no proof), a kill after a drag from farther = d up to the measure x `SHOT_RAISE_MAX` 1.2
  (`combat._reach_shot` from `_finish`), event `reach_learn {d, walked, new_reach}`.
  Standing still: `features/self_active.SelfActive` (grey ROI 70 x 90 over the character, change per beat;
  self-calibrated from the reads 0.5-1.5 s after a drag vs the low quartile, acts only once `calibrated()`);
  `combat._keep_attacking` after the drag: still `SELF_IDLE_SEC` 1.2 s or a crowd (`CLUSTER_N` 3 boxes within
  `CLUSTER_PX` 150 of us / the crown) `CLUSTER_CAP_SEC` 8 s = `_attack_refresh` (drag the lock again, else the nearest
  box with the attack cursor; event `attack_refresh {idle_s, dist, same_target, why}`); a crowd reanchors only
  within `CLUSTER_REANCHOR_PX` 40; fight_end `cluster`.
  MP: `features/mana.ok(ctx, page, key, typed)` before every spell key (attack, buff, heal, cure, support): cost =
  learned (`AccountSettings.spell_mp` "page:key", MP before - after, median) or the typed "MP cần" (`mp_need` on
  AttackSkillSetting / BuffSkillSetting / SupportSpell, UI boxes) - MP < cost + 2 = not pressed (`spell_wait_mp`
  1 / key / 30 s, red UI line `mana_wait`); MP not dropping `SETTLE_SEC` after a press = `spell_fail`, need = MP + 1,
  retried only when the HUD MP reaches it (`mana.settle` from check_death). The chat "MP 부족" line is not read.
  Wizard: `BuffFeature.enabled_keys` runs every enabled buff slot (the policy allow-list only feeds the modal);
  `support.tick` without a party panel still casts our own buffs (party buffs: `skill_skip no_target`);
  `session._skills_loaded` = event `skills_loaded` per installed skill (attack slots of a wizard: class_gate).
  Knight = tank (`features/tank.py`, sword only): candidates by `tank.order` (a box within THREAT_STEPS 2 of the crown
  / a member first, then the distance to the group, a tie by us); the rc13.9 switch rules run in melee too;
  `session._tank_pull`: no box within `scan.tank_guard_steps` 20 of the crown -> `tank.Pull` drags the nearest
  out to `scan.tank_pull_steps` 30 and walks back (aborts: HP < 50, a box near the group, leader moving, 6 s);
  events pull_start / pull_hit / pull_back / pull_abort; Hunt tab rows for a knight only.
  Speed: after the drag `track_current(wait=0)` (225311: fight_hz 2.0 / probe 457-489 ms = the 0.3 s detect wait
  every beat); `detector.FIGHT_FPS_GPU` 6 on DML (the game PC's config had detect_fps 1); detect_stats `fps_why`.
  Summary: self_active_pct, attack_refresh_n, cluster_fights, max_fight_s_cluster, spell_wait_mp_n, spell_fail_n,
  mp_low_s, pulls_n, pull_success_pct, group_threat_kills.
  Sword fighters (mG1RN30H/20261204_004836 + 010541_hunt_live, prince 길이): `targeting.tank()` = ANY sword
  (`weapon_kind() == "sword"`, not ranged), not only the knight; out_of_range = > `scan.tank_guard_steps` from the
  group centre (`targeting.leader_body()` = the crown + `LeaderHome.bar_dy`, the crown sits over the HP bar; else us);
  no range_walk / hold_walk stop / reach learning for a sword (`combat._sword_fighter`); a sword reach is at most
  `targeting.SWORD_MAX_PX` 120 (Hunt tab warns past it); self_active / attack_refresh run in the melee engage too.
  `LeaderHome.wanted()` for a sword with move_range 0 (was: never read the crown), `leash()` = move_range or
  MOVE_RANGE_MELEE; crown unseen -> no anchor walk past `exploration.ANCHOR_LEADER_MAX_STEPS` 5 (`anchor_skip`).
  CPU: detect_stats `detect_ms` + `load {detector_pct, bot_pct, probes, ring_probes}`; `ctx.state["cpu_pct"]` >
  `ring_probe.CPU_HIGH` 85 = ring sweeps every `COOLDOWN_BUSY` 6 s, inner circle only. Chat "마법 사용: 불가(MP 부족)" =
  `data/chat/no_mp.png` (002259 f_00016; it also scored 0.76 as magic_fail - the better template wins) ->
  `mana.chat_no_mp` (spell_fail reason chat_no_mp).
- rc13.10.1: `python tests/test_combat_e2e.py [a..h|smoke]` — the REAL `AccountSession.start()` + `_run()` against
  FakeGame (synthetic frames: noise ground that slides, magenta monsters, yellow crown, white EXP text; fake clock via
  `time.*` + every feature's `clock=` / `sleep=` default; cursor by mouse position; a press on a monster = the game
  attacks it, bow from its iso reach, sword next to it; walls; aggro). 8 scenarios x 120 fake s (+ general rules: no
  event > 20/s, <= 50 beats/s, a frame every second, never 3 s idle with a monster in reach, summary.json) and smoke
  replays of the frames of records_game/20261204_031912 / 052106 (real YOLOX + crown reader). `build.ps1` runs it
  first and stops on a failure (no other build path). Fixes: `session._leader_return` clicks (`_walk_home(follow=True)`
  skips the move_range 0 / home_ok gates) or sleeps `FOLLOW_IDLE_SEC` (031912 / 052106: `continue` without a sleep
  or a crown read = 126k decisions); a monster in reach is fought while the leader is within leash +
  `leader.FIGHT_SLACK` 4 (combat `_leader_far` too); `FOLLOW_BLOCK_CLICKS` 3 clicks without progress -> +-45 deg ->
  `follow_blocked` (pause 5/10/20/40 s, then held until the leader moved `FOLLOW_MOVED_STEPS` or `FOLLOW_HOLD_SEC`);
  `LeaderHome._one_track` (a read > `JUMP_STEPS` 4 off the last one within `JUMP_FRESH_SEC` waits for its repeat,
  event `leader_jump`); leader_return / leader_follow on a change or every 2 s; watchdog: `MIN_BEAT_SEC` (<= 50
  beats/s) + `Recorder.storm` (> `STORM_RATE` 20 of one event in a second -> `loop_stall {event, rate}`, sleep 1 s,
  branch off 5 s); `Recorder.snapshot` = summary.json every `SUMMARY_SEC` 60 (partial); `session._tank_pull` walked
  back with `self.input` (crashed every pull); support `skill_skip wait_mp` once per key / 30 s; Hunt tab
  "Tầm đang dùng: X px (đo tay / tự học / mặc định)".
- rc13.10.2: `python tests/test_rc13_10_2.py` + `tests/test_combat_e2e.py i` — 해적섬 on pirate_v0 (HuntMap
  `pirate_island` not trial, conf 0.3; 416 / 320 exports). Catalog `strict_names` (pirate_island) ->
  `targeting.name_gate` in `_not_target` AND in `combat._drag_to_chat` (every drag): a read name that is no listed
  monster (작은 상자 / 슬라임 / NPC) or an unread name while `state["safety_zone"]` (`vision/zone_label`: the blue
  "Safety zone" HUD label, `SAFETY_READS` 2 in a row) = spot banned `NAME_BAN_SEC` 30 s (`_name_bans`, kept through
  reset_misses), event name_reject {name, why}, fight_end `name_reject`; an unread name elsewhere is fought.
  ring_probe sweeps skip banned spots. label_tool starts on the zone's group class (pirate_mob), keys 1-7 = species;
  `eval_detection.py --mask-hud` drops labels on the painted-over HUD (default = old counting).
- rc13.10.3: no allow-list (an unread name is fought outside a Safety zone); `name_gate` also refuses a BLUE name
  (`party_bars.name_near`: another player / a member, 0 of 550 real monster hovers) -> name_reject `player_name`, and
  in a strict_names zone `_not_target` goes through name_gate first (30 s name ban). Red names / [..] titles are NOT
  checked (pink spell glow read red 6 / 507 hovers; no player sample). e2e `i3` (the harness no longer stubs
  name_near). Village names 늑대 (pen wolves, ATTACK cursor) / 돼지 / 도일의 개 = no_attack (224029). v0 stays the
  model (FP outside the village v0 7 / v1 8, TRAINING 6.13).
- rc13.10.4: `python tests/test_rc13_10_4.py` + `tests/test_combat_e2e.py j` (elf m6TSP63T/20261205_003436: 4-16 s
  standing with boxes up / down the screen at iso 586-756 > reach 559) — the hand reach is an ellipse
  (`targeting.reach_toward`): horizontal = the set / learned reach, vertical = `ctx.state["reach_v"]` (one hunt), before
  anything is learned `default_v` (a hand measure across, |2 dy| < `H_MEASURE_SHARE` 0.5 |dx| = the measure in SCREEN px,
  i.e. 2 x iso; no dxy saved = the old iso circle). `targeting.reach_dir` "v" / "h"; a standing kill / walk up or down
  learns only the vertical (`combat._dir_learn`, <= 2 x the set reach, floor 60 % - 20). Probe: idle >= `PROBE_IDLE_SEC`
  1.5 s, the nearest box within `PROBE_SHARE` 1.4 x the reach toward it is taken (`_reach_probe`, live `PROBE_TTL` 8 s,
  counts as in reach), dragged `combat.PROBE_STAND_SEC` 1.5 s without a walk = that axis grows to d; event reach_probe
  {d, dir, walked, new_reach}. Every walk (range_walk / brake / probe, d >= 60 % of the set reach) = that axis 0.9 x d
  and `combat._dir_ban`: no hand shot at or past d that way for `DIR_BAN_SEC` 60 s (`ctx.state["dir_ban"]`,
  `targeting.dir_banned`, event dir_ban). The rc12.6 `walk_on_attack` rule is GONE (the hand attack never stops;
  e2e `j3`: 2 brakes in 11 s at move_range 0, kills go on). `session._reach_step`: idle
  `REACH_STEP_IDLE` 2 s, leader <= move_range + `REACH_STEP_LEASH` 3 steps after it, iso <= reach toward + 60 (the
  360 px screen cap is gone). Summary `next_target_slow {n, why: out_of_range / missed / no_box}` (kill_next > 3 s).
  003436 estimate: p90 8.8 -> 6.7 s, the 4 waits left are no box / a failed fight (not reach).
- rc13.11: `python tests/test_rc13_11.py` + `tests/test_combat_e2e.py h2 h3` (wizard m7AJBUJV: 19 heals, 0 buffs) —
  Support tab = skill rows (`SupportSpell`: on, icon or typed name, page, key - none = red "no key", never on -, target
  self / party / both, `repeat_sec` "every" (0 = by HP), `hp_below`, `mp_stop_pct`, `mp_need`; ↑↓ = buff priority, +/✕)
  and per member (`SupportMember.buffs` [icon, every_s, hp_below], 0 = the row's; "+ add buff" offers only party / both
  rows: `support_panel.member_skill_choices`; a member with a list gets only those timed skills, by-HP skills reach
  every member). `SupportSettings.version` 2: a v1 config is migrated on load (`migrate_support_v1`: heal -> every 0 /
  HP < old heal_pct / MP stop 0, buff -> every repeat|duration|120 / MP stop = old mp_low_pct; `.migrated` notes ->
  session_log + green UI line). `support.plan`: a heal first only under `danger_pct` 50; else a buff that waited
  `BUFF_WAIT_SEC` 5 s or `HEAL_RUN_MAX` 3 heals in a row = the buff; `MIN_GAP_SEC` 0.6 between presses; skill_skip
  {key, reason heal_first / mp_low / member_absent / wait_mp / no_key} once per key / `SKIP_LOG_SEC`; support_cast
  {key, skill, target, hp_before, mp_before, ok}; `ctx.state["support_status"]` = the tab's status lines. Summary
  support_casts (skill>target) / support_heals / support_buffs / skill_skip; event window_resize at start. e2e harness:
  FakeGame.party (fake party panel, key arms the cast cursor, a click on a row casts), `tick_fn` hook.
- rc13.11.1: `python tests/test_rc13_11_1.py` (build.ps1 runs it after the e2e; wizard m7AJBUJV/20261205_035730: 0
  heals in 40 s, winged_helm learned 318 of MP ~318 won every buff turn) — a spell the MP does not pay for waits ALONE:
  `mana.can_pay` (read-only) filters it out of `support.plan` (skill_skip wait_mp, its wait does not count for
  BUFF_WAIT_SEC), plan returns every candidate in order and `tick` takes the next when `cast` returns None (MP);
  `combat._pick_skill` / `BuffFeature.tick_fight` skip to the next slot. `mana`: typed "MP cần" beats the learned
  cost, a drop > `DROP_MAX_SHARE` 0.6 x max (or > max - 5) is no sample (`spell_mp_bad_sample`), a saved cost >= max
  MP = `spell_mp_reset`, need after a fail <= max MP, `mana.failed()` -> a support buff booked WITHOUT proof whose
  press failed is due again `support.RETRY_SEC` 20 s (`buff_retry`, counts toward FAIL_PAUSE_N; fails reset only on proof).
  `AccountSettings.support_keys()`: the old Buff tab never presses a Support row's (page, key) (skills_loaded
  reason `support_owns_key`, red line on the Support tab). Members: `REGISTER_READS` 10 over `REGISTER_SEC` 5 s, never
  a sig under `SIG_MEMBER_PX` 40 px, none past `MAX_UNNAMED` 8; "Dọn thành viên" (`clean_members`), absent > 60 s with
  own buffs = red line (`state["support_absent"]`). Table column "MP đã học" + ⟲ clears it. skill_skip heal_first /
  buff_first / blocked_by {by}; summary `support_due_not_cast_s`.
- rc13.11.2: `python tests/test_rc13_11_2.py` + `tests/test_combat_e2e.py k` (bow prince mG1RN30H/20261205_033835 t 139-195:
  a lizard with no box 20-110 px from us, 26 rings, 3 ring_hit, 0 clicks) — a ring hit within NEAR_NOW_PX or on an
  hp_falling sweep is dragged on THAT read (`state["ring_now"]`, `combat._ring_pre`, `_drag_to_chat(cursor=)` skips the
  re-read); a ring spot that reads ground = `combat._ring_chase` (8 dirs x `RING_FOLLOW_RADII` 30 / 55 around it, one read
  each, drag there, `RING_FOLLOW_MAX` 3 a fight, event ring_follow) before ring_gone. hp_falling with no box within
  `session.MISSED_NEAR_PX` = `ring.ready(urgent)` `COOLDOWN_HURT` 1 s; points NEAR_POINTS, `FEET_POINTS` (dx -40..60, dy
  10..70), `HURT_RADII` 35 / 70 / 130 (busy CPU: 35 / 70), a sweep reads `SWEEP_MAX_SEC` 1 s and the next one goes on
  (`_resume`); points within NEAR_NOW_PX are never skipped / banned while hit. Summary hurt_no_target_s /
  ring_hit_no_click. Weapon: detector reach / bow fight size by `weapon_kind()` (not the class), Main tab line
  "Nhân vật đang cầm X, đổi ô Vũ khí sang X" (weapon_mismatch, both ways when the box is set), yellow
  `warn_measure_hand` for a bow without `attack_range_dxy`, `warn_in_place_no_skill` only for the wizard. Unproven
  support buffs booked per (member, icon) (`BOOK_FRESH_SEC`); old Buff tab: an icon-less press whose MP did not drop =
  due again `buff.RETRY_SEC` 20 s (`RETRY_MAX` 3); `mana.failed(ctx, slots)`.
- rc13.11.3: `python tests/test_rc13_11_3.py` (wizard m7AJBUJV/20261205_221638: "ray_sword" F1:F6 was really haste,
  26 fails at MP 319/319; an rc13.2 build on the same config path rewrote the Support table) — a Support row is
  (page, key) (`SupportSpell.slot`): timers / pauses / member entries by slot, `name` = free text, "Loại"
  (`SUPPORT_KINDS` heal / self / party / both = role + target, saved role), `icon` = optional picture ("📷" =
  `buff_column.new_icon` -> `support.CAPTURE_DIR`); proof = the slot's own pre-press crop going dark (`support._ref`),
  HP up, or the MP drop. `mana` reason `no_effect` (no drop while MP >= cost + MARGIN, or a full bar with no cost): no
  need, retry min(every, `NO_EFFECT_RETRY_SEC` 60), never paused, `NO_EFFECT_WARN` 3 = yellow line; a full bar never
  waits. Config v3 (`_support_v3`: old picture name -> name, no picture), v1 rows with no time = OFF + red line;
  `ConfigStore` keeps `<config>.support.json` and restores it when the main file's table is older (written by an older
  build). Tab: "Lần cuối" (`state["support_last"]`), "Đồng đội trong tầm n/m" (`state["support_party"]`).
- rc13.11.4: `python tests/test_rc13_11_4.py` (wizard m7AJBUJV/20261205_233747 + 233032) — a party / both buff row with
  a time = ONE clock (`support._rounds[slot]`): due -> a round over every eligible member in range (own lists filter,
  "both" adds us), back to back (heals first only under danger_pct), the clock from the round's start; grey / MP-stopped
  members are owed (one press when possible, `buff_owed_cast`, cleared by the next round); a failed member is retried
  alone (RETRY_SEC / min(every, 60)); events `buff_round`, summary `buff_rounds`, tab "Lần cuối" = round text
  (`state["support_round"]`). Kind `self_click` (key + click row 1); a "self" press that shows the target cursor =
  right click, `spell_fail needs_target`, yellow line, no press loop. `mana.NO_EFFECT_MP_SHARE` 0.5: no known cost
  and MP >= 50 % with no drop = no_effect.
- rc13.11.5: `python tests/test_rc13_11_5.py` + `tests/test_combat_e2e.py l` (wizard m7AJBUJV/20261206_001308: from 230 s
  no spell went out at MP 319/319, no picker cursor, 14 target_fail on row 2, heal spell_paused x 4) - a "dead" press (no
  picker cursor for a target spell, no countdown / icon / HP rise, no MP drop `mana.SETTLE_SEC` after the key) is never the
  spell's / member's fault (no fail count / pause / timer / mana settle; `RECAST_MIN_SEC` still guards it), event
  spell_dead; `support.INPUT_LOST_N` 2 in a row = input_lost: one `LADDER` step per retry press (heals first) - a window
  to the front + click our party row, b hotbar page again, c `CHAT_KEY` Enter (undone if it did not help; ESC is never
  sent), d right click on the panel, e the row's order flipped (`_flip`), then every `LOST_RETRY_SEC` 5 s + event
  input_lost {step f} + `state["support_input_lost"]` (red line `warn_input_lost`); event input_recover {step, seconds}.
  A target_fail never pauses the spell (member rests FAIL_SKIP_SEC); a round member that failed is retried after
  `OWED_BACKOFF` 5/10/20/40/60 s (`_tries`, tab "lần thử k"), clicked at `NAME_DX` middle / left / right, owed "far"
  after `FAR_TRIES` when fewer bars stand on screen than members in range. One round seat = one member (a name matched to
  2 saved members gave targets [1, 2, 2, 3, 4]). Pictures `Recorder.snap` (outside the frame cap; recording off =
  records/support_snaps/), max `MAX_SNAPS` 200: first fail of a slot, every input_lost, every buff_round. Summary
  `input_lost {n, total_s, recovered_by}`, `buff_round_done_pct` (debts paid count), `owed_open_at_end`. The yellow
  selection frame does not change a row's HP / name picture (mage_video seg 17/18).
- rc13.11.6: `python tests/test_rc13_11_6.py` + e2e `l` — input_lost only for dead presses in a row on 2+ slots
  (`why` slots) or `INPUT_LOST_N` in a row of a slot that went out this run (`_ok_slots`, `why` was_ok); a slot never ok
  this run that is dead = its own no_effect (`_no_effect_dead`: `_paused` min(every, 60 s), yellow after 3, no ladder;
  lifted when input_lost starts). One ladder step per `LOST_RETRY_SEC` 5 s; between steps the slots not dead yet press,
  one going out = input_recover `other_ok`. Step c = `_close_chat`: `vision/chat_input.ChatInput` (input line
  x 250-700 y 932-958; the CLOSED line is learned on proven casts every `CHAT_LEARN_SEC`, no real open-box frame exists)
  closed / unsure = no Enter, empty = Enter, still open = `state["support_chat_stuck"]` red line, no repeat;
  `CHAT_EVERY_SEC` 60. rc13.11.7: a typed line is never touched (no ctrl+a / backspace / Enter): event chat_has_text,
  `state["support_chat_text"]` red line, the ladder goes on to d / e; Enter only when a re-read `CHAT_SETTLE` later
  still says empty (`test_reread_before_enter`).
  build.ps1 stops when the build name is already in dist (any date) - raise `lineage_auto.BUILD` for every rebuild.
- rc13.11.8: `python tests/test_rc13_11_8.py` (wizard m7AJBUJV/20261206_052929: a poisoned member's GREEN bar dropped the
  row 30 s; bow prince mG1RN30H/20261206_034115: 15 skips at 296-348 px, 6 hit_switch ping-pong) — A1 `party_bars.read_panel`
  reads a bar's fill whatever its colour (solid block + dark track; yellow dialog text is no row), row `status`
  "" / "poison" (H 36-95) / "h<hue>", event member_status, count poisoned_s, `party_row_lost` event + picture; Loại
  "cure" (`SupportSpell.role` cure, Giải độc): key + name click on a poisoned row every `support.CURE_RETRY_SEC` 3 s.
  A2: no return_page between presses (`RETURN_IDLE_SEC` 2 s idle), heal confirm polled (`CONFIRM_POLL` 0.1 <= 0.8 s),
  `COOLDOWN_POLL` 0.05, no MIN_GAP when the countdown is read, HP falling 2 reads = limit + 10, `idle_sleep()` 0.05
  while a member is under its limit, an unhealed member first above danger; heal event `latency_ms`, summary
  heal_latency_ms / heal_gap_s / hp_under_limit_s / poisoned_s. B1: a bow WITHOUT `attack_range_dxy` = sector reach
  in SCREEN px (`targeting.sector_reach`: max of ellipse 440 x 300, `SECTOR_DEFAULT` = max kill px per 8 sectors from
  `python tests/eval_bow_reach.py`, learned `scan.reach_sectors`; cap ellipse 560 x 380), no pick margin, keep x
  1.17; `combat._sector_learn` (standing kill / probe, event reach_sector) / `_sector_walk` (`state["sector_cap"]`
  0.9 x d this hunt). The old tests run with `test_attack_range` patching `targeting.sector_mode` off (measured reach)
  and `scan.drag_fast` False. B2: `targeting.pick_order` / candidates by `pick_group` (0 within `NEAR_GROUP_PX` 120,
  1 `approaching` over the last 3 detections, 2 the rest), nearest first in each; switch_rule near_threat for any
  lock past 120 px. B3: hit only for a box `HIT_CLOSER_SHARE` 40 % nearer when the lock is within 150 px (or held >
  melee cap), hit / near_threat at most one per `HIT_SWITCH_GAP_SEC` 6 s (near_threat while hurt: always), never
  back to a lock left within `HIT_BACK_SEC` 8 s (melee closer switch too); summary switch_per_kill. B4: session.start
  drops `state["death"]`. B5: `scan.drag_fast` (Hunt tab, default on: 3 moves / 40 ms), a lock the probe / quick_next
  proved under `combat.CONFIRM_FRESH_SEC` 1 s is dragged at once (no cursor / name re-read; ranged engage before the
  detect wait), `targeting.HOVER_READS_MAX` 2, detector search `SEARCH_FPS_FAST` 5/s under `FAST_CPU_MAX` 60 % and
  `kick()` after a fight; event engage_phase {detect_ms, probe_ms, drag_ms, engage_ms, switch_ms, via}, summary
  engage_ms / switch_ms / engage_phase_ms.
- rc13.11.9: `python tests/test_rc13_11_9.py` + `tests/test_combat_e2e.py m` (bow prince mG1RN30H/20261206_155800: 47 kills /
  574 s, near_first 44 %, 14 near_threat after 1.1-13.3 s on a far lock, F5 -> next drag 1.3-9.3 s) — A1 a box within
  `targeting.NEAR_GROUP_PX` that reads no attack cursor on its centre is hovered on `NEAR_SPOTS` (up its body) in
  `probe`; a bow lock past `combat.NEAR_THREAT_PX` runs `_near_scan` every `NEAR_SCAN_SEC` 0.5 (newest boxes + one
  `_crop_detect` around us, hovered on HOVER_SPOTS) and a ring of `NEAR_RING_N` 8 at `NEAR_RING_RADII` 50/90 every
  `NEAR_RING_SEC` 1.5 -> near_threat at once (event near_scan, summary near_missed_s); ring_probe `COOLDOWN_HURT` 0.7.
  A2 any key in a fight (`_sync_hold` -> `_recast`) = the lock dragged again before the beat's sleep (event recast_drag
  {key, ms}). A3 a bow lock out of the keep reach on `OUT_REACH_READS` 2 detections (or out_of_range keep) =
  `_out_of_reach`: our feet clicked, event out_of_reach_drop, preselect_next. A4 a lock left alive by a switch / drop =
  `targeting.wound` (`state["wounded"]`, `WOUNDED_SEC` 20, `WOUNDED_PX` 80), pick_group 0.5 (after near, before
  coming), event resume_wounded, count abandoned_unkilled; near_threat no longer blocks the old lock. A5 event
  no_attack_gap {s, why cast / out_of_range / pick / probe} (`GAP_SEC` 0.8, self_active calibrated), summary
  no_attack_gaps. B1 engage_phase wait_ms + pick_ms + hover_ms + settle_ms + drag_ms = engage_ms (last_phase
  start_t / end_t). B2 `_far_stall`: bow lock >= `FAR_STALL_PX` 250 without coming `FAR_STALL_APPROACH_PX` nearer for
  `FAR_STALL_SEC` 4 = outcome far_stall, ban 10 s, 2 in one sector = sector_cap x 0.95. B3 attack_refresh
  `refresh_gap_ms`, fight_end `mob` (summary kill_s_by_mob). B4 a bow reads the cursor before every press (no fresh
  skip). B5 HP < `survival.LOW_HURT_PCT` 50 and falling: an HP potion whatever its % + switch_rule without the pause
  (`melee_max` 0); event danger_trace {trace [s, hp, nearest px, boxes] 30 s}. B6 `detector.FAST_CPU_MAX` 50.
- rc13.11.10: `python tests/test_rc13_11_10.py` (build.ps1 runs it; bow prince mG1RN30H/20261206_174840 rc13.11.8 / 180121
  rc13.11.9, json only) — A box within `targeting.NEAR_FOOT_PX` 70 that reads no attack cursor on its centre is hovered on
  `_foot_spots` (the side AWAY from us: outer edge, sides, then up its body, <= `FOOT_SPOTS_N` 6, never on our sprite); still
  none while `state["hp_falling"]` = `force_drag` on the outer edge (`combat._drag_to_chat` drags without the attack cursor,
  event force_drag / foot_force); foot spots are never cached as misses nor saved as negative hard cases. Next target:
  `combat._plan_tick` hovers the next `PLAN_N` 2 candidates (pick_order) one read each every `PLAN_HOVER_SEC` 0.3 while the
  dragged lock is shot -> `targeting.plan`; `_finish` sets `targeting.queue_after`; `quick_next` then takes a point proven
  under `PLAN_FRESH_SEC` 1 s (plan or the switch hover) with no hover, else hovers the newest detection's boxes when it is
  under `QUEUE_FRAME_SEC` 0.3 s old (<= `QUEUE_HOVERS` 2); events plan_ready {n, top_dist, confirmed_age_ms} /
  queue_hit {via plan / hover} / queue_miss, summary queue_hit_pct / queue_via_plan / switch_ms_p90. `SELF_IDLE_SEC` 0.6
  + `SELF_STILL_READS` 2 still reads = attack_refresh (summary refresh_gap_p90_ms). `switch_rule(coming=, recent=)`:
  a box `approaching` (track_current now feeds note_snap) `APPROACH_CLOSER_SHARE` 30 % nearer than a lock past 120 px =
  "approach" (event approach_switch, the old lock wounded, not taken back `APPROACH_BACK_SEC` 3 s unless the nearest box);
  a box within NEAR_THREAT_PX of US is near_threat even when quiet (the crown's threats keep the quiet);
  `SWITCH_CHECK_SEC` 0.5. `Recorder.snapshot` writes the hunt metrics too (180121's partial summary had none).
  CursorWatch (`winapi/hotkeys`): anchor only `CURSOR_QUIET` 0.4 s after the bot's last move AND 2 reads
  `CURSOR_STILL_SEC` 0.05 apart at one spot; stop at >= `CURSOR_DRIFT` 120 px or 2 drifts >= `CURSOR_NUDGE` 40 px within
  1 s; one nudge re-anchors + `[HOTKEY] cursor_drift_ignored d= anchor=` (G1RN30H 06/12: 46 stops at 41-79 px by the chat
  drop). `python tests/test_remote_stop.py` (Windows).
- rc13.11.11: `python tests/test_rc13_11_11.py` (build.ps1 runs it; G1RN30H 06/12: main.exe died twice inside the NVIDIA
  driver nvwgf2umx_cfg.dll 387.92 / 2017 while DirectML ran; bow prince mG1RN30H/20261206_211703_hunt with frames) — A:
  `runtime/detect_proc` (provider auto / gpu + a DirectML onnxruntime = YOLOX in a CHILD process, `yolox_mobs.REMOTE`:
  ensure_session returns a proxy, detect / detect_near go over a pipe; a dead / hung child (`CALL_TIMEOUT` 5 s) =
  `DetectorDown` for that call, event detector_crash {exit_code, n, cpu_fallback}, restart on a thread (~1 s);
  `CPU_AFTER` 2 crashes in `CRASH_WINDOW` 600 s = the child on the CPU for the rest of the hunt, `DetectorThread._to_cpu`,
  orange `warn_detector_cpu`); `runtime/crash_guard` (`running.flag` next to the config, removed by `clean_exit` in
  `ui.main_window.run` -> a start with the flag = log previous_crash + orange `warn_previous_crash`; faulthandler ->
  `crash_<stamp>.txt`; `gpu_info` from WMI via PowerShell, NVIDIA driver dated before 2021 = orange `warn_gpu_driver`);
  main.py `multiprocessing.freeze_support()`; the "Detect on" box moved to the Data tab (record_panel). B1: the attack
  cursor shows on players - `targeting.on_player` (within `PLAYER_PX` 45 of a player's HP bar + head: the leader's crown / a
  member's bar down `PLAYER_HEAD_PX` 55 - the legs stay targets, `party_bars.members` read for every class into `_players`; a player whose feet are within
  `PLAYER_ON_US_PX` 60 of ours is ignored) in `_not_monster`, `_not_target`, foot / near spots, the near ring / boxes,
  ring_probe sweeps, ring_follow, the ranged lock follow and every `combat._drag_to_chat` (event player_skip). B2:
  `targeting.approaching` matches within `APPROACH_MATCH_PX` 60 over 2 detections. B3: no bow `_reach_probe` in sector
  mode (211703 t 170: a 506 px probe walked). B4: attack_refresh at `SELF_IDLE_EARLY_SEC` 0.45 s with 2 still reads, or
  0.6 s with one.
- rc13.11.12: `python tests/test_rc13_11_12.py` (build.ps1 runs it; user screenshot: prince Buff tab = a fixed catalog
  list, 3 skills "Đang phát triển", MP 8/123, hard cases 2000/2000) — the Buff tab of `ui/skill_setup_modal` is the user's
  rows (`BuffSkillSetting` name / kind self|self_click / when always|fight|idle / mp_stop_pct, `active` = enabled + name or
  skill_id; the class skills are name suggestions, picking one keeps skill_id = icon proof, else MP drop). Still ONE row per
  F-key (`buff_skills` keyed by it; shortcut, warn_buff_same_fkey). Old configs keep page / key / time; a non-wizard row
  without the box gets `BUFF_MP_STOP_HAND` 30 %. `BuffFeature`: due rows longest overdue first, `when` per tick / tick_fight,
  `mp_stop` skip, `queued {waited_s}` skip, buff_cast `due_wait_s`, self_click = key + our party row, a key-only press that
  shows the picker = right click + spell_fail needs_target (`state["buff_needs_target"]`). Wizard with support on
  (`AccountSettings.buffs_in_support`): BuffFeature presses nothing, `SupportFeature.table()` adds the Buff tab rows (same
  slot = one row, shorter time, `state["skill_dup_slots"]` yellow line), own buffs by overdue then round rows, skill_skip
  queued. Summary `skill_due_wait_s {slot: p50, max, n}`. Data tab "Xuất & dọn" = `hard_cases.export_and_clean` (zip,
  testzip, delete exactly what was zipped; disabled while hunting).
- rc13.11.13: `python tests/test_rc13_11_13.py` + `tests/test_combat_e2e.py n` (build.ps1 runs both; wizard new_4_ps: the heal key
  F1:F5 saved as a party buff every 1300 s) — a saved Support role is never changed (`_support_v3`), heal / cure rows have
  no clock, `SupportSpell.conflict` (buff + every + HP < 100) = yellow row + Start line `warn_support_conflict` + event
  config_warn; the tab locks "every" for a heal and "HP <" for a buff. A poisoned member is healed under its limit +
  `support.POISON_BONUS` 15, before the buffs (`HEAL_RUN_MAX` still gives them a turn); a poisoned (green) name keeps its
  picture (`party_bars._name_mask(poison=)`); the cure's CURE_RETRY_SEC runs from the key press. Summary heal_idle_s /
  heal_casts / member_grey_low_s, event heal_blocked_grey; hover_confirm_rate / hover_not_monster no longer count the
  fight's hover_probe. Catalog pirate_island: 14 monsters (멧돼지 used to read as the no_attack 돼지); pirate_v3 =
  TRAINING 6.13, waiting for the manual review.
- rc13.11.14: `python tests/test_rc13_11_14.py` (build.ps1 runs it, plus smoke_test + test_ui after the e2e) — names at the client's own
  1280 px: `names/<zone>/<class>_1280.png` (`NameReader.match_native`, built by `tests/build_name_templates.py <zone> --native
  <class> <crops>`) read 매드 / 하이 / 헤비 리자드맨 by the first word, a longer name (맘보토끼졸개) over its start; too close =
  the zone's group "pirate_mob". Model variant `pirate_island_v3` (TRAINING 6.13; v0 stayed the default until rc13.11.16);
  `export_dataset` drops boxes on the painted-over HUD.
- rc13.11.15: `python tests/test_rc13_11_15.py` + `tests/test_combat_e2e.py o` (build.ps1 runs both; elf 20261207_101410_hunt / new_8_pc03,
  both on 해적섬) — CPU: not the pirate map (pirate 21 % / fallen_blessed 20 % on the same frames); 101410 and new_6_ct read
  115-172 % on one PC only. `vision/__init__` cv2.setNumThreads(1), `name_reader._best` matches only where text is (same results,
  half the time), the Interception ESC loop sleeps when its wait fails at once, detect_stats `load.threads` (CPU % per Python
  thread + "native") + `cpu_why`. `detector._cpu_guard(cpu, det)` cuts the rates only when the detector is >= `DETECT_SHARE`
  50 % of the CPU, else event cpu_high; no CPU rule slows a GPU detector; night on a GPU = 640 if the median is <=
  `NIGHT_640_MS` 40. Orange `warn_detect_low` (input_size / detect_fps under the default). Members: `on_player` column
  `MEMBER_COL_PX` 22 (leader `PLAYER_PX` 30); attack cursor + a monster name of >= `NAME_PROOF_LEN` 3 syllables is fought even
  inside it (곰 / 늑대 are read out of scenery), else a short miss, no ban; summary near_reject_member_n. Village animals
  (catalog `"village": true`) refused in a Safety zone only. Bow: no foot_force / force_drag, no reach_step, no anchor walk within
  the reach; summary self_walk_s. Support: every member its own buff clock by NAME (`_rounds[slot]["done"]`, kept through row
  moves and rounds; a new round takes clocks up within `ROUND_SYNC_SEC` 10), `_seat_now` re-reads the row before the click,
  `SupportMember.only` = "buff only ticked" (heals reach all), member x buff table `state["support_members"]`; a wizard that
  does not lead follows the crown (`session._support_follow`); `looks_wizard` is gone. pirate_v4 data: docs/TRAINING.md 6.13.
- rc13.11.16: pirate_v4 is the 해적섬 default (variants `pirate_island_v0` / `pirate_island_v3`; TRAINING 6.13); `label_tool --review`
  also shows todo frames without a split (`review_names`, `assign_split`; `python tests/test_monsters.py`).
- rc13.11.17: `python tests/test_rc13_11_17.py` + `tests/test_combat_e2e.py p` (build.ps1 runs both + test_24h; wizard
  mLQC72HT/rc131116_1208: 5 members ticked "buff only", F1:F12 never pressed) — names: `party_bars._name_mask` keeps the
  letters only (name colour + black outline, `_letters`), `sig_similarity` = the WORST letter (`SIG_SAME` 0.7; real
  frames: one member >= 0.87, two <= 0.41). Pictures saved by older builds hold the scene: `in_old_sig` ->
  `support._old_pictures` / `_merge` replace and merge them on the first reads (8 entries -> 5 people; event
  member_merge). `_only_watch` = buff_only_no_match + orange line, skill_skip not_in_only_list once a round,
  `state["support_match"]` = the "Khớp với" column. Town (`survival._should_return` / `_go_town`): the scroll before
  any heal, first low read while hurt, 2 reads in `LOW_KEEP_SEC`, or 2 falls that would pass the threshold in 2 s;
  checked by `_arrived` (dark / Safety zone / map name / `vision/scene.changed` < 0.63), 3 presses (`TOWN_WAITS`), else
  town_failed (red line) = heal on, scroll again after `TOWN_AGAIN_SEC`; `_check_scroll` at Start; summary town_press_n /
  town_ok / town_fail. The frame cap stops only the pictures: events / summary run to the end of the hunt.
- rc13.11.18: `python tests/test_rc13_11_18.py` (mG1RN30H 00:04: town at 68 % with "under 40 %") — the early return
  (nothing left to heal with in danger / the 2 s forecast) only under return_pct + `EARLY_OVER_PCT` 20 (and 80), Heal tab
  box `HealthSettings.return_early`; `_no_heal_left` also asks `mana.can_pay` and skips empty potion slots; every return =
  `state["town_reason"]` {reason under_limit / emergency_no_heal / predicted, hp, mp, limit} (log, status line, event
  town_press, summary town_reason); `NO_HEAL_SEC` 10 s without a way to heal = orange `warn_no_heal`.
- rc13.11.19: `python tests/test_combat_e2e.py q` (wizard mLQC72HT/rc131116_1208/upd_2247: heal < 80 % = danger 80 %, F12 reached one
  of 4 ticked members) — while a member needs a heal ONE buff goes between two heals (`support.plan`, never two buffs
  in a row) once it waited `SupportSettings.buff_between_sec` (Support tab box, 5, 0 = never); under danger_pct / poison
  at most one per that many s, above it after every heal or `HEAL_RUN_MAX` (BUFF_WAIT_SEC is gone). Never a fixed HP % nor
  advice about the user's heal limits. Member table "owed, waited s" (`rd["since"]`), an unfinished round is logged at stop
  (buff_round reason stop); summary buff_round_s {p50, max, n} / buff_interleave_n.
- rc13.11.20: `python tests/test_rc13_11_20.py` + `tests/test_combat_e2e.py f2 g r r2 r3` (build.ps1 runs both) - the melee pull
  trip `features/pull_trip.py` (sword only, `scan.melee_pull`, default = the old `tank_pull`; off = no pull at all: tank.Pull
  and the lure trip are no longer called). Guard = `pull_r_px` R around the leader's feet + NEAR_FIRST_PX of us
  (targeting.out_of_range); the ring clean `pull_wait_sec` T (`session._tank_pull`, `_pull_clean_t`, HP >= pull_abort_hp)
  -> `Planner.choose` (the most boxes seen within `BOX_CONE_DEG` 30 of a direction first - the trip then ends
  `BOX_PAST_STEPS` 2 past the farthest, `Planner.reach`; e2e f2 -, else never toward the leader, `max_steps` = the whole S on the leader's screen + its crown on ours:
  VIEW_HALF_W 480 / VIEW_DOWN 230 / VIEW_UP 340, minimap-clear, fewer bad trips, exploration score) -> `Trip.run`: out
  straight (clicks kept off boxes, boxes on the way = pull_skip_mob), `pull_steps` S iso steps (hypot(dx, 2 dy) / 20 px,
  session `walked` = drift.screen_shift, else the minimap), at S one drag per box within R (`HIT_SEC` 0.9) until min(follow,
  hits) >= `pull_mobs` M or `pull_far_sec` K, back to R px of the leader (the minimap crown direction off screen), stuck
  (2 clicks < 0.5 step) = +-45 / +-90 / back ladder. Aborts hp / timeout (`lure_max_sec`) / leader (lost, moving) / guard
  (a box in the leader's ring). Events pull_settings / wait / out / skip_mob / far / hit / follow / back {why, detail} /
  stuck / detour / home / clamped / trip; summary `pull_trips` {on, n, mobs_avg, s_p50/p90, enough_pct, stuck, freed, empty,
  why}. Hunt tab box "Kéo quái (cận chiến)" (PULL_FIELDS, sword only); the lure / tank pull rows left the UI.
- rc13.11.21: `python tests/test_rc13_11_21.py` + `tests/test_combat_e2e.py s s2 s3` (build.ps1 runs both) - party panel:
  no row cap (`party_bars.max_rows`: rows down to `PANEL_BOTTOM` 730 = 9 at 1280x960, a row = the dark class icon box
  `ICON_DARK_V` + a bar), the last row holding a member = `rows_hidden` -> `state["party_rows_hidden"]`, event
  party_rows_hidden, orange Support tab line; names: `NAME_BOX` x 80-330 (`OLD_NAME_W` 126 pictures read back padded,
  `_sig_w` by the hex length), a later part of the name only within `NAME_GAP` 22 and syllable-sized (`PART_H` /
  `PART_PX`, scene dots past the name dropped), `sig_cut` = letters at the box's edge -> compared on the whole cells both
  show. Real data: 6 rows at most (mLQC72HT/rc131116_1208/20261208_193955 f_00005), longest name 따랑해영아 (100 px);
  the 9 / 10 / 12 row frames are built from those rows. Support tab pictures cut to the name and shrunk to `PIC_W` 220.
  Pull: `scan.melee_pull` default OFF for every config (`melee_pull_rev`; orange Main line `warn_pull_off` for a sword
  knight / prince), `pull_steps` S 5-60 with "≈ X px ngang / Y px dọc" + "S=… bị giới hạn còn … vì màn hình" next to it
  (`scan_panel.pull_label`); ONE step unit `drift.iso_steps` / `steps_px` (hypot(dx, 2 dy) / 20 px; tank.steps,
  pull_trip, session walked). `pull_trip.Trip`: the FARTHEST box outside the leader's ring within S and the view
  (`_pick`, event pull_target {point, steps}), straight there, never a click on a box; a box that keeps its screen spot
  over our walk (`CHASE_KEEP`, `_chase`) or sits next to us while HP falls = chasing: M = back `enough_on_way`; at it:
  one drag on it and every box within R of it (pull_hit {target}), hit / chasing monsters followed (`_follow`) and our
  own walk read back from the standing boxes (`_scene_walk`) -> back hit_far / enough / far_wait; none seen = a free
  walk of S (`Planner.choose`) that takes a box once one shows (empty). e2e FakeGame monsters with `aggro_px` chase at
  our speed to their own side of us.
- rc13.11.22: `python tests/test_ui.py` (`pull_box` = `lineage_auto/ui/selfcheck.pull_box_check`; build.ps1 also runs it in the
  frozen build: `main.exe --ui-check <out.json>`, before the log setup, nothing may be left next to main.exe) - G1RN30H: a
  prince whose config had the bow saved picked the sword on the Main tab, the "Kéo quái (cận chiến)" box stayed hidden
  (`AccountTab.on_class_changed` reloaded the Hunt tab for a wizard only). `ScanPanel.show_pull` (`scan_panel.pull_shown`:
  sword, not a wizard) runs on every class / weapon change and at the end of `load()` (`_load` errors are logged
  `[UI] scan_panel.load failed`, the box still follows); the orange `warn_pull_off` line only while the box is packed.
  `python tests/test_rc13_11_22.py`: `scan.pull_steps` 0-60 (default 27), 0 = the whole screen - no step conversion,
  `pull_trip.in_view` / `view_px` (VIEW_HALF_W / VIEW_DOWN / VIEW_UP px: the leader's crown stays on our screen) limit the
  target pick and the free walk (stops `EDGE_SLACK_PX` short, never clicks past it); label "cả màn hình", pull_settings /
  pull_out steps "screen"; every trip's real distance out = `dist_px` (pull_far, pull_trip, summary pull_trips.dist_px).
- rc13.11.23: `python tests/test_rc13_11_23.py` + `tests/test_combat_e2e.py t1..t6` (build.ps1 runs both; elf
  m6TSF63T/rc131116_1208/upd_1210_0033/20261210_022942_hunt: 30 wander go_home / go_home_detour at 2.2-2.4 steps with
  move_range 3, 24 leader_jump with screen / minimap mixed) - a follower (home_mode leader, the crown seen this hunt, every
  class, move_range 0 too: `LeaderHome.wanted`) is in ONE of two states: STAND (`leader.standing(targeting)`: no ground click
  at all - wander / `_anchor` / `_walk_home` / `_melee_home` / lure / `_reach_step` / loot / combat detour + sidestep / the
  bow `_reach_probe` are off, a sword targets and ring-sweeps only its hand reach, `_limit_name` "hand_reach (standing by the
  leader)") or FOLLOW (`LeaderHome.want_follow`: the filtered crown past move_range steps AND `scan.leader_stop_px` (80 px,
  Hunt tab "Dừng cách trưởng nhóm (px)"; move_range 0 = that px) for `FOLLOW_AFTER_SEC` 1.5 s, screen / minimap reads only;
  `session._follow_walk`: straight at the crown, a click every `FOLLOW_CLICK_SEC` read every 0.25 s, at most `FOLLOW_MAX_PX`
  300 and half the stop px short of it, STAND at once within stop px (event follow_stop {why arrived / lost / blocked /
  fight_first, px}); a turn +-45 deg only to points NEARER the leader (`_follow_point`, minimap fence checked), no progress
  `FOLLOW_STUCK_SEC` 6 s = follow_blocked + pause 5..40 s). The crown: `LeaderHome._filter` = median of the last `HIST_N` 5
  reads of ONE source within 3 s (screen first, odometry-corrected), a read > `MEDIAN_JUMP_STEPS` 3 off it dropped
  (leader_jump) until `REPEAT_N` 2 more repeat it; a follow click clears the track without the minimap (`walked`). Pull on
  (sword): stand distance max(D, R x `PULL_STAND_SHARE` 1.3), the trip's "d > 2R -> click back" is gone, roam + melee_pull
  never both (config + Hunt tab). `ctx.note_walk(reason=)` -> summary `walk_reason` {follow, pull_trip, attack_walk, home,
  anchor, wander, detour, brake}, `clicks_after_arrive` (ground clicks after <= stop px but follow / pull_trip / brake, must
  be 0), `leader_jump_n`, hunt `follow_n`, `follow_stop_px` p50/p90. Buff tab: a row whose name is left empty but has a key
  is named by its slot ("F1:F9") - it used to be dropped on Apply and never pressed (user video, elf F9 / F10 / F11).
- rc13.11.24: `tests/test_combat_e2e.py t7` + `python tests/test_rc13_11_23.py` (user: "the leader moves, the character
  moves, always 80 px - not after a while, not in circles") - FOLLOW starts once the filtered crown is past
  leader_stop_px + `leader.FOLLOW_START_SLACK_PX` 20 for `FOLLOW_AFTER_SEC` 0.3 s (move_range no longer delays it), the
  median is over `HIST_N` 3 reads, a follow click every `session.FOLLOW_CLICK_SEC` 0.5 s straight at the crown, a +-45 deg
  turn only when the picture did not move (`drift.screen_shift` < `FOLLOW_MOVE_PX` 3 px between reads) AND we got no
  nearer (a leader walking away is no fence; once turned only getting nearer counts), fight_first never while
  `lead.moving`; follow_click carries `frm`. Without the minimap the first crown read after a follow click must lie
  within MEDIAN_JUMP_STEPS of the segment crown .. crown - click (`LeaderHome.walked(step)`, `_off_segment`; e2e c had
  turned 228 times once the wiped track took every other jump read).
  t7 (leader 60 px/s for 20 s): first click 0.97 s after 100 px, 25 clicks all straight, distance mean 96 / max 139 px.
- rc13.11.25: `tests/test_combat_e2e.py t2 t7 t8 t9 t10` + `python tests/test_rc13_11_23.py` (user: "always that distance,
  under 80 px walks out to 80 too; follow whatever it is doing, fights too; the wizard stood still") - the stop distance is
  a RING: `LeaderHome.off_ring` (px off scan.leader_stop_px, None within `leader.STOP_BAND_PX` 15), FOLLOW at once
  (`FOLLOW_AFTER_SEC` 0, `FOLLOW_START_SLACK_PX` 0) toward the crown when too far, straight away when too close (a pull
  sword is never stepped out of its guard ring); `session._follow_point` clicks the ring point on our side of the crown
  (`FOLLOW_MIN_PX` 20), progress = nearer the ring; while following the filter returns the newest accepted read (the
  median lagged our walk: 66 / 90 / 68 px then a step back). A fight ends as `leader_far` as soon as want_follow says
  FOLLOW (`combat._leader_far`, no LEADER_ABORT_SEC / FIGHT_SLACK) unless the follow is paused by follow_blocked
  (`state["follow_blocked_until"]`); the session's "fight first" rule is gone; `LeaderHome.follow_t` = one `session._fw`
  per follow (a follow begun inside a fight left `_fw` unset = an exception every beat, no click). Wizard: the follow
  comes before support.tick, the crown read every `SUPPORT_LOOK_SEC` 0.5 (1 s lagged 3 s, 0.25 s made h3 buffs 22.9 s late). t8: fight end 0.55 s / first
  click 0.63 s; t10 wizard: 30 px -> out to 80, first click 0.59 s, max 115 px while the leader walks. t9 (leader still
  120 s): 0 ground clicks, own path 0 px bow / 34 px sword (the game steps next to the monster it hits).
  Wizard follow: a far crown read waiting for its repeats is re-read every beat; the jump repeat is a CHAIN (each read near
  the one before - a walking leader moves ~1.6 steps a read). "Săn theo bước" (`scan.step_hunt` / `step_hunt_steps`, Hunt
  tab, bow and sword, never with melee_pull / roam): the whole screen without a box for `session.STEP_HUNT_WAIT_SEC` 2 s
  while standing on the ring -> `session._step_hunt` -> `pull_trip.Trip(step=True)`: no target / hit / chaser / guard
  turn, the free walk of S (Planner direction) all of it, back to the leader_stop_px ring (short last click), then the
  beat fights; events step_wait / step_trip {why walked}, walk_reason step_hunt. e2e t11.
- rc13.11.26: `python tests/test_rc13_11_26.py` + `tests/test_combat_e2e.py r r2 r3 s s2 s3 t6 u` (build.ps1 runs both; knight
  mG1RN30H/.../rc131125_1210_1515/20261210_171153_hunt: leader_stop_px 200 but pull_home 81-84 px = R 100, pull_skip_mob x2) - the
  tank pull has ONE stand distance: `LeaderHome.stop_px` = scan.leader_stop_px (PULL_STAND_SHARE gone), `LeaderHome.guard_point`
  = the spot the follow click (`session._follow_point`) AND the trip's walk back (`Trip._back` via env.home()) aim at, home
  within `pull_trip.HOME_TOL_PX` 30 (pull_home home_err_px). `pull_r_px` = only the hit radius round us ("Bán kính gom quanh
  mình"). Guard zone = `scan.guard_mult` (2) x stop px round the leader's body column (`LeaderHome.guard_dist` / `in_guard`:
  the crown or its feet) - targeting.out_of_range fights it there (before the standing rule), `session._tank_pull`: a box in
  it = no trip; boxes only past it = a TARGETED trip (`Trip(target=)`, event pull_screen_far: run, one hit, back "hit"),
  not within `leader.PULL_QUIET_SEC` 10 s of a return; the screen clean pull_wait_sec + on the guard spot + `_pull_hold`
  (our HP >= pull_min_hp 80, no non-grey member under pull_party_hp 60 / poisoned; event pull_hold every 10 s, count
  pull_hold_s) = a free trip. Out: the NEAREST box not hit yet (outside the zone) gets ONE drag (+ the boxes within R of it)
  until M follow (`_count` = hits + chasers not hit; `_follow` also takes the box next to us); pull_skip_mob / `_far` gone;
  aborts + `burst` (pull_burst_pct in `BURST_SEC` 3 s) and `leash` (crown within `CROWN_EDGE_PX` 80 of our screen / over the
  HUD, or pull_leash_px; event pull_leash_stop). `pull_trip.crown_kept`: a box whose fight / pull spot would take the crown
  off our screen is neither fought nor pulled. `LeaderHome._pull_hold` (pull sword): no follow while a box is in the zone or
  we fight with the crown within 1.25 x the zone, no step OUT of the ring while boxes are on screen / 10 s after a return.
  `Planner(mem=)` C4: per direction [monsters, stuck] x `DECAY` 0.9 a trip, `EXPLORE` 15 % random once something is
  remembered, saved per (hunt map, odometry cell) in `pull_dirs.json` next to the config (Hunt tab "Xoá trí nhớ hướng").
  Summary pull_trips + pull_home_err_px p50/p90, screen_far_pulls, pull_over_m, hits_p50, mobs_p50, pull_dir_scores,
  fights_near_leader_pct / screen_kills_before_pull (event pull_kill), step_out_after_home, pull_hold. No Stats-tab on/off line.
- rc13.11.27 (user: "monsters on screen: fight those within N px of the leader; none left: walk to find monsters, hit
  nothing, one comes near = back to the stop distance"): `scan.pull_zone_px` (400, "Vùng đánh (px)", replaces guard_mult)
  = `LeaderHome.zone_px` / `in_guard`; a trip is a LURE (`Trip(back_px=scan.pull_back_px)` 150, "Quay về khi quái cách
  mình (px)"): no drag, a box within back_px of us outside the zone = back "near" (event pull_near); a box seen past the
  zone = a targeted lure, its spot skipped `session.LURE_SKIP_SEC` 60 s within `LURE_SKIP_PX` 60 (a passive one never
  follows). Hunt tab: the R / M / K rows gone (fields kept for the hit trip, back_px 0 = tests only). e2e pull scenarios
  use zone 160 / back 100 / fake aggro 130 (`LURE_*`).
- rc13.11.28: `python tests/test_rc13_11_28.py` (build.ps1 runs it; knight mG1RN30H 20261211_000827_hunt: stop 300 / zone 200
  walked 300-500 px across the leader, then the crown left the screen's top and it stood 165 s) - the pull zone is round OUR
  stand spot: `LeaderHome.zone_center` = `guard_point` on the side we stood (`_stand_dir`, set on the ring by `off_ring`,
  cleared when a follow starts), `guard_dist` / `in_guard(p, w, char)`; a box next to us (NEAR_FIRST_PX) is fought only
  while we stand within the zone; Trip `_lead_pts` = the guard spot. The crown lost = `session._lost_search`:
  `LOST_SEARCH_CLICKS` 3 clicks of `LOST_SEARCH_PX` 150 toward its last real read (`LeaderHome._last`), one per
  `LOST_SEARCH_GAP_SEC` 0.8, not in a fight, again only after a read (event leader_search), only when the last
  read was within `LOST_EDGE_PX` 120 of the screen edge (000827: y 53; a crown hidden mid-screen = stand, e2e t4). Hunt tab: the zone's line
  "chỗ đứng = cách trưởng nhóm X px", orange past `scan_panel.STOP_WARN_PX` 220.
- rc13.11.29 (+ the addendum F-F6; user: "melee PROTECTS the leader, the zone is a radius from the leader, no error; the one
  you hit must die"): `python tests/test_rc13_11_29.py` (E1-E8 + F-F6 units) + `tests/test_combat_e2e.py v w x y m`
  (build.ps1 runs both); `python tests/rc13_11_29_report.py [<rec>]` = before / after on 20261211_000827_hunt. The rc13.11.28
  zone round our stand spot is UNDONE: `LeaderHome.zone_center` = the leader's feet from the FILTERED screen crown read
  (`_feet_t`, a leader_jump never moves it; hidden <= `leader.ZONE_HOLD_SEC` 3 s = held, then no zone), a monster's point =
  `leader.mob_foot` (box bottom, else centre + `MOB_FOOT_DY` 30: the detector gives no box height), ONE test `in_guard(p)`
  (targeting.out_of_range via `zone_lead()`, session._tank_pull / _pull_kill_note, pull_trip via `env.in_zone`, _pull_hold).
  A box hitting us (`targeting.hitting_us`: hp_falling + NEAR_FIRST_PX) is always fought. B: `LeaderHome.protect` (a box in
  the zone / at the leader's feet `LEADER_HIT_PX` 60 / the leader's party bar down `LEADER_HIT_PCT` 3 in 2 s, crown row =
  `party_minimap.leader_row`) = the stop ring off (`off_ring` None) until `GUARD_CLEAR_SEC` 2 s clean, events guard_on /
  guard_off {why zone / leader_hit / intercept}, summary guard_s; no pull trip while it holds. D / F: every hand class but the
  wizard (`combat._kill_first`) never leaves a LIVING lock for another box (no _switch / near scan / closer / attack_refresh
  to another box; event lock_kept): only dead, unreachable `SWORD_UNREACH_SEC` 6 s / far_stall `FAR_STALL_KILL_SEC` 6 s,
  fled = out of the zone (melee with the pull) or the reach (bow: feet clicked, lock kept, `_oor_leave`) `FLED_SEC` 4 s or its
  box gone meanwhile, town / death; event lock_left {why dead / unreachable / fled / town / switch / rescue}, summary
  switch_while_alive / kill_rate_locked / lock_left. Next lock of a guarding sword: at the leader's feet, hitting us, nearest
  the leader (`targeting.protect_key`). F1 rescue (sword): the leader's bar < `scan.rescue_hp_pct` 40 + a box at its feet =
  that box (`combat._rescue_point`, again only after `RESCUE_AGAIN_SEC` 5). F2 `LeaderHome.coming` (box chains
  `TRACK_MATCH_PX`, 40 px nearer within 1.5 s, in the zone <= 2 s) -> `session._intercept` walks to `meet_point` (R - 40 on its
  line, event intercept, summary intercepts / hits_on_leader_after_intercept); `_tank_pull` watches a box
  `INTERCEPT_WATCH_SEC` 0.6 s first and never lures one coming by itself. F3 side memory (8 directions, entries into the zone,
  half life `SIDE_HALF_SEC` 600, pull_dirs.json key "guard|<map>", `session._side_mem_sync`) turns the guard spot
  (`_side`, <= once per `SIDE_TURN_SEC` 60, zone clean, event guard_side); F6 `scan.guard_side` 0 auto (another member in the
  zone = the opposite side + `split`: the other half is theirs unless it hits us / a rescue) 1-4 left/right/up/down. F4
  event leader_hp {hp, drop} (every class, `LEADER_HP_EVERY` 0.5 s), summary leader_hp_loss_per_min / leader_low_s /
  leader_hits_n, Stats tab line. F5 `record.draw_zone` (Data tab, default on): `recorder.draw_zone` writes
  zone/f_*_zone.jpg (a subfolder: tools glob f_*.jpg), f_*.jpg stays clean; frames.jsonl `zone`.
- rc13.11.30: `python tests/test_rc13_11_30.py` + `tests/test_combat_e2e.py` (build.ps1 runs both; prince
  mG1RN30H/rc131129_1212_2117/20261212_211942_hunt) - 0 the party leader = the small crown LEFT of the class icon
  (`party_minimap.PANEL_X` 18-27, `PANEL_PHASE_PX` 5 off a row's phase; the prince's class icon read as row 1's crown);
  the panel says "we lead" while `party_screen.find` sees a crown over another character = trust the screen, event
  leader_conflict. 1 the trip is a LURE (`Trip(lure=True)`, `_pick_lure`): no drag / hit, out_of_range outside the zone,
  no hitting_us exception (`state["pull_trip"]`); followers counted every read (event pull_follow), back at `pull_mobs`
  (enough) / frame edge / lure_max_sec / hp / leash / leader_moving, the walk back waits for laggers
  `scan.pull_follow_wait_sec`; no trip unless a box lies past zone + `pull_min_gap_px`; `pull_empty_stop` empty trips =
  pause `pull_pause_sec` (event pull_paused); the pull_back_px box and pull_near are gone (the field still loads). 2
  `pull_trip.in_lead_view`: VIEW_* round the LEADER's feet x `pull_view_pct`, clicks clipped, pull_leash crown_lost /
  out_of_view. 3 re-aim `walk_reaim_sec`, cost + `walk_wall_penalty` (minimap blocked), packs within `pull_cluster_px`
  first, banned spots skipped. 4 melee `melee_max_sec` = seconds WITHOUT damage (`combat._damage_sign`:
  `SelfActive.last_swing`, a re-drag does not count), `melee_hard_cap_sec` 40 the ceiling; a lock in the zone is never
  left for a follow; summary cap_with_attack_cursor. 5 stop / loop end / atexit: `InputController.block()` + release_all
  + ONE click on our feet (`session._cancel_walk`, `scan.stop_cancel_walk`, event stop_cancel_walk), later clicks /
  holds dropped + logged; e2e general rule. 6 `LeaderHome.velocity`, follow spot = guard_point(ahead=
  `scan.follow_lead_sec`); `_leader_return` fights a box in the zone first. 7 `scan.idle_warn_sec` -> red
  `warn_idle_boxes` + top reason (event idle_warn). 8 detector `detect_fps_min` / `detect_fps_max` (seeded from
  detect_fps). 9 every hunt = a light record (events / summary / meta, `Recorder(light=True)`), `recorder.prune_light`
  `record.light_keep_days` 7 / `light_keep_mb` 200 (never a record with pictures / hard_cases). 10 Stats tab report
  (`hunt_metrics.report`, hints, copy). 11 `scan.pull_role` rotate / always / guard + `pull_jitter_sec`
  (`session._pull_turn`, `party_bars.row_class`, MELEE_ICONS prince / knight; events pull_skip_no_guard /
  pull_skip_other_out). 12 `yolox_mobs.Pt.foot` = box bottom for `leader.mob_foot`; F6 counts melee members only.
  13 summary pull_trips mobs_hist / empty_streak_max / paused_n / avg_trip_s / kills_after_trip / skip_no_guard; zone/
  pictures draw the leader frame, target, numbered followers, other guards. Hunt tab rows with VI/EN/KR tooltips
  (`scan_*_tip`, `panels.base.Tooltip`).
- rc13.11.31: `python tests/test_rc13_11_31.py` + `tests/test_combat_e2e.py z` (build.ps1 runs both; knight prince
  mG1RN30H/rc131130_1212_2120/20261212_231455_hunt: guard 80 % of 301 s, 0 lured, 18 wall fights) - every new number is a
  Hunt tab box (VI/EN/KR tooltips). `LeaderHome.protect` counts only boxes targeting would fight (`targeting.skip_why`:
  wall/name ban, a member's body = anchor +- `MEMBER_DY` either side (the real box sat 38 px OVER the anchor), on_player,
  the out_of_range sub reasons; a box on us still counts), the party bar alone guards `scan.guard_idle_release_sec` 2 s,
  the guard ends that long after the zone is clean; `_tank_pull` / the trip's boxes use the same filter; event
  pull_blocked {why, s} once per reason / 5 s, summary pull_trips.blocked. Leader "moving" = `LeaderHome._moving_now`:
  > `scan.leader_move_px` 60 one way within `leader_move_sec` 1 s (odometry world, a jump / wobble is none); a lure turns
  back for the leader only past `pull_abort_leader_steps` 4 for 1 s (`Trip._leader_left`, our own walk taken out).
  Follow: median of `leader_smooth_reads` 3 (while following only with odometry - without it the newest read), dead zone
  stop_px +- `follow_hyst_px` 40, no re-click within `follow_reclick_px` 50 of a goal we still walk to; a fight is not left
  for being too CLOSE. Band zone..zone + pull_min_gap_px fought after `band_wait_sec` 1.5 s without a zone target (event
  band_fight, summary band_fights). Wall: a box in the zone / coming at the leader skips the minimap check, ban
  `wall_ban_sec` 3, fight_end detail = `Minimap.why_blocked`. out_of_range_skip / idle_reason `why` = sub reasons, summary
  idle_with_boxes_by_why. `party_melee` unread = 0; class icon knight.png (f_00050 row 7). `rehover_max_sec` 1: a slower
  re-hover = event rehover_slow (the 3.3 s "rehover" stall was the follow slice, now its own mark "leader").
- rc13.11.32: `python tests/test_rc13_11_32.py` + `tests/test_combat_e2e.py aa ab ac` (build.ps1 runs both; prince sword
  mG1RN30H/rc131131_1212_2300/20261213_005742_hunt: idle with boxes 85 / 144 s, 60 s of it "half", 3 locks "fled" at
  55 / 32 / 135 px) - every monster in the leader's zone is ours: the F6 split is GONE (`LeaderHome.split` / `mine` /
  `_members_in_zone`, idle reason `half`; F3 side memory stays), `crown_kept` only refuses the band OUTSIDE the zone
  (`targeting._range_why`, `session._tank_walk.here`). A living melee lock out of the zone is never "fled" while
  `combat._fled_hold` says near (<= `scan.lock_keep_near_px` 150 of us) / hit (hitting us, the leader or a member:
  `leader.LEADER_HIT_PX`) / damage (our damage sign within melee_max_sec) - event fled_hold {why, dist}.
  `LeaderHome.in_guard` keeps a monster counted in the zone in it `scan.zone_hold_sec` 1.5 (its feet within
  TRACK_MATCH_PX, `_held`). pull_role rotate: the other melee cannot be told apart on screen (members show no name
  over the head) = "always" + event pull_role_fallback (1 / `session.PULL_ROLE_LOG_SEC` 30 s); pull_jitter_sec left the
  Hunt tab. Lure trip: detour walks count in `out_vec` / walked (`Trip._shift`, `_ladder` returns steps - the missing
  detour read as the leader walking = pull_back leader_moving), an "edge" end names its edge in pull_back detail
  (`Trip._edge`: target_out_of_lead_view / click_clipped_lead_view / screen / steps / stuck; the crown at our screen's
  edge = leash detail crown_screen_edge), event pull_lead_read {crown, out, steps} every `LEAD_TRACE_SEC` 0.5,
  `_tank_walk.reach` tests the box centre like the trip. idle_reason `zone_c` / `zone_d` (feet -> centre of that
  decision), frames.jsonl zone `mobs` [foot x, y, in] = what draw_zone paints; summary `idle_with_zone_mob_s`.
  Support (addenda, wizard m7AJBUJV/wiz_1213_1224 + wiz_1213_1241): a heal row's limit = max(row hp_below, member
  heal_pct) (a lower member box = orange line `support_panel` `config_warnings`); event heal_missed {row, name, hp, limit,
  why} after `SupportSettings.heal_miss_warn_sec` 3, summary heal_missed_s / member_grey_low_s_by_row; a skill in any
  member's own list = per-member (`buff_list`, `_own_refs`), pressed for those members even when its table row is off
  (`_used`); "buff only" -> `SupportMember.no_shared` (old ticks converted by `_members_v32`: the UNticked get
  no_shared), skill_skip no_shared / not_in_member_list / member_skill; labels `SupportSettings.member_label` (name or
  #N), `dedupe_members` at start + in "Dọn thành viên"; a dead press = that member again after `buff_dead_retry_sec` 5
  and the next member in the same tick (`_dead_member`, spell_fail no_effect_member), the slot waits 60 s only after
  NO_EFFECT_DEAD_N 3 dead in a row on >= 2 members; spell_dead {page_seen, chat, since_ok_ms} + snap "dead_press" of
  the screen right after the key; `buff_max_wait_sec` 8: a buff held back by heals goes between two when nobody is
  under danger_pct; `state["support_member_buffs"]` = tab lines per own-list skill, summary member_buffs.
- rc13.11.33: `python tests/test_rc13_11_33.py` + `tests/test_combat_e2e.py ad ae ag ah` (build.ps1 runs both; prince sword
  mG1RN30H/rc131132_1213_1429/20261213_161941_hunt: fight_hz 2.5, locks "gone" after 1.4-5.1 s, "unreachable" after 6.2 s,
  3 false leader_moving) - every new number is a Hunt tab box (VI/EN/KR tooltips). (7) the zone is an ELLIPSE
  `LeaderHome.guard_dist` = hypot(dx, dy x `scan.iso_y_factor` 2) (`iso_k()`, draw_zone ellipse, frames.jsonl zone `ky`), one
  counted in stays in up to zone + `zone_exit_margin_px` 30 (then zone_hold_sec); Hunt tab orange line when stop + zone pass
  what we see from our spot (`scan_panel.blind_spots` / `VIEW_FROM_US`). Old e2e scenarios pin iso_y_factor 1.0 (circle
  layouts). (8) `targeting.walk_cost` (iso px + walk_wall_penalty steps when the minimap route is blocked -
  `CLUSTER_BONUS_STEPS` 2 with a neighbour within pull_cluster_px) orders a guarding sword's candidates inside each
  protect_key rank; `approach_stuck_sec` 0.6 without getting nearer after the drag (before melee) = outcome approach_stuck
  (lock_left unreachable), spot banned wall_ban_sec, event approach_stuck {dist, s}. (9) `targeting.quick_next` "fresh": a
  sword drags the first next box at once while the detection is under `next_box_fresh_ms` 300 old (the drag still reads the
  cursor: not attack = miss + outcome no_sword_lock at once); `session._leader_return` waits `NEXT_HOLD_SEC` 1 s after a
  fight with a queued next; queue_miss `why` next_gone / next_out_of_zone / next_stale / none; summary
  `kill_next {p50, p90, n, over_2s [{t, ms, why follow/guard/wall/hover/detect/no_target/other}]}`, next_used_pct,
  next_miss_why. A: the melee engage loop has no fixed 0.1 s sleep (`FIGHT_MIN_BEAT_SEC` 0.05 floor; the DeathWatch freeze
  sample every `FROZEN_SAMPLE_SEC` 0.4), `combat._Laps` -> `Recorder.sample("loop:<step>")` -> summary `fight_loop_ms`
  {pace, checks, cursor, track, chat, dead, body, rest: p50/p90/n}; detector at detect_fps_max in every fight and while
  `state["guard_on"]`. C: no real box within `lock_track_px` 60 (x time since the last box / 0.2 s) for `lock_lost_sec` 0.4
  (`LOST_QUICK_SEC` 0.2 when a probe after the press found no attack cursor) = gone / vanished at once; a real box farther
  is a neighbour (no lock hop); event `switch_after_loss {ms, why}` at the next drag, summary switch_after_loss_ms. (10)
  `pull_trip.Trip(abort_zone=scan.pull_abort_on_zone_mob, abort_leader_hp=scan.pull_abort_leader_hp)`: a fightable box in
  the zone / the leader's bar under 80 % = back guard, event pull_abort_leader {why zone_mob / leader_hp, mob_px,
  leader_hp}. D: `Trip._walk` no longer zeroes walked() (run() starts it) - the walk between clicks was lost (out 1.4-1.8 x
  short); `_leader_left` splits the crown slide along / across our walk: along at any scale in [`ODO_K_MIN` 0.7,
  `ODO_K_MAX` 2.5] (the learned median +- `ODO_K_TOL` once `ODO_K_N` 3 trips gave one) is ours, event odo_scale {k, n},
  pull_lead_read `k`; no move on the leader's minimap dot (env.leader_minimap False) = not moving. E: a lure walks to
  `lure_aggro_px` 80 of its target (click half that short), stands `lure_show_sec` 0.8 (>= 3 reads) - event lure_reach
  {dist, s, mob}, a target that did not come = lure_no_aggro {mob}, back why "shown"; `session._pull_pause_sec`: 10 verdicts
  in a row without a success = the pull pause x 2 (<= `PULL_PAUSE_MAX_SEC` 600), event pull_ineffective +
  `state["pull_ineffective"]` orange line. (11) the walk back counts followers (`follow_track_px`, `FOLLOW_HOME_READS` 3, or
  env.following()); `session._pull_eval_tick`: `PULL_KILLS_SEC` 10 after home -> event pull_result {followers_out,
  followers_home, entered_zone (in the zone from the trip's way +- `PULL_SIDE_DEG` 60 while pull_success_sec runs, or killed
  there), kills_10s, s, success, mob, aggro}; the lure target's name read by one hover (`_lure_name`), per kind [lures,
  followed] in `pull_mobs.json` next to the config per hunt map, a kind under `pull_follow_min_pct` 20 % after
  `PULL_TYPE_MIN_N` 5 = not lured (event pull_type_skip {mob, pct, n}); summary pull_trips success_pct / entered_per_trip /
  s_per_mob / by_mob / lure_no_aggro / type_skip, Stats tab lines rep_pull_success / rep_pull_mobs. `_tank_pull` "home"
  tolerance = max(HOME_TOL_PX, follow_hyst_px) (40 px inside the ring: no follow, no trip - e2e s). Not done: no monster HP
  bar exists (detect_boost_mob_hp), no fixed post-drag wait to cap (engage_wait_max_ms).
- rc13.11.34: `python tests/test_rc13_11_34.py` + `tests/test_combat_e2e.py ai ai2 aj ak al am an ao` (build.ps1 runs both;
  prince sword mG1RN30H/rc131133_1213_2144/20261213_232611_hunt + 231747 / 232328 / 233725, json only; report
  `python tests/rc13_11_34_report.py [<rec>]`) - every new number is a Hunt tab box (VI/EN/KR tooltips). (1) 38 of 114
  fights ended approach_stuck, 36 with the attack cursor, 14 at 72-98 px: a lock is melee when the attack cursor is on it
  and its feet (`leader.mob_foot`) are within `scan.melee_reach_px` 110 of ours (the char point = our feet), and
  approach_stuck fires only past that reach on a lock never hit this fight (`attacked`: melee / hitting us); event
  approach_stuck {dist, s, attacked, foot, reach, mode}, summary approach_stuck_while_attacking (target 0). (2) fight_loop_ms
  was checks 40 / dead 34 / body 25 / rest 33 + track 100 ms: `vision/capture.BeatGrabber` (BotContext wraps every grabber)
  = ONE picture per fight beat for every reader on the session thread (`begin` / `end` in combat.engage, a smaller box
  inside the client is cut from it, any input sent (`InputController.sent`) or `BEAT_FRAME_MAX_SEC` 0.1 = a new one, the
  detector thread grabs its own); the beat reads the newest detection without waiting (`combat.FIGHT_TRACK_WAIT_SEC` 0,
  `targeting.det_new`: box_t / note_snap only on a new one); cure / buff / MP pending / rescue every
  `scan.fight_slow_every` 3 beats; laps per sub-step (checks.cure / checks.health / checks.buff / dead.probe / dead.exp /
  body.leader / rest.keep / rest.switch / rest.skill). e2e `aj` (a picture 30 ms, `FakeDetector` 6/s thread,
  `GRAB_COST_SEC` / `FAKE_DET_FPS`): fight_hz 6.1 -> 16.1. (3) Hunt tab orange `warn_pull_room` when no side of the pull
  frame reaches `scan.pull_room_min_px` 60 past zone + zone_exit_margin_px (`pull_trip.pull_room`,
  `scan_panel.pull_room_short`; 60 % / 250 / k 1.5 = h 8 / up 7 / down -59), event room_check, summary pull_room_px.
  (4) `session._zone_fight`: a fightable box (`_zone_boxes`: in_guard + skip_why None) in the leader's zone = no follow
  while the leader is within `leash()` steps, also inside a follow slice (follow_stop why zone_mob); follow_click /
  kill_next.over_2s "follow" carry zone_boxes; C: event idle_detail {s, why, boxes_in_zone, boxes_on_screen, nearest_dist,
  leader_moving} with idle_warn. A: `targeting.protect_key` = (0 hitting us, 1 at the leader's / a member's feet, 2 the
  rest) + walk_cost WITHOUT the pack bonus; `_tie_pack` takes the pack only among boxes within `scan.near_tie_px` 30 of
  the head; `pick_trace` = event target_pick {via acquire / next, dist, nearest_dist, skipped [{dist, why self / wall_ban /
  member / zone... / corpse / blocked / hover_miss / priority / tie / order}]}, summary picked_not_nearest_pct (an "order"
  skip > 40 px nearer; real 232611 10.7 %, mostly the lock just left by approach_stuck) / picked_skip_why. B:
  `scan.melee_approach` "walk" (default; old e2e scenarios pin "drag"): `combat._walk_approach` ground clicks at
  `_walk_point` (`melee_stop_short_px` 30 before its feet, off every box / player sprite: sideways, then back) every
  `walk_reclick_sec` 0.35 (not within follow_reclick_px of the last one unless no progress) until feet <= `melee_engage_px`
  70, then the drag; on the way lock lost (lock_lost_sec) = gone at once, a box `near_switch_px` 60 nearer / hitting us =
  walk_switch, no nearer approach_stuck_sec after the first click = approach_stuck (mode walk), WALK_MAX_SEC 8 / no clear
  ground = the drag; ctx.note_walk reason attack_walk. Event approach {ms pick -> first melee, mode, walk_clicks, d0},
  summary approach_ms {p50, p90, by_mode} / walk_clicks_per_target / walk_switch (e2e al: walk 1333 / drag 829 ms p50 - the
  fake game walks both at one speed). (5) the lure name read again `LURE_NAME_RETRY_SEC` 0.12 later (every rc131133
  pull_result mob was null: pull_mobs.json got nothing per kind, pull_type_skip could never fire), event lure_name.
- rc13.11.35: `python tests/test_rc13_11_35_replay.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g1..g6` (user: "the knight
  clears every monster round the wizard, then pulls; a pull walks out and ALWAYS comes back; nothing more") -
  `features/melee_guard.MeleeGuard`: a sword (not a wizard) following a leader whose feet are known runs ONLY this
  (`session._run` -> `guard.active` / `tick`; no _leader_return / ring / intercept / band / _tank_pull / step hunt /
  pull_turn for that case; the crown lost past ZONE_HOLD_SEC = the old path). The zone = `melee_guard.zone_mobs`: a CIRCLE
  of `pull_zone_px` round the leader's feet, feet = box centre + MOB_FOOT_DY, boxes within SELF_PX 45 of us / on a
  player (`on_player`) / on a corpse out; frames.jsonl zone (ky 1.0, `state`) + zone/ pictures from it. States CLEAR (fight
  hitting us > at the leader's / a member's feet > nearest us, combat.engage to death, the next at once; a box not reached
  (STUCK_OUTCOMES / no attack cursor) skipped `wall_ban_sec` by its feet off the leader's feet - combat's walk switch asks
  `ctx.state["guard_skip"]`; all skipped = one drag (`combat._force_drag`, FORCED_CAP_SEC 8); nothing: stand on the guard
  spot leader_stop_px off the leader's feet, walk back past HOME_PX 30), PULL (zone clean `scan.pull_clean_sec` 1.0 (new
  box), HP >= pull_min_hp, crown seen, the box nearest the leader outside the zone inside pull_view_pct: walk to
  lure_aggro_px of it, stand lure_show_sec, back to the guard spot always; zone monster / leader bar < pull_abort_leader_hp
  / lure_max_sec = back; `lure_max_sec + OVERRUN_SEC` ends the walk back; followers = boxes within 150 px of us at home +
  zone monsters within AFTER_HOME_SEC 5; pull_empty_stop empty trips = pause pull_pause_sec, orange `warn_lure_paused`),
  FOLLOW (zone clean, guard spot past move_range x 20 px, kept till there). Events state {from, to, why}, target_pick
  (via guard, skipped), pull_out / lure_reach / pull_back / pull_home / pull_trip {s, followers, back_why} / pull_paused,
  idle_detail. combat: `_leader_far` off while `state["melee_guard"]`; `targeting.zone_lead` also for melee_guard.
  `scan.iso_y_factor` is always 1.0 (loader ignores the saved value). Hunt tab `scan_panel.HIDDEN` rows (config kept, not
  shown): iso_y_factor, pull_role, guard_side, band_wait_sec, guard_idle_release_sec, pull_min_gap_px, pull_follow_min_pct,
  pull_success_sec, follow_track_px, pull_abort_leader_steps, pull_mobs, pull_cluster_px, pull_follow_wait_sec,
  pull_wait_sec, pull_steps, pull_abort_hp, pull_burst_pct, pull_party_hp, pull_leash_px, pull_abort_on_zone_mob,
  pull_room_min_px + the "forget directions" button. e2e: old sword-with-leader scenarios moved to `RETIRED` (f u r r2 r3
  s s2 s3 t6 v y z ag, runnable by name); t9 / t11 bow only; t5b = the sword kills the zone monster; ak near box 60 px.
  `READ_COST_SEC` (a cursor read) + g1 = 30 ms picture / 70 ms detection / 30 ms read; g1-g4 run `C:\Tool\check_record.py`.
- rc13.11.36: `python tests/test_rc13_11_36.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g7..g12` (prince sword
  mG1RN30H/rc131135_1214_2000/20261214_215233_hunt: a trip walked home 16.3 s past 1-4 zone monsters; 50 of 99 fights left
  a living monster; 42 % of picks not the one nearest the leader) - melee_guard: on the way BACK `back_end` (a zone
  monster while we stand in the zone) ends the trip (pull_home `end` zone_fight; home_err_px only for end home /
  overrun, `err_px` always), `BACK_STUCK_PX` 10 no nearer the guard spot in `BACK_STUCK_SEC` 1.5 = end no_progress;
  `order` = feet nearest the leader's feet (`TIE_PX` 20: then nearest us), target_pick leader_dist / leader_nearest;
  walk clicks (`MeleeGuard.walk`) again only when the goal moved `GOAL_MOVED_PX` 40 on the ground, we came within
  `NEAR_CLICK_PX` of the click or stopped `STOPPED_SEC` (ground = screen - `vision/drift.Slide`). combat, a guarding sword
  (`_guard()`: melee_guard on): the lock's spot slides with the ground (Slide per beat, only a NEW detection moves it,
  track radius + our walk since the box), left only dead / lost (`lock_lost_sec` 1.0) / stuck before the first hit (our
  ground position under `STUCK_MOVE_PX` 10 for `approach_stuck_sec` 1.5, from `DRAG_START_SEC` 0.8 after the drag; a hit
  needs a swing, or <= MELEE_DIST while SelfActive is uncalibrated) / `melee_hard_cap_sec`; FORCED_CAP_SEC, walk_switch
  nearer, no_sword_lock, the no-damage cap under the attack cursor, fled / unreachable / no_progress / rescue are off for
  it; before the first hit `scan.leader_switch_px` 60 (Hunt tab) nearer the leader = event leader_switch + a new drag;
  attack_refresh after `GUARD_REFRESH_SEC` 1.5 still. Walk approach (every sword): one click, again only when the lock
  moved `WALK_LOCK_MOVED_PX` 40 on the ground or we stopped `WALK_STOPPED_SEC` 0.3. Defaults lock_lost_sec 1.0,
  approach_stuck_sec 1.5, melee_approach "drag" (`MELEE_REV`: a config with the old default values gets them once).
  Summary `abandoned_alive` (+ `_by` outcome: a left lock with a box within `ABANDON_PX` 40 of its spot - feet off the
  leader's - `ABANDON_SEC` 2 later), `fight_end_by_outcome`. e2e FakeGame `Monster.block` (stops a ground walk within
  `BLOCK_PX`); every `_guard_run` checks abandoned_alive 0 (g6's fenced one excepted) and check_record.py.
- rc13.11.37: `python tests/test_rc13_11_37.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g13 g14 g6` (prince sword
  mG1RN30H/rc131136_1214_2119: 17 approach_stuck, every one a drag that never walked us, 45 of 241 s standing) - a sword
  walks by ground clicks (`_walk_approach(stop_px=)`) to a monster whose feet are past `scan.drag_direct_px` 150 (Hunt
  tab "Tầm kéo đánh thẳng", drag mode; walk mode keeps melee_engage_px) and drags it only within; a guarding sword whose
  drag left us standing `combat.DRAG_STILL_SEC` 0.6 before the first hit = `combat.drag_stall`: feet past melee_reach_px
  -> ground clicks to melee_engage_px then a new drag (event drag_no_walk, `WALK_SWITCH_MAX` 3 a fight; the non-guard
  screen rule does the same), within it -> drag again (event redrag) `REDRAG_MAX` 3 x `REDRAG_GAP_SEC` 0.5 while no swing
  was read this fight (SelfActive.last_swing, calibrated or not), then no_sword_lock. approach_stuck only on the ground
  walk. FakeGame `drag_walk_max` / `drag_ignore`.
- rc13.11.38: `python tests/test_rc13_11_38.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g15 g16 g17 g18` (prince sword
  mG1RN30H/rc131137_1214_2235/20261215_003310_hunt, json only; `char` is always the screen centre - our walk shows in the
  crown / boxes sliding; fight_end `clicks` = drags only, + `walk_clicks`) - B: 20 of 21 picks read ground on the FIRST hover
  after a fight, then the sword (t 65.4 same point 0.26 s later), so the monster nearest the leader was skipped 3 s each time:
  `MeleeGuard._hover` = `scan.hover_tries` 3 (box, newest centre, upper half), then skipped `MISS_SKIP_SEC` 1 s; a corpse
  cursor is one hover + wall_ban_sec; target_pick `hovers`, skipped `lead` (the ones nearer the leader too). A: a guarding
  sword's first walk whose clicks do not move us `DRAG_STILL_SEC` hands over to the drag (event walk_no_move,
  `_walk_approach(handoff=)`, only past melee_reach_px), the fight clocks start at arrival (t 85.78: "box gone 2.3s" on the first
  beat), the walk follows the nearest box (`follow_px`). C: `combat.redrag_why` = the drag again on an EXP tick with the sword
  still on the lock / `scan.redrag_drift_px` 40 off the last drag / `scan.redrag_no_hit_sec` 2.0 (event redrag {why}); after
  exp_tick / drift leader_switch may act until the next hit, not after no_hit. FakeGame `walk_dead`, Monster `hover_lag` /
  `blind_until` / `silent`.
  D (bosung2; e2e g18 g19, g20 = walk / clock cases): the order was right, the hover miss hid it - skipped `why` hover_miss /
  corpse / no_target / wall_ban / leader_order (was "priority": no hitting-us rule exists), leader_nearest leaves corpses out.
  Zone boxes on us = `targeting.in_self` (was a 45 px circle that hid the next tiles: 88-95 % of those boxes were
  monsters). `scan.leader_memory_sec` 3.0 = LeaderHome.zone_center's hold. `MeleeGuard._clean`: the clean time counts only in
  pictures with the crown seen and no EXP tick; event state clear -> pull + clean_frames / clean_s / leader_seen_s.
  bosung3: no_hit = no swing of ours (`SelfActive.last_swing`) since the last order for redrag_no_hit_sec (no monster HP bar, no
  damage chat exists; the attack cursor is no sign); target_pick skipped = every zone box left before, + `hovers`; e2e g21
  (boxes on our own sprite never hovered / pressed). build.ps1 stops on tracked files that differ from HEAD. test_ui / `--ui-check`
  end by os._exit: the `keyboard` package leaves its hook in, a key typed during shutdown = 0xC000041D (127 in Git Bash).
  The json of mG1RN30H/rc131135..37 is committed (the replays read it).
- rc13.11.39: `python tests/test_rc13_11_39.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g22..g27` (prince sword
  mG1RN30H/rc131138_1215_1221/20261215_122124_hunt, json only: 17 approach_stuck "walked no nearer 1.6 s" round the wizard,
  7 abandoned_alive, 8 of 10 far picks after a wall_ban of the monster beside the wizard) - every new number is a Hunt tab
  box (VI/EN/KR). E1 a guarding sword's stuck zone monster is skipped `scan.zone_stuck_ban_sec` 1.5 (`combat._wall_ban_sec`,
  melee_guard `_skip`); E2 `walk_no_move` after DRAG_STILL_SEC whatever the distance = the drag (`_walk_stalled`), the walk
  after a drag_no_walk hands over too, approach_stuck (mode "both") only when the drag AND the clicks did not move us; E3
  `_walk_point` (guard): our side of the monster melee_engage_px - 20 off its feet, a point within `scan.leader_avoid_px` 35 of
  the leader's feet turned +-45 / +-90 deg round the monster (nearest us); E4 `melee_guard.order(ring_px=scan.leader_ring_px)`
  80: every zone monster that close to the leader's feet is one rank, nearest US first (better_lock keeps a ring lock;
  target_pick leader_nearest = the pick inside the ring); G a hover that reads the attack cursor on no target (pet / player,
  `no_target`) = skipped `scan.pet_skip_sec` 10, the skip follows its box (`_follow_skips`), such a box is no zone monster
  (`mobs`). F event state follow {leader_steps, crown, feet, spot_px}, kill_next `after` (fight / stuck / pull / follow:
  ctx.state["next_after"]), summary kill_next_by / follow_s (122124 t 301-311: the wizard stood, the knight was 400 px out on
  a trip whose out walk stood 6 s). Bosung marks: `MeleeGuard.mark_tick` (combat.engage calls ctx.state["guard_mark"] every
  fight beat after the drag) hovers ONE of the first `scan.mark_n` 2 zone monsters (the order, the lock left out) every
  `scan.mark_sec` 0.3, no click, mouse back to the chat drop; marks follow their box by feet off the leader's (PLAN_MATCH_PX),
  mark_drop {why gone / dead (corpse where its box left) / ban / order (`_mark_order`: a new one leader_switch_px nearer the leader than mark #1, not both in the ring; or no longer
  among the first mark_n) / lock}; on a kill `_take_mark`: mark #1 in the newest detection, proof < PLAN_FRESH_SEC, no
  unmarked box > TIE_PX nearer the leader (else mark_miss order) -> dragged at once (`_force_drag`,
  tg.confirmed = no cursor re-read), event mark_take {rank, age_ms, ms}, else mark_miss {why}; frames.jsonl zone.marks.
  `combat.SWING_CARRY_SEC` 0.4: a swing read that soon after a fight starts is the last fight's (g6: 40 s cap on a fenced
  mark). A spot that reads ground again within `melee_guard.MISS_MEMORY_SEC` 20 s is skipped twice as long
  (1 / 2 / 4 / 8 s, `MISS_SKIP_MAX_SEC`): e2e ac, 5 members in the leader ring starved the hovers of the monsters past them.
  H (bosung2, e2e g27): on a lure trip's way OUT the ground sliding <= `melee_guard.OUT_STUCK_PX` 10 for
  `scan.pull_out_stuck_sec` 1.5 (Hunt tab, advanced) = pull_back why out_stuck, straight back to the guard spot, an empty trip
  (followers 0); 122124's t 292.58 trip turns at t 300.5 (it stood till 305.3, came home 342 px off = follow leader_far). FakeGame `blockers` [(x, y, r)] stop a ground walk; our attack sprite noise is grey (coloured noise read as a
  member's blue name under a mark hover). C:\Tool\check_record.py section 7 counts a kill only when the last picture
  <= 1 s before it still had another zone monster (g4 / g7 / g18 / g19: the zone was empty, the time was a trip / follow).
- rc13.11.40 (+ bosung): `python tests/test_rc13_11_40.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g29 g30 g31` (prince sword
  mG1RN30H/rc131139_1215_2012/20261215_220627_hunt hover_settle 0 + 222257_hunt 40 ms, json only) - every new number is a Hunt tab
  box (VI/EN/KR). I: the sword read on 10 % of the hovers at hover_settle 0, 89 % at 40 ms = the cursor read too early, not a
  body in the way: a guarding sword (`state["melee_guard"]`) waits at least `scan.guard_hover_settle_ms` 40
  (`targeting._hash_after_hover`); a zone monster's hover-miss skip is at most `scan.guard_miss_ban_max_sec` 2 (outside the
  zone 1-2-4-8 s). J: `SelfActive.read_idle` while CLEAR stands at home >= `melee_guard.IDLE_SWING_STAND_SEC` 0.5: "swinging"
  on > `scan.swing_false_pct` 50 % of >= `IDLE_MIN_READS` 10 idle reads = `state["swing_unreliable"]` (event
  swing_unreliable {on, idle_pct, reads}, summary self_active_idle_pct) -> combat's redrag no_hit ignores the reader (the order
  again every redrag_no_hit_sec until an EXP tick / drift). K: mark_miss why no_mark_hover_failed / no_candidate / stale.
  Feet: `scan.leader_feet_dy` 105 (crown read -> the wizard's feet, clear frames of 122124; `LeaderHome.feet_dy()`, body /
  zone_center / `_feet_t`), bar_dy stays the minimap pairing's offset (137); e2e Run pins it to BAR_DY. L: melee_guard decides
  without a crown too (`MeleeGuard._zc`: the crown's feet, else src "beside" = our own spot, else the last real feet kept on the
  ground by `slide` - a fight's own slide comes in through `combat._guard_shift` -> `MeleeGuard.ground_shift`; LeaderHome's
  screen-fixed hold is used only on a fresh crown read; never seen = our spot; `zc_src`); only a pull trip needs the crown
  seen. e2e g31: crown hidden, leader 120 px off, an 86 px walk to a monster: the centre stays within 11 px (86 without). M: a guarding sword gets no
  `combat._plan_tick` / `preselect_next` / `queue_after`, and the session's old path (acquire / quick_next / ring_probe /
  standing hand_reach / tank / band / intercept) is never reached while `guard.active` (every sword with a leader); `_guard_run`
  asserts target_pick via guard / mark only and no ring_probe / plan_ready / queue_* / standing out_of_range_skip.
- rc13.11.41 (+ bosung 1-3): `python tests/test_rc13_11_41.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g32..g36` (prince sword
  mG1RN30H/rc131140_1215_2155/20261215_235529_hunt + 20261216_005234_hunt_dangchay, json; audit_235529.md / seq_*.jpg there).
  N: J never turned on - 4 surely-still reads in 518 s (005234: 9), the rule wanted 10. The rule, the event and the summary use
  ONE set of counters (`self_active.note_still`: SelfActive.idle_reads / idle_active = recorder self_idle_reads / _active,
  summary + `self_active_idle_reads`), `IDLE_MIN_READS` 6, and a guarding sword stuck before its first hit (ground still
  `combat.STILL_PROOF_SEC` 0.4, lock feet past melee_reach_px, `SWING_CARRY_SEC` after the start) reads them too
  (`_still_proof` -> `_keep_attacking`). J on = no_hit only after `UNRELIABLE_NO_HIT_MULT` 3 x redrag_no_hit_sec (bosung2:
  seq_104 / seq_146 swing on without a new order; a long gap without an order is no bug). O / S: `scan.leader_switch_max` 1
  (Hunt tab) switches a fight - leader_switch AND walk_switch "leader" (`combat._lead_switches` / `_may_lead_switch`), only
  before the fight's first melee_attack (`melee_ever`, never reset; the rc13.11.38 `reopen` after exp_tick / drift is gone),
  never to a box farther from US than the lock (`MeleeGuard._better`, bosung3 005234 t 626.27). R: a guarding sword whose
  drag stood AND whose ground walk stood (`_walk_approach(detour=True)`, the walk after drag_no_walk) walks once round the
  group: `combat._detour_point` = `scan.detour_r_px` 120 (Hunt tab) off the leader's feet (`state["guard_center"]` =
  MeleeGuard._zc), square to our line, the side nearer the monster; `DETOUR_SEC` 1 / arrived within `DETOUR_ARRIVE_PX` /
  `DETOUR_STILL_SEC` 0.4 not moving; event detour {point, moved, arrived, s, dist}; then the drag, approach_stuck only if
  that stands too. melee_guard has NO forced drag any more (all zone boxes skipped = the beat waits: 235529 t 359.49 forced
  the stuck one again 0.2 s later). Q: in the zone a box on the leader's / a member's body is a monster
  (`_skip_box(players=False)`; only the crown's own box, `CROWN_BOX_PX` 20 round the crown read, is out; the pull target
  still skips bodies); a hover miss on a body (`_on_body`: on_player or within MEMBER_HIT_PX of a member's bar anchor in
  `targeting._team`, read every guard beat by `_read_team`) = a person (no_target, pet_skip_sec, followed: a member in the
  zone blocks no pull); combat's drag never refuses a guarding sword's proven lock (`_on_player`); frames.jsonl
  `zone.on_player`, drawn in zone/ pictures. P (report only): 17 approach_stuck, 8 behind the leader from our side, 6 beside,
  3 ours; compass E 8 / W 5 / N 2 / S 2 = the party in the way, not one fence side. FakeGame: a ground walk slides along a
  blocker (straight at it = stuck); C:\Tool\check_record.py counts a member's box as a zone monster (g34 record_ok False).
- rc13.11.42: `python tests/test_rc13_11_42.py` (build.ps1 runs it) + `tests/test_combat_e2e.py g37 g38` (prince sword
  mG1RN30H/rc131140_1215_2155/20261216_013754_hunt_dangchay, json: 165 approach_stuck "both" + 88 wall, 2 approaches in 563 s
  = the knight itself shut in a field) - melee_guard state TRAPPED: `melee_guard.TrapWatch` = `scan.trap_stuck_n` 3 stuck
  fights in a row (`TRAP_OUTCOMES` approach_stuck / wall) on 2+ monsters (feet off the leader's, > SKIP_PX apart) while our
  ground position (`MeleeGuard._pos` = char - Slide, fights included) stayed within `TRAP_MOVE_PX` 40; a kill resets.
  Escape (`_escape`, no monster picked but one hitting us within melee_reach_px while hp_falling): the trail (`_trail_note`,
  a point every TRAIL_STEP_PX over `scan.trap_trail_sec` 30) walked back in legs >= ESC_LEG_PX to trap_probe_px x
  ESC_OUT_SHARE, else / then the 8 directions of `scan.trap_probe_px` 80 (leader's way first), a direction that moves us
  -> "lead" (toward the leader's feet, minimap route waypoint); out = trap_probe_px off the trapped spot; a leg still
  `ESC_STILL_SEC` 1 = trap_leg_fail. `scan.trap_escape_max_sec` 30 still TRAPPED = event trap_stop, `state["self_trapped_stop"]`
  (red line `warn_self_trapped`), beep, `ctx.request_stop()`; a re-trap before that clock ran out (no kill) keeps it.
  Events self_trapped {n, monsters, trail, mode} / trap_leg_fail / trap_free {via trail / leader / lead_stop, s, moved} /
  trap_stop; summary self_trapped_n / trapped_s; walk_reason escape. The guard spot (`MeleeGuard._reachable`) needs a
  minimap way to the leader's feet: else nearer (0.66 / 0.33 of leader_stop_px) or turned +-45..180 deg
  (`GUARD_SPOT_TRIES`, event guard_spot_moved). FakeGame `walls` [((x1, y1), (x2, y2))] stop every walk (ground or drag);
  g38 record_ok False (check_record counts the trapped stand as idle with zone monsters).
  Bosung (prince sword mG1RN30H/rc131141_1216_0001/20261216_020142_hunt, json; e2e g39): T - a zone box whose hover says
  "person" (`targeting.last_reject` (why, blue name read) from `_not_target`; a hover_miss on a body reads
  `party_bars.name_near` on a fresh grab, `MeleeGuard._blue_at`) WITHOUT a blue name = skip why "body" for
  `scan.body_hold_sec` 3 (Hunt tab): no zone monster to fight (`SKIP_NOT_ZONE`), but `_body_held` keeps `_clean` from
  counting the zone clean - no pull trip, hovered again after; a blue name = no_target pet_skip_sec (blocks nothing). A trip
  turned back "zone_mob" within `QUICK_BACK_SEC` 1.5 = `_raise_clean`: pull_clean_sec x 2 up to `CLEAN_RAISE_MAX_SEC` 4
  (`clean_need`, event pull_clean_raise), back to the setting after a trip turned back for anything else; pull_out
  {zone_n, clean_s, clean_need, skipped [{p, why}]}. R - `combat._detour_point` moves a point on a box / a person
  (`on_player`, a team anchor within MEMBER_HIT_PX) / a minimap wall (`_ground_free`) by `DETOUR_SHIFTS` (+-0.35 rad round
  the leader's feet, then 1.35 x the radius), event detour `shift` (-1 = none free). FakeGame `player_names` draws a blue
  name over members (g34 sets it: its member must not block the pull).
  Bosung2 (prince sword mG1RN30H/rc131141_1216_0020/20261216_021539_hunt, json; 13 redrag no_hit all at 6.0-6.2 s with
  redrag_no_hit_sec 2.0: `swing_unreliable` + `self_active` lived on in ctx.state from the hunt before, no event) -
  `session.start` drops both, `combat.UNRELIABLE_NO_HIT_MULT` 1 (no_hit = redrag_no_hit_sec after the order). A guarding
  sword's fight is "hit" only on a trusted swing (after SWING_CARRY_SEC) or an EXP tick; `scan.no_hit_redrag_max` 2 no_hit
  orders without one = outcome `no_hit` (event no_hit_leave, lock_left unreachable, melee_guard STUCK_OUTCOMES: spot skipped
  `scan.no_hit_ban_sec` 2, next by the leader order). `combat._off_body`: a guarding sword's press point on a person
  (in_self / on_player) moves down its box `scan.body_margin_px` 8 at a time up to `BODY_LOW_PX` 32 (event drag_off_body;
  all on the body = kept, the no_hit rule decides). 021539 t 272.76: the "lock" was a purple-robed member, the knight
  swung at the spear orc by the tree (f_00243 / 244 / 246; chat_kill 두다-마라 오크); mark hovers did not move it.
- rc13.11.43: `python tests/test_rc13_11_43.py` (build.ps1 runs it; wizard DESKTOP-LQC72HT: 8 saved members for a party of 4,
  config_1216_1110 read when copied in, else a stand-in of its shape; prince sword mG1RN30H/rc131142_1216_1250/20261216_125250_hunt,
  json only) - Support: "Đọc khung Party" / "Dọn thành viên" (`support_panel.read_party(clean=)`) sync the list with the panel:
  `SupportFeature.absent_members(rows)` -> the saved members no row is (a grey row keeps its seat's member; no lit readable
  row / an unread lit name = nothing, why `support_sync_no_rows` / `_unread` on the tab), a yes/no box lists label + own
  buffs, `drop_members` (event member_drop); never in the hunt. `clean_members()` = dedupe only. `seats()` = member -> panel
  line of the last read ("dòng N" / "vắng" on each member block). A1 MAX_UNNAMED counts unnamed members ON the panel only;
  A2 `state["support_new_member"]` = lit lines without own buffs that get no timed party buff (yellow line + yellow seat
  label); heals reach everybody. Knight: `melee_guard.on_ui` - a box centre on the bottom HUD (`scan.hud_top_px` 690 at
  1280x960, 111 / 111 hovers there read ground), the minimap (`MINIMAP_UI`, while read), the skill column (`SKILL_UI`) or
  the party panel (`state["party_rows_n"]` from LeaderHome._read_leader_hp) is no zone / pull box and never hovered; a
  ground skip (hover_tries grounds) lasts at least `scan.ground_skip_sec` 3 and covers `scan.ground_skip_px` 30 (the
  rc13.11.40 2 s zone cap is that now); a box on / next to a person gets ONE more hover lower in it (`MeleeGuard._off_body`,
  body_margin_px steps to BODY_LOW_PX); a stuck fight counts for self_trapped only while we stand past leader_stop_px from
  the leader's feet. Replay estimate: HUD hovers 111 -> 0, stalls 531.4 / 541.7 gone, t 262 trap gone, ground share 48 -> 40 %
  (the 15 % target is not met: first hovers on member bodies with detect_conf 0.01).
- rc13.11.44 (multi-PC bước 1, docs/MULTI_PC_BUOC1.md): `python tests/test_rc13_11_44.py` + `E2E_VIRTUAL=1 tests/test_combat_e2e.py
  g1 g20 g29 g32 g36 g39` (build.ps1 runs both; comparison on real frames `python tests/multi_pc_buoc1.py [--doc]`) - one account
  in a ~956x717 window: `ctx.rect()` = `winapi/window.game_rect` = 1280x960 VIRTUAL px over the real client (`ClientRect.rw / rh /
  hwnd`, `to_screen` x sx = rw / 1280 and y sy = rh / 960 per axis, `to_local`, `contains`, `sub`) when `scan.virtual_frame` auto
  (client off 1280x960 by > 2 px) / on; then no resize (`fit_client(window, log, virtual)`), the real size in the log. Every grab
  is scaled to the virtual size (`capture.fit_virtual`, `scan.virtual_upscale` cubic: detector 94.9 % boxes kept vs linear
  89.9 %); `vision/capture.WindowGrabber` (SessionManager's grabber) = BitBlt from the window DC (`scan.capture_mode` auto / mss /
  bitblt; auto: a whole-client picture > 90 % black while mss sees one = mss for that window + event capture_fallback), one
  memory DC + <= `DIB_CACHE` 4 DIB sections per thread; module state `capture.MODE / UPSCALE / ON_EVENT / LAST_MODE / MS` set in
  session.start (shortcut: shared by every account). Screen -> local in combat goes through `_local` / `rect.to_local`; the
  virtual EXP crop is cut from the whole picture (a crop grabbed alone sat 1 px off). meta `client_real` / `virtual` / `scale` /
  `capture` / `upscale`, summary `capture_ms`. Main tab "Game" box: 3 combos with tooltips. Readers that drop at 956 px (not
  fixed): the minimap crown (party_minimap, 28 % same) and kill-line names in chat (82 %).
- rc13.11.45 (knight on ONE rule; bow / wizard untouched): `python tests/test_rc13_11_45.py` + the e2e g scenarios (build.ps1 runs
  both; knight replay estimate `python tests/rc13_11_45_replay.py` on 235529 / 020142 / 021539 / 125250 / 235812 / 124648, json) -
  melee_guard picks the zone monster whose feet are nearest the leader's (TIE_PX 20: then nearest us), hovers it, drags it and
  fights it to death; after a fight the next beat picks again from a new picture (right after a fight's end, `NEXT_DRAG_SEC` 1,
  the drag goes at once at any distance - what a mark did). Gone: the leader ring (leader_ring_px), near_tie_px, marks
  (mark_n / mark_sec: no hover of other monsters in a fight), leader_switch / walk_switch "leader" / near_switch, body hold,
  the off-body hover / press point (body_margin_px), redrag_why (drift / no swing), no_hit_redrag_max, swing_false_pct (the
  swing reader is read and summed, it decides nothing). C: ONE bad-spot skip (`MeleeGuard._skip`, event bad_spot {why, sec, n})
  replaces guard_miss_ban_max / zone_stuck_ban / wall_ban (guard) / no_hit_ban / ground_skip / body_hold / pet_skip:
  `scan.bad_spot_sec` 3 s, doubled while the same spot (`bad_spot_px` 30) fails again, at most `bad_spot_max_sec` 30; the
  FIRST cursor read decides (ground / corpse / person / no_target = a bad spot; hover_tries only while no cursor was read -
  124648: a tree box hovered 3 x every 3.5 s), a stuck fight (STUCK_OUTCOMES) and the no-damage cap too; a no_target /
  person skip follows its box (its history too); skipped spots are no zone monsters (the zone counts clean, the pull goes);
  the clean time counts only on the guard spot. D (combat.engage, `g` = a guarding sword): the same lock dragged again
  `redrag_no_hit_sec` after the last order without progress (the arrival next to it; an EXP tick = the order at once + the
  no-damage clock again), `melee_max_sec` from the first arrival without an EXP tick = outcome cap (a bad spot; ~10 % of the
  real kills take longer - the game keeps hitting what it was ordered on), melee_hard_cap_sec 40 stays; no attack_refresh.
  Hunt tab for a sword (`scan_panel.SWORD_HIDDEN` / `SWORD_ONLY`): the pull box (12 rows) + leader_feet_dy / redrag_no_hit_sec
  / guard_hover_settle_ms + the 3 bad-spot rows; bow / elf / wizard rows = `tests/data/hunt_tab_rows_e596930.json`. Every old
  field stays in ScanSettings (a .45 config opens in .41 / .44 and back: `test_config_both_ways` runs their models from
  `git archive`). Retired e2e g12 g22 g24 g25 g26 g39 (RETIRED); old unit tests print "retired in rc13.11.45" for their removed
  parts. Pictures of the Hunt tab: docs/ui_rc13_11_45/ (not committed).
  bosung2 (BUILD rc13.11.45.2; the e2e thresholds of e596930 back: idle_max 1.5, check_record on g6 / g20_fence, g9 one
  fight): (2) a guarding sword's lock within melee_reach_px but past MELEE_DIST that no order brought PROGRESS_PX nearer in
  approach_stuck_sec, no swing = one walk (+ the detour when its clicks stand), then `combat._no_reach` (event no_reach,
  outcome unreachable -> melee_guard bad spot); a zone holding ONLY such stuck spots takes them again
  `scan.zone_stuck_ban_sec` (hidden, 1.5) after the last fight (`MeleeGuard.mobs`, `self.retry`). (3) melee_max_sec without
  progress = `combat._cap_check`: one targeting.probe of the lock - a monster = dragged again (event cap_check attack), fight on
  to death / melee_hard_cap_sec; ground / corpse / person / no_target = "cap" (bad spot). Replay models it (a fight the record
  ended in a kill goes on). The rc13.11.37 in-reach redrag (rule 4, DRAG_STILL_SEC still, no swing) runs for a guarding
  sword again, REDRAG_MAX times, never its no_sword_lock exit (e2e g14 stood 2.8 s). g16 / g32 keep record_ok False (first hover to the ground skipped 3 s / no switch, rule 3).
- rc13.11.46 (knight only; bow / wizard / support untouched: the non-sword e2e give 99f5ec7's numbers): `python tests/test_rc13_11_46.py`
  + `tests/test_combat_e2e.py g40 g41 g42` (prince sword mG1RN30H/rc131145_1217_2057/20261217_231147_hunt + 231700_hunt, json; replay
  estimate `python tests/rc13_11_46_replay.py`, 8 records). Fix 1: a zone box with a party HP bar (`party_bars.head_bars`: every
  red framed bar but ours - `_red_bars` is shared with `members()`, unchanged) from `scan.head_mark_px` 35 (Hunt tab, sword only,
  "Khoảng trên đầu") over its top to `melee_guard.HEAD_IN_PX` 5 into it within `HEAD_COL_PX` 25 across, or a blue name
  (`name_near`), = a person (`melee_guard.person_mark`, `_person_marks` before the hovers): no hover, bad spot why person_mark that
  follows its box (FOLLOW_SKIPS), event person_mark; window from the 526 pick hovers of the 8 records (45 of 379 ground reads
  gone, 2 of 138 orcs lost: an orc whose top sits right under a member's bar). Fix 2: a lock not hit yet whose feet came no
  PROGRESS_PX nearer approach_stuck_sec from its first order (walk click or drag, `combat._near_since` - the fight clocks restart
  at arrival) with a zone monster B whose feet are within melee_reach_px of ours (`MeleeGuard._near_b`,
  ctx.state["guard_near_b"]) = `combat._near_switch` -> outcome near_switch (lock_left near_switch), A a bad spot, B hovered and
  dragged at once (`MeleeGuard._switch_near`), A counted abandoned only if still there ABANDON_SEC after B's fight. Hit = fought
  to death (bosung): `hit_a` (our swing, an EXP tick within melee_reach_px, or MELEE_DIST next to its live box redrag_no_hit_sec;
  event lock_hit) turns off near_switch / walk stall / no_reach / approach_stuck / the lost exits; a hit lock whose box went or
  whose cap check read ground = `combat._hit_lost` (a box within lock_track_px = it, dragged; one hover: attack = dragged, corpse =
  dead; ground and no box lock_lost_sec = outcome gone_hit, a death outcome, not a kill); melee_max_sec never caps a hit lock
  (only melee_hard_cap_sec / safety). Not met: 231147 t 57.9 (no orc detected before 61.4 s: the gap is the detector's, ~2.8 s
  estimated) and 231700 t 105.2 (a stranger with no bar / name still hovered once).
- rc13.11.47 (knight only): `python tests/test_rc13_11_47.py` + `tests/test_combat_e2e.py g43` (build.ps1 runs both; prince sword
  mG1RN30H/rc131146_1219_1308/20261219_130811_hunt (956x717, virtual frame) + rc131146_1219_1356/20261219_134444_hunt / 135251,
  json only; replay estimate `python tests/rc13_11_47_replay.py`, 11 records). (A) slow kills in the small window: NO bot change -
  the hover reads the attack cursor at the lock all fight (mapping right), fight_hz / probe gap / own swing share = the 1280 runs,
  the EXP reader ticks on exactly the frames whose EXP crop changed (100/100 at 956x717), the party's EXP %/min is lower too
  and the party had another 5th member: the game took longer. (B) the raised zone-clean wait: `scan.pull_clean_max_sec` 4.0
  (pull box, was CLEAN_RAISE_MAX_SEC), a kill puts `MeleeGuard.clean_need` back to pull_clean_sec (event pull_clean_reset;
  every quick turn-back of the 4 records came with 1-4 followers: real orcs walking in), `_person_marks` runs in `tick` before
  `_clean` (a person box kept resetting the clock), person-marked boxes go into frames.jsonl `zone.on_player`.
- rc13.11.48 (knight only): `python tests/test_rc13_11_48.py` + `tests/test_combat_e2e.py g44` (build.ps1 runs both; prince sword
  mG1RN30H/rc131147_1219_1611/20261219_162234_hunt, json only - no meta / hovers came with it; replay estimate
  `python tests/rc13_11_48_replay.py`, 12 records). t 17.4-33.2: after a fight `melee_guard.spot()` puts the guard spot on the
  line to us; we stood 34 px past it toward the leader, so the walk click (the spot itself) lay on our own sprite
  (`targeting.in_self`) - the game never walked, `home` stayed False: no clean count, no pull, no log. `scan.home_px` (was
  HOME_PX 30), `home_settle_sec` 1.0 / `home_settle_px` 100 (Hunt tab, sword only): walk clicks since we left the spot
  (`_away_t`) and no progress (`_still_s`: the way back not `PROGRESS_PX` 15 shorter - bosung: t 117.5 crept 86 -> 53 px in
  7 s, t 144.3 / 291.6 members on the spot) that long within that far, not FOLLOW, no zone monster (fought first) =
  `MeleeGuard._settle`: dir / stop_k move the spot to where we stand (event guard_spot_settle {spot_px, no_progress_s,
  leader_px, away_s, clicks, click}); standing off the spot = idle_detail why not_home + spot_px / clicks / click (the json
  had no per-click event: for the 60-100 px cases it cannot tell an ignored click from a slow walk). FakeGame `self_click_px`
  (a ground click that close to us does not move us), `walk_speed` (a ground walk's px/s), `_guard_run(lead_px=, spot_px=)`.
  162234 t 117.1: the orcs left of us are outside pull_view_pct until 122.1 (no meta came: defaults) - a trip, not <= 3 s.
- rc13.11.49 (bước 2: two accounts on ONE PC, two ~956x717 windows; hunting rules untouched): `python tests/test_rc13_11_49.py`
  + `python tests/test_two_accounts.py [kw kk stop user]` (build.ps1 runs both). The mouse lock is per INPUT OP, not per
  beat: `control/arbiter.InputArbiter.turn(ctrl, kind)` (re-entrant; every InputController move / click / button / key,
  the cursor read via `arbiter.thread_turn` bound by `bind_thread` in `session._run`); `beat()` takes no lock. Alone
  (one registered controller) = no clock read, no wait (the single-account e2e give 646db1e's numbers). With two: the
  owner keeps the mouse `InputSettings.lease_ms` 30 after an op (a read that lost it puts the mouse back first), at most `turn_max_ms` 250
  while another waits, a held button never hands over, `arbiter.urgent(ctx)` turns go first (survival.check_death,
  support heal / cure, melee_guard engage while HP falls or a box is at the leader); a new turn after another account =
  `InputController.on_turn`: our window to the front for a key / click / button (`GameWindow.bring_front`, event
  window_activate_fail; a hover / cursor read does not activate unless `InputSettings.activate_hover`) and the mouse
  put back for a read / button; nothing outside our client goes out (event input_outside), no key without the focus
  (key_no_focus), no spare button up (`InputController.shared`), a single op held > `hold_warn_ms` = input_hold_long.
  Per account: WindowGrabber (capture mode / upscale / on_event / last_mode / ms on the grabber), CursorProbe.last_* and
  yolox figures per thread, the DirectML child kept for both (`detect_proc.install(shared=)`). Stop watch: with 2+
  hunting, cursor travel between two watch reads with no bot move begun / ended in between (`controller.moves()`
  sequence + in flight, `SessionManager.bot_moves`), summed over `hotkeys.FREE_TRAVEL_SEC` 1 s, >= CURSOR_DRIFT = a person
  (stops all). Records `<stamp>_<account>_hunt`, meta accounts /
  window_title, summary `input_wait` {all, urgent, normal: p50 / p90 / max / n, activate_ms, outside, key_no_focus,
  long_holds}. UI (`AppSettings.multi` or MULTI_ACCOUNT_UI): Add / Remove / Start all / Stop all, "Xếp 2 cửa sổ"
  (`runtime/multi.arrange_layout`, `ArrangeSettings` client 956x717, left 0, top -1 = under the title, gap 8; the tool
  window in the strip under the games, else minimized), tab = character name / e-mail; settings per account, paired by
  the login e-mail in the title (`AccountSettings.login_email`, `multi.pair_windows`: not found / two windows / no e-mail
  = no start), one window = one tab. App-wide: language, stop key, arrange, input, multi. `console.dpi_aware()` at start
  (mss set per-monitor DPI at the first grab: the tool window jumped left on Start).
- Giai đoạn B/C (rc13, support wizard): `python tests/test_support.py` (simulated + records_game/mage_video: f5/ every 5 s,
  seg/ 300-340 s every 0.5 s, f2/ = the frames with hotbar page F2 open). Class wizard + `AccountSettings.support`
  (`SupportSettings` / `SupportSpell`, Support tab `ui/panels/support_panel.py`) -> `features/support.SupportFeature`
  runs instead of the hunt beat (never walks; `attack_idle` lets an idle wizard hunt like an elf). Priority: lowest HP
  under `heal_pct` (not grey) -> heal; MP < `mp_low_pct` = heals only; own buffs whose icon left the right-edge column
  (`vision/buff_column`, hotbar icon matched on the glyph plane, 0.7) -> again, duration 0 = learned (`learned`);
  party buffs by timer per member (`name_key`) x spell, `refresh_sec` early (`DEFAULT_BUFF_SEC` 120 s unmeasured).
  Target = click the NAME in the party panel (`vision/party_bars.read_panel`: rows 48 px apart from y 293, HP bar
  80-204, grey = no gold on the class icon, yellow frame = selected); checked before the key, 2 more clicks, else
  `target_fail`; the key waits the shared countdown (`hotbar.slot_ready`: white-glyph share vs the ready icon).
  Icons `lineage_auto/data/support/icons/` cut from the video's hotbar (winged_helm from the buff column). Events:
  heal / buff / buff_expired / party_hp / member_grey / cooldown_wait / page_switch / target_fail / mp_low.
- rc13.1: `python tests/test_support.py` + `tests/test_rc13_1.py` (records_game/mage/20261201_041633_hunt: the wizard
  ran as class prince). `SupportSpell.order` "key_click" (default, customer) = hover the name, key, wait the cursor to
  change (`support.CURSOR_WAIT` 0.5 s), click the name; no HP rise / countdown = RIGHT click (ESC is our stop key) +
  `target_fail`; "click_key" = the old select-then-key. Members by NAME picture (`party_bars.sig` / `sig_similarity`
  >= `SIG_SAME` 0.8; the old `name_key` took 5 values for one member): `SupportSettings.members` (`SupportMember`:
  own buff order / off, heal %, "self" = us), new name after `REGISTER_READS` reads, Support tab "per member" +
  "read party panel". Wizard = move_range 0 (`session.start`, class change); `party_bars.looks_wizard` (row 1 MP +
  crown) on another class = `state["wizard_suspect"]` red line, event `wrong_class`. meta `version` (`lineage_auto.BUILD`)
  + `support_enabled`.
- rc13.2: `python tests/test_rc13_2.py` — reach melee (prince / knight `attack_steps` > 1, `targeting.reach_melee`): a box
  in `in_hand_reach` (from the character) is never `out_of_range` (move_range / search_range only limit a walk);
  `scan.lock_keep` (-1 = class default: on for reach melee) + `lock_keep_hp` 50 -> `combat._keep_lock` skips every
  closer / hurt switch (event `lock_keep`) unless HP < lock_keep_hp with the monster <= MELEE_DIST; guard order off
  (nearest the character); party members (melee only, `party_bars.members` anchor + `MEMBER_DY` 40 = the member's
  box): a "ground" hover within `MEMBER_HIT_PX` 60 bans THAT member 10 s (followed frame to frame, event `member_ban`;
  its boxes within `MEMBER_NEAR_PX` 30 are not probed), a box on a member is probed last, never dropped (153638:
  46 -> 13 member probes, 0 attack hovers lost); `exploration._off_members` keeps home clicks 40 px off members (frame
  from `state["home_frame"]`); engage: hold on an in-reach lock that
  walks to melee = event `reach_too_far` + `_learn_reach`; summary boxes_per_frame / hover_not_monster /
  lock_flicker / lock_keep / switch / fight_fps, meta `lock_keep_enabled`. Slow detection (153638 / 155139, lock_keep
  only): box gone after `combat.GONE_DETECTS` 3 x `targeting.detect_period()` (1.5-4 s), the fast cursor death sign
  off (die box / kill line / corpse cursor only), ring_gone = `RING_STRIKES_KEEP` 3 reads without a sword AND no box
  at the lock, a reach prince shooting a lock in reach counts as hitting (no `unreachable`); detector fight
  `FIGHT_FPS_KEEP` 4/s, floor 2. Replay: 152424 `out_of_range_skip` <= 200 px for move_range 442 -> 0.
  Learned reach (elf 122442..153518): a range_walk under `SHORT_WALK_SHARE` 60 % of the set reach = reach_hold
  "short_walk", never under `LEARN_MIN_SHARE` 75 % (also clamped in `hand_reach_px`), dropped at `session.start`;
  Hunt tab shows set + in use, yellow when in use < set (152244 replay keeps 400 px).
  8b (152244): our body = `targeting.in_self` ellipse (+-`SELF_W` 30, `SELF_DOWN` 15 under .. `SELF_UP` 70 over the char
  point) instead of the SELF_R circle for targets (candidates, closer_than, preselect, retarget, hover spots,
  range_probe; `_detect`'s crowd / danger boxes keep the circle: check_idle_101941 lost 2 spells otherwise); a
  range_walk learns only for an attack click off our body and > MEMBER_PX from a member (`combat._no_proof`, reach_hold
  self / member / no_attack_hover); `targeting._not_target` (probe + quick_next, one grab after the hover): a member's
  blue name over the mouse (`party_bars.name_near`: H 116-126 glyphs >= 12 px tall, line centre +-45 px, 0 of 282
  real attack hovers flagged) bans that member, a catalog `no_attack` / `npc` name (슬라임 `slime_pet` in blessed_orc /
  fallen_blessed, template from f_00080) bans the spot; event `target_reject`.
- rc13.3: `python tests/test_rc13_3.py` (elf m6TSP63T/20261201_214113 + video 20261201_214230) — 1 click = 1 shot: a
  ranged hand attack (`engage_ranged`) clicks the newest box every `scan.attack_click_sec` (0.7 s, Hunt tab 0.4-1.5);
  the HOVER_SPOTS are hovered again only when the box is > `SAME_SPOT_PX` from where the sword was read or the last
  read had none (RECLICK_SEC gone); the lock follows the nearest box within `combat.RANGED_FOLLOW_PX` 80
  (`track_current(follow_px=)`, `targeting.pick_nearest`); `LOCK_NO_DAMAGE_SEC` 8 s without a damage sign (a fired
  spell; kills end the fight) = `no_damage_lock` + block 10 s; ranged cap `RANGED_CAP_SEC` 12. A standing class walks
  home only via `ExplorationFeature.home_ok` (`HOME_QUIET_SEC` 5 s since `state["fight_end_t"]` / a monster in reach,
  and a minimap position or the leader crown seen, else event `home_skip`), also in `session._walk_home`. Detector:
  no GPU 640 for the elf, elf fights at `ELF_FIGHT_SIZE` 320 <= `ELF_FIGHT_FPS` 2/s, `_cpu_guard` (> 85 % for 10 s =
  every rate -1, min 1, event `cpu_throttle`). `_blank_play_hud` also blanks x < 115, y 120-250 at 1280x960 (under the
  minimap / party buttons; wider cost solo monsters on the 001245 replay; a copy for YOLOX only, read_panel uses the
  raw frame). Red line `warn_wrong_map` (record.real_map's ground
  != the hunt map). Summary clicks_per_min / kill_fight_avg_s / clicks_per_kill (counts hand_clicks / kill_clicks).
  Orc archer data: `train/video_batches.py` + prelabel, docs/TRAINING.md 6.11.
- 해적섬 / orc_v5 data (04/12, docs/TRAINING.md 6.13 / 7.3): HuntMap + catalog `pirate_island` (no model yet:
  "warn_map_model"), HUD map templates pirate_island(_day).png, `session._watch_map` (every MAP_HUD_SEC, frames.jsonl
  `real_map_hud`, orange `warn_map_hud`; `python tests/test_map_name.py`); prelabel `--motion` / `--fill` /
  `--test-tail`; `train/hard_cases_batches.py` + `label_tool --only <list>` = review batches into one labels.json.
- Potions (PLAN 1.4b): `python tests/test_potions.py` (records_game/20261127_003555_hunt). Waits up to
  `PotionSetting.COOLDOWN_MAX` 3600 s (UI: seconds or minutes); `vision/hotbar.py` reads the open page and an
  empty ITEM slot (dark, p99 < `EMPTY_V`); `HealthFeature._out_of_potions` stops pressing a slot that reads empty
  twice, rechecks every `RECHECK_SEC`, event `potion_empty`, UI warning from `ctx.state["potion_empty"]`.
- 24/7 runs (PLAN 0.38): `python tests/test_24h.py` (frame cap ends the recording, not the hunt; 15-min record
  rotation; records/ kept under `record.max_gb`; session_log rotation; HUD lost = safe stop; RSS log).
- Map name bottom-left (PLAN 1.3b, `vision/map_name.py`, templates `data/map_names/` from `tests/build_map_names.py`):
  `python tests/test_map_name.py`.
- Remote stop (PLAN 0.28): `python tests/test_remote_stop.py` (Windows; SendInput mouse/ESC like TeamViewer ->
  `hotkeys.RemoteInputWatch` / ESC stop). Injected input while hunting with Interception = stop.
  Minimap (top-left, walkable grid / BFS / odometry): `vision/minimap.py`. The minimap is see-through: odometry
  correlates only the dark map marks (`minimap.odo_marks`, black-hat), `python tests/test_odometry.py` (PLAN 1.2b,
  records_game/20261126_192615_observe: 2 walks of 5 clicks = 10 clicks = 20 steps). Fight endings + unreachable: `features/combat.py`.
- GPU (PLAN 0.48): `scan.detect_provider` auto/cpu/gpu -> `yolox_mobs.PROVIDER`; wheel `onnxruntime-directml`. "auto" keeps
  DirectML only if it loads AND wins a speed race against the CPU at load (`PROBES`, log + meta `provider_probe`), else
  CPU (`FALLBACKS`). On DML the fight near crop runs every detect and an elf searches at 640. `python tests/test_provider.py`.
- Detect modes (PLAN 0.33): `python tests/eval_detect_modes.py [<record dir> ...]` — boxes/frame of the full 640
  frame against the adaptive mix, on the saved frames of real hunts. Run it before changing a detector default.
- Detection benchmark: `python tests/eval_detection.py [-v] [--conf X] [--size 416] [--roi] [--config X]` (recall / false
  positives / ms on `docs/game_reference` with `tests/data/monster_labels.json`). Run before/after any vision change.
  RULE (PLAN 0.39): a model becomes a default only after it is scored at the input the game PC runs —
  `--config <game PC lineage_auto_config.json>` reads its scan.input_size/detect_roi. orc_v2 won at 640 and lost at
  416 (the game PC's size): v19 found 2.3 boxes/frame vs 5.7 → blessed_orc is orc_v1 again, orc_v2 a 640-only variant.
- Detector thread (PLAN 0.31): `runtime/detector.DetectorThread` runs YOLOX non-stop (scan.detect_fps / input_size /
  detect_roi); `TargetingFeature._detect` reads its newest result (detects inline when it is None: tests, replays).
  PLAN 0.32: the defaults are the full frame at 640 again (the ROI at 416 saw a quarter fewer boxes); the automatic
  step down to a smaller input only fires when the thread cannot keep `scan.detect_fps`.
  PLAN 0.33 (the game stuttered: 5/s of 640 frames on 2 ONNX threads was ~1.7 cores): `scan.detect_fps` 2,
  `scan.detect_threads` 1 (set into `yolox_mobs.THREADS` before the first model load, in `session.start`), the rate
  drops 1/s whenever `detect_ms x fps x threads` passes `CPU_SHARE` (30% of a core), and with
  `scan.adaptive_detect` every *second* detect of a fight uses 416 + the play-area crop while searching stays
  640 (alternating costs 8% of the boxes, cropping every fight frame cost 17%: `tests/eval_detect_modes.py`).
  A fight announces itself through `ctx.state["fight_until"]`. One log line a minute carries ms, real fps,
  process CPU% (`time.process_time`, no psutil) and boxes/frame, and goes to events.jsonl as `detect_stats`.
  PLAN 0.34: rate and threads are split by what the bot is doing — searching never drops below `FPS_FLOOR`
  (2/s) and uses `scan.search_threads` (2, the full 640 frame needs them), a fight may fall to 1/s on
  `scan.detect_threads` (1). `yolox_mobs` caches sessions by (path, threads) because the count is baked in at
  build time. The log line and `detect_stats` carry one block per mode.
  PLAN 0.47: the near crop (0.46, +80 ms on the game PC) runs only in a fight, at most every `NEAR_EVERY_SEC` 2 s,
  and at once while `state["hp_falling"]` (survival). `ms` = full detect, `near_runs`/`near_ms`/`ms_total` apart.
- Hand attack first (PLAN 1.9, `python tests/test_attack_range.py`): `scan.attack_range` steps (0 = class
  `attack_range`: elf 15, others 1; UI 1-25; 1 = MELEE_DIST, more = isometric steps `vision/drift.screen_steps`, one step =
  (20, 10) px at 1280), `scan.spell_min_mp_pct` 70. `combat._spell_why`: spells only for danger / a crowd / out of
  hand reach / MP >= the threshold. A standing class (engage_ranged) holds on a monster in hand reach; the picture
  drifting > 1 step (`vision/drift`) = it walked -> `range_walk`. Hunt tab "measure attack range" =
  `features/range_probe.py`. Danger (0.47): no target is taken while the flag holds, one `danger` event per burst.
- Attack spells (PLAN 1.6 / 0.33 / 0.34): every catalog skill with `role: "attack"` is auto-castable
  (`skills/policy.attack_skill_ids`); each slot carries `min_mp` / `range_px` / `cooldown`
  (`config.AttackSkillSetting`). The client arms a targeted spell when the cursor turns into an aiming ellipse,
  so `cast_order` defaults to `key_click`: press the slot key, wait `CAST_CURSOR_WAIT` for the "cast" cursor,
  then click. No ellipse = the spell never armed — never click (that walks the character), record
  `spell_cast {ok: false}`, and after `NO_CAST_STRIKES` in a row pause spells for `NO_CAST_PAUSE`.
  Assigned in `ui/skill_setup_modal.py` (the live UI; `ui/panels/skills_panel.AttackSkillsPanel` is NOT wired up).
- Hotbar pages (PLAN 0.34): a slot is **(page, key)**, not a key — the game has pages F1/F2/F3 of F5–F12 and
  page F1 is full, so attack spells live on F2. Every feature presses through
  `BotContext.press_slot(page, key)` (the `HotbarPages` mixin, which test doubles inherit), never
  `input.press(key)`; it switches page first and remembers the open one in `state["hotbar_page"]`.
  `session.start` sets that to None and presses the home page once. Settings: `page` on
  `AttackSkillSetting` / `BuffSkillSetting` / `PotionSetting`, `skill_page` / `potion_page` / `return_page`
  on `HealthSettings`, `AccountSettings.home_page` for where a fight returns to. A config older than v16 has
  no page and reads as F1. Exclusivity between roles compares (page, key).
  Smaller inputs = `model/<name>_<size>.onnx` from `train/export_onnx.py --size` (only blessed_orc has 416/320).
- Orc model (PLAN 0.20): `tests/prelabel.py` (pick frames + box suggestions) → `tests/label_tool.py <rec> --review`
  → `train/train_orc.ps1` (GPU, `.venv_train` + `train/YOLOX`, not shipped) → `model/yolox_tiny_blessed_orc.onnx`.
  `HuntMap.trial=True` models are never packed by main.spec. See docs/TRAINING.md section 6.
- Field data from the game PC (PLAN 0.6): `runtime/recorder.py` writes `records/<stamp>_<observe|hunt>/`;
  read it with `python tests/analyze_records.py [--config <game PC config>] <dir|zip> [...]`, label with `tests/label_tool.py <dir>`, then
  `eval_detection.py --labels/--images`; export for training with `tests/export_dataset.py` (see `docs/TRAINING.md`).
- Build: `pyinstaller --noconfirm main.spec` → `dist/main/` (onedir; ship the whole folder).
- Target interpreter is 3.12. The code uses 3.12-only syntax (nested quotes in f-strings).

## Layout (package `lineage_auto/`)
```
winapi/      cursor bitmap hashing (aHash + MD5), window lookup, ESC hotkey (RegisterHotKey + Interception)
control/     InputBackend (Interception, pyautogui fallback), InputController, InputArbiter (mouse lock)
vision/      mss capture, YOLOX (yolox_mobs), HP/MP bar reader (stat_bar), nameplates, buff icons, poison, geometry
features/    HealthFeature (survival: heal, potions, danger, death), TargetingFeature, CombatFeature, BuffFeature
             (timer + "buff ran out" chat lines), CurePoisonFeature, ExplorationFeature
             (without the game minimap ExplorationFeature holds one walk direction DWELL_SEC and turns when the
             picture stops changing; the UI warns that the minimap is off)
runtime/     BotContext (per account), CursorProfile, AccountSession (thread + main loop), SessionManager,
             Stats (PLAN 4.1: counters -> Statistics tab + records/stats_<date>.json every 10 min)
config/      dataclass settings (AppSettings → AccountSettings), JSON store, v1/v2 config import
skills/      catalog (data/skills/skills_catalog.json + icons), role classifier, policy allow-list
characters/  Prince / Knight / Elf / Wizard — data only, currently identical behaviour
ui/          Tk MainWindow → AccountTab (Notebook: main/hunt/heal/skills/cursor/data/stats + bottom ControlPanel bar)
             → panels/*, SkillSetupModal, i18n (ko/en/vi). Window state in AppSettings.ui
hunt_maps.py hunt map → model/yolox_tiny_*.onnx
monsters.py  zone monster catalogs (data/monsters/*.json): names, label classes, zone → hunt_map; read by
             vision/name_reader.py (name over the hovered monster + chat kill lines, template matching)
app_paths.py frozen-vs-source path resolution
```

## Main loop (`runtime/session.py: AccountSession._run`)
Each iteration, while holding the mouse arbiter:
1. `cure.tick` — Cure Poison (388) when the HP bar fill turns green (2 consecutive reads)
2. `health.check_death` — reads HP/MP, heals (skill F5 by default, then potion), 3×0% = dead → stop.
   PLAN 0.3: HUD "HP:0" (2 reads) = dead → release everything, WARNING, 3 raw records/deaths/death_*.png, stop;
   a beat whose HUD HP is 0 presses nothing. HUD HP numbers *gone* 2 s after HP was under 50% is NOT a death
   (a loading / teleport screen or a dialog over the HUD looks the same, user 26/11): a dark screen (mean
   brightness < LOADING_DARK, night frames read 54-62) or a readable map name from another zone only restarts
   the timer; otherwise the hunt stops safely as SessionState.HUD_LOST (yellow "HUD lost", hud_lost_*.png, no
   death counted), the same state as the 60 s `session._hud_lost` disconnect rule.
3. `buff.tick` — timer-based rebuff of allowed `maintain_buff` skills; PLAN 2.1b: a chat line that announces a
   buff ran out (whole-line match against `data/chat/buff_gone/<skill_id>.png`, cut with
   `tests/build_chat_phrases.py`) clears that slot's timer, so it is recast at once (after healing)
4. `targeting.rehover_last` (keep the current lock) else `targeting.acquire`
   (YOLOX centers → hover each → confirm by the *attack* cursor hash)
4b. attack spells (page-aware, aiming-cursor gated): one slot per beat (`combat._pick_skill`, round robin over the enabled `attack_skills` whose
   own cooldown / `range_px` / `min_mp` allow it), cast with `cast_order` on the nameplate under the lock.
5. target → `combat.engage` (hold-left + drag auto-attack, follow the YOLOX box, attack skills
   on nameplates, ends on kill line / corpse cursor / lost / switch to a much closer monster / caps; melee = lock
   < 70 px + attack cursor + the box in the newest detection); nothing → `exploration.wander`.
   PLAN 0.32: a fight ends as soon as the box has been gone `BOX_GONE_SEC` (whatever the cursor says) or there was
   no attack cursor for `NO_SWORD_SEC` in melee range; a switch to a nearer box is hover-confirmed first.
   Kills (PLAN 0.31): one per chat kill line + one per corpse ending no line confirmed within 3 s (`combat._tally`).
   PLAN 0.39: no target + HUD HP falling + a box <= 70 px = `session._defend` (one hover, attack cursor required); `idle_gap` events;
   switch only while the lock is beyond MELEE_DIST; after a cast click/hold the box centre (no nameplate drop) and
   `CAST_GRACE`; the ellipse must change after the key (`cursor_before_key`); `spell_mp` = MP `MP_SETTLE` later;
   spells stop under `HEAL_MP_RESERVE`; `UNREACH_SEC` 1.5; minimap walks held 4-8 s (`minimap_keep`), `W_BACK`.
   PLAN 0.40: no click at all when the minimap route to the target reads "blocked" (outcome `wall`, spot
   blacklisted); the minimap cannot see a fence under ~70 px (inside the character arrow), so a lock within
   `NEAR_FIGHT_DIST` with the attack cursor on a live box gets `NEAR_UNREACH_SEC` 4 s (a hand kill takes 3.8 s)
   instead of 1.5 s, and a 10 s cap that never reached melee is blacklisted too. Safety (PLAN 0.50): HP -20% in
   2 s = danger -> heal/potion at once under 90% HP and KEEP FIGHTING (no class ever steps back, danger never ends
   or blocks a fight; a crowd is not danger, it only unlocks spells via `_spell_why` "crowd"); nothing left to heal
   with (no MP, no HP potion) under 80% HP = return scroll. `HuntMap.mp_hungry` warns when no MP potion is on.
   PLAN 0.50 gather (`features/lure.py`, melee + pull_mode + move_range, Advanced, off since Giai đoạn A): guard `scan.guard_steps` at home, trips
   out to `scan.lure_steps` giving each new monster PULL_HITS, home with `scan.lure_mobs` following (2 scans,
   `targeting.FOLLOW_PX`) / steps / `lure_max_sec` / HP < `pull_abort_hp`; tests in `tests/test_attack_range.py`.

## Conventions / gotchas
- Features only talk to their `BotContext`; never reach for globals. That is what makes
  multi-account work. New behaviour = new `features/*.py` + call site in `session._run`.
- Coordinates: "local" = game client area; convert with `ClientRect.to_screen`.
- Every long loop must call `poll_escape(ctx)` and check `ctx.running` so ESC stops it (it also stops the bot when
  the tool window takes focus, PLAN 0.7). Second stop key + `STOP` file live in `winapi/hotkeys.start_escape_threads`.
- Skill automation is gated by `skills/policy.py` (`AUTO_ENABLED_SKILL_IDS`,
  `MODAL_ASSIGNABLE_SKILL_IDS`, `USE_MECHANISM`). A skill not listed there is shown in the UI
  but never pressed. Add the id + mechanism there when wiring a new skill.
- One F-key = one job: `AccountSettings.enforce_skill_exclusivity` (buff > utility > attack).
- UI strings live in `ui/i18n.py` (both `ko` and `en` must have the same keys).
- `yolox_mobs._LAST_FIGURES` is module-global state (figures from the last detect call);
  targeting copies it right after each detect.
- `MULTI_ACCOUNT_UI = False` in `ui/main_window.py`. The runtime already supports several
  accounts; the referenced `docs/MULTI_ACCOUNT.md` was not part of the build.
- HP/MP come from the HUD text "HP:x/y" first (`vision/hud_numbers.py`, glyphs in `data/hud_glyphs/`,
  rebuild with `tests/build_hud_glyphs.py`), the bar reader is the fallback. `mp_template.png` was not
  shipped, so the MP *bar* fallback is off; with HUD numbers MP now does block casts at 0.
- New hunting ground: add a `HuntMap` in `hunt_maps.py` and put the ONNX in `model/`; its zone catalog points to it.
- Never hard-code monster names/classes: they live in the zone catalog (data/monsters), one file per zone.
- ESC is a global hotkey only while a hunt runs (`SessionManager.hunting()`); observe never captures keys.
  Stop/exit must go through `InputController.release_all()` (tracks held keys/buttons).
- `winapi/__init__` is lazy and `winapi/structs` tolerates no `ctypes.windll`: offline tools run off Windows.
