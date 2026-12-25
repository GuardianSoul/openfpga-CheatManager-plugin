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

/// A letter without its accent: a file may be called Pokémon where the list says Pokemon.
fn bare(c: char) -> &'static str {
    const BARE: &[(&str, &str)] = &[("àáâãäåāăą", "a"), ("çćĉċč", "c"), ("ďđð", "d"), ("èéêëēĕėęě", "e"), ("ĝğġģ", "g"), ("ĥħ", "h"), ("ìíîïĩīĭįı", "i"), ("ĵ", "j"), ("ķ", "k"), ("ĺļľŀł", "l"),
        ("ñńņňŋ", "n"), ("òóôõöøōŏő", "o"), ("ŕŗř", "r"), ("śŝşšș", "s"), ("ţťŧț", "t"), ("ùúûüũūŭůűų", "u"), ("ŵ", "w"), ("ýÿŷ", "y"), ("źżž", "z"), ("æ", "ae"), ("œ", "oe"), ("ß", "ss")];
    BARE.iter().find(|(with, _)| with.contains(c)).map_or("", |b| b.1)
}

fn plain(text: &str) -> String {
    let text = text.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ").to_lowercase();
    let mut out = String::new();
    for c in text.chars() { match bare(c) { "" => out.push(c), b => out.push_str(b) } }
    out
}

/// "GB2" and "GB 2" are the same.
fn parted(title: &str) -> String {
    let (mut out, mut last) = (String::new(), ' ');
    for c in title.chars() { if c.is_alphabetic() && last.is_numeric() || c.is_numeric() && last.is_alphabetic() { out.push(' ') } out.push(c); last = c }
    out
}

pub fn name(text: &str) -> Name {
    let (title, mut rest) = match text.find(" (") { Some(i) => (&text[..i], &text[i..]), None => (text, "") };
    let mut tags = BTreeSet::new();
    while let Some(open) = rest.find('(') {
        let Some(close) = rest[open..].find(')') else { break };
        let mut tag: Vec<_> = rest[open + 1..open + close].split(',').map(plain).collect();
        if tag.iter().all(|t| REGIONS.contains(&t.as_str())) { tag.sort() }     // (Japan, USA) or (USA, Japan)
        let tag = tag.join(",");
        if !remark(&tag) { tags.insert(tag); }
        rest = &rest[open + close + 1..];
    }
    Name { title: parted(&plain(title)), tags }
}

/// The last ( ) of a name where it is a cheat device or a controller that shakes, not a version of the game.
const DEVICES: &[&str] = &["action replay", "game genie", "gamegenie", "gameshark", "xploder", "code breaker", "codebreaker", "rumble", "rumbles"];

pub struct List { pub file: String, pub sha: String, pub name: Name, pub device: String, loose: Loose }

impl List {
    /// device: the last ( ) names the cheat device and says nothing about the game.
    pub fn new(e: Entry, device: bool) -> Option<List> {
        let whole = e.path.strip_suffix(".cht")?;
        let last = whole.strip_suffix(')').and_then(|w| w.rsplit_once(" ("));
        let (game, named) = if device { last? } else { last.filter(|l| DEVICES.contains(&l.1.to_lowercase().as_str())).unwrap_or((whole, "")) };
        if named.to_lowercase().starts_with("rumble") { return None }      // nothing in it but shaking
        if e.sha.len() != 40 || e.path.contains(['/', '\\']) { return None }
        let name = name(game);
        Some(List { loose: Loose::new(&name.title), name, device: named.into(), file: e.path, sha: e.sha })
    }
}

const REGIONS: &[&str] = &["usa", "europe", "japan", "asia", "australia", "canada", "germany", "france", "spain", "italy", "netherlands", "sweden",
    "korea", "china", "taiwan", "russia", "brazil", "uk", "world", "portugal", "scandinavia", "greece", "poland", "norway", "denmark", "finland", "ireland"];

/// The languages in ( ): "(En,Fr,De)". No-Intro and Redump put them in later, so older names go without.
const LANGUAGES: &[&str] = &["en", "fr", "de", "es", "it", "nl", "pt", "sv", "no", "da", "fi", "ja", "ko", "zh", "pl", "ru", "el", "tr", "cs", "hu"];
/// What a name says of the cartridge or of how the disc was pressed, and not of the game: "(SGB Enhanced)", "(CGB+SGB Enhanced)", "(GB Compatible)", "(EDC)". Other names go without or word it differently.
fn remark(tag: &str) -> bool { tag == "edc" || tag.ends_with(" enhanced") || tag.ends_with(" compatible") }
fn languages(tag: &str) -> bool { tag.split(',').all(|t| LANGUAGES.contains(&t.split(' ').next().unwrap_or(""))) }

