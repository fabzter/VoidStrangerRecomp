# Void Stranger — Semantic Reconstruction of the Game's Real Enums

GMS2 compiles enums to bare integers; UTMT re-infers small-integer usage as a synthetic,
**per-file** `enum UnknownEnum { Value_0..Value_N }`. The per-file declarations were
verified against usage in every file cited below (e.g. `obj_player_Step_0` declares
`Value_0, Value_1, Value_2, Value_6 = 6 … Value_23, Value_25 = 25 … Value_27`, which
expands to exactly the integers used in that file — 0,1,2,6..16,18..23,25..27, with 3,4,5,17,24
never appearing). The per-file enum is normally meaningless across files, **except** when the
values index the same runtime variable read/written across object instances
(`obj_player.state` read by enemies IS the same variable; `e_state`/`o_state`/`n_state`
belong to object families with copy-pasted or inherited state machines).

Evidence below is cited as `file.gml:line` in `decompiled/code/CodeEntries/`.

---

## 1. The player state machine (`obj_player.state`) — genuinely shared enum

`obj_player_Create_0.gml:15` initializes `state = UnknownEnum.Value_9` (spawn).
The state machine is one long `if/else if` chain in `obj_player_Step_0.gml` (lines 436–2376)
plus handlers for states 9/21/22/26/27 at lines 2173–2376. External writers across the whole
codebase set this variable too (80+ writes of `Value_0`, 2 of `Value_17`, 1 of `Value_25` —
plus many `with (obj_player) { state = ... }` blocks). Values 2,3,4,5,24 **never appear anywhere**
in any player file (neither as `UnknownEnum` nor as bare ints — verified); they are unused
holes in the original enum.

