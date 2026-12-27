# Switch 4:3 Mods

[![Support me on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/pyrodonkey)

Native 4:3 aspect-ratio mods for Nintendo Switch games. "Native" means the game renders at 4:3 and its UI is re-laid out for the 4:3 screen, instead of a 16:9 picture stretched or letterboxed by the emulator: the 3D view is patched to 4:3, the camera still frames each room correctly, and HUD, menus and transitions fit the taller screen.

## Mods

| Game | Needs game version | Download | Install steps |
| --- | --- | --- | --- |
| Super Mario Bros. Wonder | 1.2.1 | <!-- download:smbw -->[Download v1.3.1](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/smbw-v1.3.1/SMBW-4x3-Native-v1.3.1-for-game-1.2.1.zip)<!-- /download:smbw --> | [Install](super-mario-bros-wonder/README.md#install) |
| The Legend of Zelda: Breath of the Wild | 1.6.0 or 1.9.0 | <!-- download:botw -->[Download v1.1.0 (1.6.0)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/botw-v1.1.0/BOTW-4x3-Native-v1.1.0-for-game-1.6.0.zip) · [Download v1.1.0 (1.9.0)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/botw-v1.1.0/BOTW-4x3-Native-v1.1.0-for-game-1.9.0.zip)<!-- /download:botw --> | [Install](the-legend-of-zelda-breath-of-the-wild/README.md#install) |
| Pokémon Sword and Pokémon Shield (early version) | 1.3.2 | <!-- download:pkmnsw -->[Download v0.1.0 (Sword)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/pkmnsw-v0.1.0/PKMNSW-4x3-Native-v0.1.0-for-game-1.3.2.zip) · [Download v0.1.0 (Shield)](https://github.com/PyroDonkey/switch-4x3-mods/releases/download/pkmnsw-v0.1.0/PKMNSH-4x3-Native-v0.1.0-for-game-1.3.2.zip)<!-- /download:pkmnsw --> | [Install](pokemon-sword/README.md#install) |

Tested on Switch emulators and on native runners: Super Mario Bros. Wonder on Windows and Android (Retroid Pocket Nova), and on native runners on Android from v1.3.1; Breath of the Wild on Windows, with game v1.9.0 also on native runners on Android; Pokémon Sword on Windows and on native runners on Android, and Pokémon Shield on Windows, both only in the opening of the game so far. Each mod only works with the game version listed, so update your game first. To install, follow the install guide linked for your game in the table above; it also covers updating and troubleshooting.

## How the mods are made

[`docs/aspect-ratio-guide.md`](docs/aspect-ratio-guide.md) is a technical reference for building native aspect-ratio mods for Switch games: finding and patching the aspect constant, fixing camera logic, transforming nn::ui2d layouts (BFLYT/BFLAN), and verifying the result. It uses Super Mario Bros. Wonder and Breath of the Wild as worked examples, and the method applies to other ratios too.

This repo contains only modified files and the tools that produce them. It contains no game files or keys; you need your own dumped copy of the game to rebuild a mod.

## Thanks

- [Fayaz Shaikh (fayaz12g)](https://github.com/fayaz12g): [AnyAspectRatio](https://github.com/fayaz12g/won-aar) for Super Mario Bros. Wonder, the starting point for this project.
- [KillswitchR6](https://gamebanana.com/members/5605015): the [v1.2.1 port of the 32:9 Super Ultrawide mod](https://gamebanana.com/mods/690034), source of the 1.2.1 aspect-ratio address and build ID.
- [Stevens](https://gamebanana.com/members/2745830), [KeatonTheBot](https://gamebanana.com/members/2739690) and [Fl4sh_#9174](https://gamebanana.com/members/3083977): the original 32:9 mod and the [Aspect Ratio Mods](https://gamebanana.com/mods/474766) for Super Mario Bros. Wonder, whose camera approach for narrow ratios informed this one.

## License

The tools, documentation and code patches written for this repo are under the [MIT License](LICENSE). Game assets are not: the modified layout, level and cutscene files are derived from Nintendo's game data and remain Nintendo's property. Nintendo Switch, Super Mario Bros. Wonder and The Legend of Zelda: Breath of the Wild are trademarks of Nintendo; Pokémon, Pokémon Sword and Pokémon Shield are trademarks of Nintendo, Creatures Inc. and GAME FREAK inc.; this project is not affiliated with or endorsed by Nintendo.
