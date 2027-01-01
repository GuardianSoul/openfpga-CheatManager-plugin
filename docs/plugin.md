# The plugin Update Cheat Files

[plugin/](../plugin) finds lists for the games on the card. The Cheat Manager doesn't need it: a list you put in the folder yourself works
the same way.

## Shared, and per console

| File | |
|---|---|
| `lib.rs` | Fetching, placing, the report, `games.txt` |
| `lists.rs` | Comparing names, the remarks above a list, recognising its own files |
| `card.rs` | Files on the card |
| `folder.rs` | Cores that [read the lists themselves](https://github.com/GuardianSoul/openfpga-CheatManager/blob/main/ADDING-SUPPORT.md), the switches in a list, people's own lists |
| `consoles.rs` | Reads the console files |
| `cd.rs` | `read = cd`: finds `.cue` and `.m3u` games and reads the code on the disc |
| `codes.rs` | Remembers the codes of games on CD for the next run |
| `cart.rs` | `read = name` and `read = rom`: games that are one file |
| `fill.rs` | Which cheats can't be switched on, and what doesn't fit in the Cheat Manager |
| `convert.rs` | Codes of cheat devices and RetroArch's address lines as address and value; several lists as one |

A core with `cheats` in its `platform_ids` reads the lists itself. What the plugin has to know about its console is built in, the drafts below; the games' extensions come from the core's first data slot.
Not for a core that brings a console file: its other platforms, such as Game Boy Advance for a DS core that also opens those files, don't count.
For a core with a cheat file of its own it stands in the console file on the card, `Assets/cheats/common/<platform>.system`. The Cheat Manager skips these lines:

| Name | Value |
|---|---|
| `games` | The folder with the console's games, or several with commas between them, for cores that keep them apart. A game in two folders counts once |
| `read` | How games are recognised. `cd`: cue sheets, playlists, and the code in the disc's `SYSTEM.CNF`. `name sfc smc`: files with one of these extensions, by their name. `rom 0x0C 0x1E nds`: four letters or digits at the first place in the ROM and the revision's number at the second, `ADME` or `ADME.1` |
| `convert` | Optional: `pairs`, `nes`, `snes`, `gb`, `sega8`, `genesis` or `zx`. The plugin then writes every code as [address and value](platforms.md#converted-codes); `code` must be `8+8`. With `code = cht`, `gb`, `sega8`, `pairs` and `gba` only check the codes and write them as such cores read them. Without it codes stay as they are |
| `base` | Optional: the address that RetroArch's address lines count from, such as `0x7E0000`. Without it cheats with those lines are left out |
| `order` | `big` if the processor has a number's highest byte first |
| `buttons` | Optional: the codes that wait for buttons, so that names can say which, as in `Walk Through Walls (R+B, L+B)`. Between `;`: a code's first number, then the names of its buttons from bit 0 on, with `Select`, `Start`, `L` and `R` written so. The second number has two halves: a button counts if its bit is 0 in the high half, and must be pressed if it is also 0 in the low half |
| `lists` | The collection on GitHub: `owner/repository/branch/folder` |
| `backup` | Optional: another copy of that folder than the plugin's own, written the same way, for when `lists` can't be used, see [below](#when-the-lists-cant-be-fetched) |
| `licence` | The collection's licence; it goes in every list and in the report |
| `device` | `yes` if the last ( ) of a list's name is the cheat device (GameShark) |

A console file without `lists` is one the plugin passes over.

## Upkeep

Apart from a few renamed games (`RENAMED`) there is no table of games, codes or lists. Names are compared when the plugin runs, with what is on the card and in the collection at that moment,
so new and changed lists arrive without a release. What can still need work:

- **The collection moves, or gets another licence:** two lines in the console file, in the next version of the core that brings it. Until then the plugin uses its copy, and says so; lists on the card
  keep working.
- **A console with another kind of game file or code:** one function for `read` or `convert`, once. A console with the same kind needs only a console file.
- **GitHub changes its file list, or the plugin system changes:** a repair of the plugin.
- **The collection names its lists in another way:** the comparison in `lists.rs`. The plugin then reports "No list found"; it never places a wrong list for it.

Which platforms can have cheats, and what the plugin still needs for them: [platforms.md](platforms.md).

Console files for 26 of them are in [consoles/drafts](../consoles/drafts), in no package. The plugin has 22 of them built in.

## When the lists can't be fetched

The plugin asks `lists` first, always. After that it looks in its own repository, which has a copy of all of libretro-database's cheat lists, for every platform:
`<owner>/<repo>/<path>` of the `lists` line below `backup/`. So a new platform has a backup without another line. A console file can name another copy with `backup`.
When the copy isn't there either, the plugin only says what is wrong.

| What happens | What the plugin does |
|---|---|
| The collection's index is gone, damaged, not whole, or GitHub refuses or has an error | The whole run uses the copy; window and report say so and why |
| One list is gone, damaged or refused | A game without a list gets the one from the copy, and the report counts these. A list that is on the card stays |
| The collection has no list for a game | That is no error, and the copy isn't asked: "No list found" |
| GitHub takes no more requests | It allows 60 index requests an hour per internet connection. The copy's index is an ordinary file, `<folder>.json`, which doesn't count there. After the first refusal the collection isn't asked again in that run |
| The copy can't be used either | It stops and says so; no list on the card changes |
| There is no connection, or it breaks | Pocket Sync and pupdate then end the plugin themselves, so it can't try the copy, which is on GitHub too. It says beforehand what that means. Every list that was placed is whole; the next run does the rest |

The copy may be older than what is on the card, so from it only games without a list get one: it never replaces, shortens or takes away a list. The next run that reaches the
collection brings the newer ones.

The copy never needs refreshing for this to work. `python3 scripts/copy_lists.py <the plugin's repository>` makes it or refreshes it, all platforms at once, with the licence, the credit and
the commit it is from, and commits it there without pushing. Pocket Sync and pupdate install only `plugin.wasm` and `plugin.json` of a release, so nobody downloads the copy with the plugin. `scripts/check_copy.py` checks that script.

## What it writes

`<list's name> [<code>].cht`: the list, below two or three remarks, which start with `;`. In a cheat list `#` starts a cheat's name.

Cheats that the Cheat Manager could only show in grey are left out and the others numbered anew: a value left open (`300C1234+00??`), a kind of code that `types` in the
console file doesn't have, or more codes than `max`. The second remark then says how many, and ends with a checksum over the lists and those lines of the console file it was
made from. A list without such cheats stays as it is. Is nothing left, no list is placed and the report names the game. A list longer than the Cheat Manager holds (2,400 cheats, 132,096 bytes of codes and names) is
placed whole; the report names what it doesn't show.

With `id = filename` it is `<the game's file name>.cht`, one list made of all that fit the game: the same codes once, and the device in ( ) where two
cheats have the same name. If the game's file gets
another name, the next run makes a new list and says that the old one does nothing; the choices have to be made again.

**What is on.** When a core reads the list itself, the switches stand in it. The checksum is over the list with everything off, so a list with other switches is still the plugin's own. A newer list gets the choices
of the old one, for cheats with the same name and codes; the window and the report name those that are gone. A list in such a folder with cheats without an `_enable` line gets those lines, off.

**People's own lists.** The Cheat Manager and the core must have the same file, so there are never two copies: every `.cht` next to a game (`Assets/<platform>/common` and below) or loose in `Assets/cheats/common` is **moved** to
`Assets/cheats/common/<platform>/<the game's file name>.cht`, also when no core on the card reads it yet. It is written there, read back, compared, and only then removed from its old place. If anything goes wrong it stays where it was and the new
file goes. A downloaded list with that name gets `(downloaded)` behind its name and keeps its choices; it gets the plain name back when yours is gone.

A file stays where it is when

- every core on the card that reads `.cht` files for that console looks next to the game: a data slot for `.cht` and no `cheats` in `platform_ids`. Moving it would switch its cheats off. If another core does use the folder, the file moves, and the window and
  the report say which core no longer finds it;
- no game on the card has its name, it isn't a cheat list the plugin can read, or an earlier Cheat Manager made it;
- another list of yours already has the name.

`Your own cheat files report.txt` in `Assets/cheats/common` names each file with its reason or with its old and new place, also of earlier runs. All this happens before the plugin needs the internet.

    ; Placed by the plugin Update Cheat Files, <git checksum of the list>
    ; From libretro-database, cht/<console>/<list>, CC BY-SA 4.0. ...
    ; game = Spyro - Year of the Dragon (USA) (Rev 1)

The checksum tells whether somebody changed the list since; then the plugin leaves it alone.

`; game =` is the name of the file the game is started with, without folder and extension. It is only there when the code alone is not enough:

- another game on the card has the same code but is another version (an original and its Rev 1);
- the game has several discs, each with its own code, and there is a list for one of them.

**Copies.** On every platform that knows its games by a code, one list is for all files with that code, also a changed or renamed copy of the game. It then has no such line. A console file with `read = rom` (Nintendo DS) reads
the revision as well, so there it always holds. Elsewhere a code can stand for two versions with other cheats, so a file only shares the list if

- it is the only list on the card for that code, and the discs of the game don't have a list each;
- the file's name and the list's name the same revision, version, beta or demo. A name that says nothing counts as the original.

The Cheat Manager and the core use it: [the name check](https://github.com/GuardianSoul/openfpga-CheatManager/blob/main/docs/cheat-file.md#the-name-check).

**`games.txt`**, in `Assets/cheats/common`: every list on the card, of all consoles, also your own; one path a line, sorted by console and name, with a mark for lists that have cheats on and the console's tag. Above them a line for each platform without a console file, `gbc/|Game Boy Color`: the name people see, from `Platforms/gbc.json`. A core can't see which
files are on the card, so the Cheat Manager shows what is in here. It adds a list that you pick itself, and takes out one that is gone.
Left out: a list that the plugin placed earlier, that nobody changed since, and in which no cheat can be switched on. The file stays.

**`copies.txt`**, there too, only when it is needed: the lists that count for more than one file on the card. The list's path, then a line with `+` for each file's name, without folder and extension, or with `*` if that game has several discs with a code each. In
`games.txt` such a list has the mark `+`. A `*` after the mark says that a list with a disc in its name is for all discs of the game; the Cheat Manager then leaves out the disc. The Cheat Manager then first asks which copy, [All copies](https://github.com/GuardianSoul/openfpga-CheatManager/blob/main/docs/how-it-works.md) or one of them. A list with `; game =` in it is for one file and is not in here.

**A game's file gets another name.** At the next run the plugin changes this line in its own list, if only one game can be meant, and says so. The
choices in the cheat file stay under the old name until the list is opened once in the Cheat Manager, which then moves them. In a list that somebody
changed it touches nothing and says which line to correct.

**Other versions.** Of libretro's 2,739 PlayStation lists (December 2026) 83 name a revision, for 70 games; 47 of those games also have a list for the
original. 82 games have a list with two or more
regions, such as (USA, Canada): Redump adds a region when the same disc was sold there too, so (USA) fits those if no other list could be meant. No-Intro put the languages in later: `(USA) (En,Fr,De)` and `(USA)` count as the same game if only one of the two names languages, English is one of them and no other list could be meant. On PlayStation too: of the 355 lists that name no languages while
Redump's names have them with English, 352 can stand for only one disc; the other three (Army Men - Air Attack, F1 2000, F1 Championship Season 2000, all Europe) are for one of two. What a name says of the cartridge
or of how the disc was pressed doesn't count: `(SGB Enhanced)`, `(CGB+SGB Enhanced)`, `(GB Compatible)`, `(EDC)`; all 37 discs that Redump has with and without (EDC) have the same size and serial. Nor do accents (Pokémon,
Pokemon), the order of regions, or a space before a number (GB2, GB 2). Lists for another version are named in the report and not placed, except on Game Boy and Game Boy Color.

**`codes.txt`,** in the plugin's own folder on the computer, not on the card: the code of each game on CD that has one on its disc, with the size of the game's files. A later run reads such a game again only when a size
changed, or when it could not be read. Each run keeps only the games it found. Without the file, or with a damaged one, every game is read. Cartridges are always read: it is one small read, and many have the same size. A disc replaced by another
with the same name and size isn't noticed; the date would show it, but can't be asked for. Measured in 0.1.2, which still used the date and remembered cartridges too, with 190 games on a card that another program was reading at the same time
(December 2026): finding the games and their codes took 47 seconds, and half a second in the next run. Not measured again on a card since.

**Files dated before 1970.** pupdate 5.9.0 to 5.14.2 runs plugins with Extism 1.13 (wasi-common 37.0.3), which ends the whole program when a plugin asks for the size or date of such a file or folder; a plugin can't catch that. Extism 1.42 doesn't.
So the plugin never asks (`card.rs`): a file or folder is there if it opens, a size is where the file ends, a folder's entries say themselves what they are. Reported, with a fix, by Franknozly (pull request 1 of the plugin). That fix was for 0.1.1 and
doesn't cover `codes.rs` of 0.1.2, and it looks through the whole folder for each file: 1,000 games in one folder took 3.2 seconds, against 0.2 now. `check_plugin.py` reads the source for such questions, and with
`--runtime ~/.net/pupdate/*/libextism.so` (unpacked there by pupdate) does everything on pupdate's own runtime, with files from 1960 among it.

**Another revision on Game Boy.** Measured on the cheats that have the same name in the lists for two revisions of a game (December 2026): on PlayStation 44 of 510 have the same code, on DS about a fifth, on Nintendo 64 a quarter; there a list for
another revision is of no use. On Game Boy and Game Boy Color 7 of 8 codes for memory are the same (the eighth is a typing error in the list) but only 71 of 124 patches of the program. So a game without a list for its own revision gets the one
for the last other revision, with only the cheats that change nothing but memory (8000 and up). The report says how many of how many. All 571 memory codes for Pokemon - Crystal Version stand for the same variables in its Rev 1 (symbols of pret/pokecrystal).

**Titles.** If no list has a game's title for its region, one that differs in spaces ("Bomber Man", "Bomberman") or in an article ("A Christmas Carol", "Christmas Carol, A") fits, if there is one such title and the numbers in it are the same. On all known
Game Boy, DS and PlayStation games that never finds another game's list. Longer or shorter titles do (27 of 30 on PlayStation), so for those `RENAMED` in `lists.rs` names the few games whose lists have an outdated name. A new line there is never needed for the rest to work.

**What a second run does.** It asks for the collection's index and fetches and writes nothing else, unless a list or a game is new or changed. A new version of the plugin doesn't make lists again either, unless `MADE_AS` in `lists.rs` says that it writes them in another way.

## Ideas, not built

- **Choose the value on the Pocket.** Many open values are an item or a character from a fixed set. If a list named that set, the Cheat Manager could
  offer it as a choice instead of leaving the cheat out.