| Value | Inferred name | Evidence |
|---|---|---|
| 0 | **`PSTATE_FREE`** (idle/controllable) | Reads player input and transitions out (`Step_0:313–417`); sets directional sprites `spr_m_right/up/left/down` (`Step_0:476–490`); `obj_pause.can_pause = true`; buffered inputs are consumed only in this state (`Step_0:239`). ~80 external files reset the player to 0 after dialogs/cutscenes end (e.g. `obj_chest_Step_0:102`, `obj_enemy_cm_Alarm_2:5`, all `*_Alarm_1.gml` text objects). `obj_pause_Step_0:32` only allows pausing when `state == 0`. `obj_player_intro_Step_0:44` uses Value_0 as its idle state identically. |
| 1 | **`PSTATE_SWORD`** (sword attack, one-shot) | Entered when attacking an enemy with blade equipped + sword_toggle (`Step_0:1194–1198`); kills target enemy (`e_state = Value_11`), plays `snd_sword_stab`, destroys bullets, sets `sattack=true` (blade drawn in `Draw_0:59–62`), transitions to 14 (`Step_0:2135`). Falls through and re-runs every step until state changes — it is instantaneous. |
| 6 | **`PSTATE_HIT`** (hit by enemy) | Entered from bumping enemies in move-attempt (`Step_0:652`), from enemies' attack state (`obj_enemy_cm_Step_0` `state = Value_6` inside `e_state==Value_6` branch, ~line 189; also `obj_enemy_cr`, mon head, etc.), from `alarm[11]` (`Alarm_11:3`). Plays `snd_player_damage`, increments "Hits taken" record (`Step_0:1747–1751`), knocks the hitting enemy into `e_state = 9`, then falls through to 8 (over pit / floating) or 15 (dying) (`Step_0:1772–1817`). `exit_game.gml:26` counts quitting while in 6/8/15/16 as a sin. |
| 7 | **`PSTATE_PUSHSTUN`** (push recoil) | Entered after pushing a boulder/statue/NPC or bonking a wall in 11 (`Step_0:556/575/590/605/620/643`). 20-frame animation with rod extended (`s_extend_x/y`, `spr_a_*` sprites, `image_speed` frozen at `extend_time`) (`Step_0:1250–1310`); exits to 10, or to 25 if winged-floating lapses. `scr_lev_check` explicitly avoids overwriting state 7 with the "rod-exhausted" 20 (`scr_lev_check.gml` `case 1`). |
| 8 | **`PSTATE_FALLING`** (falling into pit) | Entered from 23 timeout (`Step_0:1599`), from 6 when over pit (`Step_0:1776/1817`), from float_state==2 wing-drop (`Step_0:2364`). Sprite becomes `spr_empty` + `obj_player_fall` effect + `snd_player_fall` (`Step_0:1672–1677`); increments "Falls" record; at counter ≥ 90 → 15. `obj_glassfloor_Step_0:79` and `obj_bombfloor_Step_0:57` shatter when the player is in state 8 — consistent cross-object read. |
| 9 | **`PSTATE_ENTER`** (room entry / spawn / blink-in) | Initial value in Create (`Create_0:15`); re-entered on room start in `Other_4:170` (with `alarm[5] = blink_time` → `Alarm_5` returns control after blink). Handler (`Step_0:2173–2187`): if `global.player_blink == 1` plays `spr_blink` fast, else slow `spr_m_down` idle + user9 event. `obj_player_intro_Step_0:280` uses 9 as its own inert/cinematic state identically (empty handler). |
| 10 | **`PSTATE_TURNEND`** (post-action recovery / enemy-turn wait) | Target of every completed move (`Step_0:759`), attack recovery (from 7/14), medal pickup logic runs here (`Step_0:1825–1863` — cc medals are only collectible while walking/turn-ending). Waits `waiting_limit` frames, performs user1 (enemy turn), sets `enemyturn_countdown = 2`, then → 0 and starts `alarm[0]` (input re-enable delay) (`Step_0:1864–1878`). `regain_control = false` during it. Confirmed by `Draw_0:7` grouping 0/10/11 as the "animated normal" states. |
| 11 | **`PSTATE_MOVEATTEMPT`** (move input → resolution dispatch) | Entered from 0 on directional input with `set_p_direction` set (`Step_0:332–415`). One-frame dispatcher: collision→7, boulder/statue/NPC push→7, enemy→6, pit→10 (wings) or 23 (stumble), free tile→10 after `x += p_move_x` (`Step_0:493–776`). Sets `didyamuv`, notifies `obj_enemy_cm.player_moved` and `obj_npc_parent.n_state = 2`. |
| 12 | **`PSTATE_BOULDERDIALOG`** (memory-whisper boulder talk) | Entered when attacking a boulder with Void Memory (`Step_0:1172`), opens textbox, waits for it to close then 16 frames → 0 (`Step_0:1206–1248`). Increments "Boulder talk" record. `obj_player_intro` uses 12 for its own textbox-wait state identically (`intro_Step_0:237`). |
| 13 | **`PSTATE_ATTACKSTART`** (attack input dispatch) | Entered from 0 on attack input (`Step_0:321`). Dispatcher: floor tile → store tile in `tile_str` + destroy + `snd_voidrod_store` → 14; pit → retrieve tile / place floor + `snd_voidrod_place` → 14; memory-sword hit enemy → 1; boulder + memory → 12; mural/chest/npc/cm → 18/19; invalid → `obj_question` + 20 (`Step_0:777–1204`). Copy-floor destroy reads `obj_player.state == 13` while the store executes (`obj_copyfloor_Destroy_0:3`) — consistent cross-read. |
| 14 | **`PSTATE_ATTACKRECOVER`** (rod attack recovery) | 20-frame hold after successful rod/sword attack with extended arm (`Step_0:1312–1351`), exits to 10. Endless-rod bookkeeping (`global.endless_used`) happens here. |
| 15 | **`PSTATE_DYING`** (death animation) | Hurt sprite + damage numbers (`Step_0:1897`), `scr_stop_music` chain, demon-court checks; at `deathtimer` → spawns `obj_player_dead`, → 16 (respawn timer set: `alarm[1]/[2] = 180` when permadeath, `alarm[4] = 30` otherwise) (`Step_0:1880–2006`). Voider branch (`global.voider`) restarts room or goes to 25 + `obj_player_eivaanpysty` instead. |
| 16 | **`PSTATE_CONTROLLOST`** (cutscene/game-over control lock) | Sprite hidden (`spr_empty`), nothing handled — pure passive lockout. Entered from death (`Step_0:1964/1970`), from all six demon-court accusation branches and limbo in room-start logic (`Other_4:8–195`). Cutscene/text objects restore 0 afterwards (the ~80 external writes). |
| 17 | **`PSTATE_FROZEN_EXTERNAL`** (unhandled freeze — externally driven) | **Written but never read anywhere.** `obj_enemy_cr_Step_0:101` and `obj_enemy_cr_segment_Step_0:104` set `obj_player.state = 17` while the gestalt-dragon enemy coils/kills the player (30-frame scripted kill, then the enemy itself forces `state = 6`). Since 17 has no handler, input processing is skipped (no state matches), the player is simply paralyzed in place. Effectively a "scripted death victim" marker. Low confidence on exact original intent — possibly a deprecated state repurposed as inert freeze. |
| 18 | **`PSTATE_CHESTOPEN`** (opening chest) | Entered when attacking a chest/sealchest facing up (`Step_0:1122–1145`), and chained from item-get states 22/26 (`Step_0:2230/2243`). Triggers `alarm[0] = 1` on the chest (open sequence); the chest eventually resets player to 0 (`obj_chest_Step_0:102`). `Draw_0:63` re-draws the player sprite in state 18 (item-pose). Empty handler in `obj_player_intro_Step_0:250` — consistent passive state. |
| 19 | **`PSTATE_TALK`** (dialog with NPC/mural/text) | Entered when attacking text/mural/NPC/cm (`Step_0:1110–1168`), triggers target's `alarm[0] = 1` (`talking = true` in `obj_mural_Alarm_0`, `obj_enemy_cm_Alarm_0`). Passive wait; text object's `alarm[1]` restores player to 0. `obj_player_intro` uses 19 for reading/talking with `spr_reading` sprites (`intro_Step_0:253–278`) — consistent. |
| 20 | **`PSTATE_STUNNED`** (failed-action confusion / rod-exhaustion stun) | 30-frame lockout after failed rod use (`obj_question` exclamation, `Step_0:840/846/1101/1107/1203`) or empty rod memory (`scr_lev_check` case 1). Counter → 0 (`Step_0:1353–1360`). Input buffer is explicitly allowed in 20 (`Step_0:271`) and `input_move_time_held` is reset in it (`Step_0:139`) — the classic "bump" recovery state. |
| 21 | **`PSTATE_SLEEP`** (sleep/wake sequence at rest spots) | Entered at room start when `ds_player_info[7,0] != 0` (`Other_4:175`), also from `obj_npc_friend_Other_4:64`. Long scripted sequence: `spr_sleep` (0–120) → `spr_wakey` (120–300) → `spr_enter` walk-out → 0 + `scr_savegame()` (`Step_0:2189–2224`). Matches `wake_speed`, `spr_sleep`, `spr_wakey`, `spr_enter` initialization in Create. |
| 22 | **`PSTATE_ITEMGET_VOIDROD`** (void rod pickup pose) | Set by `obj_voidrod_collect_Step_0:6` on pickup. Sets `spr_item` pose, clears rod-lockout flag `ds_player_info[8,3] = 0`, chains into 18 (`Step_0:2226–2238`). |
| 23 | **`PSTATE_STUMBLE`** (teetering at pit edge) | Entered when moving into a pit without wings (`Step_0:689`). Player half-slides toward the pit (`xslide/yslide`), `obj_sweat` spawns, and pressing the direction *back* within 48 frames cancels back to solid ground (`Step_0:1414–1559`); at counter 60 → 8 (fall) (`Step_0:1562–1600`). Demon heads/boulders check `state == 23` as `mon_grazeperiod` grace window — you can't be petrified mid-stumble (`obj_boulder_Other_16:12–28`, `obj_enemy_mon_head_Step_0:284`). |
| 25 | **`PSTATE_PETRIFIED`** (paralyzed / turned to gold / cinematic lockout #2) | Set by mon-head/demon statue glare (`obj_enemy_mon_head_Step_0:385–473`, `obj_boulder_Step_1:79/93`) — the player is flash-frozen, `spr_empty`, and `obj_player_golden` (gold statue) is spawned by the enemy's `alarm[11]`; also set when all levitating boulders turn hostile (`Alarm_8:26`), by `obj_enemy_cm` EX-kill (`enemy_cm_Step_0:498`), `obj_cif_death` (`Create_0:12`) and several cutscenes. **No handler in `obj_player` Step** — except the `float_state == 2` wing-failure branch which happens to reuse 25 as the "drop into pit while wingless" entry (`Step_0:2272–2364`, 61 frames → 8). Unhandled = total paralysis. |
| 26 | **`PSTATE_ITEMGET_LOCUST`** (locust pickup pose) | Set by `obj_locust_collect_Step_0:6` and `obj_npc_gor`/`obj_npc_friend` reward scripts. `spr_item` pose, chains into 18, triggers the collectible's `alarm[0]` (`Step_0:2240–2251`). |
| 27 | **`PSTATE_LEVCHECK`** (void-overload / Lev-statue re-evaluation lockout) | Set by `scr_lev_check` when void memory is over-drawn (`state = 27`, Lev statues angered). Handler (`Step_0:2367–2376`) just counts to 4 re-checks performing user11 (path-grid update). `scr_can_enemy_act` returns false while player state is 27 — enemies freeze during the resolution. `Other_15`/`Other_21` return to 0 when `lev_count == 0`. The debug message `"Lev check state... is this bad?"` suggests even the devs found this state fragile. |
| 2,3,4,5,24 | **unused holes** | Never read or written in any player file, any enemy file writing `obj_player.state`, or any script. Almost certainly enum members deleted during development (the original enum was contiguous 0–27). Candidates by position: 2–5 possibly early walk/attack variants, 24 possibly a pre-`float_state` wing state. **Do not invent names; keep as reserved.** |

### Cross-file consistency check (required verification)

* `obj_pause_Step_0:32` — pausing only in state 0 ✓ matches `PSTATE_FREE` = only controllable state.
* `obj_copyfloor_Step_2:7` / `obj_copyfloor_Destroy_0:3` — floor copying only in 0/13 ✓ matches FREE/ATTACKSTART.
* `exit_game.gml:26` — quitting during 6/8/15/16 counts as a demon-court sin ✓ (hit/fall/dying/court = "dying or dead" states).
* `exit_game.gml:34` — quitting during 13/14 with a special boulder present also counts ✓ (attacking states).
* `obj_glassfloor_Step_0:79` / `obj_bombfloor_Step_0:57` — fragile floors collapse under a falling player (8) ✓.
* `obj_enemy_mon_head` / `obj_boulder` glare checks treat 23 as a grace period and force 25 otherwise ✓.
* `obj_player_intro` and `obj_player_add` (both children of `obj_player_parent`) reuse **the same numeric meanings** for 0/9/11/12/18/19 — the enum belongs to the player object family, not just `obj_player` ✓.
* Enemy attacks set the player to 6 while the enemy itself goes to `e_state` 9 — the pair "player HIT / enemy ATTACKCOOLDOWN" is consistent across cm, cv, cr, bee, mon (see §3) ✓.

### Player state transition map (reconstructed)

```
9 ENTER ──(blink alarm[5]/user9)──> 0 FREE
21 SLEEP ──(300+ frames)──> 0 FREE
0 FREE ──dir input──> 11 MOVEATTEMPT ──┬─ free tile ──> 10 TURNEND ──(waiting_limit)──> 0
                                       ├─ wall/pushable ─> 7 PUSHSTUN ──(20f)──> 10
                                       ├─ enemy/npc ─────> 6 HIT ──┬─ over pit/wings-lost ─> 8 FALLING
                                       │                            └─ else ─────────────> 15 DYING ──(deathtimer)──> 16 CONTROLLOST
                                       └─ pit ───────────> 23 STUMBLE ──(60f or no escape)──> 8 FALLING ──(90f)──> 15 DYING
0 FREE ──attack──> 13 ATTACKSTART ──┬─ valid rod use ──> 14 ATTACKRECOVER ──(20f)──> 10
                                    ├─ sword hit ──────> 1 SWORD ──(instant)──> 14
                                    ├─ boulder+memory ─> 12 BOULDERDIALOG ──(textbox+16f)──> 0
                                    ├─ chest ──────────> 18 CHESTOPEN ──(chest script)──> 0
                                    ├─ npc/mural/cm ───> 19 TALK ──(text object)──> 0
                                    └─ invalid ────────> 20 STUNNED ──(30f)──> 0
22/26 ITEMGET_* ──(1 frame)──> 18 CHESTOPEN
(scr_lev_check) ──> 27 LEVCHECK ──(lev_count==0)──> 0
(enemy glare / mad levs / cm / cif) ──> 25 PETRIFIED  (no exit in player code; external scripts or death resolve it)
(enemy cr gestalt kill) ──> 17 FROZEN_EXTERNAL ──(cr script)──> 6 HIT
```

---

## 2. The menu element-type enum (`obj_menu` grid column 1)

Menu pages are ds_grids built by `create_menu_page(...)`; each row =
`[label, TYPE, payload, value, options_array]`. Column 1 (`ds_grid_get(ds_, 1, yy)`) is the
element type, dispatched in `obj_menu_Step_0:216–332` (execute) and `obj_menu_Draw_0:109–433`
(render). All per-file declarations verified (`menu_Create_0` declares 0–9, `menu_Step_0` 0–8,
`menu_Draw_0` 2–8 — consistent because each file only declares what it uses).

| Value | Inferred name | Evidence |
|---|---|---|
| 0 | **`MENU_RUN_SCRIPT`** | Execute branch: `script_execute(asset_get_index(col2))` — col 2 is a script-name string (`"resume_game"`, `"end_game"`) (`menu_Step_0:216–219`). Entries: RESUME/END GAME on main page (`menu_Create_0:33`). |
| 1 | **`MENU_PAGE_TRANSFER`** | Execute branch: `page = col2` (`menu_Step_0:220–239`) — col 2 is the target **page constant**. Entries: SETTINGS, EQUIPMENT, CONTROLTYPE etc. (`menu_Create_0:33/34/44`). |
| 2 | **`MENU_SLIDER`** | Input branch steps `col3` by ±0.1 clamped 0..1 (`menu_Step_0:45–52`); Draw renders a 10-pip slider bar with animated trailing icon (`menu_Draw_0:204–247`). Used for music/sfx/ambience volume with `"change_volume"` (`menu_Create_0:35`). |
| 3 | **`MENU_ARRAY_CYCLER`** | Input branch steps `col3` by ±1 clamped to `array_length(col4)-1`, with `<<`/`>>` markers and secret-option (`"SecretHOLD ****!!"`) hold-to-unlock logic (`menu_Step_0:27–44`, `menu_Draw_0:112–203`). Used for resolution, scaling, border color, flicker, movement mode, language (`menu_Create_0:36/41/42/45`). |
| 4 | **`MENU_TOGGLE`** | Input branch steps `col3` by ±1 clamped 0..1 — same code shape as 3 but a dedicated binary type; Draw renders ON/OFF texts (`menu_Step_0:53–60`, `menu_Draw_0:248–280`). Used for fullscreen, vsync, timer, counter, rest-shutdown (`menu_Create_0:36/46`). Distinct original member even though behavior overlaps 3 — the draw output differs (ON/OFF vs arbitrary strings). |
| 5 | **`MENU_KEYBIND_CAPTURE`** | Input branch reads `keyboard_lastkey`, rejects reserved keys, assigns to `variable_global_set(col2)` (e.g. `"key_up"`) (`menu_Step_0:61–72`); Draw renders key names UP KEY/Z/ENTER… (`menu_Draw_0:281–353`). |
| 6 | **`MENU_LOCKED_ITEM`** | Execute branch: **empty `case` — does nothing** (`menu_Step_0:294–295`); Draw: nothing (`menu_Draw_0:428`); also excluded from the confirm-sound (`menu_Step_0:210`). Used by the equipment page initial `"?????"` rows (`menu_Create_0:43`). Crucially, `scr_loadmenu.gml` rewrites rows to type 4 (TOGGLE) once the item is discovered and to type 6 while hidden (`scr_loadmenu:35/43/51/59/67/75`) — confirming 6 = locked/inert placeholder, 4 = active toggle. |
| 7 | **`MENU_SPECIAL_ACTION`** (memories album) | Execute branch: `draw_memories = true` + user3 event (`menu_Step_0:296–301`). Only used for the MEMORIES entry on the main page (`menu_Create_0:33`). |
| 8 | **`MENU_PADBIND_CAPTURE`** | Input branch polls gamepad buttons `gp_face1..gp_padr` and assigns `cb` constants (`menu_Step_0:73–…`); Draw renders controller button icons (`menu_Draw_0:354–427`). Used for all `ctrl_*` rows (`menu_Create_0:45`). |
| 9 | **`MENU_PAGE_SYSTEM`?** — see warning | Never dispatched as an element type in Step/Draw. Its only occurrence in Create is as the **column-2 payload** of the MEMORIES entry (`[scrScript(82), Value_7, Value_9, 417]`) — i.e. it is a *page constant*, not an element type. See warning below. |

### ⚠ Critical reconstruction warning — TWO enums collapsed into one

The menu files use `UnknownEnum.Value_N` for **two different domains**:

1. **element types** (grid column 1) — values 0–8 as tabled above;
2. **menu page constants** (grid column 2 payloads of type-1 entries, and targets of dynamic
   rewrites like `menu_Step_0:349–356`).

Evidence: the settings page entries `[AUDIO, TRANSFER, Value_2]`, `[GRAPHICS, TRANSFER, Value_3]`
store what must be *page ids*, while `Value_2`/`Value_3` simultaneously mean SLIDER/CYCLER
element types. GML has no namespaces-per-use; the original game most likely had **two separate
enums** (e.g. `menu_element` and `menu_page`, or plain constants for pages), and UTMT merged
them because both are small ints in the same file. Corollary: `menu_Step_0` line 349–356 writes
`ds_grid_set(ds_settings, 1, 4, UnknownEnum.Value_0/1)` — dynamically converting the last
settings row between RUN_SCRIPT ("resume_game") and PAGE_TRANSFER — which proves column-1
values 0/1 are the real element types, while the `page` variable indexes `menu_pages[]` positionally.

Smoking-gun evidence of the enum collapse: `menu_Step_0:349–356` rewrites the last settings row
at runtime. On the title screen (`rm_0`/`rm_stg_menu`/`rm_cc_menu`) it becomes
`[label, type=Value_0 (RUN_SCRIPT), payload="resume_game"]`; in-game it becomes
`[label, type=Value_1 (TRANSFER), payload=Value_0]` — where the payload `Value_0` is a **page
constant** (main page), proving the same `UnknownEnum.Value_0` token serves both domains in one
file.

Also note: `menu_pages` array order is `[main, settings, graphics, audio, controls, language,
equipment, control_type, controller]` — audio/graphics are **swapped** vs. their settings-page
transfer values (audio=2, graphics=3), so transfer targets and array indices disagree in the raw
decompilation. Either the page constants were numbered in creation order (main=0, settings=1,
audio=2, graphics=3, …) while `page` indexes the array positionally, or one side is a UTMT
artifact; treat transfer targets as suspect until checked against runtime behavior. Similarly,
`menu_Step_0` compares `menu_pages[page] == 9` — a raw ds_grid id literal, almost certainly a
UTMT-inlined `ds_menu_controller` constant (the 9th-created grid). `ds_menu_system` exists
(`menu_Create_0:46`) but is **not** in `menu_pages` — an orphan or legacy page.

---

## 3. Other cross-file shared state machines

### 3a. Enemy `e_state` (obj_enemy_parent family — cm, cv, cc, cf, cg, cl, co, cs, ct, bee, nm, invisiblemon, floormaster, mon_head…)

Verified consistent across `obj_enemy_cm_Step_0` (45 uses), `obj_enemy_cv_Step_0` (44),
`obj_enemy_bee/cf/co/cs/ct/nm` (~20 each). Player turn-end sets all enemies to `e_state = 14`
(`obj_player_Step_0:2150–2165`), and `scr_can_enemy_act` gates everything on `e_state == 14`
(plus player not in state 27).

| Value | Inferred name | Evidence |
|---|---|---|
| 0 | **`ESTATE_IDLE`** | Waiting between turns; overlap-check kills (enemy/boulder/npc overlap → 11) (`cm:130–150`, `cv:31–41`); re-entered after every action resolution. |
| 6 | **`ESTATE_ACT`** (move/attack execution) | Entered from the cycle decision when target tile holds player or is free (`cm:168/172`, `cv:49/53`); executes the grid move or attacks player (`state = PSTATE_HIT`) / npc (`n_state = 3`) / pushes boulders (`o_state = 10`) (`cm:186–279`). |
| 9 | **`ESTATE_ATTACKCOOLDOWN`** (post-attack aggression pause) | 60-frame wait facing the player, faster `image_speed` (`cm:280–306`, `cv:103–112`); entered after hitting the player or an NPC. Also set on the enemy by the player's hit reaction (`obj_player_Step_0:1760`). |
| 11 | **`ESTATE_DYING`** | `event_perform(ev_user4)`, explosion + blood effects, `instance_destroy()` (`cm:307–313`, `cv:113–117`); also the mimic's suicide-by-dialog path (`cm:652`). |
| 12 | **`ESTATE_FALLING`** | Over a pit: spawns `obj_fall` effect with the enemy's directional fall sprite, destroys self (`cm:343+`, `cv:118+`). |
| 14 | **`ESTATE_CYCLE_START`** (turn granted) | Written by the player at end of its turn (`obj_player_Step_0:2154`); `scr_can_enemy_act()` returns true only for 14. Not handled as a persistent branch — consumed immediately by the decision logic. |
| 15 | **`ESTATE_SKIP`** (blocked/no-op turn) | Entered when the enemy is boxed in or `player_moved == false` edge cases (`cm:176/255`, `cv:54`); immediately falls back to 0, effectively skipping the action (`cm:314–317`). cv uses 15 for its "move then wait" resolution too (`cv` `x += e_move_x … e_state = 15` — moves once then idles). |
| 17 | **`ESTATE_PUSHING`** | cm-only: entered when the mimic shoves a boulder or bonks a wall (`cm:218/240/249`); 20-frame recovery using `spr_push_*` sprites (directional sprite block keys on `e_state == 17`, `cm:23–113`), then → 0. Mirrors the player's own PUSHSTUN (7) timing. |
| 3 | **`NSTATE_HIT`** *(cross-family leak)* | Appears in enemy files only as the value written **into NPCs** (`n_state = 3`) when the enemy attacks them (`cm:196`, `cv:78`). It is not part of `e_state` semantics — it belongs to the npc family enum (see 3c). |

### 3b. Pushable-object `o_state` (obj_boulder + obj_token_push, obj_tot_mural, obj_demonlords_statue, obj_npc_tail_*, and — verified same semantics — interactable pushables obj_dream_letter, obj_birthcertificate, obj_enter_door…)

The player (and enemies) write `o_state = 10` + `o_move_x/y` into whatever they push
(`obj_player_Step_0:507/511/570/585/600/615/634`; `obj_enemy_cm_Step_0:212`).

| Value | Inferred name | Evidence |
|---|---|---|
| 0 | **`OSTATE_IDLE`** | Zeroes movement, checks for pit beneath (`boulder_Step_0:106–114`). |
| 5 | **`OSTATE_FALLING`** | Entered when over/atop a pit; counter runs, then the object falls (`obj_fall` effect) — for dream_letter at counter ≥ 9 → 13 (`dream_letter_Step_0:50–59`). `obj_boulder` uses 5 as its generic fall/respawn state (`boulder_Step_0:745+`). |
| 9 | **`OSTATE_SHAKING`** (agitated/awakened) | 60-frame tremble with fast `image_speed` (boulder forms 3/5; also the Lev statue wake/attack glare states and the b_form 7 mon glare warning: `boulder_Step_0:665–712`, `boulder_Other_16`, `boulder_Step_1`). Enemy files write `o_state = 9` into boulders to enrage/wake them (`obj_enemy_bee/cf/lock/mon_head/tan`). |
| 10 | **`OSTATE_PUSHED`** | The one-frame "being pushed this frame" dispatch state: resolves wall/pit/free-tile exactly like the player's 11 (`boulder_Step_0:115+`, `token_push_Step_0:10`, `tot_mural_Step_0:5`, `demonlords_statue_Step_0:6`, `dream_letter_Step_0:24`). |
| 13 | **`OSTATE_GONE`** (fallen/removed aftermath) | dream_letter/interactables: post-fall terminal state (`dream_letter_Step_0:60`). Low confidence as a *shared* name — only the letter/door family uses it; it may be family-local. |
| 6/8/14 | **floor-family local** | `obj_glassfloor`/`obj_bombfloor`/`obj_explofloor` reuse `o_state` with their own meanings: 0 IDLE, 6 STEPPED_ON/degrading, 7 RESET one-shot, 8 SHATTERING (spawn pit + `obj_shatter`, destroy), 14 COUNTDOWN/ARMED for bombfloor (fuse timers at `bombfloor_Step_0:69–111`). Treat as a **separate enum** (`floor_state`) during reconstruction — the overlap with boulder values (6/8 mean nothing to boulders) is coincidental small-int reuse. |

### 3c. NPC `n_state` (obj_npc_parent family — incl. obj_enemy_cr, the gestalt dragon, which inherits obj_npc_parent)

| Value | Inferred name | Evidence |
|---|---|---|
| 0 | **`NSTATE_IDLE`** | Wait; pit/overlap checks (`cr_Step_0:31–43`). |
| 1 | **`NSTATE_MOVING`** | Grid step + segment spawning (`cr_Step_0:63–87`). |
| 2 | **`NSTATE_ACT`** (turn granted) | Set by the player on **all** `obj_npc_parent` after each player move (`obj_player_Step_0:679/752`); dragon copies player direction and moves (`cr_Step_0:44–61`). Parallel to enemy `e_state` 14. |
| 3 | **`NSTATE_HIT`** | Written by attacking enemies/player (`cm:196`, `cv:78`); dragon dies explosively and deals damage to player (`cr_Step_0:89–100`). |
| 4 | **`NSTATE_FALLING/KILLING`** | Over-pit fall; the cr variant also freezes player into `PSTATE_FROZEN_EXTERNAL` (17) during the scripted kill (`cr_Step_0:102–128`). |
| 7 | **`NSTATE_GONE`** | Terminal inert state after death (`sprite_index = spr_empty`) (`cr_Step_0:97/130`). |

### 3d. obj_cc_medal phases (bare-int state machines, NOT UnknownEnum)

`medal_phase` (collected/collectible medallions in cc mode, `obj_cc_medal_Step_0`):
`0 = MEDAL_UNCOLLECTED` (overlap by enemy/boulder → 2), `1 = MEDAL_COLLECTED_SPIN` (spin-up, depth 10, user1 at 24f — pitch-scaled `snd_token_collect` chain scoring in `obj_player_Step_0:1830–1856`), `2 = MEDAL_DESTROYED` (dissipate anim then destroy). `shine_phase` is a 0/1 strobe flag. Values are plain ints, not part of any UnknownEnum inference — included because the collectibles were named in scope.

---

## 4. Confidence-rated renaming table (for reconstruction)

Suggested enum namespaced as in the original author's probable style (GMS2 enums are global —
the original was most likely one enum per family, e.g. `enum pstate` / `enum estate`).

