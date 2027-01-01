#!/usr/bin/env python3
"""Checks the plugin on a made-up SD card, with a stand-in for GitHub on this computer; then plants faults that it must catch.
Needs cargo with the wasm32-wasip1 target and the extism Python host:
  uv run --with extism python plugin/tests/check_plugin.py [--faults] [--jobs 4]"""
import argparse, hashlib, http.server, json, os, queue, re, shutil, socket, struct, subprocess, sys, tempfile, threading, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SOURCE = 'Sony - PlayStation'
FOLDER = 'Assets/cheats/common/playstation'
GAMES = 'Assets/playstation/common'
COPY = f'/me/copy/main/cht/{SOURCE}'


def git_sha(b): return hashlib.sha1(b'blob %d\0' % len(b) + b).hexdigest()


def disc(boot, mode=2, name=b'SYSTEM.CNF;1', filler=0):
    """A disc image of 24 sectors with one folder and SYSTEM.CNF; filler puts that many other files in front of it."""
    cnf = f'BOOT = {boot}\r\nTCB = 4\r\n'.encode() if boot is not None else b'TCB = 4\r\n'
    def entry(n, at, size): r = bytes([0]) + struct.pack('<I', at) + struct.pack('>I', at) + struct.pack('<I', size) + struct.pack('>I', size) + bytes(14) + bytes([len(n)]) + n; r += bytes(len(r) + 1 & 1); return bytes([len(r) + 1]) + r
    folders, page = [], b''
    for e in [entry(b'\0', 18, 4096), entry(b'\1', 18, 4096)] + [entry(b'FILE%03d.DAT;1' % i, 23, 9) for i in range(filler)] + [entry(name, 22, len(cnf))]:
        if len(page) + len(e) > 2048: folders.append(page.ljust(2048, b'\0')); page = b''
        page += e
    folders.append(page.ljust(2048, b'\0'))
    root = entry(b'\0', 18, len(folders) * 2048)
    data = {16: b'\1CD001\1' + bytes(149) + root, 22: cnf, **{18 + i: f for i, f in enumerate(folders)}}
    out = b''
    for n in range(24):
        d = data.get(n, b'').ljust(2048, b'\0')
        out += b'\0' + b'\xff' * 10 + b'\0' + bytes([0, 2, n, mode]) + (bytes(8) + d + bytes(280) if mode == 2 else d + bytes(288))
    return out


def cht(*names): return (f'cheats = {len(names)} \n\n' + ''.join(f'cheat{i}_desc = "{n}"\ncheat{i}_code = "800{i:05X}+0001"\ncheat{i}_enable = false \n\n' for i, n in enumerate(names))).encode()


LISTS = {f'{n}.cht': cht(n) for n in (
    'Alpha - One (USA) (GameShark)', 'Alpha - One (USA) (Xploder)', 'Alpha - One (Europe) (Game Buster)',
    'Twin (USA) (GameShark)', 'Twin (USA) (Rev 1) (GameShark)', 'Only Rev (USA) (Rev 1) (GameShark)', 'Bare (USA) (GameShark)',
    'Saga (USA) (Disc 1) (GameShark)', 'Whole (USA) (GameShark)', 'Whole (USA) (Sampler) (GameShark)', 'Mixed (USA) (GameShark)', 'Mixed (USA) (Disc 2) (GameShark)', 'Sides (USA) (Disc 1) (GDI) (GameShark)', 'Sides (USA) (Disc 2) (NOD) (GameShark)',
    'Mine (USA) (GameShark)', 'Changed (USA) (GameShark)', 'Old (USA) (GameShark)', 'Elsewhere (Japan) (GameShark)', "Punct! - What's Up (USA) (GameShark)",
    'Listed (USA) (Disc 1) (GameShark)', 'Broken (USA) (GameShark)', 'Gone (USA) (GameShark)', 'Beta (USA) (Demo) (GameShark)', 'Both (USA) (Disc 1) (GameShark)', 'Both (USA) (Disc 2) (GameShark)', 'Case (USA) (GameShark)', 'Moved (USA) (GameShark)', 'Nocode (USA) (GameShark)', 'Sold (USA, Canada) (GameShark)', 'Two (USA, Canada) (GameShark)', 'Two (USA, Brazil) (GameShark)', 'Pair (USA) (Disc 1) (Rev 1) (GameShark)')}
LISTS['Long (USA) (GameShark).cht'] = cht(*(f'c{i}' for i in range(2401)))


class Server:
    """What the plugin asks of GitHub. Every request is kept."""
    def __init__(self, lists, status=200, sha={}):
        self.asked, self.lists, self.copy, self.fail = [], lists, None, lambda path: None     # copy: the lists at COPY; fail(path): an answer in place of the real one, a number, bytes or 'cut'
        outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                path = urllib.parse.unquote(self.path); outer.asked.append(path); code, body = status, b''
                if code == 200:
                    if path == f'/repos/libretro/libretro-database/git/trees/master:cht/{SOURCE}':
                        body = json.dumps({'truncated': False, 'tree': [{'path': n, 'sha': sha.get(n, git_sha(b)), 'size': len(b)} for n, b in outer.lists.items()] + [{'path': 'README.md', 'sha': '0' * 40}]}).encode()
                    else:
                        body = outer.lists.get(path.removeprefix(f'/libretro/libretro-database/master/cht/{SOURCE}/'))
                        if body is None or 'Gone' in path: code, body = 404, b''
                if outer.copy is not None and path.startswith(COPY):
                    code, body = 200, outer.copy.get(path.removeprefix(COPY + '/'))
                    if path == COPY + '.json': body = json.dumps({'tree': [{'path': n, 'sha': git_sha(b)} for n, b in outer.copy.items()]}).encode()
                    if body is None: code, body = 404, b''
                f = outer.fail(path)
                if f == 'cut': self.close_connection = True; self.connection.shutdown(socket.SHUT_RDWR); return
                if f is not None: code, body = (f, b'') if isinstance(f, int) else (200, f)
                self.send_response(code); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        self.http = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.http.server_port}'
    def close(self): self.http.shutdown(); self.http.server_close()


def game(card, folder, name, boot, cue=None, **kw):
    d = card / GAMES / folder; d.mkdir(parents=True, exist_ok=True)
    (d / f'{name}.bin').write_bytes(disc(boot, **kw))
    (d / f'{name}.cue').write_text(cue or f'FILE "{name}.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n')


def boot(code): return f'cdrom:\\{code[:4]}_{code[5:8]}.{code[8:]};1'


def make_card(card):
    c = card / 'Assets/cheats/common'; (c / 'playstation').mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c); (c / 'NDS.system').write_text('name = Nintendo DS\n')
    for n, code in (('Alpha - One (USA)', 'SLUS-00001'), ('Twin (USA)', 'SLUS-00002'), ('Twin (USA) (Rev 1)', 'SLUS-00002'), ('Only Rev (USA)', 'SLUS-00003'), ('Bare', 'SLUS-00004'),
                    ('Mine (USA)', 'SLUS-00007'), ('Changed (USA)', 'SLUS-00008'), ('Old (USA)', 'SLUS-00009'), ('Elsewhere (Europe)', 'SCES-00010'),
                    ('Gone (USA)', 'SLUS-00012'), ('Broken (USA)', 'SLUS-00013'), ('Beta (USA)', 'SLUS-00014'), ('Long (USA)', 'SLUS-00015'), ('Unknown (USA)', 'SLUS-00016'), ('Sold (USA)', 'SLUS-00017'), ('Two (USA)', 'SLUS-00018')):
        game(card, n, n, boot(code))
    for k, code in ((1, 'SLUS-00020'), (2, 'SLUS-00021')): game(card, f'Saga (USA) (Disc {k})', f'Saga (USA) (Disc {k})', boot(code))
    for t, n in (('Whole', 70), ('Mixed', 72)):
        for k in (1, 2): game(card, t, f'{t} (USA) (Disc {k})', boot(f'SLUS-000{n + k}'))      # a list for the whole game; not where one of its discs has its own
    game(card, 'Sides', 'Sides (USA) (Disc 1) (GDI)', boot('SLUS-00030')); game(card, 'Sides', 'Sides (USA) (Disc 2) (NOD)', boot('SLUS-00031'))
    for k, code in ((1, 'SLUS-00040'), (2, 'SLUS-00041')): game(card, 'Listed', f'Listed (USA) (Disc {k})', boot(code))
    for k, code in ((1, 'SLUS-00050'), (2, 'SLUS-00051')): game(card, 'Both', f'Both (USA) (Disc {k})', boot(code))
    for k, code in ((1, 'SLUS-00060'), (2, 'SLUS-00061')): game(card, 'Pair', f'Pair (USA) (Disc {k})', boot(code))
    game(card, 'Case', 'Case (USA)', boot('SLUS-00052'), cue='FILE "TRACK ONE.BIN" BINARY\n'); (card / GAMES / 'Case/Case (USA).bin').rename(card / GAMES / 'Case/Track one.bin')
    game(card, 'Moved', 'Moved (USA)', boot('SLUS-00053'), cue='FILE "its old name.bin" BINARY\n')
    (card / GAMES / 'Listed/Listed (USA).m3u').write_text('# discs\nListed (USA) (Disc 1).cue\nListed (USA) (Disc 2).cue\n')
    # other ways to write the same: no path before the name, lower case, MODE1, many files in the folder, a cue whose FILE differs in case
    game(card, 'P', 'Punct_ - What_s Up (usa)', 'cdrom:slus_000.11;1', cue='REM x\nfile punct_ - what_s up (usa).BIN binary\n track 01 mode1/2352\n', mode=1, filler=60)
    game(card, 'N', 'Nocode (USA)', None); game(card, 'N', 'Nocode2 (USA)', 'cdrom:\\PSX.EXE;1')
    game(card, 'N', 'Early (Japan)', None); (card / GAMES / 'N/Early (Japan).bin').write_bytes(disc(None, name=b'PSX.EXE;1'))
    (card / GAMES / 'N/Nodisc (USA).cue').write_text('FILE "nothing.bin" BINARY\n')
    (c / 'playstation/Mine (USA) (GameShark) [SLUS-00007].cht').write_text('my own list\n')


GAMES_FILE = 'Assets/cheats/common/games.txt'


def games_listed(files):
    """games.txt has every list there is, the user's too, by the name people see and then by the game's; and that name for each folder without a console file"""
    F = 'Assets/cheats/common/'; lines = files.get(GAMES_FILE, b'').decode().splitlines(); names = dict(l.split('/|') for l in lines if '/|' in l); rest = [l for l in lines if '/|' not in l]
    config = {k.removeprefix(F).removesuffix('.system'): v.decode() for k, v in files.items() if k.endswith('.system')}
    if set(names) != {l.split('/')[0] for l in rest} - set(config) or lines[:len(names)] != [f'{k}/|{v}' for k, v in sorted(names.items())]: return False
    names.update({k: re.search(r'(?m)^name *= *(.*?)\s*$', v)[1] for k, v in config.items() if re.search(r'(?m)^lists *=', v)})
    lists = [p.removeprefix('Assets/cheats/common/') for p in files if p.endswith('.cht') and p.count('/') > 3 and len(p.removeprefix('Assets/cheats/common/').encode()) < 236]
    many = {l for l in files.get(F + 'copies.txt', b'').decode().splitlines() if l[0] not in '+*'}
    return [l.removesuffix('*') for l in rest] == [p + ('|+' if p in many else '|-') for p in sorted(lists, key=lambda p: (names.get(p.split('/')[0], p.split('/')[0]).lower(), p.split('/')[0].lower(), p.rsplit('/', 1)[1].lower(), p))]


def tree(card): return {str(p.relative_to(card)): p.read_bytes() for p in sorted(card.rglob('*')) if p.is_file()}


def run(wasm, card, server, pause=60000, own=None):
    r = subprocess.run([sys.executable, str(PLUGIN / 'host/run_plugin.py'), str(wasm), str(card), *(['--host-folder', str(own)] if own else []), '--host', '127.0.0.1',
                        '--config', f'api={server.url}', '--config', f'raw={server.url}', '--config', f'pause={pause}'], capture_output=True, text=True, timeout=60)
    if r.returncode: raise AssertionError('the plugin failed: ' + (r.stdout + r.stderr))
    return r.stdout


def check(wasm, work, sources=PLUGIN / 'src'):
    bad = []
    def want(what, ok):
        if not ok: bad.append(what)
    card = work / 'card'; make_card(card)
    server = Server(dict(LISTS), sha={'Broken (USA) (GameShark).cht': 'a' * 40}); before = tree(card); L = card / FOLDER
    log = run(wasm, card, server); after = tree(card); report = (L / 'Cheat lists report.txt').read_text()
    want('games counted, no question', '\n  PlayStation: 27 games\n' in log and log.rstrip().endswith('Finished. Put the SD card in the Pocket and start Cheat Manager.'))
    names = {'Alpha - One (USA) (GameShark) [SLUS-00001]': None, 'Alpha - One (USA) (Xploder) [SLUS-00001]': None,
             'Twin (USA) (GameShark) [SLUS-00002]': 'Twin (USA)', 'Twin (USA) (Rev 1) (GameShark) [SLUS-00002]': 'Twin (USA) (Rev 1)',
             'Changed (USA) (GameShark) [SLUS-00008]': None, 'Old (USA) (GameShark) [SLUS-00009]': None, 'Long (USA) (GameShark) [SLUS-00015]': None,
             'Whole (USA) (GameShark) [SLUS-00071]': 'Whole (USA) (Disc 1)', 'Mixed (USA) (Disc 2) (GameShark) [SLUS-00074]': 'Mixed (USA) (Disc 1)',
             'Saga (USA) (Disc 1) (GameShark) [SLUS-00020]': 'Saga (USA) (Disc 1)', 'Listed (USA) (Disc 1) (GameShark) [SLUS-00040]': 'Listed (USA)',
             'Sides (USA) (Disc 1) (GDI) (GameShark) [SLUS-00030]': None, 'Sides (USA) (Disc 2) (NOD) (GameShark) [SLUS-00031]': None}
    names |= {'Both (USA) (Disc 1) (GameShark) [SLUS-00050]': None, 'Both (USA) (Disc 2) (GameShark) [SLUS-00051]': None,
              'Case (USA) (GameShark) [SLUS-00052]': None, 'Moved (USA) (GameShark) [SLUS-00053]': None, 'Sold (USA, Canada) (GameShark) [SLUS-00017]': None}
    # "What_s Up" and "What's Up" are the same words
    names["Punct! - What's Up (USA) (GameShark) [SLUS-00011]"] = None
    new = {Path(p).stem for p in after if p not in before and p.endswith('.cht')}
    want(f'the right lists: too many {sorted(new - set(names))}, missing {sorted(set(names) - new)}', new == set(names))
    for n, g in names.items():
        p = f'{FOLDER}/{n}.cht'
        if p not in after: continue
        src = n.rsplit(' [', 1)[0] + '.cht'; head, body = after[p][:-len(LISTS[src])], after[p][-len(LISTS[src]):]
        lines = head.decode().split('\r\n')
        want(f'{n}: the list itself', body == LISTS[src])
        want(f'{n}: remarks', lines[-1] == '' and all(l.startswith(';') for l in lines[:-1]) and 'CC BY-SA 4.0' in head.decode() and src in head.decode())
        want(f'{n}: which game', [l for l in lines if l.startswith('; game = ')] == ([f'; game = {g}'] if g else []))
    want('nothing else on the card changed', all(after.get(p) == b for p, b in before.items()))
    want('nothing left over', {p for p in after if p not in before and not p.endswith('.cht')} == {f'{FOLDER}/Cheat lists report.txt', GAMES_FILE})
    want(f'the list of games: {after.get(GAMES_FILE)}', games_listed(after))
    def part(title): return report.split(title, 1)[1].split('\n\n', 1)[0] if title in report else ''
    for t, n in (('New lists: 19', 'Alpha'), ('Left alone', 'Mine (USA)'), ('Not placed', 'Only Rev (USA); there is: Only Rev (USA) (Rev 1) (GameShark)'), ('Not placed', 'Bare; there is: Bare (USA)'),
                 ('Not placed', 'Two (USA); there is: Two (USA, Brazil) (GameShark), Two (USA, Canada)'), ('Not placed', 'Beta (USA); there is: Beta (USA) (Demo)'), ('No list found', 'Elsewhere (Europe)'), ('No list found', 'Unknown (USA)'), ('Long lists', '2401 cheats'),
                 ('Failed: 2', 'Gone (USA)'), ('Failed: 2', 'Broken (USA)'), ('Skipped files: 4', 'Nocode (USA).cue: no game code found'), ('Skipped files: 4', 'Nocode2 (USA).cue: no game code found'), ('Skipped files: 4', 'Nodisc (USA)'), ('Skipped files: 4', 'Early (Japan).cue: this disc has no game code')):
        want(f'report: {t} {n}', n in part(t))
    want('what to do next', 'You can add a list of your own' in report and 'HOW-TO-ADD-CHEATS.txt' in report and 'Other version' not in ' '.join(after))
    want('credit in the window', 'libretro-database (CC BY-SA 4.0)' in log)
    want('window: says what it does', '\n\nLooking for games on the SD card ...\n  PlayStation: 27 games\n\nPlayStation: getting cheat lists from' in log)
    want(f'window stays short: {log}', len(log.splitlines()) < 20 and not [k for k in ('Not placed', 'No list found', 'Skipped', 'Left alone', 'Long lists', 'Alpha') if k in log])
    without = sum(int(re.search(k + r'[^:]*: ([0-9]+)', report)[1]) for k in ('Not placed', 'No list found', 'Failed'))       # one line a game here
    want(f'window: the counts: {without} {log}', f"\n  Of 27 games, {27 - without} have a cheat list and {without} don't.\n  New lists: 19\n  Updated lists: 0\n  Already there: {report.split('Left alone', 1)[1].split(': ', 1)[1].split()[0]}\n" in log)
    want('window: what failed', '  Failed: 2\n    Broken (USA)' in log or '  Failed: 2\n    Gone (USA)' in log)
    if bad: server.close(); return bad
    # Again: a changed file stays, an old one of ours is updated, the rest is not even fetched.
    changed = L / 'Changed (USA) (GameShark) [SLUS-00008].cht'; changed.write_bytes(changed.read_bytes().replace(b'false', b'true '))
    was = L / 'Old (USA) (GameShark) [SLUS-00009].cht'; assert b'plugin Update Cheat Files,' in was.read_bytes(); was.write_bytes(was.read_bytes().replace(b'plugin Update Cheat Files,', b'plugin Cheat lists,'))      # placed under its first name
    server.lists['Changed (USA) (GameShark).cht'] = cht('newer'); server.lists['Old (USA) (GameShark).cht'] = cht('newer one'); server.asked.clear(); before = tree(card)
    log = run(wasm, card, server); after = tree(card); fetched = {p.rsplit('/', 1)[1] for p in server.asked if p.endswith('.cht')}
    want('second run: only what is new is fetched', fetched == {'Old (USA) (GameShark).cht', 'Gone (USA) (GameShark).cht', 'Broken (USA) (GameShark).cht'})
    old = f'{FOLDER}/Old (USA) (GameShark) [SLUS-00009].cht'
    want('second run: updated', after[old].endswith(cht('newer one')))
    want('second run: the rest as it was', {p for p in after if after[p] != before.get(p)} == {old, f'{FOLDER}/Cheat lists report.txt'} and set(after) == set(before))
    for name in ('Download game cheats', 'Download Game Cheats', 'Update Game Cheats'):          # and under its later names
        was.write_bytes(was.read_bytes().replace(b'plugin Update Cheat Files,', f'plugin {name},'.encode())); server.lists['Old (USA) (GameShark).cht'] = cht('newest, ' + name); run(wasm, card, server)
        want('a list placed as ' + name + ' is updated', tree(card)[old].endswith(cht('newest, ' + name)))
    # A second version of a game arrives: the list that was for any version is now for one.
    game(card, 'Alpha 2', 'Alpha - One (USA) (Rev 2)', boot('SLUS-00001')); run(wasm, card, server)
    want('a second version arrives', b'; game = Alpha - One (USA)\r\n' in (L / 'Alpha - One (USA) (GameShark) [SLUS-00001].cht').read_bytes())
    # Files get other names: the plugin's own lists go along where only one game can be meant; a changed one is explained.
    def rename(folder, old, new):
        for e in ('.cue', '.bin'): (card / GAMES / folder / (old + e)).rename(card / GAMES / folder / (new + e))
        (card / GAMES / folder / (new + '.cue')).write_text(f'FILE "{new}.bin" BINARY\n')
    rename('Twin (USA) (Rev 1)', 'Twin (USA) (Rev 1)', 'My twin'); (card / GAMES / 'Listed/Listed (USA).m3u').rename(card / GAMES / 'Listed/Pok\u00e9 list v1.1.m3u'); before = tree(card)
    log = run(wasm, card, server); after = tree(card); twin, listed = f'{FOLDER}/Twin (USA) (Rev 1) (GameShark) [SLUS-00002].cht', f'{FOLDER}/Listed (USA) (Disc 1) (GameShark) [SLUS-00040].cht'
    want('renamed: its list goes along', after[twin] == before[twin].replace(b'; game = Twin (USA) (Rev 1)\r\n', b'; game = My twin\r\n') != before[twin])
    want('renamed playlist', after[listed] == before[listed].replace(b'; game = Listed (USA)\r\n', '; game = Pok\u00e9 list v1.1\r\n'.encode()) != before[listed])
    want('renamed: said', 'Now for another file name (open each once' in log and 'now for My twin, no longer for Twin (USA) (Rev 1)' in log)
    want('renamed: the rest as it was', {p for p in after if after[p] != before.get(p)} == {twin, listed, f'{FOLDER}/Cheat lists report.txt'})
    before = tree(card); run(wasm, card, server); after = tree(card); want('renamed: once', all(after[p] == before[p] for p in after if p.endswith('.cht')))
    shutil.move(card / GAMES / 'Twin (USA)', work / 'away'); before = tree(card); run(wasm, card, server); after = tree(card); shutil.move(work / 'away', card / GAMES / 'Twin (USA)')
    want('a game that left the card: its list is not given to one that has its own', all(after[p] == before[p] for p in after if p.endswith('.cht')))
    (card / twin).write_bytes((card / twin).read_bytes().replace(b'false', b'true ')); rename('Twin (USA) (Rev 1)', 'My twin', 'Twin 2'); before = tree(card); log = run(wasm, card, server); after = tree(card)
    want('renamed, a changed list', after[twin] == before[twin] and 'change "; game = My twin" in it to "; game = Twin 2"' in log)
    # The original leaves the card, its Rev 1 stays: the original's list is not for that one.
    shutil.rmtree(card / GAMES / 'Twin (USA) (Rev 1)'); (card / twin).unlink(); game(card, 'T', 'Twin (USA) (Rev 3)', boot('SLUS-00002')); shutil.rmtree(card / GAMES / 'Twin (USA)'); before = tree(card)
    run(wasm, card, server); after = tree(card); want('another version is no new name', all(after[p] == before[p] for p in before if p.endswith('.cht')))
    server.close(); versions_check(want, wasm, work); copies_check(want, wasm, work); letters_check(want, wasm, work)
    open_check(want, wasm, work)
    # The name of a file as the core sums it: the shared examples.
    accents_check(want, wasm, work); others_check(want, wasm, work); known_check(want, wasm, work); dates_check(want, wasm, work, sources); names_check(want, wasm, work)
    copy_check(want, wasm, work)
    carts_check(want, wasm, work); folder_check(want, wasm, work); moves_check(want, wasm, work)
    # The collection has moved: said, and nothing changes.
    server = Server({}, status=404); before = tree(card); log = run(wasm, card, server); server.close()
    want('the collection has moved', 'no longer at the same place' in log and 'keep working' in log and tree(card) == before)
    # GitHub refuses, or there is no connection: nothing changes.
    server = Server({}, status=403); before = tree(card); log = run(wasm, card, server); server.close()
    want('GitHub refuses', 'try again in an hour' in log and tree(card) == before)
    try: run(wasm, card, server); want('no connection', False)
    except AssertionError as e: want('no connection', 'there is no internet connection' in str(e) and tree(card) == before)
    # No Cheat Manager: nothing to do.
    server = Server(dict(LISTS)); (card / 'Assets/cheats/common/playstation.system').unlink(); before = tree(card)
    for text, says in (('name = X\nlists = a/b/c/d\nread = other\ngames = g\nlicence = l\n', 'newer version of this plugin'), ('name = X\nread = cd\nlists = a/b/c/d\n', 'no "games ="'), ('lists = a/b\n', 'not a folder on GitHub')):
        (card / 'Assets/cheats/common/X.system').write_text(text); want(f'console file: {says}', says in run(wasm, card, server))
    (card / 'Assets/cheats/common/X.system').unlink()
    log = run(wasm, card, server); want(f'no core for it: {log}', 'No core on this SD card reads cheats from the Cheats folder.' in log and 'no Cheat Manager on' not in log and {**tree(card), GAMES_FILE: 0} == {**before, GAMES_FILE: 0} and not server.asked)
    shutil.rmtree(card / 'Assets/cheats/common'); before = tree(card)
    log = run(wasm, card, server); want(f'no Cheat Manager: {log}', 'no Cheat Manager on this SD card' in log and 'No core on' not in log and tree(card) == before and not server.asked); server.close()
    return bad



