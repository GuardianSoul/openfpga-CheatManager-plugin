# Update Cheat Files

A plugin for Pocket Sync and pupdate. It looks at the games on your SD card, downloads their cheats from [libretro-database](https://github.com/libretro/libretro-database)
and puts them where [Cheat Manager](https://github.com/GuardianSoul/openfpga-CheatManager) finds them. It asks no questions.

- **Run it again whenever you add games.** The cheats you turned on stay on.
- **It only adds cheats that are for your version of the game.** For that, the game's file needs its usual name, such as `Spyro the Dragon (USA).cue`. If the plugin isn't sure, it adds nothing and tells you which cheats there are. Game Boy games can also get cheats made for another revision, but only the kind that normally works in both.
- **It adds the buttons to a Nintendo DS cheat's name** when you need them in the game, such as `Walk Through Walls (R+B, L+B)`. With two combinations, one is often for on and the other for off.
- **Several copies of a game** share one list of cheats if they have the same game code, as on PlayStation and Nintendo DS. Cheat Manager then asks which copy you want: change a cheat for all copies, or for one. On platforms without game codes, each file has its own list.
- **Cheats that can't work are left out,** such as those where you have to fill in a value yourself.
- **Your own cheat files are kept.** A `.cht` file next to a game is moved to the Cheats folder, so there is always one file for a game. If only a core that looks next to the game can use it, it stays there. The plugin never changes cheats you wrote yourself.
- **Games without a supported core are skipped,** and the plugin tells you which.
- **If libretro-database can't be reached,** it uses a copy in the plugin's own repository.

What happened to each game is in `Cheat lists report.txt`, in the folder `Assets/cheats/common/<platform>`, such as `Assets/cheats/common/gbc`. More details: [how the plugin works](docs/plugin.md).

## Install

- **Pocket Sync:** Plugins, add `https://github.com/GuardianSoul/openfpga-CheatManager-plugin`.
- **pupdate:** `pupdate plugins -i GuardianSoul/openfpga-CheatManager-plugin`, then `pupdate plugins -r "Update Cheat Files" -p /path/to/the/SD/card`.

First put [Cheat Manager](https://github.com/GuardianSoul/openfpga-CheatManager) and a core that supports it on the SD card.

## Build and check

    sh plugin/scripts/build.sh                                        # cargo with the wasm32-wasip1 target
    uv run --with extism python plugin/tests/check_plugin.py --faults # a made-up card and server, then the planted faults

## How this was made

This plugin was written with AI coding assistants (Anthropic Claude). A human maintainer directed the work and made the design decisions. It is checked on a made-up SD card, with
faults planted in it that the check must catch. Even so, review it with that origin in mind.

## Licences

- **The plugin's code:** MIT, [LICENSE](LICENSE); the libraries built into `plugin.wasm`: [THIRD_PARTY_LICENSES.md](plugin/THIRD_PARTY_LICENSES.md).
  [Franknozly](https://github.com/Franknozly) found how to handle files dated before 1970 (`card.rs`).
- **The cheat lists in `backup/`:** CC BY-SA 4.0. They are an unchanged copy of libretro-database, made by the libretro project and its contributors, and not part of the plugin or its download.
