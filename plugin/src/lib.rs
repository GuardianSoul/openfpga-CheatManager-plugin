// SPDX-License-Identifier: MIT
// Pocket Sync / pupdate plugin (openfpga-library/pocket-plugin): finds the games on the SD card, looks for their cheat lists in
// libretro-database and puts them where the Cheat Manager looks. An uncertain match is reported, never placed; a file
// somebody else put there or changed is never touched.
use extism_pdk::*;
use serde::Serialize;
use std::cell::{Cell, OnceCell};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

mod folder;
mod card;
mod cart;
mod cd;
mod codes;
mod consoles;
mod convert;
mod fill;
mod lists;
use consoles::{consoles, Console, Game, Place};
use lists::{List, Name, Tree};

const REPORT: &str = "Cheat lists report.txt";
const MOVED: &str = "the collection of cheat lists is no longer at the same place. A newer Cheat Manager may know the new one";
const LIMIT: &str = "GitHub takes no more requests for now; try again in an hour";
const EXAMPLES: usize = 4;

#[derive(Serialize, ToBytes)]
#[encoding(Json)]
enum PluginMessage { Exit }

#[host_fn]
extern "ExtismHost" {
    fn open_url(url: &str) -> ();
    fn print_msg(message: &str) -> ();
}

thread_local! { static SAID: Cell<Option<std::time::Instant>> = const { Cell::new(None) } }
fn say(line: &str) { unsafe { let _ = print_msg(&format!("{line}\n")); } SAID.set(Some(std::time::Instant::now())) }

/// A line when nothing was said for two seconds, so that the window never seems to have stopped: a card can be slow. pause: for the tests.
pub(crate) fn busy(line: impl Fn() -> String) {
    if SAID.get().is_none_or(|t| t.elapsed().as_millis() >= host("pause", "2000").parse().unwrap_or(2000)) { say(&format!("  {}", line())) }
}