def name_sum(b):
    h = 0
    for c in b: h = (h * 33 + c) & 0xFFFFFFFF
    return h


def letters_check(want, wasm, work):
    """What makes a code no code: a ? among letters (`code = text`), too many of them, and among digits a letter that is none."""
    for how, codes in (('text', full(('Good', 'ABCD-1234'), ('Open', 'ABCD-12?'), ('Open first', '?ABCD'), ('Too long', 'ABCD-12345'))), ('8+4', full(('Good', '80000001+0001'), ('Junk', '8000000ZA+0001'), ('Short', '80000001+01')))):
        card = work / f'letters-{how}'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); (card / 'Assets/cart/common').mkdir(parents=True); (card / 'Assets/cart/common/Cart (USA).car').write_text('x')
        (c / 'Cart.system').write_text(f'name = Cart\nid = filename\ncode = {how}\ngames = Assets/cart/common\nread = name car\nlists = libretro/libretro-database/master/cht/{SOURCE}\nlicence = CC BY-SA 4.0\n')
        s = Server({'Cart (USA).cht': codes}); log = run(wasm, card, s); s.close(); f = c / 'Cart/Cart (USA).cht'; have = re.findall(r'_desc = "(.*)"', f.read_text()) if f.exists() else log
        want(f'letters {how}: {have}', have == ['Good'])


def versions_check(want, wasm, work):
    """A game that shares its code with a Rev 1 gets another file name. Its list goes along when the new name has no region or names another disc: only another version of the game says that it isn't the list's."""
    card = work / 'versions'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c); names = (('Plain (USA)', 'Plain'), ('Odd (USA) (Disc 1)', 'Odd (USA) (Disc 2)'))
    for k, (old, _) in enumerate(names): game(card, old, old, boot(f'SLUS-0080{k}')); game(card, f'{k}', f'{old} (Rev 1)', boot(f'SLUS-0080{k}'))
    server = Server({f'{old} (GameShark).cht': cht(old) for old, _ in names}); run(wasm, card, server)
    for old, new in names:
        d = card / GAMES / old; (d / f'{old}.bin').rename(d / f'{new}.bin'); (d / f'{old}.cue').unlink(); (d / f'{new}.cue').write_text(f'FILE "{new}.bin" BINARY\n')
    log = run(wasm, card, server); server.close()
    for old, new in names: want(f'versions: {new}: {log}', f'now for {new}, no longer for {old}\n' in log)


def copies_check(want, wasm, work):
    """A platform that knows its games by a code, but not the revision: all files with the code share one list, as long as no name or second list says that one of them is another version."""
    card = work / 'copies'; c = card / 'Assets/cheats/common'; L = c / 'playstation'; L.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c); G = card / GAMES
    def put(n, *codes):
        for k, code in enumerate(codes): game(card, n, f'{n} (Disc {k + 1})' if len(codes) > 1 else n, boot(f'SLUS-009{code}'))
        if len(codes) > 1: (G / n / f'{n}.m3u').write_text(''.join(f'{n} (Disc {k + 1}).cue\n' for k in range(len(codes))))
    for n, *codes in (('Cop (USA)', 10), ('Cop hack', 10), ('Cop - Other hack (USA) (En,Fr)', 10), ('Cop (USA) (Beta)', 10), ('Cop hack (Rev 1)', 10), ('Cop (v1.1)', 10), ('Rev (USA)', 11), ('Rev (USA) (Rev 1)', 11), ('Rv (USA)', 12), ('Rv (USA) (Rev 1)', 12), ('Rv hack', 12),
                      ('Dd (USA)', 13, 14), ('Dd hack', 13, 14), ('Ee (USA)', 15, 16), ('Ee hack', 15, 16), ('Ff (USA) (Rev 1)', 17), ('Ff hack (Rev 1)', 17), ('Ff hack', 17), ('Own hack', 18), ('Own hack 2', 18), ('Line hack', 19), ('Line hack 2', 19), ('Gg (USA)', 20, 21), ('Hh (USA) (Disc 1)', 22), ('Ii (USA)', 23, 24), ('Ii hack', 23, 24), ('Jj (USA)', 25, 26)): put(n, *codes)
    (L / 'Own [SLUS-00918].cht').write_bytes(cht('own')); (L / 'Line [SLUS-00919].cht').write_bytes(b'; game = Line\n' + cht('own'))
    names = ('Cop (USA)', 'Rev (USA)', 'Rv (USA)', 'Rv (USA) (Rev 1)', 'Dd (USA) (Disc 1)', 'Dd (USA) (Disc 2)', 'Ee (USA)', 'Ff (USA) (Rev 1)', 'Gg (USA) (Disc 1)', 'Hh (USA) (Disc 1)', 'Ii (USA) (Disc 1)'); server = Server({f'{n} (GameShark).cht': cht(n) for n in names}); log = run(wasm, card, server)
    line = lambda n: (re.findall(rb'; game = (.*)\r', (L / n).read_bytes()) or [b''])[0].decode(); at = lambda n, code: f'{n} (GameShark) [SLUS-009{code}].cht'
    want(f'copies by code: for one file: {log}', [line(at(n, k)) for n, k in (('Cop (USA)', 10), ('Rev (USA)', 11), ('Rv (USA)', 12), ('Rv (USA) (Rev 1)', 12), ('Dd (USA) (Disc 1)', 13), ('Dd (USA) (Disc 2)', 14), ('Ee (USA)', 15), ('Ff (USA) (Rev 1)', 17))] == ['', 'Rev (USA)', 'Rv (USA)', 'Rv (USA) (Rev 1)', 'Dd (USA)', 'Dd (USA)', '', ''])
    group = lambda n, *f: f'playstation/{n}\n' + ''.join(f'{x}\n' for x in f); many = c / 'copies.txt'; got = many.read_text() if many.exists() else ''
    whole = group(at('Cop (USA)', 10), '+Cop (USA)', '+Cop - Other hack (USA) (En,Fr)', '+Cop hack') + group(at('Ee (USA)', 15), '*Ee (USA)', '*Ee hack') + group(at('Ff (USA) (Rev 1)', 17), '+Ff (USA) (Rev 1)', '+Ff hack (Rev 1)') + group(at('Ii (USA) (Disc 1)', 23), '*Ii (USA)', '*Ii hack') + group('Own [SLUS-00918].cht', '+Own hack', '+Own hack 2')
    want(f'copies by code: {got}', got == whole); marks = (c / 'games.txt').read_text(); want(f'copies by code: marks {marks}', marks.count('|+') == 5)
    want(f'the disc in a name: {marks}', [l.split('/')[1].split(' (GameS')[0] + l.rsplit('|', 1)[1] for l in marks.splitlines() if ' (Disc ' in l] == ['Dd (USA) (Disc 1)-', 'Dd (USA) (Disc 2)-', 'Gg (USA) (Disc 1)-*', 'Hh (USA) (Disc 1)-', 'Ii (USA) (Disc 1)+*'] and marks.count('*') == 2)
    want(f'copies by code: counted {log}', 'Of 27 games, 17 have a cheat list and 10 don' in log)
    kept = lambda: {k: v for k, v in tree(card).items() if str(k).endswith(('.cht', 'games.txt', 'copies.txt'))}; before = kept(); run(wasm, card, server); want('copies by code: again, nothing changes', kept() == before and len(before) > 10)
    # the hacks go: the list is for the one that stays, without a line. A list from before, for one file, becomes one for all.
    for n in ('Cop hack', 'Cop - Other hack (USA) (En,Fr)', 'Cop (USA) (Beta)', 'Cop hack (Rev 1)', 'Cop (v1.1)', 'Ee hack'): (G / n).rename(work / n)
    run(wasm, card, server); want(f'copies by code: one left', [line(at('Cop (USA)', 10)), line(at('Ee (USA)', 15))] == ['', 'Ee (USA)'] and 'Cop' not in many.read_text() and 'Ee' not in many.read_text())
    for n in ('Cop hack', 'Ee hack'): (work / n).rename(G / n)
    log = run(wasm, card, server); server.close(); want(f'copies by code: back: {log}', line(at('Ee (USA)', 15)) == '' and '*Ee hack\n' in many.read_text() and '+Cop hack\n' in many.read_text() and 'now for every version' in log)


def open_check(want, wasm, work):
    """Cheats that can't be switched on are left out: a value to fill in, or a code the core doesn't have. Long lists."""
    card = work / 'open'; c = card / 'Assets/cheats/common'; L = c / 'playstation'; c.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c)
    for i, n in enumerate(('Mix', 'Only', 'Few', 'Many', 'Codes', 'Mine', 'Kind', 'Names', 'Over')): game(card, n, f'{n} (USA)', boot(f'SLUS-0060{i}'))
    row = lambda i, n, *codes: f'cheat{i}_desc = "{n}"\n' + ''.join(f'cheat{i}_code = "{x}"\n' for x in codes) + f'cheat{i}_enable = false \n\n'
    mix = 'cheats = 10 \n\n' + row(0, 'A heading') + row(1, 'One', '80000001+0001') + row(2, 'Value', '300C1234+00??') + row(3, 'Two (????)', '80000002+0002+80000004+0002') + row(4, 'Later', '80000006 XXXX', '80000008+0001') + row(5, 'Joker', 'D0000000+____+80000009+0001') + row(6, 'Kind', '80000001+0001+C2000001+0001') + row(7, 'Short', '8000000A+00') + row(8, 'Long', '+'.join(['80000001+0001'] * 31)) + row(9, 'Last', '8000000A+0001')
    left = 'cheats = 4\n\n' + row(0, 'A heading') + row(1, 'One', '80000001+0001') + row(2, 'Two (????)', '80000002+0002+80000004+0002') + row(3, 'Last', '8000000A+0001')
    lists = {'Mix': mix.encode(), 'Only': full(('A', '80000001+????'), ('B', '80000002+00?0')), 'Few': cht(*(f'c{i}' for i in range(2402))), 'Many': cht(*(f'c{i}' for i in range(2430))), 'Kind': full(('A', 'C2000001+0001')),
             'Codes': full(*((f'c{i:04d}', '+'.join(['80000001+0001'] * 30)) for i in range(536)), ('c0536', '+'.join(['80000001+0001'] * 15)), ('fits it 9', '+'.join(['80000001+0001'] * 13)), ('over', '80000001+0001'), ('and this', '80000001+0001')), 'Mine': mix.encode(), 'Names': cht(*(f'{i:04d} ' + 'long name ' * 7 for i in range(2400))), 'Over': full(*((f'c{i:04d}', '+'.join(['80000001+0001'] * 30)) for i in range(536)), ('c0536', '+'.join(['80000001+0001'] * 15)), ('too much', '+'.join(['80000001+0001'] * 14)))}      # Names: 33 letters each, all fit
    lists = {f'{k} (USA) (GameShark).cht': v for k, v in lists.items()}; server = Server(lists); at = lambda n, i: L / f'{n} (USA) (GameShark) [SLUS-0060{i}].cht'
    (L / 'Sub').mkdir(parents=True); (c / 'NDS').mkdir(); at('Mine', 5).write_bytes(full(('My own', '80000001+00??'))); (L / 'Sub/a \u00e9.cht').write_text('x\n'); (L / 'Sub' / ('y' * 220 + '.cht')).write_text('x\n'); (c / 'NDS/Z.cht').write_text('x\n'); (c / 'How to add cheats.cht').write_text('x'); own = at('Mine', 5).read_bytes(); log = run(wasm, card, server); report = (L / 'Cheat lists report.txt').read_text()
    want('games.txt: folders, other consoles, no long paths', games_listed(tree(card)) and '\u00e9' in (c / 'games.txt').read_text(encoding='utf-8') and 'NDS/Z.cht|-\nplay' in (c / 'games.txt').read_text(encoding='utf-8') and 'yy' not in (c / 'games.txt').read_text(encoding='utf-8'))
    got = at('Mix', 0).read_bytes() if at('Mix', 0).exists() else b''; head = got.split(b'cheats =')[0].decode()
    want(f'left out: {got.decode()}', got[len(head):] == left.encode()); want(f'left out: said in the list: {head}', "Left out: 6 that can't be switched on" in head and 'add a list of your own: HOW-TO-ADD-CHEATS.txt' in head and 'CC BY-SA 4.0' in head and all(l.startswith(';') for l in head.split('\r\n')[:-1]) and len(head.splitlines()) == 2)
    none = report.split('No list placed', 1)[-1].split('\n\n')[0]; want(f'nothing left, no list: {none}', not at('Only', 1).exists() and not at('Kind', 6).exists() and [l.strip() for l in none.splitlines()[1:]] == ['Kind (USA) (GameShark) [SLUS-00606].cht: 1', 'Only (USA) (GameShark) [SLUS-00601].cht: 2'])
    want('left out: counted', 'Mix (USA) (GameShark) [SLUS-00600].cht: 6, 3 placed' in report); want('my own list stays', at('Mine', 5).read_bytes() == own and 'Mine' in report.split('Left alone', 1)[-1])
    long = report.split('Long lists: 4', 1)[-1]; want(f'long lists: {long}', 'Long lists: 4' in report and '538 cheats, the Cheat Manager shows the first 537. Not shown: too much\n' in long and 'the first 2400. Not shown: c2400, c2401\n' in long and 'the first 2400. Not shown: the last 30, from "c2400" on\n' in long and '540 cheats, the Cheat Manager shows the first 538. Not shown: over, and this\n' in long)
    before = tree(card); server.asked.clear(); run(wasm, card, server); after = tree(card); want('left out: again, nothing new', all(after[p] == before[p] for p in after if p.endswith(('.cht', 'games.txt'))) and not [x for x in server.asked if 'Mix' in x])
    game(card, 'Mix2', 'Mix (USA) (Rev 1)', boot('SLUS-00600')); run(wasm, card, server); want('left out: for one of two games', b'\r\n; game = Mix (USA)\r\ncheats = 4\n' in at('Mix', 0).read_bytes())
    # a list of the version before, with everything in it: cut now
    text = lists['Few (USA) (GameShark).cht'] + row(9, 'Fill', '80000001+????').encode(); server.lists['Few (USA) (GameShark).cht'] = text; run(wasm, card, server); f = at('Few', 2); head = b'; Placed by the plugin Update Cheat Files, ' + git_sha(text).encode() + b'\r\n; From libretro-database, cht/Sony - PlayStation/Few (USA) (GameShark).cht, CC BY-SA 4.0'
    want('left out: also from an updated list', b'????' not in f.read_bytes())
    at('Mine', 5).unlink(); L.joinpath('Sub/a \u00e9.cht').unlink(); run(wasm, card, server); want('games.txt: follows what is there', games_listed(tree(card)) and 'Mine' in (c / 'games.txt').read_text())
    server.close()
    # A slow card: every wait has a line
    card = work / 'slow'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); [shutil.copy(PLUGIN.parent / f'consoles/{n}', c) for n in ('playstation.system',)]; game(card, 'One', 'One (USA)', boot('SLUS-00900')); game(card, 'Two', 'Two (USA)', boot('SLUS-00901'))
    server = Server({}); server.lists['X (USA) (GameShark).cht'] = cht('x'); log = run(wasm, card, server, 0); server.close()
    want(f'slow card: {log}', all(f'\n  {x}\n' in log for x in ("still looking, 1 games and playlists so far", "still looking, 2 games and playlists so far", "reading the games' codes: 0 of 2", "reading the games' codes: 1 of 2", '0 of 2 games checked', '1 of 2 games checked')))
    # Lists of an earlier version, with everything in them: one that has nothing to switch on is left out of games.txt and stays on the card, one that somebody changed is listed
    card = work / 'unused'; c = card / 'Assets/cheats/common'; L = c / 'playstation'; L.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c)
    for i, n in enumerate(('Dead', 'Part', 'Edited', 'Mine')): game(card, n, f'{n} (USA)', boot(f'SLUS-0080{i}'))
    dead, part = full(('A', '80000001+????'), ('B', 'C2000001+0001')), full(('A', '80000001+????'), ('B', '80000001+0001')); at = lambda n, i: L / f'{n} (USA) (GameShark) [SLUS-0080{i}].cht'
    old = lambda b: b'; Placed by the plugin Cheat lists, ' + git_sha(b).encode() + b'\r\n; From libretro-database, x, CC BY-SA 4.0.\r\n' + b
    at('Dead', 0).write_bytes(old(dead)); at('Part', 1).write_bytes(old(part)); at('Edited', 2).write_bytes(old(dead) + b'# my note\n'); at('Mine', 3).write_bytes(dead)
    server = Server({f'{n} (USA) (GameShark).cht': b for n, b in (('Dead', dead), ('Edited', dead), ('Mine', dead))}); run(wasm, card, server); before = {n: at(n, i).read_bytes() for i, n in enumerate(('Dead', 'Part', 'Edited', 'Mine'))}
    listed = lambda: [l.split('/')[1].split(' (')[0] for l in (c / 'games.txt').read_text().split('\n') if l]
    want(f'unused: not in games.txt, the others are: {listed()}', listed() == ['Edited', 'Mine', 'Part']); want('unused: the files stay', before['Dead'] == old(dead) and before['Edited'].endswith(b'# my note\n') and before['Mine'] == dead)
    for i, n in ((1, 'Part'), (2, 'Edited'), (3, 'Mine')): at(n, i).unlink()
    run(wasm, card, server); server.close(); want('unused: the last ones went', at('Dead', 0).exists() and listed() == [])
    # A disc whose list doesn't name the languages, one without English, and one that was pressed in another way. A console whose own file says where its games are is not one without a core
    game(card, 'Tongue', 'Tongue (Europe) (En,Fr)', boot('SLES-00809')); game(card, 'Langue', 'Langue (Europe) (Fr,De)', boot('SLES-00810')); game(card, 'Pressed', 'Pressed (Europe) (En,Fr) (EDC)', boot('SLES-00811')); f = PLUGIN.parent / 'consoles/drafts/Nintendo 64.system'; (c / f.name).write_text(re.sub('(?m)^games .*', 'games = Assets/elsewhere/common', f.read_text())); z = card / 'Assets/n64/common/A.z64'; z.parent.mkdir(parents=True); z.write_bytes(b'x')
    server = Server({f'{n} (Europe) (GameShark).cht': dead.replace(b'????', b'0001') for n in ('Tongue', 'Langue', 'Pressed')}); log = run(wasm, card, server); server.close(); want('a disc and its languages', len(list(L.glob('Tongue*'))) == 1 and len(list(L.glob('Pressed*'))) == 1 and not list(L.glob('Langue*')) and 'there is: Langue (Europe) (GameShark)' in (L / 'Cheat lists report.txt').read_text())
    want('a console with a file of its own is not skipped', 'Nintendo 64: 0 games' in log and 'Nintendo 64: 1 game skipped' not in log)


