"""Unicorn ARM64 equivalence test: compare v1.3.0 (post-.text caves) vs v1.3.1 (in-.text gap-chained caves).

Runs every cave in both the v1.3.0 baseline patch (from git tag smbw-v1.3.0 or --baseline) and
the current pchtxt applied to the flat 1.2.1 image, from identical register and memory states,
and asserts identical registers, flags (where live), and memory writes upon reaching each hook's
return address.

Also verifies that GapPlacer's long-branch relaxation (inverted conditional branch + `b`) produces
bit-for-bit identical results when forced on all conditional branches.

usage: python tools/test_cave_equivalence.py [--bin <main-1.2.1.bin>] [--new <pchtxt>] [--baseline <pchtxt>]
Requires SMBW_MAIN_BIN (or --bin) and unicorn (development-only dependency).
"""
import argparse
import os
import re
import struct
import subprocess
import sys

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_ALL
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_NZCV,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X29,
    UC_ARM64_REG_X30,
    UC_ARM64_REG_Q0,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_zoom_v2 as gen

# Build ordered lists of GPR and SIMD register constants
GPRS = [(f'x{i}', UC_ARM64_REG_X0 + i) for i in range(29)] + [
    ('x29', UC_ARM64_REG_X29),
    ('x30', UC_ARM64_REG_X30),
    ('sp', UC_ARM64_REG_SP),
]
QREGS = [(f'q{i}', UC_ARM64_REG_Q0 + i) for i in range(32)]

STACK_BASE = 0x10000000
STACK_SIZE = 0x10000
STACK_SP = 0x10008000

HEAP_BASE = 0x20000000
HEAP_SIZE = 0x10000
CTRL_ADDR = 0x20001000      # x19: camera controller
SUBJ_ADDR = 0x20002000      # x20: camera subject
SINGLETON_ADDR = 0x20003000 # *(0x037B2128)
TABLE_OBJ_ADDR = 0x20004000 # *(singleton + 0x50)
PTR_ARR_ADDR = 0x20004100   # *(table_obj + 0x08)
AREA_REC_ADDR = 0x20005000  # area record
LOADER_OBJ_ADDR = 0x20006000 # x26 for loader
BOX_SRC_ADDR = 0x20007000   # x8 for Cave K

BSS_PAGE = 0x037D1000
SINGLETON_PTR_PAGE = 0x037B2000
SINGLETON_PTR_ADDR = 0x037B2128


def f32(v):
    return struct.unpack('<I', struct.pack('<f', v))[0]


def u32_to_f(w):
    return struct.unpack('<f', struct.pack('<I', w & 0xFFFFFFFF))[0]


def parse_pchtxt_text(text):
    enabled = text.split('@enabled', 1)[1].split('@stop', 1)[0]
    writes = []
    for line in enabled.splitlines():
        m = re.match(r'^([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})$', line.strip())
        if m:
            addr = int(m.group(1), 16)
            word = struct.unpack('<I', bytes.fromhex(m.group(2)))[0]
            writes.append((addr, word))
    return writes


def load_baseline_text(repo_root, baseline_path=None):
    if baseline_path:
        return open(baseline_path, encoding='utf-8').read()
    rel = 'super-mario-bros-wonder/mod/Native 4x3 Aspect Ratio/exefs/1.2.1.pchtxt'
    r = subprocess.run(
        ['git', 'show', f'smbw-v1.3.0:{rel}'],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding='utf-8',
    )
    if r.returncode != 0:
        sys.exit(f'failed to load baseline from git tag smbw-v1.3.0: {r.stderr.strip()}')
    return r.stdout


