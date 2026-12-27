"""Minimal SARC / BFLYT / BFLAN reader for Pokemon Sword (v9 BFLYT, uncompressed .arc SARCs).

Records exact byte offsets for same-size in-place float patching. No machine-specific paths:
pass <orig_appli_dir> on the CLI or set PKMNSW_ROMFS to the extracted v1.3.2 RomFS root.
"""
import os
import re
import struct
import glob
import collections

LE_BOM = bytes([255, 254])
PANE_MAGIC = {b'pan1', b'pic1', b'txt1', b'wnd1', b'bnd1', b'prt1', b'scr1', b'ali1', b'cpt1'}
LANG_RE = re.compile(r'_(eng|fre|ger|ita|kor|sch|spa|tch)\.arc$')


def base_rel_path(rel):
    """Strip localized language suffix (_eng, _fre, ...) from a forward-slash relative .arc path."""
    return LANG_RE.sub('.arc', rel)


def resolve_appli_dir(arg=None):
    """Resolve bin/appli directory from an explicit path or PKMNSW_ROMFS env var."""
    if arg:
        p = os.path.abspath(arg)
        sub = os.path.join(p, 'bin', 'appli')
        return sub if os.path.isdir(sub) else p
    romfs = os.environ.get('PKMNSW_ROMFS')
    if romfs:
        p = os.path.join(os.path.abspath(romfs), 'bin', 'appli')
        if os.path.isdir(p):
            return p
    raise SystemExit('Pass <orig_appli_dir> (or romfs root) or set PKMNSW_ROMFS')


def sarc_entries(data):
    """Return {name: (abs_start, abs_end)} for every file in an uncompressed SARC."""
    assert data[:4] == b'SARC', f'Not a SARC archive: {data[:4]!r}'
    e = '<' if data[6:8] == LE_BOM else '>'
    hlen = struct.unpack_from(e + 'H', data, 4)[0]
    data_off = struct.unpack_from(e + 'I', data, 0x0C)[0]
    p = hlen
    assert data[p:p + 4] == b'SFAT'
    count = struct.unpack_from(e + 'H', data, p + 6)[0]
    q = p + 12 + count * 16
    assert data[q:q + 4] == b'SFNT'
    names_base = q + 8
    out = {}
    for i in range(count):
        _, attr, s, en = struct.unpack_from(e + 'IIII', data, p + 12 + i * 16)
        no = (attr & 0xFFFF) * 4
        nm = data[names_base + no: data.index(b'\0', names_base + no)].decode('utf-8', errors='replace')
        out[nm] = (data_off + s, data_off + en)
    return out


class Pane:
    # Byte offsets (relative to section start) of editable float fields
    TX, TY, SX, SY, W, H = 44, 48, 68, 72, 76, 80

    def __init__(self, kind, name, off, tx, ty, sx, sy, w, h, rot, origin, flags=0):
        self.kind, self.name, self.off = kind, name, off
        self.tx, self.ty, self.sx, self.sy, self.w, self.h = tx, ty, sx, sy, w, h
        self.rot, self.origin, self.flags = rot, origin, flags
        self.part_ref = None
        self.children, self.parent = [], None

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def path(self):
        p, n = [], self
        while n:
            p.append(n.name)
            n = n.parent
        return '/'.join(reversed(p))


def parse_flyt(d, base=0):
    """Parse a BFLYT located at d[base:]. Returns (layout_w, layout_h, root Pane)."""
    assert d[base:base + 4] == b'FLYT'
    e = '<' if d[base + 4:base + 6] == LE_BOM else '>'
    assert e == '<'
    hlen = struct.unpack_from('<H', d, base + 6)[0]
    nsec = struct.unpack_from('<H', d, base + 0x10)[0]
    p = base + hlen
    lw = lh = None
    root = None
    stack = []
    last = None
    for _ in range(nsec):
        mag = d[p:p + 4]
        size = struct.unpack_from('<I', d, p + 4)[0]
        if mag == b'lyt1':
            lw, lh = struct.unpack_from('<ff', d, p + 12)
        elif mag == b'pas1':
            stack.append(last)
        elif mag == b'pae1':
            stack.pop()
        elif mag in PANE_MAGIC:
            pflags = d[p + 8]
            origin = d[p + 9]
            name = d[p + 12:p + 36].split(b'\0')[0].decode('utf-8', errors='replace')
            tx, ty, _ = struct.unpack_from('<fff', d, p + 44)
            rot = struct.unpack_from('<fff', d, p + 56)
            sx, sy = struct.unpack_from('<ff', d, p + 68)
            w, h = struct.unpack_from('<ff', d, p + 76)
            pn = Pane(mag.decode(), name, p, tx, ty, sx, sy, w, h, rot, origin, pflags)
            pn.raw = d[p:p + size]
            if mag == b'prt1':
                # BFLYT v9 prt1: +84 prop_count (u32), +88 magnify (2x f32),
                # +96 prop_count * 40-byte property entries, then null-terminated part layout stem.
                prop_cnt = struct.unpack_from('<I', d, p + 84)[0]
                no = p + 96 + prop_cnt * 40
                assert no < p + size, f'prt1 layout name out of bounds: {name} prop_cnt={prop_cnt} size={size}'
                z = d.find(b'\0', no, p + size)
                pn.part_ref = d[no:z if z != -1 else p + size].decode('ascii', errors='replace')
            if stack and stack[-1] is not None:
                pn.parent = stack[-1]
                stack[-1].children.append(pn)
            elif root is None:
                root = pn
            last = pn
        p += size
    return lw, lh, root


