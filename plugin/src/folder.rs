// SPDX-License-Identifier: MIT
// Cores that read the lists in Assets/cheats/common/<platform> themselves: those with `cheats` in platform_ids. The Cheat Manager puts the
// switches in the list, so a list keeps what is on when this plugin makes it again.
use crate::card;
use crate::consoles::Console;
use crate::fill::field;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

macro_rules! drafts { ($($n:literal)*) => { &[$(($n, include_str!(concat!("../../consoles/drafts/", $n, ".system")))),*] } }
const DRAFTS: &[(&str, &str)] = drafts!("32X" "Atari 5200" "Atari 7800" "ColecoVision" "Game Boy" "Game Boy Advance" "Game Boy Color" "Game Gear" "Jaguar" "Lynx" "Master System" "Mega CD" "Mega Drive"
    "NES" "Neo Geo Pocket Color" "Nintendo 64" "PC Engine" "PC Engine CD" "SG-1000" "SNES" "Virtual Boy" "WonderSwan Color");
/// The first line of the console files and of the .cht files that earlier versions wrote.
const MADE: &str = "# Made by the plugin Update Cheat Files";
const MARK: &[u8] = b"# Cheat Manager";
const NO_CORE: &str = "no core on this SD card reads cheats from the Cheats folder";
const REPORT: &str = "Your own cheat files report.txt";

fn at(folder: &str) -> PathBuf { Path::new(card::CARD).join(folder) }
fn common() -> PathBuf { at("Assets/cheats/common") }
fn json(path: &Path) -> Option<Value> { let d = card::read(path).ok()?; serde_json::from_slice(d.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&d)).ok() }
fn setting<'a>(text: &'a str, key: &str) -> Option<&'a str> { text.lines().filter(|l| !l.starts_with('#')).filter_map(|l| l.split_once('=')).find(|(k, _)| k.trim() == key).map(|(_, v)| v.trim()) }
fn folders(games: &str) -> BTreeSet<String> { games.split(',').map(|g| g.trim().to_lowercase()).filter(|g| !g.is_empty()).collect() }
fn draft(platform: &str) -> Option<&'static (&'static str, &'static str)> { DRAFTS.iter().find(|(_, d)| folders(setting(d, "games").unwrap_or_default()).contains(&format!("assets/{platform}/common"))) }

/// A core's platforms and the extensions of its games, if it may open the Cheats folder.
fn core(folder: &Path) -> Option<(Vec<String>, BTreeSet<String>)> {
    let ids: Vec<String> = json(&folder.join("core.json"))?["core"]["metadata"]["platform_ids"].as_array()?.iter().filter_map(|p| Some(p.as_str()?.to_lowercase())).collect();
    if !ids.iter().any(|p| p == "cheats") { return None }
    let data = json(&folder.join("data.json"))?;
    let exts = data["data"]["data_slots"].as_array()?.first()?["extensions"].as_array()?.iter().filter_map(|e| Some(e.as_str()?.to_ascii_lowercase())).collect();
    Some((ids.into_iter().filter(|p| p != "cheats" && p != "cheatmanager").collect(), exts))
}

/// A core whose own cheat file has a console file on the card reads no lists: of its other platforms (a DS core that also opens Game Boy Advance files) it reads no cheats.
fn has_file(id: &str, known: &[Console]) -> bool {
    let games = format!("assets/{id}/common");
    known.iter().any(|c| folders(&c.games.join(",")).contains(&games)) || card::is_file(&common().join(format!("{id}.system")))
}

/// What people see: the platform's name as the Pocket shows it, if the Cheat Manager has room for it (23 plain characters), else that of the draft, else the folder's.
pub fn shown(platform: &str) -> String {
    let id = platform.to_lowercase();
    let name = json(&at(&format!("Platforms/{platform}.json"))).and_then(|j| Some(j["platform"]["name"].as_str()?.trim().to_string()));
    name.filter(|n| (1..=23).contains(&n.len()) && n.bytes().all(|b| (b' '..=b'~').contains(&b) && b != b'|')).unwrap_or_else(|| draft(&id).map_or(platform.to_string(), |d| d.0.to_string()))
}
/// The folder in Assets/cheats/common for a platform: its name in Assets, as it is written there already.
fn place(platform: &str) -> String {
    fs::read_dir(common()).into_iter().flatten().flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.file_name().to_string_lossy().into_owned()).find(|n| n.eq_ignore_ascii_case(platform)).unwrap_or_else(|| platform.to_lowercase())
}

