// SPDX-License-Identifier: MIT
// Cheats that nobody can switch on stay out: a value is left open (300C1234 00??), the core doesn't have such a code, or it is too long for the core.
use std::collections::BTreeMap;

/// The Cheat Manager holds this much of a list (fw/cheats.c MAX_CHEATS, ROOM): the bytes are for the codes, 8 each, and the names.
pub const CHEATS_HELD: usize = 2400;
pub const ROOM_HELD: usize = 132096;

/// A name, and how many codes it has.
pub type Size = (String, usize);
/// named: how many names got their buttons.
pub struct Cut { pub text: Vec<u8>, pub left_out: usize, pub named: usize, pub kept: Vec<Size> }

/// How a console's codes look (`code` and `types` in its console file), read as the Cheat Manager reads them (fw/cheats.c code_at).
pub struct Form { a: usize, b: usize, text: bool, pub cht: bool, types: Vec<bool>, max: usize, end: Option<String>, buttons: Vec<(usize, Vec<String>)>, pub key: String }

impl Form {
    pub fn new(code: &str, types: Option<&str>, max: Option<&str>, end: Option<&str>, buttons: Option<&str>) -> Form {
        let digits = |n: Option<&str>| n.and_then(|n| n.trim().parse().ok()).unwrap_or(0);
        let mut at = code.split('+');
        let mut ok = vec![types.is_none(); 256];
        for t in types.unwrap_or_default().split([' ', ',']).filter(|t| !t.is_empty()) {
            let (from, to) = t.split_once('-').unwrap_or((t, t));
            if let (Ok(a), Ok(b)) = (usize::from_str_radix(from, 16), usize::from_str_radix(to, 16)) { for t in a..=b.min(255) { ok[t] = true } }
        }
        Form { a: digits(at.next()), b: digits(at.next()), text: code.to_ascii_uppercase().starts_with("TEXT"), cht: code.to_ascii_uppercase().starts_with("CHT"), types: ok, max: max.and_then(|m| m.parse().ok()).unwrap_or(if code.to_ascii_uppercase().starts_with("CHT") { usize::MAX } else { 64 }), end: end.map(plain),
            buttons: buttons.unwrap_or_default().split(';').filter_map(|b| { let mut w = b.split_whitespace(); Some((usize::from_str_radix(w.next()?, 16).ok()?, w.map(str::to_string).collect())) }).collect(),
            key: format!("{code} {} {} {}{}", types.unwrap_or_default(), max.unwrap_or_default(), end.unwrap_or_default(), buttons.map(|b| format!(" {b}")).unwrap_or_default()) }
    }

    /// How many codes stand here. None: the Cheat Manager can't switch this on, because a value is missing (????), the core
    /// doesn't have such a code, or it alone is more than the core holds.
    pub fn count(&self, codes: &str) -> Option<usize> {
        let n = self.good(codes)?;
        (n + self.end.as_ref().is_some_and(|e| n > 0 && !plain(codes).ends_with(e.as_str())) as usize <= self.max).then_some(n)
    }

    /// The buttons a cheat waits for, as "R+B, L+B": each combination once, in the order of the codes. A code for buttons (`buttons` in the console file) has a second
    /// number of two halves with a bit for each: 0 in the first half, the button counts; then 0 in the second, it must be pressed. Two such codes in a row are one combination.
    fn combos(&self, codes: &str) -> Vec<String> {
        let (mut s, mut found, mut held) = (codes.as_bytes(), Vec::new(), Vec::<&str>::new());
        if self.buttons.is_empty() { return found }
        let mut done = |held: &mut Vec<&str>| {
            const FIRST: [&str; 4] = ["Select", "Start", "L", "R"];
            held.sort_by_key(|b| FIRST.iter().position(|f| f == b).unwrap_or(FIRST.len()));
            let combo = held.join("+"); held.clear();
            if !combo.is_empty() && !found.contains(&combo) { found.push(combo) }
        };
        loop {
            while let [c, rest @ ..] = s { if c.is_ascii_alphanumeric() { break } s = rest }
            let Some((first, rest)) = number(s, self.a) else { break };
            s = rest; while let [b' ' | b'\t' | b':' | b'+' | b'-', rest @ ..] = s { s = rest }
            let Some((second, rest)) = number(s, self.b) else { break };
            s = rest;
            match self.buttons.iter().find(|b| b.0 == first) {
                Some((_, names)) => for (i, b) in names.iter().enumerate() { if second >> (16 + i) & 1 == 0 && second >> i & 1 == 0 && !held.contains(&b.as_str()) { held.push(b) } },
                None => done(&mut held),
            }
        }
        done(&mut held); found
    }

