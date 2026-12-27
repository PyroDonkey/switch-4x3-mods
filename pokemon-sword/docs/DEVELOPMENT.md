# Development log: Pokémon Sword and Shield 4:3

Dated narrative of how the Pokémon Sword v1.3.2 native 4:3 mod is being built (Pokémon Shield: section 14). For current state, commands and active addresses see [`../AGENTS.md`](../AGENTS.md).

## 1. Initial dump and RomFS survey (2026-11-20)

Base (`0100ABF008968000` v0) and v1.3.2 update (`0100ABF008968800` v458752) NSPs were extracted outside the repo with `nstool` v1.9.2 (`--basenca` for merged RomFS):

- **Game version:** `1.3.2` (DisplayVersion in NACP, CNMT version `458752`)
- **NSO Build ID (`exefs/main`):** `A3B75BCD3311385AEED67FBEEB79CBB7BF02F471`
- **Flat image (`main.bin`, 43,536,384 bytes via `tools/nso_to_bin.py`):**
  - `.text`: `0x00000000`–`0x01900F30` (208 zero bytes free until `0x01901000`)
  - `.ro`: `0x01901000`–`0x024DA168`
  - `.data`: `0x024DB000`–`0x02635F38`
  - `.bss`: `0x34F0C8` bytes
- **RomFS (50,494 files, 12.12 GB):** top-level folders `bin/` and `system_resource/`.
  - **UI layouts:** 807 uncompressed SARC archives with `.arc` extension under `bin/appli/<feature>/bin/`, containing `blyt/*.bflyt`, `anim/*.bflan`, `bgsh/*.bnsh`, and `fcpx/*.bfcpx`, plus companion `*_lyt.bin` and `uikit_*.bin` tables. Sampling 100 `.arc` archives showed BFLYT version `0x09000000` (v9), predominantly `1920x1080` (439 layouts) with some `1280x720` (19 layouts).
  - **3D assets:** Game Freak `.gfpak` (`GFLXPACK`) containers under `bin/archive/`.

## 2. Finding the 3D aspect-ratio sites in `main.bin` (2026-11-20)

### Initial negative results
- Searching `.ro` and `.data` of `main.bin` (as well as `subsdk0` and `subsdk1`) for IEEE-754 float `16/9` (`0x3FE38E39` ±1 ulp) and double `16/9` (`0x3FFC71C71C71C71C`) returned **zero hits**.
- Searching `.text` for 32-bit `movz`/`movk` loads of `0x3FE38E39` and for `fmov #16.0` / `fmov #9.0` + `fdiv` pairs also returned **zero hits**.
- `.ro` contains no `aspect` strings (case-insensitive); `nn::ui2d::Layout` RTTI and Silicon Studio Yebis (`PPFX`, `SetRenderScenePerspective`) strings are present.

### Locating `gfl::gfx::Camera` via 64-bit `movk`
Expanding the `.text` scan to **64-bit** `movk xN, #0x3fe3, lsl #48` (where the compiler packs two adjacent 32-bit float fields into one 64-bit `stp`) produced exactly **one** hit in the entire executable, inside `0x00607D50` (`gfl::gfx::Camera` constructor, vtable via GOT `0x026159C8` -> `0x02509FF0`):

- `0x00607DDC`–`0x00607DFC` initializes four consecutive floats via `stp x8, x9, [x20, #0xc8]`:
  - `+0xC8`: `32.0f` (`near`)
  - `+0xCC`: `6000.0f` (`far`)
  - `+0xD0`: `0.5235988f` (`fovy` = $\pi/6$ = 30°)
  - `+0xD4`: `1.7777778f` (`aspect` = `16/9`, loaded by `0x00607DE8: movk x9, #0x8e39, lsl #32` and `0x00607DEC: movk x9, #0x3fe3, lsl #48`)
- `+0xD8` = `1` (`dirty`), `+0xDC` = `0` (`projectionType`: 0 = perspective, nonzero = ortho), `+0xE0..+0xEC` = `(-640, +640, -360, +360)` (ortho bounds), `+0xF0` = `(0, 0, 1, 1)` (from `0x01C4A2B0`).

### Why the constructor alone is not enough
Tracing writers to `[camera + 0xD4]` showed that FlatBuffer camera loaders (e.g. `0x00CE2598`, `0x00D3B2A4`, `0x00CDDC64`, `0x00696848`) load float `aspect` fields from RomFS camera configs into controller objects (`+0x3E0`, `+0x1D0`) and copy them into `[camera + 0xD4]` at runtime (e.g. `0x00CE29E4`, `0x00D3C48C`, `0x00D6590C`, `0x00D92DA0`). Patching only `0x00607D50` would be overwritten whenever a camera config applies its own aspect ratio.

### Exhaustive scan for all perspective projection builders
Inspecting the two callers of `0x00607D50` (`0x00607348` inside `0x00607130` and `0x0060F0B0` inside `0x0060EF90`) and `0x00607E40` (`Camera::ProjectPoint`) revealed that `gfl::math::Matrix44::Perspective` does not call PLT `tanf`: it computes `tan(fovy * 0.5)` using an inlined SIMD polynomial `sin/cos` (`GOT 0x02615148..0x02615170`) followed by `fdiv v*.4s` + `frecpe v*.4s` (cotangent) and a scalar `fdiv` dividing `cot(fovy/2)` by `aspect`.

Scanning all 25 MB of `.text` for `fdiv.4s` + `frecpe.4s` found **exactly six** perspective projection sites in `main.bin`, all loading `(fovy, aspect)` from `[camera + 0xD0]`:

