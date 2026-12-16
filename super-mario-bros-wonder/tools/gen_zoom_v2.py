"""Per-area view zoom and camera patch generator for the 4:3 SMBW mod (1.2.1).

Small rooms stay at the stock 15.5, wide world areas use 15.75 (G_LARGE), boss arenas and fixed
rooms use their BOSS table values, and everything that depends on the base follows it.

All addresses are flat-image offsets (== pchtxt addresses with offset_shift 0x100) for 1.2.1.
Every patch byte generated here lives strictly inside .text [0x00000000, 0x02138650): every cave
is a relocatable item list packed into verified alignment gaps between functions, chained with `b`,
and lookup tables (BOSS, AUTOSCROLL_ENDS) are generated as compare chains.

Mailbox words in the zero tail of .bss (0x03728DF8..0x037D2000; last game-used byte 0x037D182C):
  0x037D1F00  effective base view height G for the current area (>= 15.5)
  0x037D1F04  current area RootAreaHash (0 if none)
  0x037D1F10  box-cave marker (update)       0x037D1F14  box-cave marker (initialiser)
  0x037D1F18  reach-rule delta bits          0x037D1F1C  measured area width (debug)
  0x037D1F20  camera controller pointer (debug, x19)   0x037D1F28  camera subject pointer (debug, x20)
  0x037D1F30  previous fixed X               0x037D1F34  autoscroll hold counter
  0x037D1F38  current autoscroll camera offset

Caves (11 hooks, all placed dynamically into usable .text alignment gaps):
  loader    hook 0x00136A80 -> ret 0x00136A84  keeps 27.5556 for one-screen CameraAreas (preserves NZCV)
  A         hook 0x006C66DC -> ret 0x006C66E0  per-area base G/delta (BOSS chain, width rule, A_HELPER, B290) + reach rule
  A_HELPER  from A (large area)                Course290_Main check -> B290 or opening fists/fossil G 18.5..15.75 lerp
  B290      from A_HELPER (Course290_Main)     final boss arena (side lock on, lock X >= 400): ease G -> 20.6667, delta -> 0
  B         hook 0x002E2B30 -> ret 0x002E2B34  view height s1 = max(15.5, G)
  D         hook 0x00833B00 -> ret 0x00833B04  pipe display-box per-frame update scaling k = 15.5 / G
  E         hook 0x005E428C -> ret 0x005E4290  pipe display-box initialiser scaling k = 15.5 / G
  F1        hook 0x006C6358 -> ret 0x006C635C  controller view half-height base s9 = max(15.5, G)
  F2        hook 0x006C6364 -> ret 0x006C6368  controller view half-width base scaled by s9 / 15.5
  G         hook 0x006C6FD0 -> ret 0x006C6FE8  SetAutoScrollPos fixed-X camera easing after 2 s hold
  G_HELPER  from G (hold == 0)                 AUTOSCROLL_ENDS compare chain: keep locked on mid-scroll pauses
  H         hook 0x006C7BEC -> ret 0x006C6AE0  StopScroll side-lock X override: lock X + clamp(normal X - lock X, +/- delta)
  Y         hook 0x006C66E8 -> ret 0x006C66EC  Course152_Sub4 stock Y limits & fight pin; other areas -> Y290
  Y290      from Y (non-Course152_Sub4)        Course290_Main final boss Y pin at 66.25 (lock on, zoom in [1.38, 1.395])
  K         hook 0x01781B70 -> ret 0x01781B74  Course152_Sub4 GetCameraBoundBox2f stock Y bounds [-5.5, 12.0]

usage: python tools/gen_zoom_v2.py [out.pchtxt]
Requires SMBW_MAIN_BIN pointing to the flat 1.2.1 image (nso_to_bin.py output).
"""
import os
import struct
import sys
from collections import OrderedDict

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from find_gaps import (
    TEXT_END,
    branch_targets,
    find_all_gaps,
    forbidden_instruction_reason,
    gap_problems,
)

# Start placing caves in the densest 12-byte gap cluster in .text (0x01200000..0x01300000 has
# 720 >=12B gaps and 567 4B/8B gaps), so all caves and literals stay within a single ~250 KB window.
CLUSTER_START = 0x01200000

BSS = 0x037D1000
SLOT = 0x037D1F00
LOADER_W169_BITS = 0x41DC71C9  # stock float at 0x02AEE9E8 (27.555559)

THRESH = 60.0
G_LARGE, D_LARGE = 15.75, (27.5556 - 15.75 * 4.0 / 3.0) / 2.0
G_SMALL, D_SMALL = 15.5, 3.4444444

# Boss arenas and fixed rooms: (RootAreaHash, base view height G, reach delta).
# G = 20.6667 shows the full 16:9 width (27.56) at 4:3; with delta 0 the StopScroll-locked camera
# (cave H) stays exactly where the game locks it, like stock. The delta must never exceed
# (27.5556 - G*4/3)/2, or cave H would pan the view past the 16:9 frame.
BOSS = [
    (607466214, 21.0, 0.0),                 # Course150_Sub4 Pipe-Rock Plateau Palace
    (101336182, 20.6666667, 0.0),           # Course151_Sub2
    (1778226157, 20.6666667, 0.0),          # Course152_Sub4
    (1019598315, 20.6666667, 0.0),          # Course153_Sub3
    (1607468536, 20.6666667, 0.0),          # Course411_Course Break Time! Wonder Token Tunes
    (3684305666, 20.6666667, 0.0),          # Course415_Course Break Time! Bouncy Tunes
    (2579434623, 20.6666667, 0.0),          # Course417_Course Break Time! Trottin' Piranha Plants
    (177084102, 20.6666667, 0.0),           # Course403_Course Break Time! Zip-Go-Round
    (3214359175, 20.6666667, 0.0),          # Course008_Sub2 Angry Spikes Sinkin' Pipes (Wonder area)
    (2214662437, 20.6666667, 0.0),          # Course400_Course Break Time! Pop Up, Hoppo!
    (1219170747, 20.6666667, 0.0),          # Course401
    (1474562704, 18.5, 0.0),                # Course408
    (1725897490, 20.6666667, 0.0),          # Course404_Main
    (2395215932, 20.6666667, 0.0),          # Course407
]
for _h, _g, _d in BOSS + [(0, G_LARGE, D_LARGE), (0, G_SMALL, D_SMALL)]:
    assert _d <= max(0.0, (27.5556 - _g * 4.0 / 3.0) / 2.0) + 1e-4, (_h, _g, _d)

