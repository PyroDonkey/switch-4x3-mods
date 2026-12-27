"""Print positioning panes, fill candidates, and FLPA animations for top-level layouts.

usage: python pokemon-sword/tools/analyze.py [<orig_appli_dir>] [filter] [--all]
"""
import os
import sys
import collections

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
from lyt import resolve_appli_dir, load_appli_dir, classify_arc, parse_flan, base_rel_path

CONTAINERS = {'pan1', 'ali1'}
VISUAL = {'pic1', 'wnd1', 'txt1', 'prt1'}
FLPA = {0: 'TX', 1: 'TY', 6: 'SX', 7: 'SY', 8: 'W', 9: 'H'}


def main(argv):
    include_loc = '--all' in argv
    args = [a for a in argv if not a.startswith('--')]
    appli_arg = args[0] if args else None
    flt = args[1].replace('\\', '/').lower() if len(args) > 1 else None
    appli_dir = resolve_appli_dir(appli_arg)

    stats = collections.Counter()
    for rel, _, raw, ents in load_appli_dir(appli_dir):
        if not include_loc and base_rel_path(rel) != rel:
            continue
        if flt and flt not in rel.lower():
            continue
        top_stem, flyts, _, flans = classify_arc(raw, ents)
        nm, s, _, lw, lh, root = flyts[top_stem]
        anims = collections.defaultdict(set)
        for anm, as0, _ in flans.get(top_stem, []):
            for pn, is_mat, tmag, tgt, _, _ in parse_flan(raw, as0):
                if tmag == 'FLPA' and not is_mat:
                    anims[pn].add(FLPA.get(tgt, str(tgt)))
        print(f'=== {rel} :: {nm}  {lw:g}x{lh:g} root S=({root.sx:g},{root.sy:g})')

        def visit(p, depth):
            for c in p.children:
                an = ','.join(sorted(anims.get(c.name, ())))
                full = c.w >= lw * 0.95 and c.h >= lh * 0.95
                tag = []
                if full:
                    tag.append('FULL')
                if an:
                    tag.append('anim:' + an)
                desc = (f"{'  ' * depth}{c.kind} {c.name:<28} T=({c.tx:g},{c.ty:g}) "
                        f"S=({c.sx:g},{c.sy:g}) sz=({c.w:g},{c.h:g}) {' '.join(tag)}")
                if c.ty != 0:
                    print('  POS ' + desc)
                    stats['pos'] += 1
                    if 'TY' in an:
                        stats['pos_animTY'] += 1
                elif c.kind in CONTAINERS and c.children and c.sy == 1 and c.rot == (0, 0, 0):
                    print('  ... ' + desc)
                    visit(c, depth + 1)
                else:
                    if full or (c.kind in VISUAL and c.children):
                        print('  STOP ' + desc)
        visit(root, 0)
    print(dict(stats))


if __name__ == '__main__':
    main(sys.argv[1:])
