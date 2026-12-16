"""Survey usable alignment gaps inside .text for SMBW 1.2.1 and check native-runner constraints.

usage: python tools/find_gaps.py <main-1.2.1.bin> [--pchtxt <1.2.1.pchtxt>] [--nso <main>]

Checks every zero-filled run inside .text [0, 0x02138650) using the four gap rules
(same as BotW tools/mkpatch_190.py):
  1. Zero-filled
  2. Immediately follows an unconditional ret, b, or br
  3. Ends on a 16-byte alignment boundary
  4. No branch, adr, or PC-relative literal load targets any word inside the gap

Also checks:
  (a) None of the 11 hooked original instructions or current cave instructions is a
      native-runner-rewritten instruction (svc, x18/w18 use, TPIDR system registers,
      exclusive loads/stores, sub sp, sp, xN).
  (b) Optionally, with --nso <main>, verifies that the .bss mailboxes 0x037D1F00-0x037D1F3B
      lie inside the NSO header's .bss size (not page slack after it).
"""
import argparse
import os
import re
import struct
import sys
from collections import Counter

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

TEXT_START = 0x00000000
TEXT_END = 0x02138650
RO_START = 0x02139000
RO_END = 0x0338BC78
DATA_START = 0x0338C000
DATA_END = 0x03728DF8
BSS_MAILBOX_START = 0x037D1F00
BSS_MAILBOX_END = 0x037D1F3C  # exclusive (covers 0x037D1F00..0x037D1F3B)

HOOK_SITES = {
    0x00136A80: 'loader',
    0x002E2B30: 'B',
    0x005E428C: 'E',
    0x006C6358: 'F1',
    0x006C6364: 'F2',
    0x006C66DC: 'A',
    0x006C66E8: 'Y',
    0x006C6FD0: 'G',
    0x006C7BEC: 'H',
    0x00833B00: 'D',
    0x01781B70: 'K',
}

_EXCL_MNEMS = frozenset({
    'ldxr', 'ldxrb', 'ldxrh', 'ldxp',
    'ldaxr', 'ldaxrb', 'ldaxrh', 'ldaxp',
    'stxr', 'stxrb', 'stxrh', 'stxp',
    'stlxr', 'stlxrb', 'stlxrh', 'stlxp',
    'clrex',
})
_X18_RE = re.compile(r'\b[xw]18\b')
_SUB_SP_REG_RE = re.compile(r'^sp,\s*sp,\s*[xw]\d+')


def is_uncond_end(w):
    """True if word w is an unconditional ret, b, or br."""
    return (
        w == 0xD65F03C0                       # ret (x30)
        or (w & 0xFC000000) == 0x14000000     # b imm26
        or (w & 0xFFFFFC1F) == 0xD61F0000     # br xN
    )


def branch_targets(img, text_end=TEXT_END):
    """Return set of word-aligned addresses targeted by any branch, adr, or ldr-literal in .text."""
    n = text_end // 4
    words = struct.unpack_from(f'<{n}I', img, 0)
    t = set()
    for i, x in enumerate(words):
        pc = i * 4
        if (x & 0x7C000000) == 0x14000000:  # B / BL
            imm = x & 0x3FFFFFF
            if imm & (1 << 25):
                imm -= 1 << 26
            t.add(pc + imm * 4)
        elif (x & 0xFF000010) == 0x54000000 or (x & 0x7E000000) == 0x34000000:  # B.cond / CBZ / CBNZ
            imm = (x >> 5) & 0x7FFFF
            if imm & (1 << 18):
                imm -= 1 << 19
            t.add(pc + imm * 4)
        elif (x & 0x7E000000) == 0x36000000:  # TBZ / TBNZ
            imm = (x >> 5) & 0x3FFF
            if imm & (1 << 13):
                imm -= 1 << 14
            t.add(pc + imm * 4)
        elif (x & 0x9F000000) == 0x10000000:  # ADR
            imm = (((x >> 5) & 0x7FFFF) << 2) | ((x >> 29) & 3)
            if imm & (1 << 20):
                imm -= 1 << 21
            tgt = pc + imm
            t.add(tgt & ~3)
        elif (x & 0x3B000000) == 0x18000000:  # LDR (literal) / PRFM (literal)
            imm = (x >> 5) & 0x7FFFF
            if imm & (1 << 18):
                imm -= 1 << 19
            tgt = pc + imm * 4
            opc = (x >> 30) & 3
            is_fp = (x >> 26) & 1
            if is_fp and opc == 2:      # 128-bit Q literal
                for off in (0, 4, 8, 12):
                    t.add(tgt + off)
            elif opc == 1:              # 64-bit X/D literal
                t.add(tgt)
                t.add(tgt + 4)
            else:                       # 32-bit W/S/SW literal or PRFM
                t.add(tgt)
    return t


