# Agent instructions: The Legend of Zelda: Breath of the Wild 4:3

Read the root [`../AGENTS.md`](../AGENTS.md) first. This file is the **source of truth for the current state** of the BotW mod; [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) is the dated log of how it got here (its values may be superseded). The general method is in [`../docs/aspect-ratio-guide.md`](../docs/aspect-ratio-guide.md); its "Second reference" section describes this mod.

## Game and target

- Title ID `01007EF00011E000`, **versions 1.6.0 and 1.9.0**:
  - **1.6.0**: build ID `8E9978D50BDD20B4C8395A106C27FFDE`. Tested with both DLC packs installed; without DLC is untested.
  - **1.9.0**: build ID `CD57B23FA4BBAD65803D9788C01821EE`. Played on 2026-12-10 on Eden (Windows) and on Peanuts Native (nxnative, Android, Retroid Pocket Nova), with the v1.1.0 release zip: boots, 3D at 4:3, shadows correct. The UI rows below were checked item by item on 1.6.0 and not re-walked on 1.9.0.
- Tested on Eden (yuzu family) on Windows with Graphics > Aspect Ratio > **Force 4:3**. 1.9.0 was also played on Peanuts Native (a native runner, nxnative family) on Android. Android emulators and console are untested.
- Mod folders (separate per game version because `Pack/Bootup.pack` and `Layout/Horse.sblarc` differ between 1.6.0 and 1.9.0):
  - **1.6.0**: `mod/Native 4x3 Aspect Ratio/` = `exefs/1.6.0.pchtxt` (copied from `tools/hand-edited/exefs/1.6.0.pchtxt`) + 1.6.0-built `romfs/` (4 archives) + `README.txt`.
  - **1.9.0**: `mod-1.9.0/Native 4x3 Aspect Ratio/` = `exefs/1.9.0.pchtxt` (copied from `tools/hand-edited/exefs/1.9.0.pchtxt`) + 1.9.0-built `romfs/` (4 archives) + `README.txt`.
  - Named "Nova Aspect Ratio 4x3 Native" in the maintainer's earlier test builds and "Aspect Ratio 4x3 Native" briefly before v1.0.0; don't rename it again.
- Installed for testing at `%APPDATA%\eden\load\01007EF00011E000\<mod folder>`. Sync with the game closed: `robocopy "mod\Native 4x3 Aspect Ratio" "%APPDATA%\eden\load\01007EF00011E000\Native 4x3 Aspect Ratio" /MIR` (or `mod-1.9.0\Native 4x3 Aspect Ratio` when testing 1.9.0). Make sure only one 4:3 folder is ticked in Eden's add-ons.
- Releases: tag prefix `botw` (`.github/release-games.json` with `variants` for `1.6.0` and `1.9.0`); both zips are attached to the same `botw-v<version>` release. `layout_count` is 4.

## Local inputs (outside the repo)

| Input | Where it comes from | Used by |
| --- | --- | --- |
| romfs 1.6.0 (base + update merged) | `<workspace>\dump\01007EF00011E000\romfs`, extracted from the maintainer's own base and v1.6.0 update NSPs. It contains the DLC-era layouts, so it is not the 1.0.0 base alone | `build.py`, `verify.py` |
| `exefs/main` 1.6.0 | `<workspace>\work\exefs\main` (build ID above) | patch research; `mkpatch.py` (capstone) |
| romfs 1.9.0 (base + update merged) | `<workspace>\1.9.0\romfs`, extracted from the maintainer's own base and v1.9.0 update NSP | `build.py`, `verify.py` |
| `exefs/main` 1.9.0 (+ `main-1.9.0.bin`, the decompressed flat image) | `<workspace>\1.9.0\exefs\main` (build ID above) | `mkpatch_190.py` (either file), patch research |

## Build and verify

Python 3.14; stdlib only for build and verify (`-I` is fine). `mkpatch.py` needs `capstone` (run without `-I`).