def copy_check(want, wasm, work):
    """`backup` in the console file: a copy of the collection, used where the collection can't be. What is on the card is never made older, shorter or taken away."""
    INDEX = f'/repos/libretro/libretro-database/git/trees/master:cht/{SOURCE}'; MAIN = f'/libretro/libretro-database/master/cht/{SOURCE}/'; L = lambda c: c / FOLDER
    lists = {f'{n} (USA) (GameShark).cht': cht(n + ' new') for n in ('One', 'Two', 'Three', 'Own')}; copy = {n: cht(n[:5] + ' old') for n in lists} | {'Extra (USA) (GameShark).cht': cht('extra')}
    copy['Three (USA) (GameShark).cht'] = lists['Three (USA) (GameShark).cht']                      # the same in both
    at = {n: f'{FOLDER}/{n} (USA) (GameShark) [SLUS-0070{i}].cht' for i, n in enumerate(('One', 'Two', 'Three', 'Own', 'Extra'))}; file = lambda n: f'{n} (USA) (GameShark).cht'
    base = work / 'copy-0'; c = base / 'Assets/cheats/common'; (c / 'playstation').mkdir(parents=True)
    text = re.sub(r'(?m)^backup .*\n', '', (PLUGIN.parent / 'consoles/playstation.system').read_text()); (c / 'playstation.system').write_text(text + 'backup = ' + COPY[1:] + '\n')
    for i, n in enumerate(at): game(base, n, f'{n} (USA)', boot(f'SLUS-0070{i}'))
    (base / at['Own']).write_text('my own\n'); number = [0]
    def fresh(of=base): number[0] += 1; d = work / f'copy-{number[0]}'; shutil.copytree(of, d); return d
    def go(card, fail=lambda p: None, copy_=copy, lists_=lists):
        s = Server(dict(lists_)); s.copy, s.fail = copy_, fail; log = run(wasm, card, s); s.close(); report = L(card) / 'Cheat lists report.txt'
        assert not [p for p in tree(card) if p.endswith('.part')]; return log, s.asked, report.read_text() if report.exists() else '', tree(card)
    is_ = lambda after, n, b: after.get(at[n], b'').endswith(b) and git_sha(b) in after.get(at[n], b'').decode()
    # Nothing is wrong: the copy isn't asked, also not for a list only it has.
    full = fresh(); log, asked, report, after = go(full); want('copy: not asked without need', not [a for a in asked if a.startswith(COPY)] and at['Extra'] not in after and all(is_(after, n, lists[file(n)]) for n in ('One', 'Two', 'Three')) and 'copy' not in report)
    # The index can't be had: everything comes from the copy, and it says so.
    for what, fail, says in (('gone', 404, 'no longer at the same place'), ('refuses', 403, 'no more requests'), ('refuses, 429', 429, 'no more requests'), ('error', 500, 'error 500'), ('damaged', b'{"tree": [{"pa', 'could not be read'), ('not an index', b'<html>', 'could not be read'),
                             ('a part', json.dumps({'truncated': True, 'tree': [{'path': n, 'sha': git_sha(b)} for n, b in lists.items()]}).encode(), 'only a part'), ('empty', b'{"tree": []}', 'no longer at the same place')):
        card = fresh(); log, asked, report, after = go(card, lambda p: fail if p == INDEX else None)
        want(f'copy: index {what}: placed', all(is_(after, n, copy[file(n)]) for n in ('One', 'Two', 'Three', 'Extra')) and after[at['Own']] == b'my own\n' and not [a for a in asked if a.startswith(MAIN)])
        want(f'copy: index {what}: said {log}', all(says in x and 'the copy at github.com/me/copy' in x and 'libretro-database, CC BY-SA' in report for x in (log, report)) and 'Finished.' in log)
    # ... then the collection is back: its newer lists come.
    log, asked, report, after = go(card); want('copy: the collection is back', all(is_(after, n, lists[file(n)]) for n in ('One', 'Two', 'Three')) and after[at['Extra']].endswith(copy[file('Extra')]) and 'copy at' not in report)
    # Lists are there already: the copy's are older, so none changes; a new game gets its list.
    before = tree(full); game(full, 'Again', 'One (USA) (Again)', boot('SLUS-00700')); log, asked, report, after = go(full, lambda p: 403 if p == INDEX else None)
    want('copy: nothing on the card gets older', all(after[p] == before[p] for p in before if p.endswith('.cht')) and is_(after, 'Extra', copy[file('Extra')]) and 'stay as they are' in report)
    # Single lists: gone, damaged, refused. The copy's come where there is none.
    card = fresh(); log, asked, report, after = go(card, lambda p: 404 if p == MAIN + file('Two') else b'half a li' if p == MAIN + file('Three') else None)
    want('copy: two lists fail', is_(after, 'One', lists[file('One')]) and is_(after, 'Two', copy[file('Two')]) and is_(after, 'Three', copy[file('Three')]) and at['Extra'] not in after and 'did not give 2 of them' in report and 'did not give 2 of them' in log and 'Failed' not in report)
    card = fresh(); log, asked, report, after = go(card, lambda p: 403 if p.startswith(MAIN) else None)
    want('copy: refused halfway, asked once', all(is_(after, n, copy[file(n)]) for n in ('One', 'Two', 'Three')) and len([a for a in asked if a.startswith(MAIN)]) == 1)
    before = tree(card); log, asked, report, after = go(card, lambda p: 500 if p.startswith(MAIN) else None)
    want('copy: no newer list to be had, the old one stays', all(after[p] == before[p] for p in before if p.endswith('.cht')) and 'Failed: 2' in report and 'The one on the card stays' in report)
    # Both can't be had: no list changes; games.txt still says what is there.
    for what, fail, copy_, says in (('gone', lambda p: 404, copy, 'it is not there'), ('refuse', lambda p: 403, copy, 'no more requests'), ('damaged', lambda p: b'{', copy, 'could not be read'), ('no copy yet', lambda p: 404 if p == INDEX else None, None, 'it is not there')):
        for card in (fresh(), fresh(full)):
            before = tree(card); log, asked, report, after = go(card, fail, copy_); want(f'copy: both {what}: {log}', {p: b for p, b in after.items() if p != GAMES_FILE} == {p: b for p, b in before.items() if p != GAMES_FILE} and games_listed(after) and "the copy can't be used either" in log and says in log and 'keep working' in log and 'Finished' not in log)
    card = fresh(); log, asked, report, after = go(card, lambda p: 404 if p == INDEX else b'half' if p.endswith('.cht') else None); want('copy: its lists are damaged', not [n for n in ('One', 'Two', 'Three', 'Extra') if at[n] in after] and 'Failed: 4' in report)
    # The connection breaks: at the start nothing has changed, halfway every list is whole. The next run does the rest.
    for of in (base, full):
        for where in (INDEX, MAIN + file('Two'), COPY + '.json'):
            card = fresh(of); before = tree(card); s = Server({n: b + b'# newer\n' for n, b in lists.items()}); s.copy = copy; s.fail = lambda p: 'cut' if p == where else 500 if where[:3] == '/me' and p == INDEX else None
            try: run(wasm, card, s); want('copy: a cut connection was not noticed', False)
            except AssertionError as e: want('copy: cut: said', 'there is no internet connection' in str(e))
            s.close(); after = tree(card); new = [p for p in after if after[p] != before.get(p)]
            want(f'copy: cut at {where}: {new}', set(before) <= set(after) and all(p.endswith('.cht') and after[p].endswith(b'# newer\n') and git_sha(after[p][after[p].index(b'cheats ='):]) in after[p].decode() for p in new) and (new or not where.startswith(MAIN)) and (not new or where.startswith(MAIN)))
            log, asked, report, after = go(card); want('copy: after a cut', all(is_(after, n, lists[file(n)]) for n in ('One', 'Two', 'Three')))
    # A console whose lists go by the game's file name.
    card = work / 'copy-name'; c = card / 'Assets/cheats/common'; (c / 'Cart').mkdir(parents=True); (card / 'Assets/cart/common').mkdir(parents=True); (card / 'Assets/cart/common/Cart (USA).car').write_text('x'); own = c / 'Cart/Cart (USA).cht'
    (c / 'Cart.system').write_text(f'name = Cart\nid = filename\ncode = 8+4\ngames = Assets/cart/common\nread = name car\nlists = libretro/libretro-database/master/cht/{SOURCE}\nlicence = CC BY-SA 4.0\nbackup = {COPY[1:]}\n')
    old, new = {'Cart (USA).cht': cht('older')}, {'Cart (USA).cht': cht('newer')}; go(card, lambda p: 404 if p == INDEX else None, old, new); want('copy: by name, placed', b'"older"' in own.read_bytes())
    go(card, lambda p: None, old, new); was = own.read_bytes(); want('copy: by name, updated', b'"newer"' in was); go(card, lambda p: 404 if p == INDEX else None, old, new); want('copy: by name, not older', own.read_bytes() == was)
    own.unlink(); go(card, lambda p: 500 if p.startswith(MAIN) else None, old, new); report = (c / 'Cart/Cheat lists report.txt').read_text(); want('copy: by name, one list', b'"older"' in own.read_bytes() and 'did not give 1 of them' in report)

    # Without `backup`: the copy in the plugin's own repository, for every platform with a console file; one that isn't in it is said and holds up no other.
    card = work / 'copy-own'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); OWN = '/GuardianSoul/openfpga-CheatManager-plugin/main/backup/libretro/libretro-database/'; want_, serve = set(), {}
    game(card, 'One', 'One (USA)', boot('SLUS-00700'))
    for f in [PLUGIN.parent / 'consoles/playstation.system', *sorted((PLUGIN.parent / 'consoles/drafts').glob('*.system'))]:
        conf = {k.strip(): v.strip() for k, _, v in (l.partition('=') for l in f.read_text(encoding='utf-8').splitlines() if l[:1] not in '#;')}; how = conf.get('read', '').split()
        if 'lists' not in conf or not (f.stem == 'playstation' or how[0] == 'name'): continue
        shutil.copy(f, c); folder = conf['lists'].split('/', 3)[3]; want_.add(folder); name = 'One (USA) (GameShark).cht' if f.stem == 'playstation' else 'One (USA).cht'
        if how[0] == 'name': g = card / conf['games'].split(',')[0].strip() / f'One (USA).{how[1]}'; g.parent.mkdir(parents=True, exist_ok=True); g.write_bytes(b'x')
        if f.stem != 'NES': serve |= {f'{OWN}{folder}.json': json.dumps({'tree': [{'path': name, 'sha': git_sha(cht('own copy'))}]}).encode(), f'{OWN}{folder}/{name}': cht('own copy')}
    s = Server({}, status=404); s.fail = serve.get; log = run(wasm, card, s); s.close(); lists_asked = {a for a in s.asked if a.startswith(OWN)}
    want(f'own copy: {len(want_)} platforms, asked {sorted(lists_asked)}', len(want_) > 9 and lists_asked == set(serve) | {f'{OWN}Nintendo - Nintendo Entertainment System.json'.replace(OWN, OWN + 'cht/')})
    want('own copy: placed', (c / 'playstation/One (USA) (GameShark) [SLUS-00700].cht').is_file() and (c / 'playstation/One (USA) (GameShark) [SLUS-00700].cht').read_bytes().endswith(cht('own copy')))
    want(f'own copy: one is not there: {log}', log.count("the copy can't be used either: it is not there") == 1 and log.count(' have a cheat list and ') == len(want_) - 1)


def names_check(want, wasm, work):
    """docs/name-check.tsv: the plugin writes the name whose sum the core and the Cheat Manager make."""
    card = work / 'names'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c); lists, sums = {}, {}
    for i, l in enumerate((PLUGIN.parent / 'docs/name-check.tsv').read_text(encoding='utf-8').splitlines()):
        if l[0] == '#': continue
        h, f = l.split('\t'); file = f.rsplit('/', 1)[-1]
        if not file.lower().endswith(('.cue', '.m3u')) or file[0] == '.': continue
        d = card / GAMES / str(i); d.mkdir(parents=True)                       # two discs, a list for the first: the list then names its game
        for k in (1, 2): (d / f'G{i} (USA) (Disc {k}).bin').write_bytes(disc(boot(f'SLUS-9{i:02}0{k}'))); (d / f'G{i} (USA) (Disc {k}).cue').write_text(f'FILE "G{i} (USA) (Disc {k}).bin" BINARY\n')
        (d / (file.rsplit('.', 1)[0] + '.m3u')).write_text(f'G{i} (USA) (Disc 1).cue\nG{i} (USA) (Disc 2).cue\n'); lists[f'G{i} (USA) (Disc 1) (GameShark).cht'] = cht('x'); sums[f'G{i} '] = int(h, 16)
    server = Server(lists); run(wasm, card, server); server.close(); got = {}
    for p in (c / 'playstation').glob('*.cht'): got[p.name.split('(')[0]] = name_sum(p.read_bytes().split(b'; game = ')[1].split(b'\r\n')[0])
    want(f'the shared names: {got} for {sums}', got == sums and len(sums) > 5)


def accents_check(want, wasm, work):
    """A file with accents and a list without, or the other way round. The list gets the file's own name, byte for byte: the core looks for that. Without the accent it is still another version, or another game."""
    card = work / 'accents'; (card / 'Assets/cheats/common').mkdir(parents=True); cores(card, a_Plus=(['gbc'], 1, 0)); g = card / 'Assets/gbc/common'; g.mkdir(parents=True)
    names = ['Lap (USA)', 'Yellow (USA) (CGB+SGB Enhanced)', 'Pok\u00e9mon - Crystal Version (USA)', 'Poke\u0301mon - Gold Version (USA)', 'Ast\u00c9rix (Europe)', 'Einhander (Japan)', 'Stra\u00dfe (Germany)', 'P\u00e4kmon (USA)', '\u5e74\u7269 (Japan)']
    for n in names: (g / f'{n}.gbc').write_bytes(b'x')
    code = lambda n: full((n, '010CAAC7')); s = Folders({'cht/Nintendo - Game Boy Color': {f'{n}.cht': code(n) for n in ('Yellow (USA) (GBC,SGB Enhanced)', 'Yellow (USA) (GameShark)', 'Lap (Japan, USA)', 'Lap (USA, Japan) (GameShark)', 'Pokemon - Crystal Version (USA)', 'Pokemon - Gold Version (USA)', 'Asterix (Europe)', 'Einh\u00e4nder (Japan)', 'Strasse (Germany)', 'Pokmon (USA)', '\u5e74 (Japan)')}})
    log = run(wasm, card, s); s.close(); got = sorted(p.name[:-4] for p in (card / 'Assets/cheats/common/gbc').glob('*.cht')); want(f'accents: {got} {log[-300:] if not got else ""}', got == sorted(names[:7]))
    listed = (card / GAMES_FILE).read_text(encoding='utf-8') if (card / GAMES_FILE).exists() else ''; want('accents: in games.txt with their own names', all(f'gbc/{n}.cht|' in listed for n in names[:7]))


# a game and the lists there are, each with a cheat for memory and one for the program; what its list then holds: both, only memory ('M'), or no list ('')
OTHERS = [('Ver (USA) (Rev 1)', ['Ver (USA)'], 'M'), ('Back (USA)', ['Back (USA) (Rev 1)', 'Back (USA) (Rev 2)'], 'M'), ('Own (USA) (Rev 1)', ['Own (USA)', 'Own (USA) (Rev 1)'], 'MP'), ('Far (USA) (Rev 1)', ['Far (Japan)'], ''),
          ('Beta (USA) (Rev 1)', ['Beta (USA) (Beta)'], ''), ('Tongue (Europe) (En,Fr) (Rev 1)', ['Tongue (Europe)'], 'M'), ('Langue (Europe) (Fr,De) (Rev 1)', ['Langue (Europe)'], ''),
          ('Bomberman GB 3 (Japan)', ['Bomber Man GB 3 (Japan)'], 'MP'), ('Christmas Carol, A (USA)', ['A Christmas Carol (USA)'], 'MP'), ('Dragon III (USA)', ['Dragon I _ II (USA)'], ''), ('Lost World, The - Park (USA)', ['Park - The Lost World (USA)'], ''),
          ("Hammerin' Harry (Europe)", ["Hammerin' Harry - Ghost Building Company (Europe)"], 'MP'), ("Lock n' Chase (USA)", ["Lock n' Chase - Lock 'n' Chase (World)"], ''), ('Star Hawk (USA)', ['Starhawk (USA)', 'Sta Rhawk (Japan)'], 'MP'), ('Dual (Europe) (En,Fr)', ['Dual (Europe)', 'Dual (Europe) (En,Es)'], ''),
          ('Water World (USA)', ['Water World (USA) (Beta)', 'Waterworld (USA)'], ''), ('Two Way (USA)', ['Twoway (USA)', 'T Woway (USA)'], ''), ('Harry (USA)', ['Harry - The Second (USA)'], '')]


