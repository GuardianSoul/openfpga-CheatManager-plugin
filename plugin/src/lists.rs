// SPDX-License-Identifier: MIT
// The lists on offer (libretro-database), which of them belongs to a game, and what the plugin writes on the card.
use crate::consoles::Console;
use serde::Deserialize;
use std::collections::BTreeSet;

#[derive(Deserialize)]
pub struct Entry { pub path: String, pub sha: String }
#[derive(Deserialize)]
pub struct Tree { pub tree: Vec<Entry>, #[serde(default)] pub truncated: bool }

/// "Spyro (USA) (Rev 1)": the title and what stands in ( ), each in a form that can be compared. Signs a card can't hold
/// (: ? /) are left out or replaced in different ways, so only letters and digits count.
#[derive(PartialEq, Debug)]
pub struct Name { title: String, tags: BTreeSet<String> }

fn plain(text: &str) -> String {
    text.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ").to_lowercase()
}

pub fn name(text: &str) -> Name {
    let (title, mut rest) = match text.find(" (") { Some(i) => (&text[..i], &text[i..]), None => (text, "") };
    let mut tags = BTreeSet::new();
    while let Some(open) = rest.find('(') {
        let Some(close) = rest[open..].find(')') else { break };
        tags.insert(rest[open + 1..open + close].split(',').map(plain).collect::<Vec<_>>().join(","));
        rest = &rest[open + close + 1..];
    }
    Name { title: plain(title), tags }
}

/// The last ( ) of a name where it is a cheat device or a controller that shakes, not a version of the game.
const DEVICES: &[&str] = &["action replay", "game genie", "gamegenie", "gameshark", "xploder", "code breaker", "codebreaker", "rumble", "rumbles"];

pub struct List { pub file: String, pub sha: String, pub name: Name, pub device: String }

impl List {
    /// device: the last ( ) names the cheat device and says nothing about the game.
    pub fn new(e: Entry, device: bool) -> Option<List> {
        let whole = e.path.strip_suffix(".cht")?;
        let last = whole.strip_suffix(')').and_then(|w| w.rsplit_once(" ("));
        let (game, named) = if device { last? } else { last.filter(|l| DEVICES.contains(&l.1.to_lowercase().as_str())).unwrap_or((whole, "")) };
        if named.to_lowercase().starts_with("rumble") { return None }      // nothing in it but shaking
        if e.sha.len() != 40 || e.path.contains(['/', '\\']) { return None }
        Some(List { name: name(game), device: named.into(), file: e.path, sha: e.sha })
    }
}

const REGIONS: &[&str] = &["usa", "europe", "japan", "asia", "australia", "canada", "germany", "france", "spain", "italy", "netherlands", "sweden",
    "korea", "china", "taiwan", "russia", "brazil", "uk", "world", "portugal", "scandinavia", "greece", "poland", "norway", "denmark", "finland", "ireland"];

/// The languages in ( ): "(En,Fr,De)". No-Intro and Redump put them in later, so older names go without.
const LANGUAGES: &[&str] = &["en", "fr", "de", "es", "it", "nl", "pt", "sv", "no", "da", "fi", "ja", "ko", "zh", "pl", "ru", "el", "tr", "cs", "hu"];
/// What No-Intro says of the cartridge and not of its version; older names go without.
const REMARK: &str = "ndsi enhanced";
fn languages(tag: &str) -> bool { tag.split(',').all(|t| LANGUAGES.contains(&t.split(' ').next().unwrap_or(""))) }

impl Name {
    fn regions(&self) -> BTreeSet<&str> { self.tags.iter().flat_map(|t| t.split(',')).filter(|t| REGIONS.contains(t)).collect() }

    /// The same game for sure: title, region, revision, disc and everything else agree, and the name says which version it is.
    pub fn is(&self, list: &Name) -> bool { !self.tags.is_empty() && self == list }

    /// The same disc under a newer or older name: Redump adds a region when the same disc was sold there too, (USA) and (USA, Canada).
    pub fn same_disc(&self, list: &Name) -> bool {
        let (a, b) = (self.regions(), list.regions());
        !a.is_empty() && !b.is_empty() && (a.is_subset(&b) || b.is_subset(&a)) && self.title == list.title
            && self.others().filter(|t| list.disc().is_some() || Some(*t) != self.disc()).eq(list.others())      // a list that names no disc is for all of them
    }

