"""Generate and check the shipped BotW 1.9.0 code patch (exact 4:3 3D aspect).

usage: python -I tools/mkpatch_190.py <main> [out.pchtxt]

<main> is the 1.9.0 exefs `main`, either the NSO itself (needs the `lz4` module; run without -I if it lives
in your user site-packages) or the decompressed flat image. Default output:
tools/hand-edited/exefs/1.9.0.pchtxt (copied into mod-1.9.0/ as is).

Like-for-like port of the shipped 1.6.0 patch (tools/hand-edited/exefs/1.6.0.pchtxt): the same three aspect
writes, located in 1.9.0 by function identity, not by instruction shape (see docs/DEVELOPMENT.md):

  1.6.0 0x00E0AD68 -> 1.9.0 0x00D41518  viewport-10 camera setup (near 1, far 10000, fovy 30 deg); fdiv s3 -> 4/3
  1.6.0 0x015C2148 -> 1.9.0 0x010EDB0C  camera-slot projection setter; 4/3 only for slot A
                                        ([0x01E39D10] + 0x28). 1.6.0 inlined slot A (patched) and slot B
                                        (0x015C2218, left alone); 1.9.0 shares one function, hence the check.
  1.6.0 0x01271870 -> 1.9.0 0x00EB4A28  sead::PerspectiveProjection::getAspect -> 4/3

Every patched byte is inside .text: hosts that apply patches only within the code segment (a native runner on
Android) ignore lines past its end. Sites 1 and 3 become one in-place `ldr s, =4/3` whose literal sits in a
nearby alignment gap; site 2's slot-A check runs through four 12-byte alignment gaps chained with `b`. Each gap
must be zero-filled, follow an unconditional ret/b/br, end on a 16-byte boundary and be no branch's target;
the script checks all of that, and the original instructions, before writing.
"""
import os, struct, sys

BUILD_ID = 'CD57B23FA4BBAD65803D9788C01821EE'
TEXT_END = 0x015A1C64
SITE_VIEWPORT, SITE_SLOT, SITE_GETASPECT = 0x00D41518, 0x010EDB0C, 0x00EB4A28
ORIGINAL = {SITE_VIEWPORT: 0x1E211803,   # fdiv s3, s0, s1
            SITE_SLOT: 0x1E211800,       # fdiv s0, s0, s1
            SITE_GETASPECT: 0xBD40B000}  # ldr s0, [x0, #0xb0]
SINGLETON = 0x01E39D10                   # camera-slot owner; slot A at +0x28 (wrapper 0x010ED820)
FOUR_THIRDS = 0x3FAAAAAB
LIT_VIEWPORT = 0x00D461BC                # 4-byte alignment gap, 4/3 literal for site 1
LIT_GETASPECT = 0x00EB3714               # 12-byte alignment gap (first word), 4/3 literal for site 3
G1, G2, G3, G4 = 0x010E47A4, 0x010E1CF4, 0x010E1C94, 0x010FE424   # 12-byte gaps for site 2


def b(pc, t):
    assert (t - pc) % 4 == 0 and -(1 << 27) <= t - pc < (1 << 27), f'b {pc:#x} -> {t:#x} out of range'
    return 0x14000000 | (((t - pc) >> 2) & 0x3FFFFFF)


def ldr_s(pc, t, rt):
    assert (t - pc) % 4 == 0 and -(1 << 20) <= t - pc < (1 << 20), f'ldr {pc:#x} -> {t:#x} out of reach'
    return 0x1C000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | rt


def adrp(pc, t, rd):
    o = ((t & ~0xFFF) - (pc & ~0xFFF)) >> 12
    return 0x90000000 | ((o & 3) << 29) | (((o >> 2) & 0x7FFFF) << 5) | rd


def load_text(path):
    d = open(path, 'rb').read()
    if d[:4] != b'NSO0':
        return d
    bid = d[0x40:0x50].hex().upper()
    if bid != BUILD_ID:
        sys.exit(f'build ID {bid}, expected {BUILD_ID} (game 1.9.0)')
    flags = struct.unpack_from('<I', d, 0xC)[0]
    foff, _, size = struct.unpack_from('<III', d, 0x10)
    raw = d[foff:foff + struct.unpack_from('<I', d, 0x60)[0]]
    if flags & 1:
        import lz4.block
        raw = lz4.block.decompress(raw, uncompressed_size=size)
    return raw