| # | Function | `ldp fovy, aspect` | `fdiv cot, aspect` | Role |
| --- | --- | --- | --- | --- |
| 1 | `0x00607130` | `0x0060741C` | `0x006075A0` (`fdiv s7, s2, s0`) | Render view initialization (creates internal camera, builds initial projection) |
| 2 | `0x00607670` | `0x00607780` | `0x00607910` (`fdiv s0, s3, s0`) | Per-frame view camera sync (copies active camera to `[view+0x270]`, builds projection at `[view+0xA0..0xD0]`) |
| 3 | `0x00607E40` | `0x00607FC8` | `0x00608158` (`fdiv s5, s7, s5`) | `Camera::ProjectPoint` (world-to-clip projection, called from `0x0069CF8C` / `0x0069D07C`) |
| 4 | `0x00648020` | `0x00648244` | `0x006483AC` (`fdiv s1, s2, s1`) | Frustum/cull projection builder (called from `0x00F54244`) |
| 5 | `0x00CDBA80` | `0x00CDBAA4` | `0x00CDBC24` (`fdiv s1, s2, s1`) | Field camera projection builder (called from `0x00DBE604` / `0x00DBFCCC`) |
| 6 | `0x012B7460` | `0x012B76C4` | `0x012B7860` (`fdiv s5, s7, s5`) | Inlined `Camera::ProjectPoint` #2 (called from `0x012B718C`, `0x012B7340`, `0x012DB9F0`, `0x012DEF40`) |

All 99 PLT `tanf`/`tan` call sites were also surveyed; none of them implement a separate 3D `gfl::gfx::Camera` perspective projection matrix. A candidate `+0xD4` read at `0x0069C8BC` was ruled out after confirming its base struct has a float at `+0xD8` (Yebis post-effect parameters, not `gfl::gfx::Camera`).

### Guarded 4:3 cave design (`0x01900F30`–`0x01900FF4`)
To convert all 16:9 cameras (whether initialized to `0x3FE38E39` or loaded from FlatBuffers) without distorting non-16:9 perspective passes (such as `1.0` square shadow maps or reflection render targets):

- **Constructor patch (`0x00607DE8`, `0x00607DEC`):** replaces `0x3FE38E39` with `0x3FAAAAAB` (`4/3` = `1.3333334f`) in place.
- **Per-site caves (`0x01900F30`, 32 bytes each × 6 + 4-byte literal `0x3FAAAAAB` at `0x01900FF0` = 196 / 208 free bytes):** each hook replaces the `fdiv` with `b cave_i`, which checks `1.75 <= aspect <= 1.875` via `fmov s30, #1.75` / `fcmp` / `fmov s30, #1.875` / `fccmp ..., #0, ge` / `ldr s30, #0x1900ff0` / `fcsel ..., le`, executes the preserved original `fdiv`, and branches back to `hook + 4`.
- **Register & flag liveness:** verified across all six functions that `s30` (`v30`) is unused anywhere in the function body, no instruction reads NZCV flags between the hook and `ret`/`b`, and the aspect register is overwritten immediately at or after the `fdiv`.

Generated via `tools/gen_aspect.py` and verified with `tools/verify_pchtxt.py --main-bin ...` and `scripts/check_repo.py`. Confirmed in Eden (Windows) on the intro stadium cutscene, interior, and exterior, plus live memory check.

## 3. UI layout survey and initial 4:3 layout pipeline (2026-11-20)

### RomFS layout structure (`bin/appli/`)
Scanning all **807** uncompressed SARC `.arc` archives under `romfs/bin/appli/` revealed a remarkably uniform architecture:

- **Localization:** 255 base `.arc` archives + 552 localized variants (69 base archives × 8 languages: `_eng`, `_fre`, `_ger`, `_ita`, `_kor`, `_sch`, `_spa`, `_tch`). Of the 552 localized copies, 544 share byte-identical `.bflyt` and `.bflan` files with their base archive (differing only in `.bntx` textures); only `chika/bin/chika_result_00_<lang>.arc` (8 files) also includes `blyt/chika_bg_00.bflyt` and its animations.
- **Exact `prt1` parsing & top-level classification:** All 3,066 `.bflyt` files are v9 (`0x09000000`), every `RootPane` has stock scale `(1, 1)`, and every `prt1` section (9,275 total) uses 40-byte property entries starting at `+96` with the null-terminated target layout stem immediately following at `+96 + prop_count * 40`. All `prt1` references are strictly intra-archive (0 cross-archive, 0 unmatched), and **every single `.arc` has exactly 1 top-level `.bflyt`** (807 top-level + 2,259 intra-arc parts).
- **`1280x720` layouts (117 total):** 77 are intra-arc `prt1` parts (`icon_skilltype_00`, `battle_GButton_00`, etc.) and the remaining 40 are resource-only texture containers (`tipsdata/tips_*.arc` 22, `icon_language/bin/lang_icon*.arc` 9, `icon_sick/bin/dummy*.arc` 9), alongside `icon_type/bin/type_dummy*.arc` (9 files at 1920x1080). All 49 resource-only archives are skipped and left out of the mod.
- **BFLAN ownership:** All 15,125 `.bflan` files parse cleanly with Hermite (`ctype == 2`) curves on FLPA pane transforms, 0 animations target `RootPane`, and **all 15,125 map unambiguously to their owning `.bflyt`** by longest `<bflyt_stem>_` filename prefix. Filtering `.bflan` edits by owner prevents top-level shifts from modifying part animations that share generic pane names (`N_inout_00`, `all`, etc.).
- **Companion `.bin` tables:** `*_lyt.bin` (226 files) and `uikit_*.bin` (95 files) outside `.arc` are FlatBuffer metadata/widget-binding tables referencing pane names; they hold no layout geometry.
- **Materials, captures, and screen-projected patterns:** All 23,950 materials confirm v9 texture-map offsets at `+0x2C` (0 out-of-range texture indices). The entire game has only **one** capture pane: `cpt1 C_capture_00` (`1920x1080`) in `fade/bin/fade_common_00.arc`, drawn by `P_fade_cross_texture_00` and `P_fade_cross_texture_01`. Thirty-one materials use `texgen source == 3` (screen projection): 12 patterned strips in `btlspot_bg_00`, `live_tournament_bg_00`, `net_bg_00` (`netbg_bg_03^s`), 1 slit pattern in `place_00` (`place_slit_031^s`), and 18 solid white fills in `report_top_00*` (`dummy_white_16px_00^s`, needing no edit).