/// A kind of result: every one in the report. In the window (tell) only what somebody has to do something about, with a few examples.
struct Kind { title: &'static str, lines: Vec<String> }
impl Kind {
    fn new(title: &'static str) -> Kind { Kind { title, lines: Vec::new() } }
    fn show(&self, report: &mut String, tell: bool) {
        if self.lines.is_empty() { return }
        let title = format!("{}: {}", self.title, self.lines.len());
        if tell {
            say(&format!("  {title}"));
            for l in self.lines.iter().take(EXAMPLES) { say(&format!("    {l}")) }
            if self.lines.len() > EXAMPLES { say(&format!("    ... and {} more, see the report", self.lines.len() - EXAMPLES)) }
        }
        report.push_str(&format!("{title}\r\n{}\r\n", self.lines.iter().map(|l| format!("  {l}\r\n")).collect::<String>()));
    }
}

fn fetch(url: &str) -> Result<Vec<u8>, String> {
    let request = HttpRequest::new(url).with_header("User-Agent", "cheat-lists-plugin");
    let answer = http::request::<()>(&request, None).map_err(|e| format!("no connection ({e})"))?;
    match answer.status_code() {
        200 => Ok(answer.body()),
        403 | 429 => Err(LIMIT.into()),
        404 => Err(MOVED.into()),
        code => Err(format!("GitHub answered with error {code}")),
    }
}

/// The tests set these to a server of their own.
fn host(key: &str, usual: &str) -> String { config::get(key).ok().flatten().unwrap_or_else(|| usual.into()) }

fn quoted(path: &str) -> String {
    path.bytes().map(|b| match b { b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'/' => (b as char).to_string(), _ => format!("%{b:02X}") }).collect()
}

fn raw(place: &Place, file: &str) -> String {
    format!("{}/{}/{}/{}{}", host("raw", "https://raw.githubusercontent.com"), quoted(&place.repo), quoted(&place.branch), quoted(&place.path), quoted(file))
}

/// The lists in the collection, or in its copy. The copy's index is a file: GitHub's own answers only 60 times an hour, and then the copy is needed most.
fn index(console: &Console, copy: Option<&Place>) -> Result<Vec<List>, String> {
    let from = &console.lists;
    let url = match copy { Some(c) => raw(c, ".json"), None => format!("{}/repos/{}/git/trees/{}:{}", host("api", "https://api.github.com"), quoted(&from.repo), quoted(&from.branch), quoted(&from.path)) };
    let tree: Tree = serde_json::from_slice(&fetch(&url)?).map_err(|_| "GitHub's list of files could not be read".to_string())?;
    if tree.truncated { return Err("GitHub sent only a part of its list of files".into()) }
    let lists: Vec<List> = tree.tree.into_iter().filter_map(|e| List::new(e, console.device)).collect();
    if lists.is_empty() { return Err(MOVED.into()) }
    Ok(lists)
}

fn body(place: &Place, list: &List) -> Result<Vec<u8>, String> {
    let data = fetch(&raw(place, &format!("/{}", list.file))).map_err(|e| if e == MOVED { "it is no longer there; run this again later".into() } else { e })?;
    if lists::git_sha(&data) != list.sha { return Err("it arrived damaged or was changed just now; run this again later".into()) }
    Ok(data)
}

/// Where the lists of this run come from: the collection, or its copy when the collection's index can't be had. A single list the
/// collection doesn't give also comes from the copy.
struct Source<'a> { console: &'a Console, lists: Vec<List>, copy: Option<&'a Place>, spare: OnceCell<Vec<List>>, limited: Cell<bool>, spared: Cell<usize> }
impl Source<'_> {
    /// A list and its checksum. there: the card has one for this game. That one is as new as the copy's or newer, so it stays.
    fn body(&self, list: &List, there: bool) -> Result<(Vec<u8>, String), String> {
        if let Some(copy) = self.copy { return Ok((body(copy, list)?, list.sha.clone())) }
        let e = if self.limited.get() { LIMIT.to_string() } else { match body(&self.console.lists, list) { Ok(d) => return Ok((d, list.sha.clone())), Err(e) => e } };
        if e == LIMIT { self.limited.set(true) }
        if there { return Err(format!("{e}. The one on the card stays")) }
        let Some(copy) = &self.console.backup else { return Err(e) };
        let spare = self.spare.get_or_init(|| index(self.console, Some(copy)).unwrap_or_default());
        let Some(l) = spare.iter().find(|l| l.file == list.file) else { return Err(e) };
        let data = body(copy, l).map_err(|_| e)?;
        self.spared.set(self.spared.get() + 1);
        Ok((data, l.sha.clone()))
    }
}

struct Results { placed: Kind, updated: Kind, renamed: Kind, same: Kind, kept: Kind, lost: Kind, unsure: Kind, none: Kind, long: Kind, failed: Kind, skipped: Kind, partly: Kind, revision: Kind, open: Kind, empty: Kind, gone: Kind }

fn place(source: &Source, list: &List, code: &str, game: Option<&str>, r: &mut Results) {
    let console = source.console;
    let file = format!("{} [{code}].cht", list.file.trim_end_matches(".cht"));
    let path = console.folder.join(&file);
    let there = match card::read(&path) {
        Ok(data) => Some(data),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(e) => return r.failed.lines.push(format!("{file}: {e}")),
    };
    let head = lists::head(game, console, &list.file, &list.sha);
    let mut was = None;
    if let Some(data) = &there {
        match lists::ours(data) {
            None => return r.kept.lines.push(file),
            Some(o) if o.sha == list.sha && data.starts_with(head.as_bytes()) && o.game.as_deref() == game && { let c = fill::cut(&o.body, &console.form); c.left_out + c.named == 0 } => return r.same.lines.push(file),
            Some(o) if o.made_from(console, &[&list.sha]) && o.game.as_deref() == game => return r.same.lines.push(file),
            Some(o) if source.copy.is_some() && o.sha != list.sha && !o.made_from(console, &[&list.sha]) => return r.same.lines.push(file),      // the copy may be older
            Some(o) => was = Some(o),
        }
    }
    let (list_body, sha) = match source.body(list, there.is_some()) { Ok(b) => b, Err(e) => return r.failed.lines.push(format!("{file}: {e}")) };
    let head = lists::head(game, console, &list.file, &sha);
    let cut = fill::cut(&list_body, &console.form);
    if cut.kept.is_empty() { return r.empty.lines.push(format!("{file}: {}", cut.left_out)) }
    if cut.left_out > 0 { r.open.lines.push(format!("{file}: {}, {} placed", cut.left_out, cut.kept.len())) }
    let mut data = if cut.left_out + cut.named == 0 { head } else { lists::cut_head(game, console, &list.file, &lists::git_sha(&cut.text), cut.left_out, cut.named, &lists::key(console, &[&sha])) }.into_bytes();
    data.extend(&cut.text);
    if let Err(e) = card::make_dir(&console.folder).and_then(|_| card::write(&path, &data)) { return r.failed.lines.push(format!("{file}: {e}")) }
    if let Some(l) = fill::too_long(&cut.kept, &console.form) { r.long.lines.push(format!("{file}: {l}")) }
    match was {
        Some(o) if o.game.as_deref() != game => r.renamed.lines.push(match game { Some(g) => format!("{file}: now for {g}"), None => format!("{file}: now for every version") }),
        Some(_) => r.updated.lines.push(file),
        None => r.placed.lines.push(file),
    }
}

/// One list for one file name: all that fit the game, in codes its core can take.
fn place_joined(source: &Source, lists: &[&List], game: &str, r: &mut Results) {
    let console = source.console;
    let shown = folder::spot(&console.folder, &format!("{game}.cht"));
    let path = console.folder.join(&shown);
    let there = match card::read(&path) {
        Ok(data) => Some(data),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(e) => return r.failed.lines.push(format!("{shown}: {e}")),
    };
    let files: Vec<&str> = lists.iter().map(|l| l.file.as_str()).collect();
    let shas: Vec<&str> = lists.iter().map(|l| l.sha.as_str()).collect();
    if let Some(data) = &there {
        // The core reads the list itself: what is on stands in it.
        let ours = if console.form.cht { lists::ours(&folder::all_off(data)) } else { lists::ours(data) };
        match ours {
            None => return r.kept.lines.push(shown),
            Some(o) if o.made_from(console, &shas) => return r.same.lines.push(shown),
            Some(_) if source.copy.is_some() => return r.same.lines.push(shown),      // the copy may be older
            Some(_) => {}
        }
    }
    let mut shas = Vec::new();
    let (mut parts, mut left_out) = (Vec::new(), 0);
    for list in lists {
        match source.body(list, there.is_some()) {
            Ok((b, sha)) => { shas.push(sha); let (c, n) = convert::cheats(&b, &console.rules); left_out += n; parts.push((list.device.clone(), c)) }
            Err(e) => return r.failed.lines.push(format!("{shown}: {}: {e}", list.file)),
        }
    }
    let mut cheats = convert::joined(parts);
    let other = lists.iter().any(|l| l.name.revision() != lists::name(game).revision());
    if other {
        let all = cheats.len(); cheats.retain(|c| convert::in_memory(&c.code, console.rules.cht));
        if cheats.is_empty() { return r.unsure.lines.push(format!("{game}; there is: {}", files.join(", ").replace(".cht", ""))) }
        r.revision.lines.push(format!("{shown}: {} of {all}", cheats.len()));
    }
    let found = cheats.len();
    cheats.retain(|c| console.form.count(&c.code).is_some());
    let open = found - cheats.len();
    if cheats.is_empty() && open + left_out > 0 { return r.empty.lines.push(format!("{shown}: {}", open + left_out)) }
    if left_out > 0 { r.partly.lines.push(format!("{shown}: {left_out}, {} placed", cheats.len())) }
    if open > 0 { r.open.lines.push(format!("{shown}: {open}, {} placed", cheats.len())) }
    if cheats.is_empty() { return r.none.lines.push(format!("{game}: its list has no cheats in it")) }
    let off = convert::text(&cheats);
    let (text, gone) = match &there { Some(d) if console.form.cht => folder::keep(d, &off), _ => (off.clone(), Vec::new()) };
    let mut data = lists::joined_head(&lists::git_sha(&off), console, &files, open, &lists::key(console, &shas.iter().map(String::as_str).collect::<Vec<_>>())).into_bytes();
    data.extend(&text);
    if let Err(e) = path.parent().map_or(Ok(()), card::make_dir).and_then(|_| card::write(&path, &data)) { return r.failed.lines.push(format!("{shown}: {e}")) }
    if !gone.is_empty() { r.gone.lines.push(format!("{shown}: {}", gone.join(", "))) }
    let kept: Vec<fill::Size> = cheats.into_iter().map(|c| { let n = console.form.count(&c.code).unwrap_or(0); (c.name, n) }).collect();
    if let Some(l) = fill::too_long(&kept, &console.form) { r.long.lines.push(format!("{shown}: {l}")) }
    (if there.is_some() { &mut r.updated } else { &mut r.placed }).lines.push(shown);
}

/// The plugin's lists for games that are not on the card under that name.
fn without_game(console: &Console, games: &[Game], r: &mut Results) {
    for path in card::files(&console.folder, &["cht"]) {
        if games.iter().any(|g| g.started_as.eq_ignore_ascii_case(card::stem(&path).trim_end_matches(" (downloaded)"))) || !card::read(&path).is_ok_and(|d| lists::ours(&if console.form.cht { folder::all_off(&d) } else { d }).is_some()) { continue }
        r.lost.lines.push(format!("{}: no game with this name is on the card", card::name(&path)));
    }
}

/// Lists for a file name that is no longer on the card do nothing. The plugin's own get the new name when only one game can be
/// meant; for the others the report says what to change.
fn renames(console: &Console, games: &[Game], codes: &BTreeMap<&str, BTreeSet<&str>>, r: &mut Results) {
    let named: Vec<(PathBuf, Vec<u8>, String)> = card::files(&console.folder, &["cht"]).into_iter()
        .filter_map(|p| { let d = card::read(&p).ok()?; let g = lists::game_of(&d)?; Some((p, d, g)) }).collect();
    for (path, data, game) in &named {
        if games.iter().any(|g| g.started_as == *game) { continue }
        let file = card::name(path);
        let Some((stem, code)) = file.rsplit_once('[').and_then(|(s, c)| Some((s, c.split_once(']')?.0))) else { continue };
        // the games it may be for now: with this code, without a list of their own, and not named as another version
        let list = lists::name(if console.device { stem.rsplit_once(" (").map_or(stem, |s| s.0) } else { stem });
        let free: Vec<&str> = codes.get(code).into_iter().flatten().copied()
            .filter(|g| !named.iter().any(|(p, _, n)| n == g && card::name(p).ends_with(&format!("[{code}].cht"))) && !lists::name(g).other_version(&list)).collect();
        match (free.as_slice(), lists::ours(data)) {
            ([], _) => {}                                   // the game is not on the card
            ([one], Some(o)) => match card::write(path, &o.renamed(one)) {
                Ok(()) => r.renamed.lines.push(format!("{file}: now for {one}, no longer for {game}")),
                Err(e) => r.failed.lines.push(format!("{file}: {e}")),
            },
            (some, _) => r.lost.lines.push(format!("{file}: change \"; game = {game}\" in it to \"; game = {}\"", some.join("\" or \"; game = "))),
        }
    }
}

/// The lists for a game by its name, each with the code it is for.
fn fitting_lists<'a>(console: &Console, lists: &'a [List], game: &'a Game) -> Vec<(&'a List, &'a str)> {
    let mut names: Vec<(Name, &str)> = game.parts.iter().map(|p| (lists::name(&p.name), p.code.as_str())).collect();
    let found = by_names(lists, &names);
    if !found.is_empty() { return found }
    for n in &mut names { if let Some(other) = n.0.renamed(lists) { n.0 = other } }
    let found = by_names(lists, &names);
    // Addresses in memory stay the same from one revision to the next on these consoles, unlike on others (docs/plugin.md); place_joined leaves out the other codes.
    if !found.is_empty() || !console.by_name || console.rules.kind != Some(convert::Kind::Gb) { return found }
    let near: Vec<_> = lists.iter().filter(|l| names[0].0.but_revision(&l.name)).collect();
    let last = near.iter().map(|l| l.name.revision()).max();        // one revision, the last
    near.into_iter().filter(|l| Some(l.name.revision()) == last).map(|l| (l, names[0].1)).collect()
}