class Runner:
    """Reusable Unicorn ARM64 instance with a patched image loaded."""

    def __init__(self, base_img, patch_writes):
        img = bytearray(base_img)
        for addr, word in patch_writes:
            struct.pack_into('<I', img, addr, word)
        img_size = (len(img) + 0xFFF) & ~0xFFF
        self.mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.mu.mem_map(0, img_size, UC_PROT_ALL)
        self.mu.mem_write(0, bytes(img))
        self.mu.mem_map(STACK_BASE, STACK_SIZE, UC_PROT_ALL)
        self.mu.mem_map(HEAP_BASE, HEAP_SIZE, UC_PROT_ALL)
        self.orig_bss_page = bytes(img[BSS_PAGE:BSS_PAGE + 0x1000])
        self.orig_sing_page = bytes(img[SINGLETON_PTR_PAGE:SINGLETON_PTR_PAGE + 0x1000])
        self.zero_stack = b'\x00' * STACK_SIZE
        self.zero_heap = b'\x00' * HEAP_SIZE

    def run(self, start_pc, end_pc, regs=None, fpregs=None, mem=None, nzcv=0):
        mu = self.mu
        # Enable FP/SIMD
        mu.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
        # Reset writable memory regions
        mu.mem_write(BSS_PAGE, self.orig_bss_page)
        mu.mem_write(SINGLETON_PTR_PAGE, self.orig_sing_page)
        mu.mem_write(STACK_BASE, self.zero_stack)
        mu.mem_write(HEAP_BASE, self.zero_heap)
        # Initialize registers to deterministic sentinels so any unintended clobber stands out
        for idx, (_, rid) in enumerate(GPRS):
            if rid == UC_ARM64_REG_SP:
                mu.reg_write(rid, STACK_SP)
            else:
                mu.reg_write(rid, 0xA500000000000000 | (idx << 8) | idx)
        for idx, (_, rid) in enumerate(QREGS):
            mu.reg_write(rid, (0x5A000000 + idx))
        mu.reg_write(UC_ARM64_REG_NZCV, nzcv)

        if regs:
            for k, v in regs.items():
                rid = dict(GPRS)[k]
                mu.reg_write(rid, v)
        if fpregs:
            for k, v in fpregs.items():
                # k is e.g. 's0' or 'q0'
                if k.startswith('s'):
                    rid = UC_ARM64_REG_Q0 + int(k[1:])
                    mu.reg_write(rid, f32(v) if isinstance(v, float) else v)
                else:
                    rid = UC_ARM64_REG_Q0 + int(k[1:])
                    mu.reg_write(rid, v)
        if mem:
            for addr, data in mem.items():
                mu.mem_write(addr, data)

        mu.emu_start(start_pc, end_pc, count=4000)
        got_pc = mu.reg_read(UC_ARM64_REG_PC)
        assert got_pc == end_pc, f'did not reach end_pc 0x{end_pc:08X} (stopped at 0x{got_pc:08X})'
        out_gprs = {name: mu.reg_read(rid) for name, rid in GPRS}
        out_qregs = {name: mu.reg_read(rid) for name, rid in QREGS}
        out_nzcv = mu.reg_read(UC_ARM64_REG_NZCV)
        out_bss = bytes(mu.mem_read(BSS_PAGE, 0x1000))
        out_stack = bytes(mu.mem_read(STACK_BASE, STACK_SIZE))
        out_heap = bytes(mu.mem_read(HEAP_BASE, HEAP_SIZE))
        return {
            'gprs': out_gprs,
            'qregs': out_qregs,
            'nzcv': out_nzcv,
            'bss': out_bss,
            'stack': out_stack,
            'heap': out_heap,
        }


def assert_equiv(label, old_res, new_res, ignore_gprs=(), check_nzcv=False):
    diffs = []
    for name, _ in GPRS:
        if name in ignore_gprs:
            continue
        if old_res['gprs'][name] != new_res['gprs'][name]:
            diffs.append(f'{name}: old=0x{old_res["gprs"][name]:016X} new=0x{new_res["gprs"][name]:016X}')
    for name, _ in QREGS:
        if old_res['qregs'][name] != new_res['qregs'][name]:
            diffs.append(f'{name}: old=0x{old_res["qregs"][name]:032X} new=0x{new_res["qregs"][name]:032X}')
    if check_nzcv and old_res['nzcv'] != new_res['nzcv']:
        diffs.append(f'NZCV: old=0x{old_res["nzcv"]:08X} new=0x{new_res["nzcv"]:08X}')
    for region in ('bss', 'stack', 'heap'):
        if old_res[region] != new_res[region]:
            o, n = old_res[region], new_res[region]
            for off in range(0, len(o), 4):
                if o[off:off + 4] != n[off:off + 4]:
                    diffs.append(f'{region}+0x{off:X}: old={o[off:off+4].hex()} new={n[off:off+4].hex()}')
                    break
    if diffs:
        raise AssertionError(f'[{label}] mismatch:\n  ' + '\n  '.join(diffs))