def gap_problems(img, start, length, targets, text_end=TEXT_END):
    """Return list of rule violations for using [start, start + length) as a gap."""
    probs = []
    if start < 4 or start + length > text_end or start % 4 or length <= 0 or length % 4:
        return ['out of .text bounds or unaligned']
    word = lambda a: struct.unpack_from('<I', img, a)[0]
    if any(word(a) != 0 for a in range(start, start + length, 4)):
        probs.append('not zero-filled')
    # Walk back over any preceding zero words of the same gap (allows sub-slice usage)
    gap_start = start
    while gap_start >= 4 and word(gap_start - 4) == 0:
        gap_start -= 4
    if gap_start < 4 or not is_uncond_end(word(gap_start - 4)):
        probs.append('does not follow ret/b/br')
    end = start + length
    while end < text_end and word(end) == 0:
        end += 4
    if end % 16 != 0:
        probs.append('gap does not end on a 16-byte boundary')
    if any(a in targets for a in range(gap_start, end, 4)):
        probs.append('is a branch/literal target')
    return probs


def find_all_gaps(img, targets=None, text_end=TEXT_END):
    """Return sorted list of (start, length) usable maximal gaps inside .text."""
    if targets is None:
        targets = branch_targets(img, text_end)
    n = text_end // 4
    words = struct.unpack_from(f'<{n}I', img, 0)
    gaps = []
    i = 1
    while i < n:
        if words[i] == 0 and is_uncond_end(words[i - 1]):
            j = i
            while j < n and words[j] == 0:
                j += 1
            start = i * 4
            end = j * 4
            if end % 16 == 0:
                if not any(a in targets for a in range(start, end, 4)):
                    gaps.append((start, end - start))
            i = j
        else:
            i += 1
    return gaps


def forbidden_instruction_reason(md, addr, word):
    """Return a reason string if instruction is rewritten by native runners, else None."""
    raw = struct.pack('<I', word)
    insns = list(md.disasm(raw, addr))
    if not insns:
        return None
    ins = insns[0]
    mn = ins.mnemonic.lower()
    op = ins.op_str.lower()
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


