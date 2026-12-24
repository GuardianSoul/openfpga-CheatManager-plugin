#!/usr/bin/env python3
"""Checks scripts/copy_lists.py on a small made-up collection, without a connection, with faults it must catch."""
import json, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; SCRIPT = (ROOT / 'scripts/copy_lists.py').read_text(); AT = 'backup/libretro/libretro-database'
FAULTS = {'mark': ('0o755 if n in marked else 0o644', '0o644'), 'all_again': (' and sum_of(f.read_bytes()) == sha}', ' and False}'), 'old_kept': (' and sum_of(f.read_bytes()) == sha}', '}'), 'address': (', env=ENV)', ')'), 'names': ("shutil.move(src / PATH / n, new / PATH / n)", "shutil.move(src / PATH / n, new / PATH / n.lower())"), 'old_stays': ("shutil.rmtree(out)", "shutil.copytree(out, new, dirs_exist_ok=True); shutil.rmtree(out)"),
          'mine': ("if out.exists() and any", "if False and any"), 'unsaved': ("and git(top, 'status', '--porcelain', '--', AT): sys", "and None: sys"), 'licence': ("if 'ShareAlike 4.0' not in", "if False and 'x' not in"),
          'line_ends': ("write_text('* -text\\n')", "write_text('* text=auto\\n')"), 'no_credit': ('all credit is theirs', ''), 'index': ("'tree': l}", "'tree': l[1:]}"), 'lists_only': ("if r]\n        files", "if r and r.endswith('.cht')]\n        files"),
          'one_platform': ("sys.exit(f'no lists in {PATH}, links", "None or (f'{PATH}, links"), 'others_work': ("f'Cheat lists of {REPO} {commit[:10]}, {date}', '--', AT)", "f'Cheat lists of {REPO} {commit[:10]}, {date}', '-a')"), 'place': ("AT = f'backup/{REPO}'", "AT = f'backup/{REPO.split(\"/\")[1]}'")}