/// What a console file would say, for each console whose core reads the lists. known: the consoles that have such a file.
pub fn readers(known: &[Console], said: &mut Vec<String>) -> Vec<(String, String)> {
    let mut wants: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for p in fs::read_dir(at("Cores")).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| card::is_dir(&p) && !card::name(p).starts_with('.')) {
        if let Some((ids, exts)) = core(&p).filter(|c| !c.0.iter().any(|i| has_file(i, known))) { for id in ids { wants.entry(id).or_default().extend(exts.iter().cloned()) } }
    }
    let mut found = Vec::new();
    for (platform, exts) in wants.iter() {
        let Some((_, draft)) = draft(platform) else { said.push(format!("This plugin knows no cheat lists for the platform {platform}; your own .cht files work.")); continue };
        let mut t = String::new();
        for l in draft.lines().filter(|l| !l.starts_with('#')) {
            let Some((k, _)) = l.split_once('=') else { continue };
            if ["tag", "lists", "licence", "convert", "base", "order", "backup", "device"].contains(&k.trim()) { t.push_str(l); t.push('\n') }
        }
        if platform == "gba" { t.push_str("convert = gba\n") }
        t.push_str(&format!("name = {}\nid = filename\ncode = cht\ngames = Assets/{platform}/common\nread = name {}\n", shown(platform), exts.iter().filter(|e| *e != "cht").cloned().collect::<Vec<_>>().join(" ")));
        found.push((place(platform), t));
    }
    if !found.is_empty() { let _ = card::create_dir_all(&common()); }
    found
}

/// What earlier versions of this plugin wrote and nothing reads any more.
pub fn clean() {
    for path in card::files(&common(), &["system"]) { if card::read(&path).is_ok_and(|d| d.starts_with(MADE.as_bytes())) { let _ = fs::remove_file(&path); } }
    let roms = common().join("roms.txt");
    if card::read_to_string(&roms).is_ok_and(|t| t.lines().all(|l| l.contains(".cht|/Assets/"))) { let _ = fs::remove_file(&roms); }
}

/// A line for each console with games on the card that get no cheats, because no core reads them.
pub fn without_core(consoles: &[Console]) -> Vec<String> {
    if !card::is_dir(&common()) { return Vec::new() }
    let covered: BTreeSet<String> = consoles.iter().flat_map(|c| folders(&c.games.join(","))).collect();
    DRAFTS.iter().filter_map(|(name, draft)| {
        let of = folders(setting(draft, "games")?);
        if consoles.iter().any(|c| c.name.eq_ignore_ascii_case(name)) || !of.is_disjoint(&covered) { return None }
        let exts: Vec<&str> = setting(draft, "read")?.split_whitespace().skip(1).filter(|e| !e.starts_with("0x")).collect();
        let games: BTreeSet<String> = setting(draft, "games")?.split(',').flat_map(|g| card::files(&at(g.trim()), &exts)).map(|p| card::stem(&p)).collect();
        (!games.is_empty()).then(|| format!("{name}: {} game{} skipped, {NO_CORE}", games.len(), if games.len() == 1 { "" } else { "s" }))
    }).collect()
}

// ---- the switches in a list
/// switch: None without a line, Some(None) when it says neither on nor off: a write that stopped halfway, or a word of somebody's own.
struct Cheat { name: String, code: String, switch: Option<Option<bool>> }
fn value(line: &[u8]) -> String { String::from_utf8_lossy(line).split_once('=').map_or(String::new(), |v| v.1.trim().trim_matches('"').trim().to_string()) }
fn lines(list: &[u8]) -> impl Iterator<Item = &[u8]> { list.split_inclusive(|b| *b == b'\n') }
fn cheats(list: &[u8]) -> BTreeMap<u32, Cheat> {
    let mut all = BTreeMap::new();
    for (line, (n, key, ..)) in lines(list).filter_map(|l| Some((l, field(l)?))) {
        let c = all.entry(n).or_insert(Cheat { name: String::new(), code: String::new(), switch: None });
        match key.as_str() { "desc" => c.name = value(line), "code" => c.code.push_str(&value(line)), "address" if c.code.is_empty() => c.code = value(line),
            "enable" => c.switch = Some(match value(line).to_ascii_lowercase().split_whitespace().next().unwrap_or("") { "true" | "1" => Some(true), "false" | "0" => Some(false), _ => None }), _ => {} }
    }
    all.retain(|_, c| !c.code.is_empty());
    all
}
pub fn any_on(list: &[u8]) -> bool { cheats(list).values().any(|c| c.switch == Some(Some(true))) }