/// A title in other words or with spaces elsewhere: "Bomber Man" and "Bomberman", "A Christmas Carol" and "Christmas Carol, A".
struct Loose { whole: String, bare: String, numbers: Vec<String> }
impl Loose {
    fn new(title: &str) -> Loose {
        const ARTICLES: &[&str] = &["the", "a", "an", "der", "die", "das", "le", "la", "les", "l", "il", "lo", "el", "los", "las"];
        let words: Vec<&str> = title.split(' ').collect(); let mut numbers: Vec<String> = words.iter().filter(|w| w.chars().all(|c| c.is_numeric() || "ivx".contains(c))).map(|w| w.to_string()).collect(); numbers.sort();
        Loose { whole: words.concat(), bare: words.iter().filter(|w| !ARTICLES.contains(w)).copied().collect(), numbers }
    }
    fn is(&self, o: &Loose) -> bool { (self.whole == o.whole || self.bare == o.bare && !self.bare.is_empty()) && self.numbers == o.numbers }      // "I & II" is not "III"
}

/// Games whose lists have a name that No-Intro and Redump no longer use, or that share another version's memory (Red and Blue: pret/pokered). The game's title, the list's.
const RENAMED: &[(&str, &str)] = &[
    ("animal crossing wild world", "welcome to animal crossing wild world"), ("bases loaded", "bases loaded for game boy"), ("hammerin harry", "hammerin harry ghost building company"),
    ("looney tunes 2 tasmanian devil in island chase", "looney tunes 2 tasmanian devil in island chase taz mania"), ("lock n chase", "lock n chase lock n chase"), ("titus the fox", "titus the fox to marrakech and back"),
    ("pokemon blue version", "pokemon red version"), ("my fun facts coach", "my fun facts coach facts for your daily life"), ("knight hero of the kingdom", "playmobil interactive knight hero of the kingdom"),
    ("sangokushi ds", "rekishi simulation game sangokushi ds"), ("sangokushi ds 3", "rekishi simulation game sangokushi ds 3"), ("spongebob s boating bash", "spongebob squarepants boating bash"),
    ("superbike 2000", "ea sports superbike 2000"), ("supercross", "ea sports supercross"), ("supercross 2000", "ea sports supercross 2000")];

impl Name {
    /// The same name with the title its lists have: one title only. An accent that is a sign of its own behind the letter, as macOS can write it, counts as a space here.
    pub fn renamed(&self, lists: &[List]) -> Option<Name> {
        let near = |l: &&List| !self.regions().is_disjoint(&l.name.regions());
        let own = Loose::new(&self.title);
        let mut found: BTreeSet<&str> = lists.iter().filter(near).filter(|l| l.loose.is(&own)).map(|l| l.name.title.as_str()).collect();
        if let (true, Some(to)) = (found.is_empty(), RENAMED.iter().find(|r| r.0 == self.title)) { found.extend(lists.iter().filter(near).filter(|l| l.name.title == to.1).map(|l| l.name.title.as_str())) }
        (found.len() == 1).then(|| Name { title: found.first().unwrap().to_string(), tags: self.tags.clone() })
    }

    pub fn revision(&self) -> &str { self.tags.iter().find(|t| t.starts_with("rev ")).map_or("", |t| t) }

    /// Nothing but the revision differs, or the languages, which may be missing.
    pub fn but_revision(&self, list: &Name) -> bool {
        let bare = |n: &Name| Name { title: n.title.clone(), tags: n.tags.iter().filter(|t| !t.starts_with("rev ")).cloned().collect() };
        let (a, b) = (bare(self), bare(list));
        self.revision() != list.revision() && (a.is(&b) || a.same_disc(&b) || a.no_languages(&b))
    }

    fn regions(&self) -> BTreeSet<&str> { self.tags.iter().flat_map(|t| t.split(',')).filter(|t| REGIONS.contains(t)).collect() }

    /// The same game for sure: title, region, revision, disc and everything else agree, and the name says which version it is.
    pub fn is(&self, list: &Name) -> bool { !self.tags.is_empty() && self == list }

    /// The same disc under a newer or older name: Redump adds a region when the same disc was sold there too, (USA) and (USA, Canada).
    pub fn same_disc(&self, list: &Name) -> bool {
        let (a, b) = (self.regions(), list.regions());
        !a.is_empty() && !b.is_empty() && (a.is_subset(&b) || b.is_subset(&a)) && self.title == list.title
            && self.others().filter(|t| list.disc().is_some() || Some(*t) != self.disc()).eq(list.others())      // a list that names no disc is for all of them
    }

    fn version(&self) -> impl Iterator<Item = &String> { self.others().filter(|t| !languages(t)) }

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
/// The version that last changed how codes and names are written into a list: a new number makes every list on the card again, so only then.
const MADE_AS: &str = "0.1.0";
pub fn key(c: &Console, shas: &[&str]) -> String {
    git_sha(format!("{} {} {} {} {} {}", shas.join(" "), MADE_AS, c.rules.key(), c.form.key, c.lists.path, c.licence).as_bytes())[..8].into()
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