def others_check(want, wasm, work):
    """Lists for another revision, which on the Game Boy keep the cheats that change memory, and lists under a title written in another way or since renamed."""
    for how in ('gbc', 'NES'):
        card = work / f'others-{how}'; (card / 'Assets/cheats/common').mkdir(parents=True); cores(card, a_Plus=([how.lower()], 1, 0)); f = card / 'Cores/a.Plus/data.json'; f.write_text(f.read_text().replace('gbc', how.lower())); g = card / f'Assets/{how.lower()}/common'; g.mkdir(parents=True)
        for n, _, _ in OTHERS: (g / f'{n}.{how.lower()}').write_bytes(b'x')
        body = full(('Memory', '010CAAC7'), ('Program', '010CAA47'), ('Genie', '010-2AE-E6E'), ('Both', '010CAAC7+010CAA47')) if how == 'gbc' else full(('Memory', '0075:09'), ('Program', 'SXIOPO'), ('Eight', '010CAAC7'))
        served = {f'{l}.cht': body.replace(b'Memory', b'Memory ' + (re.findall(r'Rev \d', l) or ['first'])[0].encode()) for _, ls, _ in OTHERS for l in ls}
        s = Folders({f"cht/Nintendo - {'Game Boy Color' if how == 'gbc' else 'Nintendo Entertainment System'}": served}); log = run(wasm, card, s); s.close(); d = card / f'Assets/cheats/common/{how.lower()}'; got = {p.name[:-4]: re.findall(r'_desc = "(.*?)"', p.read_text()) for p in d.glob('*.cht')}; note = (d / 'Cheat lists report.txt').read_text()
        if how == 'NES': want(f'another revision: not where the program and memory move, {sorted(got)}', sorted(got) == sorted(n for n, _, k in OTHERS if k == 'MP')); continue
        want(f'others: {got} {log[-300:] if not got else ""}', {n: len(v) for n, v in got.items()} == {n: 1 if k == 'M' else 4 for n, _, k in OTHERS if k})
        want(f'another revision: the last one, {got.get("Back (USA)")}', got.get('Back (USA)') == ['Memory Rev 2']); want('another revision: in the report', 'Ver (USA) (Rev 1).cht: 1 of 4' in note and 'Own (USA) (Rev 1).cht: ' not in note)
        # Run again: nothing is fetched and no file is written, not even the reports
        when = lambda: {str(p): p.stat().st_mtime_ns for p in (card / 'Assets').rglob('*') if p.is_file()}
        s = Folders({'cht/Nintendo - Game Boy Color': served}); run(wasm, card, s); old = when(); s.asked.clear(); run(wasm, card, s); s.close(); want(f'nothing to do: nothing written or fetched, {s.asked}', when() == old and not [a for a in s.asked if a.endswith('.cht')])
        s = Folders({'cht/Nintendo - Game Boy Color': {'Ver (USA).cht': full(('Program', '010CAA47'))}}); (d / 'Ver (USA) (Rev 1).cht').unlink(); run(wasm, card, s); s.close(); want('another revision: nothing for memory', not (d / 'Ver (USA) (Rev 1).cht').exists() and 'Ver (USA) (Rev 1); there is: Ver (USA)' in (d / 'Cheat lists report.txt').read_text())


def known_check(want, wasm, work):
    """Codes of games on CD from the run before are used while a game's files keep their size, and only then; a cartridge is always read. What a game's file says is changed behind the plugin's back to see which it took."""
    card = work / 'known'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); own = work / 'own'; own.mkdir(); [shutil.copy(PLUGIN.parent / 'consoles' / f, c) for f in ('playstation.system', 'drafts/nds.system')]
    roms = card / 'Assets/nds/common'; roms.mkdir(parents=True); rom = roms / 'Cart (USA).nds'; cue = card / GAMES / 'Cd/Cd (USA).cue'; image = cue.with_suffix('.bin'); other = cue.with_name('other.bin')
    def cart(code): rom.write_bytes(bytes(12) + code + bytes(48))
    def quietly(files, do):
        old = [(f, f.stat()) for f in files]; do(); [os.utime(f, ns=(s.st_atime_ns, s.st_mtime_ns)) for f, s in old]
    game(card, 'Cd', 'Cd (USA)', boot('SLUS-00001')); cart(b'AAAE'); none = roms / 'None (USA).nds'; none.write_bytes(bytes(64)); (roms / 'Short (USA).nds').write_bytes(b'x'); game(card, 'Plain', 'Plain (USA)', 'cdrom:\\PSX.EXE;1'); game(card, 'Early', 'Early (USA)', None); early = card / GAMES / 'Early/Early (USA).bin'; early.write_bytes(disc(None, name=b'PSX.EXE;1')); plain = card / GAMES / 'Plain/Plain (USA).bin'; bad = card / GAMES / 'Bad/Bad (USA).bin'; game(card, 'Bad', 'Bad (USA)', None); bad.write_bytes(b'x' * bad.stat().st_size); name = settings_of(c / 'nds.system')['lists'].split('/', 3)[3]
    server = Folders({name: {f'{n} (USA).cht': full(('n', '02079020 00000001')) for n in ('Cart', 'None')}, settings_of(c / 'playstation.system')['lists'].split('/', 3)[3]: {f'{n} (USA) (GameShark).cht': cht('p') for n in ('Cd', 'Plain', 'Early', 'Bad')}})
    def codes(own=own):
        [p.unlink() for p in c.rglob('*.cht')]; log = run(wasm, card, server, own=own); return ' '.join(sorted(re.findall(r'\[(.*?)\]', ' '.join(p.name for p in c.rglob('*.cht'))))), log
    def step(what, wanted, **kw): got, log = codes(**kw); want(f'codes: {what}: {got} for {wanted}', got == wanted); return log
    log = step('first', 'AAAE SLUS-00001'); kept = own / 'codes.txt'; want(f'codes: kept, not on the card: {log[-200:]}', kept.exists() and kept.read_text().count('\n') == 4 and not list(card.rglob('codes.txt')))
    def swap(): game(card, 'Cd', 'Cd (USA)', boot('SLUS-00002')); cart(b'BBBE')
    quietly((cue, image, rom), swap); step('same size', 'BBBE SLUS-00001'); step('without its folder', 'BBBE SLUS-00002', own=None)
    for what, spoil in (('cut off', lambda t: t[:t.index('SLUS-00001') + 8]), ('another form', lambda t: t.replace('codes 2', 'codes 1')), ('damaged', lambda t: 'x' * len(t))):
        text = kept.read_text(); kept.write_text(spoil(text)); step(what, 'BBBE SLUS-00002'); kept.write_text(text)
    says = lambda log: ' '.join(re.findall(r'(\w+) \(USA\)\.\w+: (?:no|this disc has no) game code', ''.join(p.read_text() for p in c.rglob('Cheat lists report.txt'))))
    def named(): none.write_bytes(bytes(12) + b'DDDE' + bytes(48)); [game(card, p.parent.name, p.stem, boot(k)) for p, k in ((plain, 'SLUS-00005'), (early, 'SLUS-00006'), (bad, 'SLUS-00007'))]
    quietly((none, *(q for p in (plain, early, bad) for q in (p, p.with_suffix('.cue')))), named); log = step('games without one, and one that could not be read', 'BBBE DDDE SLUS-00001 SLUS-00007'); want(f'codes: none, in the report: {says(log)}', sorted(says(log).split()) == ['Early', 'Plain', 'Short'])
    [p.unlink() for p in (none, plain, early, bad)]
    def longer(): image.write_bytes(disc(boot('SLUS-00003')) + bytes(2352)); rom.write_bytes(bytes(12) + b'CCCE' + bytes(64))
    quietly((image, rom), longer); step('another size', 'CCCE SLUS-00003')
    other.write_bytes(disc(boot('SLUS-00004'))); cue.write_text('FILE "other.bin" BINARY\n'); os.utime(cue, ns=(1, 2 * 10**18)); step('its cue names another image', 'CCCE SLUS-00004')
    rom.unlink(); step('a game is gone', 'SLUS-00004'); want('codes: gone there too', 'Plain' not in kept.read_text())
    server.close()


def dates_check(want, wasm, work, src):
    """Files and folders dated before 1970. pupdate's runtime (Extism 1.13) ends the whole program when a plugin asks for the date of one, a newer one doesn't: so with --runtime, and the source is read for it too."""
    asks = re.compile(r'(?<!t)\.is_dir\(\)|\.is_file\(\)|\.exists\(\)|metadata\(|\.modified\(|fs::(?:read|read_to_string|copy|create_dir_all|exists)\b')
    for f in sorted(src.glob('*.rs')):
        for n, l in enumerate(f.read_text().splitlines(), 1): want(f'dates: {f.name}:{n} asks for a size or date: {l.strip()[:80]}', l.startswith('//') or not asks.search(l))
    card = work / 'dates'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); own = work / 'dates-own'; own.mkdir(); [shutil.copy(PLUGIN.parent / 'consoles' / f, c) for f in ('playstation.system', 'drafts/nds.system')]
    game(card, 'Cd', 'Cd (USA)', boot('SLUS-00001')); rom = card / 'Assets/nds/common/Cart (USA).nds'; rom.parent.mkdir(parents=True); rom.write_bytes(bytes(12) + b'AAAE' + bytes(48))
    beside = card / 'Assets/gb/common/Mine.cht'; beside.parent.mkdir(parents=True); beside.write_bytes(cht('mine')); core = card / 'Cores/a.gb'; core.mkdir(parents=True); (core / 'core.json').write_text(json.dumps({'core': {'metadata': {'platform_ids': ['gb']}}}))
    (core / 'data.json').write_text(json.dumps({'data': {'data_slots': [{'id': 1, 'name': 'Game', 'extensions': ['gb']}, {'id': 2, 'name': 'Cheats', 'extensions': ['cht']}]}}))
    server = Folders({settings_of(c / 'nds.system')['lists'].split('/', 3)[3]: {'Cart (USA).cht': full(('n', '02079020 00000001'))}, settings_of(c / 'playstation.system')['lists'].split('/', 3)[3]: {'Cd (USA) (GameShark).cht': cht('p')}})
    for n in (1, 2, 3):
        [os.utime(p, ns=(-315619200 * 10**9,) * 2) for p in (own, *own.rglob('*'), card, *card.rglob('*'))]
        try: run(wasm, card, server, own=own); ended = ''
        except AssertionError as e: ended = ' '.join(l for l in str(e).splitlines() if 'panicked' in l)[:150] or str(e)[-200:]
        want(f'dates: run {n} with files from 1960: {ended or sorted(p.name for p in c.rglob("*.cht"))}', not ended and sorted(re.findall(r'\[(.*?)\]', ' '.join(p.name for p in c.rglob('*.cht')))) == ['AAAE', 'SLUS-00001'])
    server.close()


def settings_of(f): return dict((k.strip(), v.strip()) for k, v in (l.split('=', 1) for l in f.read_text().splitlines() if '=' in l and l[0] not in '#;'))


# ---- consoles whose games are one file: by name, by the ROM's code, converted codes, several lists as one
def lines(address, value, size=3, **more): return {'code': '', 'address': address, 'value': value, 'memory_search_size': size, 'cheat_type': 1, 'big_endian': 'false', 'address_bit_position': 255, 'repeat_count': 1, 'repeat_add_to_address': 1, 'repeat_add_to_value': 0, **more}
def full(*cheats):
    return ('cheats = %d\n\n' % len(cheats) + ''.join(''.join(f'cheat{i}_{k} = "{v}"\n' for k, v in ({'desc': n} | (c if isinstance(c, dict) else {'code': c})).items()) + '\n' for i, (n, c) in enumerate(cheats))).encode()


def by_bits(code, alphabet, size, order, *wanted):
    """A Game Genie code by a table of its bits, in the order of the letters, instead of the plugin's shifts."""
    bits = [b for x in code.replace('-', '') for b in f'{alphabet.index(x):0{size}b}']; return [int(''.join(bits[order.index(w)] for w in ws), 2) for ws in wanted]


def genie(console, code):
    """As the plugin must write it. Letters of the tables: A-X the address and a-p the value from the highest bit on, 1-8 what must be there, - not used."""
    if console == 'NES':                                                         # address bits 14-0: B-P, the highest is always 1
        order = 'afghIbcd-JKLMBCDENOP' + ('eFGH' if len(code) == 6 else '5FGH1678e234'); at, v = by_bits(code, 'APZLGITYEOXUKSVN', 4, order, 'BCDEFGHIJKLMNOP', 'abcdefgh')
        return f'{0x8000 | at:08X} {v:08X}' if len(code) == 6 else f'{8 << 28 | 0x8000 | at:08X} {by_bits(code, "APZLGITYEOXUKSVN", 4, order, "12345678")[0] << 8 | v:08X}'
    if console == 'SNES': return '%08X %08X' % tuple(by_bits(code, 'DF4709156BC8A23E', 4, 'abcdefgh' + 'IJKLQRSTOPABCDUVWXEFGHMN', 'ABCDEFGHIJKLMNOPQRSTUVWX', 'abcdefgh'))
    return '1%07X %08X' % tuple(by_bits(code, 'ABCDEFGHJKLMNPRSTVWXYZ0123456789', 5, 'ijklmnopIJKLMNOPABCDEFGHdefghabcQRSTUVWX', 'ABCDEFGHIJKLMNOPQRSTUVWX', 'abcdefghijklmnop'))


def some_codes(alphabet, *shapes):
    """Every letter at every place at least once."""
    n = len(alphabet); return [''.join('-' if c == '-' else alphabet[(i * (1 + 2 * k) + 5 * k) % n] for k, c in enumerate(s)) for s in shapes for i in range(n)]


NES_CODES = [('N' + c, c) for c in some_codes('APZLGITYEOXUKSVN', '......', '........')]; SNES_CODES = [('S' + c, c) for c in some_codes('DF4709156BC8A23E', '....-....')]
MD_CODES = [('M' + c, c) for c in some_codes('ABCDEFGHJKLMNPRSTVWXYZ0123456789', '....-....') if int(genie('MD', c)[:8], 16) % 2 == 0]


# console, its game's file: lists; what must be placed (name, codes)
CARTS = {
    ('NES', 'Uno (USA).nes'): ({
        'Uno (USA) (Game Genie).cht': full(('Lives', 'SXIOPO'), ('Compared', 'YEUZUGAA'), ('Both', 'SXIOPO+001F:03'), ('Wrong letter', 'SXIOPB'), ('Half', 'SXIOPO+QQQQQQ'), *NES_CODES),
        'Uno (USA) (Action Replay).cht': full(('lives', '0075:09'), ('Same', '001f:03;0020 04'), ('Again', 'SXIOPO'), ('Open', '0076:??'), ('A heading', '')),
        'Uno (USA) (Rumbles).cht': full(('Shake', lines(1, 1, cheat_type=0)), ('Shakes too', '0001:77')), 'Uno (Europe).cht': full(('No', '0001:01'))},
        [('lives', '00000075 00000009'), ('Same', '0000001F 00000003+00000020 00000004'), ('Again', '000091D9 000000AD'), ('Open', '00000076 000000??'),
         ('Compared', '8000ACB3 00000007'), ('Both', '000091D9 000000AD+0000001F 00000003'), *((n, genie('NES', x)) for n, x in NES_CODES)], 2),
    ('SNES', 'Uno (USA).sfc'): ({'Uno (USA).cht': full(('Raw', '7E052269'), ('Pair', '7E1FC8:64'), ('Genie', 'DD62-3B1F'), ('Longer', '7E174602FF'), ('Lines', lines(14995, 7)), ('Open', '7E1870??'), *SNES_CODES)},
        [('Raw', '007E0522 00000069'), ('Pair', '007E1FC8 00000064'), ('Genie', genie('SNES', 'DD62-3B1F')), ('Lines', '007E3A93 00000007'), ('Open', '007E1870 000000??'), *((n, genie('SNES', x)) for n, x in SNES_CODES)], 1),
    ('Game Boy', 'Uno (World).gb'): ({'Uno (World).cht': full(('Shark', '010919D0'), ('Bank', '9106D2D1'), ('Genie', '00A-17B-C49'), ('Short', '3E1-23B'), ('Xploder', '$0D26E181+$0D20C6E2'), ('Open', '01??37C1'), ('Open genie', 'XX0-E1A-7FA'))},
        [('Shark', '0000D019 00000009'), ('Bank', '0001D1D2 00000006'), ('Genie', '80004A17 0000C800'), ('Short', '00004123 0000003E'), ('Open', '0000C137 000000??'), ('Open genie', '800050E1 000024??')], 1),
    ('Game Gear', 'Uno (World).gg'): ({'Uno (World).cht': full(('Replay', '00C1-1C02'), ('Not for this', '01C1-1C02'), ('With a space', '00C1 1C02'), ('Lines', lines(108, 3)))}, [('Replay', '0000C11C 00000002'), ('Lines', '0000C06C 00000003')], 2),
    ('Mega Drive', 'Uno (USA).md'): ({'Uno (USA).cht': full(('Word', 'FFF130:0909'), ('Byte', 'FFF131:09'), ('Space', 'FF9516 0099'), ('One', 'FF95160099'), ('Genie', 'ALKT-AA2G'), ('Lines', lines(16, 0x1234, 4)), ('Lines, big', lines(16, 0x1234, 4, big_endian='true')), *MD_CODES)},
        [('Word', '10FFF130 00000909'), ('Byte', '00FFF131 00000009'), ('Space', '10FF9516 00000099'), ('One', '10FF9516 00000099'), ('Genie', genie('MD', 'ALKT-AA2G')), *((n, genie('MD', x)) for n, x in MD_CODES)], 2),
    ('Dreamcast', 'Uno (USA).json'): ({'Uno (USA).cht': full(('Long', lines(0x100, 0x12345678, 5)), ('Word', lines(0x100, 0x1234, 4)), ('Big', lines(0x100, 0x1234, 4, big_endian='true')), ('Row', lines(0x200, 1, repeat_count=3, repeat_add_to_address=2, repeat_add_to_value=5)),
                                                          ('Low', lines(0x300, 0x99, 2, address_bit_position=15)), ('Up', lines(1, 1, cheat_type=2)), ('If', lines(1, 1, cheat_type=4)), ('Then', lines(2, 2)), ('Last', lines(3, 3)), ('Row of words', lines(1, 1, 4, repeat_count=2)), ('Shake', lines(1, 1, cheat_type=0)))},
        [('Long', '2C000100 12345678'), ('Word', '1C000100 00001234'), ('Big', '1C000100 00003412'), ('Row', '0C000200 00000001+0C000202 00000006+0C000204 0000000B'), ('Low', '3C000300 00000F99'), ('Last', '0C000003 00000003')], 4),
    ('ZX Spectrum', 'Uno (1988)(Maker).tap'): ({'Uno (1988)(Maker).cht': full(('Two', 'M 8 23800 136 0\\nZ 8 23801 256 0'), ('Bank', 'Z 1 50000 1 0'), ('Long', '\\n'.join(f'M 8 {30000 + i} {i} 0' for i in range(120))), ('One', 'Z 8 1 1 0'))},
        [('Two', '00005CF8 00000088+00005CF9 000000??'), ('Long', '+'.join(f'{30000 + i:08X} {i:08X}' for i in range(120))), ('One', '00000001 00000001')], 1),
    ('Saturn', 'Uno (USA).cue'): ({'Uno (USA).cht': full(('As it is', '1600DEBC+0000'), ('Lines', lines(1, 1)))}, [('As it is', '1600DEBC+0000')], 1),
}


# a game, its code, the lists there are, and whether the first is its list: the languages may be missing in one of the names
TONGUES = [('Lang (USA) (En,Fr,De)', b'ALAA', ['Lang (USA)'], 1), ('Back (Europe)', b'ALAB', ['Back (Europe) (En,Es)'], 1), ('Dual (Europe) (En,Fr)', b'ALAC', ['Dual (Europe)', 'Dual (Europe) (En,Es)'], 0),
           ('Without (Europe) (Fr,De)', b'ALAD', ['Without (Europe)'], 0), ('Later (USA) (En,Fr) (Rev 1)', b'ALAE', ['Later (USA)'], 0), ('Far (Europe) (En,Fr)', b'ALAF', ['Far (USA)'], 0),
           ('Differ (Europe) (En,Fr)', b'ALAG', ['Differ (Europe) (En,Es)'], 0), ('Same (USA) (En,Ja) (Rev 1)', b'ALAH', ['Same (USA) (Rev 1)', 'Same (USA)'], 1),
           ('Dsi (USA, Europe) (NDSi Enhanced)', b'ALAJ', ['Dsi (USA, Europe)', 'Dsi (USA, Europe) (Hack (v1))'], 1), ('Dsi 2 (USA) (En,Fr) (NDSi Enhanced)', b'ALAK', ['Dsi 2 (USA)'], 1),
           ('Word (USA) (CGB+SGB Enhanced)', b'ALAL', ['Word (USA) (GBC,SGB Enhanced)'], 1), ('Plays (USA) (SGB Enhanced) (GB Compatible)', b'ALAM', ['Plays (USA)'], 1),
           ('Card GB2 (Japan)', b'ALAP', ['Card GB 2 (Japan)'], 1), ('Card IV (Japan)', b'ALAQ', ['Card I V (Japan)'], 0)]


