"""Check, package and release a game's mod. Stdlib only (runs on the CI runner's Python 3.12 too).

usage:
  python scripts/release.py check   <game> <version>     checks only (game = tag prefix, e.g. smbw)
  python scripts/release.py package <game> <version>     checks + dist/<zip> + dist/notes.md, built from HEAD
  python scripts/release.py publish <game> <version>     tag HEAD and push it, wait for the workflow's release,
                                                         then commit and push the README Download links
  python scripts/release.py links   <game> <version>     only the last step (if publish stopped waiting); it also
                                                         collapses the older releases' notes
  python scripts/release.py collapse <game> <version> [--dry-run]
                                                         fold the notes of every release older than <version>
  python scripts/release.py ci <tag>                     used by .github/workflows/release.yml

The Download links change only after the release and its zip exist, so a failed workflow never leaves a dead link.
A version with a suffix (1.1.0-rc.1) is a pre-release: the links are left alone and no notes are collapsed.
Collapsing wraps an older release's notes in <details> so the releases page shows them folded; the zip, tag and
title are untouched, and notes that are already folded are skipped.
"""
import io, json, os, re, shutil, subprocess, sys, tarfile, tempfile, time, zipfile

import check_repo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = json.load(open(os.path.join(ROOT, '.github', 'release-games.json'), encoding='utf-8'))
REPO = CONFIG['repo']
SEMVER = re.compile(r'^(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?$')
DIST = os.path.join(ROOT, 'dist')


class ReleaseError(Exception):
    pass


def git(*args, check=True):
    r = subprocess.run(['git', *args], cwd=ROOT, capture_output=True)
    if check and r.returncode:
        raise ReleaseError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def game_cfg(game):
    if game not in CONFIG['games']:
        raise ReleaseError(f"unknown game '{game}'; known: {', '.join(CONFIG['games'])}")
    return CONFIG['games'][game]


def game_variants(g):
    if 'variants' in g:
        return g['variants']    # one per game version, or per edition (own label, name, title_id, zip_stem)
    v = {'game_version': g['game_version'], 'build_id': g['build_id'], 'mod_root': f"mod/{g['mod_folder']}"}
    for k in ('segments', 'outside_segments_known'):
        if k in g:
            v[k] = g[k]
    return [v]


PATCH_LINE = re.compile(r'^([0-9A-Fa-f]{1,8})\s+(?:([0-9A-Fa-f]+)|"((?:[^"\\]|\\.)*)")\s*(?://.*)?$')


