"""Alignment-gap rules and native-runner instruction checks for Pokemon Sword and Shield 1.3.2 code caves.

Cave code must lie inside .text (native runners such as Peanuts Native rebuild the module from its
segments and drop the padding after .text). A usable gap is a zero-filled run inside .text that:
  1. immediately follows an unconditional ret, b or br,
  2. ends on a 16-byte alignment boundary,
  3. holds no word that any branch, adr or PC-relative literal load in .text targets.
Same rules as SMBW tools/find_gaps.py and BotW tools/mkpatch_190.py (each game keeps its own copy).

usage (survey): python tools/gaps.py [--game sword|shield] [--main-bin <main.bin>]
"""
import argparse
import os
import re
import struct
from collections import Counter

TEXT_END = 0x01900F30      # Sword; Shield is 0x01900FC0 (callers pass text_end)

_EXCL_MNEMS = frozenset({
    'ldxr', 'ldxrb', 'ldxrh', 'ldxp', 'ldaxr', 'ldaxrb', 'ldaxrh', 'ldaxp',
    'stxr', 'stxrb', 'stxrh', 'stxp', 'stlxr', 'stlxrb', 'stlxrh', 'stlxp', 'clrex',
})
_X18_RE = re.compile(r'\b[xw]18\b')
_SUB_SP_REG_RE = re.compile(r'^sp,\s*sp,\s*[xw]\d+')


def is_uncond_end(w):
    return (w == 0xD65F03C0                       # ret
            or (w & 0xFC000000) == 0x14000000     # b imm26
            or (w & 0xFFFFFC1F) == 0xD61F0000)    # br xN


def branch_targets(img, text_end=TEXT_END):
    """Word addresses targeted by any b/bl, b.cond/cbz/cbnz, tbz/tbnz, adr or ldr-literal in .text."""
    words = struct.unpack_from(f'<{text_end // 4}I', img, 0)
    t = set()
    for i, x in enumerate(words):
        pc = i * 4
        if (x & 0x7C000000) == 0x14000000:
            imm = x & 0x3FFFFFF
            t.add(pc + ((imm - (1 << 26)) if imm & (1 << 25) else imm) * 4)
        elif (x & 0xFF000010) == 0x54000000 or (x & 0x7E000000) == 0x34000000:
            imm = (x >> 5) & 0x7FFFF
            t.add(pc + ((imm - (1 << 19)) if imm & (1 << 18) else imm) * 4)
        elif (x & 0x7E000000) == 0x36000000:
            imm = (x >> 5) & 0x3FFF
            t.add(pc + ((imm - (1 << 14)) if imm & (1 << 13) else imm) * 4)
        elif (x & 0x9F000000) == 0x10000000:
            imm = (((x >> 5) & 0x7FFFF) << 2) | ((x >> 29) & 3)
            t.add((pc + ((imm - (1 << 21)) if imm & (1 << 20) else imm)) & ~3)
        elif (x & 0x3B000000) == 0x18000000:
            imm = (x >> 5) & 0x7FFFF
            tgt = pc + ((imm - (1 << 19)) if imm & (1 << 18) else imm) * 4
            opc, is_fp = (x >> 30) & 3, (x >> 26) & 1
            n = 4 if (is_fp and opc == 2) else 2 if opc == 1 else 1
            t.update(tgt + 4 * k for k in range(n))
    return t


def gap_of(img, addr, text_end=TEXT_END):
    """(start, end) of the zero run holding addr, or None if the word is not zero."""
    word = lambda a: struct.unpack_from('<I', img, a)[0]
    if not 0 <= addr < text_end or word(addr) != 0:
        return None
    s, e = addr, addr + 4
    while s >= 4 and word(s - 4) == 0:
        s -= 4
    while e < text_end and word(e) == 0:
        e += 4
    return s, e


def gap_problems(img, addr, targets, text_end=TEXT_END):
    """Rule violations for using the original word at addr as cave space ([] if usable)."""
    g = gap_of(img, addr, text_end)
    if g is None:
        return ['outside .text or not zero in the original']
    s, e = g
    probs = []
    if s < 4 or not is_uncond_end(struct.unpack_from('<I', img, s - 4)[0]):
        probs.append('gap does not follow ret/b/br')
    if e % 16:
        probs.append('gap does not end on a 16-byte boundary')
    if any(a in targets for a in range(s, e, 4)):
        probs.append('gap holds a branch/literal target')
    return probs


def find_all_gaps(img, targets=None, text_end=TEXT_END):
    if targets is None:
        targets = branch_targets(img, text_end)
    words = struct.unpack_from(f'<{text_end // 4}I', img, 0)
    out, i, n = [], 1, len(words)
    while i < n:
        if words[i] == 0 and is_uncond_end(words[i - 1]):
            j = i
            while j < n and words[j] == 0:
                j += 1
            if (j * 4) % 16 == 0 and not any(a in targets for a in range(i * 4, j * 4, 4)):
                out.append((i * 4, (j - i) * 4))
            i = j
        else:
            i += 1
    return out


def forbidden_reason(md, addr, word):
    """Reason string if a native runner rewrites this instruction (so it must not be patched or used)."""
    ins = list(md.disasm(struct.pack('<I', word), addr))
    if not ins:
        return None
    mn, op = ins[0].mnemonic.lower(), ins[0].op_str.lower()
    if mn == 'svc' or (word & 0xFFE0001F) == 0xD4000001:
        return 'svc'
    if mn in _EXCL_MNEMS or (word & 0x3F000000) == 0x08000000:
        return f'exclusive ({mn})'
    if _X18_RE.search(op):
        return f'x18/w18 use ({mn} {op})'
    if mn in ('mrs', 'msr') and 'tpidr' in op:
        return f'TPIDR system register ({mn} {op})'
    if mn in ('sub', 'subs') and _SUB_SP_REG_RE.match(op):
        return f'sub sp, sp, reg ({mn} {op})'
    return None


def main():
    ap = argparse.ArgumentParser()
    from verify_pchtxt import GAMES     # here, not at the top: verify_pchtxt imports this module
    ap.add_argument('--game', choices=sorted(GAMES), default='sword')
    ap.add_argument('--main-bin')
    args = ap.parse_args()
    cfg = GAMES[args.game]
    main_bin = args.main_bin or os.environ.get(cfg['env'])
    if not main_bin:
        raise SystemExit(f"set {cfg['env']} or pass --main-bin")
    img = open(main_bin, 'rb').read()
    for hook, word, *_ in cfg['hooks']:
        if struct.unpack_from('<I', img, hook)[0] != word:
            raise SystemExit(f'{main_bin} is not {args.game} 1.3.2 (word at {hook:#010x})')
    gaps = find_all_gaps(img, text_end=cfg['text_end'])
    c = Counter(l for _, l in gaps)
    print(f'{len(gaps)} usable gaps ({sum(l for _, l in gaps)} bytes) in .text [0, {cfg['text_end']:#x}): '
          + ', '.join(f'{k}B: {v}' for k, v in sorted(c.items())))


if __name__ == '__main__':
    main()