fn by_names<'a>(lists: &'a [List], names: &[(Name, &'a str)]) -> Vec<(&'a List, &'a str)> {
    let fitting = |fits: fn(&Name, &Name) -> bool| -> Vec<(&'a List, &'a str)> { names.iter()
        .flat_map(|(name, code)| lists.iter().filter(move |l| fits(name, &l.name)).map(move |l| (l, *code))).collect() };
    let mut fits = fitting(Name::is);
    if fits.is_empty() {
        fits = fitting(Name::same_disc);
        if fits.iter().any(|a| fits.iter().any(|b| a.1 == b.1 && a.0.name != b.0.name)) { fits.clear() }      // more than one could be meant
        let mut once = BTreeSet::new();
        fits.retain(|f| once.insert(&f.0.file));        // a list for the whole game: once, with its first disc's code
    }
    if fits.is_empty() {
        let near = fitting(Name::but_languages);
        if near.iter().all(|a| a.0.name == near[0].0.name) { fits = fitting(Name::no_languages) }      // else more than one could be meant
    }
    fits
}

/// false: stopped before anything was written.
fn run(console: &Console, games: &[Game], skipped: Vec<String>) -> bool {
    say(&format!("\n{}: getting cheat lists from {} ({}) ...", console.name, console.collection(), console.licence));
    // Without a connection the host stops the plugin in the middle of a request; it can't say anything after that.
    say("(If it stops here, there is no internet connection. Connect and run this again.)");
    let mut why = String::new();
    let (lists, copy) = match index(console, None) {
        Ok(l) => (l, None),
        Err(e) => {
            let mut e = e;
            let copy = console.backup.as_ref().and_then(|c| {
                say(&format!("{} can't be used: {e}.\nTrying the copy at github.com/{} ...", console.collection(), c.repo));
                index(console, Some(c)).map_err(|e2| e = format!("the copy can't be used either: {}", if e2 == MOVED { "it is not there" } else { &e2 })).ok().map(|l| (l, Some(c)))
            });
            why = e.clone();
            match copy { Some(c) => c, None => { say(&format!("Stopped: {e}.\nNo {} list on the SD card was changed; those that are there keep working.", console.name)); return false } }
        }
    };
    let source = Source { console, lists, copy, spare: OnceCell::new(), limited: Cell::new(false), spared: Cell::new(0) };
    let lists = &source.lists;
    let mut r = Results {
        placed: Kind::new("New lists"), updated: Kind::new("Updated lists"),
        renamed: Kind::new("Now for another file name (open each once in the Cheat Manager: the cheats that were on then go along)"), same: Kind::new("Already there"),
        kept: Kind::new("Left alone, because the file there is yours or was changed"),
        lost: Kind::new("Does nothing now, because the game's file has another name or is gone"),
        unsure: Kind::new("Not placed, because the list is for another version or the game's file name does not say which version it is"),
        none: Kind::new("No list found (the game's file must have its usual name, as in Redump or No-Intro)"), long: Kind::new("Long lists"), failed: Kind::new("Failed"),
        skipped: Kind { title: "Skipped files", lines: skipped }, partly: Kind::new("Some cheats left out, because their codes can't be converted for sure"),
        open: Kind::new("Cheats left out, because they can't be switched on: a value is missing, the core doesn't have such a code, or it is too long for the core"),
        empty: Kind::new("No list placed, because none of its cheats can be switched on"),
        revision: Kind::new("From the list for another revision of the game: only the cheats that change its memory, not those that change its program"),
        gone: Kind::new("Cheats that were on and are not in the newer list"),
    };
    // Games with one code: their lists say which of them they are for.
    let mut copies = Copies::new(console, games); let codes = copies.codes.clone();
    let all: Vec<_> = games.iter().enumerate().map(|(n, g)| { busy(|| format!("{n} of {} games looked up", games.len())); fitting_lists(console, lists, g) }).collect();
    if !console.by_name { for f in &all { for &(l, code) in f { copies.lists.insert((format!("{} [{code}].cht", l.file.trim_end_matches(".cht")), code.to_string())); } } }
    let free = |file: &str| all.iter().flatten().any(|(l, code)| file == format!("{} [{code}].cht", l.file.trim_end_matches(".cht"))) || card::read(console.folder.join(file)).is_ok_and(|d| lists::game_of(&d).is_none());      // not for one file by its own line
    let mut seen: BTreeMap<(&str, &str), bool> = BTreeMap::new();        // true: the list is on the card
    let there = |r: &Results| r.placed.lines.len() + r.updated.lines.len() + r.same.lines.len() + r.kept.lines.len();
    let mut with = 0;       // games
    for (n, game) in games.iter().enumerate() {
        busy(|| format!("{n} of {} games checked", games.len()));
        let fits = all[n].clone();
        if fits.is_empty() && game.parts.iter().any(|p| copies.lists.iter().any(|l| l.1 == p.code && copies.of(&l.0, &p.code).contains(&game.started_as.as_str()) && free(&l.0))) { with += 1; continue }      // a copy: the game's list is for it too
        if fits.is_empty() { sort_out(game, lists, &mut r); continue }
        if console.by_name {
            let mut fits: Vec<&List> = fits.into_iter().map(|f| f.0).collect();
            fits.sort_by(|a, b| a.file.cmp(&b.file));
            let before = there(&r);
            place_joined(&source, &fits, &game.started_as, &mut r);
            with += usize::from(there(&r) > before);
            continue;
        }
        let of: BTreeSet<&str> = fits.iter().map(|f| f.1).collect();
        // All discs of a game use one list; lists for several discs go by the discs' codes.
        let one = game.parts.len() > 1 && of.len() == 1;
        let mut any = false;
        for (list, code) in fits {
            let file = format!("{} [{code}].cht", list.file.trim_end_matches(".cht"));
            let game = (!console.revised && (one || codes[code].len() > 1) && !copies.of(&file, code).contains(&game.started_as.as_str())).then_some(game.started_as.as_str());
            any |= match seen.get(&(list.file.as_str(), code)) {
                Some(there) => *there,
                None => { let before = there(&r); place(&source, list, code, game, &mut r); let new = there(&r) > before; seen.insert((list.file.as_str(), code), new); new }
            };
        }
        with += usize::from(any);
    }
    if console.by_name { without_game(console, games, &mut r) } else { renames(console, games, &codes, &mut r) }
    let mut report = format!("Update Cheat Files {}\r\nThe lists come from {}, github.com/{}, {}\r\n\r\n", env!("CARGO_PKG_VERSION"), console.collection(), console.lists.repo, console.licence);
    let from = match (source.copy, &console.backup, source.spared.get()) {
        (Some(c), _, _) => format!("This time they come from the copy at github.com/{}, because {} can't be used: {why}. Lists that were on the card already stay as they are; run this again later for newer ones.", c.repo, console.collection()),
        (None, Some(c), n) if n > 0 => format!("{} did not give {n} of them; those come from the copy at github.com/{}.", console.collection(), c.repo),
        _ => String::new(),
    };
    if !from.is_empty() { report.push_str(&format!("{from}\r\n\r\n")) }
    say(&format!("\n  Of {} games, {with} have a cheat list and {} don't.\n  New lists: {}\n  Updated lists: {}\n  Already there: {}", games.len(), games.len() - with, r.placed.lines.len(), r.updated.lines.len(), r.same.lines.len() + r.kept.lines.len()));
    for k in [&r.renamed, &r.gone, &r.lost, &r.failed] { k.show(&mut report, true) }
    for k in [&r.unsure, &r.none, &r.empty, &r.kept, &r.revision, &r.partly, &r.open, &r.long, &r.skipped, &r.placed, &r.updated, &r.same] { k.show(&mut report, false) }
    if [&r.unsure, &r.none, &r.empty, &r.open].iter().any(|k| !k.lines.is_empty()) { report.push_str(&format!("{}\r\n", lists::OWN)) }
    let folder = card::name(&console.folder);
    match card::make_dir(&console.folder).and_then(|_| card::write(&console.folder.join(REPORT), report.as_bytes())) {
        Ok(()) => say(&format!("  Every game: Assets/cheats/common/{folder}/{REPORT}")),
        Err(e) => say(&format!("  The report could not be written ({e}).")),
    }
    if !from.is_empty() { say(&from) }
    true
}

/// No list fits for sure: say which come close.
fn sort_out(game: &Game, lists: &[List], r: &mut Results) {
    let near: BTreeSet<&str> = game.parts.iter().map(|p| lists::name(&p.name))
        .flat_map(|n| lists.iter().filter(move |l| n.may_be(&l.name))).map(|l| l.file.trim_end_matches(".cht")).collect();
    if near.is_empty() { r.none.lines.push(game.started_as.clone()) }
    else { r.unsure.lines.push(format!("{}; there is: {}", game.started_as, near.into_iter().collect::<Vec<_>>().join(", "))) }
}

/// What says which files on the card a list with a game's code is for, for any console that knows its games by a code.
struct Copies<'a> { console: &'a Console, games: &'a [Game], codes: BTreeMap<&'a str, BTreeSet<&'a str>>, lists: BTreeSet<(String, String)> }      // codes: the file names with one; lists: file and code
impl<'a> Copies<'a> {
    /// Several discs, each with a code of its own.
    fn discs(&self, file: &str) -> bool { self.games.iter().any(|g| g.started_as == file && g.parts.iter().any(|p| p.code != g.parts[0].code)) }
    fn new(console: &'a Console, games: &'a [Game]) -> Copies<'a> {
        let mut codes: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
        for g in games { for p in &g.parts { codes.entry(&p.code).or_default().insert(&g.started_as); } }
        let lists = card::files(&console.folder, &["cht"]).iter().filter_map(|p| Some((card::name(p), code_in(&card::name(p))?.to_string()))).collect();
        Copies { console, games, codes, lists }
    }

    /// A list with a disc in its name that is for the whole game: the game's other discs have none.
    fn whole(&self, file: &str, code: &str) -> bool {
        file.contains(" (Disc ") && self.games.iter().any(|g| g.parts.len() > 1 && g.parts.iter().any(|p| p.code == code) && !g.parts.iter().any(|p| p.code != code && self.lists.iter().any(|l| l.1 == p.code)))
    }

    /// More than one file: the Cheat Manager then asks which. Else none. A code doesn't tell an original from its Rev 1 where the reader can't; then the names do, and only with one list for the code.
    fn of(&self, file: &str, code: &str) -> Vec<&'a str> {
        let Some(all) = self.codes.get(code) else { return vec![] };
        let stem = file.trim_end_matches(".cht"); let stem = stem.rsplit_once(" [").map_or(stem, |s| s.0);
        let list = lists::name(if self.console.device { stem.rsplit_once(" (").map_or(stem, |s| s.0) } else { stem });
        let has = |code: &str| self.lists.iter().filter(|l| l.1 == code).count();
        if self.console.by_name || !self.console.revised && has(code) > 1 { return vec![] }
        let several = |g: &str| self.games.iter().any(|x| x.started_as == g && x.parts.iter().any(|p| p.code != code && has(&p.code) > 0));       // a list for each disc goes by the discs' codes
        let files: Vec<&str> = all.iter().copied().filter(|g| g.len() < 236 && (self.console.revised || lists::name(g).copy_of(&list) && !several(g))).collect();
        if files.len() > 1 { files } else { vec![] }
    }
}
fn code_in(name: &str) -> Option<&str> { Some(name.rsplit_once('[')?.1.split_once(']')?.0) }

