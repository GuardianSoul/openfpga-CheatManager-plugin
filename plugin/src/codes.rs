// SPDX-License-Identifier: MIT
// The games' codes from the run before, in the plugin's own folder on the computer: reading them from a slow or busy card is most of a run
// that finds nothing new. A file with another size or date is read again. Without that folder, or with a damaged file, every game is read.
use crate::card;
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

const FILE: &str = "host/codes.txt";
/// The first line; another number when what stands in the file changes.
const FORM: &str = "codes 1";

/// In place of a code: the game was read and has none. A game that could not be read is not remembered.
pub const NONE: &str = "-";

/// The file that is started: its state, the file with the code, that one's state, the code.
type Known = BTreeMap<String, [String; 4]>;
thread_local! { static KNOWN: RefCell<(Option<Known>, Known)> = const { RefCell::new((None, Known::new())) } }

fn state(file: &Path) -> Option<String> {
    let m = fs::metadata(file).ok()?;
    Some(format!("{} {}", m.len(), m.modified().ok()?.duration_since(UNIX_EPOCH).ok()?.as_nanos()))
}

fn load() -> Known {
    let text = fs::read_to_string(FILE).unwrap_or_default();
    let Some(rest) = text.strip_prefix(FORM) else { return Known::new() };
    rest.lines().filter_map(|l| { let mut f = l.split('\t').map(str::to_string); let k = (f.next()?, [f.next()?, f.next()?, f.next()?, f.next()?]); (f.next().as_deref() == Some(".")).then_some(k) }).collect()
}

/// The code of a game. read: gives it with the file it stands in, from the card.
pub fn of<E>(file: &Path, read: impl FnOnce() -> Result<(String, PathBuf), E>) -> Result<String, E> {
    let name = file.to_string_lossy().into_owned();
    let known = KNOWN.with_borrow_mut(|k| k.0.get_or_insert_with(load).get(&name).cloned())
        .filter(|[at, image, there, _]| state(file).as_ref() == Some(at) && state(Path::new(image)).as_ref() == Some(there));
    let entry = match known {
        Some(k) => k,
        None => {
            let (code, image) = read()?;
            let (Some(at), Some(there)) = (state(file), state(&image)) else { return Ok(code) };
            [at, image.to_string_lossy().into_owned(), there, code]
        }
    };
    let code = entry[3].clone();
    if !name.contains(['\t', '\n', '\r']) && !entry[1].contains(['\t', '\n', '\r']) { KNOWN.with_borrow_mut(|k| k.1.insert(name, entry)); }
    Ok(code)
}

/// For the next run: this run's games only.
pub fn save() {
    let text = KNOWN.with_borrow(|k| k.1.iter().map(|(n, k)| format!("{n}\t{}\t.\n", k.join("\t"))).collect::<String>());
    if !text.is_empty() { let _ = card::write(Path::new(FILE), format!("{FORM}\n{text}").as_bytes()); }
}
