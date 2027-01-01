// SPDX-License-Identifier: MIT
// Files on the SD card.
// Nothing in the plugin may ask for a file's size or date (metadata, is_file, is_dir, exists, fs::read, create_dir_all): pupdate's runtime (Extism 1.13,
// wasi-common 37) then ends the whole program when the file is dated before 1970, as some copying programs leave them. The functions here don't ask.
// Found, with the way to read a file, by Franknozly.
use std::fs;
use std::io::{self, Read, Seek, Write};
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

pub fn is_dir(path: &Path) -> bool { fs::read_dir(path).is_ok() }
pub fn is_file(path: &Path) -> bool { size(path).is_some() && !is_dir(path) }
pub fn size(path: &Path) -> Option<u64> { fs::File::open(path).ok()?.seek(io::SeekFrom::End(0)).ok() }
/// fs::read asks for the size first; through take it does not.
pub fn read(path: impl AsRef<Path>) -> io::Result<Vec<u8>> { let mut all = Vec::new(); fs::File::open(path)?.take(u64::MAX).read_to_end(&mut all)?; Ok(all) }
pub fn text(path: impl AsRef<Path>) -> Option<String> { String::from_utf8(read(path).ok()?).ok() }
pub fn make_dir(path: &Path) -> io::Result<()> {
    if is_dir(path) { return Ok(()) }
    if let Some(above) = path.parent() { make_dir(above)? }
    fs::create_dir(path)
}

/// Files below folder with one of these extensions, sorted, without macOS "._" files.
pub fn files(folder: &Path, exts: &[&str]) -> Vec<PathBuf> { below(folder, Some(exts)) }
pub fn all(folder: &Path) -> Vec<PathBuf> { below(folder, None) }
fn below(folder: &Path, exts: Option<&[&str]>) -> Vec<PathBuf> {
    fn visit(dir: &Path, exts: Option<&[&str]>, found: &mut Vec<PathBuf>) {
        let Ok(entries) = fs::read_dir(dir) else { return };
        for (path, folder) in entries.flatten().map(|e| (e.path(), e.file_type().is_ok_and(|t| t.is_dir()))) {
            if name(&path).starts_with('.') { continue }
            if folder { visit(&path, exts, found) }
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
    if is_file(&path) { return Some(path) }
    let want = name(&path).to_lowercase();
    fs::read_dir(path.parent()?).ok()?.flatten().map(|e| e.path()).find(|p| name(p).to_lowercase() == want && is_file(p))
}

/// Not written when it is there already. Written under another name, read back and only then renamed: a run that is cut off leaves no half list.
pub fn write(path: &Path, data: &[u8]) -> io::Result<()> {
    if size(path) == Some(data.len() as u64) && read(path).is_ok_and(|d| d == data) { return Ok(()) }
    let mut part = path.as_os_str().to_owned();
    part.push(".part");
    let part = PathBuf::from(part);
    let done = (|| {
        let mut f = fs::File::create(&part)?;
        f.write_all(data)?;
        f.sync_all()?;
        drop(f);
        if read(&part)? != data { return Err(io::Error::other("it reads back differently")) }
        fs::rename(&part, path)
    })();
    if done.is_err() { let _ = fs::remove_file(&part); }
    done
}
