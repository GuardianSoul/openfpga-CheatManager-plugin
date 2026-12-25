// SPDX-License-Identifier: MIT
// Codes as the Cheat Manager and a core can take them: "code = 8+8" in the console file, explained in docs/platforms.md.
//   first number   bits 0-27 the address as the console's processor sees it; bits 28-31 what to do:
//                  0, 1, 2  the value is 8, 16 or 32 bits
//                  3        8 bits, only those that are 1 in bits 8-15 of the second number
//                  8        8 bits, only where the byte there is bits 8-15 of the second number
//   second number  the value; a ? is a digit the user must fill in
// A code that can't be put this way for sure takes its whole cheat with it: half a cheat can do harm.
use std::collections::BTreeMap;

/// `convert =` in a console file: how its devices write codes.
#[derive(Clone, Copy, PartialEq)]
pub enum Kind { Pairs, Nes, Snes, Gb, Sega8, Genesis, Zx, Gba }
pub const KINDS: &[(&str, Kind)] = &[("pairs", Kind::Pairs), ("nes", Kind::Nes), ("snes", Kind::Snes), ("gb", Kind::Gb), ("sega8", Kind::Sega8), ("genesis", Kind::Genesis), ("zx", Kind::Zx), ("gba", Kind::Gba)];

pub struct Rules {
    /// None: codes stay as they are.
    pub kind: Option<Kind>,
    /// Codes stay as devices write them, in the one way every core with `code = cht` reads; those it would skip are left out.
    pub cht: bool,
    /// Where address lines count from. None: not known, those cheats are left out.
    pub base: Option<u32>,
    /// The processor has a number's highest byte first.
    pub big: bool,
}

impl Rules {
    /// Changes when lists have to be made again.
    pub fn key(&self) -> String { format!("{:?} {:?} {}{}", self.kind.map(|k| k as u8), self.base, self.big, if self.cht { " cht" } else { "" }) }
}

pub struct Cheat { pub name: String, pub code: String }

type Fields = BTreeMap<String, String>;
/// More writes than this for one address line is a mistake.
const REPEATS: u32 = 64;

/// libretro's "cheat12_desc = "..."" lines, by number.
fn fields(text: &str) -> BTreeMap<u32, Fields> {
    let mut all: BTreeMap<u32, Fields> = BTreeMap::new();
    for line in text.lines() {
        let Some((key, value)) = line.trim_start_matches('\u{feff}').split_once('=') else { continue };
        let Some((n, key)) = key.trim().strip_prefix("cheat").and_then(|k| k.split_once('_')) else { continue };
        let Ok(n) = n.parse() else { continue };
        let v = value.trim();
        let v = match v.strip_prefix('"') { Some(q) => q.rfind('"').map_or(q, |e| &q[..e]), None => v };
        all.entry(n).or_default().insert(key.to_ascii_lowercase(), v.trim().into());
    }
    all
}

fn hex(s: &str) -> Option<u32> { if s.is_empty() || !s.bytes().all(|b| b.is_ascii_hexdigit()) { None } else { u32::from_str_radix(s, 16).ok() } }

/// The digits of a value, with ? for those left open: ?, X, Y and Z are used for that.
fn value(s: &str) -> Option<String> {
    s.chars().map(|c| match c.to_ascii_uppercase() { h if h.is_ascii_hexdigit() => Some(h), '?' | 'X' | 'Y' | 'Z' | '_' => Some('?'), _ => None }).collect()
}

fn code(what: u32, address: u32, value: &str) -> Option<String> {
    (address < 1 << 28).then(|| format!("{:08X} {value:0>8}", what << 28 | address))
}

/// Address and value, as many bits as the value has digits.
fn pair(address: &str, v: &str) -> Option<String> {
    let v = value(v)?;
    code(match v.len() { 1 | 2 => 0, 4 => 1, 8 => 2, _ => return None }, hex(address)?, &v)
}