# DS cheats that wait for buttons: name, codes, the name it gets
IF = lambda v, at='94000130': f'{at} {v} '
BUTTONS = [('Walls', IF('FCFD0200') + '12000000 00000001 D2000000 00000000 ' + IF('FCFD0100') + '12000000 00000002', 'Walls (R+B, L+B)'), ('Menu', IF('FFBB0000') + '12000000 00000001', 'Menu (Select+Up)'),
           ('Again', (IF('FFFE0000') + '12000000 00000001 ') * 2, 'Again (A)'), ('Nested', IF('FFFD0000') + IF('FFFE0000', '94000136') + '12000000 00000001', 'Nested (B+X)'), ('Copy', IF('F7FF0000', '927FFFA8') + '12000000 00000001', 'Copy (Y)'),
           ('Not pressed', IF('FFFE0001') + '12000000 00000001', 'Not pressed'), ('Other', '92000130 FFFE0000 12000000 00000001', 'Other'), ('Moon Jump (up + b)', IF('FFBD0000') + '12000000 00000001', 'Moon Jump (up + b)'), ('Plain', '02000000 94000130', 'Plain'),
           ('Many', ' '.join(IF('%04X0000' % (0xFFFF ^ 1 << i)) + '12000000 00000001' for i in range(6)), 'Many (A, B, Select, Start, Right, Left)'), ('Pairs', ' '.join(IF('%04X0000' % (0xFFFF ^ 1 << i ^ 1 << j)) + '12000000 00000001' for i in range(4, 8) for j in range(i)), None), ('A name so long that it moves along its line in the Cheat Manager', IF('FFFE0000') + '12000000 00000001', 'A name so long that it moves along its line in the Cheat Manager (A)'), ('Word ' * 59 + 'Word', IF('FFFE0000') + '12000000 00000001', 'Word ' * 49 + 'Word.. (A)'),
           ('Swim (A)', IF('FFFE0000') + '12000000 00000001', 'Swim (A)'), ('Hold for a while', IF('FFFE0000') + '12000000 00000001', 'Hold for a while (A)'), ('P\u00e9\u00e9' * 51, IF('FFFE0000') + '12000000 00000001', None), ('Open', IF('FFFE0000') + '12000000 000000??', 0)]


def carts_check(want, wasm, work):
    card = work / 'carts'; c = card / 'Assets/cheats/common'; c.mkdir(parents=True); served, rows = {}, {}
    def settings(f): return dict((k.strip(), v.strip()) for k, v in (l.split('=', 1) for l in f.read_text().splitlines() if '=' in l and l[0] not in '#;'))
    for n in {k[0] for k in CARTS} | {'Nintendo DS'}: f = PLUGIN.parent / f'consoles/drafts/{"nds" if n == "Nintendo DS" else n}.system'; (c / f.name).write_text(f.read_text() + ('\nmax = 200\n' if n == 'ZX Spectrum' else '')); rows[n] = settings(c / f.name)
    for (n, file), (lists, _, _) in CARTS.items():
        for g in rows[n]['games'].split(','): (card / g.strip() / 'Folder').mkdir(parents=True); (card / g.strip() / 'Folder' / file).write_bytes(b'x')      # in every folder: one game
        served[rows[n]['lists'].split('/', 3)[3]] = dict(lists)      # changed below; every fault starts from the same
    roms = card / 'Assets/nds/common'; roms.mkdir(parents=True)
    for name, code, rev in (('Duo (USA)', b'ADME', 0), ('Duo (USA) (Rev 1)', b'ADME', 1), ('Hack (USA)', b'\0\0\0\0', 0), ('Press (USA)', b'APRE', 0), ('Trio (USA)', b'ATRE', 0), ('Trio (USA) (Alt)', b'ATRE', 0), ('Trio (USA) (En,Fr)', b'ATRE', 0), *((n, k, 0) for n, k, _, _ in TONGUES)): (roms / f'{name}.nds').write_bytes(bytes(12) + code + bytes(14) + bytes([rev]) + bytes(20))
    duo = {f'{n}.cht': full((n, '02079020 00000001')) for n in ('Duo (USA)', 'Duo (USA) (Rev 1)', 'Trio (USA)', 'Hack (USA)')}; most = int(rows['Nintendo DS'].get('max', 64)); end = rows['Nintendo DS']['end']; many = lambda n: ' '.join(['02079020 00000001'] * n)
    duo.update({f'{l}.cht': full((l, '02079020 00000001')) for _, _, ls, _ in TONGUES for l in ls})
    duo['Press (USA).cht'] = full(*((n, c.strip()) for n, c, _ in BUTTONS)); duo['Trio (USA).cht'] = full(('fits', many(most - 1)), ('with its end', many(most - 1) + ' ' + end), ('over', many(most)), ('over, end', many(most) + ' ' + end)); served[rows['Nintendo DS']['lists'].split('/', 3)[3]] = duo
    server = Folders(served)
    try: log = run(wasm, card, server); want('several consoles, one end', log.count('Finished.') == 1 and all(f"\n{r['name']}: getting" in log and f"\n  {r['name']}: " in log for r in rows.values()) and games_listed(tree(card)))
    except AssertionError as e: want(f'carts: {e}', False); server.close(); return
    for (n, file), (_, expect, left) in CARTS.items():
        opened = [a for a, b in expect if b and '?' in b]; expect = [e for e in expect if e[0] not in opened]
        name = file.rsplit('.', 1)[0]; p = c / n / f'{name}.cht'; cheats = [x.name for x in (c / n).rglob('*.cht')]
        want(f'{n}: one list, with the game\'s name: {cheats}', cheats == [p.name])
        if not p.exists(): continue
        got = {}; order = []
        for l in p.read_text().splitlines():
            if l.startswith('cheat') and '_' in l:
                k, v = l.split(' = ', 1); i, k = k[5:].split('_'); v = v.strip('"'); want(f'{n}: a line of {len(l)} characters', len(l) < 1000)
                if k == 'desc': order.append((v, i))
                if k == 'code': got[i] = got[i] + '+' + v if i in got else v
        have = [(d, got[i]) for d, i in order]
        want(f'{n}: {[h for h in have if h not in expect]} for {[e for e in expect if e not in have]}', have == expect)
        said = [l for l in (c / n / 'Cheat lists report.txt').read_text().splitlines() if ' placed' in l]
        want(f'{n}: left out {said}', said == [f'  {name}.cht: {k}, {len(expect)} placed' for k in (left, len(opened)) if k] and (f'Left out: {len(opened)} that' in p.read_text()) == bool(opened))
    nds = {p.name: p.read_bytes() for p in (c / 'nds').glob('*.cht')}
    want(f'by the code in the ROM: {sorted(nds)}', set(nds) == {'Duo (USA) [ADME].cht', 'Duo (USA) (Rev 1) [ADME.1].cht', 'Trio (USA) [ATRE].cht', 'Press (USA) [APRE].cht'} | {f'{ls[0]} [{k.decode()}].cht' for _, k, ls, ok in TONGUES if ok} and nds['Duo (USA) [ADME].cht'].endswith(duo['Duo (USA).cht']))
    press = nds.get('Press (USA) [APRE].cht', b'').decode(); names = re.findall(r'desc = "(.*)"', press); expect = [e for _, _, e in BUTTONS if e != 0]
    want(f'buttons in the names: {names}', len(names) == len(expect) and all(e is None or n == e for n, e in zip(names, expect)) and max(len(n.encode()) for n in names) == 255 and names[-1].endswith('.. (A)') and next(n for n in names if n.startswith('Pairs')).endswith(', ...)') and 120 < max(len(n) for n in names if n.startswith('Pairs')) < 140 and 'Added to names: the buttons' in press.split('cheats =')[0] and 'Added to names' not in nds['Duo (USA) [ADME].cht'].decode())
    want('buttons: the codes stay', re.findall(r'code = "(.*)"', press) == [c.strip() for _, c, e in BUTTONS if e != 0])
    want('the end code counts', re.findall(r'desc = "(.*)"', nds.get('Trio (USA) [ATRE].cht', b'').decode()) == ['fits', 'with its end'])
    want('two games with one code', b'desc' in nds.get('Trio (USA) [ATRE].cht', b'') and b'; game' not in nds['Trio (USA) [ATRE].cht'] and b'; game' not in nds.get('Duo (USA) [ADME].cht', b''))
    three = 'nds/Trio (USA) [ATRE].cht\n+Trio (USA)\n+Trio (USA) (Alt)\n+Trio (USA) (En,Fr)\n'; many = c / 'copies.txt'; got = many.read_text() if many.exists() else ''
    want(f'copies of a game: {got}', got == three and 'nds/Trio (USA) [ATRE].cht|+\n' in (c / 'games.txt').read_text())
    (roms / 'Trio (USA) (Alt).nds').rename(roms / 'Trio \u00e9.nds'); run(wasm, card, server); want('copies: another name', many.exists() and many.read_text(encoding='utf-8') == three.replace('+Trio (USA) (Alt)\n', '') + '+Trio \u00e9\n')
    for n in ('Trio \u00e9', 'Trio (USA)'): (roms / f'{n}.nds').rename(card / f'{n}.x')
    run(wasm, card, server); want('copies: one left', not many.exists() and 'nds/Trio (USA) [ATRE].cht|-\n' in (c / 'games.txt').read_text())
    long = 'Duo ' + 'x' * 236; (roms / f'{long}.nds').write_bytes((roms / 'Duo (USA).nds').read_bytes()); run(wasm, card, server); want('a copy with a long name: the list stays for both', not many.exists() and b'; game' not in (c / 'nds/Duo (USA) [ADME].cht').read_bytes()); (roms / f'{long}.nds').unlink()
    for n, m in (('Trio \u00e9', 'Trio (USA) (Alt)'), ('Trio (USA)', 'Trio (USA)')): (card / f'{n}.x').rename(roms / f'{m}.nds')
    own = c / 'nds/Trio (USA) [ATRE].cht'; now = own.read_bytes(); own.write_bytes(b'; game = Trio (USA)\n[Mine]\n02079020 00000001\n'); run(wasm, card, server); want('copies: not of a list for one file', not many.exists()); own.write_bytes(now); run(wasm, card, server); want('copies: all again', many.read_text() == three)
    trio = c / 'nds/Trio (USA) [ATRE].cht'; now = trio.read_bytes(); head, mark, rest = now.partition(b'cheats = '); trio.write_bytes(head + b'; game = Trio (USA)\r\n' + mark + rest); said = run(wasm, card, server)      # as the plugin wrote it before
    want('a DS list for one file becomes one for all', trio.read_bytes() == now and 'Trio (USA) [ATRE].cht: now for every version' in said)
    one = c / 'nds/Press (USA) [APRE].cht'; now = one.read_bytes(); raw = duo['Press (USA).cht'].replace(b'000000??', b'00000001'); duo['Press (USA).cht'] = raw
    one.write_bytes(b'; Placed by the plugin Update Cheat Files, ' + git_sha(raw).encode() + b'\r\n; From libretro-database, cht/Nintendo - Nintendo DS/Press (USA).cht, CC BY-SA 4.0. These lines were added, the rest is unchanged.\r\n' + raw); run(wasm, card, server)
    want('a whole list of the version before gets its buttons', b'"Walls (R+B, L+B)"' in one.read_bytes() and b'"Open (A)"' in one.read_bytes())
    want('two files with one list both count', f"Of {6 + len(TONGUES)} games, {6 + sum(t[3] for t in TONGUES)} have a cheat list" in log.split('Nintendo DS: getting')[1])
    want('no code in the ROM', 'Hack (USA).nds: no game code found' in (c / 'nds/Cheat lists report.txt').read_text())
    want(f'in two folders: one game: {log}', '\n  NES: 1 game\n' in log and len(rows['NES']['games'].split(',')) > 1)
    # Again: nothing fetched; then one of two lists is newer, the user's own file stays, another version isn't placed, a game that is gone is told.
    before = tree(card); server.asked.clear(); run(wasm, card, server); after = tree(card)
    want('again: nothing fetched', not [x for x in server.asked if x.endswith('.cht')] and all(after[p] == before[p] for p in after if p.endswith('.cht')))
    zx = c / 'ZX Spectrum.system'; zx.write_text(zx.read_text().replace('max = 200', 'max = 100')); run(wasm, card, server); one = (c / 'ZX Spectrum/Uno (1988)(Maker).cht').read_text(); want(f'the core holds less now: made again: {one[:700]}', '"One"' in one and '"Long"' not in one)
    nes = served[rows['NES']['lists'].split('/', 3)[3]]; nes['Uno (USA) (Action Replay).cht'] = full(('Newer', '0001:02')); log = run(wasm, card, server); one = c / 'NES/Uno (USA).cht'
    want('again: updated', b'"Newer"' in one.read_bytes() and b'"Lives"' in one.read_bytes() and 'Updated lists: 1' in log)
    one.write_bytes(one.read_bytes().replace(b'false', b'true ')); mine = one.read_bytes(); nes['Uno (USA) (Action Replay).cht'] = full(('Newest', '0001:02')); log = run(wasm, card, server)
    want('again: a changed list stays', one.read_bytes() == mine and 'Left alone' in (c / 'NES/Cheat lists report.txt').read_text())
    due = card / 'Assets/pocketwide_nes/common/Due (Europe) (Rev 1).nes'; due.write_bytes(b'x'); nes['Due (Europe).cht'] = full(('E', '0001:01')); run(wasm, card, server); want('another version: not placed', not (c / 'NES/Due (Europe) (Rev 1).cht').exists())
    nes['Due (Europe) (Rev 1).cht'] = full(('E', '0001:01')); run(wasm, card, server); want('its own version: placed', (c / 'NES/Due (Europe) (Rev 1).cht').exists())
    due.unlink(); log = run(wasm, card, server); want('the game is gone: said', 'Due (Europe) (Rev 1).cht: no game with this name' in log and (c / 'NES/Due (Europe) (Rev 1).cht').exists())
    server.close()


class Folders(Server):
    """More than one collection."""
    def __init__(self, folders):
        self.asked = []; outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                path = urllib.parse.unquote(self.path); outer.asked.append(path)
                if '/git/trees/master:' in path: body = json.dumps({'truncated': False, 'tree': [{'path': n, 'sha': git_sha(b)} for n, b in folders[path.split('master:')[1]].items()]}).encode()
                else: folder, n = path.removeprefix('/libretro/libretro-database/master/').rsplit('/', 1); body = folders[folder][n]
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        self.http = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=self.http.serve_forever, daemon=True).start(); self.url = f'http://127.0.0.1:{self.http.server_port}'


# ---- cores that read the lists in the Cheats folder themselves: `cheats` in platform_ids
def switches(t): return dict(re.findall(r'cheat(\d+)_enable *= *"?(\w+)', t))


OWN = b'cheat0_desc = "Mine"\ncheat0_code = "010CAAC6"\n'
def cores(card, **which):
    """name = (platforms, uses the Cheats folder, has a slot for .cht)"""
    for name, (platforms, uses, slot) in which.items():
        d = card / 'Cores' / name.replace('_', '.'); d.mkdir(parents=True, exist_ok=True); (d / 'core.json').write_text(json.dumps({'core': {'metadata': {'platform_ids': [*platforms, *['cheats'] * uses]}}}))
        (d / 'data.json').write_text(json.dumps({'data': {'data_slots': [{'name': 'Game', 'id': 0, 'extensions': ['gbc']}, {'name': 'No extensions'}] + [{'name': 'Cheats', 'id': 5, 'extensions': ['CHT']}] * slot}}))


def moves_check(want, wasm, work):
    """Whose list moves and whose stays, by the cores on the card, and what happens when something goes wrong: always one of it, never two."""
    F, done = 'Assets/cheats/common/', OWN + b'cheat0_enable = false\n'; lists = {'cht/Nintendo - Game Boy Color': {'Uno (USA).cht': full(('Theirs', '010CAAC7'))}}
    def card_with(name, **which):
        card = work / f'moves {name}'; (card / F).mkdir(parents=True); cores(card, **which)
        for f, d in {'Assets/gbc/common/A/Uno (USA).gbc': b'x', 'Assets/gbc/common/A/Uno (USA).cht': OWN, 'Assets/gbc/common/Dos.gbc': b'x', 'Assets/gbc/common/Dos.gbc.cht': OWN}.items(): (card / f).parent.mkdir(parents=True, exist_ok=True); (card / f).write_bytes(d)
        return card
    lists_on = lambda card: {k: v for k, v in tree(card).items() if k.endswith('.cht')}; theirs = lambda c, n: b'cheat0_desc = "Theirs"' in c.get(n, b''); report = lambda card: (card / F / 'Your own cheat files report.txt').read_bytes().decode().replace('\r', '')
    uno, dos, G = 'Assets/gbc/common/A/Uno (USA).cht', 'Assets/gbc/common/Dos.gbc.cht', F + 'gbc/'; folder, beside = (['gbc'], 1, 0), (['gbc'], 0, 1)
    for name, which, stays, warns in (('folder', dict(a_Plus=folder), 0, 0), ('beside', dict(b_Alone=beside), 1, 0), ('both', dict(a_Plus=folder, b_Alone=beside), 0, 1), ('none', {}, 0, 0), ('deaf', dict(c_Deaf=(['gbc'], 0, 0), d_Other=(['snes'], 0, 1)), 0, 0),
                                      ('own file', dict(b_Alone=beside, e_DS=(['nds', 'gbc'], 1, 0)), 1, 0), ('own file, other core', dict(b_Alone=(['nds', 'gbc'], 0, 1)), 1, 0), ('own file, damaged', dict(b_Alone=beside, e_DS=(['nds', 'gbc'], 1, 0)), 1, 0)):
        card = card_with(name, **which); s = Folders(lists)
        if name.startswith('own file'): (card / F / 'nds.system').write_bytes((PLUGIN.parent / 'consoles/drafts/nds.system').read_bytes() if name != 'own file, damaged' else b'nonsense')      # its core reads that file, and no lists of its other platform
        log = run(wasm, card, s); now = lists_on(card); down = {G + 'Uno (USA) (downloaded).cht'} if 'a_Plus' in which else set()
        if name.startswith('own file'): want(f'moves, {name}: its core is no reader of the other platform', 'Game Boy Color: 2 games skipped' in log)
        if stays: want(f'moves, {name}: stays next to its game {sorted(now)}', now == {uno: OWN, dos: OWN} and f'{uno}: b.Alone reads it there, and can\'t use the Cheats folder' in report(card) and '2 found, 0 moved to the Cheats folder, 2 left where they are.' in log and not (card / GAMES_FILE).exists())
        else: want(f'moves, {name}: moved {sorted(now)}', set(now) == {G + 'Uno (USA).cht', G + 'Dos.cht'} | down and now[G + 'Uno (USA).cht'] == now[G + 'Dos.cht'] == done and all(theirs(now, d) for d in down) and '2 found, 2 moved to the Cheats folder, 0 left where they are.' in log and f'  {dos} -> {G}Dos.cht\n' in report(card) and 'To put one back: move it to its old place' in report(card))
        warning = 'b.Alone only looks next to the game, so it no longer finds the Game Boy Color lists that moved'; want(f'moves, {name}: the warning', (warning in log and warning in report(card)) == bool(warns))
        want(f'moves, {name}: can it be used', ("Game Boy Color: 2 can't be used yet" in log) == (name in ('none', 'deaf')))
        if name == 'folder':
            # a second run: nothing to move, the plain name stays the player's, the choices in both stay, newer lists go into the downloaded one
            for f in (G + 'Uno (USA).cht', G + 'Uno (USA) (downloaded).cht'): (card / f).write_bytes((card / f).read_bytes().replace(b'= false', b'=  true'))
            lists2 = {'cht/Nintendo - Game Boy Color': {'Uno (USA).cht': full(('Theirs', '010CAAC7'), ('More', '010CAAC8'))}}; s.close(); s = Folders(lists2); log = run(wasm, card, s); two = lists_on(card)
            want('moves: a second run', set(two) == set(now) and two[G + 'Uno (USA).cht'] == done.replace(b'= false', b'=  true') and b'"More"' in two[G + 'Uno (USA) (downloaded).cht'] and list(switches(two[G + 'Uno (USA) (downloaded).cht'].decode()).values()) == ['true', 'false'] and 'Your own cheat files' not in log and 'Does nothing now' not in log)
            want('moves: both are in games.txt', {'gbc/Uno (USA).cht|*GBC', 'gbc/Uno (USA) (downloaded).cht|*GBC'} <= set((card / GAMES_FILE).read_text().splitlines()))
            lists3 = {'cht/Nintendo - Game Boy Color': {'Uno (USA).cht': full(('Other name', '010CAAC7'), ('Theirs', '010CAAC7'), ('Third', '010CAAC9'))}}; s.close(); s = Folders(lists3); run(wasm, card, s); d = lists_on(card)[G + 'Uno (USA) (downloaded).cht']
            want('moves: a third list, only the same cheat stays on', b'"Third"' in d and list(switches(d.decode()).values()) == ['false', 'true', 'false']); s.close(); s = Folders(lists2); run(wasm, card, s); two = lists_on(card)
            # one more own list later: the report keeps the earlier moves. The player's own is taken away: the downloaded one gets the plain name back
            (card / uno).write_bytes(OWN * 2); log = run(wasm, card, s); want('moves: another list of the same name stays', (card / uno).read_bytes() == OWN * 2 and 'another list of yours is already in gbc/Uno (USA).cht' in report(card) and f'{dos} -> ' in report(card) and lists_on(card)[G + 'Uno (USA).cht'] == two[G + 'Uno (USA).cht'])
            (card / uno).write_bytes(OWN); log = run(wasm, card, s); want('moves: the same list goes, the choices stay', not (card / uno).exists() and 'the same list was already there' in report(card) and lists_on(card)[G + 'Uno (USA).cht'] == two[G + 'Uno (USA).cht'])
            (card / G / 'Uno (USA).cht').unlink(); run(wasm, card, s); three = lists_on(card); want('moves: the plain name is free again', theirs(three, G + 'Uno (USA).cht') and G + 'Uno (USA) (downloaded).cht' not in three and list(switches(three[G + 'Uno (USA).cht'].decode()).values()) == ['true', 'false'])
            # the downloaded list was there first, with choices: it makes room and keeps them
            (card / uno).write_bytes(OWN); run(wasm, card, s); four = lists_on(card); want('moves: the downloaded list makes room', four[G + 'Uno (USA).cht'] == done and four[G + 'Uno (USA) (downloaded).cht'] == three[G + 'Uno (USA).cht'] and uno not in four)
            # and there is no room to make: nothing moves
            (card / G / 'Uno (USA).cht').write_bytes(three[G + 'Uno (USA).cht']); (card / uno).write_bytes(OWN); run(wasm, card, s); want('moves: both names are taken', lists_on(card)[uno] == OWN and 'are both taken' in report(card))
        s.close()
    # it can't be written there; it can't be taken away here
    for name in ('no writing', 'no removing'):
        card = card_with(name, a_Plus=folder); s = Folders(lists); (card / uno).unlink(); (card / dos).unlink(); run(wasm, card, s); (card / uno).write_bytes(OWN); (card / dos).write_bytes(OWN if name == 'no writing' else b'no list'); before = lists_on(card); shut = card / (G if name == 'no writing' else 'Assets/gbc/common/A'); shut.chmod(0o555)
        if name == 'no removing': s.close(); s = Server({}, 500)      # nothing is downloaded, which would put the name right again
        try: log = run(wasm, card, s); after = lists_on(card)
        finally: shut.chmod(0o755); s.close()
        want(f'moves, {name}: everything as it was {sorted(after)}', after == before and '2 found, 0 moved to the Cheats folder, 2 left where they are.' in log and f'{uno}: ' in report(card) and not list(card.rglob('*.part')))