    fn version(&self) -> impl Iterator<Item = &String> { self.others().filter(|t| !languages(t) && *t != REMARK) }

    /// The same but for the languages, which may be missing or differ.
    pub fn but_languages(&self, list: &Name) -> bool {
        !self.regions().is_empty() && self.regions() == list.regions() && self.title == list.title && self.version().eq(list.version())
    }

    /// Of those: the same languages, or one of the two names none and English is among the other's. One without English is another release than the usual one.
    pub fn no_languages(&self, list: &Name) -> bool {
        let of = |n: &Name| n.others().find(|t| languages(t)).cloned();
        self.but_languages(list) && match (of(self), of(list)) { (Some(t), None) | (None, Some(t)) => t.split(',').any(|t| t.starts_with("en")), (a, b) => a == b }
    }

    /// What stands in ( ) apart from regions.
    fn others(&self) -> impl Iterator<Item = &String> { self.tags.iter().filter(|t| !t.split(',').all(|t| REGIONS.contains(&t))) }
    fn disc(&self) -> Option<&String> { self.tags.iter().find(|t| t.starts_with("disc ")) }

    /// Perhaps: the title agrees and the region may, but not all of it.
    pub fn may_be(&self, list: &Name) -> bool {
        let (a, b) = (self.regions(), list.regions());
        self.title == list.title && !self.is(list) && (a.is_empty() || b.is_empty() || !a.is_disjoint(&b))
    }

    /// A copy of the game a list is for, whatever its file is called, when both have the same code: only a name with another revision, or of a demo, says it isn't.
    pub fn copy_of(&self, list: &Name) -> bool {
        let of = |n: &Name| -> BTreeSet<String> { n.tags.iter().filter(|t| t.starts_with("rev ") || ["beta", "proto", "demo", "sample", "kiosk"].iter().any(|k| t.contains(k))
            || t.strip_prefix('v').is_some_and(|v| v.starts_with(|c: char| c.is_ascii_digit()))).cloned().collect() };
        of(self) == of(list)
    }

    /// Another version for the same region: the title and a region agree.
    pub fn other_version(&self, list: &Name) -> bool { self.may_be(list) && !self.regions().is_empty()
        && (self.disc().is_none() || list.disc().is_none() || self.disc() == list.disc()) }
}

/// Git's own checksum of a file, which the index lists.
pub fn git_sha(body: &[u8]) -> String {
    let mut m = format!("blob {}\0", body.len()).into_bytes();
    m.extend(body);
    let bits = m.len() as u64 * 8;
    m.push(0x80);
    while m.len() % 64 != 56 { m.push(0) }
    m.extend(bits.to_be_bytes());
    let mut h = [0x67452301u32, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0];
    for block in m.chunks(64) {
        let mut w = [0u32; 80];
        for i in 0..16 { w[i] = u32::from_be_bytes(block[i * 4..i * 4 + 4].try_into().unwrap()) }
        for i in 16..80 { w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1) }
        let [mut a, mut b, mut c, mut d, mut e] = h;
        for (i, w) in w.iter().enumerate() {
            let (f, k) = match i / 20 {
                0 => (b & c | !b & d, 0x5a827999), 1 => (b ^ c ^ d, 0x6ed9eba1),
                2 => (b & c | b & d | c & d, 0x8f1bbcdc), _ => (b ^ c ^ d, 0xca62c1d6u32),
            };
            let t = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(k).wrapping_add(*w);
            (e, d, c, b, a) = (d, c, b.rotate_left(30), a, t);
        }
        for (h, x) in h.iter_mut().zip([a, b, c, d, e]) { *h = h.wrapping_add(x) }
    }
    h.iter().map(|x| format!("{x:08x}")).collect()
}

/// The file is in the Cheat Manager's package.
pub const OWN: &str = "You can add a list of your own: HOW-TO-ADD-CHEATS.txt in Assets/cheats/common says how.";

const GAME: &str = "; game = ";
/// Above a list made from others: which, and a checksum over those and over how it was made.
pub fn joined_head(sha: &str, c: &Console, files: &[&str], open: usize, key: &str) -> String {
    format!("{MARK}{sha}\r\n; Made of {}, {}/{}, {}. Codes may be written differently. {}{key}\r\n", c.collection(), c.lists.path, files.join(" and "), c.licence, left_out(open))
}