    /// The name with the buttons after it. None: there are none, or it says them already.
    fn named(&self, name: &str, codes: &str) -> Option<String> {
        const LONGEST: usize = 255;                      // of a name in the Cheat Manager
        let mut combos = self.combos(codes);
        let said: Vec<String> = name.split(|c: char| !c.is_ascii_alphanumeric()).map(str::to_ascii_lowercase).collect();
        let first = combos.first()?.to_ascii_lowercase();
        let whole = said.concat();                       // one letter alone could be the word "a"
        if if first.len() == 1 { name.to_ascii_lowercase().contains(&format!("({first})")) || whole.contains(&format!("press{first}")) } else { first.split('+').all(|b| said.iter().any(|s| s == b)) } { return None }
        let all = combos.len();
        while combos.len() > 1 && combos.join(", ").len() > 120 { combos.pop(); }
        let end = format!(" ({}{})", combos.join(", "), if combos.len() < all { ", ..." } else { "" });
        let mut to = name.len();
        if to + end.len() > LONGEST { to = LONGEST - end.len() - 2; while !name.is_char_boundary(to) { to -= 1 } }
        Some(format!("{}{}{end}", name[..to].trim_end(), if to < name.len() { ".." } else { "" }))
    }

    fn good(&self, codes: &str) -> Option<usize> {
        let (mut s, mut n) = (codes.as_bytes(), 0);
        loop {
            while let [c, rest @ ..] = s { if c.is_ascii_alphanumeric() || *c == b'?' { break } s = rest }
            if s.is_empty() { return Some(n) }
            s = self.one(s)?;
            n += 1;
        }
    }

    /// What follows one good code.
    fn one<'a>(&self, mut s: &'a [u8]) -> Option<&'a [u8]> {
        if self.cht {                                                   // the core's business, but for a value that is missing: 01??CAC6, 01XXCAC6
            let n = s.iter().take_while(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b':' | b'?')).count();
            let (one, rest) = s.split_at(n);
            let open = one.contains(&b'?') || one.iter().any(|c| matches!(c, b'X' | b'x')) && one.iter().all(|c| c.is_ascii_hexdigit() || matches!(c, b'X' | b'x' | b'-' | b':'));
            return (!open).then_some(rest);
        }
        if self.text {
            let mut n = 0;
            while let [c, rest @ ..] = s {
                if c.is_ascii_alphanumeric() { n += 1 } else if *c != b'-' { break }
                s = rest;
            }
            return (n <= 8 && s.first() != Some(&b'?')).then_some(s);
        }
        let (first, mut s) = number(s, self.a)?;
        if self.b > 0 {
            while let [b' ' | b'\t' | b':' | b'+' | b'-', rest @ ..] = s { s = rest }
            s = number(s, self.b)?.1;
        }
        let kind = if self.a > 1 { first >> ((self.a - 2) * 4) & 255 } else { 0 };
        (!s.first().is_some_and(|c| c.is_ascii_alphabetic() || c.is_ascii_digit() || *c == b'?') && self.types[kind]).then_some(s)
    }
}

fn plain(codes: &str) -> String { codes.chars().filter(char::is_ascii_alphanumeric).collect::<String>().to_ascii_uppercase() }

/// n hex digits and what follows; a dash after the first one that isn't 0 doesn't count.
fn number(mut s: &[u8], n: usize) -> Option<(usize, &[u8])> {
    let (mut x, mut got) = (0, 0);
    while got < n {
        let c = *s.first()?;
        match (c as char).to_digit(16) { Some(d) => { x = x << 4 | d as usize; got += 1 } None if c == b'-' && x != 0 => {} None => return None }
        s = &s[1..];
    }
    Some((x, s))
}