def make_area_mem(area_hash, min_x, max_x, *, area_idx=2, table_count=5,
                  null_singleton=False, null_table=False,
                  side_lock=0, lock_x=0.0, fixed_x=0.0, prev_g=15.75, fight_zoom=1.0):
    mem = {}
    mem[SINGLETON_PTR_ADDR] = struct.pack('<Q', 0 if null_singleton else SINGLETON_ADDR)
    if not null_singleton:
        mem[SINGLETON_ADDR + 0x50] = struct.pack('<Q', 0 if null_table else TABLE_OBJ_ADDR)
    if not null_table:
        mem[TABLE_OBJ_ADDR + 0x00] = struct.pack('<I', table_count)
        mem[TABLE_OBJ_ADDR + 0x08] = struct.pack('<Q', PTR_ARR_ADDR)
        if area_idx >= 0:
            mem[PTR_ARR_ADDR + 8 * area_idx] = struct.pack('<Q', AREA_REC_ADDR)
    mem[AREA_REC_ADDR + 0x90] = struct.pack('<I', area_hash)
    mem[AREA_REC_ADDR + 0x94] = struct.pack('<f', min_x)
    mem[AREA_REC_ADDR + 0xA0] = struct.pack('<f', max_x)
    mem[CTRL_ADDR + 0x10A] = struct.pack('<b', area_idx)
    mem[CTRL_ADDR + 0x29] = struct.pack('<B', side_lock)
    mem[CTRL_ADDR + 0x1A0] = struct.pack('<f', lock_x)
    mem[SUBJ_ADDR + 0x194] = struct.pack('<f', fixed_x)
    mem[SUBJ_ADDR + 0x1F4] = struct.pack('<f', fight_zoom)
    mem[BSS_PAGE + 0xF00] = struct.pack('<f', prev_g)
    return mem