### `player_state` — shared by obj_player, obj_player_intro, obj_player_add

| Int | Suggested identifier | Confidence |
|---|---|---|
| 0 | `pstate.free` | ★★★★★ |
| 1 | `pstate.sword` | ★★★★★ |
| 6 | `pstate.hit` | ★★★★★ |
| 7 | `pstate.pushstun` | ★★★★☆ |
| 8 | `pstate.falling` | ★★★★★ |
| 9 | `pstate.enter` | ★★★★★ |
| 10 | `pstate.turnend` | ★★★★☆ (alt: `pstate.wait`) |
| 11 | `pstate.moveattempt` | ★★★★☆ (alt: `pstate.moving`) |
| 12 | `pstate.bouldertalk` | ★★★★☆ (alt: `pstate.textboxwait`) |
| 13 | `pstate.attackstart` | ★★★★☆ (alt: `pstate.attack`) |
| 14 | `pstate.attackrecover` | ★★★★☆ |
| 15 | `pstate.dying` | ★★★★★ |
| 16 | `pstate.nocontrol` | ★★★★☆ (alt: `pstate.cutscene`; Create inits `nocontrol_speed` which fits) |
| 17 | `pstate.frozen` | ★★★☆☆ (externally-imposed, no handler — possibly a deprecated enum member reused as inert lockout) |
| 18 | `pstate.chest` | ★★★★☆ (also the shared "item display" pose sink for 22/26) |
| 19 | `pstate.talk` | ★★★★★ |
| 20 | `pstate.stunned` | ★★★★☆ (alt: `pstate.failrecover`) |
| 21 | `pstate.sleep` | ★★★★★ |
| 22 | `pstate.itemget` (voidrod) | ★★★★☆ |
| 23 | `pstate.stumble` | ★★★★★ |
| 25 | `pstate.petrified` | ★★★★☆ (covers glare-gold + cinematic locks; wing-drop reuses it internally) |
| 26 | `pstate.itemgetlocust` | ★★★★☆ |
| 27 | `pstate.levcheck` | ★★★★☆ |
| 2,3,4,5,24 | *(reserved — never used)* | — |

