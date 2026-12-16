"""Apply and verify every enabled line of the SMBW 1.2.1 .pchtxt against the flat 1.2.1 image.

Verifies:
- Header (@nsobid, @flag offset_shift 0x100), @enabled..@stop block, no duplicate addresses
- Every write is inside .text [0, 0x02138650) or one of the 5 known .rodata constants
- Every overwritten .text word is either:
    * one of the 11 hook sites with its expected original instruction, or
    * inside a verified usable alignment gap (zero-filled, follows ret/b/br, ends on 16-byte
      boundary, no branch/adr/ldr-literal targets any word in the gap)
- Applies the patch to a copy of the image, disassembles every patched instruction, and traces
  control flow from all 11 hooks:
    * every patched instruction disassembles cleanly and is not a native-runner-rewritten
      instruction (svc, x18/w18, TPIDR mrs/msr, exclusive load/store, sub sp, sp, reg)
    * every branch target is valid (another patched instruction or the hook's expected return)
    * every non-terminal instruction falls through to another patched instruction (no falling off a gap)
    * every PC-relative literal load targets a patched literal word in .text
    * every .text patch word is reachable code, a hook, or a referenced literal (zero orphans)
    * original instructions are preserved in each cave that executes them

usage: python tools/verify_pchtxt.py [pchtxt] [--bin <main-1.2.1.bin>] [-q]
Reads SMBW_MAIN_BIN if --bin is not given.
"""
import argparse
import os
import re
import struct
import sys
from collections import deque

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from find_gaps import (
    RO_START,
    TEXT_END,
    branch_targets,
    forbidden_instruction_reason,
    gap_problems,
)

BUILD_ID = 'FF773E90972D544EB79406EAA65396D53C43EFB9'

EXPECTED_RODATA = {
    0x02AEEDB4: (0x3FE38E3B, 0x3FAAAAAB),  # 16/9 -> 4/3
    0x02AEE9E8: (0x41DC71C9, 0x41A55555),  # 27.5556 -> 20.6667
    0x02AEE968: (0x415C71C9, 0x41255555),  # 13.7778 -> 10.3333
    0x02AEE834: (0xC15C71C9, 0xC1255555),  # -13.7778 -> -10.3333
    0x02AEEBD8: (0xC1DC71C9, 0xC1A55555),  # -27.5556 -> -20.6667
}

# hook_addr -> (name, expected_orig_word, expected_return_addr, must_preserve_orig)
HOOK_SPECS = {
    0x00136A80: ('loader', 0xBD49E900, 0x00136A84, False),
    0x002E2B30: ('B',      0x1E25F001, 0x002E2B34, True),
    0x005E428C: ('E',      0xA940A7E8, 0x005E4290, True),
    0x006C6358: ('F1',     0x1E25F009, 0x006C635C, True),
    0x006C6364: ('F2',     0xBD49E928, 0x006C6368, True),
    0x006C66DC: ('A',      0x1E2438E2, 0x006C66E0, True),
    0x006C66E8: ('Y',      0xBD406BED, 0x006C66EC, True),
    0x006C6FD0: ('G',      0x91065288, 0x006C6FE8, False),
    0x006C7BEC: ('H',      0xBD41A269, 0x006C6AE0, True),
    0x00833B00: ('D',      0xA940A7E8, 0x00833B04, True),
    0x01781B70: ('K',      0xA9452508, 0x01781B74, True),
}


def decode_b_target(pc, w):
    if (w & 0xFC000000) == 0x14000000:
        imm = w & 0x03FFFFFF
        if imm & (1 << 25):
            imm -= 1 << 26
        return pc + (imm << 2)
    return None


def decode_cond_target(pc, w):
    if (w & 0xFF000010) == 0x54000000 or (w & 0x7E000000) == 0x34000000:
        imm = (w >> 5) & 0x7FFFF
        if imm & (1 << 18):
            imm -= 1 << 19
        return pc + (imm << 2)
    if (w & 0x7E000000) == 0x36000000:
        imm = (w >> 5) & 0x3FFF
        if imm & (1 << 13):
            imm -= 1 << 14
        return pc + (imm << 2)
    return None


def decode_ldr_lit_target(pc, w):
    if (w & 0x3B000000) == 0x18000000:
        imm = (w >> 5) & 0x7FFFF
        if imm & (1 << 18):
            imm -= 1 << 19
        return pc + (imm << 2)
    return None


def is_forbidden_control_flow(w):
    """Reject bl, blr, br, ret, eret inside cave code (caves return only via `b`)."""
    if (w & 0xFC000000) == 0x94000000:  # bl
        return 'bl'
    if (w & 0xFE000000) == 0xD6000000:  # br/blr/ret/eret/drps
        return 'indirect branch/ret'
    return None