def half_writes(want, wasm, work):
    """The plugin with a card that keeps one byte less than was written: the lists stay where they are."""
    card = work / 'half'; F = card / 'Assets/cheats/common'; F.mkdir(parents=True); cores(card, a_Plus=(['gbc'], 1, 0)); a = card / 'Assets/gbc/common'; a.mkdir(parents=True); (a / 'Uno.gbc').write_bytes(b'x'); (a / 'Uno.cht').write_bytes(OWN)
    s = Folders({'cht/Nintendo - Game Boy Color': {'Other.cht': cht('a')}}); log = run(wasm, card, s); s.close(); want('half writes: it stays, and there is one', (a / 'Uno.cht').read_bytes() == OWN and [p.name for p in card.rglob('*.cht')] == ['Uno.cht'] and not list(card.rglob('*.part')) and '1 found, 0 moved' in log)


def folder_check(want, wasm, work):
    card = work / 'folder'; a = card / 'Assets'; c = a / 'cheats/common'; c.mkdir(parents=True); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', c)
    def core(name, exts, *platforms):
        d = card / 'Cores' / name; d.mkdir(parents=True, exist_ok=True); (d / 'core.json').write_text(json.dumps({'core': {'metadata': {'platform_ids': platforms}}}))
        (d / 'data.json').write_text(json.dumps({'data': {'data_slots': [{'name': 'Cartridge', 'id': 1, 'extensions': exts}]}}))
    core('a.GBCPlus', ['gbc', 'GB'], 'gbc', 'cheats'); core('a.Both', ['gb', 'gba'], 'gb', 'GBA', 'cheats'); core('a.GG', ['gg'], 'gg', 'cheats'); core('a.PCE', ['pce', 'cht'], 'pce', 'cheats'); core('a.VB', ['vb'], 'virtualboy', 'cheats'); core('a.NES', ['nes'], 'nes', 'cheats')
    core('c.Alone', ['sfc'], 'snes'); core('c.Odd', ['odd'], 'odd', 'cheats'); core('c.PS', ['cue'], 'psx', 'cheats'); core('c.CM', ['cht'], 'cheatmanager', 'cheats'); (card / 'Cores/broken').mkdir(); (card / 'Cores/broken/core.json').write_text('{')
    def put(f, d=b'x'): p = a / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(d); return p
    for f in ('snes/common/A.sfc', 'snes/common/more/A.smc', 'snes/common/B.smc', 'snes/common/notes.txt', 'lynx/common/save.sav', 'odd/common/x.odd'): put(f)
    db = 'cht/Nintendo - Game Boy Color'; L = {
        db: {'Uno (USA).cht': full(('Shark', '010CAAC6'), ('Genie', '002-46F-E69'), ('Split', '058+BA8+E66'), ('Two', '01FF16D0+3E1-23B'), ('Short ones', '3E1-23B+3E1-23C+3E1-23D'), ('Open', '01??37C1'), ('Other device', '0D26E181'), ('Fill in', '01XXCAC6'))},
        'cht/Nintendo - Game Boy': {'Uno (World).cht': full(('Shark', '010919D0'))},
        'cht/Nintendo - Game Boy Advance': {'Uno (USA).cht': full(('Write', '3200E924+0096'), ('Space', '8300E924 0096'), ('Whole', '3200E9240096'), ('Only if', '7300E924+0001+3200E924+0096'), ('Master', '00001234+000A 1800ABCD+0007'), ('Locked', '9A2B3C4D+5E6F')), 'Dos (USA).cht': full(('Locked', '9A2B3C4D+5E6F'))},
        'cht/Sega - Game Gear': {'Uno (World).cht': full(('Replay', '00C1-1C02'), ('Space', '00C1 1C02'), ('Genie', '058-BA8-E66'), ('ROM', '0041-1C02'), ('Lines', lines(108, 3)))},
        'cht/NEC - PC Engine - TurboGrafx 16': {'Uno (Japan).cht': full(('Pair', '1f14c5:40'), ('Two', '1f152f:09+1f1530:09'), ('Lines', lines(6148, 10)), ('Outside', '200000:01'))},
        'cht/Nintendo - Nintendo Entertainment System': {'Uno (USA).cht': full(('Letters', 'SXIOPO'))},
        'cht/Nintendo - Virtual Boy': {'Uno (USA).cht': full(('As it is', '0500-1234:05'), ('Long', '0500-1234:0506'), ('Fill in', '0500-12??:05'))}}
    placed = {'gbc/Uno (USA)': [('Shark', '010CAAC6'), ('Genie', '002-46F-E69'), ('Split', '058-BA8-E66'), ('Two', '01FF16D0+3E1-23B'), ('Short ones', '3E1-23B+3E1-23C+3E1-23D')], 'gb/Uno (World)': [('Shark', '010919D0')],
        'gba/Uno (USA)': [('Write', '3200E9240096'), ('Space', '8300E9240096'), ('Whole', '3200E9240096'), ('Only if', '7300E9240001+3200E9240096')], 'gg/Uno (World)': [('Replay', '00C1-1C02'), ('Space', '00C1-1C02'), ('Genie', '058-BA8-E66'), ('Lines', '00C0-6C03')],
        'pce/Uno (Japan)': [('Pair', '1F14C5:40'), ('Two', '1F152F:09+1F1530:09'), ('Lines', '1F1804:0A')], 'virtualboy/Uno (USA)': [('As it is', '0500-1234:05'), ('Long', '0500-1234:0506')], 'nes/Uno (USA)': [('Letters', 'SXIOPO')]}
    for f in ('gbc/common/A to M/Uno (USA).gbc', 'gb/common/Uno (World).gb', 'gba/common/Uno (USA).gba', 'gba/common/Dos (USA).gba', 'gg/common/Uno (World).gg', 'pce/common/Uno (Japan).pce', 'virtualboy/common/Uno (USA).vb', 'nes/common/Uno (USA).nes', 'gbc/common/Mine.gb', 'gbc/common/None.gbc'): put(f)
    # what earlier versions made goes, a console file of somebody else and other files stay
    put('cheats/common/Game Boy Color.system', b'# Made by the plugin Update Cheat Files, because of a.GBC\nname = Game Boy Color\n'); put('cheats/common/roms.txt', b'Game Boy Color/a.cht|/Assets/gbc/common/a.gbc.cht\n')
    s = Folders(L); log = run(wasm, card, s); one = tree(card); s.asked.clear(); again = run(wasm, card, s); same = lambda t: {k: v for k, v in t.items() if not k.endswith('report.txt')}; want('folder: again, nothing changes', same(tree(card)) == same(one) and not [x for x in s.asked if x.endswith('.cht') and 'Dos' not in x])
    want('folder: no console files, no roms.txt', [p.name for p in c.glob('*.*') if p.is_file()] == ['playstation.system', 'games.txt'] or {p.name for p in c.iterdir() if p.is_file()} == {'playstation.system', 'games.txt'})
    want('folder: a platform without lists is said', 'knows no cheat lists for the platform odd;' in log and 'cheatmanager' not in log and 'platform psx' not in log)
    for n, expect in placed.items():
        t = (c / f'{n}.cht').read_text() if (c / f'{n}.cht').exists() else ''; have = list(zip(re.findall(r'_desc = "(.*)"', t), re.findall(r'_code = "(.*)"', t))); want(f'folder: {n}: {have}', have == expect and list(switches(t).values()) == ['false'] * len(expect))
    tags = {'gbc': 'GBC Game Boy Color', 'gb': 'GB Game Boy', 'gba': 'GBA Game Boy Advance', 'gg': 'GG Game Gear', 'pce': 'PCE PC Engine', 'virtualboy': 'VB Virtual Boy', 'nes': 'NES NES'}; tag = {k: v.split(' ', 1) for k, v in tags.items()}; g = one[GAMES_FILE].decode().splitlines(); want(f'folder: games.txt {g}', sorted(g) == sorted([f'{n}.cht|-{tag[n.split("/")[0]][0]}' for n in placed] + [f'{k}/|{v[1]}' for k, v in tag.items()]))
    want('folder: games.txt by name', [x.split('/')[0] for x in g if not x.split('|')[0].endswith('/')] == sorted((n.split('/')[0] for n in placed), key=lambda f: tag[f][1].lower()))
    want('folder: a list without a cheat to use counts as none', "  Of 2 games, 1 have a cheat list and 1 don't.\n  New lists: 1\n  Updated lists: 0\n  Already there: 0\n" in log.split('Game Boy Advance: getting', 1)[1].split('getting', 1)[0])
    r = one['Assets/cheats/common/gba/Cheat lists report.txt'].decode().replace('\r', ''); want('folder: why it has none', 'No list placed, because none of its cheats can be switched on: 1\n  Dos (USA).cht: 1\n' in r and 'No list found' not in r)
    said = lambda t: [l.strip() for l in t.splitlines() if 'skipped, no core' in l]; no = 'skipped, no core on this SD card reads cheats from the Cheats folder'
    want(f'folder: games without a core are said {said(log)}', said(log) == [f'SNES: 2 games {no}'])
    # the Cheat Manager switched some on, in its own way of writing it. The same lists: nothing changes but the mark. Newer lists: the choices go along
    u = c / 'gbc/Uno (USA).cht'; u.write_bytes(re.sub(rb'(cheat(\d+)_enable) = false', lambda m: m[1] + b' =  true' if int(m[2]) in (1, 3) else m[0].replace(b' = f', b' =f'), u.read_bytes())); chosen = u.read_bytes()
    log = run(wasm, card, s); want('folder: choices stay', u.read_bytes() == chosen and 'gbc/Uno (USA).cht|*GBC' in (c / 'games.txt').read_text().splitlines() and 'Already there: 1' in log.split('Game Boy Color: getting', 1)[1])
    L[db]['Uno (USA).cht'] = full(('New', '01000000'), ('Genie', '002-46F-E69'), ('Shark', '010CAAC7'), ('Two', '01FF16D0+3E1-23C')); log = run(wasm, card, s); t = u.read_text(); want(f'folder: choices in a newer list {switches(t)}', switches(t) == {'0': 'false', '1': 'true', '2': 'false', '3': 'false'} and 'cheat1_code = "002-46F-E69"' in t)
    want('folder: a choice that is gone is said', 'Cheats that were on and are not in the newer list: 1\n    Uno (USA).cht: Two\n' in log)
    before = u.read_bytes(); run(wasm, card, s); want('folder: and then nothing more', u.read_bytes() == before)
    u.write_bytes(before.replace(b'"Genie"', b'"My name"')); mine = u.read_bytes(); L[db]['Uno (USA).cht'] = full(('Newest', '01000001')); run(wasm, card, s); want('folder: a changed list is left alone', u.read_bytes() == mine)
    # the folder is spelled another way there: that one is used
    (c / 'gbc').rename(c / 'GBC'); run(wasm, card, s); want('folder: as it is spelled there', not (c / 'gbc').exists() and 'GBC/|Game Boy Color' in (c / 'games.txt').read_text().splitlines()); (c / 'GBC').rename(c / 'gbc')
    # a list put there by hand gets its switches, off
    hand = put('cheats/common/gbc/Hand.cht', b'cheats = 3\r\ncheat0_desc = "A"\r\ncheat0_code = "010CAAC6"\r\n\r\ncheat1_desc = "B"\r\ncheat1_enable = true\r\ncheat1_code = "010CAAC7"\r\ncheat2_desc = "Heading"\r\ncheat3_code = "010CAAC8"'); run(wasm, card, s)
    want('folder: switches for a list of hand', hand.read_bytes() == b'cheats = 3\r\ncheat0_desc = "A"\r\ncheat0_code = "010CAAC6"\r\ncheat0_enable = false\r\n\r\ncheat1_desc = "B"\r\ncheat1_enable = true\r\ncheat1_code = "010CAAC7"\r\ncheat2_desc = "Heading"\r\ncheat3_code = "010CAAC8"\r\ncheat3_enable = false\r\n')
    for v, to in (('= tralse', 'false'), ('=  alse', 'false'), ('= falue', 'false'), ('=  tru"', 'false'), ('=', 'false'), ('= yes', 'false'), ('= TRUE', 'TRUE'), ('= 1', '1'), ('= "true"', '"true"'), ('=   true', 'true')):
        hand.write_bytes(OWN + f'cheat0_enable {v}\n'.encode() + b'cheat1_desc = "B"\ncheat1_code = "2"\ncheat1_enable =  true\n'); run(wasm, card, s); got = hand.read_text(); mark = 'gbc/Hand.cht|*GBC' in (c / 'games.txt').read_text().splitlines()
        want(f'folder: half a switch {v}: {got}', re.search('cheat0_enable *= *(.*)', got)[1] == to and 'cheat1_enable =  true\n' in got and mark)
    hand.write_bytes(OWN + b'cheat0_enable = trlse\n'); run(wasm, card, s); want('folder: half a switch is off', 'gbc/Hand.cht|-GBC' in (c / 'games.txt').read_text().splitlines())
    # lists people have next to their games or loose in the folder
    own = OWN; done = own + b'cheat0_enable = false\n'; (card / 'Platforms').mkdir(); (card / 'Platforms/wonder.json').write_text(json.dumps({'platform': {'name': 'Wonder Box'}})); (card / 'Platforms/bad.json').write_text(json.dumps({'platform': {'name': 'A/B'}})); (card / 'Platforms/snes.json').write_text(json.dumps({'platform': {'name': 'Super Nintendo'}})); (card / 'Platforms/pce.json').write_text(json.dumps({'platform': {'name': 'TurboGrafx-16 and PC Engine'}})); (card / 'Platforms/gg.json').write_text(json.dumps({'platform': {'name': 'G\u00e9ar'}})); (card / 'Platforms/gb.json').write_text('{')
    for f in ('wonder/common/W.box', 'bad/common/V.box', 'psx/common/P.cue'): put(f)
    mine = ['gbc/common/Mine.gb.cht', 'gbc/common/A to M/Uno (USA).cht', 'gb/common/Uno (World).gb.cht', 'snes/common/B.cht', 'wonder/common/W.cht', 'bad/common/V.cht', 'psx/common/P.cht', 'cheats/common/dos (usa).cht', 'cheats/common/A.sfc.cht']; [put(f, own) for f in mine]
    put('gbc/common/Made.cht', b'# Cheat Manager\n' + own); put('gbc/common/Notes.cht', b'no cheats here\n'); put('cheats/common/Unknown.cht', own); put('gbc/common/Lost.cht', own); put('cheats/common/How to add cheats.cht', b'old help'); before = tree(card); log = run(wasm, card, s); now = tree(card); F = 'Assets/cheats/common/'
    want('own: the old places are empty', not any(f'Assets/{f}' in now for f in mine)); down = {'gbc/Uno (USA) (downloaded).cht': before[F + 'gbc/Uno (USA).cht'], 'gb/Uno (World) (downloaded).cht': before[F + 'gb/Uno (World).cht']}
    expect = {'gbc/Mine.cht': done, 'gbc/Uno (USA).cht': done, 'gb/Uno (World).cht': done, 'snes/B.cht': done, 'wonder/W.cht': done, 'bad/V.cht': done, 'playstation/P.cht': own, 'gba/Dos (USA).cht': done, 'snes/A.cht': done, **down}
    fresh = {k.removeprefix(F) for k in now if k not in before}; want(f'own: moved {sorted(fresh)}', fresh == set(expect) - {'gbc/Uno (USA).cht', 'gb/Uno (World).cht'} | {'Your own cheat files report.txt'} and all(now[F + k] == v for k, v in expect.items()))
    want('own: the others stay', all(now.get(k) == v for k, v in before.items() if k.endswith('.cht') and k.split('/', 1)[1] not in mine and k.removeprefix(F) not in expect))
    want('own: counted', 'Your own cheat files: 13 found, 9 moved to the Cheats folder, 4 left where they are.\n' in log and "  Super Nintendo: 2 can't be used yet, no core on this SD card reads cheats from the Cheats folder\n" in log and "  Wonder Box: 1 can't be used yet" in log and "Game Boy: 1 can't" not in log)
    r = now[F + 'Your own cheat files report.txt'].decode().replace('\r', ''); want('own: the report', all(x in r for x in ("Assets/gbc/common/Made.cht: an earlier Cheat Manager made it", 'Assets/gbc/common/Notes.cht: it is not a cheat list', 'Assets/cheats/common/Unknown.cht: no game on the card has this name', 'Assets/gbc/common/Lost.cht: no game on the card has this name', "Super Nintendo: 2 can't be used yet", 'Assets/snes/common/B.cht -> Assets/cheats/common/snes/B.cht')))
    g = now[GAMES_FILE].decode().splitlines(); want('own: in games.txt', {'snes/|Super Nintendo', 'pce/|PC Engine', 'gg/|Game Gear', 'gb/|Game Boy', 'wonder/|Wonder Box', 'bad/|A/B', 'snes/B.cht|-', 'gbc/Mine.cht|-GBC', 'playstation/P.cht|-', 'wonder/W.cht|-', 'gbc/Uno (USA) (downloaded).cht|*GBC'} <= set(g) and not any('Unknown' in x or x.startswith('playstation/|') for x in g))
    long = 'L' * 215; put(f'gbc/common/{long}.gbc'); put(f'gbc/common/{long}.cht', own); log = run(wasm, card, s); want('own: too long a name', '5 found, 0 moved' in log and (a / f'gbc/common/{long}.cht').exists()); (a / f'gbc/common/{long}.cht').unlink(); (a / f'gbc/common/{long}.gbc').unlink()
    # without the internet the lists have moved and the Cheat Manager knows them
    (a / 'gbc/common/Mine.gb.cht').write_bytes(own); (c / 'gbc/Mine.cht').unlink(); (c / 'games.txt').unlink();
    dead = Folders({}); dead.close()
    try: run(wasm, card, dead); want('own: no connection', False)
    except AssertionError: pass
    want('own: also without the collection', (c / 'gbc/Mine.cht').read_bytes() == done and 'gbc/Mine.cht|-GBC' in (c / 'games.txt').read_text().splitlines())
    # a console whose lists have the game's code in their name
    game(card, 'Q', 'Quest (USA)', boot('SLUS-00123')); put('playstation/common/Q/Quest (USA).cht', own); L['cht/Sony - PlayStation'] = {'Other (USA) (GameShark).cht': cht('a')}; run(wasm, card, s); want('own: with the code', (c / 'playstation/Quest (USA) [SLUS-00123].cht').read_bytes() == own if (c / 'playstation/Quest (USA) [SLUS-00123].cht').exists() else False)
    shutil.rmtree(card / 'Cores/a.GG'); shutil.rmtree(card / 'Cores/a.NES'); put('cheats/common/Super.system', b'name = Super\ngames = x, assets/SNES/common\ntag = S\nid = filename\ncode = 8+8\nread = name sfc\nlists = x/y/z/w\nlicence = L\n'); L['cht/Nintendo - Super'] = {}
    (c / 'Super.system').write_text('name = Super\ngames = x, assets/SNES/common\ntag = S\nid = filename\ncode = 8+8\nread = name none\nlists = libretro/libretro-database/master/cht/Nintendo - Super\nlicence = L\n'); gone = run(wasm, card, s); s.close()
    want(f'folder: and after a core is gone {said(gone)}', said(gone) == [f'Game Gear: 1 game {no}', f'NES: 1 game {no}'] and (c / 'gg/Uno (World).cht').exists() and (c / 'Super.system').exists())
    bare = work / 'bare'; (bare / 'Assets/gba/common').mkdir(parents=True); (bare / 'Assets/gba/common/a.gba').write_bytes(b'x'); (bare / 'Assets/gba/common/a.cht').write_bytes(own); s = Folders({}); log = run(wasm, bare, s); want('folder: nothing without a Cheat Manager', not said(log) and not (bare / 'Assets/cheats').exists())
    (bare / 'Assets/cheats/common').mkdir(parents=True); want('folder: said when there is no core at all', said(run(wasm, bare, s)) == [f'Game Boy Advance: 1 game {no}'] and (bare / F / 'gba/a.cht').exists())
    advice = lambda t: ('Install a core that supports cheats for your games' in t, 'Put your games on the SD card first' in t); shutil.copy(PLUGIN.parent / 'consoles/playstation.system', bare / 'Assets/cheats/common')
    want('folder: a core is what is missing', advice(run(wasm, bare, s)) == (True, False)); shutil.rmtree(bare / 'Assets/gba'); want('folder: games are what is missing', advice(run(wasm, bare, s)) == (False, True)); shutil.rmtree(bare / 'Assets/cheats')
    d = bare / 'Cores/a.GG'; d.mkdir(parents=True); (d / 'core.json').write_text((card / 'Cores/a.VB/core.json').read_text().replace('virtualboy', 'gg')); (d / 'data.json').write_text((card / 'Cores/a.VB/data.json').read_text()); (bare / 'Assets/gg/common').mkdir(parents=True); run(wasm, bare, s); want('folder: a core alone is enough for the folder', (bare / 'Assets/cheats/common').is_dir()); s.close()


