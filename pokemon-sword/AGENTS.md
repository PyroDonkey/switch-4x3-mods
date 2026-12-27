# Agent instructions: Pokémon Sword and Shield 4:3

Read the root [`../AGENTS.md`](../AGENTS.md) first. This file is the **source of truth for the current state** of the Pokémon Sword and Pokémon Shield mods (Sword unless Shield is named); [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) is the dated log of how it got here (its values may be superseded). The general method is in [`../docs/aspect-ratio-guide.md`](../docs/aspect-ratio-guide.md).

## Game and target

- Base Title ID `0100ABF008968000`, Update Title ID `0100ABF008968800`, **version 1.3.2 only** (CNMT version `458752`), build ID `A3B75BCD3311385AEED67FBEEB79CBB7BF02F471`.
- Target test setup: Eden (yuzu family) on Windows with Graphics > Aspect Ratio > **Force 4:3**.
- Mod folder (Sword): `mod/Native 4x3 Aspect Ratio/` = `exefs/1.3.2.pchtxt` + `romfs/bin/appli/**/*.arc` (758 changed archives) + `README.txt` (ships with the mod; holds no install steps, only the link to `README.md#install`).
- Installed for testing at `%APPDATA%\eden\load\0100ABF008968000\Native 4x3 Aspect Ratio`. Sync with the game closed: `robocopy "pokemon-sword\mod\Native 4x3 Aspect Ratio" "%APPDATA%\eden\load\0100ABF008968000\Native 4x3 Aspect Ratio" /MIR`.
- Releases: tag prefix `pkmnsw`, one release with two zips (`variants` in `.github/release-games.json`: `PKMNSW-…` for Sword, `PKMNSH-…` for Shield).

### Pokémon Shield