```
# <out_dir>: a new empty folder outside the repo, with Layout\ and Pack\ subfolders (the build does not create them)
python -I tools/build.py "<workspace>/dump/01007EF00011E000/romfs" <out_dir>
# verify check 20 compares the HUD enlargement against a build with it off:
BOTW_HUD_SCALE=1.0 python -I tools/build.py "<workspace>/dump/01007EF00011E000/romfs" <hud1_dir>
BOTW_HUD_BASE=<hud1_dir> python -I tools/verify.py "<workspace>/dump/01007EF00011E000/romfs" <out_dir>   # must print FAILS: 0
# then copy the 4 archives from <out_dir> into mod/Native 4x3 Aspect Ratio/romfs/ (not build_report.json), and
# tools/hand-edited/exefs/1.6.0.pchtxt into its exefs/

# 1.9.0: the same three commands with "<workspace>/1.9.0/romfs" and fresh output folders; copy the 4 archives into
# mod-1.9.0/Native 4x3 Aspect Ratio/romfs/. The code patch is generated and checked against the binary:
python -I tools/mkpatch_190.py "<workspace>/1.9.0/main-1.9.0.bin"   # or exefs/main (needs lz4: run without -I)
# then copy tools/hand-edited/exefs/1.9.0.pchtxt into mod-1.9.0/Native 4x3 Aspect Ratio/exefs/
python scripts/check_repo.py
python scripts/release.py check botw <version>
```

Environment switches (defaults are the shipped build): `BOTW_ROOT_MODE=children|root`, `BOTW_HUD_SCALE` (1.3333333; 1.0 = off), `BOTW_CURSOR_KEEP` (`Cursor_00`), `BOTW_GANBARI_FIX` (1; 0 = stamina wheel fix off). verify.py reads `build_report.json` from `<out_dir>`, so verify the build folder, not the mod folder.

## Current state (2026-12-10, v1.1.0)

Code patches:
- `exefs/1.6.0.pchtxt` replaces the three aspect instructions used by the community 1.6.0 patch (`0x00E0AD68`, `0x015C2148`, `0x01271870`) with `LDR S0` of a literal `3FAAAAAB` (4/3) planted in zero padding after a nearby `ret`. Played and checked.
- `exefs/1.9.0.pchtxt` (generated by `tools/mkpatch_190.py`) is a like-for-like port of the 1.6.0 patch, each site matched by function identity:

  | 1.6.0 | 1.9.0 | Function | 1.9.0 change |
  | --- | --- | --- | --- |
  | `0x00E0AD68` | `0x00D41518` | viewport-10 camera setup (near 1, far 10000, fovy 30°) | `fdiv s3` → 4/3 |
  | `0x015C2148` | `0x010EDB0C` | camera-slot projection setter | 4/3 only when `x19` is slot A (`[0x01E39D10]+0x28`); slot B (1.6.0 `0x015C2218`) keeps the game value |
  | `0x01271870` | `0x00EB4A28` | `sead::PerspectiveProjection::getAspect` | returns 4/3 |

  Every patched byte is inside `.text`. Sites 1 and 3 are one in-place `ldr s3/s0, =4/3` with the literal in a nearby alignment gap (`0x00D461BC`, `0x00EB3714`); site 2 branches through four 12-byte alignment gaps (`0x010E47A4` → `0x010E1CF4` → `0x010E1C94` → `0x010FE424`, literal in the last) and uses `fcsel`, so slot B keeps the game value. `mkpatch_190.py` checks each gap is zero, follows `ret`/`b`/`br`, ends on a 16-byte boundary and is no branch's target. Earlier builds used a cave after the end of `.text` (`0x015A1C64`): Eden runs it, but Peanuts Native (Android) does not apply patch lines past `.text`, so the branch hit zeros and crashed with SIGILL at `main+0x15A1C6C`. Never put patch bytes outside the segments (`release.py check` enforces it from `segments` in `.github/release-games.json`). The in-`.text` build (the v1.1.0 release zip) was played on Eden and on Peanuts Native on 2026-12-10: boots, 3D at 4:3, shadows correct. Do **not** patch `0x0124A79C` (offscreen projection, aspect from its render target's pixel size; broke shadows in the first port) or the `0x010EE114` getter; 1.6.0 touches neither counterpart.

