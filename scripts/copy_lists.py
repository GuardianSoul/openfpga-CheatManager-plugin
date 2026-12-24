#!/usr/bin/env python3
"""Makes or refreshes the copy of all cheat lists that the plugin uses when the original can't be reached (docs/plugin.md). One command, for every platform:
  python3 scripts/copy_lists.py REPO
REPO is the plugin's repository (or any folder); the copy goes in its folder backup/. It fetches the collection's index and then, in one go, only the files that are new or changed.
Every file is checked; the result is committed there and not pushed."""
import argparse, collections, hashlib, json, os, shutil, subprocess, sys, tempfile, urllib.parse
from pathlib import Path

REPO, BRANCH, PATH, LICENCE = 'libretro/libretro-database', 'master', 'cht', 'CC BY-SA 4.0'
AT = f'backup/{REPO}'       # the plugin looks here: BACKUP in plugin/src/consoles.rs
README = """# Cheat lists, a copy

An unchanged copy of the folder `{path}` of [{repo}](https://github.com/{repo}), all platforms, with its folder and file names.
The lists were collected and are kept by the libretro project and its contributors; all credit is theirs. Please send corrections there.

- Licence: {licence}, see [LICENSE](LICENSE). It is for this folder only, not for the plugin's own code
- Taken from commit [`{short}`](https://github.com/{repo}/tree/{commit}/{path}) of {date}
- Changes: none; {count:,} files, {size:,} bytes, each checked against the checksum in that commit
- Added beside the folders: `{path}/<platform>.json`, their files with Git checksums

The plugin Update Cheat Files uses this copy only when the original can't be reached. It is no part of what Pocket Sync and pupdate install.

| Platform | Lists |
|---|---|
{table}"""
WHO, MAIL = 'GuardianSoul', '425591+GuardianSoul@users.noreply.github.com'       # the copy is meant to be public: GitHub's address without the real one
ENV = os.environ | {f'GIT_{r}_{k}': v for r in ('AUTHOR', 'COMMITTER') for k, v in (('NAME', WHO), ('EMAIL', MAIL))}


def git(at, *a): return subprocess.run(['git', '-C', str(at), *a], check=True, capture_output=True, env=ENV).stdout


def sum_of(b): return hashlib.sha1(b'blob %d\0' % len(b) + b).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('repo', type=Path); p.add_argument('--source', help='another place to clone from (tests)'); a = p.parse_args()
    top = a.repo.resolve(); out = top / AT
    if out.exists() and any(out.iterdir()) and not list(out.glob(f'{PATH}/*.json')): sys.exit(f'{out} is not empty and not a copy made by this script; nothing was changed')
    if (top / '.git').exists() and git(top, 'status', '--porcelain', '--', AT): sys.exit(f'{out} has changes that are not committed; nothing was changed')
    with tempfile.TemporaryDirectory(dir=top.parent) as t:
        src = Path(t) / 'src'
        subprocess.run(['git', '-c', 'core.autocrlf=false', 'clone', '-q', '--depth', '1', '--filter=blob:none', '--no-checkout', '--branch', BRANCH, a.source or f'https://github.com/{REPO}', str(src)], check=True)
        rows = [r.split('\t', 1) for r in git(src, 'ls-tree', '-r', '-z', f'HEAD:{PATH}').decode().split('\0') if r]
        files = [(n, m.split()[2]) for m, n in rows if m.split()[1] == 'blob' and m[:2] == '10']; lists = collections.defaultdict(list)
        for n, sha in files:
            if n.endswith('.cht') and n.count('/') == 1: lists[n.split('/')[0]].append({'path': n.split('/')[1], 'sha': sha})
        texts = [n for n in git(src, 'ls-tree', '-z', '--name-only', 'HEAD').decode().split('\0') if n in ('COPYING', 'LICENSE', 'LICENSE.md', 'COPYING.md')]
        if not lists or not texts or len(files) != len(rows): sys.exit(f'no lists in {PATH}, links among them, or no licence text; nothing was changed')
        here = {n for n, sha in files if (f := out / PATH / n).is_file() and sum_of(f.read_bytes()) == sha}; size = 0
        paths = Path(t) / 'paths'; paths.write_bytes(b'\0'.join([texts[0].encode(), *(f'{PATH}/{n}'.encode() for n, _ in files if n not in here)]))
        git(src, '--literal-pathspecs', 'checkout', 'HEAD', f'--pathspec-from-file={paths}', '--pathspec-file-nul')
        for n in here: (src / PATH / n).parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(out / PATH / n, src / PATH / n)
        for n, sha in files:
            b = (src / PATH / n).read_bytes(); size += len(b)
            if sum_of(b) != sha: sys.exit(f'{n} arrived damaged; nothing was changed')
        licence = (src / texts[0]).read_text(encoding='utf-8')
        if 'ShareAlike 4.0' not in licence: sys.exit(f'{texts[0]} is no longer {LICENCE}: look at it first; nothing was changed')
        commit, date = git(src, 'log', '-1', '--format=%H %cs').decode().split(); new = Path(t) / 'new'; (new / PATH).mkdir(parents=True)
        marked = {n for m, n in rows if m.startswith('100755')}
        for n, _ in files: (src / PATH / n).chmod(0o755 if n in marked else 0o644); (new / PATH / n).parent.mkdir(parents=True, exist_ok=True); shutil.move(src / PATH / n, new / PATH / n)
        for n, l in lists.items(): (new / PATH / f'{n}.json').write_text(json.dumps({'tree': l}, ensure_ascii=False, indent=0) + '\n', encoding='utf-8')
        (new / 'LICENSE').write_text(licence, encoding='utf-8'); (new / '.gitattributes').write_text('* -text\n')       # the bytes stay as they are
        table = ''.join(f'| [{n}]({PATH}/{urllib.parse.quote(n)}) | {len(l):,} |\n' for n, l in sorted(lists.items()))
        (new / 'README.md').write_text(README.format(path=PATH, repo=REPO, licence=LICENCE, commit=commit, short=commit[:10], date=date, count=len(files), size=size, table=table), encoding='utf-8')
        top.mkdir(parents=True, exist_ok=True)
        if not (top / '.git').exists(): git(top, 'init', '-q', '-b', 'main')
        if out.exists(): shutil.rmtree(out)
        out.parent.mkdir(parents=True, exist_ok=True); shutil.move(new, out)
    git(top, 'add', '-f', '-A', '--', AT)
    if git(top, 'status', '--porcelain', '--', AT): git(top, 'commit', '-q', '-m', f'Cheat lists of {REPO} {commit[:10]}, {date}', '--', AT)
    print(f'{sum(map(len, lists.values())):,} lists of {len(lists)} platforms ({len(files):,} files, {size:,} bytes; {len(files) - len(here):,} fetched), {REPO} {commit[:10]} of {date}, in {out}. Not pushed.')


if __name__ == '__main__': main()