def materials(raw, s):
    """Return list of (name, [texture_names]) for the v9 BFLYT at raw[s:]."""
    hlen = struct.unpack_from('<H', raw, s + 6)[0]
    nsec = struct.unpack_from('<H', raw, s + 0x10)[0]
    p = s + hlen
    tex, mats = [], []
    for _ in range(nsec):
        mag = raw[p:p + 4]
        size = struct.unpack_from('<I', raw, p + 4)[0]
        if mag == b'txl1':
            n = struct.unpack_from('<H', raw, p + 8)[0]
            base = p + 12
            for o in struct.unpack_from(f'<{n}I', raw, base):
                tex.append(raw[base + o:raw.index(b'\0', base + o)].decode('utf-8', errors='replace'))
        elif mag == b'mat1':
            n = struct.unpack_from('<H', raw, p + 8)[0]
            for o in struct.unpack_from(f'<{n}I', raw, p + 12):
                m = p + o
                name = raw[m:m + 28].split(b'\0')[0].decode('utf-8', errors='replace')
                flags = struct.unpack_from('<I', raw, m + 28)[0]
                t = []
                for j in range(flags & 3):
                    ti = struct.unpack_from('<H', raw, m + 0x2C + 4 * j)[0]
                    t.append(tex[ti] if ti < len(tex) else '?')
                mats.append((name, t))
        p += size
    return mats


def material_offsets(raw, s):
    """Return {stripped_material_name: absolute_offset} for the v9 BFLYT at raw[s:]."""
    hlen = struct.unpack_from('<H', raw, s + 6)[0]
    nsec = struct.unpack_from('<H', raw, s + 0x10)[0]
    p = s + hlen
    for _ in range(nsec):
        mag = raw[p:p + 4]
        size = struct.unpack_from('<I', raw, p + 4)[0]
        if mag == b'mat1':
            n = struct.unpack_from('<H', raw, p + 8)[0]
            return {
                raw[p + o:p + o + 28].split(b'\0')[0].decode('utf-8', errors='replace').strip(): p + o
                for o in struct.unpack_from(f'<{n}I', raw, p + 12)
            }
        p += size
    return {}


class AnimKey:
    def __init__(self, off, frame, value, slope):
        self.off, self.frame, self.value, self.slope = off, frame, value, slope


def parse_flan(d, base=0):
    """Return list of (pane_name, is_material, tag_magic, target, curve_type, [AnimKey]).
    AnimKey.off is the absolute byte offset of the key's frame field.
    """
    assert d[base:base + 4] == b'FLAN'
    hlen = struct.unpack_from('<H', d, base + 6)[0]
    nsec = struct.unpack_from('<H', d, base + 0x10)[0]
    p = base + hlen
    out = []
    for _ in range(nsec):
        mag = d[p:p + 4]
        size = struct.unpack_from('<I', d, p + 4)[0]
        if mag == b'pai1':
            _, nent, ent_off = struct.unpack_from('<HHI', d, p + 12)
            for i in range(nent):
                eo = p + struct.unpack_from('<I', d, p + ent_off + 4 * i)[0]
                name = d[eo:eo + 28].split(b'\0')[0].decode('utf-8', errors='replace')
                ntag, is_mat = d[eo + 28], d[eo + 29]
                for t in range(ntag):
                    to = eo + struct.unpack_from('<I', d, eo + 32 + 4 * t)[0]
                    tmag = d[to:to + 4].decode('ascii', errors='replace')
                    if tmag != 'FLPA':
                        continue
                    nte = d[to + 4]
                    for k in range(nte):
                        teo = to + struct.unpack_from('<I', d, to + 8 + 4 * k)[0]
                        _, target, ctype = d[teo], d[teo + 1], d[teo + 2]
                        nkeys = struct.unpack_from('<H', d, teo + 4)[0]
                        koff = teo + struct.unpack_from('<I', d, teo + 8)[0]
                        keys = []
                        for j in range(nkeys):
                            if ctype == 2:  # Hermite: frame, value, slope
                                ko = koff + 12 * j
                                fr, val, sl = struct.unpack_from('<fff', d, ko)
                            else:  # Step: frame f32, value u16
                                ko = koff + 8 * j
                                fr = struct.unpack_from('<f', d, ko)[0]
                                val = struct.unpack_from('<H', d, ko + 4)[0]
                                sl = None
                            keys.append(AnimKey(ko, fr, val, sl))
                        out.append((name, is_mat, tmag, target, ctype, keys))
        p += size
    return out