fn left_out(open: usize) -> String {
    if open == 0 { return String::new() }
    format!("Left out: {open} that can't be switched on: a value is missing, the core doesn't have such a code, or it is too long. {OWN} ")
}

/// Above a list that is not whole.
pub fn cut_head(game: Option<&str>, c: &Console, list: &str, sha: &str, open: usize, named: usize, key: &str) -> String {
    let game = game.map(|g| format!("{GAME}{g}\r\n")).unwrap_or_default();
    format!("{MARK}{sha}\r\n; From {}, {}/{list}, {}. {}{}{key}\r\n{game}", c.collection(), c.lists.path, c.licence, left_out(open), if named > 0 { "Added to names: the buttons that switch the cheat in the game, from its codes. " } else { "" })
}

/// What a changed list was made from and how, at the end of its second line: says whether it must be made again.
pub fn key(c: &Console, shas: &[&str]) -> String {
    git_sha(format!("{} {} {} {} {} {}", shas.join(" "), env!("CARGO_PKG_VERSION"), c.rules.key(), c.form.key, c.lists.path, c.licence).as_bytes())[..8].into()
}

const MARK: &str = "; Placed by the plugin Update Cheat Files, ";
const OLD_MARKS: [&str; 4] = ["; Placed by the plugin Cheat lists, ", "; Placed by the plugin Download game cheats, ", "; Placed by the plugin Download Game Cheats, ", "; Placed by the plugin Update Game Cheats, "];      // its earlier names

/// What stands above the list: remarks to the Cheat Manager, apart from "; game =", which says that the list is only for
/// the game started from that file.
pub fn head(game: Option<&str>, c: &Console, list: &str, sha: &str) -> String {
    let game = game.map(|g| format!("{GAME}{g}\r\n")).unwrap_or_default();
    format!("{MARK}{sha}\r\n; From {}, {}/{list}, {}. These lines were added, the rest is unchanged.\r\n{game}", c.collection(), c.lists.path, c.licence)
}

/// A list this plugin wrote and nobody has changed since.
pub struct Ours { pub sha: String, pub game: Option<String>, first: String, pub body: Vec<u8> }

/// It begins as a list of this plugin, changed since or not.
pub fn placed(data: &[u8]) -> bool { [MARK].iter().chain(&OLD_MARKS).any(|m| data.starts_with(m.as_bytes())) }

/// None for anyone else's file.
pub fn ours(data: &[u8]) -> Option<Ours> {
    let sha = std::str::from_utf8([MARK].iter().chain(&OLD_MARKS).find_map(|m| data.strip_prefix(m.as_bytes()))?.get(..40)?).ok()?;
    let mut lines = data.splitn(3, |b| *b == b'\n');
    let first = std::str::from_utf8(lines.next()?).ok()?.to_string() + "\n" + std::str::from_utf8(lines.next()?).ok()? + "\n";
    let rest = lines.next()?;
    let (game, body) = match rest.strip_prefix(GAME.as_bytes()) {
        Some(r) => { let end = r.iter().position(|b| *b == b'\n')?; (Some(std::str::from_utf8(&r[..end]).ok()?.trim_end().to_string()), &r[end + 1..]) }
        None => (None, rest),
    };
    (git_sha(body) == sha).then(|| Ours { sha: sha.into(), game, first, body: body.to_vec() })
}

impl Ours {
    /// Made from these lists, in this way.
    pub fn made_from(&self, c: &Console, shas: &[&str]) -> bool { self.first.trim_end().ends_with(&key(c, shas)) }

    /// The same list for another file name.
    pub fn renamed(&self, game: &str) -> Vec<u8> { let mut d = format!("{}{GAME}{game}\r\n", self.first).into_bytes(); d.extend(&self.body); d }
}

/// The file name a list says it is for, as the Cheat Manager reads it (docs/cheat-file.md): the last "; game =" line.
pub fn game_of(data: &[u8]) -> Option<String> {
    data.split(|b| *b == b'\n').filter_map(|l| {
        let l = String::from_utf8_lossy(l.trim_ascii().strip_prefix(b";")?).into_owned();
        let (k, v) = l.split_once('=')?;
        k.trim().eq_ignore_ascii_case("game").then(|| v.trim().to_string())
    }).last()
}
