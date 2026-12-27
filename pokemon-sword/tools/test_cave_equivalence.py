"""Unicorn ARM64 equivalence test for the 4:3 perspective caves (Pokemon Sword and Shield 1.3.2).

Applies a baseline pchtxt and the new pchtxt to two copies of the flat image, then runs every hook from
identical register states until it returns to hook + 4, and requires identical general registers,
all 32 SIMD/FP registers and NZCV. Also checks each result against a reference model: the aspect
register becomes 4/3 exactly when 1.75 <= aspect <= 1.875, and the fdiv destination equals the
numerator divided by that aspect; every other register must keep its value (the caves may change only the
aspect register, the fdiv destination, s30 and NZCV). Each image must be the right game (original word at every
hook) and the patch may only fill zero words besides the hooks and constructor. The caves do no memory writes, so any write fails the test.

Used on 2026-12-22 to prove the caves moved from the padding after .text into .text alignment gaps
behave like the confirmed ones (baseline: the patch before the move, kept outside the repo).
With --baseline-game, the baseline runs on that game's image and hooks are paired in order: this compares
Shield's patch with Sword's, which is confirmed in game.

usage: python tools/test_cave_equivalence.py --baseline <old.pchtxt> [--new <pchtxt>] [--main-bin <main.bin>]
       python tools/test_cave_equivalence.py --game shield --baseline <Sword's pchtxt> --baseline-game sword
Needs unicorn and capstone (development-only). Images: PKMNSW_MAIN_BIN / PKMNSH_MAIN_BIN, or --main-bin and
--baseline-main-bin.
"""
import argparse
import math
import os
import random
import re
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_ALL, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_NZCV, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
    UC_ARM64_REG_X0, UC_ARM64_REG_X29, UC_ARM64_REG_X30, UC_ARM64_REG_Q0,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify_pchtxt import EXPECTED_CTOR, GAMES, default_pchtxt

GPRS = [UC_ARM64_REG_X0 + i for i in range(29)] + [UC_ARM64_REG_X29, UC_ARM64_REG_X30, UC_ARM64_REG_SP]
QREGS = [UC_ARM64_REG_Q0 + i for i in range(32)]
FOUR_THIRDS = struct.unpack('<f', struct.pack('<I', 0x3FAAAAAB))[0]

ASPECTS = [1.0, FOUR_THIRDS, 1.5, 1.7499999, 1.75, 1.7500001, 16 / 9, 1.8, 1.8749999, 1.875, 1.8750001,
           2.0, 2.3703704, 0.0, -0.0, -16 / 9, 1e-30, 3.4e38, math.inf, -math.inf, math.nan]


def parse(path):
    txt = open(path, encoding='utf-8').read()
    body = txt.split('@enabled', 1)[1].split('@stop', 1)[0]
    out = {}
    for line in body.splitlines():
        m = re.match(r'^([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})$', line.strip())
        if m:
            out[int(m.group(1), 16)] = bytes.fromhex(m.group(2))
    return out


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def load(game, main_bin, pchtxt):
    """(image, patch) after checking the image is that game's and the caves overwrite no game code."""
    img, patch = open(main_bin, 'rb').read(), parse(pchtxt)
    word = lambda a: struct.unpack_from('<I', img, a)[0]
    originals = {h: w for h, w, *_ in GAMES[game]['hooks']} | {a: w for a, (w, *_) in EXPECTED_CTOR.items()}
    bad = [hex(a) for a, w in originals.items() if word(a) != w]
    if bad:
        raise SystemExit(f'{main_bin} is not {game} 1.3.2: unexpected words at {bad}')
    live = [hex(a) for a in patch if a not in originals and word(a) != 0]
    if live:
        raise SystemExit(f'{pchtxt}: caves overwrite non-zero words of {game}: {live}')
    return img, patch


def make_emu(img, patch):
    size = (len(img) + 0xFFF) & ~0xFFF
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(0, size, UC_PROT_ALL)
    buf = bytearray(img)
    for a, w in patch.items():
        buf[a:a + 4] = w
    uc.mem_write(0, bytes(buf))
    uc.mem_map(0x7F000000, 0x10000, UC_PROT_ALL)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 0x300000)   # enable FP/SIMD
    writes = []
    uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, addr, sz, val, d: writes.append(addr))
    return uc, writes


def run(uc, writes, hook, state):
    writes.clear()
    for r, v in zip(GPRS, state['x']):
        uc.reg_write(r, v)
    for r, v in zip(QREGS, state['q']):
        uc.reg_write(r, v)
    uc.reg_write(UC_ARM64_REG_NZCV, state['nzcv'])
    uc.emu_start(hook, hook + 4, count=64)
    pc = uc.reg_read(UC_ARM64_REG_PC)
    return {
        'pc': pc,
        'x': [uc.reg_read(r) for r in GPRS],
        'q': [uc.reg_read(r) for r in QREGS],
        'nzcv': uc.reg_read(UC_ARM64_REG_NZCV),
        'writes': list(writes),
    }