### `menu_element` — obj_menu column-1 types

| Int | Suggested identifier | Confidence |
|---|---|---|
| 0 | `menutype.run_script` | ★★★★★ |
| 1 | `menutype.transfer` | ★★★★★ |
| 2 | `menutype.slider` | ★★★★★ |
| 3 | `menutype.cycler` | ★★★★★ |
| 4 | `menutype.toggle` | ★★★★☆ (binary cycler variant) |
| 5 | `menutype.keybind` | ★★★★★ |
| 6 | `menutype.locked` | ★★★★☆ |
| 7 | `menutype.special` (memories) | ★★★★☆ |
| 8 | `menutype.padbind` | ★★★★★ |
| 9 | *(not an element type — page constant leak, see §2 warning)* | — |

**Plus a separate `menu_page` constant set** (0=main, 1=settings, 2=graphics, 3=audio, 4=controls,
5=language, 6=equipment, 7=control_type, 8=controller) whose values collide with the type enum in
the decompilation — untangle per the §2 warning before renaming anything in `create_menu_page` calls.

### `enemy_state` — obj_enemy_parent family

| Int | Suggested identifier | Confidence |
|---|---|---|
| 0 | `estate.idle` | ★★★★★ |
| 6 | `estate.act` | ★★★★☆ |
| 9 | `estate.attackcooldown` | ★★★★☆ (alt: `estate.aggro`) |
| 11 | `estate.dying` | ★★★★★ |
| 12 | `estate.falling` | ★★★★★ |
| 14 | `estate.cyclestart` | ★★★★★ |
| 15 | `estate.skip` | ★★★★☆ (alt: `estate.wait`) |
| 17 | `estate.pushing` | ★★★★☆ (cm-specific) |