fn letters(s: &str, alphabet: &str) -> Option<Vec<u32>> { s.chars().map(|c| alphabet.find(c.to_ascii_uppercase()).map(|i| i as u32)).collect() }

fn compared(address: u32, value: u32, compare: Option<u32>) -> Option<String> {
    match compare { Some(c) => code(8, address, &format!("{:04X}", c << 8 | value)), None => code(0, address, &format!("{value:02X}")) }
}

/// Nintendo's 6 and 8 letters.
fn genie_nes(s: &str) -> Option<String> {
    let n = letters(s, "APZLGITYEOXUKSVN")?;
    if n.len() != 6 && n.len() != 8 { return None }
    let address = 0x8000 | (n[3] & 7) << 12 | (n[5] & 7) << 8 | (n[4] & 8) << 8 | (n[2] & 7) << 4 | (n[1] & 8) << 4 | n[4] & 7 | n[3] & 8;
    let value = (n[1] & 7) << 4 | (n[0] & 8) << 4 | n[0] & 7 | n[n.len() - 1] & 8;
    compared(address, value, (n.len() == 8).then(|| (n[7] & 7) << 4 | (n[6] & 8) << 4 | n[6] & 7 | n[5] & 8))
}

/// XXXX-XXXX.
fn genie_snes(s: &str) -> Option<String> {
    let n = letters(s, "DF4709156BC8A23E")?;
    if n.len() != 8 { return None }
    let g = n[2..].iter().fold(0, |a, d| a << 4 | d);
    let address = (g & 0x3C00) << 10 | (g & 0x3C) << 14 | (g & 0xF00000) >> 8 | (g & 3) << 10 | (g & 0xC000) >> 6 | (g & 0xF0000) >> 12 | (g & 0x3C0) >> 6;
    compared(address, n[0] << 4 | n[1], None)
}

/// XXX-XXX and XXX-XXX-XXX: Game Boy, Game Gear, Master System.
fn genie_8bit(s: &str) -> Option<String> {
    if s.len() != 6 && s.len() != 9 { return None }
    let n: Vec<u32> = s.get(2..)?.chars().map(|c| c.to_digit(16)).collect::<Option<_>>()?;
    let address = (n[3] ^ 15) << 12 | n[0] << 8 | n[1] << 4 | n[2];
    if s.len() == 6 { return code(0, address, &value(&s[..2])?) }
    let c = n[4] << 4 | n[6];
    code(8, address, &format!("{:02X}{}", (c >> 2 | c << 6) & 0xFF ^ 0xBA, value(&s[..2])?))
}

/// XXXX-XXXX with 31 letters and digits; 16 bits.
fn genie_genesis(s: &str) -> Option<String> {
    let n = letters(s, "ABCDEFGHJKLMNPRSTVWXYZ0123456789")?;
    if n.len() != 8 { return None }
    let address = (n[1] & 3) << 14 | n[2] << 9 | (n[3] & 15) << 20 | (n[3] >> 4) << 8 | (n[4] >> 1) << 16 | (n[6] & 7) << 5 | n[7];
    let value = n[0] << 3 | n[1] >> 2 | (n[4] & 1) << 12 | (n[5] & 1) << 15 | (n[5] >> 1) << 8 | (n[6] >> 3) << 13;
    (address & 1 == 0).then(|| code(1, address, &format!("{value:04X}")))?
}

/// One code of a device, without its hyphens. dashed: it had them.
fn device(kind: Kind, s: &str, dashed: bool) -> Option<String> {
    match kind {
        Kind::Nes => genie_nes(s),
        Kind::Snes if dashed => genie_snes(s),
        Kind::Snes if s.len() == 8 => pair(s.get(..6)?, &s[6..]),
        Kind::Gb if s.len() == 8 && !dashed => {                       // GameShark: 01 or the bank, value, address with its low byte first
            let bank = match hex(s.get(..2)?)? { 0 | 1 => 0, b @ (0x80..=0x9F) => b & 15, _ => return None };
            code(0, bank << 16 | hex(&s[6..])? << 8 | hex(s.get(4..6)?)?, &value(s.get(2..4)?)?)
        }
        Kind::Sega8 if s.len() == 8 => if s.starts_with("00") { pair(s.get(2..6)?, &s[6..]) } else { None },
        Kind::Gb | Kind::Sega8 => genie_8bit(s),
        Kind::Genesis if dashed => genie_genesis(s),
        Kind::Genesis if s.len() == 10 => pair(s.get(..6)?, &s[6..]),
        _ => None,
    }
}