def parse_pchtxt(path):
    txt = open(path, encoding='utf-8').read()
    lines_all = txt.lstrip('\ufeff').splitlines()
    assert lines_all and lines_all[0].strip().upper() == f'@NSOBID-{BUILD_ID}', (
        f'unexpected first line: {lines_all[0] if lines_all else "(empty)"}'
    )
    assert '@flag offset_shift 0x100' in txt, 'missing @flag offset_shift 0x100'
    if '@enabled' not in txt or '@stop' not in txt:
        sys.exit('ERROR: pchtxt missing @enabled or @stop block')

    enabled = txt.split('@enabled', 1)[1].split('@stop', 1)[0]
    lines = []
    patch = {}
    duplicates = []
    for line in enabled.splitlines():
        m = re.match(r'^([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})$', line.strip())
        if not m:
            continue
        addr = int(m.group(1), 16)
        raw = bytes.fromhex(m.group(2))
        word = struct.unpack('<I', raw)[0]
        if addr in patch:
            duplicates.append(addr)
        patch[addr] = word
        lines.append((addr, word, raw))
    assert not duplicates, f'Duplicate addresses found in patch: {[hex(a) for a in duplicates]}'
    return lines, patch


def verify_patch(path, bin_path, quiet=False):
    lines, patch = parse_pchtxt(path)
    orig_img = open(bin_path, 'rb').read()
    assert len(orig_img) >= max(EXPECTED_RODATA) + 4, (
        f'image too short ({len(orig_img):#x}); pass full flat 1.2.1 image'
    )

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

    # 1. Segment bounds and .rodata check
    text_addrs = set()
    ro_addrs = set()
    for addr, word, _ in lines:
        assert addr % 4 == 0, f'unaligned patch address 0x{addr:08X}'
        if 0 <= addr < TEXT_END:
            text_addrs.add(addr)
        elif addr in EXPECTED_RODATA:
            exp_orig, exp_new = EXPECTED_RODATA[addr]
            got_orig = struct.unpack_from('<I', orig_img, addr)[0]
            assert got_orig == exp_orig, (
                f'.rodata 0x{addr:08X}: expected original 0x{exp_orig:08X}, found 0x{got_orig:08X}'
            )
            assert word == exp_new, (
                f'.rodata 0x{addr:08X}: expected patched 0x{exp_new:08X}, found 0x{word:08X}'
            )
            ro_addrs.add(addr)
        else:
            raise AssertionError(f'Patch address 0x{addr:08X} is outside .text and not a known .rodata constant')

    assert ro_addrs == set(EXPECTED_RODATA), f'Missing .rodata writes: {[hex(a) for a in set(EXPECTED_RODATA) - ro_addrs]}'

    # 2. Apply patch to a copy of the image
    patched_img = bytearray(orig_img)
    for addr, word, _ in lines:
        struct.pack_into('<I', patched_img, addr, word)

    # 3. Verify every .text write is either a valid hook site or a verified usable gap
    targets = branch_targets(orig_img, TEXT_END)
    hook_addrs = set(HOOK_SPECS)
    missing_hooks = hook_addrs - text_addrs
    assert not missing_hooks, f'Missing hooks: {[hex(a) for a in sorted(missing_hooks)]}'

    for haddr, (hname, exp_orig, exp_ret, _) in sorted(HOOK_SPECS.items()):
        got_orig = struct.unpack_from('<I', orig_img, haddr)[0]
        assert got_orig == exp_orig, (
            f'Hook {hname} @ 0x{haddr:08X}: expected original 0x{exp_orig:08X}, found 0x{got_orig:08X}'
        )
        reason = forbidden_instruction_reason(md, haddr, got_orig)
        assert reason is None, f'Hook {hname} @ 0x{haddr:08X} original instruction is forbidden: {reason}'
        w_patched = struct.unpack_from('<I', patched_img, haddr)[0]
        tgt = decode_b_target(haddr, w_patched)
        assert tgt is not None and tgt in text_addrs and tgt not in hook_addrs, (
            f'Hook {hname} @ 0x{haddr:08X} does not branch to a patched cave inside .text (got 0x{w_patched:08X})'
        )

    # Group contiguous non-hook .text writes into gap runs and validate each run
    cave_addrs_sorted = sorted(text_addrs - hook_addrs)
    gap_runs = []
    for a in cave_addrs_sorted:
        if gap_runs and a == gap_runs[-1][1]:
            gap_runs[-1] = (gap_runs[-1][0], a + 4)
        else:
            gap_runs.append((a, a + 4))

    for gstart, gend in gap_runs:
        probs = gap_problems(orig_img, gstart, gend - gstart, targets, TEXT_END)
        assert not probs, f'Cave run 0x{gstart:08X}..0x{gend:08X} failed gap checks: {probs}'

    # 4. Trace control flow on the patched image from each hook
    reachable_code = set()
    lit_addrs = set()
    for haddr, (hname, exp_orig, exp_ret, must_preserve) in sorted(HOOK_SPECS.items()):
        entry = decode_b_target(haddr, struct.unpack_from('<I', patched_img, haddr)[0])
        seen = set()
        exits = set()
        found_orig = False
        q = deque([entry])
        while q:
            pc = q.popleft()
            if pc in seen:
                continue
            assert pc in text_addrs and pc not in hook_addrs, (
                f'Cave {hname}: control flow reached unpatched/hook address 0x{pc:08X}'
            )
            seen.add(pc)
            reachable_code.add(pc)
            w = struct.unpack_from('<I', patched_img, pc)[0]
            if w == exp_orig:
                found_orig = True

            insns = list(md.disasm(struct.pack('<I', w), pc))
            assert insns, f'Cave {hname}: word at 0x{pc:08X} (0x{w:08X}) failed to disassemble'
            reason = forbidden_instruction_reason(md, pc, w)
            assert reason is None, f'Cave {hname}: forbidden instruction at 0x{pc:08X}: {reason}'
            cf_bad = is_forbidden_control_flow(w)
            assert cf_bad is None, f'Cave {hname}: disallowed {cf_bad} at 0x{pc:08X}'

            bt = decode_b_target(pc, w)
            if bt is not None:
                if bt in text_addrs and bt not in hook_addrs:
                    q.append(bt)
                else:
                    exits.add(bt)
                continue

            ct = decode_cond_target(pc, w)
            if ct is not None:
                if ct in text_addrs and ct not in hook_addrs:
                    q.append(ct)
                else:
                    exits.add(ct)
                assert (pc + 4) in text_addrs and (pc + 4) not in hook_addrs, (
                    f'Cave {hname}: conditional branch at 0x{pc:08X} falls through to unpatched 0x{pc + 4:08X}'
                )
                q.append(pc + 4)
                continue

            lt = decode_ldr_lit_target(pc, w)
            if lt is not None:
                assert lt in text_addrs and lt not in hook_addrs, (
                    f'Cave {hname}: ldr literal at 0x{pc:08X} targets unpatched 0x{lt:08X}'
                )
                lit_addrs.add(lt)

            assert (pc + 4) in text_addrs and (pc + 4) not in hook_addrs, (
                f'Cave {hname}: instruction at 0x{pc:08X} falls through to unpatched 0x{pc + 4:08X}'
            )
            q.append(pc + 4)

        assert exits == {exp_ret}, (
            f'Cave {hname}: expected return {{0x{exp_ret:08X}}}, got {[hex(e) for e in sorted(exits)]}'
        )
        if must_preserve:
            assert found_orig, (
                f'Cave {hname}: preserved original instruction 0x{exp_orig:08X} not found in reachable cave'
            )

    # 5. Disjointness and zero-orphan check
    overlap = reachable_code & lit_addrs
    assert not overlap, f'Addresses used as both code and literal: {[hex(a) for a in sorted(overlap)]}'
    orphans = (text_addrs - hook_addrs) - (reachable_code | lit_addrs)
    assert not orphans, f'Unreachable/orphan patch words in .text: {[hex(a) for a in sorted(orphans)]}'

    # 6. Print disassembly listing unless quiet
    if not quiet:
        for addr, word, raw in lines:
            if addr >= RO_START:
                print(f'{addr:08X} {raw.hex().upper()}  (rodata float {struct.unpack("<f", raw)[0]:.6g})')
            elif addr in lit_addrs:
                print(f'{addr:08X} {raw.hex().upper()}  (literal float {struct.unpack("<f", raw)[0]:.6g} / u32 {word})')
            else:
                ins = list(md.disasm(raw, addr))[0]
                tag = f'  [hook {HOOK_SPECS[addr][0]}]' if addr in HOOK_SPECS else ''
                print(f'{addr:08X} {raw.hex().upper()}  {ins.mnemonic:8s} {ins.op_str}{tag}')

    print(
        f'\nverify_pchtxt: OK ({len(lines)} patch lines: {len(ro_addrs)} rodata, '
        f'{len(hook_addrs)} hooks, {len(reachable_code)} cave insns, {len(lit_addrs)} literals; '
        f'{len(gap_runs)} verified .text gaps, 0 forbidden insns, 0 orphans, 0 errors)'
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    default_pch = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', 'mod', 'Native 4x3 Aspect Ratio', 'exefs', '1.2.1.pchtxt'
    )
    ap.add_argument('pchtxt', nargs='?', default=default_pch, help='Path to 1.2.1.pchtxt')
    ap.add_argument('--bin', dest='bin_path', default=None, help='Path to flat 1.2.1 image (default: SMBW_MAIN_BIN)')
    ap.add_argument('-q', '--quiet', action='store_true', help='Print summary only')
    args = ap.parse_args(argv)

    bin_path = args.bin_path or os.environ.get('SMBW_MAIN_BIN')
    if not bin_path:
        sys.exit('set SMBW_MAIN_BIN or pass --bin <main-1.2.1.bin>')
    verify_patch(args.pchtxt, bin_path, quiet=args.quiet)


if __name__ == '__main__':
    main()