### `object_state` — pushables (boulder/token/mural/statue/letters)

| Int | Suggested identifier | Confidence |
|---|---|---|
| 0 | `ostate.idle` | ★★★★★ |
| 5 | `ostate.falling` | ★★★★☆ |
| 9 | `ostate.shaking` | ★★★★☆ |
| 10 | `ostate.pushed` | ★★★★★ |
| 13 | `ostate.gone` | ★★☆☆☆ (letter/door family only — possibly local) |
| *(floor objects use their own `ostate` meanings 0/6/7/8/14 — treat as separate `floorstate` enum)* | | |

### `npc_state` — obj_npc_parent family

| Int | Suggested identifier | Confidence |
|---|---|---|
| 0 | `nstate.idle` | ★★★★☆ |
| 1 | `nstate.moving` | ★★★★☆ |
| 2 | `nstate.act` | ★★★★★ |
| 3 | `nstate.hit` | ★★★★★ |
| 4 | `nstate.falling` | ★★★★☆ (cr doubles it as scripted-kill) |
| 7 | `nstate.gone` | ★★★☆☆ |

---

## 5. Values still unknown / open questions

*(2026-11-28 addendum — questions 1, 3, 4 and 5 below are resolved in §6: the floor states form
`fstate`, `prin_state` is one machine with the battle clones' `enemy_battle_state` forming
`battlestate`, the menu value 9 is proven dead data, and the player-state holes 2–5 are the
prototype's directional move states. Question 6's string cipher has since been decoded
(`tree/textdb/decoded.csv`), which is exactly what enabled the §6 evidence. §5 stays as the
historical record of the pre-beautification analysis.)*