/// "Z 8 32266 0 0": the last of a cheat is Z, those before it M; bank (8: none), address, value (256: ask), the old value.
fn zx(text: &str) -> Option<Vec<String>> {
    let words: Vec<&str> = text.split_whitespace().collect();
    if words.is_empty() || words.len() % 5 != 0 { return None }
    words.chunks(5).map(|w| {
        if !matches!(w[0], "M" | "Z") || w[1] != "8" { return None }
        let (address, value): (u32, u32) = (w[2].parse().ok()?, w[3].parse().ok()?);
        if address > 0xFFFF || value > 256 { return None }
        code(0, address, &if value == 256 { "??".into() } else { format!("{value:02X}") })
    }).collect()
}

fn converted(kind: Kind, text: &str) -> Option<Vec<String>> {
    let text = text.replace("\\n", " ");
    if kind == Kind::Zx { return zx(&text) }
    let words: Vec<&str> = text.split(|c: char| c == '+' || c == ';' || c == ',' || c.is_whitespace()).filter(|w| !w.is_empty()).collect();
    let (mut out, mut i) = (Vec::new(), 0);
    while i < words.len() {
        let w = words[i];
        i += 1;
        if let Some((a, v)) = w.split_once(':') { out.push(pair(a, v)?); continue }
        let bare: String = w.trim_start_matches('$').chars().filter(|c| *c != '-').collect();
        if !bare.is_ascii() { return None }
        if let Some(c) = device(kind, &bare, w.contains('-')) { out.push(c); continue }
        let v = words.get(i)?;                                          // "FF9516 0099"; other lengths are another device's
        if !(4..8).contains(&w.len()) || v.len() != 2 && (v.len() != 4 || kind != Kind::Genesis) { return None }
        out.push(pair(w, v)?);
        i += 1;
    }
    (!out.is_empty()).then_some(out)
}

/// For `code = cht`. Game Genie in groups of three, Game Gear's other device as 00AAAA-VV in groups of four, the PC Engine's address:value, and
/// for the Game Boy Advance the kinds of code that can run, in one piece. A ? is a digit the user must fill in.
fn as_written(r: &Rules, text: &str) -> Option<Vec<String>> {
    let text = text.replace("\\n", " ");
    let mut words: Vec<String> = text.split(|c: char| c == '+' || c == ';' || c == ',' || c.is_whitespace()).filter(|w| !w.is_empty()).map(str::to_string).collect();
    let Some(kind) = r.kind.filter(|k| matches!(k, Kind::Pairs | Kind::Gb | Kind::Sega8 | Kind::Gba)) else { return Some(words) };
    if kind == Kind::Pairs {
        return words.iter().map(|w| {
            let (a, v) = w.split_once(':')?;
            let (at, v) = (hex(a)?, value(v)?);
            (v.len() == 2 && r.base.is_none_or(|b| (b..b + 0x2000).contains(&at))).then(|| format!("{at:06X}:{v}"))
        }).collect()
    }
    // "058+BA8+E66" and "00C1 1C02" are one code
    let pieces: Vec<String> = words.iter().flat_map(|w| w.split('-')).filter(|w| !w.is_empty()).map(value).collect::<Option<_>>()?;
    let wide = |n: usize| pieces.iter().all(|p| p.len() == n);
    if kind == Kind::Gba { return gba(&pieces) }
    if wide(3) && pieces.len() % 3 == 0 && words.iter().any(|w| w.len() == 3) { words = pieces.chunks(3).map(|c| c.concat()).collect() }
    else if kind == Kind::Sega8 && wide(4) && pieces.len() % 2 == 0 && words.iter().any(|w| w.len() == 4) { words = pieces.chunks(2).map(|c| c.concat()).collect() }
    words.iter().map(|w| {
        let w = value(&w.replace('-', ""))?;
        match (w.len(), kind) {
            (6, _) => Some(format!("{}-{}", &w[..3], &w[3..])),
            (9, _) => Some(format!("{}-{}-{}", &w[..3], &w[3..6], &w[6..])),
            (8, Kind::Gb) => matches!(hex(&w[..2])?, 0 | 1 | 0x80..=0x9F).then_some(w),
            (8, Kind::Sega8) => (w.starts_with("00") && matches!(hex(&w[2..4])?, 0xC0..=0xDF)).then(|| format!("{}-{}", &w[..4], &w[4..])),
            _ => None,
        }
    }).collect()
}