/// games.txt: every list on the card, "<platform>/<game>.cht|" and * for a list with cheats on or -, and the console's tag; and "<platform>/|" with
/// the name people see, which a core can't look up. Not for a platform with a console file: that has the name. The Cheat Manager shows
/// these games; a core can't look for files itself. Left out: paths it has no room for, and lists this plugin placed earlier, unchanged since,
/// with nothing in them that can be switched on. Those files stay. A list whose switches a core reads gets a switch for each cheat.
/// copies.txt: a list for several files on the card, and a line with + for each file: cheats can be chosen for each. Its mark in games.txt is +.
fn list_games(consoles: &[Console], copies_of: &[Copies]) {
    let mut copies = String::new();
    let common = Path::new(card::CARD).join("Assets/cheats/common");
    let mut names: BTreeMap<String, String> = BTreeMap::new();
    let mut paths: Vec<(String, String, String, String)> = card::files(&common, &["cht"]).iter().filter_map(|p| {
        let parts: Vec<String> = p.strip_prefix(&common).ok()?.iter().map(|x| x.to_string_lossy().into_owned()).collect();
        let path = parts.join("/");
        if parts.len() < 2 || path.len() >= 236 { return None }
        let console = consoles.iter().find(|c| card::name(&c.folder).eq_ignore_ascii_case(&parts[0]));
        let data = card::read(p).unwrap_or_default();
        let mark = if card::is_file(&common.join(format!("{}.system", parts[0]))) {
            if console.is_some_and(|c| lists::ours(&data).is_some_and(|o| fill::cut(&o.body, &c.form).kept.is_empty())) { return None }
            let name = card::name(p); let of = copies_of.iter().find(|c| card::name(&c.console.folder).eq_ignore_ascii_case(&parts[0]));
            let files = of.zip(code_in(&name)).map_or(vec![], |(c, code)| c.of(&name, code));
            let whole = if of.zip(code_in(&name)).is_some_and(|(c, code)| c.whole(&name, code)) { "*" } else { "" };
            if files.is_empty() || lists::game_of(&data).is_some() { format!("-{whole}") }
            else { copies += &format!("{path}\n{}", files.iter().map(|f| format!("{}{f}\n", if of.is_some_and(|c| c.discs(f)) { '*' } else { '+' })).collect::<String>()); format!("+{whole}") }
        } else {
            if let Some(d) = folder::with_switches(&data) { if let Err(e) = card::write(p, &d) { say(&format!("{path} could not get its on/off lines ({e}).")) } }
            format!("{}{}", if folder::any_on(&data) { "*" } else { "-" }, console.map_or("", |c| c.tag.as_str()))
        };
        let shown = console.map_or_else(|| folder::shown(&parts[0]), |c| c.name.clone());
        if !card::is_file(&common.join(format!("{}.system", parts[0]))) { names.insert(parts[0].clone(), shown.clone()); }
        Some((shown.to_lowercase(), parts[0].to_lowercase(), card::name(p).to_lowercase(), format!("{path}|{mark}")))
    }).collect();
    paths.sort();
    let text: String = names.iter().map(|(f, n)| format!("{f}/|{n}\n")).chain(paths.iter().map(|p| format!("{}\n", p.3))).collect();
    let file = common.join("copies.txt");       // first: games.txt says what is in it
    let done = if copies.is_empty() { fs::remove_file(&file).or_else(|e| if e.kind() == std::io::ErrorKind::NotFound { Ok(()) } else { Err(e) }).map_err(|e| e.to_string()) }
        else if card::read(&file).is_ok_and(|d| d == copies.as_bytes()) { Ok(()) } else { card::write(&file, copies.as_bytes()).map_err(|e| e.to_string()) };
    if let Err(e) = done { say(&format!("copies.txt could not be written ({e}); cheats for one copy of a game may not be shown.")) }
    let file = common.join("games.txt");
    if card::read(&file).map_or(text.is_empty(), |d| d == text.as_bytes()) { return }
    if let Err(e) = card::write(&file, text.as_bytes()) { say(&format!("The list of games could not be written ({e}); pick lists with Load Cheat File in the Cheat Manager.")) }
}