Layouts (1.6.0 played and checked; 1.9.0 built from 1.9.0's own files with the same rules, verify `FAILS: 0`, played on 1.9.0 but the rows below not re-walked there. The 1.9.0 build is byte-identical to the one played. Children mode: RootPane untouched because the game overwrites its scale; each direct child of RootPane gets ScaleY and TransY x0.75; panes the code rescales by name, `CODE_SCALE_PANES`, take the factor on their children):

| Area | Rule (curated.py) | Status |
| --- | --- | --- |
| Edge shifts, fills, Title art and glow, loading screens, PauseMenuBG bands | rounds 1-3 | played and checked |
| D-pad icon list edge masks | `CAPTURE_APPLY_INVARIANT`, `SRC_H_SCALE` | played and checked |
| Menu cursor corners | `CURSOR_ROOT_KEEP` (Cursor_00 stock) | played and checked |
| System message pill end caps | `FORCE_SHIFT` MessageSp_00, `SHIFT_FOLLOW` | played and checked |
| HUD at 16:9 size | `HUD_SCALE`, `HUD_PANES` | played and checked |
| Adventure Log page | `NO_SCALE_SUBTREES` N_InOutQuest_02 stock; `PART_SQUASH_Y` (PaPauseQuest_00 panel and tabs, PaPageChallenge5_00 row slots) | played and checked (quest list, description, Memories past row 5); long-list scroll, CLEAR stamp, Memories pictures not yet |
| Sheikah map terrain | `SIZEH_RETARGET` AppMap_00 incl. capture sources N_Capture_00-04 (`MAP_CAPTURE_PAIRS`) | played and checked (grid square, names on terrain) |
| Map player locator | `PART_GROW_H` PaMapPlayer_00 N_PosSize_00 590 -> 830 | played and checked |
| Stamina wheel | `PART_SY` (squash inside the part), `HOST_SY_FACTOR` | played and checked (combined build) |
| Speaker name plate | `FORCE_SHIFT` Message_00 N_NameS_00 + N_Capture_00 | played and checked (combined build) |

The combined build (all rows above, the v1.0.0 mod folder) was played and checked on 2026-11-10: stamina wheel, name plate, Adventure Log and map.

Not yet played: shrine/Divine Beast maps (`AppMapDungeon_00` has the same capture-source/use pattern as the world map and may show the same terrain stretch), tool screen, end credits, a missing menu arrow noted in an early round (cause unknown).

verify.py checks: 0 (no unchanged or stray archive in the output), 1-2 (structure, every changed byte logged), 4-10 (rules re-derived from the originals), 11 (capture use sizes), 12 (Cursor_00 byte-identical), 13-17 (rounds 2-5), 18-19 (pause page containers, Adventure Log subtree stock), 20 (HUD enlargement vs `BOTW_HUD_BASE`), 21 (stamina wheel), 22 (Adventure Log squash).

## Gotchas

- **The game overwrites RootPane scale** (and the scale of panes named in `CODE_SCALE_PANES`), so a root-scale mod is lost at run time. That is why children mode exists.
- **Code reads some pane sizes and scales by name.** The Adventure Log list breaks if its containers (`N_InOutQuest_02`, `Pa_Quest_00`, `N_Cut_00`) are scaled; the map locator clamps to `N_PosSize_00`'s size; the stamina wheel hosts get their ScaleX/ScaleY overwritten by code. Squash below such panes, or grow the box, instead of scaling them.
- **Map captures: keep each source the same size as its use.** Stock keeps them equal in every pose (720 full map, 192 mini-map). With only the uses at 960 the terrain was 1.33x too tall and drifted against names and icons; matching the sources fixed it in game. The guide's capture model (a plain source copies its local size) does not by itself explain this pair; the equal-size rule is what was tested.
- **Bootup.pack is the whole pack** (fonts and other data with it); LayeredFS replaces whole files, which the game-files policy allows for changed archives. Never ship an archive the build did not change (verify check 0).
- **Eden locks layout files while a game runs**, and code patches load only at boot: close the game before syncing. Eden tracks add-ons by folder name, so after a rename tick the new folder and untick old ones.
- The optional map-view exefs patch (`map_view_960`, 720 -> 960 view height at `0x1AFE4`) from round 3 was never enabled or needed; it is not shipped.
