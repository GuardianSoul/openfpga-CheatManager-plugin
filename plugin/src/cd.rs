// SPDX-License-Identifier: MIT
// Games on CD: .cue files and .m3u playlists. The code comes from the disc itself (PlayStation's SYSTEM.CNF), a few small
// reads for each disc.
use crate::{card, codes};
use crate::consoles::{Game, Part};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

const SECTOR: u64 = 2352;
/// A folder or SYSTEM.CNF larger than this is damage.
const MOST: u32 = 64 * 1024;

fn sector(disc: &mut File, n: u32) -> Option<Vec<u8>> {
    let mut raw = [0u8; SECTOR as usize];
    disc.seek(SeekFrom::Start(n as u64 * SECTOR)).ok()?;
    disc.read_exact(&mut raw).ok()?;
    if raw[0] != 0 || raw[1..11] != [0xff; 10] || raw[11] != 0 { return None }
    let at = match raw[15] { 1 => 16, 2 => 24, _ => return None };
    Some(raw[at..at + 2048].to_vec())
}

fn data(disc: &mut File, start: u32, size: u32) -> Option<Vec<u8>> {
    if size > MOST { return None }
    let mut all = Vec::new();
    for n in 0..size.div_ceil(2048) { all.extend(sector(disc, start.checked_add(n)?)?) }
    all.truncate(size as usize);
    Some(all)
}

fn word(b: &[u8], at: usize) -> Option<u32> { Some(u32::from_le_bytes(b.get(at..at + 4)?.try_into().ok()?)) }

/// "SLUS_006.03" in SYSTEM.CNF's BOOT line, as "SLUS-00603". The core compares the name the disc starts, so only that counts.
fn code_in(cnf: &str) -> Option<String> {
    let line = cnf.lines().find(|l| {
        let l = l.trim_start();
        l.get(..4).is_some_and(|k| k.eq_ignore_ascii_case("BOOT")) && l[4..].trim_start().starts_with('=')
    })?;
    let file = line.rsplit(['\\', '/', ':']).next()?.split(';').next()?.trim().to_uppercase();
    let b = file.as_bytes();
    let fits = b.len() == 11 && b[4] == b'_' && b[8] == b'.'
        && b[..4].iter().all(u8::is_ascii_uppercase)
        && b[5..8].iter().chain(&b[9..]).all(u8::is_ascii_digit);
    fits.then(|| format!("{}-{}{}", &file[..4], &file[5..8], &file[9..]))
}

/// Some early Japanese discs have no SYSTEM.CNF; the console then starts PSX.EXE, and nothing on them says which game it is.
const NAMELESS: &str = "this disc has no game code, like some early Japanese games; it can't have cheats";
const PLAIN: &str = "PSX.EXE";
const UNREAD: &str = "no game code found on its disc; it stays without a list";

/// The code; codes::NONE or PLAIN for a disc that was read well and has none.
fn code(image: &Path) -> Result<String, &'static str> {
    let (code, plain) = look(image).ok_or(UNREAD)?;
    Ok(code.unwrap_or(if plain { PLAIN } else { codes::NONE }.into()))
}

/// The code, and whether the disc starts PSX.EXE instead.
fn look(image: &Path) -> Option<(Option<String>, bool)> {
    let mut disc = File::open(image).ok()?;
    let volume = sector(&mut disc, 16)?;
    if &volume[1..6] != b"CD001" { return None }
    let root = data(&mut disc, word(&volume, 158)?, word(&volume, 166)?)?;
    let (mut at, mut plain) = (0, false);
    while at < root.len() {
        let len = root[at] as usize;
        if len == 0 { at = (at / 2048 + 1) * 2048; continue }           // entries don't cross sectors
        let entry = root.get(at..at + len)?;
        let name = entry.get(33..33 + *entry.get(32)? as usize)?;
        if name.eq_ignore_ascii_case(b"SYSTEM.CNF;1") {
            return Some((code_in(&String::from_utf8_lossy(&data(&mut disc, word(entry, 2)?, word(entry, 10)?)?)), false));
        }
        plain |= name.eq_ignore_ascii_case(b"PSX.EXE;1");
        at += len;
    }
    Some((None, plain))
}