/// Does it all, for every console the Cheat Manager knows and without a question; a run that finds nothing new changes nothing.
#[plugin_fn]
pub fn start() -> FnResult<PluginMessage> {
    std::panic::set_hook(Box::new(|i| say(&format!("The plugin stopped with an error ({i}). You can close this window; please report this line."))));
    say(&format!("Update Cheat Files {}", env!("CARGO_PKG_VERSION")));
    folder::clean();
    let (consoles, wrong) = consoles();
    for w in &wrong { say(w) }
    if consoles.is_empty() && wrong.is_empty() {
        say(if card::is_dir(&Path::new(card::CARD).join("Assets/cheats/common")) { "No core on this SD card reads cheats from the Cheats folder. Install or update one that does, then run this again." } else { "There is no Cheat Manager on this SD card. Install it and a core that supports it, then run this again." })
    }
    if !consoles.is_empty() { say("\nLooking for games on the SD card ...") }
    let found: Vec<_> = consoles.iter().map(|c| (c, c.games())).collect();
    codes::save();
    for (c, (games, _)) in &found { say(&format!("  {}: {} game{}", c.name, games.len(), if games.len() == 1 { "" } else { "s" })) }
    let skipped = folder::without_core(&consoles);
    for l in &skipped { say(&format!("  {l}")) }
    if !found.is_empty() && found.iter().all(|(_, (g, _))| g.is_empty()) {
        say(if skipped.is_empty() { "Put your games on the SD card first, then run this again." } else { "Install a core that supports cheats for your games, then run this again." })
    }
    let codes: BTreeMap<(String, String), String> = found.iter().filter(|(c, _)| !c.by_name).flat_map(|(c, (games, _))| games.iter().filter_map(|g| Some(((card::name(&c.folder), g.started_as.clone()), g.parts.first()?.code.clone())))).collect();
    let copies = || -> Vec<Copies> { found.iter().map(|(c, (g, _))| Copies::new(c, g)).collect() };
    // First, while nothing depends on the internet: a run without it stops in the middle.
    let moved = folder::take_in(&consoles, |console, game| codes.get(&(console.into(), game.into())).cloned());
    let there = card::is_dir(&Path::new(card::CARD).join("Assets/cheats/common"));
    if moved { list_games(&consoles, &copies()) }
    let done: Vec<bool> = found.iter().filter(|(_, (g, _))| !g.is_empty()).map(|(c, (games, skipped))| run(c, games, skipped.clone())).collect();
    if there { list_games(&consoles, &copies()) }
    if done.contains(&true) { say(&format!("\n{}Put the SD card in the Pocket and start Cheat Manager.", if done.contains(&false) { "" } else { "Finished. " })) }
    Ok(PluginMessage::Exit)
}

/// The hosts expect it; there is nothing to answer.
#[plugin_fn]
pub fn handle_response(_: String) -> FnResult<PluginMessage> { Ok(PluginMessage::Exit) }