# Autoscroll end stops: (RootAreaHash, end key). Key = rail final point X + 16:9 view half-width (27.5556 / 2).
# Only areas with intermediate pauses >= 120 frames are included.
AUTOSCROLL_ENDS = [
    (885847797, 247.25 + 27.5556 / 2),      # Course002_Main
    (2740185052, 693.00 + 27.5556 / 2),     # Course022_Main
    (3839196513, 203.25 + 27.5556 / 2),     # Course062_Sub1
    (4167497323, 18.50 + 27.5556 / 2),      # Course102_Main
    (2931365200, 371.00 + 27.5556 / 2),     # Course290_Main
    (3856421716, 536.25 + 27.5556 / 2),     # Course857_Main
]

A_HASH_290 = 2931365200
G_FIST_290 = 18.5
X0_FIST_290, X1_FIST_290 = 100.0, 112.0
B290_LOCKX_MIN = 400.0
G_BOSS_290 = 20.6666667
B290_STEP = 0.05
Y290_Y = 66.25
Y290_ZOOM_LO, Y290_ZOOM_HI = 1.38, 1.395
Y_HASH = 1778226157                         # Course152_Sub4
Y_PIN_IMM8 = 0x21                           # fmov #8.5
K_HASH = 1778226157
HOLD, EPS, STEP = 120, 0.002, 0.08
END_THRESH = 0.05

EXPECTED_ORIG = {
    0x00136A80: 0xBD49E900,  # ldr s0, [x8, #0x9e8]
    0x002E2B30: 0x1E25F001,  # fmov s1, #15.5
    0x005E428C: 0xA940A7E8,  # ldp x8, x9, [sp, #8]
    0x006C6358: 0x1E25F009,  # fmov s9, #15.5
    0x006C6364: 0xBD49E928,  # ldr s8, [x9, #0x9e8]
    0x006C66DC: 0x1E2438E2,  # fsub s2, s7, s4
    0x006C66E8: 0xBD406BED,  # ldr s13, [sp, #0x68]
    0x006C6FD0: 0x91065288,  # add x8, x20, #0x194
    0x006C7BEC: 0xBD41A269,  # ldr s9, [x19, #0x1a0]
    0x00833B00: 0xA940A7E8,  # ldp x8, x9, [sp, #8]
    0x01781B70: 0xA9452508,  # ldp x8, x9, [x8, #0x50]
}

MARKER = '// --- generated hooks and in-.text caves (tools/gen_zoom_v2.py) ---'


