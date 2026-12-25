// SPDX-License-Identifier: MIT
// Files on the SD card.
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

pub const CARD: &str = "pocket";

pub fn name(path: &Path) -> String { path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default() }

/// The name without folder and extension, as the core takes it.
pub fn stem(path: &Path) -> String {
    let n = name(path);
    match n.rfind('.') { Some(i) if i > 0 => n[..i].into(), _ => n }
}

pub fn has_ext(path: &Path, ext: &str) -> bool {
    path.extension().is_some_and(|e| e.to_string_lossy().eq_ignore_ascii_case(ext))
}

/// Files below folder with one of these extensions, sorted, without macOS "._" files.
pub fn files(folder: &Path, exts: &[&str]) -> Vec<PathBuf> { below(folder, Some(exts)) }
pub fn all(folder: &Path) -> Vec<PathBuf> { below(folder, None) }
fn below(folder: &Path, exts: Option<&[&str]>) -> Vec<PathBuf> {
    fn visit(dir: &Path, exts: Option<&[&str]>, found: &mut Vec<PathBuf>) {
        let Ok(entries) = fs::read_dir(dir) else { return };
        for path in entries.flatten().map(|e| e.path()) {
            if name(&path).starts_with('.') { continue }
            if path.is_dir() { visit(&path, exts, found) }
            else if exts.is_none_or(|x| x.iter().any(|e| has_ext(&path, e))) { found.push(path); crate::busy(|| format!("still looking, {} games and playlists so far", found.len())) }
        }
    }
    let mut found = Vec::new();
    visit(folder, exts, &mut found);
    found.sort();
    found
}

/// A file's name as the card spells it: cue sheets often differ in upper and lower case.
pub fn find(folder: &Path, wanted: &str) -> Option<PathBuf> {
    let path = folder.join(wanted.replace('\\', "/"));
    if path.is_file() { return Some(path) }
    let want = name(&path).to_lowercase();
    fs::read_dir(path.parent()?).ok()?.flatten().map(|e| e.path()).find(|p| p.is_file() && name(p).to_lowercase() == want)
}

/// Not written when it is there already. Written under another name, read back and only then renamed: a run that is cut off leaves no half list.
pub fn write(path: &Path, data: &[u8]) -> io::Result<()> {
    if fs::metadata(path).is_ok_and(|m| m.len() == data.len() as u64) && fs::read(path).is_ok_and(|d| d == data) { return Ok(()) }
    let mut part = path.as_os_str().to_owned();
    part.push(".part");
    let part = PathBuf::from(part);
    let done = (|| {
        let mut f = fs::File::create(&part)?;
        f.write_all(data)?;
        f.sync_all()?;
        drop(f);
        if fs::read(&part)? != data { return Err(io::Error::other("it reads back differently")) }
        fs::rename(&part, path)
    })();
    if done.is_err() { let _ = fs::remove_file(&part); }
    done
}