def pchtxt_writes(text):
    """[(flat image offset, byte count, line number)] for every patch line a loader applies (enabled, before @stop).

    With `@flag offset_shift 0x100` (the usual case) the address is the offset in the decompressed image, where
    .text starts at 0."""
    shift, enabled, out = 0, False, []
    for n, raw in enumerate(text.lstrip('﻿').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('//'):
            continue
        low = line.lower()
        if low.startswith('@stop'):
            break
        if low.startswith('@flag offset_shift'):
            shift = int(line.split()[2], 0)
        elif low.startswith('@enabled'):
            enabled = True
        elif low.startswith('@disabled'):
            enabled = False
        elif enabled and not line.startswith('@'):
            m = PATCH_LINE.match(line)
            if m:
                size = len(m.group(2)) // 2 if m.group(2) is not None else len(m.group(3).encode())
                out.append((int(m.group(1), 16) + shift - 0x100, size, n))
    return out


def outside_segments(text, segments):
    """Patch lines not wholly inside one segment ([start, end) offsets of .text, .rodata, .data): writes into the
    padding between or after the segments."""
    segs = [(int(s, 16), int(e, 16)) for s, e in segments]
    return [(a, size, n) for a, size, n in pchtxt_writes(text)
            if not any(s <= a and a + size <= e for s, e in segs)]


def variant_zip(game, version, v):
    g = game_cfg(game)
    tag = f'{game}-v{version}'
    zip_name = f"{v.get('zip_stem') or g['zip_stem']}-v{version}-for-game-{v['game_version']}.zip"
    url = f'https://github.com/{REPO}/releases/download/{tag}/{zip_name}'
    return zip_name, url


def game_versions(vs):
    """The variants' game versions without repeats (two editions can share one)."""
    return list(dict.fromkeys(v['game_version'] for v in vs))


def names(game, version):
    g = game_cfg(game)
    tag = f'{game}-v{version}'
    vs = game_variants(g)
    zips = [variant_zip(game, version, v) for v in vs]
    if len({z for z, _ in zips}) != len(zips):
        raise ReleaseError(f"{game}: two variants share a zip name; give each its own zip_stem in release-games.json")
    ver_label = ' / '.join(f'v{gv}' for gv in game_versions(vs))
    title = f"{g['name']} 4:3 v{version} (for game {ver_label})"
    return tag, [z for z, _ in zips], [u for _, u in zips], title


def is_prerelease(version):
    return SEMVER.match(version).group(4) is not None


def changelog_section(game, version):
    """Notes for v<version>; a pre-release may use its base version's section."""
    g = game_cfg(game)
    path = os.path.join(ROOT, g['folder'], 'CHANGELOG.md')
    text = git('show', f"HEAD:{g['folder']}/CHANGELOG.md", check=False).decode('utf-8') or \
        (open(path, encoding='utf-8').read() if os.path.exists(path) else '')
    base = version.split('-')[0]
    for v in ([version, base] if is_prerelease(version) else [version]):
        m = re.search(rf'^## v{re.escape(v)}\b.*?\n(.*?)(?=^## |\Z)', text, re.M | re.S)
        if m:
            return m.group(1).strip()
    raise ReleaseError(f"{g['folder']}/CHANGELOG.md has no '## v{version}' section")


def mod_files(game, mod_root=None):
    """{path inside the mod folder: bytes} for a mod folder as committed at HEAD."""
    g = game_cfg(game)
    root = mod_root or f"mod/{g['mod_folder']}"
    prefix = f"{g['folder']}/{root}/"
    raw = git('archive', '--format=tar', 'HEAD', prefix)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for m in t.getmembers():
            if m.isfile():
                files[m.name[len(prefix):]] = t.extractfile(m).read()
    if not files:
        raise ReleaseError(f'nothing committed under {prefix}')
    return files


def check(game, version):
    g = game_cfg(game)
    if not SEMVER.match(version):
        raise ReleaseError(f"version '{version}' is not SemVer (e.g. 1.0.0 or 1.1.0-rc.1), no leading v")
    changelog_section(game, version)
    problems = []
    guide = f"https://github.com/{REPO}/blob/main/{g['folder']}/README.md#install"
    built = []
    for v in game_variants(g):
        gv, bid, mroot = v['game_version'], v['build_id'], v['mod_root']
        files = mod_files(game, mroot)
        built.append((v, files))
        for p in files:
            if not (re.fullmatch(r'exefs/[^/]+\.pchtxt', p) or p.startswith('romfs/') or p == 'README.txt'):
                problems.append(f'{mroot}: not allowed in a release: {p}')
        romfs = [p for p in files if p.startswith('romfs/')]
        if len(romfs) != g['layout_count']:
            problems.append(f"{mroot}: romfs has {len(romfs)} files, expected {g['layout_count']}")
        patches = [p for p in files if p.startswith('exefs/')]
        if not patches:
            problems.append(f'{mroot}: no exefs/*.pchtxt')
        for p in patches:
            text = files[p].decode('utf-8', errors='replace')
            first = text.lstrip('\ufeff').splitlines()[0].strip()
            if first.upper() != f"@NSOBID-{bid}".upper():
                problems.append(f"{mroot}/{p}: first line is '{first}', expected @nsobid-{bid}")
            # Every patch byte must be inside a segment: native runners (nxnative family) rebuild the module from its
            # segments, so a cave in the padding after .text runs in an emulator but is gone there (SIGILL).
            if 'segments' not in v:
                problems.append(f"{mroot}: .github/release-games.json gives no segments (.text/.rodata/.data) for game {gv}")
                continue
            bad = outside_segments(text, v['segments'])
            if bad:
                where = ', '.join(f'line {n} ({a:08X})' for a, _, n in bad[:5]) + (' ...' if len(bad) > 5 else '')
                msg = (f"{mroot}/{p}: {len(bad)} patch line(s) write outside the module's segments (padding): "
                       f"{where}. Keep code caves and literals inside .text "
                       f"(docs/aspect-ratio-guide.md: Step 3, Code caves)")
                if v.get('outside_segments_known'):
                    print(f'warning (outside_segments_known in release-games.json): {msg}')
                else:
                    problems.append(msg)
        readme = files.get('README.txt', b'').decode('utf-8', errors='replace')
        if not readme:
            problems.append(f'{mroot}: README.txt missing')
        elif gv not in readme or guide not in readme:
            problems.append(f"{mroot}/README.txt must name game version {gv} and link the install guide {guide}")
        elif v.get('label', '') not in readme.split('How to install')[0]:
            problems.append(f"{mroot}/README.txt must name the edition '{v['label']}' in its heading")
    game_readme = git('show', f"HEAD:{g['folder']}/README.md", check=False).decode('utf-8')
    if not re.search(r'^## Install\s*$', game_readme, re.M):
        problems.append(f"{g['folder']}/README.md has no '## Install' section (the only install guide; links point to #install)")
    problems += check_repo.problems()
    if problems:
        raise ReleaseError('checks failed:\n  ' + '\n  '.join(problems))
    return built


def render_notes(game, version):
    g = game_cfg(game)
    tag, zip_names, urls, _ = names(game, version)
    vs = game_variants(g)
    readme = f"https://github.com/{REPO}/blob/{tag}/{g['folder']}/README.md#install"
    not_source = '(Not "Source code": that\'s the whole repo, not the mod.)'
    if len(vs) == 1:
        dl = f"Download **[{zip_names[0]}]({urls[0]})** from the Assets list below. {not_source}"
        req = f"Requires **{g['name']} v{vs[0]['game_version']}**."
    else:
        what = 'game' if 'label' in vs[0] else 'game version'
        dl = f'Download the zip for your {what} from the Assets list below. {not_source}\n\n' + '\n'.join(
            f"- **{(v['name'] + ' ') if 'name' in v else ''}v{v['game_version']}**: **[{z}]({u})**"
            for v, z, u in zip(vs, zip_names, urls)
        )
        req = f"Requires **{g['name']} {' or '.join('v' + gv for gv in game_versions(vs))}**."
    return f"""## Download

{dl}

## Install

{req} Follow the **[install guide]({readme})** (Windows and Android, updating from an older version, troubleshooting).

## What's new

{changelog_section(game, version)}

---
If you like this mod, you can support it on [Ko-fi](https://ko-fi.com/pyrodonkey).
"""


def package(game, version, out=DIST):
    g = game_cfg(game)
    if git('status', '--porcelain').strip():
        print('warning: uncommitted changes; the zip is built from HEAD and does not include them')
    built = check(game, version)
    tag, zip_names, urls, title = names(game, version)
    os.makedirs(out, exist_ok=True)
    stamp = int(git('log', '-1', '--format=%ct', 'HEAD').decode().strip())
    date_time = time.gmtime(stamp)[:6]
    paths = []
    for (v, files), zip_name in zip(built, zip_names):
        path = os.path.join(out, zip_name)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in sorted(files):
                info = zipfile.ZipInfo(f"{g['mod_folder']}/{p}", date_time)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                z.writestr(info, files[p])
        print(f'packaged {path} ({os.path.getsize(path) / 1e6:.1f} MB, {len(files)} files)')
        paths.append(path)
    with open(os.path.join(out, 'notes.md'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(render_notes(game, version))
    with open(os.path.join(out, 'title.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(title)
    return paths[0] if len(paths) == 1 else paths


def update_links(game, version):
    """Rewrite the one-line <!-- download:<game> --> markers in the root and game READMEs."""
    g = game_cfg(game)
    tag, zip_names, urls, title = names(game, version)
    vs = game_variants(g)
    releases = f'https://github.com/{REPO}/releases'
    if len(vs) == 1:
        root_txt = f'[Download v{version}]({urls[0]})'
        game_txt = f"**[Download v{version} (for game v{vs[0]['game_version']})]({urls[0]})** · [All releases]({releases})"
    else:
        root_txt = ' · '.join(f"[Download v{version} ({v.get('label', v['game_version'])})]({u})" for v, u in zip(vs, urls))
        game_txt = ' · '.join(
            f"**[Download v{version} (for {v.get('name', 'game')} v{v['game_version']})]({u})**" for v, u in zip(vs, urls)
        ) + f" · [All releases]({releases})"
    content = {
        'README.md': root_txt,
        f"{g['folder']}/README.md": game_txt,
    }
    for rel, text in content.items():
        path = os.path.join(ROOT, rel)
        src = open(path, encoding='utf-8').read()
        pat = re.compile(rf'(<!-- download:{re.escape(game)} -->).*?(<!-- /download:{re.escape(game)} -->)')
        if not pat.search(src):
            raise ReleaseError(f'{rel}: no <!-- download:{game} --> marker')
        new = pat.sub(lambda m: m.group(1) + text + m.group(2), src)
        if rel == 'README.md':
            # The "Needs game version" cell follows the published release too, so the table never offers a game
            # version whose zip isn't on the releases page yet.
            lines = new.split('\n')
            for i, line in enumerate(lines):
                if f'<!-- download:{game} -->' in line and line.lstrip().startswith('|'):
                    cells = line.split('|')
                    cells[2] = f" {' or '.join(game_versions(vs))} "
                    lines[i] = '|'.join(cells)
            new = '\n'.join(lines)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(new)
    return list(content)


def require_clean_main():
    if git('status', '--porcelain').strip():
        raise ReleaseError('working tree has uncommitted changes; commit or stash them first')
    branch = git('rev-parse', '--abbrev-ref', 'HEAD').decode().strip()
    if branch != 'main':
        raise ReleaseError(f"releases are made from main (you're on {branch})")
    git('fetch', 'origin', 'main', '--tags')
    if git('rev-list', '--count', 'HEAD..origin/main').decode().strip() != '0':
        raise ReleaseError('main is behind origin/main; pull first')


def gh():
    for exe in (shutil.which('gh'), r'C:\Program Files\GitHub CLI\gh.exe'):
        if exe and os.path.exists(exe):
            return exe
    raise ReleaseError('GitHub CLI (gh) not found; install it and run `gh auth login`')


def wait_for_release(tag, zip_names, timeout=1200):
    """Poll GitHub until the workflow has published <tag> with all <zip_names> attached."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = subprocess.run([gh(), 'release', 'view', tag, '--repo', REPO, '--json', 'assets,isDraft'],
                           capture_output=True, text=True)
        if r.returncode == 0:
            info = json.loads(r.stdout)
            assets = {a['name'] for a in info['assets']}
            if not info['isDraft'] and all(z in assets for z in zip_names):
                return
        time.sleep(15)
    raise ReleaseError(f'no published release {tag} with {", ".join(zip_names)} after {timeout // 60} min. '
                       f'Check the Actions tab; once the release exists, run: '
                       f'python scripts/release.py links {tag.split("-v")[0]} {tag.split("-v", 1)[1]}')


COLLAPSED = '<details>'


def version_key(version):
    """Sort key: 1.2.0-rc.1 comes before 1.2.0."""
    m = SEMVER.match(version)
    return tuple(int(x) for x in m.group(1, 2, 3)) + (0 if m.group(4) else 1,)


def gh_run(*args):
    r = subprocess.run([gh(), *args, '--repo', REPO], capture_output=True, text=True, encoding='utf-8')
    if r.returncode:
        raise ReleaseError(f"gh {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def collapse(game, version, dry_run=False):
    """Wrap the notes of every <game> release older than <version> in <details>, so only the current one is open."""
    game_cfg(game)
    if not SEMVER.match(version):
        raise ReleaseError(f"version '{version}' is not SemVer")
    current = f'{game}-v{version}'
    releases = json.loads(gh_run('release', 'list', '--limit', '200', '--json', 'tagName,isDraft'))
    tags = {r['tagName'] for r in releases if not r['isDraft']}
    if current not in tags:
        raise ReleaseError(f'no published release {current}; nothing collapsed')
    older = sorted((t for t in tags if t.startswith(f'{game}-v') and SEMVER.match(t[len(game) + 2:])
                    and version_key(t[len(game) + 2:]) < version_key(version)),
                   key=lambda t: version_key(t[len(game) + 2:]))
    for tag in older:
        body = json.loads(gh_run('release', 'view', tag, '--json', 'body'))['body'] or ''
        if body.lstrip().startswith(COLLAPSED):
            continue
        if dry_run:
            print(f'would collapse {tag}')
            continue
        folded = f'{COLLAPSED}<summary>Release notes</summary>\n\n{body.strip()}\n\n</details>\n'
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', newline='\n', delete=False) as f:
            f.write(folded)
        try:
            gh_run('release', 'edit', tag, '--notes-file', f.name)
        finally:
            os.unlink(f.name)
        print(f'collapsed the notes of {tag}')


def links(game, version):
    """Point the README Download links at a published release, commit and push; then fold older release notes."""
    tag, zip_names, urls, title = names(game, version)
    require_clean_main()
    changed = update_links(game, version)
    if not git('status', '--porcelain').strip():
        print('Download links already point at this release')
    else:
        git('add', *changed)
        git('commit', '-m', f'Point Download links at {game} v{version}')
        git('push', 'origin', 'main')
        print(f'Download links updated: {", ".join(urls)}')
    collapse(game, version)


def publish(game, version):
    tag, zip_names, urls, title = names(game, version)
    require_clean_main()
    if git('tag', '--list', tag).strip() or git('ls-remote', '--tags', 'origin', f'refs/tags/{tag}').strip():
        raise ReleaseError(f'tag {tag} already exists')
    package(game, version)
    git('tag', '-a', tag, '-m', title)
    git('push', '--atomic', 'origin', 'main', tag)
    print(f'pushed {tag}; waiting for GitHub Actions to publish https://github.com/{REPO}/releases/tag/{tag}')
    wait_for_release(tag, zip_names)
    print('release published')
    if not is_prerelease(version):
        links(game, version)


def ci(tag, out=DIST):
    m = re.fullmatch(r'([a-z0-9]+)-v(.+)', tag)
    if not m:
        raise ReleaseError(f"tag '{tag}' is not <game>-v<version>")
    game, version = m.groups()
    package(game, version, out)
    if is_prerelease(version):
        open(os.path.join(out, 'prerelease'), 'w').close()


def main(argv):
    if len(argv) < 2 or argv[0] not in ('check', 'package', 'publish', 'links', 'collapse', 'ci'):
        sys.exit(__doc__)
    cmd = argv[0]
    try:
        if cmd == 'ci':
            ci(argv[1])
        elif cmd == 'collapse' and len(argv) in (3, 4) and argv[3:] in ([], ['--dry-run']):
            collapse(argv[1], argv[2], dry_run=argv[3:] == ['--dry-run'])
        elif len(argv) != 3:
            sys.exit(__doc__)
        elif cmd == 'check':
            check(argv[1], argv[2])
            print('checks passed')
        elif cmd == 'package':
            package(argv[1], argv[2])
        elif cmd == 'links':
            links(argv[1], argv[2])
        else:
            publish(argv[1], argv[2])
    except ReleaseError as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main(sys.argv[1:])