def build():
    """[(address, word, comment)]: the three sites first, then the gap contents."""
    return [
        (SITE_VIEWPORT, ldr_s(SITE_VIEWPORT, LIT_VIEWPORT, 3), 'site 1: ldr s3, =4/3'),
        (SITE_SLOT, b(SITE_SLOT, G1), 'site 2: b gap 1'),
        (SITE_GETASPECT, ldr_s(SITE_GETASPECT, LIT_GETASPECT, 0), 'site 3: ldr s0, =4/3 (ret follows)'),
        (LIT_VIEWPORT, FOUR_THIRDS, 'site 1 literal 4/3'),
        (LIT_GETASPECT, FOUR_THIRDS, 'site 3 literal 4/3'),
        (G1 + 0, 0x1E211800, 'gap 1: fdiv s0, s0, s1 (game value)'),
        (G1 + 4, adrp(G1 + 4, SINGLETON, 8), 'gap 1: adrp x8, singleton page'),
        (G1 + 8, b(G1 + 8, G2), 'gap 1: b gap 2'),
        (G2 + 0, 0xF9400000 | ((SINGLETON & 0xFFF) // 8 << 10) | (8 << 5) | 8, 'gap 2: ldr x8, [x8, #lo12]'),
        (G2 + 4, 0x91000000 | (0x28 << 10) | (8 << 5) | 8, 'gap 2: add x8, x8, #0x28 (slot A)'),
        (G2 + 8, b(G2 + 8, G3), 'gap 2: b gap 3'),
        (G3 + 0, 0xEB13011F, 'gap 3: cmp x8, x19'),
        (G3 + 4, ldr_s(G3 + 4, G4 + 8, 1), 'gap 3: ldr s1, =4/3'),
        (G3 + 8, b(G3 + 8, G4), 'gap 3: b gap 4'),
        (G4 + 0, 0x1E200C00 | (0 << 16) | (0x0 << 12) | (1 << 5) | 0, 'gap 4: fcsel s0, s1, s0, eq (eq: slot A)'),
        (G4 + 4, b(G4 + 4, SITE_SLOT + 4), 'gap 4: b back'),
        (G4 + 8, FOUR_THIRDS, 'gap 4: literal 4/3'),
    ]


def branch_targets(img):
    n = TEXT_END // 4
    w = struct.unpack_from(f'<{n}I', img, 0)
    sx = lambda v, bits: v - (1 << bits) if (v >> (bits - 1)) & 1 else v
    t = set()
    for i, x in enumerate(w):
        pc = i * 4
        if (x & 0x7C000000) == 0x14000000:
            t.add(pc + sx(x & 0x3FFFFFF, 26) * 4)
        elif (x & 0xFF000010) == 0x54000000 or (x & 0x7E000000) == 0x34000000:
            t.add(pc + sx((x >> 5) & 0x7FFFF, 19) * 4)
        elif (x & 0x7E000000) == 0x36000000:
            t.add(pc + sx((x >> 5) & 0x3FFF, 14) * 4)
        elif (x & 0x9F000000) == 0x10000000:
            t.add(pc + sx((((x >> 5) & 0x7FFFF) << 2) | ((x >> 29) & 3), 21))
    return t


def gap_problems(img, start, length, targets):
    word = lambda a: struct.unpack_from('<I', img, a)[0]
    probs = []
    if any(word(a) for a in range(start, start + length, 4)):
        probs.append('not zero-filled')
    prev = word(start - 4)
    if not (prev == 0xD65F03C0 or (prev & 0xFC000000) == 0x14000000 or (prev & 0xFFFFFC1F) == 0xD61F0000):
        prev2 = word(start - 8)   # a 4-byte literal may sit after an earlier zero word of the same gap
        if prev != 0 or not (prev2 == 0xD65F03C0 or (prev2 & 0xFC000000) == 0x14000000):
            probs.append('does not follow ret/b/br')
    end = start + length
    while end % 16 and word(end) == 0:
        end += 4
    if end % 16:
        probs.append('gap does not end on a 16-byte boundary')
    if any(a in targets for a in range(start, start + length, 4)):
        probs.append('is a branch target')
    return probs


def check(img, patches):
    problems = []
    if len(img) < TEXT_END:
        problems.append(f'image is {len(img):#x} bytes, too short for .text end {TEXT_END:#x}')
        return problems
    for a, w in ORIGINAL.items():
        got = struct.unpack_from('<I', img, a)[0]
        if got != w:
            problems.append(f'{a:08X}: expected original {w:08X}, found {got:08X}')
    targets = branch_targets(img)
    for start, length in ((LIT_VIEWPORT, 4), (LIT_GETASPECT, 4), (G1, 12), (G2, 12), (G3, 12), (G4, 12)):
        problems += [f'gap {start:08X}: {p}' for p in gap_problems(img, start, length, targets)]
    for a, w, _ in patches:
        if not 0 <= a < TEXT_END:
            problems.append(f'{a:08X}: outside .text')
    return problems


def render(patches):
    hx = lambda w: struct.pack('<I', w).hex().upper()
    lines = [
        f'@nsobid-{BUILD_ID}', '', '@flag print_values', '@flag offset_shift 0x100', '',
        '// Native 4x3 Aspect Ratio: 3D aspect ratio 16:9 -> exactly 4:3 (BOTW 1.9.0 only).',
        '// Generated by tools/mkpatch_190.py: like-for-like port of the shipped 1.6.0 patch (the same three',
        '// aspect writes, located in 1.9.0). Every patched byte is inside .text: the literals (4/3 = 3FAAAAAB)',
        '// and the slot-A check sit in alignment gaps between functions.',
        '// Do NOT enable together with another BOTW aspect patch.', '', '@enabled',
    ]
    for a, w, c in patches:
        lines.append(f'// {c}')
        lines.append(f'{a:08X} {hx(w)}')
    lines.append('@stop')
    return '\n'.join(lines) + '\n'


def main(argv):
    if len(argv) not in (1, 2):
        sys.exit(__doc__)
    here = os.path.dirname(os.path.abspath(__file__))
    out = argv[1] if len(argv) == 2 else os.path.join(here, 'hand-edited', 'exefs', '1.9.0.pchtxt')
    img = load_text(argv[0])
    patches = build()
    problems = check(img, patches)
    if problems:
        sys.exit('refusing to write:\n  ' + '\n  '.join(problems))
    text = render(patches)
    if os.path.exists(out) and open(out, encoding='utf-8').read() == text:
        print(f'{out}: up to date')
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    print(f'wrote {out}')


if __name__ == '__main__':
    main(sys.argv[1:])