1. **Player states 2, 3, 4, 5, 24** — unused holes. Nothing reads or writes them in the entire
   codebase. They were presumably real states in early development (2–5 sit between SWORD and HIT,
   suggesting early combat states; 24 sits between STUMBLE and PETRIFIED, suggesting a scrapped
   wing/fall variant — `float_state` 0/1/2 handles that logic as plain ints instead). No recovery
   possible from code alone.
2. **Player state 17** — write-only freeze used solely by the cr-dragon kill script. Whether the
   original enum member had real behavior elsewhere (dead code eliminated by the compiler?) is
   unknowable from the VM decompilation; recommend `pstate.frozen` as a neutral name.
3. **Menu value 9** — only a page-constant leak, no element-type meaning found. The original
   `menu_page` enum's exact membership (is there a page 9 = system?) can't be settled because
   `ds_menu_system` never joins `menu_pages`. The `menu_pages[page] == 9` comparisons are almost
   certainly a UTMT artifact where the constant `ds_menu_controller` (the 9th-created grid) was
   inlined — verify against disassembly before finalizing.
4. **`o_state` 13 and floor states 6/7/8/14** — whether these belong to one original `ostate`
   enum (with holes) or several per-family enums cannot be proven; values don't overlap in
   meaning, so either reconstruction compiles. Recommend separate enums per family.
5. **`prin_state` (dream battle)** — values 0–7 exist (`obj_dream_battle_Step_0`) as the princess's
   battle-move/HP-phase enum, but only 1 and 7 are ever *written* in the Step file; the rest are
   presumably set in the object's Alarm/Other events or by battle-phase scripts. Its strings are
   ciphered (`scrScript(1323–1330)`), so member names stay unknown without decoding the CSV cipher.
6. **String cipher** — `voidstranger_data.csv` content is substitution/obfuscation-encoded
   (`scrScript` rows like `'uZX6IZ'` for menu labels); the decode key lives somewhere in the
   startup scripts (`obj_begin` chain) and was not needed for this analysis, but unlocking it
   would firm up every ★★★★☆ menu/player-state name tied to UI text.

---

## 6. Beautification pass — the unknownvalue residue resolved (2026-11-28, task 9)

The canonicalization pass (tasks 1/2) placed every value the family evidence could not prove
into the conservative catch-all `enum unknownvalue` (members `unknown_N = N`, integer-identical
by construction). This section resolves that residue: **310 references in 59 files**, census
`unknown_5:52, unknown_6:44, unknown_0:41, unknown_4:38, unknown_1:29, unknown_2:24, unknown_7:22,
unknown_14:21, unknown_3:19, unknown_8:12, unknown_11:4, unknown_10:2, unknown_9:2`.

The core finding: the residue is not one enum at all. It is **six independent small-int state
machines** the family tables structurally could not place (they were the *exclusion* objects of
the canon pass — battle objects, floor objects, `obj_enemy_5`, `obj_player_testtest`), plus a
permanent residue of genuinely machineless values. Every file's unknownvalue uses interact with
exactly one machine (per-file uniform, verified against the live corpus), with exactly one mixed
file (`obj_player_testtest_Step_0` — split line-level below). Promotions: 301 of 310 references.
The string cipher being decoded since §5 was written (`tree/textdb/decoded.csv`, verified against
known menu labels RESUME/SETTINGS with the row-offset `scrScript(N) = csv row N-1`) is what turned
several machines from guesswork into proven evidence.

### 6.1 `battlestate` — the dream-battle enemy-mood machine (129 references)

`enemy_battle_state` in the four battle clones (`obj_battle_dummy`, `obj_battle_dreamXI`,
`obj_battle_lev`, `obj_dreamIII_battle`) and `prin_state` in `obj_dream_battle` are **one
machine**: identical transition logic in every clone's `Alarm_1` (the `{4,1}` attack alternation
with `charge_buildup` counting to a forced 3 → 6 → 2 → 4 cycle), identical Step-event dispatch
shape, identical taunt-table ordering `[0,1,4,5,3,6,2]` in every Step file, only sprite/script/
flavor constants differing. In `obj_dream_battle` the princess IS the enemy side of the frame,
which is why her machine is the enemy one under a different variable name. External reads/writes:
none (verified — `enemy_battle_state` appears in exactly the 20 files of the 4 clones,
`prin_state` in exactly the 5 files of `obj_dream_battle`).

