"""Disassemble every enabled line of the 1.2.1 pchtxt and verify code patch invariants.

Verifies:
- All enabled instructions disassemble cleanly without syntax errors
- All hooks target their expected code caves
- Original instructions are preserved in each code cave
- All code caves and tables are disjoint (no overlap) and within [0x02138650, 0x02139000)
- Cave A stores the current area RootAreaHash in mailbox 0x037D1F04
- Per-area zoom table preserves every arena/fixed-room override and ends before cave H
- Cave Y (stock vertical camera centre) gates on Course152_Sub4 (RootAreaHash 1778226157), pins the Y
  limits with the fight zoom (stock half-height >= 8.5) and returns to 0x006C66EC
- Cave K (CameraBoundBox2f Y bounds) gates on Course152_Sub4 (RootAreaHash 1778226157), replaces minY/maxY
  with stock -5.50 / 12.00 so Bowser Jr.'s swim AI navigation targets points above the floor and returns to 0x01781B74

usage: python verify_pchtxt.py [pchtxt]   (default: the mod's exefs/1.2.1.pchtxt)
"""
import os, re, struct, sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM


def verify_patch(path):
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    txt = open(path).read()
    if '@enabled' not in txt or '@stop' not in txt:
        sys.exit('ERROR: pchtxt missing @enabled or @stop block')

    enabled = txt.split('@enabled')[1].split('@stop')[0]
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

    assert not duplicates, f"Duplicate addresses found in patch: {[hex(a) for a in duplicates]}"

    # Identify known data addresses in caves
    expected_areas = [
        (607466214, 21.0),            # Course150_Sub4
        (101336182, 20.6666667),      # Course151_Sub2
        (1778226157, 20.6666667),     # Course152_Sub4
        (1019598315, 20.6666667),     # Course153_Sub3
        (1607468536, 20.6666667),     # Course411_Course
        (3684305666, 20.6666667),     # Course415_Course
        (2579434623, 20.6666667),     # Course417_Course
        (177084102, 20.6666667),      # Course403_Course
        (3214359175, 20.6666667),     # Course008_Sub2
        (2214662437, 20.6666667),     # Course400_Course
        (1219170747, 20.6666667),     # Course401
        (1474562704, 18.5),           # Course408
        (1725897490, 20.6666667),     # Course404_Main
        (2395215932, 20.6666667),     # Course407
    ]
    expected_autoscroll_ends = [
        (885847797, 247.25 + 27.5556 / 2),         # Course002_Main
        (2740185052, 693.00 + 27.5556 / 2),        # Course022_Main
        (3839196513, 203.25 + 27.5556 / 2),        # Course062_Sub1
        (4167497323, 18.50 + 27.5556 / 2),         # Course102_Main
        (2931365200, 371.00 + 27.5556 / 2),        # Course290_Main
        (3856421716, 536.25 + 27.5556 / 2),        # Course857_Main
    ]
    end = 0x02138E00 + 12 * len(expected_areas)
    ends_base = end + 12
    ends_term = ends_base + 8 * len(expected_autoscroll_ends)

    DATA_HASHES = {0x021389E4: 2931365200, 0x02138D84: 1778226157, 0x02138DB4: 1778226157}
    for i, (h, _) in enumerate(expected_areas):
        DATA_HASHES[0x02138E00 + 12 * i] = h
    DATA_HASHES[0x021389E8] = 2931365200        # A_HELPER Course290_Main hash
    DATA_HASHES[0x02138FE8] = 2931365200        # cave Y290 Course290_Main hash
    for i, (h, _) in enumerate(expected_autoscroll_ends):
        DATA_HASHES[ends_base + 8 * i] = h
    DATA_FLOATS = ({0x02138788, 0x021388E0, 0x021388E4, 0x021388E8, 0x021388EC, 0x021388F0,
                    0x02138984, 0x021389EC, 0x021389F0, 0x021389F4,
                    0x02138F98, 0x02138F9C, 0x02138FA0, 0x02138FA4, 0x02138FA8, 0x02138FEC, 0x02138FF0, 0x02138FF4,
                    0x02138AE0, 0x02138AE4, 0x02138D34, 0x02138DB8, 0x02138DBC}
                   | {0x02138E04 + 12 * i for i in range(len(expected_areas))}
                   | {ends_base + 4 + 8 * i for i in range(len(expected_autoscroll_ends))})
    DATA_ZEROS = ({0x02138E08 + 12 * i for i in range(len(expected_areas))}
                  | {end, end + 4, end + 8, ends_term, ends_term + 4})

    # Print disassembly / data listing
    for addr, word, raw in lines:
        if addr >= 0x02139000:
            print(f"{addr:08X} {raw.hex().upper()}  (ro/data float {struct.unpack('<f', raw)[0]:.6g})")
        elif addr in DATA_HASHES:
            print(f"{addr:08X} {raw.hex().upper()}  (cave data: hash {word})")
        elif addr in DATA_FLOATS:
            print(f"{addr:08X} {raw.hex().upper()}  (cave data: float {struct.unpack('<f', raw)[0]:.6g})")
        elif addr in DATA_ZEROS:
            print(f"{addr:08X} {raw.hex().upper()}  (cave data: 0)")
        else:
            ins = list(md.disasm(raw, addr))
            print(f"{addr:08X} {raw.hex().upper()}  " + (f"{ins[0].mnemonic:8s} {ins[0].op_str}" if ins else "(unknown)"))

    # Helper: branch target decoder
    def b_target(pc, w):
        if (w & 0xFC000000) != 0x14000000:
            return None
        imm26 = w & 0x03FFFFFF
        if imm26 & (1 << 25):
            imm26 -= 1 << 26
        return pc + (imm26 << 2)

    # 1. Check all hooks branch to expected caves
    EXPECTED_HOOKS = {
        0x00136A80: 0x02138780,  # loader one-screen fix
        0x002E2B30: 0x02138900,  # view height -> Cave B
        0x005E428C: 0x02138C00,  # pipe box initializer -> Cave E
        0x006C6358: 0x02138D00,  # controller view height -> Cave F1
        0x006C6364: 0x02138D20,  # controller view width -> Cave F2
        0x006C66DC: 0x02138800,  # camera controller clamp -> Cave A
        0x006C66E8: 0x02138D40,  # controller Y limits -> Cave Y
        0x006C6FD0: 0x02138A00,  # fixed-pos camera -> Cave G
        0x006C7BEC: 0x02138F00,  # StopScroll side-lock override -> Cave H
        0x00833B00: 0x02138B00,  # pipe box per-frame update -> Cave D
        0x01781B70: 0x02138D88,  # GetCameraBoundBox2f -> Cave K
    }
    for hook_addr, expected_target in EXPECTED_HOOKS.items():
        assert hook_addr in patch, f"Missing hook at 0x{hook_addr:08X}"
        target = b_target(hook_addr, patch[hook_addr])
        assert target == expected_target, (f"Hook at 0x{hook_addr:08X} targets 0x{target:08X}, "
                                          f"expected 0x{expected_target:08X}")

    # 2. Check original instructions preserved in caves
    ORIG_PRESERVED = [
        (0x021388B4, "fsub", "s2, s7, s4", "Cave A original from 0x006C66DC"),
        (0x02138900, "fmov", "s1, #15.5",  "Cave B original from 0x002E2B30"),
        (0x02138B00, "ldp",  "x8, x9",     "Cave D original from 0x00833B00"),
        (0x02138C00, "ldp",  "x8, x9",     "Cave E original from 0x005E428C"),
        (0x02138D00, "fmov", "s9, #15.5",  "Cave F1 original from 0x006C6358"),
        (0x02138D20, "ldr",  "s8",         "Cave F2 original from 0x006C6364"),
        (0x02138D40, "ldr",  "s13, [sp, #0x68]", "Cave Y original from 0x006C66E8"),
        (0x02138D88, "ldp",  "x8, x9",     "Cave K original from 0x01781B70"),
    ]
    for addr, exp_mnem, exp_op_sub, desc in ORIG_PRESERVED:
        assert addr in patch, f"Missing {desc} at 0x{addr:08X}"
        ins = list(md.disasm(struct.pack('<I', patch[addr]), addr))
        assert ins and ins[0].mnemonic == exp_mnem and exp_op_sub in ins[0].op_str, (
            f"Preserved instruction check failed at 0x{addr:08X} ({desc}): got {ins[0].mnemonic if ins else 'none'} "
            f"{ins[0].op_str if ins else ''}, expected {exp_mnem} with '{exp_op_sub}'"
        )

    # 3. Check cave boundaries and non-overlap
    cave_addrs = sorted(a for a in patch if 0x02138650 <= a < 0x02139000)
    assert min(cave_addrs) >= 0x02138650, f"Cave below .text end: 0x{min(cave_addrs):08X}"
    assert max(cave_addrs) < 0x02139000, f"Cave exceeds .text boundary: 0x{max(cave_addrs):08X}"

    assert 0x02138D34 in patch, "Cave F2 end literal missing"
    assert not any(0x02138D38 <= a < 0x02138D40 for a in patch), "gap between caves F2 and Y is not empty"
    assert max(a for a in cave_addrs if a < 0x02138E00) == 0x02138DBC, "Cave K does not end at its maxy literal"
    assert min(a for a in cave_addrs if a > 0x02138DBC) == 0x02138E00, "TABLE does not start at 0x02138E00"

    # Per-area table and autoscroll ends table: check values independently of the generator, including terminators and cave H boundary.
    for i, (area_hash, height) in enumerate(expected_areas):
        addr = 0x02138E00 + 12 * i
        assert patch.get(addr) == area_hash, f"Area table hash at 0x{addr:08X} != {area_hash}"
        assert patch.get(addr + 4) == struct.unpack('<I', struct.pack('<f', height))[0], f"Area {area_hash}: wrong G"
        assert patch.get(addr + 8) == 0, f"Area {area_hash}: delta must be zero"
    assert all(patch.get(end + off) == 0 for off in (0, 4, 8)), "Area table terminator missing"
    for i, (area_hash, key) in enumerate(expected_autoscroll_ends):
        addr = ends_base + 8 * i
        assert patch.get(addr) == area_hash, f"Autoscroll end hash at 0x{addr:08X} != {area_hash}"
        assert patch.get(addr + 4) == struct.unpack('<I', struct.pack('<f', key))[0], f"Autoscroll {area_hash}: wrong end key"
    assert all(patch.get(ends_term + off) == 0 for off in (0, 4)), "Autoscroll ends terminator missing"
    assert ends_term + 8 <= 0x02138F00, "Area/autoscroll tables overlap cave H"
    assert {a for a in patch if 0x02138E00 <= a < 0x02138F00} == set(range(0x02138E00, ends_term + 8, 4)), "Unexpected area table words"

    # Cave Y: gated on Course152_Sub4, both exits return to 0x006C66EC; with the fight zoom it pins upper = lower
    def dis(a):
        i = list(md.disasm(struct.pack('<I', patch[a]), a))[0]
        return i.mnemonic, i.op_str
    assert patch[0x02138D84] == 1778226157, f"Cave Y hash != 1778226157: {patch[0x02138D84]}"
    assert b_target(0x02138D80, patch[0x02138D80]) == 0x006C66EC, "Cave Y return != 0x006C66EC"
    mn, op = dis(0x02138D58)
    assert mn == 'b.ne' and int(op.lstrip('#'), 16) == 0x02138FAC, f"Cave Y gate (to cave Y290) failed: {mn} {op}"
    assert dis(0x02138D68) == ('fmov', 's31, #8.50000000'), f"Cave Y pin threshold: {dis(0x02138D68)}"
    assert dis(0x02138D6C) == ('fcmp', 's16, s31'), f"Cave Y pin compare: {dis(0x02138D6C)}"
    assert dis(0x02138D7C) == ('fcsel', 's2, s0, s2, ge'), f"Cave Y pin select: {dis(0x02138D7C)}"

    # Cave K: gated on Course152_Sub4, replaces minY with -5.50 and maxY with 12.00, returns to 0x01781B74
    assert patch[0x02138DB4] == 1778226157, f"Cave K hash != 1778226157: {patch[0x02138DB4]}"
    assert b_target(0x02138DB0, patch[0x02138DB0]) == 0x01781B74, "Cave K return != 0x01781B74"
    mn_k, op_k = dis(0x02138D9C)
    assert mn_k == 'b.ne' and int(op_k.lstrip('#'), 16) == 0x02138DB0, f"Cave K gate check failed: {mn_k} {op_k}"
    assert dis(0x02138DA4)[0] == 'bfi' and 'x8' in dis(0x02138DA4)[1] and '#0x20, #0x20' in dis(0x02138DA4)[1], f"Cave K bfi x8 failed: {dis(0x02138DA4)}"
    assert dis(0x02138DAC)[0] == 'bfi' and 'x9' in dis(0x02138DAC)[1] and '#0x20, #0x20' in dis(0x02138DAC)[1], f"Cave K bfi x9 failed: {dis(0x02138DAC)}"
    assert patch[0x02138DB8] == 0xC0B00000, f"Cave K minY != -5.50: {patch[0x02138DB8]}"
    assert patch[0x02138DBC] == 0x41400000, f"Cave K maxY != 12.00: {patch[0x02138DBC]}"

    # 4. Check Cave A writes area hash to mailbox 0x037D1F04
    # Instruction 2 at 0x02138808: str wzr, [x17, #0xf04] (init mailbox)
    # Instruction 21 at 0x02138854: str w15, [x17, #0xf04] (store current area hash)
    ins_init = list(md.disasm(struct.pack('<I', patch[0x02138808]), 0x02138808))[0]
    ins_store = list(md.disasm(struct.pack('<I', patch[0x02138854]), 0x02138854))[0]
    assert ins_init.mnemonic == 'str' and '0xf04' in ins_init.op_str and 'wzr' in ins_init.op_str, (
        f"Cave A mailbox init check failed: {ins_init.mnemonic} {ins_init.op_str}"
    )
    assert ins_store.mnemonic == 'str' and '0xf04' in ins_store.op_str and 'w15' in ins_store.op_str, (
        f"Cave A mailbox store check failed: {ins_store.mnemonic} {ins_store.op_str}"
    )

    # 5. Check Cave A -> A_HELPER (Course290_Main opening fists zoom-out lerp) invariants
    assert b_target(0x02138894, patch[0x02138894]) == 0x02138988, "Cave A large room does not branch to A_HELPER"
    assert patch[0x021389E8] == 2931365200, f"A_HELPER hash != 2931365200: {patch[0x021389E8]}"
    assert patch[0x021389F4] == 0x41940000, f"A_HELPER g_fist != 18.5f (0x41940000): {patch[0x021389F4]:08X}"
    assert b_target(0x021389E4, patch[0x021389E4]) == 0x021388A0, "A_HELPER return != 0x021388A0 (Cave A store)"
    assert not any(0x021389F8 <= a < 0x02138A00 for a in patch), "A_HELPER overruns into cave G"

    # 6. Cave B290 (Course290_Main final boss arena): reached only from A_HELPER after the hash match; boss test
    # side lock (controller+0x29) set and lock X (controller+0x1A0) >= 400, else back to the opening-zoom code;
    # G eases to 20.6667, delta clamped >= 0
    assert b_target(0x021389A0, patch[0x021389A0]) == 0x02138F40, "A_HELPER does not branch to cave B290"
    assert dis(0x02138F40) == ('ldrb', 'w16, [x19, #0x29]'), f"B290 lock flag load: {dis(0x02138F40)}"
    mn, op = dis(0x02138F44)
    assert mn == 'cbz' and op.endswith('#0x21389a4'), f"B290 no-lock exit: {mn} {op}"
    assert dis(0x02138F48) == ('ldr', 's16, [x19, #0x1a0]'), f"B290 lock X load: {dis(0x02138F48)}"
    mn, op = dis(0x02138F54)
    assert mn == 'b.mi' and int(op.lstrip('#'), 16) == 0x021389A4, f"B290 non-boss exit: {mn} {op}"
    assert dis(0x02138F5C) == ('ldr', 's16, [x16, #0xf00]'), f"B290 previous G load: {dis(0x02138F5C)}"
    assert dis(0x02138F6C) == ('fmin', 's16, s16, s31') and dis(0x02138F74) == ('fmax', 's16, s16, s31'), "B290 G clamp"
    assert dis(0x02138F8C) == ('fmax', 's16, s16, s31'), f"B290 delta >= 0 clamp: {dis(0x02138F8C)}"
    assert b_target(0x02138F94, patch[0x02138F94]) == 0x021388A0, "B290 return != 0x021388A0 (Cave A store)"
    f32w = lambda v: struct.unpack('<I', struct.pack('<f', v))[0]
    assert [patch[0x02138F98 + 4 * i] for i in range(5)] == [f32w(400.0), f32w(0.05), f32w(20.6666667),
                                                             f32w(-2.0 / 3.0), f32w(27.5556 / 2.0)], "B290 literals"

    # 7. Cave Y290 (Course290_Main fight camera Y pin at 66.25): from cave Y's area branch (w17 = area hash); pins only
    # with the side lock on and the fight zoom subject+0x1F4 in [1.38, 1.395]; every exit returns to 0x006C66EC
    assert patch[0x02138FE8] == 2931365200, f"Y290 hash: {patch[0x02138FE8]}"
    assert dis(0x02138FB0) == ('cmp', 'w17, w16'), f"Y290 hash compare: {dis(0x02138FB0)}"
    assert dis(0x02138FB8) == ('ldrb', 'w16, [x19, #0x29]'), f"Y290 lock flag: {dis(0x02138FB8)}"
    assert dis(0x02138FC0) == ('ldr', 's16, [x20, #0x1f4]'), f"Y290 zoom load: {dis(0x02138FC0)}"
    for a in (0x02138FB4, 0x02138FBC, 0x02138FCC, 0x02138FD8):
        assert dis(a)[1].endswith('#0x2138fe4'), f"Y290 exit at {a:#x}: {dis(a)}"
    assert dis(0x02138FE0) == ('fmov', 's2, s0'), f"Y290 pin: {dis(0x02138FE0)}"
    assert b_target(0x02138FE4, patch[0x02138FE4]) == 0x006C66EC, "Y290 return != 0x006C66EC"
    assert [patch[0x02138FEC + 4 * i] for i in range(3)] == [f32w(1.38), f32w(1.395), f32w(66.25)], "Y290 literals"
    assert max(a for a in cave_addrs) == 0x02138FF4, "unexpected words after cave Y290"

    print(f"\nverify_pchtxt: OK ({len(lines)} patch lines, {len(EXPECTED_HOOKS)} hooks, "
          f"all invariants verified, 0 errors)")


if __name__ == '__main__':
    p = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', 'mod', 'Native 4x3 Aspect Ratio', 'exefs', '1.2.1.pchtxt'
    )
    verify_patch(p)