/// CodeBreaker 3AAAAAAA 00VV and 8AAAAAAA VVVV, and 7, A, B, C: only if. Others are for the device itself, or encrypted.
fn gba(pieces: &[String]) -> Option<Vec<String>> {
    let (mut out, mut i) = (Vec::new(), 0);
    while i < pieces.len() {
        let mut w = pieces[i].clone();
        i += 1;
        if w.len() == 8 { w.push_str(pieces.get(i)?); i += 1 }
        if w.len() != 12 || !w.starts_with(['3', '7', '8', 'A', 'B', 'C']) || !matches!(hex(&w[1..2])?, 2..=4 | 8..=0xD) { return None }
        out.push(w);
    }
    Some(out)
}

/// An address line for `code = cht`: a byte in the console's memory.
fn line_as_written(kind: Kind, code: &str) -> Option<String> {
    let (a, v) = (hex(code.get(..8)?)?, code.get(15..)?);
    match kind { Kind::Pairs if a < 1 << 24 => Some(format!("{a:06X}:{v}")), Kind::Sega8 if (0xC000..0xE000).contains(&a) => Some(format!("00{:02X}-{:02X}{v}", a >> 8, a & 255)), _ => None }
}

/// RetroArch's own cheats: cheat0_address, _value and what goes with them.
fn address_lines(f: &Fields, r: &Rules) -> Option<Vec<String>> {
    let number = |key: &str, usual: u32| f.get(key).map_or(Some(usual), |v| v.parse::<u32>().ok());
    if number("cheat_type", 1)? != 1 { return None }                    // 1: set to the value; the rest count or compare
    let (at, value, bits) = (r.base?.checked_add(number("address", 0)?)?, number("value", 0)?, number("address_bit_position", 255)?);
    let (times, step, more) = (number("repeat_count", 1)?.max(1), number("repeat_add_to_address", 1)?, number("repeat_add_to_value", 0)?);
    if times > REPEATS { return None }
    let bytes = match number("memory_search_size", 3)? { 0..=3 => 1, 4 => 2, 5 => 4, _ => return None };
    let part = number("memory_search_size", 3)? < 3 && bits & 0xFF != 0xFF;
    if part && bits & 0xFF == 0 || bytes > 1 && times > 1 { return None }
    (0..times).map(|n| {
        let (at, v) = (at.checked_add(n.checked_mul(step)?)?, value.wrapping_add(n.wrapping_mul(more)));
        let first_low = f.get("big_endian").map_or(true, |b| b != "true");
        match bytes {
            1 if part => code(3, at, &format!("{:04X}", (bits & 0xFF) << 8 | v & 0xFF)),
            1 => code(0, at, &format!("{:02X}", v & 0xFF)),
            2 => code(1, at, &format!("{:04X}", if first_low == r.big { (v as u16).swap_bytes() } else { v as u16 })),
            _ => code(2, at, &format!("{:08X}", if first_low == r.big { v.swap_bytes() } else { v })),
        }
    }).collect()
}