def run_all_tests(old_runner, new_runner, tag='v1.3.1'):
    passed = 0

    def check(name, start_pc, end_pc, regs=None, fpregs=None, mem=None, nzcv=0,
              ignore_gprs=(), check_nzcv=False, extra_assert=None):
        nonlocal passed
        r_old = old_runner.run(start_pc, end_pc, regs=regs, fpregs=fpregs, mem=mem, nzcv=nzcv)
        r_new = new_runner.run(start_pc, end_pc, regs=regs, fpregs=fpregs, mem=mem, nzcv=nzcv)
        assert_equiv(f'{tag}:{name}', r_old, r_new, ignore_gprs=ignore_gprs, check_nzcv=check_nzcv)
        if extra_assert:
            extra_assert(r_new)
        passed += 1

    # 1. Loader cave: direct hook (NZCV preserved) + full surrounding block 0x00136A60..0x00136A94
    for flags in (0x00000000, 0x60000000, 0x80000000, 0xF0000000):
        check(f'loader_direct_nzcv_{flags:08X}', 0x00136A80, 0x00136A84,
              nzcv=flags, check_nzcv=True,
              extra_assert=lambda r: _assert_eq(r['qregs']['q0'] & 0xFFFFFFFF, gen.LOADER_W169_BITS))
    for label, width, exp_w in [('one_screen_27.5', 27.5, u32_to_f(gen.LOADER_W169_BITS)),
                                ('wide_80.0', 80.0, 80.0),
                                ('narrow_20.0', 20.0, 20.0)]:
        mem = {
            LOADER_OBJ_ADDR + 0x00: struct.pack('<ff', 50.0, 10.0),
            LOADER_OBJ_ADDR + 0x18: struct.pack('<ff', width, 15.5),
        }
        check(f'loader_full_{label}', 0x00136A60, 0x00136A94,
              regs={'x26': LOADER_OBJ_ADDR, 'x8': f32(-27.5)},
              mem=mem, check_nzcv=True,
              extra_assert=lambda r, ew=exp_w: _assert_close(u32_to_f(r['qregs']['q1']), ew, 1e-4))

    # 2. Cave A: every BOSS entry
    for h, g, dl in gen.BOSS:
        mem = make_area_mem(h, 0.0, 35.0)
        check(f'A_boss_{h}', 0x006C66DC, 0x006C66E0,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              fpregs={'s1': 12.0, 's3': 14.0, 's4': 8.0, 's7': 25.0},
              mem=mem,
              extra_assert=lambda r, eg=g, ed=dl: (
                  _assert_eq(struct.unpack_from('<I', r['bss'], 0xF00)[0], f32(eg)),
                  _assert_eq(struct.unpack_from('<I', r['bss'], 0xF18)[0], f32(ed)),
              ))

    # 3. Cave A: non-table areas (width < 60, width == 60, width > 60) + null/missing record fallbacks
    for label, w_span, exp_g, exp_d in [
        ('small_27.5', 27.5, gen.G_SMALL, gen.D_SMALL),
        ('small_59.9', 59.9, gen.G_SMALL, gen.D_SMALL),
        ('large_60.0', 60.0, gen.G_LARGE, gen.D_LARGE),
        ('large_200.0', 200.0, gen.G_LARGE, gen.D_LARGE),
    ]:
        mem = make_area_mem(123456789, 10.0, 10.0 + w_span)
        check(f'A_nontab_{label}', 0x006C66DC, 0x006C66E0,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              fpregs={'s1': 50.0, 's3': 52.0, 's4': 7.75, 's7': 30.0},
              mem=mem,
              extra_assert=lambda r, eg=exp_g, ed=exp_d: (
                  _assert_eq(struct.unpack_from('<I', r['bss'], 0xF00)[0], f32(eg)),
                  _assert_eq(struct.unpack_from('<I', r['bss'], 0xF18)[0], f32(ed)),
              ))

    for label, kw in [
        ('null_singleton', {'null_singleton': True}),
        ('null_table', {'null_table': True}),
        ('zero_count', {'table_count': 0}),
        ('neg_idx', {'area_idx': -1}),
    ]:
        mem = make_area_mem(gen.BOSS[0][0], 0.0, 200.0, **kw)
        check(f'A_fallback_{label}', 0x006C66DC, 0x006C66E0,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              fpregs={'s1': 50.0, 's3': 52.0, 's4': 7.75, 's7': 30.0},
              mem=mem)

    # 4. Cave A -> A_HELPER (Course290_Main fixed-X 100..112 lerp) and B290 (side lock on/off, lock X around 400)
    for fx in (50.0, 99.5, 100.0, 103.0, 106.0, 111.5, 112.0, 150.0):
        mem = make_area_mem(gen.A_HASH_290, 0.0, 470.0, side_lock=0, lock_x=447.0, fixed_x=fx)
        check(f'A_290_fist_fx_{fx}', 0x006C66DC, 0x006C66E0,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              fpregs={'s1': 50.0, 's3': 52.0, 's4': 7.75, 's7': 30.0},
              mem=mem)

    for lock_on in (0, 1):
        for lx in (399.9, 400.0, 447.0):
            for prev_g in (15.5, 15.75, 18.0, 20.65, 20.6666667):
                mem = make_area_mem(gen.A_HASH_290, 0.0, 470.0,
                                    side_lock=lock_on, lock_x=lx, fixed_x=105.0, prev_g=prev_g)
                check(f'A_B290_lock{lock_on}_lx{lx}_pg{prev_g}', 0x006C66DC, 0x006C66E0,
                      regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
                      fpregs={'s1': 440.0, 's3': 450.0, 's4': 10.9, 's7': 91.0},
                      mem=mem)

    # 5. Cave B (view height base)
    for g in (0.0, 15.5, 15.75, 20.6666667, 21.0):
        check(f'B_G_{g}', 0x002E2B30, 0x002E2B34,
              mem={BSS_PAGE + 0xF00: struct.pack('<f', g)})

    # 6. Caves D and E (pipe display box update & initialiser)
    for cname, haddr, raddr in (('D', 0x00833B00, 0x00833B04), ('E', 0x005E428C, 0x005E4290)):
        for g in (0.0, 15.5, 15.75, 20.6666667, 21.0):
            # Pack (minX, minY) in x8 and (maxX, maxY) in x9 on stack [sp+8]
            x8_in = f32(-10.0) | (f32(-5.5) << 32)
            x9_in = f32(10.0) | (f32(15.5) << 32)
            mem = {
                BSS_PAGE + 0xF00: struct.pack('<f', g),
                STACK_SP + 8: struct.pack('<QQ', x8_in, x9_in),
            }
            check(f'{cname}_G_{g}', haddr, raddr, mem=mem)

    # 7. Caves F1 and F2 (controller view half-extents)
    for g in (0.0, 15.5, 15.75, 20.6666667, 21.0):
        check(f'F1_G_{g}', 0x006C6358, 0x006C635C,
              mem={BSS_PAGE + 0xF00: struct.pack('<f', g)})
        check(f'F2_G_{g}', 0x006C6364, 0x006C6368,
              regs={'x9': 0x02AEE000},
              fpregs={'s9': max(15.5, g)})

    # 8. Cave G & G_HELPER (autoscroll hold counter, jump, controller mismatch, every TABLE_ENDS entry)
    def run_g(name, area_hash, fixed_x, prev_fx, hold, offset, focus_x, delta=gen.D_LARGE,
              ctrl_match=True, uses_helper=False):
        mem = {
            BSS_PAGE + 0xF04: struct.pack('<I', area_hash),
            BSS_PAGE + 0xF18: struct.pack('<f', delta),
            BSS_PAGE + 0xF20: struct.pack('<Q', CTRL_ADDR if ctrl_match else CTRL_ADDR + 0x100),
            BSS_PAGE + 0xF30: struct.pack('<f', prev_fx),
            BSS_PAGE + 0xF34: struct.pack('<I', hold),
            BSS_PAGE + 0xF38: struct.pack('<f', offset),
            CTRL_ADDR + 0x130: struct.pack('<f', focus_x),
            SUBJ_ADDR + 0x194: struct.pack('<fff', fixed_x, 12.5, -3.0),
        }
        # On the G_HELPER path, dead scratch x9 (bit 32 matched flag in v1.3.0) and x10 (table ptr in
        # v1.3.0 vs hash literal in v1.3.1) differ; w9, x17, s0, s31, all FP regs and memory match.
        ign = ('x9', 'x10') if uses_helper else ()
        check(f'G_{name}', 0x006C6FD0, 0x006C6FE8,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              mem=mem, ignore_gprs=ign,
              extra_assert=(lambda r, ah=area_hash: _assert_eq(r['gprs']['x9'] & 0xFFFFFFFF, ah)) if uses_helper else None)

    # Hold counter states before/after 2 s (120 frames)
    run_g('moving', 99999, 100.05, 100.0, 40, 1.5, 105.0)
    run_g('jump_gt_1', 99999, 102.0, 100.0, 0, 2.0, 105.0)
    run_g('diff_ctrl', 99999, 100.0, 100.0, 0, 2.0, 105.0, ctrl_match=False)
    run_g('still_hold_120', 99999, 100.001, 100.0, 120, 0.5, 105.0)
    run_g('still_hold_2', 99999, 100.0, 100.0, 2, 0.5, 105.0)
    run_g('still_hold_1_to_0_unlisted', 99999, 100.0, 100.0, 1, 0.5, 105.0, uses_helper=True)
    run_g('still_hold_0_unlisted_ease_right', 99999, 100.0, 100.0, 0, 0.5, 110.0, uses_helper=True)
    run_g('still_hold_0_unlisted_ease_left', 99999, 100.0, 100.0, 0, 3.0, 95.0, uses_helper=True)
    run_g('still_hold_0_hash_zero', 0, 100.0, 100.0, 0, 0.0, 103.0, uses_helper=True)

    # Every AUTOSCROLL_ENDS entry: exact end, within 0.04, outside 0.06, and far mid-scroll pause
    for ah, key in gen.AUTOSCROLL_ENDS:
        delta = gen.D_LARGE
        fx_exact = key - delta
        for lbl, diff in [('exact', 0.0), ('near_pos', 0.04), ('near_neg', -0.04),
                          ('out_pos', 0.06), ('out_neg', -0.06), ('mid_pause', -40.0)]:
            fx = fx_exact + diff
            run_g(f'ends_{ah}_{lbl}', ah, fx, fx, 0, 1.0, fx + 6.0, delta=delta, uses_helper=True)

    # 9. Cave H (StopScroll side-lock clamp both sides + delta 0)
    for delta in (0.0, gen.D_LARGE, gen.D_SMALL):
        for norm_x in (90.0, 96.0, 100.0, 102.0, 110.0):
            mem = {
                BSS_PAGE + 0xF18: struct.pack('<f', delta),
                CTRL_ADDR + 0x1A0: struct.pack('<f', 100.0),
            }
            check(f'H_d{delta:.2f}_nx{norm_x}', 0x006C7BEC, 0x006C6AE0,
                  regs={'x19': CTRL_ADDR},
                  fpregs={'s13': norm_x},
                  mem=mem)

    # 10. Cave Y and Y290 (Course152_Sub4 cutscene vs fight, Course290_Main lock & zoom bounds, other hash)
    for h, g, s4, lock_on, z in [
        (gen.Y_HASH, 20.6666667, 10.333333, 0, 1.0),     # Course152_Sub4 cutscene (stock half-h 7.75 < 8.5)
        (gen.Y_HASH, 20.6666667, 11.666667, 0, 1.0),     # Course152_Sub4 fight (stock half-h 8.75 >= 8.5 -> pin)
        (gen.A_HASH_290, 20.6666667, 14.3, 0, 1.3871),   # Course290_Main lock off
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.379),    # Course290_Main zoom below 1.38
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.380),    # Course290_Main zoom == 1.38 -> pin 66.25
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.3871),   # Course290_Main fight zoom -> pin 66.25
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.395),    # Course290_Main zoom == 1.395 -> pin 66.25
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.396),    # Course290_Main zoom above 1.395
        (gen.A_HASH_290, 20.6666667, 14.3, 1, 1.500),    # Course290_Main step-change demo zoom
        (123456789, 15.75, 7.875, 1, 1.3871),            # Unrelated area hash
    ]:
        mem = {
            BSS_PAGE + 0xF00: struct.pack('<f', g),
            BSS_PAGE + 0xF04: struct.pack('<I', h),
            CTRL_ADDR + 0x29: struct.pack('<B', lock_on),
            SUBJ_ADDR + 0x1F4: struct.pack('<f', z),
            STACK_SP + 0x68: struct.pack('<f', 42.5),
        }
        check(f'Y_h{h}_s4{s4:.2f}_l{lock_on}_z{z}', 0x006C66E8, 0x006C66EC,
              regs={'x19': CTRL_ADDR, 'x20': SUBJ_ADDR},
              fpregs={'s0': 6.17, 's2': 8.58, 's4': s4},
              mem=mem)

    # 11. Cave K (Course152_Sub4 vs Course290_Main vs other hash)
    for h in (gen.K_HASH, gen.A_HASH_290, 0, 123456789):
        x8_in = f32(-12.5) | (f32(-8.417) << 32)
        x9_in = f32(18.6) | (f32(14.917) << 32)
        mem = {
            BSS_PAGE + 0xF04: struct.pack('<I', h),
            BOX_SRC_ADDR + 0x50: struct.pack('<QQ', x8_in, x9_in),
        }
        check(f'K_h{h}', 0x01781B70, 0x01781B74,
              regs={'x8': BOX_SRC_ADDR},
              mem=mem)

    return passed