/// to: on, off, or None for a line that stays as it is.
fn switched(list: &[u8], to: impl Fn(u32) -> Option<bool>) -> Vec<u8> {
    let mut out = Vec::new();
    for l in lines(list) {
        match field(l) {
            Some((n, key, ..)) if key == "enable" && to(n).is_some() => { out.extend(format!("cheat{n}_enable = {}", to(n) == Some(true)).as_bytes()); out.extend(if l.ends_with(b"\r\n") { &b"\r\n"[..] } else if l.ends_with(b"\n") { &b"\n"[..] } else { &b""[..] }) }
            _ => out.extend(l),
        }
    }
    out
}
/// The list as this plugin made it, with everything off.
pub fn all_off(list: &[u8]) -> Vec<u8> { switched(list, |_| Some(false)) }
/// new, with the cheats on that are on in old; and the names of those that are not in it any more.
pub fn keep(old: &[u8], new: &[u8]) -> (Vec<u8>, Vec<String>) {
    let (old, now) = (cheats(old), cheats(new));
    let on: Vec<&Cheat> = old.values().filter(|c| c.switch == Some(Some(true))).collect();
    let same = |a: &Cheat, b: &Cheat| a.name == b.name && a.code == b.code;
    let gone = on.iter().filter(|o| !now.values().any(|c| same(c, o))).map(|o| o.name.clone()).collect();
    (switched(new, |n| Some(now.get(&n).is_some_and(|c| on.iter().any(|o| same(c, o))))), gone)
}
/// The list with a switch, off, for every cheat that has none or one that says neither on nor off. None: nothing to do.
pub fn with_switches(list: &[u8]) -> Option<Vec<u8>> {
    let all = cheats(list);
    let missing: BTreeSet<u32> = all.iter().filter(|c| c.1.switch.is_none()).map(|c| *c.0).collect();
    let bad = |n: u32| all.get(&n).is_some_and(|c| c.switch == Some(None));
    if missing.is_empty() && !all.keys().any(|n| bad(*n)) { return None }
    let list = &switched(list, |n| if bad(n) { Some(false) } else { None });
    let mut last: BTreeMap<u32, usize> = BTreeMap::new();
    for (i, l) in lines(list).enumerate() { if let Some((n, ..)) = field(l) { last.insert(n, i); } }
    let end = if list.windows(2).any(|w| w == b"\r\n") { "\r\n" } else { "\n" };
    let mut out = Vec::new();
    for (i, l) in lines(list).enumerate() {
        out.extend(l);
        if let Some((n, ..)) = field(l) { if last[&n] == i && missing.contains(&n) { if !l.ends_with(b"\n") { out.extend(end.as_bytes()) } out.extend(format!("cheat{n}_enable = false{end}").as_bytes()) } }
    }
    Some(out)
}

// ---- lists people put on the card themselves
/// The folder a platform's lists go in: its own, or that of a console file that names its games.
fn console_of(platform: &str, consoles: &[Console]) -> String {
    let games = format!("assets/{}/common", platform.to_lowercase());
    if let Some(c) = consoles.iter().find(|c| folders(&c.games.join(",")).contains(&games)) { return card::name(&c.folder) }
    place(platform)
}
/// The cores on the card that read .cht files, by platform: those that use the Cheats folder, and those that only look next to the game (a data slot for .cht, no `cheats`).
fn cht_cores(known: &[Console]) -> BTreeMap<String, (Vec<String>, Vec<String>)> {
    let mut all: BTreeMap<String, (Vec<String>, Vec<String>)> = BTreeMap::new();
    let mut folders: Vec<PathBuf> = fs::read_dir(at("Cores")).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| card::is_dir(&p) && !card::name(p).starts_with('.')).collect();
    folders.sort();
    for p in folders {
        let ids: Vec<String> = json(&p.join("core.json")).and_then(|j| Some(j["core"]["metadata"]["platform_ids"].as_array()?.iter().filter_map(|p| Some(p.as_str()?.to_lowercase())).collect())).unwrap_or_default();
        let uses = ids.iter().any(|i| i == "cheats");
        let own = uses && ids.iter().any(|i| has_file(i, known));
        let slot = json(&p.join("data.json")).and_then(|j| Some(j["data"]["data_slots"].as_array()?.iter().flat_map(|s| s["extensions"].as_array().cloned().unwrap_or_default()).any(|e| e.as_str().is_some_and(|e| e.eq_ignore_ascii_case("cht"))))).unwrap_or(false);
        for id in ids.into_iter().filter(|i| !own || has_file(i, known)) { let c = all.entry(id).or_default(); if uses { c.0.push(card::name(&p)) } else if slot { c.1.push(card::name(&p)) } }
    }
    all
}