| Int | Member | Evidence |
|---|---|---|
| 0 | `battlestate.intro` | Create-event init (`battle_dummy_Create_0:43`); exited exactly once in battle_phase 0 when both actors reach their marks → 1 + `e_battle_reveal` + white flash + `snd_judgment` (Step walk-in); never re-entered. ★★★★☆ |
| 1 | `battlestate.wait` | PASSIVE standoff: Step dispatch for 1 returns to `battle_phase 1` with NO attack; taunt line "[Princess' Wrath scorns you]" / "[Void Lord Bee waits for your next move]" — the enemy watching, not acting. Alternates with 4 in Alarm_1. ★★★★☆ |
| 2 | `battlestate.exhausted` | **Proven by taunt text**: "[...] is exhausted... Now is your chance!" — the vulnerability window; sits after 6 in the cycle, uses `rest_buildup` bookkeeping in Alarm_1 before returning to 4. ★★★★★ |
| 3 | `battlestate.charge` | **Proven by taunt text**: "[...] is readying an all-out attack!" / "gauges you"; forced write when `charge_buildup >= 3` in Alarm_1, immediately transitions to 6. ★★★★★ |
| 4 | `battlestate.attack` | The NORMAL attack: every clone's Alarm_5 damage resolution splits 4 vs 6, with 4 dealing the normal damage (dummy 1, dreamXI 1010, dreamIII 3/99, dream_battle `g_hp 1`); taunt "lashes out!" / "leaps at you". `obj_battle_lev_Alarm_3` re-arms 4 explicitly while hp > 0. ★★★★★ |
| 5 | `battlestate.defeat` | Written by every clone's Alarm_3 when enemy hp ≤ 0 together with the battle-end sequence (battle_phase 8 + fade); taunt "[Princess' Wrath] has finally subsided" — unreachable on the defeat path in most clones (enemyTimer frozen), leftover flavor for the same state. ★★★★☆ |
| 6 | `battlestate.berserk` | The HEAVY attack: same Alarm_5 split, 6 dealing 7× the normal damage in dummy/prin/dreamIII (1111 vs 1010 in dreamXI); taunt "[...] is going berserk!" / "leaps at you with rage!"; reached only through 3's charge tell. ★★★★★ |
| 7 | `battlestate.stalemate` | `prin_state`-only: written when `gshield_counter >= gshield_limit` — the player turtling behind DEFEND too long; Alarm_7 records outcome `ds_player_info[7,1] = 2` (distinct from win 0 / loss 1) then `room_goto_next` — the princess leaves an unwinnable fight. Its taunt slot is scrScript(1330) = "[Princess's Wrath is too bored to continue...]" — a perfectly on-theme stalemate line (the princess bored of the turtle); scrScript(1331) = "ATTACK" is the separate player-menu label used in the battle_phase dispatch (evidence record corrected 2026-11-28: an earlier version of this cell conflated the two rows). ★★★★☆ |

Attack-cycle reconstruction: `{wait, attack}` alternating normal turns → forced `charge` tell →
`berserk` heavy hit → `exhausted` player opening → back to `attack`.

### 6.2 `bstate` — the demon-court boss trio machine (67 references)

`obj_baal`/`obj_cifer`/`obj_zero` `.state` — one enum shared by all three bosses (same integers,
same branch structure; `obj_baal_Step_0` is the full reference machine, cifer subtracts the
baal-only branches, zero subtracts the act branches — classic copy-paste inheritance). External
writers: `obj_demoncourt`'s alarms (the conductor) and the two end cutscenes, each writing
`.state` inside `with(obj_zero/cifer/baal)` — same machine, never their own.