### Key game-specific layout decisions (`tools/build.py`)
- **Scroll-list scissors (`scr1`):** Unlike SMBW, `scr1` panes in Pokémon Sword are partial-screen scroll-list scissor boxes (42 across base archives), not full-screen HUD clips. Excluding `scr1` from `CONTAINERS` keeps scroll lists (`tips`, `trlicense_list_00`, `bag_top_00`, `shop_list_00`, etc.) intact.
- **Tightened edge heuristic & off-screen guard:** `SMALL_H = 220`, `OUTER_EDGE_THRESH = 420`, and off-screen bounds (`|ay| > 580` or visual X outside `±1060` after horizontal-origin adjustment) prevent splitting 2×5/6×5 button grids (`xmenu_top_00`, `pokebox_top`) or shifting off-screen slide-ins and template slots while still catching right-origin top header bars (`pokelist_btl_00` `P_plt_00`/`P_plt_02`).
- **Shared full-screen/edge `prt1` parts:** `optionbar_00` (embedded at `(0,0)` in 7 base archives: `data_optionbar_00`, `blacklist`, `info_00`, `option_top_00`, `pokecamp_top_00`, `pokelist_top_00`, `xmenu_top_00` + localized variants) is shifted `-180` on its `prt1` pane; `pokebox_bg_box` (in `pokebox_top.arc`) has its 4 `1920x1080` wallpaper `pic1` panes grown uniformly while keeping its part `RootPane` at `(1, 1)`.
- **Fades & wipes:** `fade_common_00.arc` keeps `cpt1 C_capture_00` at `1920x1080`, fills `P_fade_cross_texture_00`/`01` height-only to `1440`, grows ±90°-rotated fades (`P_fade_U`, `P_fade_D`) along local `W` (`1080 -> 1440`), and pads `P_fade_wipe_04` (offset `y=2`) so it covers `±720`. In `fade_logo_g_*.arc`, both `S_scissor_00` and its counter-sliding child `P_bg_00` scale TransY by `4/3`. Non-90°-rotated decorative sprites (`-15°` orbital ring `P_netbg_bg_11` in `net_bg_00` / `btlspot_bg_00`) are excluded from axis-aligned fills.
- **Dialogue, battle, title, cursor, maps:**
  - `msg_00.arc`: shifts `N_pos_00` `-180` as a unit (keeps speaker nameplate `P_window_01`/`T_name_00` attached) and flips the top-position animation key in `msg_00_ptn_pos.bflan` (`775.0 -> 955.0`) so top dialogue also sits at the 4:3 top margin.
  - `battle_top_00.arc`: splits `N_near_raid` (`L_near1_raid` `-180` bottom-left, `L_near2..4_raid` `+180` top-left). `battle_commandSelect_00` (`inout_00`) and `battle_skillSelect_00` (`N_n_00`, `N_g_00`) shift `-180` as cohesive bottom-right stacks.
  - `xmenu_rotom_00.arc`: shifts `all` `-180` so `L_notice_00` stays attached to the banner.
  - `title_demo_k_00.arc` / `title_demo_t_00.arc`: only `P_press_00` shifts `-180`; logo and dust particles remain centred; `P_fog_03` fills uniformly.
  - `cursor/bin/cursor.arc`: `cursor.bflyt` keeps `RootPane (1, 1)` for code-driven screen positioning while `cursor_00:all` takes `sy = 0.75`.
  - Illustrated maps, certificates and scrolling credits (`townmap_top_00`, `train_01`, `chika_top_00..02`, `diploma_00..02`, `pokecamp_cooking_book_top_00`, `credit_00`) are preserved unshifted/uncropped.

### Build and verification results
- `tools/build.py` wrote **758 changed `.arc` archives** (230 base + 528 localized; 49 unchanged omitted) with **2,575 float writes** and **256 fill panes**.
- `tools/verify.py` passed with **0 problem(s)** against both `<out_dir>` (with `build_report.json`) and `mod/Native 4x3 Aspect Ratio/romfs/bin/appli`, and was confirmed to fail (exit code `1`) on an unmodified original archive negative test.
- Pending live in-game verification in Eden.

## 4. Game-start league logo: 16:9 band between stale bars (2026-11-25)

**Report:** at the very start of the game the picture rendered as a sharp 16:9-sized band with a different, blurred picture above and below that kept changing. Screenshot: Galar League emblem over the stadium crowd, sharp band from about y=135 to y=945 of a 1080-tall window (exactly 75%).