/// Game Boy: every code of a cheat changes memory (8000 and up), none the program. written: as in the list, "01FF56D3" with the address's low byte first; else address and value.
pub fn in_memory(codes: &str, written: bool) -> bool {
    let words: Vec<&str> = codes.split(['+', ' ']).filter(|w| !w.is_empty()).collect();
    !words.is_empty() && if written { words.iter().all(|w| w.len() == 8 && w.is_char_boundary(6) && hex(&w[6..]).is_some_and(|h| h >= 0x80)) }
        else { words.chunks(2).all(|w| hex(w[0]).is_some_and(|a| a & 0xFFFF >= 0x8000)) }
}

/// A list's cheats in its order, and how many had to be left out.
pub fn cheats(list: &[u8], rules: &Rules) -> (Vec<Cheat>, usize) {
    let (mut found, mut left_out, mut skip) = (Vec::new(), 0, false);
    for f in fields(&String::from_utf8_lossy(list)).into_values() {
        let text = f.get("code").map_or("", |c| c.as_str());
        let lines = text.is_empty() && f.get("address").is_some();
        if text.is_empty() && !lines { continue }                       // a heading
        let kind: u32 = f.get("cheat_type").and_then(|t| t.parse().ok()).unwrap_or(1);
        if lines && kind == 0 { continue }                              // only shakes the controller
        // 4 to 7: "do the next one only if"; without it the next one is another cheat
        if std::mem::replace(&mut skip, lines && kind > 3) { left_out += 1; continue }
        let codes = if lines { address_lines(&f, rules).and_then(|c| if rules.cht { c.iter().map(|c| line_as_written(rules.kind?, c)).collect() } else { Some(c) }).map(|c| c.join("+")) }
            else if rules.cht { as_written(rules, text).map(|c| c.join("+")) } else if let Some(k) = rules.kind { converted(k, text).map(|c| c.join("+")) } else { Some(text.to_string()) };
        match codes { Some(code) => found.push(Cheat { name: f.get("desc").cloned().unwrap_or_default(), code }), None => left_out += 1 }
    }
    (found, left_out)
}

/// Several lists for one game as one: the same codes once, and the device's name where two cheats have the same name.
pub fn joined(lists: Vec<(String, Vec<Cheat>)>) -> Vec<Cheat> {
    let mut all: Vec<Cheat> = Vec::new();
    for (device, cheats) in lists {
        let before = all.len();
        for mut c in cheats {
            if all[..before].iter().any(|a| a.code == c.code) { continue }
            if !device.is_empty() && all[..before].iter().any(|a| a.name.eq_ignore_ascii_case(&c.name)) { c.name = format!("{} ({device})", c.name) }
            all.push(c);
        }
    }
    all
}

/// Lines stay under 1,000 characters, for cores that read .cht themselves; the Cheat Manager takes any length, and more lines for one cheat (fw/cheats.c add_codes).
const LINE: usize = 900;
fn code_lines(i: usize, code: &str) -> String {
    let (mut out, mut line) = (String::new(), String::new());
    let mut close = |line: &mut String| { out.push_str(&format!("cheat{i}_code = \"{line}\"\r\n")); line.clear() };
    for two in code.split('+').collect::<Vec<_>>().chunks(2) {           // an address and its value may be two of them
        let two = two.join("+");
        if !line.is_empty() && line.len() + two.len() > LINE { close(&mut line) }
        if !line.is_empty() { line.push('+') }
        line.push_str(&two);
    }
    close(&mut line);
    out
}

pub fn text(cheats: &[Cheat]) -> Vec<u8> {
    let mut t = format!("cheats = {}\r\n", cheats.len());
    for (i, c) in cheats.iter().enumerate() {
        t.push_str(&format!("\r\ncheat{i}_desc = \"{}\"\r\n{}cheat{i}_enable = false\r\n", c.name.replace('"', "'"), code_lines(i, &c.code)));
    }
    t.into_bytes()
}