- Base Title ID `01008DB008C2C000`, Update Title ID `01008DB008C2C800`, **version 1.3.2 only** (CNMT version `458752`), build ID `A16802625E7826BF83B6F9708E475B912A9AB7DF`. `.text` `0x00000000`-`0x01900FC0` (0x90 longer than Sword's); `.ro` and `.data` ranges as Sword's.
- **UI:** all 3,958 files under `romfs/bin/appli` (807 `.arc`) are byte-identical to Sword's, so the same build applies. Every layout rule and finding below holds for Shield.
- **3D patch:** same constructor, same six perspective sites, same caves. The seven camera functions differ from Sword's only in relocated `bl` targets. Sites 1-4 and the constructor are at Sword's addresses; sites 5 and 6 are 0x30 later: `0x00CDBC54` (function `0x00CDBAB0`) and `0x012B7890` (function `0x012B7490`), as are their gaps. Never apply Sword's `.pchtxt` addresses to Shield.
- Mod folder: `mod-shield/Native 4x3 Aspect Ratio/` (760 files; `romfs/` identical to `mod/`'s, own `.pchtxt` and `README.txt`). Eden load folder: `%APPDATA%\eden\load\01008DB008C2C000\Native 4x3 Aspect Ratio`.
- Statically verified and **confirmed in Eden (Windows) 2026-12-27** at the start of the game (maintainer's report: looks good; the logged session runs from boot to the name screen). **Not yet run on a native runner or on Android.**
- Code tools take `--game shield` and read `PKMNSH_MAIN_BIN`; without `--game` they mean Sword. `gen_aspect.py` and `verify_pchtxt.py` keep separate address tables on purpose.
- Any UI change must be built into both mod folders; `diff -rq` of the two `romfs/` must stay empty.

## Local inputs (outside the repo)

| Input | Where it comes from | Used by |
| --- | --- | --- |
| `exefs/main` (1.3.2) | `<workspace>\extracted\exefs\main`, extracted from base + v1.3.2 update NSP with `nstool` | `nso_to_bin.py` |
| Flat image `main.bin` (1.3.2) | `python tools/nso_to_bin.py <main> <workspace>\extracted\main.bin`; point `PKMNSW_MAIN_BIN` at it | `gen_aspect.py`, `verify_pchtxt.py`, `xref.py` |
| Merged RomFS (1.3.2) | `<workspace>\extracted\romfs` (`bin\appli\**\*.arc`, 807 `.arc` files), extracted with `nstool --basenca`; point `PKMNSW_ROMFS` at it | `find_toplevel.py`, `dump.py`, `analyze.py`, `build.py`, `verify.py` |

## Build and verify

Python 3.14, plus `capstone` and `lz4` for the code tools. Do not use `-I` for scripts that need `capstone` or `lz4`. Layout tools use stdlib only.

```powershell
# Code patch: regenerate 1.3.2.pchtxt and verify against main.bin
$env:PKMNSW_MAIN_BIN = '<workspace>\extracted\main.bin'
python pokemon-sword/tools/gen_aspect.py
python pokemon-sword/tools/verify_pchtxt.py

# Shield: same tools, its own image and mod folder
$env:PKMNSH_MAIN_BIN = '<shield workspace>\extracted\main.bin'
python pokemon-sword/tools/gen_aspect.py --game shield
python pokemon-sword/tools/verify_pchtxt.py --game shield
python pokemon-sword/tools/test_cave_equivalence.py --game shield --baseline "pokemon-sword\mod\Native 4x3 Aspect Ratio\exefs\1.3.2.pchtxt" --baseline-game sword

# UI layouts: build changed .arc files outside repo, verify, then mirror into mod/
$orig = '<workspace>\extracted\romfs\bin\appli'
$out  = '<workspace>\work\out1'
python pokemon-sword/tools/find_toplevel.py $orig
python pokemon-sword/tools/build.py $orig $out
python pokemon-sword/tools/verify.py $orig $out
robocopy "$out\romfs" "pokemon-sword\mod\Native 4x3 Aspect Ratio\romfs" /MIR
python pokemon-sword/tools/verify.py $orig "pokemon-sword\mod\Native 4x3 Aspect Ratio\romfs\bin\appli"

# Repo policy check
python scripts/check_repo.py
```

| Script | Use |
| --- | --- |
| `nso_to_bin.py <main> <out.bin>` | Decompress NSO to flat memory image (`offset_shift 0x100` addresses equal flat-image offsets) |
| `xref.py <bin> 1900F30 <addr...>` / `--float <v> --ro-start 1901000` | Find AArch64 `ADRP` + load/add references in `.text` |
| `gen_aspect.py [--game sword\|shield] [out] [--main-bin <bin>]` | Generates `exefs/1.3.2.pchtxt`; with `main.bin` verifies original words and that every cave word is in a usable `.text` gap |
| `verify_pchtxt.py [--game sword\|shield] [file] [--main-bin <bin>]` | Disassembles every enabled line, follows each hook through its gap chain and checks the cave sequence, that every byte is inside `.text`, no stray addresses, no native-runner-rewritten instructions, original bytes and the gap rules. Needs the game's `main.bin` (`--text-only` skips the image checks and cannot tell whether a cave overwrites game code) |
| `gaps.py [--game sword\|shield] [--main-bin <bin>]` | Gap rules shared by the two tools above (zero run after `ret`/`b`/`br`, ends on 16 bytes, no branch/literal target) and the native-runner instruction check; run alone it surveys `.text` gaps (82,580 usable, all 4-12 bytes) |
| `test_cave_equivalence.py --baseline <old.pchtxt> [--new <pchtxt>] [--game shield --baseline-game sword]` | Unicorn: runs every hook in the old and new patch from identical states (21 aspects incl. both bounds, NaN, inf; 3 flag states; 3 numerators) and requires identical registers and flags, plus a reference-model check; refuses the wrong game image or caves on non-zero words. Needs `unicorn` (development only) |
| `lyt.py` | Uncompressed SARC / v9 BFLYT / BFLAN reader (handles `cpt1`, stride-40 `prt1`, `bflan`-to-`bflyt` ownership) |
| `find_toplevel.py [<orig_appli>]` | Classifies all 807 `.arc` archives (top-level vs intra-arc `prt1` parts) and writes `tools/toplevel.txt` |
| `dump.py [<orig_appli>] <query> [--parts]` | Prints full pane tree, materials/textures, `prt1` refs, and `bflan` animations for matching `.arc`(s) |
| `analyze.py [<orig_appli>] [filter] [--all]` | Prints positioning panes, fill candidates, and FLPA animations across top-level layouts |
| `build.py [<orig_appli>] <out_dir>` | In-place builder: writes only changed `.arc` archives to `<out_dir>/romfs/bin/appli/` and `<out_dir>/build_report.json` |
| `live_probe.py [--wait] [--watch S] [--read OFF LEN]` | Read-only probe of the running Eden process (Windows, needs `PKMNSW_MAIN_BIN`): finds the live game image (Eden keeps a second, unrelocated copy; the live one has a populated GOT), checks every enabled `.pchtxt` line is present in memory (57/57 on 2026-11-25), lists `gfl::gfx::Camera` objects with aspect. First image search takes about 2 minutes; the address is cached per pid. Camera listing not yet run to completion |
| `verify.py [<orig_appli>] <out_dir>` | Independent verifier: checks SARC tables, sizes, logged writes, part roots, bounds, central-drag, edge coverage, fill coverage, capture geometry, animation invariants, the 4:3 video-site page and window, on the shipped bytes after removing inserted panes (4g) and panes that switch to a picture by animation keeping their aspect (4h), curated edge moves (`EDGE_MOVED`, 4i: exact +-180 or unmoved) and flipped animation keys (`EXPECTED_TY_KEYS`, 4j) |

Flat image layout (1.3.2, 43,536,384 bytes):
- `.text`: `0x00000000`–`0x01900F30` (the zero padding `0x01900F30`–`0x01901000` after it is NOT usable: native runners drop it; the caves held it until 2026-12-22)
- `.ro`: `0x01901000`–`0x024DA168`
- `.data`: `0x024DB000`–`0x02635F38`
- `.bss`: `0x34F0C8` bytes

## Current state (Sword 2026-12-25, Shield 2026-12-27, v0.1.0)

- **3D aspect-ratio patch (`exefs/1.3.2.pchtxt`)**: the tail-cave version was **confirmed in game** (initial 3D scenes in Eden + live memory check, 57/57 lines); the gap-chained version below is equivalent by test and **confirmed on Peanuts Native (Android) 2026-12-25**: boots and plays from the maintainer's opening save with 4:3 3D and the UI (maintainer's report: all working).
  - 80 enabled patch lines (2 in-place constructor `movk` edits + 6 perspective projection hooks + 72 cave words: 6 caves x 12 words, each holding its own float literal `0x3FAAAAAB`). Every byte lies inside `.text` (`release.py`'s segment check with the NSO header's segments: 0 lines outside; the previous patch had 49).
  - **Cave move (2026-12-22): confirmed on Peanuts Native 2026-12-25** (Eden got the same patch; the move was not reported on separately there). The caves sat in the padding after `.text`, which native runners drop (SIGILL, as in BotW 1.9.0). Each cave now runs through four 12-byte alignment gaps inside `.text` chained with `b` (`SITE_GAPS` in `gen_aspect.py`; 12 bytes is the largest gap size in 1.3.2). `test_cave_equivalence.py` ran old and new from identical states: 1,134 runs, 0 differences; a wrong literal and a wrong upper bound on one site both fail it.
  - `gfl::gfx::Camera` default constructor (`0x00607D50`): patches `0x00607DE8` and `0x00607DEC` so default `[camera + 0xD4]` is `4/3` (`0x3FAAAAAB`) instead of `16/9` (`0x3FE38E39`).
  - All 6 inlined `gfl::math::Matrix44::Perspective` (`cot(fovy/2) / aspect`) sites in `main.bin` branch into gap-chained caves inside `.text` that replace `aspect` with `4/3` whenever `1.75 <= aspect <= 1.875`, preserving non-16:9 cameras (such as `1.0` shadow/reflection maps). Gaps per site (gap 1 entry .. gap 4 with the `fdiv`, the return `b` and the literal):
    - `0x006075A0` (`0x00607130` View init: `fdiv s7, s2, s0`) -> `0x00607B84`, `0x00607BF4`, `0x00607C64`, `0x00607CD4`
    - `0x00607910` (`0x00607670` View per-frame camera sync: `fdiv s0, s3, s0`) -> `0x00607D44`, `0x00607E34`, `0x006082A4`, `0x006083B4`
    - `0x00608158` (`0x00607E40` `Camera::ProjectPoint`: `fdiv s5, s7, s5`) -> `0x00608424`, `0x00608524`, `0x006085D4`, `0x006085E4`
    - `0x006483AC` (`0x00648020` Frustum/cull projection: `fdiv s1, s2, s1`) -> `0x006483E4`, `0x00649664`, `0x0064A794`, `0x0064C1E4`
    - `0x00CDBC24` (`0x00CDBA80` Field camera projection: `fdiv s1, s2, s1`) -> `0x00CDBF54`, `0x00CDC874`, `0x00CDC9D4`, `0x00CDC9E4`
    - `0x012B7860` (`0x012B7460` Inlined `Camera::ProjectPoint` #2: `fdiv s5, s7, s5`) -> `0x012B7904`, `0x012B7B94`, `0x012B8814`, `0x012B8884`
- **UI layouts (`romfs/bin/appli/**/*.arc`)**: **built and statically verified (`verify.py`: 0 problems); only the new-game start-up sequence has been played in game (2026-11-26, see `startup_demo_00` below). Everything else is not yet played.**
  - 807 uncompressed SARC `.arc` archives in v1.3.2 (255 base + 552 localized across 8 languages: `eng`, `fre`, `ger`, `ita`, `kor`, `sch`, `spa`, `tch`). Every `.arc` has exactly 1 top-level `.bflyt` (3,066 total v9 `.bflyt`: 807 top-level + 2,259 intra-arc `prt1` parts; 15,125 `.bflan`, 0 targeting `RootPane`).
  - **758 archives written** (230 base + 528 localized), **49 unchanged resource-only texture containers omitted** (`tipsdata/` 22, `icon_language/` 9, `icon_sick/` 9 — all 40 non-part `1280x720` layouts — plus `icon_type/` 9). Total: **2,742 float writes** (+ 1 flag byte and 4 inserted panes), **255 fill panes**, **1 bottom-anchored wipe background** (`BOTTOM_WIPE_FILL`), **1 video-site page re-laid out for 4:3 from pieces of its own texture, with a 4:3 window** (`VIDEO_SITE_43`), **1 capture source** (`fade/bin/fade_common_00.arc` `cpt1 C_capture_00`, kept at `1920x1080` while its use panes `P_fade_cross_texture_00`/`01` fill height-only to `1920x1440`).
  - Key curated rules:
    - `RootPane.sy = 0.75` on all 758 modified 1920x1080 top-level layouts including `cursor/bin/cursor.arc` (with `cursor_00:all` kept at stock `(1, 1)`), because UIKit (`0x157b800` / `0x157b760` -> `0x157b630`) positions the cursor by summing local `m_Translate` values without `RootPane.sy` (built and statically verified 2026-11-26, awaiting in-game check).
    - Shared bottom button guide bar (`prt1 -> optionbar_00` at `(0,0)` in 7 base archives + localized copies) shifted down `-180`.
    - `pokebox/bin/pokebox_top.arc` part `pokebox_bg_box`: 4 full-screen wallpaper `pic1` panes grown uniformly (`1920x1080 -> 2560x1440`) with part root kept `(1,1)`.
    - `fade/bin/fade_common_00.arc`: ±90°-rotated fades (`P_fade_U`, `P_fade_D`) grown along local `W` (`1080 -> 1440`); `P_fade_wipe_04` (at `y=2`) padded by `+4` to cover `±720`; `cpt1 C_capture_00` kept `1920x1080`.
    - `startup/bin/startup_demo_00.arc` (game-start "video site" page: a player window that grows to full screen, then the real-time intro takes over; `parent_mv_00` scale 0.667 -> 1.0, frames 95..126). **Re-laid out for 4:3 (`VIDEO_SITE_43` in `build.py`, `verify.py` check 4g), recorded in Eden at 60 fps 2026-11-26 (rec13); awaiting the maintainer's look.** The page is one texture (`startup_bg_mvsite_00`, 16:9 art with a 16:9 black player area baked in); the window picture `P_bg_mv_00` is a still 16:9 texture (`startup_bg_01`). The window now shows a 4:3 crop of the still (W 1440, UV u 0.125..0.875); `P_bg_black_00` is narrowed to match, and the play bar `P_bar_00` is cropped by UV (u 0..0.75, W 960), which keeps its icons at the left. So the window has the same framing from the page to the full-screen 3D. The page is rebuilt from rectangles of its own texture at one scale k = 4/3 (element sizes relative to the screen height as in the original). `P_bg_mvplayer_00` shows the left column: art x 300..1260 (the middle 4:3 of the player area, plus the centred title, icons and divider), y 100..994. Four new child panes, inserted into the BFLYT by `insert_child_pics` (`X43_header_l`, `X43_header_r`, `X43_thumbs`, `X43_channel`, 560 bytes, which fit the zero slack before the next SARC file, so only the layout's size fields and its SARC node end change), show the header's logo end at the left screen edge, its search-box/menu end at the right edge, the thumbnail column and the channel row. The last two run off the bottom edge, as in the original. Horizontal margins keep the original 140:40 margin-to-gap ratio (93.3 / 26.7 units). `P_bg_mvplayer_00` gets the influenced-alpha flag, so the children fade with it at frame 126. The window starts exactly on the column's player area (1280x960 at (-226.67, 58.67), scale 0.889) and ends at scale 4/3, i.e. 1920x1440 centred (TX keys x1.259, TY/SX/SY keys x4/3). `P_00`, the full-screen pane behind, switches from white to the same still at frame 126 (FLTP) and shows while the window fades out (frames 138-142); the fill pass counts FLTP textures, so `P_00` is filled uniformly to 2560x1440 (`verify.py` check 4h). A height-only fill had shown it squeezed for 2-3 frames before the 3D. `verify.py` removes the inserted block (and restores the size fields) before its byte-for-byte checks, then checks the shipped bytes in 4g: one common texture scale for all pieces, all on screen, the header spanning the full width, an undistorted 4:3 window picture, the window's first key on the player area, and its last key covering the screen. History (all 2026-11-25/26): root `sy 0.75` only gave a 16:9 band; growing the children's height x4/3 squeezed the still and pillarboxed it; zooming the whole page x4/3 (centred, then left-anchored) enlarged the page and cropped the thumbnails; a stock-size, top-aligned page left 30% of the screen white. Stock fallback: `'startup/bin/startup_demo_00'` in `SKIP_ARCHIVE_PREFIXES` (squeezed page).
    - `fade/bin/fade_logo_league_00.arc`: `P_bg_01` (bottom-anchored, saved at `SY 0`, animated to 1) was 1080 tall from `y = -540`; `BOTTOM_WIPE_FILL` grows it to 1440 and moves its bottom edge to `-720` (`verify.py` check 4f). This was first suspected for the band but was NOT its cause (the band persisted until `startup_demo_00` was fixed); it is a correct end-state fix, kept, and **not separately confirmed in game**. The red/black bars (`P_red_00`, `P_black_00`) were not changed (hidden while the logo holds).
    - `fade/bin/fade_logo_g_*.arc`: animated `S_scissor_00` (`1920x1080 -> 1920x1440`) and counter-sliding `P_bg_00` TransY scaled by `4/3`.
    - `msg/bin/msg_00.arc`: `N_pos_00` shifted `-180` as a unit (keeps speaker nameplate `P_window_01`/`T_name_00` attached) with top-dialogue key `775.0 -> 955.0` flipped (`+180`).
    - `battle/bin/battle_top_00.arc`: `N_near_raid` explicitly split (`L_near1_raid` `-180` bottom-left, `L_near2..4_raid` `+180` top-left). `battle_commandSelect_00` (`inout_00`) and `battle_skillSelect_00` (`N_n_00`, `N_g_00`) shifted `-180` as cohesive bottom-right stacks.
    - `title/bin/title_demo_k_00.arc` & `title_demo_t_00.arc`: only `P_press_00` shifted `-180`, logo & animated dust kept centred, `P_fog_03` filled uniformly.
    - Screen-projected patterns (`texgen source 3`): `TexSRT` scale X `× 0.75` on `btlspot_bg_00`, `live_tournament_bg_00`, `net_bg_00`, and `place_00` (`P_slit_sequence_04`).
    - `townmap/bin/townmap_top_00.arc` (in `NO_SHIFT_LAYOUT`, map art and code-placed cursor untouched): its screen-fixed overlays are moved to the 4:3 edges by `CURATED_EDGE` (renamed from `TITLE_EDGE`): quest banner `N_navi_00` +180 (its destination photo `N_navi_pic_vis_00` is a child and moves with it), place panel `L_info_00` +180, scroll arrows `L_scroll_indicator_up` +180 / `_down` -180. **Confirmed in game 2026-12-17** (quest banner and place panel at the 16:9 gap from the top).
    - `lvup/bin/lvup_window_00.arc` (battle EXP / level-up party list): `SPLIT_UNIT_SHIFT` moves `N_f_inout_slide_00` (grey 65-degree panel, white row separators, shadow) and `L_pokeplate_00..05` +180 together, so the list starts at the top edge with the stock margin; the centred stats pop-up `N_level_inout_00` stays. The rotated panel still covers both left screen corners. Below the sixth plate the grey panel continues down to the message box. **Confirmed in game 2026-12-17.**
    - Edge audit (2026-12-17, `docs/DEVELOPMENT.md` section 12): `CURATED_EDGE` now takes an explicit direction per pane and also moves edge-hugging groups the automatic pass cannot reach: `battle_kansen_00` bottom HP-plate row and input box (`N_far_00`, `N_near_00`, `N_input_00` -180); title bars in `btlspot_title_00`, `btltower_rule_00`, `live_tournament_ttitle_00` (+180); `pokecamp_notice_00` notice stack (`N_inout_00` +180, removed from `NO_SHIFT_SUBTREE`); `pokecamp_d_result_00` bottom message window (`N_text_00` -180); `vsdemo_00` Poke Balls 4-6 (`N_vis_03`/`04` -180) plus the 2 vs 2 banner key flipped to 650 (`FLIP_SHIFT_KEY`); `loading_fly_00` Corviknight icon (`P_crow_00` -180); `train_01` caption strip (`N_text_base_00`, `N_pos_06` -180). `verify.py` checks them (4i `EDGE_MOVED`, 4j `EXPECTED_TY_KEYS`). **Built and statically verified, not yet played** (none is reachable from the maintainer's opening save). `live_comm_top_00` chat balloons were left unmoved: not certain from the data (`EDGE_MOVED` pins them).
    - Illustrated maps/certificates/scroll-lists/credits/cut-ins (`townmap_top_00`, `train_01`, `chika_top_00..02`, `diploma_00..02`, `pokecamp_cooking_book_top_00`, `credit_00`, `fade_logo_*`, `scr1` scissor scroll lists, stacked menu/status blocks) protected from destructive shifting or cropping.

**Confirmed in game (Eden, Windows):** 3D aspect-ratio patch on intro stadium cutscene, interior, and exterior (plus live memory verification). New-game start-up sequence (2026-11-26, three recorded runs): language, photo, name and confirm screens, "Registration complete" text, the `startup_demo_00` video page (re-laid out for 4:3: full-width header with logo, search box and menu; a 4:3 video with its play bar, title, icons and divider; the thumbnail column; and the channel row, all undistorted and without seams; the 4:3 window grows into the full-screen frame and hands over to matching 3D), the 3D stadium, fireworks and Rose's speech with its subtitle box.

**Not yet checked in game:** all other UI layouts (`romfs/bin/appli/`), including `fade_logo_league_00` on its own (the intro through to the first gameplay in the living room was watched in one run with no page flash; `msg_demo_00` subtitles and the `msg_00` dialogue box looked right there, but were not checked in detail), battles, Wild Area, Dynamax, Poké Camp, menus/Bag/Box/Pokédex/Town Map, post-processing (Yebis DOF/glare/motion blur), shadow/reflection cameras, and on Android anything past the opening.

## Camera knowledge (1.3.2 addresses)

- `gfl::gfx::Camera` (size `0x100`, constructor `0x00607D50`, vtable via GOT `0x026159C8` -> `0x02509FF0`):
  - `+0xC8` `near` (default `32.0f`), `+0xCC` `far` (default `6000.0f`), `+0xD0` `fovy` (default `0.5235988f` = 30 deg), `+0xD4` `aspect` (default `1.7777778f` = 16/9), `+0xD8` `dirty` (bool), `+0xDC` `projectionType` (`0` = perspective, nonzero = ortho), `+0xE0..+0xEC` ortho bounds (`-640, +640, -360, +360`), `+0xF0` viewport/frustum scale vector (`0, 0, 1, 1`).
- FlatBuffer camera config files also supply `aspect` values that overwrite `[camera + 0xD4]` at runtime via controller structs (e.g. `+0x3E0` at `0x00CE29E4`, `0x00D3C48C`, `0x00D6590C`; `+0x1D0` at `0x00D92DA0`), which is why patching the constructor alone is insufficient and all six perspective projection sites are hooked.
- Two places multiply by a camera's stored aspect instead of dividing, so the six hooks don't reach them (static finding, 2026-12-27; same code in both games, Sword address / Shield address): the shadow cascade fit (copied at `0x00F54574` / `0x00F545A4`, multiplied at `0x0064B6F0` in both) and an angular check against the horizontal view (`0x012CD0C8` / `0x012CD0F8`). For cameras whose aspect comes from asset data they still use 16:9, which is wider than the 4:3 view, so the expected cost is only some shadow resolution. Left unpatched; look here first if shadows or distance/angle-triggered effects ever look wrong.
- `main.bin` has no `.ro` float literal for `16/9` (`0x3FE38E39`); the only hardcoded `0x3FE38E39` in the binary is the 64-bit `movk` pair at `0x00607DE8`–`0x00607DEC`.
- Perspective matrices use an inlined `gfl::math` SIMD polynomial `sin/cos` (`GOT 0x02615148..0x02615170`) + `fdiv.4s` + `frecpe.4s` cotangent rather than calling PLT `tanf`.

## Gotchas

- With `@flag offset_shift 0x100`, `.pchtxt` addresses equal flat-image offsets in `main.bin` directly.
- Never patch `0x0069C8BC` (`ldr s13, [x20, #0xD4]`) as a camera aspect read: `x20` there is a Yebis post-effect parameter struct (with another float at `+0xD8`), not `gfl::gfx::Camera`.
- Always regenerate `exefs/1.3.2.pchtxt` via `tools/gen_aspect.py` and run `tools/verify_pchtxt.py` rather than hand-editing hex bytes. Set `PKMNSW_MAIN_BIN` (Shield: `PKMNSH_MAIN_BIN`): without it the generator does not check the gap rules, and the verifier refuses to run.
- Never put cave code or literals after `0x01900F30` (end of `.text`); native runners drop that padding. `.text` has no gap over 12 bytes, so longer caves must chain gaps.
- Every `.arc` bundles its top-level `.bflyt`, all intra-arc `prt1` part `.bflyt`s, AND all their `.bflan` animations: always filter `.bflan` files by owning `.bflyt` (`anim/<stem>_*.bflan`) so top-level shifts never touch part animations sharing common pane names (`N_inout_00`, `all`, etc.).
- In Pokémon Sword, `scr1` panes are partial-screen scroll-list scissor masks (not full-screen HUD clips); never descend into `scr1` during edge-shift traversal.
- Eden locks RomFS files while running and reads `.pchtxt` only at boot: close the emulator before syncing.
- Reaching the start-up sequence: boot with no save goes language select -> photo -> name (the emulator's on-screen keyboard) -> confirm Yes -> "Registration complete! Now saving..." -> `startup_demo_00` about 17 s after Yes. In testing on 2026-11-26 no save file had been written by the time the emulator was closed during Rose's speech, so each boot repeated the sequence.
