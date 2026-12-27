"""Dump the full pane tree, materials/textures, prt1 targets, and BFLAN animations of matching .arc(s).

usage: python pokemon-sword/tools/dump.py <orig_appli_dir> <substring_or_rel> [--parts]
"""
import os
import sys
import struct
import collections

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
from lyt import resolve_appli_dir, load_appli_dir, classify_arc, materials, parse_flan, base_rel_path

FLPA = {0: 'TX', 1: 'TY', 2: 'TZ', 3: 'RX', 4: 'RY', 5: 'RZ', 6: 'SX', 7: 'SY', 8: 'W', 9: 'H'}


def main(argv):
    show_parts = '--parts' in argv
    include_loc = '--all' in argv
    args = [a for a in argv if not a.startswith('--')]
    if len(args) < 1:
        raise SystemExit('usage: dump.py [<orig_appli_dir>] <query> [--parts] [--all]')
    if len(args) == 1:
        appli_dir = resolve_appli_dir()
        query = args[0].replace('\\', '/')
    else:
        appli_dir = resolve_appli_dir(args[0])
        query = args[1].replace('\\', '/')

    matched = 0
    for rel, _, raw, ents in load_appli_dir(appli_dir):
        if not include_loc and base_rel_path(rel) != rel:
            continue
        if query.lower() not in rel.lower():
            continue
        matched += 1
        top_stem, flyts, part_stems, flans = classify_arc(raw, ents)
        stems = [top_stem] + (sorted(part_stems) if show_parts else [])
        print(f'================ {rel} (top={top_stem}, parts={len(part_stems)}) ================')
        for st in stems:
            nm, s, _, lw, lh, root = flyts[st]
            mats = materials(raw, s)
            anims = collections.defaultdict(list)
            for anm, as0, _ in flans.get(st, []):
                for pn, is_mat, tmag, tgt, _, keys in parse_flan(raw, as0):
                    if not is_mat and tmag == 'FLPA':
                        anims[pn].append((os.path.basename(anm), FLPA.get(tgt, str(tgt)),
                                          [(round(k.frame, 1), round(k.value, 1)) for k in keys]))
            print(f'  [{nm}] {lw:g}x{lh:g} ({"TOP" if st == top_stem else "PART"})')

            def show(p, dep):
                ex = ''
                if p.kind == 'pic1':
                    mi = struct.unpack_from('<H', raw, p.off + 100)[0]
                    mname, t = mats[mi]
                    ex = f' mat={mname} tex={t}'
                elif p.kind == 'prt1':
                    ex = f' ->{p.part_ref}'
                an = anims.get(p.name, [])
                if an:
                    tset = sorted({t for _, t, _ in an})
                    ex += f' anim={",".join(tset)}'
                    ty = [(fn, vs) for fn, t, vs in an if t == 'TY']
                    if ty:
                        ex += f' TY={ty[:2]}'
                print(f"  {'  ' * dep}{p.kind} {p.name:<28} o={p.origin:02x} T=({p.tx:g},{p.ty:g}) "
                      f"S=({p.sx:g},{p.sy:g}) sz=({p.w:g},{p.h:g}) rZ={p.rot[2]:g}{ex}")
                for c in p.children:
                    show(c, dep + 1)
            show(root, 0)
    if not matched:
        print(f'No base archive matched {query!r} (pass --all to search localized variants)')


if __name__ == '__main__':
    main(sys.argv[1:])
