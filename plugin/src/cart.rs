// SPDX-License-Identifier: MIT
// Games that are one file. `read = name` tells them apart by the file's name, `read = rom` by the code in the ROM.
use crate::card;
use crate::consoles::{Game, Part};
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

/// `read = name sfc smc`: every file with one of these extensions.
pub fn by_name(_: &Path, folder: &Path, exts: &[String]) -> (Vec<Game>, Vec<String>) {
    let exts: Vec<&str> = exts.iter().map(String::as_str).collect();
    let games = card::files(folder, &exts).iter().map(|f| { let n = card::stem(f); Game { started_as: n.clone(), parts: vec![Part { name: n, code: String::new() }] } }).collect();
    (games, Vec::new())
}

fn byte_at(rom: &mut File, at: u64, n: usize) -> Option<Vec<u8>> {
    let mut b = vec![0; n];
    rom.seek(SeekFrom::Start(at)).ok()?;
    rom.read_exact(&mut b).ok()?;
    Some(b)
}

/// `read = rom 0x0C 0x1E nds`: four letters or digits at the first place, the revision's number at the second, then the extensions.
pub fn by_code(_: &Path, folder: &Path, how: &[String]) -> (Vec<Game>, Vec<String>) {
    let place = |i: usize| how.get(i).and_then(|h| u64::from_str_radix(h.strip_prefix("0x")?, 16).ok());
    let (Some(at), Some(revision)) = (place(0), place(1)) else { return (Vec::new(), vec!["its console file does not say where the code is".into()]) };
    let exts: Vec<&str> = how[2..].iter().map(String::as_str).collect();
    let (mut games, mut skipped) = (Vec::new(), Vec::new());
    let files = card::files(folder, &exts);
    let all = files.len();
    for (n, file) in files.into_iter().enumerate() {
        crate::busy(|| format!("reading the games' codes: {n} of {all}"));
        let code = crate::codes::of(&file, || File::open(&file).ok().and_then(|mut f| Some((byte_at(&mut f, at, 4)?, byte_at(&mut f, revision, 1)?[0])))
            .map(|(c, r)| {
                let fits = r < 10 && c.iter().all(|b| b.is_ascii_uppercase() || b.is_ascii_digit());
                let c = String::from_utf8_lossy(&c).into_owned();
                (if !fits { crate::codes::NONE.into() } else if r > 0 { format!("{c}.{r}") } else { c }, file.clone())
            }).ok_or(()));
        match code {
            Ok(code) if code != crate::codes::NONE => games.push(Game { started_as: card::stem(&file), parts: vec![Part { name: card::stem(&file), code }] }),
            _ => skipped.push(format!("{}: no game code found in it; it stays without a list", card::name(&file))),
        }
    }
    (games, skipped)
}