FAULTS = {
    'codes_never': ('lib.rs', '    codes::save();\n', ''), 'codes_size': ('codes.rs', '|n| n.to_string()', '|_| String::new()'), 'asks_date': ('card.rs', 'size(path).is_some() && !is_dir(path)', 'path.is_file()'), 'asks_size': ('card.rs', 'let mut all = Vec::new(); fs::File::open(path)?.take(u64::MAX).read_to_end(&mut all)?; Ok(all)', 'fs::read(path)'),
    'codes_start': ('codes.rs', 'state(file).as_ref() == Some(at) && ', '{ let _ = at; true } && '), 'codes_image': ('codes.rs', ' && state(Path::new(image)).as_ref() == Some(there)', ' && { let _ = (image, there); true }'),
    'codes_cut': ('codes.rs', '(f.next().as_deref() == Some(".")).then_some(k)', 'Some(k)'), 'codes_form': ('codes.rs', 'text.strip_prefix(FORM)', 'text.split_once(\'\\n\').map(|t| t.1)'),
    'codes_gone': ('codes.rs', 'KNOWN.with_borrow(|k| k.1.iter()', 'KNOWN.with_borrow(|k| k.0.iter().flatten().chain(k.1.iter())'), 'codes_card': ('codes.rs', '"host/codes.txt"', '"pocket/Assets/cheats/common/codes.txt"'),
    'codes_none': ('cd.rs', 'look(image).ok_or(UNREAD)?', 'look(image).unwrap_or_default()'), 'codes_no_disc': ('cd.rs', 'codes::NONE => Err(UNREAD), ', ''), 'codes_no_cart': ('cart.rs', 'Some(code) if code != crate::codes::NONE =>', 'Some(code) =>'),
    'write_again': ('card.rs', 'read(path).is_ok_and(|d| d == data) { return Ok(()) }', 'false { return Ok(()) }'), 'write_never': ('card.rs', 'read(path).is_ok_and(|d| d == data) { return Ok(()) }', 'read(path).is_ok() { return Ok(()) }'),
    'rev_never': ('lib.rs', 'names[0].0.but_revision(&l.name)', 'false'), 'rev_any_console': ('lib.rs', ' || console.rules.kind != Some(convert::Kind::Gb)', ''), 'rev_program': ('lib.rs', 'cheats.retain(|c| convert::in_memory(&c.code, console.rules.cht));', ''),
    'rev_first': ('lib.rs', 'l.name.revision()).max()', 'l.name.revision()).min()'), 'rev_silent': ('lib.rs', 'r.revision.lines.push(', 'drop('), 'rev_half': ('convert.rs', 'words.iter().all(|w| w.len() == 8', 'words.iter().any(|w| w.len() == 8'),
    'rev_low': ('convert.rs', 'h >= 0x80', 'h >= 0x40'), 'rev_same': ('lists.rs', 'self.revision() != list.revision() && (', '('), 'rev_empty': ('lib.rs', 'if cheats.is_empty() { return r.unsure', 'if false { return r.unsure'), 'rev_langs': ('lists.rs', ' || a.no_languages(&b))', ')'),
    'loose_never': ('lists.rs', 'l.loose.is(&own)', 'false'), 'loose_numbers': ('lists.rs', ' && self.numbers == o.numbers', ''), 'loose_articles': ('lists.rs', ' || self.bare == o.bare && !self.bare.is_empty()', ''), 'loose_two': ('lists.rs', '(found.len() == 1)', '(!found.is_empty())'),
    'loose_region': ('lists.rs', '!self.regions().is_disjoint(&l.name.regions())', 'true'), 'renamed_never': ('lists.rs', 'r.0 == self.title', 'r.0 == "none"'),
    'accent_never': ('lists.rs', 'match bare(c) { "" => out.push(c)', 'match bare(c) { _ if true => out.push(c)'), 'accent_gone': ('lists.rs', 'b => out.push_str(b) } }', '_ => {} } }'),
    'whole_name': ('lib.rs', 'file.contains(" (Disc ") && self', 'self'), 'whole_discs': ('lib.rs', 'g.parts.len() > 1 && g.parts.iter().any(|p| p.code == code) &&', 'g.parts.iter().any(|p| p.code == code) &&'), 'whole_code': ('lib.rs', 'g.parts.len() > 1 && g.parts.iter().any(|p| p.code == code) &&', 'g.parts.len() > 1 &&'),
    'whole_lists': ('lib.rs', '!g.parts.iter().any(|p| p.code != code && self.lists', '!g.parts.iter().any(|p| false && p.code != code && self.lists'), 'whole_plus': ('lib.rs', 'format!("+{whole}")', '"+".into()'), 'whole_minus': ('lib.rs', 'format!("-{whole}")', '"-".into()'),
    'copies_one': ('lib.rs', 'if files.len() > 1 { files }', 'if !files.is_empty() { files }'),
    'copies_own': ('lib.rs', 'if files.is_empty() || lists::game_of(&data).is_some() {', 'if files.is_empty() {'),
    'copies_mark': ('lib.rs', 'format!("+{whole}")', 'format!("-{whole}")'),
    'copies_stay': ('lib.rs', 'if copies.is_empty() { fs::remove_file(&file)', 'if copies.is_empty() { fs::metadata(&file).map(|_| ())'),
    'copies_star': ('lib.rs', "{ '*' } else", "{ '+' } else"),
    'copies_star_all': ('lib.rs', 'g.started_as == file && g.parts.iter().any(|p| p.code != g.parts[0].code)', 'g.started_as == file'),
    'copies_two': ('lib.rs', '!self.console.revised && has(code) > 1', 'false'),
    'copies_disc': ('lib.rs', ' && !several(g)', ''),
    'copies_revision': ('lib.rs', 'lists::name(g).copy_of(&list) && ', ''),
    'copies_none': ('lib.rs', 'if fits.is_empty() && game.parts.iter().any(', 'if false && game.parts.iter().any('),
    'copies_line': ('lib.rs', ' && free(&l.0)', ''),
    'copies_game_line': ('lib.rs', ' && !copies.of(&file, code).contains(&game.started_as.as_str())', ''),
    'copies_folder': ('lib.rs', 'c.console.folder).eq_ignore_ascii_case(&parts[0])', 'c.console.folder).eq_ignore_ascii_case("nds")'),
    'copies_beta': ('lists.rs', '["beta", "proto"', '["proto"'), 'copies_rev': ('lists.rs', 't.starts_with("rev ") || [', '['), 'copies_v': ('lists.rs', "|| t.strip_prefix('v').is_some_and(|v| v.starts_with(|c: char| c.is_ascii_digit()))", ''),
    'dir_any': ('folder.rs', 'if !ids.iter().any(|p| p == "cheats") { return None }', ''), 'dir_self': ('folder.rs', 'p != "cheats" && p != "cheatmanager"', 'p != "cheats"'), 'dir_first': ('folder.rs', 'for id in ids { wants', 'for id in ids.into_iter().take(1) { wants'),
    'dir_make': ('folder.rs', 'if !found.is_empty() { let _ = card::make_dir(&common()); }', ''), 'dir_clean': ('lib.rs', '    folder::clean();\n', ''),
    'dir_clean_all': ('folder.rs', 'is_ok_and(|d| d.starts_with(MADE.as_bytes()))', 'is_ok()'), 'dir_case': ('folder.rs', 'Some(p.as_str()?.to_lowercase())).collect();\n    if', 'Some(p.as_str()?.to_string())).collect();\n    if'),
    'keep_not': ('lib.rs', 'Some(d) if console.form.cht => folder::keep(d, &off)', 'Some(d) if false => folder::keep(d, &off)'), 'keep_ours': ('lib.rs', 'lists::ours(&folder::all_off(data)) }', 'lists::ours(data) }'), 'keep_name': ('folder.rs', 'a.name == b.name && a.code == b.code', 'a.code == b.code'),
    'keep_code': ('folder.rs', 'a.name == b.name && a.code == b.code', 'a.name == b.name'), 'lang_any': ('lists.rs', '&& match (of(self), of(list))', '|| match (of(self), of(list))'), 'lang_english': ('lists.rs', 't.split(\',\').any(|t| t.starts_with("en"))', 'true'), 'lang_two': ('lib.rs', 'near.iter().all(|a| a.0.name == near[0].0.name)', 'true'),
    'lang_disc': ('lib.rs', '    if fits.is_empty() {\n        let near', '    if false {\n        let near'), 'lang_rest': ('lists.rs', ' && self.version().eq(list.version())', ''), 'lang_remark': ('lists.rs', 'if !remark(&tag) { tags.insert(tag); }', 'tags.insert(tag);'), 'remark_edc': ('lists.rs', 'tag == "edc" || ', ''), 'remark_plays': ('lists.rs', ' || tag.ends_with(" compatible")', ''), 'regions_order': ('lists.rs', 'tag.sort()', ''), 'parted_never': ('lists.rs', 'parted(&plain(title))', 'plain(title)'), 'parted_all': ('lists.rs', 'parted(&plain(title))', 'plain(title).replace(" ", "")'), 'lang_differ': ('lists.rs', '(a, b) => a == b', '_ => true'), 'lang_region': ('lists.rs', 'self.regions() == list.regions() && self.title', 'self.title'), 'lang_back': ('lists.rs', '(Some(t), None) | (None, Some(t))', '(Some(t), None)'),
    'keep_quiet': ('lib.rs', 'if !gone.is_empty() { r.gone', 'if false { r.gone'), 'keep_sha': ('lib.rs', 'lists::git_sha(&off)', 'lists::git_sha(&text)'),
    'mark_never': ('lib.rs', 'if folder::any_on(&data) { "*" }', 'if false { "*" }'), 'mark_tag': ('lib.rs', 'console.map_or("", |c| c.tag.as_str())', '""'), 'mark_kind': ('lib.rs', 'if card::is_file(&common.join(format!("{}.system", parts[0]))) {', 'if false {'),
    'switch_none': ('lib.rs', 'if let Some(d) = folder::with_switches(&data) {', 'if let Some(d) = folder::with_switches(&data).filter(|_| false) {'), 'switch_all': ('folder.rs', '.filter(|c| c.1.switch.is_none())', ''), 'switch_head': ('folder.rs', '    all.retain(|_, c| !c.code.is_empty());\n', ''),
    'switch_on': ('folder.rs', 'cheat{n}_enable = false{end}', 'cheat{n}_enable = true{end}'), 'switch_end': ('folder.rs', 'if !l.ends_with(b"\\n") { out.extend(end.as_bytes()) }', ''), 'switch_place': ('folder.rs', 'if last[&n] == i && missing', 'if missing'),
    'own_never': ('folder.rs', 'if found.is_empty() { return false }', 'return false;'), 'own_made': ('folder.rs', 'if data.starts_with(MARK) {', 'if false {'), 'own_junk': ('folder.rs', 'if cheats(&data).is_empty() { left', 'if false { left'),
    'own_ext': ('folder.rs', 'for n in [card::stem(&f), card::name(&f)] { games', 'for n in [card::stem(&f)] { games'), 'own_loose': ('folder.rs', 'found.extend(loose.into_iter()', 'found.extend(loose.into_iter().take(0)'), 'own_case': ('folder.rs', 'let stem = card::stem(path).to_lowercase();', 'let stem = card::stem(path);'),
    'file_read': ('folder.rs', '.filter(|c| !c.0.iter().any(|i| has_file(i, known)))', ''), 'file_move': ('folder.rs', '.filter(|i| !own || has_file(i, known))', ''), 'file_damaged': ('folder.rs', ' || card::is_file(&common().join(format!("{id}.system")))', ''),
    'file_known': ('folder.rs', 'let own = uses && ids', 'let own = ids'),
    'own_folder': ('folder.rs', 'if let Some(c) = consoles.iter().find(|c| folders', 'if let Some(c) = consoles.iter().filter(|_| false).find(|c| folders'), 'own_case': ('folder.rs', '.find(|n| n.eq_ignore_ascii_case(platform))', '.find(|_| false)'),
    'name_never': ('folder.rs', 'name.filter(|n| (1..=23)', 'name.filter(|n| false && (1..=23)'), 'name_long': ('folder.rs', '(1..=23)', '(1..=99)'), 'name_plain': ('folder.rs', "n.bytes().all(|b| (b' '..=b'~').contains(&b) && b != b'|')", 'true'), 'name_line': ('lib.rs', 'names.insert(parts[0].clone(), shown.clone());', ''), 'name_all': ('lib.rs', 'if !card::is_file(&common.join(format!("{}.system", parts[0]))) { names', 'if true { names'), 'name_sort': ('lib.rs', 'Some((shown.to_lowercase(), parts', 'Some((String::new(), parts'), 'own_code': ('lib.rs', 'codes.get(&(console.into(), game.into())).cloned()', 'codes.get(&(console.into(), game.into())).cloned().filter(|_| false)'),
    'own_waiting': ('folder.rs', 'if !consoles.iter().any(|c| card::name(&c.folder) == console) {', 'if false {'), 'own_kind': ('folder.rs', 'if card::is_file(&common().join(format!("{console}.system"))) { data } else', 'if card::is_dir(&common().join(format!("{console}.system"))) { data } else'), 'own_other': ('folder.rs', '.filter(|p| beside.is_none_or(|b| b == *p))', ''), 'own_long': ('folder.rs', '>= 236 { left', '>= 999 { left'),
    'own_late': ('lib.rs', '    if moved { list_games(&consoles, &copies()) }\n    let done', '    let done'), 'move_all': ('folder.rs', 'if beside.is_some() && folder_cores.is_empty() && !beside_cores.is_empty() {', 'if false {'), 'move_deaf': ('folder.rs', '} else if slot { c.1', '} else { c.1'), 'move_both': ('folder.rs', 'folder_cores.is_empty() && !beside_cores', '!beside_cores'),
    'move_none': ('folder.rs', 'folder_cores.is_empty() && !beside_cores.is_empty() {', 'folder_cores.is_empty() {'), 'move_warn': ('folder.rs', 'if beside.is_some() { lost', 'if false { lost'), 'move_over': ('folder.rs', 'if all_off(&d) != all_off(data) { return', 'if false { return'), 'move_same': ('folder.rs', 'if all_off(&d) != all_off(data) {', 'if d != data {'),
    'move_taken': ('folder.rs', 'Ok(_) if (card::is_file(&long) || card::is_dir(&long)) =>', 'Ok(_) if false =>'), 'move_two': ('folder.rs', 'fs::remove_file(from).map_err(|e| format!("it can', 'Ok(()).map_err(|e: std::io::Error| format!("it can'), 'move_undo': ('folder.rs', 'if card::is_file(from) { let _ = fs::remove_file(&to); }', ''), 'move_undo_name': ('folder.rs', 'if aside && !card::is_file(&to) {', 'if false {'),
    'move_first': ('folder.rs', 'if done.is_err() {\n', 'if done.is_err() && { let _ = fs::remove_file(from); true } {\n'), 'move_history': ('folder.rs', '.filter(|l| l.contains(ARROW))', '.filter(|_| false)'), 'spot_plain': ('folder.rs', 'Ok(d) if !crate::lists::placed(&d) => long,', 'Ok(_) if false => long,'), 'spot_back': ('folder.rs', '&& card::is_file(&folder.join(&long)) && fs', '&& false && fs'),
    'spot_lost': ('lib.rs', 'card::stem(&path).trim_end_matches(" (downloaded)")', '&card::stem(&path)'), 'half_repair': ('folder.rs', '&& !all.keys().any(|n| bad(*n))', ''), 'half_all': ('folder.rs', 'if bad(n) { Some(false) } else { None }', 'Some(false)'), 'half_word': ('folder.rs', '"true" | "1" => Some(true), "false" | "0" => Some(false), _ => None }', '"false" | "0" => Some(false), _ => Some(true) }'),
    'open_letters': ('fill.rs', ' && one.iter().all(|c| c.is_ascii_hexdigit()', ' && one.iter().all(|c| true || c.is_ascii_hexdigit()'), 'open_ask': ('fill.rs', "let open = one.contains(&b'?') || ", 'let open = '),
    'skipped_silent': ('lib.rs', 'for l in &skipped {', 'for l in Vec::<String>::new() {'), 'skipped_name': ('folder.rs', 'consoles.iter().any(|c| c.name.eq_ignore_ascii_case(name)) || ', ''),
    'skipped_folder': ('folder.rs', ' || !of.is_disjoint(&covered)', ''), 'skipped_twice': ('folder.rs', '.map(|p| card::stem(&p)).collect();\n        (!games', '.map(|p| card::name(&p)).collect();\n        (!games'),
    'skipped_advice': ('lib.rs', 'say(if skipped.is_empty() {', 'say(if true {'), 'skipped_first': ('lib.rs', 'say(if skipped.is_empty() {', 'say(if false {'), 'empty_count': ('lib.rs', 'with += usize::from(there(&r) > before);', 'with += 1;'), 'with_all': ('lib.rs', 'with += usize::from(any);', 'with += 1;'), 'with_seen': ('lib.rs', 'Some(there) => *there,', 'Some(_) => false,'), 'with_failed': ('lib.rs', 'let new = there(&r) > before;', 'let new = true;'),
    'empty_left': ('lib.rs', 'cheats.is_empty() && open + left_out > 0', 'cheats.is_empty() && open > 0'),
    'skipped_none': ('folder.rs', '(!games.is_empty()).then(', 'true.then('), 'skipped_bare': ('folder.rs', 'if !card::is_dir(&common()) { return Vec::new() }', ''),




    'beside_dashes': ('convert.rs', 'words.iter().any(|w| w.len() == 3)', 'true'), 'beside_split': ('convert.rs', 'words.iter().any(|w| w.len() == 3)', 'false'),
    'beside_gba': ('convert.rs', "!w.starts_with(['3', '7', '8', 'A', 'B', 'C'])", 'false'), 'beside_rom': ('convert.rs', '0xC0..=0xDF', '0..=0xFF'), 'beside_outside': ('convert.rs', '(b..b + 0x2000).contains(&at)', 'at >= b'),

    'no_same_disc': ('lib.rs', 'fits = fitting(Name::same_disc);', ''),
    'same_disc_any': ('lib.rs', 'a.1 == b.1 && a.0.name != b.0.name', 'false'),
    'same_disc_tags': ('lists.rs', "            && self.others().filter(|t| list.disc().is_some() || Some(*t) != self.disc()).eq(list.others())      // a list that names no disc is for all of them\n", ''),
    'other_disc': ('lists.rs', '(self.disc().is_none() || list.disc().is_none() || self.disc() == list.disc())', 'true'),
    'other_region': ('lists.rs', 'self.may_be(list) && !self.regions().is_empty()', 'self.may_be(list)'),
    'no_renames': ('lib.rs', ' else { renames(console, games, &codes, &mut r) }', ''),
    'rename_any': ('lib.rs', ' && !lists::name(g).other_version(&list)', ''),
    'rename_taken': ('lib.rs', '!named.iter().any(|(p, _, n)| n == g && card::name(p).ends_with(&format!("[{code}].cht"))) && ', ''),
    'rename_theirs': ('lists.rs', '(git_sha(body) == sha).then(|| Ours', '(true || git_sha(body) == sha).then(|| Ours'),
    'moved_quiet': ('lib.rs', '404 => Err(MOVED.into()),', ''),
    'overwrite': ('lib.rs', 'None => return r.kept.lines.push(file),', 'None => {}'),
    'unchecked_body': ('lib.rs', 'if lists::git_sha(&data) != list.sha', 'if false'),
    'always_fetch': ('lib.rs', 'data.starts_with(head.as_bytes()) && o.game', 'false && o.game'),
    'old_game_line': ('lib.rs', ' && data.starts_with(head.as_bytes()) && o.game.as_deref() == game', ''),
    'any_version': ('lists.rs', '&& self == list }', '&& (self == list || self.may_be2(list)) }\n    fn may_be2(&self, list: &Name) -> bool { self.title == list.title && !self.regions().is_disjoint(&list.regions()) }'),
    'whole_none': ('lists.rs', "Some(*t) != self.disc()", 'true'),
    'whole_any': ('lists.rs', '.filter(|t| list.disc().is_some() || Some(*t) != self.disc()).eq(list.others())', '.all(|t| list.others().any(|l| l == t) || Some(t) == self.disc())'),
    'whole_twice': ('lib.rs', 'fits.retain(|f| once.insert(&f.0.file));', 'fits.retain(|f| once.insert(&f.0.file) || true);'),
    'no_region_ok': ('lists.rs', '!self.tags.is_empty() && self == list', 'self == list || self.regions().is_empty() && self.title == list.title'),
    'no_unsure': ('lists.rs', '(a.is_empty() || b.is_empty() || !a.is_disjoint(&b))', 'a == b && false'),
    'case_counts': ('lists.rs', '.join(" ").to_lowercase()', '.join(" ")'),
    'no_game_line': ('lib.rs', '(one || codes[code].len() > 1)', '(one)'),
    'no_disc_line': ('lib.rs', '(one || codes[code].len() > 1)', '(codes[code].len() > 1)'),
    'sides_one': ('lib.rs', 'game.parts.len() > 1 && of.len() == 1', 'game.parts.len() > 1'),
    'cue_name': ('cd.rs', 'started_as: card::stem(&start)', 'started_as: parts[0].name.clone()'),
    'listed_twice': ('cd.rs', '.filter(|c| !listed.contains(c))', ''),
    'first_page': ('cd.rs', 'if len == 0 { at = (at / 2048 + 1) * 2048; continue }', 'if len == 0 { break }'),
    'mode1': ('cd.rs', '1 => 16, 2 => 24', '1 | 2 => 24'),
    'any_boot': ('cd.rs', "fits.then(|| ", "(b.len() > 6).then(|| "),
    'file_case': ('card.rs', 'name(p).to_lowercase() == want', 'name(p) == want'),
    'no_rename': ('cd.rs', '.or_else(|| card::find(folder, &format!("{}.bin", card::stem(cue))))', ''),
    'refused_ok': ('lib.rs', '        403 | 429 =>', '        429 =>'),
    'hash_remarks': ('lists.rs', 'const GAME: &str = "; game = ";', 'const GAME: &str = "# game = ";'),
    'one_folder': ('consoles.rs', 'for folder in &self.games {', 'for folder in &self.games[1..] {'),
    'folder_twice': ('consoles.rs', '.filter(|g| seen.insert(', '.filter(|g| true || seen.insert('),
    'nes_compare': ('convert.rs', '(n[7] & 7) << 4 | (n[6] & 8)', '(n[7] & 7) << 4 | (n[7] & 8)'),
    'nes_letters': ('convert.rs', 'APZLGITYEOXUKSVN', 'APZLGITYEOXUKSNV'),
    'snes_bits': ('convert.rs', '(g & 0x3C) << 14', '(g & 0x3C) << 13'),
    'genesis_bits': ('convert.rs', '(n[5] >> 1) << 8', '(n[5] >> 2) << 8'),
    'gb_compare': ('convert.rs', '^ 0xBA', '^ 0xAB'),
    'gb_order': ('convert.rs', "hex(&s[6..])? << 8 | hex(s.get(4..6)?)?", "hex(s.get(4..6)?)? << 8 | hex(&s[6..])?"),
    'gb_bank': ('convert.rs', 'b & 15,', 'b & 0,'),
    'gb_any': ('convert.rs', '_ => return None };\n            code(0, bank', '_ => 0 };\n            code(0, bank'),
    'space_any': ('convert.rs', "if !(4..8).contains(&w.len()) || v.len() != 2 && (v.len() != 4 || kind != Kind::Genesis) { return None }", ''),
    'half_cheat': ('convert.rs', 'if let Some((a, v)) = w.split_once(\':\') { out.push(pair(a, v)?); continue }\n', 'if let Some((a, v)) = w.split_once(\':\') { out.push(pair(a, v)?); continue }\n        if w.starts_with("QQ") { continue }\n'),
    'left_quiet': ('convert.rs', 'None => left_out += 1 }', 'None => {} }'),
    'no_base': ('convert.rs', 'r.base?.checked_add', 'r.base.unwrap_or(0).checked_add'),
    'wrong_end': ('convert.rs', 'if first_low == r.big { (v as u16)', 'if first_low != r.big { (v as u16)'),
    'long_end': ('convert.rs', 'if first_low == r.big { v.swap', 'if first_low != r.big { v.swap'),
    'whole_byte': ('convert.rs', '1 if part => ', '1 if false => '),
    'then_alone': ('convert.rs', 'lines && kind > 3)', 'false)'),
    'counts_too': ('convert.rs', 'if number("cheat_type", 1)? != 1 { return None }', ''),
    'row_words': ('convert.rs', ' || bytes > 1 && times > 1 ', ' '),
    'row_step': ('convert.rs', 'n.checked_mul(step)?', 'n'),
    'zx_ask': ('convert.rs', 'if value == 256', 'if value == 999'),
    'zx_bank': ('convert.rs', ' || w[1] != "8"', ''),
    'long_line': ('convert.rs', 'const LINE: usize = 900;', 'const LINE: usize = 9000;'),
    'same_twice': ('convert.rs', '{ continue }\n            if !device', '{ }\n            if !device'),
    'rumble': ('lists.rs', 'if named.to_lowercase().starts_with("rumble") { return None }', ''),
    'device_name': ('lists.rs', '"action replay", ', ''),
    'buttons_down': ('fill.rs', 'second >> i & 1 == 0', 'true'), 'buttons_looked': ('fill.rs', 'second >> (16 + i) & 1 == 0', 'true'), 'buttons_nested': ('fill.rs', 'held.push(b) } },', 'held.push(b) } done(&mut held) },'), 'buttons_first': ('fill.rs', '"Select", "Start", "L", "R"', '"-", "-", "-", "-"'),
    'buttons_twice': ('fill.rs', '!combo.is_empty() && !found.contains(&combo)', '!combo.is_empty()'), 'buttons_said': ('fill.rs', '.all(|b| said.iter().any(|s| s == b))', '.all(|_| false)'), 'buttons_word': ('fill.rs', 'if first.len() == 1 {', 'if false {'), 'buttons_many': ('fill.rs', 'combos.join(", ").len() > 120', 'combos.join(", ").len() > 240'),
    'buttons_long': ('fill.rs', 'LONGEST: usize = 255', 'LONGEST: usize = 290'), 'buttons_letter': ('fill.rs', 'while !name.is_char_boundary(to) { to -= 1 }', ''), 'buttons_told': ('lists.rs', 'if named > 0 {', 'if false {'), 'buttons_again': ('lib.rs', 'c.left_out + c.named == 0', 'c.left_out == 0'),
    'rom_named': ('lib.rs', '!console.revised && ', ''), 'rom_revision': ('cart.rs', 'if r > 0 {', 'if r > 1 {'),
    'rom_any': ('cart.rs', 'r < 10 && c.iter().all(|b| b.is_ascii_uppercase() || b.is_ascii_digit())', 'r < 10'),
    'joined_always': ('lib.rs', 'return r.same.lines.push(shown),\n            Some(_) if', '{}\n            Some(_) if'),
    'joined_never': ('lists.rs', 'shas.join(" ")', 'shas.len()'),
    'joined_theirs': ('lib.rs', 'None => return r.kept.lines.push(shown),', 'None => {}'),
    'gone_quiet': ('lib.rs', 'if console.by_name { without_game(console, games, &mut r) } else', 'if console.by_name {} else'),
    'no_manager': ('lib.rs', 'if consoles.is_empty() && wrong.is_empty() {', 'if false {'),
    'no_long': ('fill.rs', 'CHEATS_HELD: usize = 2400', 'CHEATS_HELD: usize = 20000'),
    'no_codes_long': ('fill.rs', 'needs <= left; left', 'true; left'), 'codes_long_early': ('fill.rs', 'needs <= left; left', 'needs < left; left'), 'long_names': ('fill.rs', '{ 33 } else { 255 }', '{ 255 } else { 255 }'),
    'open_joined': ('lib.rs', 'cheats.retain(|c| console', 'cheats.retain(|c| true || console'),
    'open_first_line': ('fill.rs', 'c.1 += n, None =>', '{ c.1 += n; c.2 = false } None =>'),
    'open_name': ('fill.rs', '"desc" => c.0 = value,', '"desc" => { c.2 |= value.contains("??"); c.0 = value }'),
    'open_numbers': ('fill.rs', 'text.extend(i.to_string().as_bytes());', 'let _ = i; text.extend(&line[at..at + len]);'),
    'open_count': ('fill.rs', 'format!("cheats = {}", new.len())', 'format!("cheats = {}", cheats.len())'),
    'open_empty': ('lib.rs', 'if cut.kept.is_empty() {', 'if false {'),
    'open_blank': ('fill.rs', "s.first() != Some(&b'?')", "true"),
    'open_kind': ('fill.rs', '&& self.types[kind])', '&& (self.types[kind] || true))'),
    'old_mark': ('lists.rs', '"; Placed by the plugin Cheat lists, "', '"; Placed by "'), 'old_mark_4': ('lists.rs', '"; Placed by the plugin Update Game Cheats, "', '"; Placed by "'), 'old_mark_3': ('lists.rs', '"; Placed by the plugin Download Game Cheats, "', '"; Placed by "'), 'old_mark_2': ('lists.rs', '"; Placed by the plugin Download game cheats, "', '"; Placed by "'),
    'open_max': ('fill.rs', '<= self.max)', '<= self.max + 1)'), 'open_end': ('fill.rs', '!plain(codes).ends_with(e.as_str())', 'false'), 'open_end_twice': ('fill.rs', '!plain(codes).ends_with(e.as_str())', 'true'),
    'open_short': ('fill.rs', "let c = *s.first()?;", "let Some(&c) = s.first() else { break };"), 'open_junk': ('fill.rs', "None => return None }", "None => {} }"),
    'open_key': ('lists.rs', 'c.form.key, ', '"", '),
    'early': ('cd.rs', 'if plain { PLAIN }', 'if false { PLAIN }'), 'early_any': ('cd.rs', 'if plain { PLAIN }', 'if true { PLAIN }'),
    'games_none': ('lib.rs', '    if there { list_games(&consoles, &copies()) }\n', ''), 'games_root': ('lib.rs', 'parts.len() < 2 || path', 'path'), 'games_long': ('lib.rs', '|| path.len() >= 236', ''), 'games_order': ('lib.rs', '    paths.sort();\n', ''),
    'copy_never': ('lib.rs', 'console.backup.as_ref().and_then(', 'console.backup.as_ref().filter(|_| false).and_then('), 'copy_older': ('lib.rs', 'Some(o) if source.copy.is_some() && o.sha', 'Some(o) if false && o.sha'), 'copy_older_name': ('lib.rs', 'Some(_) if source.copy.is_some() =>', 'Some(_) if false =>'),
    'copy_there': ('lib.rs', 'if there { return Err', 'if false { return Err'), 'copy_single': ('lib.rs', 'let Some(copy) = &self.console.backup else', 'let Some(copy) = self.console.backup.as_ref().filter(|_| false) else'), 'copy_sha': ('lib.rs', 'Ok((data, l.sha.clone()))', 'Ok((data, list.sha.clone()))'),
    'copy_asks_on': ('lib.rs', 'if e == LIMIT { self', 'if false { self'), 'copy_quiet': ('lib.rs', 'if !from.is_empty() { report', 'if false { report'), 'copy_silent': ('lib.rs', 'if !from.is_empty() { say', 'if false { say'), 'copy_damaged': ('lib.rs', 'if lists::git_sha(&data) != list.sha', 'if false'), 'copy_part': ('lib.rs', 'if tree.truncated', 'if false'),
    'copy_empty': ('lib.rs', 'if lists.is_empty() { return', 'if false { return'), 'copy_goes_on': ('lib.rs', 'those that are there keep working.", console.name)); return false }', 'those that are there keep working.", console.name)); return true }'),
    'unused_listed': ('lib.rs', '.kept.is_empty())) { return None }', '.kept.is_empty())) {}'), 'unused_changed': ('lib.rs', 'lists::ours(&data).is_some_and(|o| fill::cut(&o.body, &c.form).kept.is_empty())', 'fill::cut(&data, &c.form).kept.is_empty()'), 'unused_all': ('lib.rs', '.kept.is_empty())) { return None }', '.left_out > 0)) { return None }'), 'games_last': ('lib.rs', '.map_or(text.is_empty(), |d|', '.map_or(true, |d| text.is_empty() ||'),
    'own_copy': ('consoles.rs', 'None => lists.copy()', 'None => None'), 'own_owner': ('consoles.rs', '{BACKUP}/{}/{}", self.repo,', '{BACKUP}/{}/{}", self.repo.rsplit(\'/\').next()?,'), 'own_first': ('consoles.rs', 'Some(b) => Place::new(&b), None', 'Some(_) => lists.copy(), None'),
    'no_core': ('lib.rs', 'say(if card::is_dir(&Path::new(card::CARD).join("Assets/cheats/common"))', 'say(if card::is_dir(&Path::new(card::CARD).join("Assets/cheats/nothing"))'), 'busy_files': ('card.rs', 'crate::busy(|| format!("still looking, {} games and playlists so far", found.len()))', ''), 'busy_read': ('cd.rs', 'crate::busy(|| format!("reading the games\' codes: {n} of {all}"));', 'let _ = (n, all);'), 'busy_checked': ('lib.rs', 'busy(|| format!("{n} of {} games checked", games.len()));', 'let _ = n;'), 'busy_always': ('lib.rs', 't.elapsed().as_millis() >=', 't.elapsed().as_millis() + 99999 >='), 'busy_start': ('lib.rs', 'if !consoles.is_empty() { say("\\nLooking for games on the SD card ...") }', ''),
    'window_all': ('lib.rs', 'k.show(&mut report, false)', 'k.show(&mut report, true)'), 'window_none': ('lib.rs', 'k.show(&mut report, true)', 'k.show(&mut report, false)'), 'count_kept': ('lib.rs', 'r.same.lines.len() + r.kept.lines.len()));', 'r.same.lines.len()));'),
    'open_quiet': ('lib.rs', 'if cut.left_out > 0 { r.open', 'if false { r.open'),
}