def flan_pattern_textures(d, base=0):
    """Return {material_name: set(texture names)} switched in by FLTP (texture pattern) tags."""
    assert d[base:base + 4] == b'FLAN'
    hlen = struct.unpack_from('<H', d, base + 6)[0]
    nsec = struct.unpack_from('<H', d, base + 0x10)[0]
    p = base + hlen
    out = collections.defaultdict(set)
    for _ in range(nsec):
        mag = d[p:p + 4]
        size = struct.unpack_from('<I', d, p + 4)[0]
        if mag == b'pai1':
            ntex, nent, ent_off = struct.unpack_from('<HHI', d, p + 12)
            texs = []
            for i in range(ntex):
                o = p + 0x14 + struct.unpack_from('<I', d, p + 0x14 + 4 * i)[0]
                texs.append(d[o:o + 64].split(b'\0')[0].decode('utf-8', errors='replace'))
            for i in range(nent):
                eo = p + struct.unpack_from('<I', d, p + ent_off + 4 * i)[0]
                name = d[eo:eo + 28].split(b'\0')[0].decode('utf-8', errors='replace')
                ntag = d[eo + 28]
                for t in range(ntag):
                    to = eo + struct.unpack_from('<I', d, eo + 32 + 4 * t)[0]
                    if d[to:to + 4] != b'FLTP':
                        continue
                    for k in range(d[to + 4]):
                        teo = to + struct.unpack_from('<I', d, to + 8 + 4 * k)[0]
                        nkeys = struct.unpack_from('<H', d, teo + 4)[0]
                        koff = teo + struct.unpack_from('<I', d, teo + 8)[0]
                        for j in range(nkeys):
                            idx = struct.unpack_from('<H', d, koff + 8 * j + 4)[0]
                            if idx < len(texs):
                                out[name].add(texs[idx])
        p += size
    return out


def classify_arc(raw, ents):
    """Classify layouts and animations inside one .arc archive.

    Returns (top_stem, flyts, part_stems, flans_by_owner):
      - top_stem: the single top-level .bflyt stem (never referenced by an intra-arc prt1)
      - flyts: {stem: (entry_name, start, end, lw, lh, root)}
      - part_stems: set of intra-arc prt1 target stems
      - flans_by_owner: {stem: [(entry_name, start, end), ...]} matched by longest '<stem>_' prefix
    """
    flyts = {}
    used = set()
    for nm, (s, en) in ents.items():
        if nm.endswith('.bflyt'):
            stem = os.path.splitext(os.path.basename(nm))[0]
            lw, lh, root = parse_flyt(raw, s)
            flyts[stem] = (nm, s, en, lw, lh, root)
            for p in root.walk():
                if p.kind == 'prt1':
                    assert p.part_ref, f'Empty prt1 target in {nm}:{p.name}'
                    used.add(p.part_ref)
    tops = [st for st in flyts if st not in used]
    assert len(tops) == 1, f'Expected 1 top-level bflyt, got {tops} (used={sorted(used)})'
    stems_desc = sorted(flyts.keys(), key=len, reverse=True)
    flans_by_owner = collections.defaultdict(list)
    for nm, (s, en) in ents.items():
        if nm.endswith('.bflan'):
            bn = os.path.splitext(os.path.basename(nm))[0]
            owner = next((st for st in stems_desc if bn == st or bn.startswith(st + '_')), None)
            assert owner is not None, f'Unowned bflan {nm} (stems={stems_desc})'
            flans_by_owner[owner].append((nm, s, en))
    return tops[0], flyts, used & set(flyts), flans_by_owner


def load_appli_dir(appli_dir):
    """Yield (rel_path, abs_path, raw_bytes, sarc_entries) for every .arc under appli_dir."""
    pattern = os.path.join(appli_dir, '**', '*.arc')
    for abs_path in sorted(glob.glob(pattern, recursive=True)):
        rel = os.path.relpath(abs_path, appli_dir).replace('\\', '/')
        with open(abs_path, 'rb') as f:
            raw = f.read()
        yield rel, abs_path, raw, sarc_entries(raw)
