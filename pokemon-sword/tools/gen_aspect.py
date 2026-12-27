"""Generate the 4:3 3D aspect-ratio exefs patch for Pokemon Sword or Shield v1.3.2.

usage:
  python tools/gen_aspect.py [--game sword|shield] [out.pchtxt] [--main-bin <path/to/main.bin>]

Defaults to Sword, writing `mod/Native 4x3 Aspect Ratio/exefs/1.3.2.pchtxt` (Shield: `mod-shield/...`).
If `--main-bin` or that game's environment variable (`PKMNSW_MAIN_BIN` / `PKMNSH_MAIN_BIN`) is set, verifies
every original instruction word and that every cave word sits in a usable alignment
gap inside .text (tools/gaps.py rules).

Needs the `capstone` package (do not run Python with `-I`).
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

ASPECT_4_3 = 0x3FAAAAAB  # 4/3 = 1.3333334f

# Sword and Shield 1.3.2 are two builds of the same code: the camera functions are identical apart from
# relocated calls, and Shield's sit 0x30 later from 0x00C98918 on (docs/DEVELOPMENT.md section 14).
# Every address below was checked in its own main.bin; none is computed from the other game's.
#
# ctor: default gfl::gfx::Camera constructor (0x00607D50), sets [camera+0xD4] = 16/9 (0x3FE38E39).
#   (addr, orig_word, new_word, desc)
#
# persp: all 6 inlined gfl::math::Matrix44::Perspective (cot(fovy/2) / aspect) sites in main.bin.
#   At each site: s30 is unused across the entire function, NZCV flags are dead until ret/b,
#   and the aspect register is overwritten immediately at/after the fdiv.
#   Each cave replaces aspect with 4/3 only when 1.75 <= aspect <= 1.875 (16:9), leaving
#   non-16:9 cameras (e.g. 1:1 shadow/reflection maps) untouched.
#   (hook_addr, orig_fdiv_word, aspect_reg, desc)
#
# gaps: cave space, four 12-byte alignment gaps inside .text per site (the largest usable gaps in 1.3.2 are
#   12 bytes; tools/gaps.py), chained with `b`. Until 2026-12-22 Sword's caves sat in the zero padding after
#   .text (0x01900F30..0x01900FF4), which native runners (Peanuts Native) drop. These are the first four
#   unused 12-byte gaps after each hook (picked once from main.bin; checked by gaps.gap_problems).
#     gap 1: fmov s30, #1.75 ; fcmp sA, s30 ; b gap 2
#     gap 2: fmov s30, #1.875 ; fccmp sA, s30, #0, ge ; b gap 3
#     gap 3: ldr s30, =4/3 (gap 4 + 8) ; fcsel sA, s30, sA, le ; b gap 4
#     gap 4: original fdiv ; b hook + 4 ; .word 4/3
CTOR_PATCHES = [
    (0x00607DE8, 0xF2D1C729, 0xF2D55569, "Camera ctor: movk x9, #0xaaab, lsl #32 (was #0x8e39)"),
    (0x00607DEC, 0xF2E7FC69, 0xF2E7F549, "Camera ctor: movk x9, #0x3faa, lsl #48 (was #0x3fe3)"),
]
GAMES = {
    "sword": {
        "name": "Pokemon Sword",
        "build_id": "A3B75BCD3311385AEED67FBEEB79CBB7BF02F471",
        "text_end": 0x01900F30,
        "env": "PKMNSW_MAIN_BIN",
        "mod_root": "mod",
        "ctor": CTOR_PATCHES,
        "persp": [
            (0x006075A0, 0x1E201847, 0, "View::Init (0x00607130): fdiv s7, s2, s0"),
            (0x00607910, 0x1E201860, 0, "View::SyncCamera (0x00607670): fdiv s0, s3, s0"),
            (0x00608158, 0x1E2518E5, 5, "Camera::ProjectPoint (0x00607E40): fdiv s5, s7, s5"),
            (0x006483AC, 0x1E211841, 1, "Frustum proj (0x00648020): fdiv s1, s2, s1"),
            (0x00CDBC24, 0x1E211841, 1, "FieldCamera proj (0x00CDBA80): fdiv s1, s2, s1"),
            (0x012B7860, 0x1E2518E5, 5, "ProjectPoint #2 (0x012B7460): fdiv s5, s7, s5"),
        ],
        "gaps": [
            (0x00607B84, 0x00607BF4, 0x00607C64, 0x00607CD4),
            (0x00607D44, 0x00607E34, 0x006082A4, 0x006083B4),
            (0x00608424, 0x00608524, 0x006085D4, 0x006085E4),
            (0x006483E4, 0x00649664, 0x0064A794, 0x0064C1E4),
            (0x00CDBF54, 0x00CDC874, 0x00CDC9D4, 0x00CDC9E4),
            (0x012B7904, 0x012B7B94, 0x012B8814, 0x012B8884),
        ],
    },
    "shield": {
        "name": "Pokemon Shield",
        "build_id": "A16802625E7826BF83B6F9708E475B912A9AB7DF",
        "text_end": 0x01900FC0,
        "env": "PKMNSH_MAIN_BIN",
        "mod_root": "mod-shield",
        "ctor": CTOR_PATCHES,
        "persp": [
            (0x006075A0, 0x1E201847, 0, "View::Init (0x00607130): fdiv s7, s2, s0"),
            (0x00607910, 0x1E201860, 0, "View::SyncCamera (0x00607670): fdiv s0, s3, s0"),
            (0x00608158, 0x1E2518E5, 5, "Camera::ProjectPoint (0x00607E40): fdiv s5, s7, s5"),
            (0x006483AC, 0x1E211841, 1, "Frustum proj (0x00648020): fdiv s1, s2, s1"),
            (0x00CDBC54, 0x1E211841, 1, "FieldCamera proj (0x00CDBAB0): fdiv s1, s2, s1"),
            (0x012B7890, 0x1E2518E5, 5, "ProjectPoint #2 (0x012B7490): fdiv s5, s7, s5"),
        ],
        "gaps": [
            (0x00607B84, 0x00607BF4, 0x00607C64, 0x00607CD4),
            (0x00607D44, 0x00607E34, 0x006082A4, 0x006083B4),
            (0x00608424, 0x00608524, 0x006085D4, 0x006085E4),
            (0x006483E4, 0x00649664, 0x0064A794, 0x0064C1E4),
            (0x00CDBF84, 0x00CDC8A4, 0x00CDCA04, 0x00CDCA14),
            (0x012B7934, 0x012B7BC4, 0x012B8844, 0x012B88B4),
        ],
    },
}


def enc_b(pc, target):
    diff = target - pc
    assert diff % 4 == 0 and -(1 << 27) <= diff < (1 << 27), (hex(pc), hex(target))
    return 0x14000000 | ((diff >> 2) & 0x03FFFFFF)


def enc_ldr_s_lit(rt, pc, target):
    diff = target - pc
    assert diff % 4 == 0 and -(1 << 20) <= diff < (1 << 20), (hex(pc), hex(target))
    return 0x1C000000 | (((diff >> 2) & 0x7FFFF) << 5) | rt


def enc_fmov_s_imm(rd, imm8):
    return 0x1E201000 | ((imm8 & 0xFF) << 13) | rd


def enc_fcmp_s(rn, rm):
    return 0x1E202000 | (rm << 16) | (rn << 5)


def enc_fccmp_s(rn, rm, nzcv, cond):
    return 0x1E200400 | (rm << 16) | (cond << 12) | (rn << 5) | (nzcv & 0xF)


def enc_fcsel_s(rd, rn, rm, cond):
    return 0x1E200C00 | (rm << 16) | (cond << 12) | (rn << 5) | rd


def build_patch(game, main_bin=None):
    cfg = GAMES[game]
    text_end = cfg["text_end"]
    img = open(main_bin, "rb").read() if main_bin else None
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    if img is not None:
        import gaps
        targets = gaps.branch_targets(img, text_end)

    entries = []  # (addr, word, comment)

    # 1. Camera constructor in-place patches
    for addr, orig, new_w, desc in cfg["ctor"]:
        if img is not None:
            actual = struct.unpack_from("<I", img, addr)[0]
            assert actual == orig, f"Mismatch at {addr:#010x}: got {actual:#010x}, expected {orig:#010x}"
        entries.append((addr, new_w, desc))

    # 2. Perspective fdiv hooks -> gap-chained caves inside .text
    cave_entries = []
    all_gaps = [g for site in cfg["gaps"] for g in site]
    assert len(set(all_gaps)) == len(all_gaps), "a gap is used twice"
    for (hook, orig_fdiv, a, desc), (g1, g2, g3, g4) in zip(cfg["persp"], cfg["gaps"]):
        if img is not None:
            actual = struct.unpack_from("<I", img, hook)[0]
            assert actual == orig_fdiv, f"Mismatch at {hook:#010x}: got {actual:#010x}, expected {orig_fdiv:#010x}"
        entries.append((hook, enc_b(hook, g1), f"Hook: {desc} -> cave {g1:#010x}"))
        lit = g4 + 8
        # Guarded 16:9 -> 4:3 check (uses only s30 + NZCV, both dead at every site):
        #   if 1.75 <= s_asp <= 1.875: s_asp = 4/3 ; fdiv (original) ; b hook + 4
        # FP imm8: 1.75 = 0x7C, 1.875 = 0x7E; cond: ge = 0xA, le = 0xD
        words = [
            (g1 + 0, enc_fmov_s_imm(30, 0x7C), "fmov s30, #1.75"),
            (g1 + 4, enc_fcmp_s(a, 30), f"fcmp s{a}, s30"),
            (g1 + 8, enc_b(g1 + 8, g2), f"b {g2:#010x}"),
            (g2 + 0, enc_fmov_s_imm(30, 0x7E), "fmov s30, #1.875"),
            (g2 + 4, enc_fccmp_s(a, 30, 0x0, 0xA), f"fccmp s{a}, s30, #0x0, ge"),
            (g2 + 8, enc_b(g2 + 8, g3), f"b {g3:#010x}"),
            (g3 + 0, enc_ldr_s_lit(30, g3, lit), f"ldr s30, {lit:#010x}"),
            (g3 + 4, enc_fcsel_s(a, 30, a, 0xD), f"fcsel s{a}, s30, s{a}, le"),
            (g3 + 8, enc_b(g3 + 8, g4), f"b {g4:#010x}"),
            (g4 + 0, orig_fdiv, f"original: {desc}"),
            (g4 + 4, enc_b(g4 + 4, hook + 4), f"b {hook + 4:#010x}"),
            (lit, ASPECT_4_3, "float literal 4/3 = 1.3333334f"),
        ]
        for addr, w, note in words:
            assert 0 <= addr < text_end, f"cave word {addr:#010x} outside .text"
            if addr != lit:
                assert list(md.disasm(struct.pack("<I", w), addr)), f"Failed to disassemble {addr:#010x} ({note})"
            if img is not None:
                probs = gaps.gap_problems(img, addr, targets, text_end)
                assert not probs, f"cave word {addr:#010x}: {probs}"
        cave_entries.extend(words)

    # Emit sorted by address
    all_entries = sorted(entries + cave_entries, key=lambda x: x[0])
    out_lines = [
        f"@nsobid-{cfg['build_id']}",
        "",
        "@flag print_values",
        "@flag offset_shift 0x100",
        "",
        f"// Native 4x3 Aspect Ratio: 3D aspect ratio 16:9 -> exactly 4:3 ({cfg['name']} v1.3.2 only).",
        "// Generated by tools/gen_aspect.py -- do not hand-edit patch words.",
        "//",
        "// 1. Default gfl::gfx::Camera constructor (0x00607D50): default aspect 16/9 -> 4/3.",
        "// 2. All 6 inlined gfl::math::Matrix44::Perspective (cot/aspect) sites hook into a",
        "//    cave that replaces aspect with 4/3 (0x3FAAAAAB) whenever 1.75 <= aspect <= 1.875",
        "//    (preserving non-16:9 cameras such as 1:1 shadow/reflection maps). Each cave runs",
        "//    through four 12-byte alignment gaps inside .text, chained with b, so every patch",
        "//    byte lies inside the module's segments (native runners rebuild from segments).",
        "// Do NOT enable together with another aspect-ratio mod.",
        "",
        "@enabled",
    ]
    for addr, word, _ in all_entries:
        raw = struct.pack("<I", word).hex().upper()
        out_lines.append(f"{addr:08X} {raw}")
    out_lines.append("@stop")
    out_lines.append("")
    return "\n".join(out_lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?")
    ap.add_argument("--game", choices=sorted(GAMES), default="sword")
    ap.add_argument("--main-bin")
    args = ap.parse_args()
    cfg = GAMES[args.game]
    args.main_bin = args.main_bin or os.environ.get(cfg["env"])
    args.out = args.out or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", cfg["mod_root"], "Native 4x3 Aspect Ratio", "exefs", "1.3.2.pchtxt",
    )

    text = build_patch(args.game, args.main_bin)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"gen_aspect: wrote {args.out} (main_bin={'verified' if args.main_bin else 'not checked'})")
    if not args.main_bin:
        print(f"gen_aspect: WARNING: gaps not checked against main.bin; set {cfg['env']}")


if __name__ == "__main__":
    main()