/// The name of a downloaded list when the plain one is taken by a list of somebody's own.
pub fn longer(plain: &str) -> String {
    let stem = plain.trim_end_matches(".cht");
    match stem.rfind(" [").filter(|_| stem.ends_with(']')) { Some(i) => format!("{} (downloaded){}.cht", &stem[..i], &stem[i..]), None => format!("{stem} (downloaded).cht") }
}
/// Where a downloaded list goes. Its longer name is for when the plain one is taken; it gets the plain one back when that is free again.
pub fn spot(folder: &Path, plain: &str) -> String {
    let long = longer(plain);
    match card::read(folder.join(plain)) {
        Ok(d) if !crate::lists::placed(&d) => long,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound && card::is_file(&folder.join(&long)) && fs::rename(folder.join(&long), folder.join(plain)).is_err() => long,
        _ => plain.to_string(),
    }
}

/// One list, moved: written under its new name, read back, and only then taken away from its old place. Whatever goes wrong, there is one of it afterwards, never two.
/// The downloaded list that has the name now gets the longer one. Ok: there was already one with the same cheats.
fn move_one(from: &Path, folder: &Path, plain: &str, data: &[u8]) -> Result<bool, String> {
    let to = folder.join(plain);
    let long = folder.join(longer(plain));
    let mut aside = false;
    match card::read(&to) {
        Ok(d) if !crate::lists::placed(&d) => {
            if all_off(&d) != all_off(data) { return Err(format!("another list of yours is already in {}/{plain}", card::name(folder))) }
            return fs::remove_file(from).map(|()| true).map_err(|e| format!("the same list is already in {}/{plain}, but this one could not be removed ({e})", card::name(folder)));
        }
        Ok(_) if (card::is_file(&long) || card::is_dir(&long)) => return Err(format!("{}/{plain} and {} are both taken", card::name(folder), card::name(&long))),
        Ok(_) => { fs::rename(&to, &long).map_err(|e| format!("the downloaded list there could not get another name ({e})"))?; aside = true }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(e.to_string()),
    }
    let done = (|| {
        card::create_dir_all(folder).and_then(|()| card::write(&to, data)).map_err(|e| format!("it could not be written in the Cheats folder ({e})"))?;
        if !card::read(&to).is_ok_and(|d| d == data) { return Err("it reads back differently in the Cheats folder".to_string()) }
        fs::remove_file(from).map_err(|e| format!("it can't be removed from there ({e})"))
    })();
    if done.is_err() {
        if card::is_file(&from) { let _ = fs::remove_file(&to); }
        if aside && !(card::is_file(&to) || card::is_dir(&to)) { let _ = fs::rename(&long, &to); }
    }
    done.map(|()| false)
}

