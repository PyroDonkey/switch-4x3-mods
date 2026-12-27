# Pokémon Sword and Shield: Native 4:3

[![Support me on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/pyrodonkey)

Plays Pokémon Sword and Pokémon Shield natively at 4:3 instead of stretching or letterboxing them. **This is an early version:** it has only been played in the opening of each game. Later screens are built and checked offline but not yet play-tested, so some may look wrong; please report any that do.

<!-- download:pkmnsw -->**[Download v0.1.0 (for Pokémon Sword v1.3.2)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/pkmnsw-v0.1.0/PKMNSW-4x3-Native-v0.1.0-for-game-1.3.2.zip)** · **[Download v0.1.0 (for Pokémon Shield v1.3.2)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/pkmnsw-v0.1.0/PKMNSH-4x3-Native-v0.1.0-for-game-1.3.2.zip)** · [All releases](https://github.com/PyroDonkey/switch-4x3-mods/releases)<!-- /download:pkmnsw -->

Requires **game version 1.3.2**. Targets Switch emulators on Windows and Android, and native runners on Android. Other versions of the games are not supported. **Sword and Shield each have their own zip:** with the other game's zip the UI changes but the 3D stays squashed.

## Install

This is the install guide for this mod; the release page, the `README.txt` in the zip and the main page all link here. The menu names below are the ones used by the emulators this was tested on; other emulators may label them differently.

### Before you start

1. **Check your game version.** The game must be updated to **v1.3.2**. Your emulator shows the installed update in the game list (often an Add-ons or Version column) or in the game's properties. Other versions get a squashed 3D picture.
2. **Turn off other aspect-ratio mods** for this game (for example an ultrawide mod or an AnyAspectRatio mod). Two of them at once conflict.
3. **Close the game** before installing; mod files are only read when the game starts.
4. On the release page, download your game's `.zip` (Sword or Shield) under **Assets**, not "Source code" (that's the whole repo).

### Windows

1. Right-click your game > **Configure Game** > **Add-Ons** > **Import Mod from ZIP**, pick the downloaded zip and confirm.
2. Make sure **Native 4x3 Aspect Ratio** is ticked in the Add-Ons list.
3. In the same Configure Game window, go to **Graphics** > Aspect Ratio and choose **Force 4:3**. This changes only this game.
4. Start the game.

- **No "Import Mod from ZIP" button?** Right-click the game > **Open Mod Data Location**, open the zip, and drag the **Native 4x3 Aspect Ratio** folder into that window.
- **Updating:** remove the old version from Add-Ons first, then import the new zip.

### Android

1. Extract the zip with your file manager.
2. Long-press your game > **Add-ons** > **Install**. Open the extracted files and select the **Native 4x3 Aspect Ratio** folder itself (the one with `exefs` and `romfs` inside), then tap **Use this folder** and **Allow**.
3. Make sure the add-on is ticked.
4. In this game's own settings, set the aspect ratio to **4:3**.
5. Start the game.

- **Updating:** uninstall the old version in Add-ons first, then install the new folder.

### Troubleshooting

| What you see | Fix |
| --- | --- |
| 3D looks tall and thin | Wrong game version (update the game to v1.3.2), or the zip for the other game (Sword and Shield need their own) |
| Nothing changed | The add-on is unticked, the wrong folder was picked (Android: pick the folder that contains `exefs` and `romfs`), or the game was running during install |
| Everything is still stretched, or black bars at the sides | The game's aspect ratio isn't set to 4:3 |
| Parts of the screen look wrong in a way that changes with another mod on | Another aspect-ratio mod is still enabled: turn it off |

Still stuck? [Open an issue](https://github.com/PyroDonkey/switch-4x3-mods/issues/new/choose) with your game version, device and a screenshot.

## What it changes

- **`exefs/1.3.2.pchtxt`**: changes the 3D camera aspect ratio from 16:9 to exact 4:3 (`4/3` = `1.3333334`) across the default camera constructor and all six perspective projection matrix builders, while preserving non-16:9 cameras (such as 1:1 shadow or reflection passes).
- **`romfs/bin/appli/` (758 layout archives)**: rescales top-level UI layouts to square 4:3 proportions (`0.75` root Y scale across all 9 languages, keeping screen-space cursors unshifted), anchors HUD, dialogue boxes, battle bars, bottom button guides and title prompts to the real 4:3 top and bottom edges (with matching animation keyframes), grows full-screen fades, wipes, screen captures and backgrounds to cover the taller 4:3 frame, compensates screen-projected background patterns, and keeps illustrated maps, certificates and central menus undistorted.

## Known limits

- **Shield, played and checked:** the start of the game, on Windows. Not yet tried on Android. Its UI files are the same as Sword's, and its 3D patch makes the same changes to the same code.
- **Sword, played and checked (opening of the game):** the 3D at 4:3 in the intro cutscenes and the opening area, the start-up sequence, the Town Map's banner and place panel, and the battle EXP screen, on Windows and on native runners on Android. Wild Area, Dynamax, Poké Camp, post-processing effects (depth of field, glare, motion blur) and 3D-to-2D markers have not yet been checked in game.
- **Later screens built, not yet played:** all 758 modified layout archives are generated from v1.3.2 originals and verified offline, but screens past the opening (menus, Poké Box, Poké Camp, online and Battle Tower screens) have not been play-tested and may still need visual tweaks.
- Illustrated art with overlaid labels (such as the Town Map art, Curry Dex book, and Pokédex completion diplomas) keeps its 16:9 framing so overlaid text and markers stay aligned; the Town Map's own panels still sit at the 4:3 edges.

## Credits

- 3D aspect-ratio reverse engineering, code patch and UI layout pipeline by PyroDonkey, built from Pokémon Sword and Pokémon Shield v1.3.2.

## For developers

| | Sword | Shield |
| --- | --- | --- |
| Base Title ID | `0100ABF008968000` | `01008DB008C2C000` |
| Update Title ID | `0100ABF008968800` | `01008DB008C2C800` |
| Game Version | `1.3.2` | `1.3.2` |
| Build ID (1.3.2) | `A3B75BCD3311385AEED67FBEEB79CBB7BF02F471` | `A16802625E7826BF83B6F9708E475B912A9AB7DF` |
| Mod folder | [`mod/Native 4x3 Aspect Ratio/`](mod/Native%204x3%20Aspect%20Ratio/) | [`mod-shield/Native 4x3 Aspect Ratio/`](mod-shield/Native%204x3%20Aspect%20Ratio/) |
| Changelog | [`CHANGELOG.md`](CHANGELOG.md) | same |

The mod folder is generated by the scripts in [`tools/`](tools/) from the game executable and assets, which you must dump from your own copy of the game. See [`AGENTS.md`](AGENTS.md) for build and verify commands, the current state and the addresses used, and [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) for the development log.