def s_of(q):
    return struct.unpack('<f', struct.pack('<I', q & 0xFFFFFFFF))[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', required=True, help='pchtxt before the change (the confirmed caves)')
    ap.add_argument('--new', help="default: the game's pchtxt in its mod folder")
    ap.add_argument('--game', choices=sorted(GAMES), default='sword')
    ap.add_argument('--baseline-game', choices=sorted(GAMES), help='default: same as --game')
    ap.add_argument('--main-bin')
    ap.add_argument('--baseline-main-bin')
    args = ap.parse_args()
    base_game = args.baseline_game or args.game
    new_bin = args.main_bin or os.environ.get(GAMES[args.game]['env'])
    old_bin = args.baseline_main_bin or (new_bin if base_game == args.game else os.environ.get(GAMES[base_game]['env']))
    if not new_bin or not old_bin:
        raise SystemExit('set PKMNSW_MAIN_BIN / PKMNSH_MAIN_BIN or pass --main-bin / --baseline-main-bin')
    old_uc, old_w = make_emu(*load(base_game, old_bin, args.baseline))
    new_uc, new_w = make_emu(*load(args.game, new_bin, args.new or default_pchtxt(args.game)))
    old_hooks, new_hooks = GAMES[base_game]['hooks'], GAMES[args.game]['hooks']
    assert [h[1:] for h in old_hooks] == [h[1:] for h in new_hooks], 'the two games\' hooks do not pair up'
    rng = random.Random(1322)
    runs = fails = 0
    for (old_hook, *_), (hook, orig_word, orig_op, asp) in zip(old_hooks, new_hooks):
        rd, rn = (orig_word & 0x1F), (orig_word >> 5) & 0x1F
        for aspect in ASPECTS:
            for nzcv in (0x00000000, 0xF0000000, 0x60000000):
                for numerator in (1.0, 3.7320508, -2.5):
                    q = [rng.getrandbits(128) for _ in range(32)]
                    q[asp] = (q[asp] & ~0xFFFFFFFF) | struct.unpack('<I', struct.pack('<f', aspect))[0]
                    if rn != asp:
                        q[rn] = (q[rn] & ~0xFFFFFFFF) | struct.unpack('<I', struct.pack('<f', numerator))[0]
                    state = {'x': [rng.getrandbits(64) for _ in range(31)] + [0x7F008000], 'q': q, 'nzcv': nzcv}
                    a = run(old_uc, old_w, old_hook, state)
                    b = run(new_uc, new_w, hook, state)
                    runs += 1
                    errs = []
                    if a['pc'] != old_hook + 4 or b['pc'] != hook + 4:
                        errs.append(f"stopped at old {a['pc']:#x} / new {b['pc']:#x}")
                    if a['writes'] or b['writes']:
                        errs.append(f"memory writes old {a['writes']} new {b['writes']}")
                    for k in ('x', 'q', 'nzcv'):
                        if a[k] != b[k]:
                            errs.append(f'{k} differs')
                    if b['x'] != state['x'] or any(b['q'][i] != q[i] for i in range(32) if i not in (asp, rd, 30)):
                        errs.append('a register the cave must not touch changed')
                    # reference model on the new result
                    want_asp = f32(FOUR_THIRDS) if 1.75 <= aspect <= 1.875 else f32(aspect)
                    got_asp = s_of(b['q'][asp])
                    num = s_of(q[rn]) if rn != asp else want_asp
                    want_div = f32(num / want_asp) if want_asp != 0 else (math.copysign(math.inf, num) if num else math.nan)
                    got_div = s_of(b['q'][rd])
                    same = lambda u, v: (math.isnan(u) and math.isnan(v)) or u == v
                    if rd != asp and not same(got_asp, want_asp):
                        errs.append(f'aspect {got_asp} != model {want_asp}')
                    if not (math.isinf(want_div) or math.isnan(want_div)) and want_div != 0 and \
                            abs(got_div - want_div) > abs(want_div) * 1e-6:
                        errs.append(f'fdiv {got_div} != model {want_div}')
                    if errs:
                        fails += 1
                        if fails <= 10:
                            print(f'FAIL hook {hook:#010x} aspect {aspect!r} nzcv {nzcv:#x}: ' + '; '.join(errs))
    print(f'test_cave_equivalence: {runs} runs over {len(new_hooks)} hooks ({args.game} vs {base_game}), {fails} failures')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