def _assert_eq(a, b):
    assert a == b, f'{a:#x} != {b:#x}'


def _assert_close(a, b, tol):
    assert abs(a - b) <= tol, f'{a} != {b} (tol {tol})'


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.abspath(os.path.join(here, '..', '..'))
    default_new = os.path.join(here, '..', 'mod', 'Native 4x3 Aspect Ratio', 'exefs', '1.2.1.pchtxt')

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--bin', dest='bin_path', default=None, help='Flat 1.2.1 image (default: SMBW_MAIN_BIN)')
    ap.add_argument('--new', dest='new_path', default=default_new, help='New pchtxt to verify')
    ap.add_argument('--baseline', dest='baseline_path', default=None, help='v1.3.0 baseline pchtxt (default: git smbw-v1.3.0)')
    args = ap.parse_args(argv)

    bin_path = args.bin_path or os.environ.get('SMBW_MAIN_BIN')
    if not bin_path:
        sys.exit('set SMBW_MAIN_BIN or pass --bin <main-1.2.1.bin>')

    base_img = open(bin_path, 'rb').read()
    old_writes = parse_pchtxt_text(load_baseline_text(repo_root, args.baseline_path))
    new_writes = parse_pchtxt_text(open(args.new_path, encoding='utf-8').read())

    old_runner = Runner(base_img, old_writes)
    new_runner = Runner(base_img, new_writes)
    n_shipped = run_all_tests(old_runner, new_runner, tag='shipped')
    print(f'Shipped v1.3.1 vs v1.3.0 equivalence: {n_shipped}/{n_shipped} test cases PASSED')

    # Also test GapPlacer's inverted long-branch relaxation by forcing EVERY CondBranch long
    caves, literals, hooks = gen.build_caves(base_img[:gen.TEXT_END])
    flat_items = [it for _, citems in caves for it in citems]
    all_cond_idxs = [i for i, it in enumerate(flat_items) if isinstance(it, gen.CondBranch)]
    placer = gen.GapPlacer(base_img[:gen.TEXT_END])
    long_res = placer.place(caves, literals, hooks, force_long=all_cond_idxs)
    ro_writes = [(a, w) for a, w in new_writes if a >= 0x02139000]
    long_runner = Runner(base_img, ro_writes + long_res['words'])
    n_long = run_all_tests(old_runner, long_runner, tag='force_long')
    print(f'Forced long-branch ({long_res["long_branches"]} inverted branches) equivalence: '
          f'{n_long}/{n_long} test cases PASSED')

    print(f'\ntest_cave_equivalence: OK ({n_shipped + n_long} total cases passed, 0 failures)')


if __name__ == '__main__':
    main()