> **Superseded (same day):** the league logo layout below was a wrong guess; the band was not changed by that fix. In-game bisecting (layouts off -> clean; the 26 layouts loaded during the cutscene, found by scanning Eden's memory for `blyt/<name>.bflyt` strings, restored: band; only `fade_logo_league_00` or also `fade_common_00` restored: clean) pointed at `startup_demo_00`, the "video site" page whose player window grows to full screen (screenshots with layouts off show the stock page squeezed by Eden's 4:3 stretch, then the full-frame scene). `parent_mv_00` animates 0.667 -> 1.0 (frames 95..126); its children `P_bg_mv_00`/`P_bg_black_00` stayed 1080 tall, covering 810 of 1080 px at the end state. First fix tried: grow `P_bg_mv_00`/`P_bg_black_00` to H 1440 and move `P_bar_00` to -720 (2,580 writes, verifier clean). **Recorded in Eden (window capture of a 30 s run): the band was gone at the end state, but the page phase showed a black box wider than the 4:3 video and black strips plus page fragments around the growing window.** The game seems to fit the video from the pane size, so resizing the panes changes the video box. Reverted for a while to stock (757 archives, 2,571 writes: no band, no black bars, page drawn with Eden's 4:3 squeeze for about 5 s). The maintainer then identified the cause of the remaining complaint: the 2D page is squeezed while the 3D it hands over to is not. Asked which way to go, they chose an undistorted, cropped page. Second attempt: the page art `P_bg_mvplayer_00` is uniformly filled x4/3 about the centre (crop) with a 16:9 black player area baked in, so the player window's static T and TX/TY keys (and slopes) are scaled x4/3 as well, besides the H x4/3 on `P_bg_mv_00`/`P_bg_black_00` and the bar edge; the unscaled window position had left it off-centre in the baked black area, which explains the black strips. A 4:3 video pillarboxed in that 16:9 black area is correct and expected. 758 archives, 2,588 writes, `verify.py` 0 problems (check 4g also checks the window position), `check_repo.py` OK. Built and synced to Eden, not yet played. A separate brief stretched-page flash at the cutscene-to-gameplay transition was reported with layouts off too (the stock page squeezed); to be re-checked with this build and a window recording. The memory probe also showed all 24 cameras at 4:3, so the camera patch is not involved.
>
> Original diagnosis, kept for the record:

**Diagnosis (static, from the layout, not yet confirmed in game):** `fade_logo_league_00.arc` was excluded from edge shifting and from the edge-coverage verifier (`NO_SHIFT_LAYOUT`, `EDGE_EXEMPT_LAYOUTS`), and the fill pass skipped its background wipe `P_bg_01`: 1080 tall, bottom-anchored at `y = -540`, saved at `SY 0` and animated to 1 (`league_in` holds `SY = 1`, parent `N_pos_01` TY 0; `league_out` runs `SY` 0 -> 1 over 19 frames). The fill pass only accepts panes within 10 units of centre unless their TransY is animated, so it passed over this one. Under root `sy = 0.75` the pane covered `-540..540` of the visible `-720..720`.

**Fix:** `BOTTOM_WIPE_FILL` in `tools/build.py` (H 1080 -> 1440, TY -540 -> -720, asserts the pane is a bottom-anchored `pic1` with no TY animation of its own). `tools/verify.py` check 4f asserts the end-state span `-720..720`. Rebuild: 758 archives, 2,577 float writes (+2), `verify.py` 0 problems on the build and on the mod folder, `check_repo.py` OK. Only `fade_logo_league_00.arc` changes.

**Not changed, to check in game:** `P_red_00`/`P_black_00` (2400x1080, 2-degree wipe bars inside `N_slide_00/01`) during `league_out`; sibling logos (`fade_logo_champion_00`, `fade_logo_company_00`, `fade_rotom_00`) already ship with oversized background panes.

**Tooling:** `tools/live_probe.py` (read-only `ReadProcessMemory` probe of Eden). Findings: Eden holds two copies of the game image; the second, with a populated GOT slot at `0x026159C8`, is the live one. All 57 enabled patch lines were present in memory, so the patch loads. It also showed the first image search takes about 2 minutes (now cached per pid).

## 5. Start-up sequence played: second `startup_demo_00` attempt confirmed (2026-11-26)

No build change: the mod folder and the Eden load copy were already identical (the second attempt from section 4, 758 archives, `verify.py` 0 problems). Test setup: Eden on Windows, Force 4:3, a fresh boot with no save. The game asks for language, photo and name (Eden's inline keyboard) and a Yes, then shows "Registration complete! Now saving..." and plays `startup_demo_00` about 17 s after the Yes. No save file had been written by the time Eden was closed, even after reaching gameplay, so every boot repeats the sequence. The Eden window was recorded with ffmpeg on four launches; keys were bound to A/B temporarily, and the config was restored afterwards.

- **Three consecutive runs, identical to the pixel** (measured on a 1186x888 crop of the game area). There is no band. In the page phase the video is 790x592 px (4:3), centred in the page's baked 16:9 black player area (video centre x 452 = area centre), i.e. pillarboxed. The left pillar is partly cut off by the screen edge because the page art is cropped (57 px visible vs 131 px on the right). For about 0.5 s before the video starts, only the black area is visible (stock also shows its black box first). While the window grows, the pillars shrink to nothing in about 1 s. There were no off-centre strips and no page fragments. Page art, Galar-script text and the video logo are undistorted. After the handoff, the stadium, fireworks and Rose are at 4:3 proportions.
- **Text:** the language, photo, name and confirm screens, the "Registration complete" text and the cutscene subtitles look normal. Subtitles are `msg_demo/bin/msg_demo_00.arc`: `inout_00` is moved -180 by the edge rule, so the second line ends 12 units above the bottom edge, the same margin as stock. No start-up text bug was found.
- **Later transitions:** one run kept pressing A through Rose's speech and the Leon vs Raihan cutscene into free gameplay in the living room (8 min). A per-frame scan for the page's cyan header found the page only in the start-up window. No page flash at the battle-to-Postwick cut or at the cutscene-to-gameplay handoff. The flash reported earlier with layouts off is not seen with this build.

## 6. Start-up page, third attempt: zoom the whole window (2026-11-26)

The maintainer reviewed section 5's result and rejected it, for two reasons. The black bars beside the video don't look native. And the picture in the window looked stretched compared with the 3D it hands over to. The pane dump showed why: the window picture `P_bg_mv_00` uses a still 16:9 texture (`startup_bg_01`); it is not a render target. Growing its height to 1440 had squeezed the still to 4:3, so the handoff to the 4:3 3D showed a stretch. The 4:3 window was also narrower than the 16:9 player area baked into the page art, which made the bars.

**Fix (`ANIM_PARENT_ZOOM` replaces `ANIM_PARENT_FILL`):** zoom `parent_mv_00` x4/3 as a whole, together with the uniformly filled page art. That is its static T (-180,44) and S 0.667, plus the TX/TY/SX/SY keys and slopes in `startup_demo_00_sequence_start.bflan`. The children (`P_bg_mv_00`, `P_bg_black_00`, `P_bar_00`, logo panes) keep their stock sizes. While small, the window is 1707x960 at (-240, 58.7), exactly the baked area of the x4/3 art. It ends 2560x1440 layout units, so the screen shows the centre 4:3 of the undistorted still. A 4:3 camera with the same vertical field of view shows that same crop. `verify.py` check 4g now checks the static T/S and every key against the original x4/3, and that the full-screen children cover the screen at the last key. Against the previous archive the verifier fails (negative test run). Build: 758 archives, 2,593 writes, 0 problems, `check_repo.py` OK.

**In game (Eden, Force 4:3, three consecutive recorded launches):** no black pillars on any frame once the picture is up. The only all-black frames are about 0.5 s while the window's black overlay fades, as in stock, and it now exactly fills the player area. At the handoff, the last full-screen still and the first 3D frame match: the lamp spacing is the same to within a few px, and so are the crowd and screen sizes. The page's left edge (the window's left edge and the play button) is cut by the screen edge because the page art is cropped.

## 7. Start-up page: left-anchored page and the handoff squeeze (2026-11-26)

The maintainer asked for two more things: the whole player with its play bar on screen (the centred crop cut off its left edge), and a fix for a bug at the picture-to-3D handoff, with a more thorough recording of it.

**Left-anchored page.** Cropping the x4/3 page art about the centre put the player at x -1093..613 (layout units, screen +-960). Now `ANIM_PARENT_ZOOM` also moves the page art right by (K-1)*W/2 = 320, so its left edge sits on the screen edge, and moves the window's in-page position with it. TX goes -180 -> 80 (= -180*4/3 + 320); the end key (0, centred) is kept and the TX slope is remapped affinely (19.02 -> -8.45). In the page the window spans -773..933, with the stock left margin x4/3 (187). The thumbnail column (x >= 998) and the end of the header search box are off screen. `verify.py` 4g checks the page TX, the remapped TX keys, and that the window is fully on screen while in the page.

**Handoff bug.** The handoff was recorded at 60 fps (gdigrab, about 52 fps effective, so every 30 fps game frame was captured). After removing duplicate frames, the 2-3 frames under the fading window showed the stadium squeezed by exactly 0.75 horizontally about the centre, with unchanged vertical positions: lamps at x 290/450/.../1060 against 185/395/.../1045 in the first clean 3D frame. Later camera cuts were clean, so the camera code was not the cause. The cause was in the layout: `P_00`, the full-screen pane behind everything, is saved with `dummy_white_16px_00` but switches to `startup_bg_01` (the 16:9 still) at frame 126 by FLTP, and it stays visible until frame 142. The window fades out over frames 138-142 (`all_f_out_00`). The fill pass judged `P_00` by its saved solid texture and grew only its height, so the still showed squeezed under the fade. Fix: `lyt.flan_pattern_textures()` reads the textures switched in by FLTP, and the fill pass fills a pane uniformly if any of them is a picture. Only `P_00` changed in the whole build (2,595 writes). `verify.py` check 4h (new) requires every pane that switches to a picture by animation to keep its aspect if it was grown (171 such panes in the game). Both new checks fail on the previous archive.

**In game (Eden, Force 4:3, 60 fps recordings rec10 and rec11, identical):** the logo fades over the undistorted still, then cuts to the 3D at matching framing; no squeezed frames remain. The page shows the whole player and play bar. During the growth a strip of the page shows along the bottom and shrinks from 70 px to 0 over about 1 s. Stock does the same (the window's centre TY moves to 0 while it scales, so its bottom edge reaches the screen edge last), so it was left as is.

## 8. Start-up page at its original size (2026-11-26)

The maintainer said the zoomed page was sized wrong against the original, and supplied a 16:9 reference screenshot of the stock page as the goal. On that page the window is 1280x720 at x 140..1420, there is a thumbnail column on the right, and the header has a search box and a menu. Zooming the page x4/3 (sections 6-7) had made the window 89% of the screen width instead of 67% and cropped the column.

**Fix (`ANIM_WINDOW_PAGE` replaces `ANIM_PARENT_ZOOM`):** `P_bg_mvplayer_00` keeps its stock size (removed from the fill pass with `NO_FILL`), sits at the top of the 4:3 screen, and is trimmed at its bottom divider line: H 994, TY 223, bottom-left/right V 0.9204 = 994/1080, so the texture isn't stretched. That drops the half-cut fifth thumbnail and channel row. The uniform white `P_00` behind it shows as page background below (446 units, about 30%). `parent_mv_00` keeps its stock in-page place and scale (TY 44 -> 224 with the page, TX -180 and S 0.667 untouched). Its end SX/SY keys go 1 -> 4/3 (slopes x2) and the TY slope is remapped (-2.875 -> -14.64), so it still ends 2560x1440 centred over the matching 4:3 crop of the still. `verify.py` 4g was rewritten for this: page width, top edge, UVs equal to the height crop, window at its stock place on the page and on screen, all keys, end coverage. It fails on the previous archive. Build: 758 archives, 2,588 writes, 255 fills, 0 problems, `check_repo.py` OK. (A slicing slip duplicated checks 4h/4f in `verify.py`; it was removed before the final run, and the counters returned to 171 FLTP picture panes and 1 wipe pane.)

**In game (Eden, Force 4:3, rec12 at 60 fps):** the page phase matches the reference layout (header with logo, search box and menu; window with play bar; title; thumbnails 1-4; divider), undistorted, with white below. The window grows from its original place to full screen; the white page below it shrinks to nothing during the growth. At the handoff the logo fades over the undistorted still and the cut to 3D is clean, with no squeezed frames.

## 9. Start-up page re-laid out for 4:3 (2026-11-26)

The maintainer asked whether the picture that zooms in could be cropped to 4:3 and the page's elements adjusted to fit more naturally, instead of a stock-size page with a white band below it.

**Window.** `P_bg_mv_00` shows a 4:3 crop of the still (W 1920 -> 1440, UV u 0.125..0.875). `P_bg_black_00` is narrowed to 1440. The play bar `P_bar_00` is cropped by UV (u 0..0.75, W 1280 -> 960 at its S 1.5), so its play/next/volume icons stay at the left, undistorted. The small window and the full-screen 3D now have the same framing, so nothing zooms differently at the handoff.

**Page.** The page art is one texture laid out for 16:9, so the 4:3 page is built from rectangles of it at one scale k = 4/3 (the same element sizes relative to the screen height as the original):
- `P_bg_mvplayer_00`: art x 300..1260, y 100..994. That is the middle 960x720 of the 1280x720 player area, exactly 4:3, plus the title, icons and divider, which are all centred on x 780.
- Four new child panes, copies of its pic1 section, inserted after it as `pas1 ... pae1` (560 bytes). The layout is followed by 0x874 bytes of zero padding before `timg/__Combined.bntx`, so no other file moves; only the BFLYT file size and section count (+6) and the SARC node end change. The children are:
  - `X43_header_l` (art 0..960 x 0..100, at the left screen edge);
  - `X43_header_r` (art 1200..1920, search box and menu, at the right edge);
  - `X43_thumbs` (art 1460..1780 x 100..1080, cut by the bottom edge as in the original);
  - `X43_channel` (art 140..520 x 994..1080, under the column, cut by the bottom edge).
- Horizontal margins keep the original 140:40 margin-to-gap ratio: 93.3, column 1280, gap 26.7, thumbnails 426.7, margin 93.3.
- `P_bg_mvplayer_00` gets the influenced-alpha flag (flags 1 -> 3, logged as a `u8` write), so the children fade with its frame-126 alpha step.

**Window motion.** The window starts on the column's player area: 1280x960 at (-226.67, 58.67), scale 0.889 = 0.667 x 4/3. It ends at scale 4/3 = 1920x1440 centred. TX keys are x1.259, TY/SX/SY keys and slopes x4/3.

**Verification.** `verify.py` now accepts exactly one grown `.bflyt` holding an `X43_*` block of exactly the growth. It removes the block and restores the size fields, then runs every byte-for-byte and logged-write check against the original as before. Check 4g (rewritten) works on the shipped bytes: one common texture scale for all five pieces, all on screen, the header spanning the full width, an undistorted 4:3 window picture, the window's first key equal to the player area mapped through the column piece, and its last key equal to the full screen. A report that lists inserted panes without them in the archive also fails. Tamper tests: a thumbnail piece stretched 10% fails 4g; a moved window start fails the logged-write check. Build: 758 archives, 2,614 writes, 0 problems, `check_repo.py` OK.

**In game (Eden, Force 4:3, rec13 at 60 fps):** the page reads as a native 4:3 version of the site. It has a full-width header with logo, search box and menu; a 4:3 video with play bar; the title, icons and divider; thumbnails on the right; and the channel row at the bottom. There are no seams between pieces. The window grows out of the page into the full-screen frame, and the handoff is a clean fade over the matching still to the 3D.

## 10. Menu cursor vertical offset (2026-11-26)

**Report:** on the Save screen (`report/bin/report_top_00.arc`), the `>` selection arrow hovered well below the highlighted "Back to your adventure" button (`L_button_01`). Measuring the 1440×1080 screenshot put the white/black pills centred at y = −192.2 / −256.2 (in 1920×1080 layout units) and the cursor arrow at (+9.0, −342.5).

**Cause (confirmed in `main.bin` v1.3.2):**
- In `report_top_00.bflyt`, `L_button_01`'s `common_button_std15_00:N_cursor` sits at root-local (+29.0, −343.0), which under `RootPane.sy = 0.75` draws at screen y = −257.25 (matching the −256.2 measurement).
- UIKit's cursor-target helpers (`0x1583720` for `N_cursor`, `0x15837d0` for `N_context`, using `0x157b800`, and `0x157b760` used across menu controllers) compute a pane's position by walking `pane->mpParent` (`+0x18`) and summing `[pane + 0x30]` (`m_Translate`) without multiplying by `RootPane.m_Scale`. Neither `gfl::ui` (`0x685000..0x68a000`) nor UIKit (`0x1570000..0x15e0000`) reads `nn::ui2d::Pane::m_GlobalMtx` translation (`+0x6c/+0x7c`).
- That unscaled sum (+29.0, −343.0) is written via `0x157b630` (`SetTranslate`) to `cursor.bflyt:all` (`cursor/bin/cursor_lyt.bin` exposes `all` and `L_00`, never `RootPane`; `L_00` adds `T=(-20,0)` giving X = +9.0).
- `tools/build.py` had copied SMBW's cursor rule (`ROOT_SKIP` + `PART_SCALE_Y` on `cursor_00:all`), leaving `cursor.bflyt` at `RootPane.sy = 1.0`. So `cursor.bflyt` rendered at unscaled y = −343.0 (−342.5 measured) instead of −257.25.

**Fix & verification:**
- Emptied `ROOT_SKIP` and `PART_SCALE_Y` in `tools/build.py` so `cursor/bin/cursor.arc` takes `RootPane.sy = 0.75` like every other top-level layout (leaving `cursor_00:all` at stock `(1, 1)`), and updated `tools/verify.py` to enforce `RootPane.sy == 0.75` and an unchanged `cursor_00` part.
- Negative test of updated `verify.py` against the prior `mod/` failed (`exit 1`) reporting 3 problems solely on `cursor/bin/cursor.arc`.
- Rebuilt (`758 archives`, `2,614` float writes; diff against prior `mod/` is only `cursor/bin/cursor.arc`), mirrored into `mod/`, and verified (`verify.py` 0 problems on both output and `mod/`, `check_repo.py` OK). Synced to Eden's load folder; **not yet confirmed in game**.

## 11. Town map overlays and the battle EXP list moved to the 4:3 edges (2026-12-17)

**Report:** the maintainer compared 16:9 and 4:3 screenshots (Eden, Force 4:3). On the town map, the quest banner (flag and objective text) and the top-right place panel ("Postwick") sat well below the top edge. On the battle EXP screen ("Your Pokémon gained Exp. Points!"), the party list started well below the top edge, with a bare strip of the grey panel above it. Measured at the same 887 px height, both started about 111 px lower than a 0.75-scaled copy of the 16:9 layout would put them at the edge, i.e. exactly the 180-unit edge step that was missing.

**Cause:** both were excluded from the edge pass on purpose. `townmap_top_00` is in `NO_SHIFT_LAYOUT` (map art with icons placed on it), which also kept its screen-fixed overlays in the centre band. `lvup_window_00` had `N_inout_00` in `NO_SHIFT_SUBTREE` (keeps the stacked plates from splitting), so no part of the list moved.

**Fix (`tools/build.py`):**
- `TITLE_EDGE` became `CURATED_EDGE` (named panes moved to the nearer edge inside otherwise unshifted layouts). Town map entries: `N_navi_00` +180 (its child `N_navi_pic_vis_00`, the destination photo, moves with it), `L_info_00` +180, `L_scroll_indicator_up` +180, `L_scroll_indicator_down` -180. The map art and the code-placed `L_cursor_00` are untouched.
- `lvup_window_00`: removed from `NO_SHIFT_SUBTREE`; a `SPLIT_UNIT_SHIFT` entry moves `N_f_inout_slide_00` and `L_pokeplate_00..05` +180 together. The level-up stats pop-up `N_level_inout_00` stays centred. The grey panel `P_bg_01` (2000x1200 at 65 degrees) still covers (-960, +-720) after the move (checked by hand from its centre and axes). No pane involved has a TransY animation.

**Missing destination photo:** the 16:9 shot showed a photo under the banner, the 4:3 shot did not. The photo is `P_navi_pic_00` (480x270), filled at runtime from `townmap/townmap_pic_NNN.bntx` (150 files, none shipped by the mod). The old mod changed only 2 bytes of `townmap_top_00.arc` (root `sy`, `P_mask_loading_00` height), and the photo's place at the 0.75 root is on screen. The two shots were at different story objectives, so the absence is most likely the game's (no photo for that objective). Not changed; to be confirmed with matching saves.

**Verification:** `verify.py` adds `EDGE_MOVED` (check 4i: listed panes moved by exactly +-180, or not at all) and lists `N_f_inout_slide_00` and `N_navi_00` in `REVIEWED_BLOCKS` (they carry central panes on purpose). The new verifier fails on the previous `mod/` (all 10 archives). Build: 758 archives, 2,681 writes (+4 town map, +7 x 9 `lvup_window_00` copies), `verify.py` 0 problems on the build and on `mod/`, which differs from the previous `mod/` only in `townmap_top_00.arc` and the 9 `lvup_window_00*.arc`. `check_repo.py` OK. **Not yet played.**

Side note: the whole `pokemon-sword/` folder (never committed) had been taken by a `git stash -u` on 2026-11-29; it was restored from that stash's untracked-files parent on 2026-12-17.

## 12. Audit: other edge content left in the 16:9 band (2026-12-17)

After section 11 was confirmed in game, the maintainer asked for every other place needing the same fix, changing only what is certain.

**Method (read-only scripts in the workspace, not in the repo):** for every base top-level 1920x1080 layout, list the visible, unrotated, not full-screen panes whose outer edge is within 120 units of the 16:9 top or bottom edge but which the shipped mod did not move. 84 layouts, 271 panes. Most are scroll lists and button grids spanning top to bottom (shop, Box, X menu, tips, licence lists): central blocks, kept centred on purpose. The rest were judged one by one from the pane tree (absolute positions, what moved, TransY keys).

**Fixed (each keeps its stock margin to the edge it touched):**
- `battle_kansen_00` (watching a battle): the bottom row (`N_far_00`, `N_near_00` HP plates, 17.5 from the bottom; `N_input_00` between them) at container TY -360, under `THRESH`. The same layout's top team bars and bottom field-effect bar already moved, so the layout was half moved. -180.
- Title bars 30 units from the top in `btlspot_title_00`, `btltower_rule_00`, `live_tournament_ttitle_00`: under a container at TY -2/-3, which the edge pass does not descend into. +180.
- `pokecamp_notice_00`: notice stack from 16 units below the top, held centred by `NO_SHIFT_SUBTREE` (same shape as `lvup_window_00`). +180 as a whole.
- `pokecamp_d_result_00` (curry result, `NO_SHIFT_LAYOUT`): bottom message window `N_text_00`, 6 units from the bottom, no animation. -180.
- `vsdemo_00` (VS intro): balls 4-6 of each side sit under `N_vis_03`/`N_vis_04` (TY -140) and stayed while balls 1-3 moved, splitting the row; -180. Its player-name banner `N_text_top_00` is keyed to 470 (top edge) in `vsdemo_00_pattern_player_2vs2.bflan`; the shift had moved that key to 290 (358 below the 4:3 top). Added to `FLIP_SHIFT_KEY`: 650.
- `loading_fly_00` (flying taxi loading): Corviknight icon `P_crow_00`, 47 units from the right and bottom edges, taller than `SMALL_H`. -180.
- `train_01` (train ride map, `NO_SHIFT_LAYOUT`): bottom caption strip `N_text_base_00` and station-name graphic `N_pos_06`, 39 units from the bottom, no TransY animation. -180.

**Left as is (not certain a change is needed):** `live_comm_top_00` (Y-Comm) chat balloon stack, 16 units from the bottom: briefly moved -180 in this round, then undone at the maintainer's request (only changes certain from the data). The edge pass judged it a centred pivot, and in 16:9 the bottom balloon's box overlaps the input bar, so whether the stack is bottom-anchored can't be settled without seeing it; `EDGE_MOVED` pins it unmoved. `pokecamp_dining_00` name strip (97 from the bottom, inside an animated zooming scene); `tournament_top_00` bracket (a composed screen offset +90); `battle_intro_00` gym logo (animated); `rentalteam_share_00` card grid; `battle_info_00` (top band 80 from the edge); `trlicence_top_00`, `status_ribbon_00`, `pokelist_btl_00`, `pokedex_details` (central blocks, 58-102 from the edge); `vsdemo_00` multi-battle balls `L_ball_p3/p4` (162 from the top); `net_bg_00`/`btlspot_bg_00` decorative stripes; map art in `townmap_top_00`, `train_00/01`, `chika_top_02`; credits, diplomas, title logo.

**Tooling:** `CURATED_EDGE` takes an explicit direction per pane (the sign of the centre is wrong for groups centred near 0) and asserts every listed pane exists. Converting the title entries, the first build moved `P_press_00` up instead of down; the archive diff against the previous `mod/` caught it (only intended archives may change), and `EDGE_MOVED` now pins it. `verify.py`: `EDGE_MOVED` (4i) gained every case above plus unmoved neighbours as controls, `EXPECTED_TY_KEYS` (4j, new) checks the flipped keys (`msg_00` 955, `vsdemo_00` 650), and `REVIEWED_BLOCKS` lists the notice stack. The new verifier fails on the previous `mod/` (116 problems). Final build, after undoing the Y-Comm change: 758 archives, 2,742 writes (+61), `verify.py` 0 problems on the build and on `mod/`, which differs from the previous `mod/` only in the 9 layouts above (41 archives with localized copies). The audit re-run on the new build clears every fixed case and flags no new layout. `check_repo.py` OK. **Not yet played.**

## 13. Code caves moved inside .text for native runners (2026-12-22)

**Why:** the maintainer asked where the mod is for a Peanuts Native test. The 3D patch's 49 cave words were at `0x01900F30`–`0x01900FF4`, the zero padding after `.text` (which ends at `0x01900F30`, per the NSO header). Native runners rebuild the module from its segments and drop that padding, so the hooks would branch onto zeros (SIGILL), as in BotW 1.9.0's first build. The repo rule against it came after this patch was written, and `release.py check` never saw it because the game is not registered.

**Space:** `tools/gaps.py` (the gap rules of SMBW `find_gaps.py` / BotW `mkpatch_190.py`) finds 82,580 usable gaps in `.text`, all 4, 8 or 12 bytes. A cave is 7 instructions plus a return `b` and a literal, so each site uses four 12-byte gaps chained with `b`: (`fmov 1.75`, `fcmp`, `b`), (`fmov 1.875`, `fccmp`, `b`), (`ldr =4/3`, `fcsel`, `b`), (original `fdiv`, `b hook+4`, literal). The instructions and their order are unchanged; only `b` links are added. The gaps are the first four unused 12-byte gaps after each hook (furthest 0x3E38 bytes away, within `ldr` literal range), listed as `SITE_GAPS` in `gen_aspect.py` and checked against `main.bin` by both tools.

**Proof of equivalence:** `tools/test_cave_equivalence.py` (Unicorn) applies the old patch (kept in the workspace) and the new one to two copies of `main.bin` and runs each hook from identical states: 21 aspect values (both bounds and their neighbours, 4/3, 16:9, 0, negative, huge, inf, NaN) x 3 flag states x 3 numerators, random other registers. It requires identical x0-x30, sp, q0-q31 and NZCV at hook + 4, no memory writes, and the reference result (aspect 4/3 exactly when 1.75 <= aspect <= 1.875; the `fdiv` result accordingly). 1,134 runs, 0 differences. Tamper tests: the literal changed to 1.25 on site 1 fails 189 runs; the upper bound changed to 1.8125 on site 1 fails 18 (the aspects between the two bounds).

**Verification:** `verify_pchtxt.py` now follows each hook through its `b` links instead of fixed cave addresses, and requires every patch byte inside `.text`, no address no hook reaches, no native-runner-rewritten instruction (svc, x18, TPIDR, exclusives, `sub sp, sp, reg`), and with `main.bin` every cave word in a usable gap. It passes the new patch (80 lines) and fails the old one (49 lines outside `.text`). `release.py`'s `outside_segments` with the NSO header's segments: new 0, old 49. `check_repo.py` OK.

**Test build:** `release.py package` builds from HEAD and needs the game registered, and `pokemon-sword/` is not committed, so the test zip `dist/PKMNSW-4x3-Native-test-20261222-for-game-1.3.2.zip` (760 files: `README.txt`, the `.pchtxt`, 758 archives, under `Native 4x3 Aspect Ratio/`) was built from the mod folder with the same layout. Pushed to the phone's `Download` folder over adb (from PowerShell: Git Bash rewrites `/sdcard/...` into a Windows path). Eden's load copy synced too.

**Result (2026-12-25):** the maintainer installed the zip on Peanuts Native and reported it all working: the game boots and plays from the opening save with the 4:3 3D and UI. No crash, so the caves load on a native runner.

## 14. Pokémon Shield 1.3.2 (2026-12-27)

**Extraction:** base and update dumps unpacked with `nstool` into Shield's own workspace: `exefs/` and `romfs/bin/appli` only (the rest of the RomFS is not needed). Update CNMT version `458752`, as Sword 1.3.2.

**What differs from Sword 1.3.2:**
- UI: all 3,958 files under `bin/appli` (807 `.arc`) are byte-identical.
- `rtld`, `sdk`, `subsdk0`, `subsdk1`: identical. `main` and `main.npdm` differ.
- `main`: `.text` is 0x90 longer; `.ro` and `.data` have the same ranges. With relocated immediates masked, the two `.text` segments align from start to end with 26 difference regions, none in a camera function. From `0x00C98918` on, Shield's code is 0x30 later (more in places after `0x0111CFB8`).

**Sites:** found again in Shield, not copied. The scan from section 2 gives one `movk #0x3fe3, lsl #48` (`0x00607DEC`) and the same set of `fdiv.4s`/`frecpe.4s` pairs. The six perspective sites and the constructor each match one place in Shield. The seven functions holding them differ from Sword's in 8 words, all `bl` targets. Sites 1-4 have Sword's addresses; site 5 is `0x00CDBC54` and site 6 `0x012B7890` (+0x30). All 24 cave gaps meet the gap rules in Shield's own image (the last eight at +0x30).

**Tools:** `gen_aspect.py`, `verify_pchtxt.py` and `test_cave_equivalence.py` take `--game sword|shield`; `gaps.py` too. Sword's regenerated `.pchtxt` is byte-identical to the confirmed one. `verify_pchtxt.py` now requires the build ID on the first line, and the equivalence test also requires that every register the cave has no business changing keeps its value.

**Independent review (two agents):** a blind search of Shield's image, without access to these notes or tools, found the same constructor and the same six divides, and no other camera projection. A second reviewer re-derived the hooks, gaps, liveness and references (branches, jump tables, pointers) with its own code and found nothing wrong with the patch, but three holes in the tools, now closed: the equivalence test never looked at the game image (it now checks the original word at every hook and that caves only fill zero words), `verify_pchtxt.py` said OK without an image (now an error unless `--text-only`), and `gaps.py` could pair one game's `.text` end with the other's image. The blind search also noted two places that multiply by the camera aspect instead of dividing (AGENTS.md, Camera knowledge); both exist in Sword and are unchanged.

**Verification:** `verify_pchtxt.py --game shield`: OK, 80 lines. `test_cave_equivalence.py`, Shield's patch on Shield's image against Sword's confirmed patch on Sword's image: 1,134 runs, 0 failures. Rejected as intended: Sword's patch checked as Shield, Shield's patch with Sword's build ID, a wrong literal on site 6 (189 failing runs) and a wrong upper bound on site 5 (54). Segment check with the NSO header's ranges: 0 lines outside. UI built from Shield's own originals: 758 archives, 2,742 writes, `verify.py` 0 problems, output identical to Sword's `romfs/`.

**Result (2026-12-27):** the maintainer ran Shield in Eden (update 1.3.2 and the mod both active) and reported it looks good. The log covers boot to the name screen; the `Userspace PANIC` at its end follows Eden's `ForceStop` (the window was closed) and is not a crash. Not yet run on a native runner.

## 15. Release v0.1.0 (2026-12-27)

Sword and Shield are released together under the tag prefix `pkmnsw`, one zip each. Both have game version 1.3.2, so `release.py` variants gained their own `label`, `name`, `title_id` and `zip_stem`; `release.py check` rejects two variants with one zip name and a `README.txt` that doesn't name its edition. Output for the other games is unchanged.
