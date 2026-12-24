// SPDX-License-Identifier: MIT
// What differs per console stands in its console file on the card (docs/console-files.md), not here.
use crate::card;
use crate::convert::{Rules, KINDS};
use crate::fill::Form;
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

/// One disc or cartridge of a game.
pub struct Part {
    /// Its file name without extension, compared with the lists' names.
    pub name: String,
    /// Its code, written as in a list's file name (SLUS-00603). Empty where games go by their file name.
    pub code: String,
}

/// A game as the Pocket's list shows it: all discs of a game are one.
pub struct Game {
    /// The name of the file the core is started with, without folder and extension.
    pub started_as: String,
    pub parts: Vec<Part>,
}

/// The games in a folder, and a line for each one that can't be used.
type Reader = fn(card: &Path, folder: &Path, how: &[String]) -> (Vec<Game>, Vec<String>);
/// The first word of `read =` in a console file: how games are recognised. The words after it are for the reader.
const READERS: &[(&str, Reader)] = &[("cd", crate::cd::games), ("name", crate::cart::by_name), ("rom", crate::cart::by_code)];

/// The copies of the collections, in this plugin's own repository: <owner>/<repo>/<path> of `lists =` below this (scripts/copy_lists.py).
const BACKUP: &str = "GuardianSoul/openfpga-CheatManager-plugin/main/backup";

/// A folder on GitHub.
pub struct Place { pub repo: String, pub branch: String, pub path: String }
impl Place {
    fn new(text: &str) -> Option<Place> {
        let mut at = text.splitn(4, '/').map(str::to_string);
        let (Some(owner), Some(repo), Some(branch), Some(path)) = (at.next(), at.next(), at.next(), at.next()) else { return None };
        Some(Place { repo: format!("{owner}/{repo}"), branch, path })
    }
    fn copy(&self) -> Option<Place> { Place::new(&format!("{BACKUP}/{}/{}", self.repo, self.path)) }
}

pub struct Console {
    pub name: String,
    /// Its lists: Assets/cheats/common/<folder>, the platform's name in Assets; beside the console file <folder>.system, if its core has one.
    pub folder: PathBuf,
    /// What the Cheat Manager shows beside the console's name.
    pub tag: String,
    pub games: Vec<String>,
    read: Reader,
    how: Vec<String>,
    /// `id = filename`: a list has the name of the game's file, so all lists of a game must be one.
    pub by_name: bool,
    /// `read = rom`: the code has the revision too, so a list is for every file with that code.
    pub revised: bool,
    pub rules: Rules,
    /// `code`, `types`, `max` and `end`: which cheats can be switched on.
    pub form: Form,
    pub lists: Place,
    /// A copy of that folder, for when it can't be used: `backup`, else the one in this plugin's repository. Its index is a file beside it, <folder>.json.
    pub backup: Option<Place>,
    pub licence: String,
    /// The last ( ) of a list's name is the cheat device.
    pub device: bool,
}

impl Console {
    /// The games in all its folders; a game that is in two counts once.
    pub fn games(&self) -> (Vec<Game>, Vec<String>) {
        let (mut games, mut skipped, mut seen) = (Vec::new(), Vec::new(), BTreeSet::new());
        for folder in &self.games {
            let (g, s) = (self.read)(Path::new(card::CARD), &Path::new(card::CARD).join(folder), &self.how);
            games.extend(g.into_iter().filter(|g| seen.insert((g.started_as.clone(), g.parts.iter().map(|p| p.code.clone()).collect::<Vec<_>>()))));
            skipped.extend(s);
        }
        games.sort_by(|a, b| a.started_as.cmp(&b.started_as));
        (games, skipped)
    }
    pub fn collection(&self) -> &str { self.lists.repo.rsplit('/').next().unwrap_or_default() }
}

/// None: a console without lists to download. Err: what is wrong.
fn console(text: &str, folder: PathBuf) -> Result<Option<Console>, String> {
    let value = |key: &str| text.lines().map(|l| l.trim_start_matches('\u{feff}').trim()).filter(|l| !l.starts_with(['#', ';']))
        .filter_map(|l| l.split_once('=')).find(|(k, _)| k.trim().eq_ignore_ascii_case(key)).map(|(_, v)| v.trim().to_string()).filter(|v| !v.is_empty());
    let Some(lists) = value("lists") else { return Ok(None) };
    let need = |key: &str| value(key).ok_or(format!("it has no \"{key} =\""));
    let lists = Place::new(&lists).ok_or("its \"lists =\" is not a folder on GitHub")?;
    const NEWER: &str = "it needs a newer version of this plugin";
    let mut how = need("read")?.split_whitespace().map(str::to_string).collect::<Vec<_>>();
    let read = how.remove(0);
    let kind = match value("convert") { Some(c) => Some(KINDS.iter().find(|k| k.0 == c).ok_or(NEWER)?.1), None => None };
    let base = match value("base") { Some(b) => Some(b.strip_prefix("0x").and_then(|b| u32::from_str_radix(b, 16).ok()).ok_or("its \"base =\" is not a number like 0x7E0000")?), None => None };
    Ok(Some(Console {
        name: need("name")?, folder, tag: value("tag").unwrap_or_default(), games: need("games")?.split(',').map(|g| g.trim().to_string()).filter(|g| !g.is_empty()).collect(),
        read: READERS.iter().find(|r| r.0 == read).ok_or(NEWER)?.1, how,
        by_name: need("id")?.eq_ignore_ascii_case("filename"), revised: value("read").is_some_and(|r| r.trim_start().starts_with("rom ")), rules: Rules { kind, cht: value("code").unwrap_or_default().to_ascii_lowercase().starts_with("cht"), base, big: value("order").is_some_and(|o| o.eq_ignore_ascii_case("big")) },
        form: Form::new(&need("code")?, value("types").as_deref(), value("max").as_deref(), value("end").as_deref(), value("buttons").as_deref()),
        backup: match value("backup") { Some(b) => Place::new(&b), None => lists.copy() }, lists, licence: need("licence")?, device: value("device").is_some_and(|d| d.eq_ignore_ascii_case("yes")),
    }))
}

/// The consoles whose cheats a core on the card reads and this plugin can find lists for, and a line for each thing that is wrong.
pub fn consoles() -> (Vec<Console>, Vec<String>) {
    let (mut found, mut wrong) = (Vec::new(), Vec::new());
    for file in card::files(&Path::new(card::CARD).join("Assets/cheats/common"), &["system"]) {
        let read = fs::read(&file).map_err(|e| e.to_string()).and_then(|b| console(&String::from_utf8_lossy(&b), file.with_extension("")));
        match read { Ok(Some(c)) => found.push(c), Ok(None) => {}, Err(e) => wrong.push(format!("{}: {e}. Update its core and this plugin.", card::name(&file))) }
    }
    for (name, text) in crate::folder::readers(&found, &mut wrong) {
        match console(&text, Path::new(card::CARD).join("Assets/cheats/common").join(&name)) { Ok(Some(c)) => found.push(c), Ok(None) => {}, Err(e) => wrong.push(format!("{name}: {e}")) }
    }
    (found, wrong)
}