| Int | Member | Evidence |
|---|---|---|
| 0 | `bstate.idle` | `spr_idle`, frozen. ★★★★★ |
| 1 | `bstate.leavestart` | One-frame primer into 4 (`spr_fade` + `image_speed = 3` + immediate transition); written only by `obj_demoncourt_Alarm_5` — the mass exit after judgment, all three at once. ★★★★☆ |
| 2 | `bstate.perform` | The demon's signature gesture during its accusation beat: baal spins (`spr_spin` + alarm → 3), cifer adjusts glasses (`spr_glasses` + alarm → 0); written by demoncourt Alarm_3/Alarm_8 at each demon's beat and by both end cutscenes at counters 106/300. ★★★★☆ |
| 3 | `bstate.posestart` | Baal-only one-frame primer into 6 (pose held for `alarm[2]` beats). ★★★★☆ |
| 4 | `bstate.leave` | Rise-and-vanish exit: y increases toward 64 (exact mirror of 5's descent), terminal transition to 7. (`exit` rejected as a member name — GML statement keyword.) ★★★★☆ |
| 5 | `bstate.arrive` | The entrance: `spr_fade`, y decreases toward 32 with deceleration, then → 0; written by demoncourt Alarm_1 one demon per accusation beat and by both end cutscenes at counter 16 with the `snd_logo` sting. ★★★★★ |
| 6 | `bstate.pose` | Held pose state after the spin (`spr_pose` frozen, alarm returns to 0). Zero has no 2/3/6 branches at all — correct, zero never performs in these scenes, evidence the members are semantic rather than per-object. ★★★★☆ |
| 7 | `bstate.hidden` | Create-event init in all three bosses AND the terminal state of the exit: `spr_fade`, frozen, offstage. ★★★★★ |

### 6.3 `courtstate` — the obj_court backdrop curtain machine (7 references)

`obj_court` (the throne-room backdrop) — **vestigial**: the object is never placed in any room
and nothing external writes its state (verified zero room references; the bosses draw the court
backdrop themselves). Its Step machine is nonetheless unambiguous: 7 frozen-closed initial,
0 = image_speed ramping toward 3 then → 6 (opening → open), 2 = ramping down toward 0 then → 7
(closing → closed). The writes of 0/2 exist nowhere — a dead machine whose branch semantics are
still readable code, so promotion is honest reconstruction rather than invention.
`courtstate.opening=0, closing=2, open=6, closed=7`.

### 6.4 `fstate` — the fragile floor tile machine (52 references)

This is the "separate unrated floor enum" the §3b footnote and §5 question 4 anticipated: `obj_glassfloor`/`obj_bombfloor`/
`obj_explofloor` `o_state` plus `scr_chainreaction` (reads `ibombfloor.o_state`).

| Int | Member | Evidence |
|---|---|---|
| 0 | `fstate.intact` | Create-event init in all three; the untouched tile. ★★★★★ |
| 6 | `fstate.triggered` | Stepped-on state shared by glass and bomb: glass cracks (`o_hp` decrement per step-off, 0 survives), bomb TRANSFORMS into explofloor on step-off; bombfloor's shine/tick overlay draws only in state 6; chainreaction treats state-6 bombfloors as live (`ichar = "1"`). ★★★★★ |
| 7 | `fstate.reset` | Glass-only, dead write: a one-frame branch unconditionally restoring 0 — a reset-to-intact hook never invoked anywhere. Behaviorally unambiguous despite being dead. ★★★☆☆ |
| 8 | `fstate.shatter` | Glass-specific consumed state: `mp_grid_add_cell` + spawn pit + `obj_shatter` + destroy; Destroy event gates tile-unlock recording on `!= 8`. ★★★★★ |
| 14 | `fstate.exploding` | The chain-detonation in progress: explofloor enters it immediately when stepped on (`scr_chainreaction` + 14 in Create's collision check), both bomb/explo Step propagate it into all 4 neighbors (explofloors unconditionally, bombfloors only if state == 6) with tinkering-gated timing, spawn pit + vanish effect + destroy. Destroy events gate unlock recording on `!= 14`. ★★★★★ |

### 6.5 `e5state` — obj_enemy_5's private machine (10 references)

`obj_enemy_5` (the spr_cd creature) was estate-excluded by canon because its machine shares only
the idle/dying integers with the enemy-parent machine — and that mirroring is deliberate design
lineage, not coincidence:

| Int | Member | Evidence |
|---|---|---|
| 0 | `e5state.idle` | Same integer AND same meaning as `estate.idle` — `spr_r` idle anim. ★★★★★ |
| 8 | `e5state.contest` | Vestigial dead branch: compares `e_size` vs `other.e_size`, loser → 11 — but `other` is meaningless in a plain Step event and nothing writes 8 anywhere. A leftover collision-event devour/contest behavior. ★★★☆☆ (dead/vestigial, documented) |
| 10 | `e5state.hit` | Hurt flash (`spr_hurt_r`, 24 frames) → back to 0, or → 11 if `e_hp == 0`; written by obj_player_testtest's attack broadcast. Integer differs from estate/nstate hit — documented. ★★★★☆ |
| 11 | `e5state.dying` | Exact integer AND semantic match with `estate.dying`: spawn explosion + destroy — strongest lineage evidence these enums were one design family. ★★★★★ |

### 6.6 `tstate` — obj_player_testtest, the prototype player machine (36 references)

`obj_player_testtest` is never placed in any room — a prototype/test-harness player object whose
`state` machine is the clearest window into the game's development history this corpus offers:

| Int | Member | Evidence |
|---|---|---|
| 0 | `tstate.free` | Input poll + movement dispatch, exact structural match with `pstate.free`. ★★★★★ |
| 1 | `tstate.attack` | Z-press attack state; the prototype's is swordless (shipping `pstate.sword`=1). ★★★★☆ |
| 2 | `tstate.move_right` | `press_r_only` → `p_direction = 0` + state 2 — discrete grid move. ★★★★★ |
| 3 | `tstate.move_left` | `press_l_only` → `p_direction = 1` + state 3. ★★★★★ |
| 4 | `tstate.move_up` | `press_u_only` → `p_direction = 2` + state 4. ★★★★★ |
| 5 | `tstate.move_down` | `press_d_only` → `p_direction = 3` + state 5. ★★★★★ |
| 6 | `tstate.hit` | Hit flash then `room_restart` — same integer as `pstate.hit`. ★★★★★ |
| 7 | `tstate.blocked` | Wall-collision stun pause — same integer as `pstate.pushstun` (both collision-reaction states, behavior not identical: lineage, not equivalence). ★★★★☆ |
| 8 | `tstate.falling` | Falling into pit → `room_restart` — same integer as `pstate.falling`. ★★★★★ |
| 9 | `tstate.spawn` | Initial state with Alarm_0 → 0 after 48 frames — the spawn-in freeze, same integer as `pstate.spawn`/`enter`. ★★★★★ |

**This answers §5 question 1.** Values 2,3,4,5 — the holes in shipping pstate — ARE the four
directional move states. The prototype moved in discrete directional steps (2/3/4/5 per
direction); shipping movement became free/continuous inside `pstate.free`/`moveattempt`, the
discrete states were deleted, and the holes remained. The exact integer matches for 0/1/6/8/9
(and near-match 7) prove the lineage rather than the coincidence: five independent integer
matches across two machines do not happen by accident in a 0–9 enum.

`tstate` is a separate enum rather than a pstate extension deliberately: testtest never ships,
and adding `move_right`/… to pstate would misrepresent the shipping enum whose 2–5 are holes.

### 6.7 The permanent residue — documented non-promotions (9 references)

Conservative cases stay unknown. That is a valid permanent state, and forcing names onto them
would be fabrication:

1. **`unknownvalue.unknown_5` ×7 + `unknownvalue.unknown_10` ×1** — `obj_player_testtest_Step_0`'s
   `with (all) { e_state = ... }` broadcasts. The test harness shouts a state value at EVERY
   instance indiscriminately (with(all) creates `e_state` even on objects that never had one).
   The value has no coherent cross-machine meaning — it is machineless test poking, not evidence
   of any enum. (unknown_10 coincidentally equals `e5state.hit` — but the target set is literally
   `all`, not enemy_5, so the write is not e5state evidence.) These lines are excluded line-level
   from the testtest promotion; the file's own `state` machine promotes fully to `tstate`.
2. **`unknownvalue.unknown_9` ×1** — `obj_menu_Create_0:33`'s MEMORIES row payload
   `[scrScript(82), menutype.special, unknownvalue.unknown_9, 417]`. §2/§5.3 suspected a
   page-constant leak; the beautification pass disproved even that: the special-type execute
   branch (`obj_menu_Step_0:296–304`) and draw branch (`obj_menu_Draw_0:430`) BOTH ignore the
   payload entirely — the memories album opens unconditionally. The 9 is **dead data** in a
   declarative row, and dead data cannot be named. It stays unknown forever, documented here.

After migration `unknownvalue` therefore holds exactly three members: `unknown_5 = 5`,
`unknown_9 = 9`, `unknown_10 = 10`. The other ten synthesized members (0,1,2,3,4,6,7,8,11,14)
migrated fully into the six semantic families and were removed from the declaration — unused
enum members are inert compile-time constants, and removing them keeps the catch-all honest
(any future unknownvalue member is once again a genuinely unplaced value).

### 6.8 Compile-legality notes

Member names duplicate across enums by design (`idle` in nstate/ostate/estate/bstate/e5state,
`hit` in pstate/nstate/e5state/tstate, `dying` in pstate/estate/e5state, ...): GMS2 enum members
are scoped to their enum (`estate.idle` ≠ `ostate.idle` as constants), and the canon decls
already shipped `dying` in both pstate=15 and estate=11 through a booting artifact. Every
emitted reference uses the qualified form `family.member`; bare-member collisions with corpus
variables (`charge`, `pose`, `hidden`, ...) are compile-neutral because members are never
referenced bare anywhere in the corpus (verified: the already-booting artifact's decls carry
`shaking`/`special`/`sleep`, which ARE bare-assigned as variables in the live corpus, with zero
interference). `exit` was rejected as a member name because it is a GML statement keyword —
`leave`/`leavestart` substituted, matching the pstate `attackstart`/`attackrecover` compounding
style. The data.win differential gate and the Igor compile + boot verify are the end-to-end
proof; enums compile to bare integers, so the rename is semantics-neutral by construction.
