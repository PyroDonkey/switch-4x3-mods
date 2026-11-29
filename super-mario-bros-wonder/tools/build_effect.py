"""Effect (particle) edits for the 4:3 mod: same-size float edits to emitters in the 1.2.1 effect archive.

usage:
  python build_effect.py <orig_romfs> <out_dir>
      Writes <out_dir>/romfs/Effect/static.Nin_NX_NVN.esetb.byml.zs with every edit in EFFECT_EDITS applied.
  python build_effect.py --verify <orig_romfs> <mod_romfs>
      Checks the shipped file in <mod_romfs>/Effect: decompressed, it must equal the original except for the
      declared edits (same size, each declared float changed to its new value, nothing else). Exits 1 on any problem.

<orig_romfs> is the extracted 1.2.1 romfs (needs Effect/static.Nin_NX_NVN.esetb.byml.zs).

The archive is a BYML with `Esets` (names) and `PtclBin`, a VFXB 52 particle binary. Inside it each emitter set
(ESET section, name in its header) holds EMTR sections. EMTR header: +0x04 size, +0x14 offset of the emitter data
(256-byte aligned). Emitter data offsets used here (found on this file, anchored by known values):
  +0x010  emitter name (zero-terminated)
  +0xCE0  emitter translate X/Y/Z      (EmitterInfo at +0xCC0; rotate at +0xCF8, scale at +0xD10)
  +0xFA0  particle base scale X/Y/Z
Every edit asserts the original value, so a wrong offset or another game version fails loudly.
"""
import os, re, struct, sys
from compression import zstd

ARCHIVE = 'static.Nin_NX_NVN.esetb.byml.zs'
TRANS, PSCALE = 0xCE0, 0xFA0

# (emitter set, emitter, field offset, component 0/1/2 = X/Y/Z, original, new)
EFFECT_EDITS = [
    # Bowser's Rage Stage "bad Wonder" smoke (LastBossWonderBadSmokeAllVerTag, opening section and later): the
    # background swirl is one 16:9 plane, 10.3 x 5.78 before the effect's own scaling, sized for the stock view. At
    # the opening zoom (G 18.5) it covered only ~84 % of the 4:3 view height (bars of background at top and bottom).
    # Scaled 4/3 uniformly: covers views up to G 20.67 and keeps the swirl's proportions (the 4:3 view shows a centre
    # crop). Confirmed in Eden 2026-11-28.
    ('EnvKoopaWonderBadSmokeAllVerBack', '16Bit_Green02', PSCALE, 0, 10.3, 10.3 * 4 / 3),
    ('EnvKoopaWonderBadSmokeAllVerBack', '16Bit_Green02', PSCALE, 1, 5.78, 5.78 * 4 / 3),
    # Final boss phase 2 (EnmLastBossKoopaWonderActiveFloor): the green striped band below the floor is two 50 x 5
    # planes raised 0.7, whose bottom edge ends at the stock view's bottom (y ~55.3); the pinned 4:3 view reaches
    # y 51.9. Height doubled and moved down 2.5 so the top edge stays under the floor caps and the bottom reaches past
    # the 4:3 bottom edge. Confirmed in Eden 2026-11-28.
    ('EnmLastBossKoopaWonderActiveFloor', 'Floor_Loop', PSCALE, 1, 5.0, 10.0),
    ('EnmLastBossKoopaWonderActiveFloor', 'Floor_Loop', TRANS, 1, 0.7, -1.8),
    ('EnmLastBossKoopaWonderActiveFloor', 'Floor_OneTime', PSCALE, 1, 5.0, 10.0),
    ('EnmLastBossKoopaWonderActiveFloor', 'Floor_OneTime', TRANS, 1, 0.7, -1.8),
]


def emitter_data(d, eset, emitter):
    """Offset of the named emitter's data block inside the named emitter set of the PtclBin."""
    vfxb = d.find(b'VFXB')
    assert vfxb > 0, 'no VFXB particle binary'
    starts = [m.start() for m in re.finditer(re.escape(eset.encode() + b'\0'), d) if m.start() > vfxb]
    assert len(starts) == 1, f'{eset}: found {len(starts)} times in PtclBin'
    end = d.find(b'ESET', starts[0] + 4)
    end = len(d) if end < 0 else end
    found, p = [], starts[0]
    while True:
        q = d.find(b'EMTR', p + 4)
        if q < 0 or q > end:
            break
        data = q + struct.unpack_from('<I', d, q + 0x14)[0]
        if d[data + 0x10:data + 0x10 + len(emitter) + 1] == emitter.encode() + b'\0':
            found.append(data)
        p = q
    assert len(found) == 1, f'{eset}/{emitter}: found {len(found)} emitters'
    return found[0]


def edit_offsets(d):
    out = []
    for eset, emitter, field, comp, old, new in EFFECT_EDITS:
        o = emitter_data(d, eset, emitter) + field + 4 * comp
        out.append((o, old, new, f'{eset}/{emitter}+{field + 4 * comp:#x}'))
    return out


def build(orig):
    d = bytearray(orig)
    for o, old, new, name in edit_offsets(d):
        cur = struct.unpack_from('<f', d, o)[0]
        assert abs(cur - old) < 1e-4, f'{name}: expected {old}, found {cur}'
        struct.pack_into('<f', d, o, new)
    return d


def verify(orig, shipped):
    problems = []
    if len(orig) != len(shipped):
        return [f'size {len(shipped)} != original {len(orig)}']
    offs = []
    for o, old, new, name in edit_offsets(orig):
        got = struct.unpack_from('<f', shipped, o)[0]
        if struct.pack('<f', got) != struct.pack('<f', new):
            problems.append(f'{name}: {got} != declared {new}')
        offs.append(o)
    p = 0
    for o in sorted(offs) + [len(orig)]:          # everything outside the declared floats must be identical
        if orig[p:o] != shipped[p:o]:
            first = next(i for i in range(p, o) if orig[i] != shipped[i])
            problems.append(f'undeclared change at {first:#x}')
            break
        p = o + 4
    return problems


def main(argv):
    if len(argv) == 3 and argv[0] == '--verify':
        orig = zstd.decompress(open(os.path.join(argv[1], 'Effect', ARCHIVE), 'rb').read())
        shipped = zstd.decompress(open(os.path.join(argv[2], 'Effect', ARCHIVE), 'rb').read())
        problems = verify(orig, shipped)
        extra = sorted(set(os.listdir(os.path.join(argv[2], 'Effect'))) - {ARCHIVE})
        problems += [f'unexpected file Effect/{x}' for x in extra]
        for p in problems:
            print('PROBLEM', p)
        print(f'build_effect --verify: {len(EFFECT_EDITS)} declared edits, {len(problems)} problem(s)')
        return 1 if problems else 0
    if len(argv) == 2:
        orig = zstd.decompress(open(os.path.join(argv[0], 'Effect', ARCHIVE), 'rb').read())
        d = build(orig)
        assert not verify(orig, d)
        out = os.path.join(argv[1], 'romfs', 'Effect')
        os.makedirs(out, exist_ok=True)
        c = zstd.compress(bytes(d), level=19)
        assert zstd.decompress(c) == bytes(d)
        open(os.path.join(out, ARCHIVE), 'wb').write(c)
        print(f'wrote {os.path.join(out, ARCHIVE)} ({len(c)} bytes, {len(EFFECT_EDITS)} edits)')
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
