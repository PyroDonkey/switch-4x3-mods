"""Classify every .bflyt across bin/appli/**/*.arc as top-level vs intra-arc prt1 part,
and write the top-level archive list to <tools_dir>/toplevel.txt.

usage: python pokemon-sword/tools/find_toplevel.py [<orig_appli_dir>] [--out <path>]
"""
import os
import sys
import struct
import collections

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
from lyt import resolve_appli_dir, load_appli_dir, classify_arc, base_rel_path, materials


def main(argv):
    out_path = os.path.join(TOOLS_DIR, 'toplevel.txt')
    appli_arg = None
    i = 0
    while i < len(argv):
        if argv[i] == '--out' and i + 1 < len(argv):
            out_path = argv[i + 1]
            i += 2
        else:
            appli_arg = argv[i]
            i += 1

    appli_dir = resolve_appli_dir(appli_arg)
    rows = []
    dims_top = collections.Counter()
    dims_part = collections.Counter()
    total_flyts = total_parts = total_flans = 0
    top_720 = []
    cpt1_list = []

    for rel, _, raw, ents in load_appli_dir(appli_dir):
        top_stem, flyts, part_stems, flans = classify_arc(raw, ents)
        total_flyts += len(flyts)
        total_parts += len(part_stems)
        total_flans += sum(len(v) for v in flans.values())
        nm, s, _, lw, lh, root = flyts[top_stem]
        dims_top[(lw, lh)] += 1
        rows.append(f'{rel}\t{top_stem}\t{lw:g}x{lh:g}')
        if lh != 1080:
            top_720.append((rel, top_stem, sum(1 for _ in root.walk())))
        for p in root.walk():
            if p.kind == 'cpt1':
                cpt1_list.append((rel, nm, p.name, p.w, p.h))
        for st in part_stems:
            _, _, _, plw, plh, _ = flyts[st]
            dims_part[(plw, plh)] += 1

    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(rows) + '\n')

    base_count = len({base_rel_path(r.split('\t')[0]) for r in rows})
    print(f'archives: {len(rows)} ({base_count} base + {len(rows) - base_count} localized)')
    print(f'bflyt: {total_flyts} ({len(rows)} top-level, {total_parts} intra-arc parts), bflan: {total_flans}')
    print(f'top-level dims: {dict(dims_top)}')
    print(f'part dims: {dict(dims_part)}')
    print(f'non-1080p top-level ({len(top_720)}): {sorted({base_rel_path(x[0]) for x in top_720})[:6]} ...')
    print(f'cpt1 capture sources ({len(cpt1_list)}): {cpt1_list}')
    print(f'wrote {out_path}')


if __name__ == '__main__':
    main(sys.argv[1:])