def check(script, t):
    bad = []; src, top = t / 'src', t / 'plugin'; out = top / AT; g = lambda at, *a: subprocess.run(['git', '-C', str(at), '-c', 'user.name=x', '-c', 'user.email=x@x', *a], check=True, capture_output=True).stdout
    files = {'Sony - PlayStation/Spyro (USA) (GameShark).cht': b'cheats = 1\r\n', "Sony - PlayStation/Pok\u00e9 & What's Up! (Europe).cht": b'cheats = 2\n\r\n', 'Sony - PlayStation/Gone (USA).cht': b'x\n', 'Sega - Mega Drive - Genesis/Sonic (World).cht': b'y\r\n',
             'Sega - Mega Drive - Genesis/README.md': b'about\n', 'DOS/Doom.cht': b'z'}
    def put():
        for n, b in files.items(): (src / 'cht' / n).parent.mkdir(parents=True, exist_ok=True); (src / 'cht' / n).write_bytes(b); (src / 'cht' / n).chmod(0o755 if 'Spyro' in n else 0o644)
        g(src, 'add', '-A'); g(src, 'commit', '-q', '-m', 'a')
    src.mkdir(); g(src, 'init', '-q', '-b', 'master'); g(src, 'config', 'uploadpack.allowFilter', 'true'); (src / '.gitattributes').write_text('* -text\n'); (src / 'COPYING').write_text('Attribution-ShareAlike 4.0 International\n'); (src / 'rdb').mkdir(); (src / 'rdb/big').write_text('not cheats'); put()
    # the plugin's repository, with work of its own that isn't committed
    top.mkdir(); g(top, 'init', '-q', '-b', 'main'); (top / 'plugin.rs').write_text('1'); (top / '.gitignore').write_text('*.cht\n'); g(top, 'add', '-A'); g(top, 'commit', '-q', '-m', 'mine'); (top / 'plugin.rs').write_text('2')
    (t / 'c.py').write_text(script); env = os.environ | {f'GIT_{r}_{k}': v for r in ('AUTHOR', 'COMMITTER') for k, v in (('NAME', 'x'), ('EMAIL', 'x@x'))}
    run = lambda to: subprocess.run([sys.executable, str(t / 'c.py'), str(to), '--source', src.as_uri()], capture_output=True, text=True, env=env)
    tree = lambda at, p: {r.split('\t')[1].removeprefix(p + '/'): r.split()[2] + r[:6] for r in g(at, 'ls-tree', '-r', '-z', 'HEAD', '--', p).decode().split('\0') if r}
    def same(what):
        orig, blobs = tree(src, 'cht'), tree(top, AT + '/cht'); index = {n: s for n, s in blobs.items() if '/' not in n}; blobs = {n: s for n, s in blobs.items() if '/' in n}
        if blobs != orig or set(orig) != set(files): bad.append(f'{what}: the committed files differ: {sorted(set(blobs) ^ set(orig))}')
        if {str(p.relative_to(out / 'cht')): p.read_bytes() for p in (out / 'cht').glob('*/*')} != files: bad.append(f'{what}: the files on the disk differ')
        if set(index) != {n.split('/')[0] + '.json' for n in files}: bad.append(f'{what}: an index for each platform: {sorted(index)}')
        for n in index:
            if {e['path']: e['sha'] for e in json.loads((out / 'cht' / n).read_text(encoding='utf-8'))['tree']} != {k.split('/')[1]: s[:-6] for k, s in orig.items() if k.startswith(n[:-5] + '/') and k.endswith('.cht')}: bad.append(f'{what}: the index {n}')
        text = (out / 'README.md').read_text(encoding='utf-8')
        if not all(w in text for w in ('libretro/libretro-database', 'CC BY-SA 4.0', 'credit is theirs', 'Changes: none', g(src, 'rev-parse', 'HEAD').decode().strip(), '| [DOS](cht/DOS) | 1 |')): bad.append(f'{what}: the README')
        if (out / 'rdb').exists() or 'ShareAlike' not in (out / 'LICENSE').read_text() or g(top, 'remote'): bad.append(f'{what}: other files')
        if (top / 'plugin.rs').read_text() != '2' or g(top, 'show', 'HEAD:plugin.rs') != b'1' or g(top, 'status', '--porcelain').strip() != b'M plugin.rs': bad.append(f"{what}: the plugin's own work was touched")
    r = run(top)
    if r.returncode: return [r.stderr[-300:]]
    if set(g(top, 'log', '-1', '--format=%ae%n%ce').decode().split()) != {'425591+GuardianSoul@users.noreply.github.com'}: bad.append('another mail address in the commit')
    if '; 6 fetched)' not in r.stdout: bad.append(f'first: {r.stdout}')
    same('first'); files['Sega - Mega Drive - Genesis/Sonic (World).cht'] = b'changed'; files.pop('Sony - PlayStation/Gone (USA).cht'); (src / 'cht/Sony - PlayStation/Gone (USA).cht').unlink(); files.pop('DOS/Doom.cht'); (src / 'cht/DOS/Doom.cht').unlink(); files['Sony - PlayStation/New (Japan).cht'] = b'n'; files['DOS/Quake.cht'] = b'q'; put()
    r = run(top); same('refreshed'); n = g(top, 'rev-list', '--count', 'HEAD')
    if '; 3 fetched)' not in r.stdout or '; 0 fetched)' not in run(top).stdout: bad.append(f'only what is new: {r.stdout}')
    if g(top, 'rev-list', '--count', 'HEAD') != n: bad.append('nothing new, yet a commit')
    (out / 'README.md').write_text('edited'); r = run(top)
    if not r.returncode or (out / 'README.md').read_text() != 'edited': bad.append('changes that are not committed were lost')
    g(top, 'checkout', '-q', '--', AT); (t / 'mine' / AT).mkdir(parents=True); (t / 'mine' / AT / 'a.txt').write_text('a'); r = run(t / 'mine')
    if not r.returncode or len(list((t / 'mine' / AT).iterdir())) != 1: bad.append("somebody's folder was changed")
    (src / 'COPYING').write_text('All rights reserved'); g(src, 'commit', '-qam', 'c'); r = run(top)
    if not r.returncode: bad.append('another licence was not noticed')
    (src / 'COPYING').write_text('ShareAlike 4.0'); g(src, 'rm', '-rq', 'cht'); (src / 'cht').mkdir(); (src / 'cht/x.txt').write_text('x'); g(src, 'add', '-A'); g(src, 'commit', '-qm', 'd'); before = tree(top, AT); r = run(top)
    if not r.returncode or tree(top, AT) != before: bad.append('an empty collection took the lists away')
    return bad


def one(script):
    with tempfile.TemporaryDirectory() as t:
        try: return check(script, Path(t))
        except (subprocess.CalledProcessError, OSError, ValueError) as e: return [f'could not go on: {e}'[:200]]


bad = one(SCRIPT); wrong = len(bad)
print('the copy:', 'ok' if not bad else bad)
if f"BACKUP: &str = \"GuardianSoul/openfpga-CheatManager-plugin/main/backup\"" not in (ROOT / 'plugin/src/consoles.rs').read_text(): print('WRONG  the plugin looks elsewhere'); wrong += 1
for old, _ in FAULTS.values(): assert SCRIPT.count(old) == 1, old
with ThreadPoolExecutor(4) as pool:
    for n, b in zip(FAULTS, pool.map(lambda f: one(SCRIPT.replace(*f)), FAULTS.values())): wrong += not b; print('ok    ' if b else 'WRONG ', n, b[0][:130] if b else 'not caught')
sys.exit(wrong > 0)
