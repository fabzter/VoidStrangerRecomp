# Void Stranger — Boot lifecycle, global state, platform dependencies

Source: direct reading of decompiled GML, 2026-11-27.

## Boot sequence

1. `rm_00` is the first room (room order); `obj_begin` is placed there.
2. `obj_begin` Create: `alarm[1] = 16` — a ~16-frame splash delay.
3. Game Start event (`obj_begin` Other_2 — runs once when the game starts):
   - `global.script_grid = csv_to_grid("voidstranger_data.csv", true, "|", "~")` — loads the
     obfuscated text database into a ds_grid (dialogue/menus/text content).
   - `shaders_are_supported()` probe → `global.shaders_work`.
   - `set_palette(0)` — initial palette.
   - `application_surface_draw_enable(false)` — **the game does its own surface composition**;
     reconstruction must reproduce this or everything renders wrong.
   - `sprite_prefetch` on a handful of boot-critical sprites.
4. `obj_begin` Alarm_1: `room_goto_next()` → real game rooms begin.
5. `obj_game` (persistent controller) Create: `randomize()`, hardcoded version `"1.1.3.0"`,
   then a large global-state initialization block (~150 global vars).

## obj_game — the central controller

Events: Create, Destroy, Step_0/Step_1, Alarms 0-8, Other 3/4/5/11/69 (game end, room start/end
etc.), Draw 0/74/75/77 (GUI/end events), KeyPress 112-120 (**F1-F9 debug/help keys**).

KeyPress mapping (Windows virtual-key codes): 112=F1 (help), 113=F2 (timer), 114=F3 (steps),
115=F4 (fullscreen), 116=F5 (flicker), 117=F6 (?), 118=F7, 119=F8, 120=F9. Reconstruction must
map these to macOS key events identically.

## Global state inventory (obj_game Create, partial highlights)

- Meta/version: `global.vs_version` = "1.1.3" (parsed from hardcoded "1.1.3.0"), `global.mc_version`
- Display: `global.game_width=224`, `global.game_height=144`, language/font/text speed
- Game state flags: `locust`, `voider`, `giveup`, `limbo`, `pause`, `menu`, `inventory`,
  `voidrod_get`, `cantsave`, `stranger` (0/1/2 — character select), `loop`, `theend`
- Collectibles: `collect_memory`, `collect_sword`, `collect_wings`, `collect_endless` +
  `*_used` + `*_toggle` + backup variants — the four key items
- Cif (boss) state: `cifbatte_intro`, `cif_difficulty`, `cif_destroy`
- Misc progression: `merchant`, `puzzle`, `housespawn`, `universe`, `jumpscare`,
  `friend_easteregg`, `transparent`, `branecrash`, `hpdead`, `voidsong`, `lostfriend`,
  `floorvanish`, `exitbar_state`, `bullet_cancel`, `aftermath`, `finalwaltz`, `disentry`,
  `levscoring`, `eus`, `eus_cancel`, `titlescreen_phase`, `token_check`, `jewel_check`,
  `infinity_check`, `brane_error/x/y`, `fullreset`, `justice`, `justice_stall`, `failure`,
  `exit_eyecatch = 1402` (numeric sprite index!)
- `global.step_count` — the step counter (sokoban scoring)

## Platform dependencies (complete)

### Steam — 10 functions in 4 files, trivially stubbable

| Function | Used in | Purpose |
|---|---|---|
| `steam_initialised` | obj_game Step_0, scr_steam_achievement | gate all steam behavior |
| `steam_update` | obj_game Step_0 | per-frame callback pump |
| `steam_shutdown` | obj_game Other_3 (game end) | cleanup |
| `steam_set/get/clear_achievement` | scr_steam_achievement* | achievements |
| `steam_stats_ready` | scr_steam_achievement | readiness check |
| `steam_is_screenshot_requested`, `steam_send_screenshot` | obj_game Step_0 | F12 screenshot handling |
| `steam_utils_is_steam_running_on_steam_deck` | obj_game Create | platform detection |

Replacement plan (any runtime path): stub returning "not initialized"/0 — game degrades
gracefully. QoL option: implement a local achievement shim writing to a file. maclauncher has
a ready offline SteamAPI shim (SteamClient017) if we ever run the official runner.

### Windows-only behavior in GML itself

- KeyPress events use Windows VK codes — but GML vk constants are platform-agnostic in the
  runtime; a faithful runner maps them.
- `drag_window` custom chrome code (the game draws its own border?) — Vita port removed it;
  needs evaluation on macOS.
- `display_reset`, `window_get_x/y`, `window_set_position`, `display_get_width/height` —
  standard GML but runner implementations vary (this exact list is what the Butterscotch fork
  had to implement for VS).
- `ds_map_secure_save/load` — secure saves; implementation detail of the runner. Fidelity trap:
  save format must match `save.vs` byte-for-byte if we want save compatibility with the Steam
  version (wiki documents the format).
- `sprite_prefetch`/`texture_prefetch` — perf hints.
- Audio: `audio_group_stop_all`, `audio_group_set_gain`; music loop points in OGG streaming
  are a known reimplementation trap.

### Loose files the game expects next to the executable

- `voidstranger_data.csv` (text database, obfuscated — decoded in GML by `csv_to_grid`)
- `options.ini` (runner-written)
- saves in `%LOCALAPPDATA%\void_stranger\` → `~/Library/Application Support/void_stranger/` on macOS
  (runner-dependent path)

## Rendering notes for reconstruction

- `application_surface_draw_enable(false)` + manual surface pipeline: palette shader,
  fade shaders, wavy distortion — all 7 shaders are GLSL_ES and portable.
- Rooms are 224×144 native, scaled up to window. `pixel-perfect` scaling is a user QoL area.
- Perf-sensitive spots (from community ports): per-frame palette updates, surface-heavy FX,
  late-game instance spawn spikes.