/// "cheat12_code = ..." as 12, "code", and where the number stands.
pub fn field(line: &[u8]) -> Option<(u32, String, usize, usize)> {
    let text = String::from_utf8_lossy(line.strip_prefix(b"\xef\xbb\xbf").unwrap_or(line)).into_owned();
    let lead = line.len() - line.trim_ascii_start().len();
    let rest = text.trim_start().strip_prefix("cheat")?;
    let (n, key) = rest.split_once('=')?.0.split_once('_')?;
    Some((n.parse().ok()?, key.trim().to_ascii_lowercase(), lead + 5, n.len()))
}

/// The list without the cheats that can't be switched on, the rest counted anew, and with the buttons in the names; otherwise as it is.
pub fn cut(list: &[u8], form: &Form) -> Cut {
    let lines: Vec<&[u8]> = list.split_inclusive(|b| *b == b'\n').collect();
    let mut cheats: BTreeMap<u32, (String, usize, bool, String)> = BTreeMap::new();
    let mut order = Vec::new();
    for line in &lines {
        let Some((n, key, ..)) = field(line) else { continue };
        let value = String::from_utf8_lossy(line).split_once('=').map_or(String::new(), |v| v.1.trim().trim_matches('"').to_string());
        let c = cheats.entry(n).or_insert_with(|| { order.push(n); Default::default() });
        match key.as_str() { "desc" => c.0 = value, "code" => { match form.count(&value) { Some(n) => c.1 += n, None => c.2 = true } c.3 += &value; c.3.push(' ') } _ => {} }
    }
    for c in cheats.values_mut() { c.3 = form.named(&c.0, &c.3).unwrap_or_default() }
    let left_out = cheats.values().filter(|c| c.2).count();
    let stays = |n: &u32| !cheats[n].2;
    let kept = order.iter().filter(|n| stays(n) && cheats[n].1 > 0).map(|n| (if cheats[n].3.is_empty() { cheats[n].0.clone() } else { cheats[n].3.clone() }, cheats[n].1)).collect();
    let named = cheats.values().filter(|c| !c.2 && !c.3.is_empty()).count();
    if left_out + named == 0 { return Cut { text: list.to_vec(), left_out, named, kept } }
    let new: BTreeMap<u32, usize> = order.iter().filter(|n| stays(n)).enumerate().map(|(i, n)| (*n, i)).collect();
    let mut text: Vec<u8> = Vec::new();
    for line in lines {
        let blank = line.trim_ascii().is_empty();
        if let Some((n, key, at, len)) = field(line) {
            let Some(i) = new.get(&n) else { continue };
            text.extend(&line[..at]); text.extend(i.to_string().as_bytes());
            let rest = &line[at + len..];
            if key == "desc" && !cheats[&n].3.is_empty() { text.extend(format!("_desc = \"{}\"", cheats[&n].3).as_bytes()); text.extend(if line.ends_with(b"\r\n") { &b"\r\n"[..] } else { b"\n" }) } else { text.extend(rest) }
        } else if line.trim_ascii_start().starts_with(b"cheats") && line.contains(&b'=') {
            text.extend(format!("cheats = {}", new.len()).as_bytes()); text.extend(if line.ends_with(b"\r\n") { &b"\r\n"[..] } else { b"\n" });
        } else if !(blank && (text.ends_with(b"\n\n") || text.ends_with(b"\n\r\n"))) { text.extend(line) }
    }
    Cut { text, left_out, named, kept }
}

/// None if the Cheat Manager holds it all. Else what it doesn't show, by name where that is short.
pub fn too_long(kept: &[Size], form: &Form) -> Option<String> {
    let mut left = ROOM_HELD;
    let end = kept.iter().take(CHEATS_HELD).enumerate().take_while(|(i, (name, codes))| {        // as fw/cheats.c new_cheat, set_name and add_codes
        if left < 42 { return false }
        let most = if left < (CHEATS_HELD - i) * 42 + 222 { 33 } else { 255 };
        let needs = name.len().min(most) + 1 + 8 * if form.cht { 1 } else { *codes };
        let fits = needs <= left; left = left.saturating_sub(needs); fits
    }).count();
    let lost = &kept[end..];
    let first = lost.first()?;
    let names = lost.iter().map(|c| c.0.as_str()).collect::<Vec<_>>().join(", ");
    Some(format!("{} cheats, the Cheat Manager shows the first {end}. Not shown: {}", kept.len(),
        if lost.len() <= 8 && names.len() <= 300 { names } else { format!("the last {}, from \"{}\" on", lost.len(), first.0) }))
}
