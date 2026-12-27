"""Disassemble every enabled line of the Pokemon Sword or Shield 1.3.2 pchtxt and verify invariants.

Verifies:
- Header carries that game's exact v1.3.2 Build ID and `@flag offset_shift 0x100`
- No duplicate addresses in `@enabled .. @stop`
- All enabled instructions disassemble cleanly with Capstone
- Default Camera constructor `movk` patches encode exact 4/3 (0x3FAAAAAB)
- Each of the 6 perspective hooks branches into a cave that, followed through its `b` links,
  checks 1.75 <= aspect <= 1.875 using s30 only, loads 4/3 from a literal inside the patch,
  runs the preserved original `fdiv`, and branches back to hook + 4
- Every patch byte lies inside .text (native runners drop the padding after it),
  and no address is patched that no hook or cave reaches
- No patched instruction is one native runners rewrite (svc, x18, TPIDR, exclusives, sub sp, reg)
- Against that game's main.bin (`--main-bin`, `PKMNSW_MAIN_BIN` or `PKMNSH_MAIN_BIN`; required unless
  `--text-only`, which cannot tell whether a cave overwrites game code): original bytes at the constructor and hooks,
  and every cave word in a usable alignment gap (tools/gaps.py rules)

usage:
  python tools/verify_pchtxt.py [--game sword|shield] [pchtxt] [--main-bin <path/to/main.bin>]
"""
import argparse
import os
import re
import struct
import sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gaps

ASPECT_4_3 = 0x3FAAAAAB

EXPECTED_CTOR = {
    0x00607DE8: (0xF2D1C729, "movk", "x9, #0xaaab, lsl #32"),
    0x00607DEC: (0xF2E7FC69, "movk", "x9, #0x3faa, lsl #48"),
}

# Kept apart from gen_aspect.py's table on purpose: a wrong address there must fail here.
GAMES = {
    "sword": {
        "build_id": "A3B75BCD3311385AEED67FBEEB79CBB7BF02F471",
        "text_end": 0x01900F30,
        "env": "PKMNSW_MAIN_BIN",
        "mod_root": "mod",
        "hooks": [
            # (hook_addr, orig_fdiv_word, orig_fdiv_op, aspect_reg)
            (0x006075A0, 0x1E201847, "s7, s2, s0", 0),
            (0x00607910, 0x1E201860, "s0, s3, s0", 0),
            (0x00608158, 0x1E2518E5, "s5, s7, s5", 5),
            (0x006483AC, 0x1E211841, "s1, s2, s1", 1),
            (0x00CDBC24, 0x1E211841, "s1, s2, s1", 1),
            (0x012B7860, 0x1E2518E5, "s5, s7, s5", 5),
        ],
    },
    "shield": {
        "build_id": "A16802625E7826BF83B6F9708E475B912A9AB7DF",
        "text_end": 0x01900FC0,
        "env": "PKMNSH_MAIN_BIN",
        "mod_root": "mod-shield",
        "hooks": [
            (0x006075A0, 0x1E201847, "s7, s2, s0", 0),
            (0x00607910, 0x1E201860, "s0, s3, s0", 0),
            (0x00608158, 0x1E2518E5, "s5, s7, s5", 5),
            (0x006483AC, 0x1E211841, "s1, s2, s1", 1),
            (0x00CDBC54, 0x1E211841, "s1, s2, s1", 1),
            (0x012B7890, 0x1E2518E5, "s5, s7, s5", 5),
        ],
    },
}


def default_pchtxt(game):
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", GAMES[game]["mod_root"], "Native 4x3 Aspect Ratio", "exefs", "1.3.2.pchtxt",
    )


def b_target(pc, w):
    if (w & 0xFC000000) != 0x14000000:
        return None
    imm26 = w & 0x03FFFFFF
    if imm26 & (1 << 25):
        imm26 -= 1 << 26
    return pc + (imm26 << 2)