def parse_pchtxt_enabled(path):
    """Return [(addr, word)] for all enabled 4-byte lines in a pchtxt."""
    txt = open(path, encoding='utf-8').read()
    enabled = txt.split('@enabled', 1)[1].split('@stop', 1)[0]
    out = []
    for line in enabled.splitlines():
        m = re.match(r'^([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})$', line.strip())
        if m:
            addr = int(m.group(1), 16)
            word = struct.unpack('<I', bytes.fromhex(m.group(2)))[0]
            out.append((addr, word))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('bin', help='Flat 1.2.1 image (main-1.2.1.bin)')
    ap.add_argument('--pchtxt', default=None, help='Optional pchtxt to check cave instructions')
    ap.add_argument('--nso', default=None, help='Optional NSO exefs/main to verify .bss size')
    args = ap.parse_args(argv)

    with open(args.bin, 'rb') as f:
        img = f.read()
    if len(img) < TEXT_END:
        sys.exit(f'image too short: {len(img):#x} < {TEXT_END:#x}')

    targets = branch_targets(img, TEXT_END)
    gaps = find_all_gaps(img, targets, TEXT_END)
    by_size = Counter(length for _, length in gaps)
    total_bytes = sum(length for _, length in gaps)
    print(f'Total usable gaps in .text [0, {TEXT_END:#x}): {len(gaps)} ({total_bytes} bytes)')
    print('  By size (bytes):', ', '.join(f'{sz}B: {by_size[sz]}' for sz in sorted(by_size)))
    print(f'  Total branch/adr/ldr-lit targets in .text: {len(targets)}')

    print('\nUsable gaps near each hook:')
    for hook_addr, name in sorted(HOOK_SITES.items()):
        near_1m = Counter(l for a, l in gaps if abs(a - hook_addr) < (1 << 20))
        near_32k = Counter(l for a, l in gaps if abs(a - hook_addr) < (1 << 15))
        s1m = ', '.join(f'{sz}B:{near_1m[sz]}' for sz in sorted(near_1m))
        s32k = ', '.join(f'{sz}B:{near_32k[sz]}' for sz in sorted(near_32k))
        tot1m = sum(near_1m.values())
        tot32k = sum(near_32k.values())
        print(f'  {name:7s} @ 0x{hook_addr:08X}: +-1MB={tot1m:4d} ({s1m}) | +-32KB={tot32k:3d} ({s32k})')

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    print('\nCheck (a): Hooked original instructions:')
    bad_hooks = 0
    for hook_addr, name in sorted(HOOK_SITES.items()):
        w = struct.unpack_from('<I', img, hook_addr)[0]
        ins = list(md.disasm(struct.pack('<I', w), hook_addr))
        desc = f'{ins[0].mnemonic} {ins[0].op_str}' if ins else '(unknown)'
        reason = forbidden_instruction_reason(md, hook_addr, w)
        status = f'FORBIDDEN: {reason}' if reason else 'OK'
        if reason:
            bad_hooks += 1
        print(f'  {name:7s} @ 0x{hook_addr:08X}: {w:08X}  {desc:32s}  [{status}]')

    if args.pchtxt:
        print(f'\nCheck (a): Current cave instructions in {args.pchtxt}:')
        bad_cave = 0
        checked = 0
        for addr, word in parse_pchtxt_enabled(args.pchtxt):
            if addr >= RO_START:
                continue
            checked += 1
            reason = forbidden_instruction_reason(md, addr, word)
            if reason:
                bad_cave += 1
                print(f'  0x{addr:08X}: {word:08X}  FORBIDDEN: {reason}')
        print(f'  Checked {checked} non-rodata patch words: {bad_cave} forbidden')

    if args.nso:
        d = open(args.nso, 'rb').read(0x100)
        assert d[:4] == b'NSO0', 'not an NSO'
        _, data_mo, data_sz = struct.unpack_from('<III', d, 0x30)
        bss_sz = struct.unpack_from('<I', d, 0x3C)[0]
        bss_end = data_mo + data_sz + bss_sz
        inside = (data_mo + data_sz) <= BSS_MAILBOX_START and BSS_MAILBOX_END <= bss_end
        print(f'\nCheck (b): NSO .bss bounds: 0x{data_mo + data_sz:08X}..0x{bss_end:08X} (size 0x{bss_sz:X})')
        print(f'  Mailboxes 0x{BSS_MAILBOX_START:08X}..0x{BSS_MAILBOX_END - 1:08X}: '
              f'{"INSIDE .bss" if inside else "OUTSIDE .bss!"} '
              f'(margin to end: {bss_end - BSS_MAILBOX_END} bytes)')
        if len(img) >= BSS_MAILBOX_END:
            nonzero = any(img[BSS_MAILBOX_START:BSS_MAILBOX_END])
            print(f'  Image bytes at mailbox range all zero: {not nonzero}')


if __name__ == '__main__':
    main()
