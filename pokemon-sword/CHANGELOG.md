# Changelog: Pokémon Sword and Shield 4:3

Newest first. Each release's section becomes its GitHub release notes.

## v0.1.0

First release, an early version for game v1.3.2 of Pokémon Sword and Pokémon Shield (one zip each). Shield has been played at the start of the game on Windows, not yet on Android. In Sword, played and checked: the 3D at 4:3 in the intro and the opening area, the start-up sequence, the Town Map overlays and the battle EXP screen, on Windows and on native runners on Android. Everything later in both games is built and checked offline but not yet played, so some screens may look wrong.

### Added

- Pokémon Shield support (build ID `A16802625E7826BF83B6F9708E475B912A9AB7DF`): the same 3D patch at Shield's own addresses, with the same 758 UI archives (Shield's original UI files are identical to Sword's).
- Initial 3D aspect-ratio exefs patch (`exefs/1.3.2.pchtxt`) for game v1.3.2 (build ID `A3B75BCD3311385AEED67FBEEB79CBB7BF02F471`): updates the default `gfl::gfx::Camera` aspect ratio from 16:9 to 4:3 and hooks all six inlined perspective projection matrix builders to convert 16:9 camera aspect ratios to exact 4:3 (`0x3FAAAAAB`) while preserving non-16:9 cameras. All patch code lies inside the game's code section (caves chained through alignment gaps), so it also runs on native runners on Android.
- Code patch generator (`tools/gen_aspect.py`), verifier (`tools/verify_pchtxt.py`), gap rules (`tools/gaps.py`), cave equivalence test (`tools/test_cave_equivalence.py`), and NSO helper scripts (`tools/nso_to_bin.py`, `tools/xref.py`).
- Initial native 4:3 UI layout pass across `romfs/bin/appli/` (758 of 807 `.arc` archives adapted across all 9 languages; 49 unchanged resource-only texture containers omitted; 2,742 float edits, 255 fill panes), including edge-anchored HUD, dialogue boxes, battle bars, bottom button guides (`optionbar_00`), full-screen fades/wipes/captures/wallpapers, screen-projected background pattern fixes, and screen-space cursor handling. The Town Map's quest banner and place panel, the battle EXP party list, and overlays on several later screens (spectator HP bars, Battle Tower and tournament title bars, Poké Camp notices, curry result, VS intro, flying taxi loading, train ride) sit at the 4:3 edges.
- UI layout pipeline (`tools/lyt.py`, `tools/find_toplevel.py`, `tools/dump.py`, `tools/analyze.py`, `tools/build.py`, `tools/verify.py`, `tools/toplevel.txt`).