const ARROW: &str = " -> ";
/// Moves the lists that stand next to a game, or in Assets/cheats/common itself, to the folder of their platform: the Cheat Manager and the core must have the same file.
/// true: something moved. One stays next to its game when every core for it that reads .cht files looks there. code: a game's code, for consoles whose lists have it in their name.
pub fn take_in(consoles: &[Console], code: impl Fn(&str, &str) -> Option<String>) -> bool {
    if !card::is_dir(&common()) { return false }
    let mut platforms: Vec<String> = fs::read_dir(at("Assets")).into_iter().flatten().flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|p| !p.starts_with('.') && !["cheats", "cheatmanager"].contains(&p.to_lowercase().as_str())).collect();
    platforms.sort();
    let mut found: Vec<(PathBuf, Option<&String>)> = platforms.iter().flat_map(|p| card::files(&at(&format!("Assets/{p}/common")), &["cht"]).into_iter().map(move |f| (f, Some(p)))).collect();
    let mut loose: Vec<PathBuf> = fs::read_dir(common()).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| card::is_file(&p) && card::has_ext(p, "cht") && !card::name(p).starts_with('.') && !card::name(p).to_lowercase().starts_with("how to add")).collect();
    loose.sort();
    found.extend(loose.into_iter().map(|f| (f, None)));
    if found.is_empty() { return false }
    // The games by name, with and without extension: "Game.gbc.cht" and "Game.cht" are both for Game.gbc.
    let mut games: BTreeMap<(&String, String), String> = BTreeMap::new();
    for p in &platforms { for f in card::all(&at(&format!("Assets/{p}/common"))) { if !card::has_ext(&f, "cht") { for n in [card::stem(&f), card::name(&f)] { games.entry((p, n.to_lowercase())).or_insert(card::stem(&f)); } } } }
    let cores = cht_cores(consoles);
    let (mut moved, mut left) = (Vec::new(), Vec::new());
    let name = |folder: &str| consoles.iter().find(|c| card::name(&c.folder) == folder).map_or_else(|| shown(folder), |c| c.name.clone());
    let (mut waiting, mut lost): (BTreeMap<String, usize>, BTreeSet<String>) = Default::default();
    for (path, beside) in &found {
        let from = path.strip_prefix(card::CARD).unwrap_or(path).to_string_lossy().replace('\\', "/");
        let data = match card::read(path) { Ok(d) => d, Err(e) => { left.push(format!("{from}: it can't be read ({e})")); continue } };
        if data.starts_with(MARK) { left.push(format!("{from}: an earlier Cheat Manager made it, it is not a list")); continue }
        if cheats(&data).is_empty() { left.push(format!("{from}: it is not a cheat list this plugin can read")); continue }
        let stem = card::stem(path).to_lowercase();
        let Some((platform, game)) = platforms.iter().filter(|p| beside.is_none_or(|b| b == *p)).find_map(|p| Some((p, games.get(&(p, stem.clone()))?))) else { left.push(format!("{from}: no game on the card has this name")); continue };
        let none = Default::default(); let (folder_cores, beside_cores) = cores.get(&platform.to_lowercase()).unwrap_or(&none);
        if beside.is_some() && folder_cores.is_empty() && !beside_cores.is_empty() { left.push(format!("{from}: {} reads it there, and can't use the Cheats folder", beside_cores.join(" and "))); continue }
        let console = console_of(platform, consoles);
        let plain = format!("{game}{}.cht", code(&console, game).map_or(String::new(), |c| format!(" [{c}]")));
        if console.len() + 1 + longer(&plain).len() >= 236 { left.push(format!("{from}: its name is too long for the Cheat Manager")); continue }
        let data = if card::is_file(&common().join(format!("{console}.system"))) { data } else { with_switches(&data).unwrap_or(data) };
        match move_one(path, &common().join(&console), &plain, &data) {
            Err(e) => left.push(format!("{from}: {e}")),
            Ok(same) => {
                moved.push(format!("{from}{ARROW}Assets/cheats/common/{console}/{plain}{}", if same { " (the same list was already there)" } else { "" }));
                if beside.is_some() { lost.extend(beside_cores.iter().map(|c| format!("{c} only looks next to the game, so it no longer finds the {} lists that moved", name(&console)))) }
                if !consoles.iter().any(|c| card::name(&c.folder) == console) { *waiting.entry(console).or_default() += 1 }
            }
        }
    }
    crate::say(&format!("\nYour own cheat files: {} found, {} moved to the Cheats folder, {} left where they are.", found.len(), moved.len(), left.len()));
    let mut t = format!("Update Cheat Files {}\r\nCheat files you put on the card yourself. They are moved to Assets/cheats/common, so that the Cheat Manager and the game core use the same file.\r\n\r\n", env!("CARGO_PKG_VERSION"));
    for l in lost.iter().cloned().chain(waiting.iter().map(|(c, n)| format!("{}: {n} can't be used yet, {NO_CORE}", name(c)))) { crate::say(&format!("  {l}")); t.push_str(&format!("{l}\r\n")) }
    // The moves of earlier runs stay in the report: it is where people look up where a file was.
    let mut all: Vec<String> = card::read_to_string(common().join(REPORT)).unwrap_or_default().lines().map(str::trim).filter(|l| l.contains(ARROW)).map(String::from).collect();
    let any = !moved.is_empty(); all.retain(|l| !moved.contains(l)); all.extend(moved);
    if !all.is_empty() { t.push_str("\r\nTo put one back: move it to its old place, the first name on its line. This plugin moves it again when you run it again.\r\n") }
    for (title, l) in [("Left where they are", &left), ("Moved", &all)] { if !l.is_empty() { t.push_str(&format!("\r\n{title}: {}\r\n{}", l.len(), l.iter().map(|x| format!("  {x}\r\n")).collect::<String>())) } }
    match card::write(&common().join(REPORT), t.as_bytes()) { Ok(()) => crate::say(&format!("  Every file: Assets/cheats/common/{REPORT}")), Err(e) => crate::say(&format!("  The report could not be written ({e}).")) }
    any
}
