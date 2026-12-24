# Which platforms can have cheats

Checked on 2026-12-22 against openFPGA Library's inventory (553 cores with a release, 485 platforms) and libretro-database's lists. The code forms come
from 535 lists, at most 14 for each platform, not from all of them. The plugin and the Cheat Manager's program were tried with real lists for 26 platforms, on a PC. Nothing here has been tried with a core, except PlayStation, whose core is in work.

**Every platform where the user picks a game file can have cheats.** What a core has to do is the same everywhere: [read the game's list](https://github.com/GuardianSoul/openfpga-CheatManager/blob/main/ADDING-SUPPORT.md)
and write the values. No core uses up what that takes: `cheats` needs one of four `platform_ids` (the most in use is three) and one data
slot (the most in use is 12).

## With lists online

*As it is*: the Cheat Manager can read the codes in the lists today. *The plugin converts*: see below.

| Platform (id) | Lists | Game known by | Codes in the lists | Cheat Manager |
|---|---|---|---|---|
| PlayStation (`playstation`, `psx`) | 2,738 | code on the disc | `80012345 0063` | as it is, built |
| Nintendo DS (`nds`) | 4,204 | code in the ROM, or name | 8 and 8 digits | as it is |
| Nintendo 64 (`n64`) | 1,345 | code in the ROM, or name | `8102B780 2400` | as it is |
| Saturn (`saturn`) | 192 | name of the .cue | `1600DEBC 0000` | as it is |
| Mega CD (`megacd`) | 17 | name | `FF9516:0099` | as it is |
| PC Engine CD (`pcecd`) | 138 | name of the .cue | `1F057B:09` | as it is |
| Virtual Boy (`virtualboy`) | 10 | name | `050087A6:63` | as it is |
| Neo Geo Pocket (Color) (`ngpc`, `jtngp`, `jtngpc`) | 34 | name | `0C0A:00` | as it is |
| Game Boy Advance (`gba`) | 516 | name | `000060E8 000A`; some GameShark codes are encrypted, 8 and 8 digits | as it is, without the encrypted ones |
| WonderSwan (`wonderswan`) | 15 | name | addresses of 6 and of 7 digits | the plugin converts |
| PC Engine (`pce`) | 326 | name | `1F03D8:2F`, some address lines | the plugin converts |
| NES (`nes`, `pocketwide_nes`), Disk System too | 2,376 | name | Game Genie and `001F:03` mixed | the plugin converts |
| SNES (`snes`) | 2,779 | name | `7E052269` and Game Genie mixed | the plugin converts |
| Mega Drive, 32X (`genesis`, `32x`) | 2,124 | name | `FFF130:0909` and Game Genie mixed | the plugin converts |
| Game Boy (Color) (`gb`, `gbc`, `sgb`) | 2,456 | name | GameShark and Game Genie, up to 9 digits | the plugin converts |
| Master System, Game Gear, SG-1000 (`sms`, `gg`, `sg1000`) | 1,568 | name | Action Replay and Game Genie mixed | the plugin converts |
| Dreamcast (`dreamcast`) | 295 | name of the game's .json | address lines | the plugin converts |
| Atari 5200, 7800, Lynx, Jaguar | 206 | name | address lines | the plugin converts |
| Atari 2600 (`2600`) | 22 | name | address lines | not built |
| ColecoVision (`coleco`) | 89 | name | address lines | the plugin converts |
| Intellivision (`intv`) | 8 | name | address lines | not built |
| MSX, MSX2 (`msx`, `msx2`) | 738 | name | address lines | not built |
| ZX Spectrum (`zxspectrum`) | 3,683 | name | `Z 8 32266 0 0`, decimal | the plugin converts |
| Amstrad (`amstrad`) | 17 | name | address lines, for GX4000 cartridges | not built |
| Arcade (357 platforms) | 72 | the platform is the game | address lines | not built: the lists have MAME's set names, so somebody must say which list belongs to which core |

The first nine rows were tried: the Cheat Manager's program read the sampled lists on a PC. It shows every cheat that has a code, except
30 encrypted ones of the 149 for Game Boy Advance and what came after the 400th cheat of a list (now the 2,400th). In all rows many cheats have a `?` for a value that the user must fill in: 451 of
the 722 shown for PlayStation, all 19 for the black and white Neo Geo Pocket. Without the plugin the program showed between none (Atari 2600, Dreamcast) and
nearly all (NES, but with `001F:03` read as two codes).

**Name**: the ROM's file name without its extension, so the file format doesn't matter. Lists have the usual names (`Aerobiz (USA)`); a game with
another name needs its list renamed.

## Without lists online

Same rules, but the user makes the list: Vectrex, CD-i, Neo Geo and Neo Geo CD, Channel F, Odyssey 2, Arcadia 2001, Astrocade, CreatiVision, VC 4000, Studio II,
Supervision, Gamate, Mega Duck, Game.com, GameKing, Pokemon Mini, Adventure Vision, Arduboy, N-Gage, Tamagotchi, GameTank and most computers.

## Not

- Cores without a game to cheat in: players for music and pictures, tools, tests.
- Cores that are one game (Doom, Quake, Tyrian and so on): possible with `id = none`, but the cheats must be made for that port.
- Computers whose game loads from a disk or tape anywhere in memory: a cheat holds for the version it was made with.

Neo Geo, arcade, Atari 2600, Intellivision, MSX and Amstrad have no console file yet: for the last four it is not known where the address lines count from
(the Atari 2600 lists even use two ways), arcade lists have names that say nothing to a Pocket core.

## Converted codes

Lists that need it have codes of several devices, RetroArch's address lines, or several lists for one game. The [plugin](plugin.md) makes one
list of them in one form, `code = 8+8`, so no core has to know a cheat device:

| | |
|---|---|
| First number, bits 0-27 | The address as the console's processor sees it. Game Boy: bits 16-19 are the RAM bank, 0 for the one that is switched in |
| First number, bits 28-31 | `0`, `1`, `2`: the value has 8, 16, 32 bits. `3`: 8 bits, only those that are 1 in bits 8-15 of the second number. `8`: 8 bits, only where the game would read bits 8-15 of the second number there |
| Second number | The value, as the processor reads it |

What the core does follows from the address: RAM is written again for every picture, for ROM the game reads the value instead.

A cheat with a code that can't be converted for sure is left out whole, and the report says how many: damaged codes, Xploder's for Game Boy, longer SNES
codes, address lines that count or compare, a ZX Spectrum memory bank. Game Genie's codes were checked against its own order of bits and with real lists: the addresses fall
in the game's ROM, and Mega Drive codes give the processor's usual instructions.

A list the user adds by hand is not converted and must have its codes in this form.