def one(wasm, src=PLUGIN / 'src'):
    with tempfile.TemporaryDirectory() as t: return check(wasm, Path(t), src)


def fault(name, work, builds):
    file, old, new = FAULTS[name]; d = work / name; out = builds.get()       # a folder of builds: the libraries in it stay for the next fault
    try: return fault_in(name, d, file, old, new, out)
    finally: builds.put(out); shutil.rmtree(d, ignore_errors=True)


def half_run(work):
    out = work / 'half build'; d = work / 'half'; bad = []; shutil.copytree(PLUGIN, d, ignore=shutil.ignore_patterns('tests', 'host', 'target')); (d.parent / 'consoles').exists() or shutil.copytree(PLUGIN.parent / 'consoles', d.parent / 'consoles')
    p = d / 'src/card.rs'; s = p.read_text(); old = 'f.write_all(data)?;'; assert s.count(old) == 1; p.write_text(s.replace(old, 'f.write_all(&data[..data.len() - 1])?;'))
    subprocess.run(['cargo', 'build', '--release', '--locked', '--offline', '-j', '2'], cwd=d, env=os.environ | {'CARGO_TARGET_DIR': str(out)}, check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as t: half_writes(lambda what, ok: ok or bad.append(what), out / 'wasm32-wasip1/release/plugin.wasm', Path(t))
    return bad


def fault_in(name, d, file, old, new, out):
    wasm = out / 'wasm32-wasip1/release/plugin.wasm'; wasm.unlink(missing_ok=True)
    (d.parent / 'consoles').exists() or shutil.copytree(PLUGIN.parent / 'consoles', d.parent / 'consoles', dirs_exist_ok=True)
    shutil.copytree(PLUGIN, d, ignore=shutil.ignore_patterns('tests', 'host', 'target'))
    p = d / 'src' / file; s = p.read_text()
    if s.count(old) != 1: return f'WRONG {name}: its place occurs {s.count(old)} times'
    p.write_text(s.replace(old, new))
    r = subprocess.run(['cargo', 'build', '--release', '--locked', '--offline', '-j', '2'], cwd=d, env=os.environ | {'CARGO_TARGET_DIR': str(out)}, capture_output=True, text=True)
    if r.returncode: return f'WRONG {name}: does not build: {r.stderr[-500:]}'
    try: bad = one(wasm, d / 'src')
    except subprocess.TimeoutExpired as e: bad = [f'it never ends ({e.timeout:.0f} s)']
    except (AssertionError, OSError, LookupError, ValueError, TypeError) as e: bad = [f'the check could not go on: {e}'.replace('\n', ' ')]     # what it looks for is not there
    return f'ok    {name}: caught, {bad[0][:150]}' if bad else f'WRONG {name}: not caught'


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--faults', action='store_true'); a.add_argument('--only', default='', help='these faults, with commas'); a.add_argument('--jobs', type=int, default=4); a.add_argument('--runtime', type=Path, help="another Extism runtime: pupdate's own libextism.so, which it unpacks below ~/.net/pupdate"); a = a.parse_args()
    if a.runtime:       # the extism package with that library in it, for every run
        import atexit, extism_sys; d = tempfile.mkdtemp(); atexit.register(shutil.rmtree, d, True); shutil.copytree(Path(extism_sys.__file__).parent, Path(d) / 'extism_sys'); so = Path(d) / 'extism_sys' / 'libextism_sys.so'; so.unlink(); shutil.copyfile(a.runtime, so)
        os.environ['PYTHONPATH'] = d
    subprocess.run(['sh', 'scripts/build.sh'], cwd=PLUGIN, check=True, capture_output=True)
    bad = one(PLUGIN / 'target/wasm32-wasip1/release/plugin.wasm')
    if str(Path.home()).encode() in (PLUGIN / 'target/wasm32-wasip1/release/plugin.wasm').read_bytes(): bad.append('the home folder is in plugin.wasm')
    for b in bad: print('WRONG', b)
    print('the plugin:', 'WRONG' if bad else 'ok')
    if bad: return 1
    if a.faults:
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as t, ThreadPoolExecutor(a.jobs) as pool:
            got, builds = [], queue.Queue(); bad = half_run(Path(t)); print('half writes:', 'WRONG' if bad else 'ok', *bad)
            if bad: return 1
            [builds.put(Path(t) / f'builds-{i}') for i in range(a.jobs)]
            for g in pool.map(lambda n: fault(n, Path(t), builds), sorted((f for f in FAULTS if not a.only or f in a.only.split(',')), key=lambda f: not f.startswith(('copies', 'whole')))): got.append(g); print(g, flush=True)
        wrong = sum(g.startswith('WRONG') for g in got); print(f'{len(got) - wrong} of {len(got)} faults caught')
        return int(wrong > 0)


if __name__ == '__main__': sys.exit(main())