# ------------------------------------------------------------------ AArch64 encoders
def f32(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def b_(pc, t):
    off = t - pc
    assert off % 4 == 0 and -(1 << 27) <= off < (1 << 27), f'b {pc:#x} -> {t:#x} out of range'
    return 0x14000000 | ((off >> 2) & 0x3FFFFFF)


def adrp(dst, pc, t):
    imm = ((t & ~0xFFF) - (pc & ~0xFFF)) >> 12
    assert -(1 << 20) <= imm < (1 << 20), f'adrp {pc:#x} -> {t:#x} out of range'
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | dst


def ldr_x(rt, rn, off): return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt
def ldr_w(rt, rn, off): return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt
def str_w(rt, rn, off): return 0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt
def str_x(rt, rn, off): return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt
def ldr_s(rt, rn, off): return 0xBD400000 | ((off // 4) << 10) | (rn << 5) | rt
def str_s(rt, rn, off): return 0xBD000000 | ((off // 4) << 10) | (rn << 5) | rt


def ldr_s_lit(rt, pc, t):
    off = t - pc
    assert off % 4 == 0 and -(1 << 20) <= off < (1 << 20), f'ldr s{rt} {pc:#x} -> {t:#x} out of range'
    return 0x1C000000 | (((off >> 2) & 0x7FFFF) << 5) | rt


def ldr_w_lit(rt, pc, t):
    off = t - pc
    assert off % 4 == 0 and -(1 << 20) <= off < (1 << 20), f'ldr w{rt} {pc:#x} -> {t:#x} out of range'
    return 0x18000000 | (((off >> 2) & 0x7FFFF) << 5) | rt


def ldrb_w(rt, rn, off): return 0x39400000 | (off << 10) | (rn << 5) | rt
def ldrsb_x(rt, rn, off): return 0x39800000 | (off << 10) | (rn << 5) | rt
def ldr_x_lsl3(rt, rn, rm): return 0xF8607800 | (rm << 16) | (rn << 5) | rt


def cbz(rt, is64, pc, t, invert=False):
    off = t - pc
    assert off % 4 == 0 and -(1 << 20) <= off < (1 << 20), f'cbz/cbnz {pc:#x} -> {t:#x} out of range'
    op = (0xB4000000 if is64 else 0x34000000) ^ (0x01000000 if invert else 0)
    return op | (((off >> 2) & 0x7FFFF) << 5) | rt


def tbz(rt, bit, pc, t, invert=False):
    off = t - pc
    assert off % 4 == 0 and -(1 << 15) <= off < (1 << 15), f'tbz/tbnz {pc:#x} -> {t:#x} out of range'
    imm14 = (off >> 2) & 0x3FFF
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1F
    op = 0x36000000 ^ (0x01000000 if invert else 0)
    return op | (b5 << 31) | (b40 << 19) | (imm14 << 5) | rt


def bcond(c, pc, t):
    off = t - pc
    assert off % 4 == 0 and -(1 << 20) <= off < (1 << 20), f'b.cond {pc:#x} -> {t:#x} out of range'
    return 0x54000000 | (((off >> 2) & 0x7FFFF) << 5) | c


EQ, NE, MI, GE, GT, LE = 0, 1, 4, 10, 12, 13
def cmn_x1(rn): return 0xB100041F | (rn << 5)
def cmp_w(rn, rm): return 0x6B00001F | (rm << 16) | (rn << 5)
def cmp_x(rn, rm): return 0xEB00001F | (rm << 16) | (rn << 5)
def movz_w(dst, imm): return 0x52800000 | ((imm & 0xFFFF) << 5) | dst
def movz_w_lsl16(dst, imm): return 0x52A00000 | ((imm & 0xFFFF) << 5) | dst
def movk_w_lsl16(dst, imm): return 0x72A00000 | ((imm & 0xFFFF) << 5) | dst
def sub_w_imm(dst, rn, imm): return 0x51000000 | (imm << 10) | (rn << 5) | dst
def fmov_imm(dst, imm8): return 0x1E201000 | (imm8 << 13) | dst
def fmov_s_s(dst, rn): return 0x1E204000 | (rn << 5) | dst
def fmov_s_w(dst, rn): return 0x1E270000 | (rn << 5) | dst
def fmov_w_s(dst, rn): return 0x1E260000 | (rn << 5) | dst
def fadd_s(dst, rn, rm): return 0x1E202800 | (rm << 16) | (rn << 5) | dst
def fsub_s(dst, rn, rm): return 0x1E203800 | (rm << 16) | (rn << 5) | dst
def fmul_s(dst, rn, rm): return 0x1E200800 | (rm << 16) | (rn << 5) | dst
def fdiv_s(dst, rn, rm): return 0x1E201800 | (rm << 16) | (rn << 5) | dst
def fmax_s(dst, rn, rm): return 0x1E204800 | (rm << 16) | (rn << 5) | dst
def fmin_s(dst, rn, rm): return 0x1E205800 | (rm << 16) | (rn << 5) | dst
def fneg_s(dst, rn): return 0x1E214000 | (rn << 5) | dst
def fabs_s(dst, rn): return 0x1E20C000 | (rn << 5) | dst
def fcmp_s(rn, rm): return 0x1E202000 | (rm << 16) | (rn << 5)
def fcmp_zero_s(rn): return 0x1E202008 | (rn << 5)
def fcsel_s(dst, rn, rm, c): return 0x1E200C00 | (rm << 16) | (c << 12) | (rn << 5) | dst
def lsr_x32(dst, rn): return 0xD360FC00 | (rn << 5) | dst
def fmadd_s(dst, rn, rm, ra): return 0x1F000000 | (rm << 16) | (ra << 10) | (rn << 5) | dst
def bfi_x32(dst, rn): return 0xB3607C00 | (rn << 5) | dst

STR_X15_PUSH = 0xF81F0FEF      # str x15, [sp, #-16]!
LDR_X15_POP = 0xF84107EF       # ldr x15, [sp], #16
FMOV_05 = lambda dst: fmov_imm(dst, 0x60)
FMOV_155 = lambda dst: fmov_imm(dst, 0x2F)
FMOV_1 = lambda dst: fmov_imm(dst, 0x70)


# ------------------------------------------------------------------ Relocatable IR
class Label:
    def __init__(self, name):
        self.name = name


class Insn:
    """Single non-terminal instruction: fn(pc, labels, lits) -> u32."""
    def __init__(self, fn):
        self.fn = fn


class Branch:
    """Unconditional terminal `b` to a label name or fixed integer address."""
    def __init__(self, target):
        self.target = target


class CondBranch:
    """Conditional branch that automatically expands to inverted-branch + `b` if out of range."""
    def __init__(self, kind, args, target):
        self.kind = kind      # 'bcond' | 'cbz' | 'cbnz' | 'tbz' | 'tbnz'
        self.args = args
        self.target = target

    def in_range(self, pc, target_addr):
        off = target_addr - pc
        if off % 4 != 0:
            return False
        if self.kind in ('tbz', 'tbnz'):
            return -(1 << 15) <= off < (1 << 15)
        return -(1 << 20) <= off < (1 << 20)

    def encode_short(self, pc, target_addr, invert=False):
        if self.kind == 'bcond':
            (c,) = self.args
            return bcond(c ^ (1 if invert else 0), pc, target_addr)
        if self.kind == 'cbz':
            rt, is64 = self.args
            return cbz(rt, is64, pc, target_addr, invert=invert)
        if self.kind == 'cbnz':
            rt, is64 = self.args
            return cbz(rt, is64, pc, target_addr, invert=not invert)
        if self.kind == 'tbz':
            rt, bit = self.args
            return tbz(rt, bit, pc, target_addr, invert=invert)
        if self.kind == 'tbnz':
            rt, bit = self.args
            return tbz(rt, bit, pc, target_addr, invert=not invert)
        raise ValueError(self.kind)


def OP(word):
    """Wrap a constant (PC-independent) instruction word."""
    return Insn(lambda pc, labels, lits: word)


def ADRP(dst, target):
    return Insn(lambda pc, labels, lits: adrp(dst, pc, target))


def LDR_S_LIT(rt, lit_name):
    return Insn(lambda pc, labels, lits: ldr_s_lit(rt, pc, lits[lit_name]))


def LDR_W_LIT(rt, lit_name):
    return Insn(lambda pc, labels, lits: ldr_w_lit(rt, pc, lits[lit_name]))


def B(target):
    return Branch(target)


def BCOND(cond, target):
    return CondBranch('bcond', (cond,), target)


def CBZ_X(rt, target):
    return CondBranch('cbz', (rt, True), target)


def CBZ_W(rt, target):
    return CondBranch('cbz', (rt, False), target)


def LOAD_U32(reg, val):
    """Emit 1-2 movz/movk instructions to load any 32-bit unsigned value into w<reg>."""
    val &= 0xFFFFFFFF
    lo = val & 0xFFFF
    hi = (val >> 16) & 0xFFFF
    if hi == 0:
        return [OP(movz_w(reg, lo))]
    if lo == 0:
        return [OP(movz_w_lsl16(reg, hi))]
    return [OP(movz_w(reg, lo)), OP(movk_w_lsl16(reg, hi))]


# ------------------------------------------------------------------ Gap placer
class GapPlacer:
    """Packs relocatable caves and literals into verified .text alignment gaps."""

    def __init__(self, img, cluster_start=CLUSTER_START):
        self.img = img
        self.targets = branch_targets(img, TEXT_END)
        all_gaps = find_all_gaps(img, self.targets, TEXT_END)
        # Partition usable gaps into code gaps (>=12B) and literal gaps (4B/8B), ordered from
        # cluster_start forward (wrapping to earlier gaps only if exhausted).
        order = lambda g: (0 if g[0] >= cluster_start else 1, g[0])
        self.code_pool = sorted([g for g in all_gaps if g[1] >= 12], key=order)
        self.lit_pool = sorted([g for g in all_gaps if g[1] in (4, 8)], key=order)

    def _layout(self, items, long_set):
        """Place items into code_pool; return (labels, placements, chain_branches, used_code_gaps)."""
        labels = {}
        placements = []       # (item_idx, item, pc, is_long)
        chain_branches = []   # (pc, target_pc)
        used_gaps = []

        gap_idx = -1
        gap_addr = 0
        gap_cap = 0
        used = 0

        def open_gap():
            nonlocal gap_idx, gap_addr, gap_cap, used
            gap_idx += 1
            if gap_idx >= len(self.code_pool):
                raise RuntimeError('exhausted usable >=12B code gaps in .text')
            gap_addr, gap_len = self.code_pool[gap_idx]
            gap_cap = gap_len // 4
            used = 0
            used_gaps.append((gap_addr, gap_len))

        def close_gap():
            nonlocal used, gap_cap
            used = 0
            gap_cap = 0

        def chain_to_next():
            nonlocal gap_idx, gap_addr, gap_cap, used
            b_pc = gap_addr + 4 * used
            open_gap()
            chain_branches.append((b_pc, gap_addr))

        pending_labels = []
        for idx, it in enumerate(items):
            if isinstance(it, Label):
                if it.name in labels or it.name in pending_labels:
                    raise ValueError(f'duplicate label: {it.name}')
                pending_labels.append(it.name)
                continue

            if isinstance(it, Branch):
                if gap_cap == 0:
                    open_gap()
                pc = gap_addr + 4 * used
                for nm in pending_labels:
                    labels[nm] = pc
                pending_labels.clear()
                placements.append((idx, it, pc, False))
                used += 1
                close_gap()
                continue

            is_long = isinstance(it, CondBranch) and idx in long_set
            need_rem = 3 if is_long else 2
            if gap_cap == 0:
                open_gap()
            elif gap_cap - used < need_rem:
                chain_to_next()

            pc = gap_addr + 4 * used
            for nm in pending_labels:
                labels[nm] = pc
            pending_labels.clear()
            placements.append((idx, it, pc, is_long))
            used += 2 if is_long else 1

        if pending_labels:
            raise ValueError(f'trailing labels without instruction: {pending_labels}')
        if gap_cap != 0:
            raise ValueError('item list did not end with a terminal Branch')
        return labels, placements, chain_branches, used_gaps

    def place(self, caves, literals, hooks, force_long=()):
        """Place all caves and literals, relax out-of-range conditional branches, and return result dict."""
        # Flatten caves into one deterministic stream (each cave ends with a terminal Branch).
        items = []
        for cave_name, cave_items in caves:
            items.extend(cave_items)

        # Allocate literal addresses from lit_pool (4B/8B gaps, disjoint from >=12B code_pool).
        lits = OrderedDict()
        lit_gaps = []
        if len(literals) > len(self.lit_pool):
            raise RuntimeError('exhausted usable literal gaps in .text')
        for (name, word), (gaddr, glen) in zip(literals.items(), self.lit_pool):
            lits[name] = gaddr
            lit_gaps.append((gaddr, glen, name, word))

        # Fixed-point relaxation for conditional branch range.
        long_set = set(force_long)
        while True:
            labels, placements, chain_branches, used_code_gaps = self._layout(items, long_set)
            expanded = False
            for idx, it, pc, is_long in placements:
                if isinstance(it, CondBranch) and not is_long:
                    taddr = labels[it.target] if isinstance(it.target, str) else it.target
                    if not it.in_range(pc, taddr):
                        long_set.add(idx)
                        expanded = True
            if not expanded:
                break

        # Encode all words and verify every invariant strictly.
        written = {}       # addr -> word
        code_addrs = set()
        lit_addrs = set()

        def record(addr, word, is_code=True):
            assert 0 <= addr < TEXT_END and addr % 4 == 0, f'address {addr:#x} outside .text'
            assert addr not in written, f'address {addr:#x} written more than once'
            written[addr] = word & 0xFFFFFFFF
            if is_code:
                code_addrs.add(addr)
            else:
                lit_addrs.add(addr)

        # Verify every code gap and literal gap independently with gap_problems()
        seen_gaps = set()
        for gaddr, glen in used_code_gaps:
            assert gaddr not in seen_gaps, f'code gap reused: {gaddr:#x}'
            seen_gaps.add(gaddr)
            probs = gap_problems(self.img, gaddr, glen, self.targets, TEXT_END)
            assert not probs, f'code gap {gaddr:#x} ({glen}B) failed checks: {probs}'
        for gaddr, glen, name, word in lit_gaps:
            assert gaddr not in seen_gaps, f'literal gap reused/overlaps code: {gaddr:#x}'
            seen_gaps.add(gaddr)
            probs = gap_problems(self.img, gaddr, 4, self.targets, TEXT_END)
            assert not probs, f'literal gap {gaddr:#x} ({name}) failed checks: {probs}'
            record(gaddr, word, is_code=False)

        # Encode instructions
        for idx, it, pc, is_long in placements:
            if isinstance(it, Insn):
                record(pc, it.fn(pc, labels, lits))
            elif isinstance(it, Branch):
                taddr = labels[it.target] if isinstance(it.target, str) else it.target
                record(pc, b_(pc, taddr))
            elif isinstance(it, CondBranch):
                taddr = labels[it.target] if isinstance(it.target, str) else it.target
                if not is_long:
                    record(pc, it.encode_short(pc, taddr, invert=False))
                else:
                    # Inverted branch skips pc+4 (`b taddr`) and lands on pc+8 (chain `b` or terminal Branch)
                    record(pc, it.encode_short(pc, pc + 8, invert=True))
                    record(pc + 4, b_(pc + 4, taddr))
            else:
                raise TypeError(it)

        for b_pc, target_pc in chain_branches:
            record(b_pc, b_(b_pc, target_pc))

        # Encode hooks and verify original instructions
        hook_addrs = set()
        for haddr, entry_label in hooks:
            got = struct.unpack_from('<I', self.img, haddr)[0]
            exp = EXPECTED_ORIG[haddr]
            assert got == exp, f'hook {haddr:#x}: expected original {exp:#010x}, got {got:#010x}'
            record(haddr, b_(haddr, labels[entry_label]))
            hook_addrs.add(haddr)

        # Disassemble every code word and verify no forbidden native-runner instructions
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        for addr in sorted(code_addrs):
            w = written[addr]
            ins = list(md.disasm(struct.pack('<I', w), addr))
            assert ins, f'generated code word at {addr:#x} ({w:#010x}) failed to disassemble'
            reason = forbidden_instruction_reason(md, addr, w)
            assert reason is None, f'forbidden instruction at {addr:#x}: {reason}'

        return {
            'words': sorted(written.items()),
            'labels': labels,
            'lits': lits,
            'lit_addrs': lit_addrs,
            'code_addrs': code_addrs,
            'hook_addrs': hook_addrs,
            'code_gaps_used': len(used_code_gaps),
            'lit_gaps_used': len(lit_gaps),
            'chain_branches': len(chain_branches),
            'long_branches': len(long_set),
        }


# ------------------------------------------------------------------ Cave builders
def build_caves(img):
    """Return (caves, literals, hooks) for SMBW 1.2.1."""
    orig = lambda a: struct.unpack_from('<I', img, a)[0]

    literals = OrderedDict([
        ('loader.w169', LOADER_W169_BITS),
        ('thr', f32(THRESH)),
        ('g_large', f32(G_LARGE)),
        ('d_large', f32(D_LARGE)),
        ('g_small', f32(G_SMALL)),
        ('d_small', f32(D_SMALL)),
        ('x0_290', f32(X0_FIST_290)),
        ('slope_g_290', f32((G_LARGE - G_FIST_290) / (X1_FIST_290 - X0_FIST_290))),
        ('g_fist_290', f32(G_FIST_290)),
        ('lockx_290', f32(B290_LOCKX_MIN)),
        ('step_290', f32(B290_STEP)),
        ('g_boss_290', f32(G_BOSS_290)),
        ('neg_2_3', f32(-2.0 / 3.0)),
        ('half_16_9', f32(27.5556 / 2.0)),
        ('y290_zlo', f32(Y290_ZOOM_LO)),
        ('y290_zhi', f32(Y290_ZOOM_HI)),
        ('y290_y', f32(Y290_Y)),
        ('g_eps', f32(EPS)),
        ('g_stepv', f32(STEP)),
        ('end_thresh', f32(END_THRESH)),
    ])

    # ---- loader cave (hook 0x00136A80 -> ret 0x00136A84; preserves NZCV for fcsel at 0x00136A90)
    cave_loader = [
        Label('loader.entry'),
        LDR_S_LIT(0, 'loader.w169'),
        B(0x00136A84),
    ]

    # ---- cave A (hook 0x006C66DC -> ret 0x006C66E0) with generated BOSS compare chain
    boss_groups = OrderedDict()  # (g_bits, d_bits) -> group_id
    boss_checks = []
    for h, g, dl in BOSS:
        key = (f32(g), f32(dl))
        if key not in boss_groups:
            boss_groups[key] = len(boss_groups)
        gid = boss_groups[key]
        boss_checks += LOAD_U32(17, h)
        boss_checks += [
            OP(cmp_w(17, 15)),
            BCOND(EQ, f'A.boss_{gid}'),
        ]
    boss_setters = []
    for (g_bits, d_bits), gid in boss_groups.items():
        boss_setters.append(Label(f'A.boss_{gid}'))
        boss_setters += LOAD_U32(15, g_bits)
        boss_setters += LOAD_U32(17, d_bits)
        boss_setters.append(B('A.store'))

    cave_a = [
        Label('A.entry'),
        OP(STR_X15_PUSH),
        ADRP(17, BSS),
        OP(str_w(31, 17, 0xF04)),                                        # 0x037D1F04 = 0
        ADRP(16, 0x37B2000),
        OP(ldr_x(16, 16, 0x128)),
        CBZ_X(16, 'A.small'),
        OP(ldr_x(16, 16, 0x50)),
        CBZ_X(16, 'A.small'),
        OP(ldr_w(17, 16, 0)),
        CBZ_W(17, 'A.small'),
        OP(ldrsb_x(17, 19, 0x10A)),
        OP(cmn_x1(17)),
        BCOND(EQ, 'A.small'),
        OP(ldr_x(16, 16, 8)),
        OP(ldr_x_lsl3(16, 16, 17)),                                      # x16 = area record
        OP(ldr_w(15, 16, 0x90)),                                         # w15 = area hash
        OP(ldr_s(16, 16, 0x94)),                                         # s16 = min x
        OP(ldr_s(31, 16, 0xA0)),                                         # s31 = max x
        OP(fsub_s(31, 31, 16)),                                          # s31 = width
        ADRP(17, BSS),
        OP(str_s(31, 17, 0xF1C)),                                        # marker: width
        OP(str_w(15, 17, 0xF04)),                                        # mailbox: area hash
        *boss_checks,
        Label('A.notab'),
        LDR_S_LIT(16, 'thr'),
        OP(fcmp_s(31, 16)),
        BCOND(MI, 'A.small'),
        LDR_W_LIT(15, 'g_large'),
        LDR_W_LIT(17, 'd_large'),
        B('A_HELPER.entry'),
        Label('A.small'),
        LDR_W_LIT(15, 'g_small'),
        LDR_W_LIT(17, 'd_small'),
        Label('A.store'),
        ADRP(16, BSS),
        OP(str_w(15, 16, 0xF00)),
        OP(str_w(17, 16, 0xF18)),
        OP(str_x(19, 16, 0xF20)),
        OP(str_x(20, 16, 0xF28)),
        OP(orig(0x006C66DC)),                                            # original: fsub s2, s7, s4
        OP(fadd_s(7, 1, 3)),
        OP(FMOV_05(31)),
        OP(fmul_s(7, 7, 31)),                                            # s7 = centre
        OP(fmov_s_w(31, 17)),                                            # s31 = delta
        OP(fsub_s(16, 7, 31)),
        OP(fmin_s(1, 1, 16)),
        OP(fadd_s(16, 7, 31)),
        OP(fmax_s(3, 3, 16)),
        OP(LDR_X15_POP),
        B(0x006C66E0),
        *boss_setters,
    ]

    # ---- cave A_HELPER (Course290_Main opening fists zoom-out lerp, or branch to B290)
    cave_a_helper = [
        Label('A_HELPER.entry'),
        ADRP(16, BSS),
        OP(ldr_w(16, 16, 0xF04)),
        *LOAD_U32(15, A_HASH_290),
        OP(cmp_w(16, 15)),
        LDR_W_LIT(15, 'g_large'),                                        # restore w15 (flags preserved)
        BCOND(NE, 'A.store'),
        B('B290.entry'),
        Label('A_HELPER.fist'),
        OP(ldr_s(16, 20, 0x194)),                                        # s16 = fixed X
        LDR_S_LIT(31, 'x0_290'),                                         # s31 = 100.0f
        OP(fsub_s(16, 16, 31)),
        OP(fmov_imm(31, 0x28)),                                          # s31 = 12.0f
        OP(fcmp_s(16, 31)),
        BCOND(GE, 'A.store'),
        OP(fmov_s_w(31, 31)),                                            # s31 = 0.0f (wzr)
        OP(fmax_s(16, 16, 31)),
        LDR_S_LIT(31, 'slope_g_290'),
        LDR_S_LIT(30, 'g_fist_290'),
        OP(fmadd_s(16, 16, 31, 30)),
        OP(fmov_w_s(15, 16)),
        LDR_S_LIT(31, 'neg_2_3'),
        LDR_S_LIT(30, 'half_16_9'),
        OP(fmadd_s(16, 16, 31, 30)),
        OP(fmov_w_s(17, 16)),
        B('A.store'),
    ]

    # ---- cave B290 (Course290_Main final boss arena zoom easing)
    cave_b290 = [
        Label('B290.entry'),
        OP(ldrb_w(16, 19, 0x29)),                                        # side-lock flag
        CBZ_W(16, 'A_HELPER.fist'),
        OP(ldr_s(16, 19, 0x1A0)),                                        # lock X
        LDR_S_LIT(31, 'lockx_290'),                                      # 400.0f
        OP(fcmp_s(16, 31)),
        BCOND(MI, 'A_HELPER.fist'),
        ADRP(16, BSS),
        OP(ldr_s(16, 16, 0xF00)),                                        # previous frame's G
        LDR_S_LIT(31, 'step_290'),
        OP(fadd_s(16, 16, 31)),
        LDR_S_LIT(31, 'g_boss_290'),
        OP(fmin_s(16, 16, 31)),
        LDR_S_LIT(31, 'g_large'),
        OP(fmax_s(16, 16, 31)),
        OP(fmov_w_s(15, 16)),
        LDR_S_LIT(31, 'neg_2_3'),
        LDR_S_LIT(30, 'half_16_9'),
        OP(fmadd_s(16, 16, 31, 30)),
        OP(fmov_s_w(31, 31)),
        OP(fmax_s(16, 16, 31)),
        OP(fmov_w_s(17, 16)),
        B('A.store'),
    ]

    # ---- cave B (view height base, hook 0x002E2B30 -> ret 0x002E2B34)
    cave_b = [
        Label('B.entry'),
        OP(orig(0x002E2B30)),                                            # fmov s1, #15.5
        ADRP(16, BSS),
        OP(ldr_s(16, 16, 0xF00)),
        OP(fmax_s(1, 1, 16)),
        B(0x002E2B34),
    ]

    # ---- caves D & E (pipe display box scaling k = 15.5 / G)
    def make_box_cave(prefix, hook_addr, ret_addr, mark):
        return [
            Label(f'{prefix}.entry'),
            OP(orig(hook_addr)),                                         # ldp x8, x9, [sp, #8]
            ADRP(16, BSS),
            OP(ldr_s(16, 16, 0xF00)),
            OP(fcmp_zero_s(16)),
            BCOND(EQ, f'{prefix}.ret'),
            OP(FMOV_155(17)),
            OP(fdiv_s(17, 17, 16)),                                      # s17 = 15.5 / G
            OP(str_s(17, 16, mark)),
            OP(lsr_x32(10, 8)),
            OP(fmov_s_w(19, 10)),
            OP(lsr_x32(11, 9)),
            OP(fmov_s_w(20, 11)),
            OP(fadd_s(21, 19, 20)),
            OP(FMOV_05(22)),
            OP(fmul_s(21, 21, 22)),
            OP(fsub_s(23, 19, 21)),
            OP(fmadd_s(19, 23, 17, 21)),
            OP(fsub_s(23, 20, 21)),
            OP(fmadd_s(20, 23, 17, 21)),
            OP(fmov_w_s(10, 19)),
            OP(bfi_x32(8, 10)),
            OP(fmov_w_s(11, 20)),
            OP(bfi_x32(9, 11)),
            Label(f'{prefix}.ret'),
            B(ret_addr),
        ]

    cave_d = make_box_cave('D', 0x00833B00, 0x00833B04, 0xF10)
    cave_e = make_box_cave('E', 0x005E428C, 0x005E4290, 0xF14)

    # ---- caves F1 & F2 (controller view half-extents)
    cave_f1 = [
        Label('F1.entry'),
        OP(orig(0x006C6358)),                                            # fmov s9, #15.5
        ADRP(16, BSS),
        OP(ldr_s(31, 16, 0xF00)),
        OP(fmax_s(9, 9, 31)),
        B(0x006C635C),
    ]
    cave_f2 = [
        Label('F2.entry'),
        OP(orig(0x006C6364)),                                            # ldr s8, [x9, #0x9e8]
        OP(fmul_s(8, 8, 9)),
        LDR_S_LIT(31, 'g_small'),                                        # 15.5f
        OP(fdiv_s(8, 8, 31)),
        B(0x006C6368),
    ]

    # ---- cave G (SetAutoScrollPos fixed-position camera)
    follow_seq = [
        OP(ldr_s(0, 19, 0x130)),
        OP(ldr_s(31, 20, 0x194)),
        OP(fsub_s(0, 0, 31)),
        OP(ldr_s(31, 17, 0xF18)),
        OP(fsub_s(0, 0, 31)),
        OP(fmin_s(0, 0, 31)),
        OP(fneg_s(31, 31)),
        OP(fmax_s(0, 0, 31)),
        OP(fsub_s(0, 0, 31)),
    ]
    cave_g = [
        Label('G.entry'),
        OP(ldr_w(10, 20, 0x198)), OP(str_w(10, 19, 0x140)),              # fixed Y
        OP(ldr_w(10, 20, 0x19C)), OP(str_w(10, 19, 0x144)),              # fixed Z
        ADRP(17, BSS),
        OP(ldr_s(31, 20, 0x194)), OP(ldr_s(0, 17, 0xF30)), OP(str_s(31, 17, 0xF30)),
        OP(ldr_x(10, 17, 0xF20)), OP(cmp_x(10, 19)), BCOND(NE, 'G.jump'),
        OP(fsub_s(0, 31, 0)), OP(fabs_s(0, 0)),
        OP(ldr_w(9, 17, 0xF34)),
        OP(FMOV_1(31)), OP(fcmp_s(0, 31)), BCOND(GT, 'G.jump'),
        LDR_S_LIT(31, 'g_eps'), OP(fcmp_s(0, 31)), BCOND(LE, 'G.still'),
        OP(movz_w(9, HOLD)), B('G.desired'),
        Label('G.still'),
        CBZ_W(9, 'G.desired'), OP(sub_w_imm(9, 9, 1)),
        Label('G.desired'),
        OP(str_w(9, 17, 0xF34)),
        CBZ_W(9, 'G_HELPER.check_lock'),
        OP(fmov_s_w(0, 31)), B('G.step'),
        Label('G.locked'),
        *follow_seq,
        Label('G.step'),
        OP(ldr_s(31, 17, 0xF38)), OP(fsub_s(0, 0, 31)),
        LDR_S_LIT(31, 'g_stepv'), OP(fmin_s(0, 0, 31)), OP(fneg_s(31, 31)),
        OP(fmax_s(0, 0, 31)),
        OP(ldr_s(31, 17, 0xF38)), OP(fadd_s(0, 0, 31)),
        OP(ldr_s(31, 17, 0xF18)),
        OP(fadd_s(31, 31, 31)),
        OP(fmin_s(0, 0, 31)),
        OP(fmov_s_w(31, 31)),
        OP(fmax_s(0, 0, 31)),
        B('G.write'),
        Label('G.jump'),
        OP(movz_w(9, HOLD)), OP(str_w(9, 17, 0xF34)),
        OP(fmov_s_w(0, 31)),
        Label('G.write'),
        OP(str_s(0, 17, 0xF38)),
        OP(ldr_s(31, 20, 0x194)), OP(fadd_s(0, 0, 31)), OP(str_s(0, 19, 0x13C)),
        B(0x006C6FE8),
    ]

    # ---- cave G_HELPER (generated AUTOSCROLL_ENDS compare chain; x17 remains BSS throughout)
    ends_by_hash = OrderedDict()
    for ah, aend in AUTOSCROLL_ENDS:
        ends_by_hash.setdefault(ah, []).append(aend)
    gh_checks = []
    gh_handlers = []
    for ah, keys in ends_by_hash.items():
        gh_checks += LOAD_U32(10, ah)
        gh_checks += [
            OP(cmp_w(9, 10)),
            BCOND(EQ, f'G_HELPER.match_{ah}'),
        ]
        gh_handlers.append(Label(f'G_HELPER.match_{ah}'))
        for ki, aend in enumerate(keys):
            lit_name = f'end_{ah}_{ki}'
            literals[lit_name] = f32(aend)
            if ki < len(keys) - 1:
                gh_handlers += [
                    LDR_S_LIT(0, lit_name),
                    OP(fsub_s(0, 31, 0)),
                    OP(fabs_s(0, 0)),
                    LDR_S_LIT(31, 'end_thresh'),
                    OP(fcmp_s(0, 31)),
                    BCOND(LE, 'G.locked'),
                    OP(ldr_s(31, 17, 0xF18)),
                    OP(ldr_s(0, 20, 0x194)),
                    OP(fadd_s(31, 31, 0)),
                ]
            else:
                gh_handlers += [
                    LDR_S_LIT(0, lit_name),
                    B('G_HELPER.check_key'),
                ]

    cave_g_helper = [
        Label('G_HELPER.check_lock'),
        OP(ldr_w(9, 17, 0xF04)),                                         # w9 = current area hash
        OP(ldr_s(31, 20, 0x194)),                                        # s31 = fixed X
        OP(ldr_s(0, 17, 0xF18)),                                         # s0 = delta
        OP(fadd_s(31, 31, 0)),                                           # s31 = fixed X + delta
        *gh_checks,
        B('G.locked'),                                                   # unlisted area -> unlock
        *gh_handlers,
        Label('G_HELPER.check_key'),
        OP(fsub_s(0, 31, 0)),
        OP(fabs_s(0, 0)),
        LDR_S_LIT(31, 'end_thresh'),
        OP(fcmp_s(0, 31)),
        BCOND(LE, 'G.locked'),                                           # at end stop -> unlock
        OP(fmov_s_w(0, 31)),                                             # not at end -> desired offset 0
        B('G.step'),
    ]

    # ---- cave H (StopScroll side-locked camera X override, hook 0x006C7BEC -> ret 0x006C6AE0)
    cave_h = [
        Label('H.entry'),
        OP(orig(0x006C7BEC)),                                            # ldr s9, [x19, #0x1a0]
        OP(fsub_s(0, 13, 9)),
        ADRP(17, BSS),
        OP(ldr_s(31, 17, 0xF18)),
        OP(fmin_s(0, 0, 31)),
        OP(fneg_s(31, 31)),
        OP(fmax_s(0, 0, 31)),
        OP(fadd_s(9, 9, 0)),
        B(0x006C6AE0),
    ]

    # ---- cave Y (Course152_Sub4 stock Y limits & fight pin, hook 0x006C66E8 -> ret 0x006C66EC)
    cave_y = [
        Label('Y.entry'),
        OP(orig(0x006C66E8)),                                            # ldr s13, [sp, #0x68]
        ADRP(16, BSS),
        OP(ldr_w(17, 16, 0xF04)),                                        # current area hash
        OP(ldr_s(31, 16, 0xF00)),                                        # G
        *LOAD_U32(16, Y_HASH),
        OP(cmp_w(17, 16)),
        BCOND(NE, 'Y290.entry'),
        OP(FMOV_155(16)),
        OP(fdiv_s(16, 16, 31)),
        OP(fmul_s(16, 4, 16)),
        OP(fmov_imm(31, Y_PIN_IMM8)),
        OP(fcmp_s(16, 31)),
        OP(fsub_s(16, 4, 16)),
        OP(fsub_s(0, 0, 16)),
        OP(fadd_s(2, 2, 16)),
        OP(fcsel_s(2, 0, 2, GE)),
        Label('Y.ret'),
        B(0x006C66EC),
    ]

    # ---- cave Y290 (Course290_Main final boss Y pin at 66.25 -> ret 0x006C66EC)
    cave_y290 = [
        Label('Y290.entry'),
        *LOAD_U32(16, A_HASH_290),
        OP(cmp_w(17, 16)),
        BCOND(NE, 'Y290.ret'),
        OP(ldrb_w(16, 19, 0x29)),
        CBZ_W(16, 'Y290.ret'),
        OP(ldr_s(16, 20, 0x1F4)),
        LDR_S_LIT(31, 'y290_zlo'),
        OP(fcmp_s(16, 31)),
        BCOND(MI, 'Y290.ret'),
        LDR_S_LIT(31, 'y290_zhi'),
        OP(fcmp_s(16, 31)),
        BCOND(GT, 'Y290.ret'),
        LDR_S_LIT(0, 'y290_y'),
        OP(fmov_s_s(2, 0)),
        Label('Y290.ret'),
        B(0x006C66EC),
    ]

    # ---- cave K (Course152_Sub4 GetCameraBoundBox2f Y bounds, hook 0x01781B70 -> ret 0x01781B74)
    cave_k = [
        Label('K.entry'),
        OP(orig(0x01781B70)),                                            # ldp x8, x9, [x8, #0x50]
        ADRP(16, BSS),
        OP(ldr_w(17, 16, 0xF04)),
        *LOAD_U32(16, K_HASH),
        OP(cmp_w(17, 16)),
        BCOND(NE, 'K.ret'),
        *LOAD_U32(16, f32(-5.5)),
        OP(bfi_x32(8, 16)),
        *LOAD_U32(16, f32(12.0)),
        OP(bfi_x32(9, 16)),
        Label('K.ret'),
        B(0x01781B74),
    ]

    caves = [
        ('loader', cave_loader),
        ('A', cave_a),
        ('A_HELPER', cave_a_helper),
        ('B290', cave_b290),
        ('B', cave_b),
        ('D', cave_d),
        ('E', cave_e),
        ('F1', cave_f1),
        ('F2', cave_f2),
        ('G', cave_g),
        ('G_HELPER', cave_g_helper),
        ('H', cave_h),
        ('Y', cave_y),
        ('Y290', cave_y290),
        ('K', cave_k),
    ]
    hooks = [
        (0x00136A80, 'loader.entry'),
        (0x002E2B30, 'B.entry'),
        (0x005E428C, 'E.entry'),
        (0x006C6358, 'F1.entry'),
        (0x006C6364, 'F2.entry'),
        (0x006C66DC, 'A.entry'),
        (0x006C66E8, 'Y.entry'),
        (0x006C6FD0, 'G.entry'),
        (0x006C7BEC, 'H.entry'),
        (0x00833B00, 'D.entry'),
        (0x01781B70, 'K.entry'),
    ]
    return caves, literals, hooks


def generate(img):
    """Build and place the full in-.text patch for the given flat 1.2.1 image."""
    caves, literals, hooks = build_caves(img)
    placer = GapPlacer(img)
    return placer.place(caves, literals, hooks)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    img_path = os.environ.get('SMBW_MAIN_BIN') or sys.exit(
        'set SMBW_MAIN_BIN to the flat 1.2.1 image (nso_to_bin.py output)'
    )
    img = open(img_path, 'rb').read(TEXT_END)
    res = generate(img)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    lit_addrs = res['lit_addrs']
    allw = res['words']
    for a, w in allw:
        if a in lit_addrs:
            fval = struct.unpack('<f', struct.pack('<I', w))[0]
            text = f'(literal) 0x{w:08X} = {fval:.6g}'
        else:
            dis = list(md.disasm(struct.pack('<I', w), a))
            text = f'{dis[0].mnemonic} {dis[0].op_str}' if dis else '(unknown)'
        print(f'{a:08X} {struct.pack("<I", w).hex().upper()}   {text}')

    print(
        f"\nSummary: {len(allw)} patch words ({len(res['hook_addrs'])} hooks, "
        f"{len(res['code_addrs']) - len(res['hook_addrs'])} cave insns, {len(lit_addrs)} literals; "
        f"{res['code_gaps_used']} code gaps + {res['lit_gaps_used']} literal gaps = "
        f"{res['code_gaps_used'] + res['lit_gaps_used']} gaps total; "
        f"{res['chain_branches']} chain branches, {res['long_branches']} inverted long branches)"
    )

    if len(argv) >= 1:
        out_path = argv[0]
        allw_lines = '\n'.join(f'{a:08X} {struct.pack("<I", w).hex().upper()}' for a, w in allw)
        if os.path.exists(out_path):
            existing = open(out_path, 'r', encoding='utf-8').read()
            if '@stop' in existing:
                if MARKER in existing:
                    header_part = existing.split(MARKER, 1)[0] + MARKER + '\n'
                else:
                    header_part = existing.split('00136A80', 1)[0] + MARKER + '\n'
                footer_part = '@stop' + existing.split('@stop', 1)[1]
                new_content = header_part + allw_lines + '\n\n' + footer_part
                open(out_path, 'w', encoding='utf-8', newline='\n').write(new_content)
                print('updated', out_path)
            else:
                open(out_path, 'w', encoding='utf-8', newline='\n').write(allw_lines + '\n')
                print('wrote', out_path)
        else:
            open(out_path, 'w', encoding='utf-8', newline='\n').write(allw_lines + '\n')
            print('wrote', out_path)


if __name__ == '__main__':
    main()