/// The image the first FILE line of a cue names, else the .bin with the cue's name.
fn image(cue: &Path) -> Option<PathBuf> {
    let text = String::from_utf8_lossy(&fs::read(cue).ok()?).into_owned();
    let line = text.lines().map(|l| l.trim_start_matches('\u{feff}').trim())
        .find(|l| l.get(..5).is_some_and(|k| k.eq_ignore_ascii_case("FILE ")))?;
    let rest = line[5..].trim();
    let file = match rest.strip_prefix('"') { Some(r) => r.split('"').next()?, None => rest.rsplit_once(' ')?.0 };
    let folder = cue.parent()?;
    card::find(folder, file).or_else(|| card::find(folder, &format!("{}.bin", card::stem(cue))))
}

/// The number in "(Disc 2)" and the path without it: the same for all discs of a game.
fn disc(path: &str) -> Option<(u32, String)> {
    let low = path.to_ascii_lowercase();
    let at = low.rfind(" (disc ")?;
    let end = at + low[at..].find(')')?;
    let number = path[at + 7..end].trim();
    Some((number.parse().ok()?, path.replace(&path[at..=end], "")))
}

fn playlist(list: &Path, root: &Path) -> Vec<PathBuf> {
    let text = fs::read(list).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default();
    text.lines().map(|l| l.trim_start_matches('\u{feff}').trim()).filter(|l| !l.is_empty() && !l.starts_with('#'))
        .filter_map(|l| match l.strip_prefix('/') { Some(l) => card::find(root, l), None => card::find(list.parent()?, l) }).collect()
}

pub fn games(root: &Path, common: &Path, _: &[String]) -> (Vec<Game>, Vec<String>) {
    let mut skipped = Vec::new();
    let mut sets: Vec<(PathBuf, Vec<PathBuf>)> = Vec::new();            // the file that is started, its discs
    let mut listed = BTreeSet::new();
    for list in card::files(common, &["m3u"]) {
        let discs = playlist(&list, root);
        if discs.is_empty() { skipped.push(format!("{}: the discs this playlist names are not on the card", card::name(&list))); continue }
        listed.extend(discs.iter().cloned());
        sets.push((list, discs));
    }
    let mut groups: BTreeMap<String, Vec<(u32, PathBuf)>> = BTreeMap::new();
    for cue in card::files(common, &["cue"]).into_iter().filter(|c| !listed.contains(c)) {
        let path = cue.to_string_lossy().into_owned();
        let (n, key) = disc(&path).unwrap_or((0, path));
        groups.entry(key).or_default().push((n, cue));
    }
    for mut discs in groups.into_values() {
        discs.sort();
        sets.push((discs[0].1.clone(), discs.into_iter().map(|d| d.1).collect()));
    }
    let mut games = Vec::new();
    let all = sets.len();
    for (n, (start, discs)) in sets.into_iter().enumerate() {
        crate::busy(|| format!("reading the games' codes: {n} of {all}"));
        let mut parts = Vec::new();
        for file in discs {
            let code: Result<_, &str> = codes::of(&file, || { let i = if card::has_ext(&file, "cue") { image(&file).ok_or(UNREAD)? } else { file.clone() }; Ok((code(&i)?, i)) });
            match code.and_then(|c| match c.as_str() { PLAIN => Err(NAMELESS), codes::NONE => Err(UNREAD), _ => Ok(c) }) {
                Ok(code) => parts.push(Part { name: card::stem(&file), code }),
                Err(why) => skipped.push(format!("{}: {why}", card::name(&file))),
            }
        }
        if !parts.is_empty() { games.push(Game { started_as: card::stem(&start), parts }) }
    }
    games.sort_by(|a, b| a.started_as.cmp(&b.started_as));
    (games, skipped)
}