def verify_patch(path, game, main_bin=None):
    build_id, text_end, hooks = (GAMES[game][k] for k in ("build_id", "text_end", "hooks"))
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    txt = open(path, encoding="utf-8").read()

    if txt.splitlines()[0].strip() != f"@nsobid-{build_id}":
        sys.exit(f"ERROR: first line is not @nsobid-{build_id}")
    if "@flag offset_shift 0x100" not in txt:
        sys.exit("ERROR: missing @flag offset_shift 0x100")
    if "@enabled" not in txt or "@stop" not in txt:
        sys.exit("ERROR: pchtxt missing @enabled or @stop block")

    enabled = txt.split("@enabled", 1)[1].split("@stop", 1)[0]
    lines = []
    patch = {}
    duplicates = []
    for line in enabled.splitlines():
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        m = re.match(r"^([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})$", s)
        if not m:
            sys.exit(f"ERROR: unparseable line inside @enabled block: {line!r}")
        addr = int(m.group(1), 16)
        raw = bytes.fromhex(m.group(2))
        word = struct.unpack("<I", raw)[0]
        if addr in patch:
            duplicates.append(addr)
        patch[addr] = word
        lines.append((addr, word, raw))

    assert not duplicates, f"Duplicate addresses: {[hex(a) for a in duplicates]}"

    # Print full disassembly / literal listing
    lit_addrs = {a for a, w, _ in lines if w == ASPECT_4_3}
    for addr, word, raw in lines:
        if addr in lit_addrs:
            val = struct.unpack("<f", raw)[0]
            print(f"{addr:08X} {raw.hex().upper()}  (cave literal: float {val:.7g})")
        else:
            ins = list(md.disasm(raw, addr))
            assert ins, f"Undecodable instruction at {addr:08X}: {raw.hex().upper()}"
            print(f"{addr:08X} {raw.hex().upper()}  {ins[0].mnemonic:8s} {ins[0].op_str}")

    def dis(a):
        assert a in patch, f"Missing patch word at 0x{a:08X}"
        ins = list(md.disasm(struct.pack("<I", patch[a]), a))
        assert ins, f"Failed to disassemble 0x{a:08X}"
        return ins[0].mnemonic, ins[0].op_str

    # 1. Verify Camera constructor movk patches
    for addr, (_, exp_mn, exp_op) in EXPECTED_CTOR.items():
        mn, op = dis(addr)
        assert (mn, op) == (exp_mn, exp_op), f"Ctor patch 0x{addr:08X}: got {mn} {op}, expected {exp_mn} {exp_op}"

    def ldr_lit_target(pc, w):
        if (w & 0xFF000000) != 0x1C000000:      # ldr s<t>, label
            return None
        imm = (w >> 5) & 0x7FFFF
        if imm & (1 << 18):
            imm -= 1 << 19
        return pc + imm * 4

    # 2. Follow every hook through its cave; collect the instructions it executes (minus `b` links)
    expected_addrs = set(EXPECTED_CTOR.keys())
    for hook, orig_word, orig_op, asp in hooks:
        expected_addrs.add(hook)
        assert hook in patch, f"Missing hook at 0x{hook:08X}"
        pc = b_target(hook, patch[hook])
        assert pc is not None, f"Hook 0x{hook:08X} is not a b"
        seq, links = [], 0
        while True:
            assert pc in patch, f"Cave for 0x{hook:08X} runs into unpatched 0x{pc:08X}"
            expected_addrs.add(pc)
            tgt = b_target(pc, patch[pc])
            if tgt is not None:
                if tgt == hook + 4:
                    break
                links += 1
                assert links <= 8, f"Cave for 0x{hook:08X}: too many b links"
                pc = tgt
                continue
            seq.append(pc)
            pc += 4
        got = [dis(a) for a in seq]
        assert len(seq) == 7, f"Cave for 0x{hook:08X}: {len(seq)} instructions, expected 7: {got}"
        assert got[0] == ("fmov", "s30, #1.75000000"), (hex(hook), got[0])
        assert got[1] == ("fcmp", f"s{asp}, s30"), (hex(hook), got[1])
        assert got[2] == ("fmov", "s30, #1.87500000"), (hex(hook), got[2])
        assert got[3] == ("fccmp", f"s{asp}, s30, #0, ge"), (hex(hook), got[3])
        lit = ldr_lit_target(seq[4], patch[seq[4]])
        assert lit is not None and (patch[seq[4]] & 0x1F) == 30, (hex(hook), got[4])
        assert patch.get(lit) == ASPECT_4_3, f"Cave for 0x{hook:08X}: literal 0x{lit:08X} is not 4/3 in the patch"
        expected_addrs.add(lit)
        assert got[5] == ("fcsel", f"s{asp}, s30, s{asp}, le"), (hex(hook), got[5])
        assert patch[seq[6]] == orig_word and got[6] == ("fdiv", orig_op), (hex(hook), got[6])

    # 3. Segment bounds, no stray addresses, no native-runner-rewritten instructions
    outside = [hex(a) for a in patch if not 0 <= a < text_end]
    assert not outside, f"Patch bytes outside .text [0, 0x{text_end:08X}): {outside}"
    assert set(patch.keys()) == expected_addrs, (
        f"Unexpected or missing addresses: extra={[hex(a) for a in set(patch) - expected_addrs]}, "
        f"missing={[hex(a) for a in expected_addrs - set(patch)]}"
    )
    for a, w in patch.items():
        if a in lit_addrs:
            continue
        reason = gaps.forbidden_reason(md, a, w)
        assert reason is None, f"0x{a:08X}: native runners rewrite this instruction ({reason})"

    # 4. Optional original-binary check against main.bin
    if main_bin:
        img = open(main_bin, "rb").read()
        for addr, (orig_w, _, _) in EXPECTED_CTOR.items():
            actual = struct.unpack_from("<I", img, addr)[0]
            assert actual == orig_w, f"main.bin mismatch at 0x{addr:08X}: {actual:#010x} != {orig_w:#010x}"
        for hook, orig_w, _, _ in hooks:
            actual = struct.unpack_from("<I", img, hook)[0]
            assert actual == orig_w, f"main.bin mismatch at 0x{hook:08X}: {actual:#010x} != {orig_w:#010x}"
            reason = gaps.forbidden_reason(md, hook, actual)
            assert reason is None, f"hooked original at 0x{hook:08X} is rewritten by native runners ({reason})"
        targets = gaps.branch_targets(img, text_end)
        hooks_ctor = set(EXPECTED_CTOR) | {h for h, *_ in hooks}
        for a in patch:
            if a not in hooks_ctor:
                probs = gaps.gap_problems(img, a, targets, text_end)
                assert not probs, f"cave word 0x{a:08X} is not in a usable gap: {probs}"

    print(
        f"\nverify_pchtxt: {game} OK ({len(lines)} patch lines, {len(EXPECTED_CTOR)} ctor patches, "
        f"{len(hooks)} perspective hooks, main_bin={'verified' if main_bin else 'skipped'}, 0 errors)"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pchtxt", nargs="?")
    ap.add_argument("--game", choices=sorted(GAMES), default="sword")
    ap.add_argument("--main-bin")
    ap.add_argument("--text-only", action="store_true", help="skip every check that needs main.bin")
    args = ap.parse_args()
    main_bin = None if args.text_only else args.main_bin or os.environ.get(GAMES[args.game]["env"])
    if not main_bin and not args.text_only:
        sys.exit(f"ERROR: set {GAMES[args.game]['env']} or pass --main-bin (or --text-only for a partial check)")
    verify_patch(args.pchtxt or default_pchtxt(args.game), args.game, main_bin)


if __name__ == "__main__":
    main()
