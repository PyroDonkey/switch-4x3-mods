"""Per-area view zoom for the 4:3 SMBW mod (v2): small rooms stay at the stock 15.5, wide world areas use 15.75
(G_LARGE; 17 was tried and reverted), boss arenas use their own table value, and everything that depends on the base
follows it.

All addresses are flat-image offsets (== pchtxt addresses with offset_shift 0x100) for 1.2.1.

Mailbox words in the zero tail of .bss (last used byte of the image is 0x37D182C):
  0x037D1F00  effective base view height G for the current area (>= 15.5)
  0x037D1F04  current area RootAreaHash (0 if none)
  0x037D1F10  box-cave marker (update)       0x037D1F14  box-cave marker (initialiser)
  0x037D1F18  reach-rule delta bits           0x037D1F1C  measured area width (debug)
  0x037D1F20  camera controller pointer (debug, x19)   0x037D1F28  camera subject pointer (debug, x20)

cave A  @0x02138800  hooked at 0x006C66DC (camera controller clamp block, x19 = controller): finds the current area record
        (table *(*0x37B2128+0x50), signed byte x19+0x10A), reads the area hash (+0x90) and bounds (+0x94 min x, +0xA0 max x),
        picks (G, delta) from the boss table, else from the width rule (width < 60 -> small room: 15.5 / 3.4444, else
        15.75 / 3.2778), stores G, delta and area hash, then runs the original instruction and the 16:9 reach rule with that delta.
cave B  @0x02138900  hooked at 0x002E2B30 (view height): s1 = max(15.5, G).
cave D/E             pipe display-box scaling k = 15.5 / G.
cave F1/F2 @0x02138D00/0x02138D20  hooked at 0x006C6358/0x006C6364 (controller view half-extents): height base s9 =
        max(15.5, G); width base = [0x2AEE9E8] * s9 / 15.5.
cave Y  @0x02138D40  hooked at 0x006C66E8 (controller Y limits): in Course152_Sub4 only, the limits use the stock
        half-height (x 15.5 / G), so the camera centre matches stock (3.25) and pins during the fight zoom.
cave K  @0x02138D88  hooked at 0x01781B70 (GetCameraBoundBox2f): in Course152_Sub4 only, replaces minY/maxY with
        stock -5.50 / 12.00 so Bowser Jr.'s swim AI navigation targets points above the floor and never corners.
cave G  @0x02138A00  hooked at 0x006C6FD0 (fixed-position camera target, written only by SetAutoScrollPos): X = fixed X +
        eased offset; the offset is 0 while fixed X moves (autoscroll, stock behaviour) and clamp(focus X - fixed X -
        delta, +/- delta) + delta once the scroll has stopped for 2 s. StopScroll-locked rooms go through cave H, not here.
        Replaces the old 006C6FD0-006C6FE4 lines (X = focus X unclamped), which let the player outrun autoscrolls.
  0x037D1F30  previous fixed X    0x037D1F34  autoscroll hold counter    0x037D1F38  current camera offset
cave H  @0x02138F00  hooked at 0x006C7BEC (side-lock X override, controller+0x29): X = locked X + clamp(normal X -
        locked X, +/- delta) instead of the locked X.
"""
import os, struct, sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

# Flat 1.2.1 image from nso_to_bin.py; game files stay outside the repo.
IMG = os.environ.get('SMBW_MAIN_BIN') or sys.exit('set SMBW_MAIN_BIN to the flat 1.2.1 image (nso_to_bin.py output)')
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
img = open(IMG, 'rb').read(0x2138650)
BSS = 0x37D1000
SLOT = 0x37D1F00
THRESH = 60.0
G_LARGE, D_LARGE = 15.75, (27.5556 - 15.75 * 4.0 / 3.0) / 2.0
G_SMALL, D_SMALL = 15.5, 3.4444444
# Boss arenas and fixed rooms: (RootAreaHash, base view height G, reach delta). G = 20.6667 shows the full 16:9 width (27.56) at 4:3;
# with delta 0 the StopScroll-locked camera (cave H) stays exactly where the game locks it, like stock. Course152_Sub4
# also has the game's own zoom signal (17.5 blocks), which multiplies the base, so 20.6667 also gives the stock zoomed
# width. The delta must never exceed (27.5556 - G*4/3)/2, or cave H would pan the view past the 16:9 frame.
BOSS = [(607466214, 21.0, 0.0),                 # Course150_Sub4 Pipe-Rock Plateau Palace (user-confirmed at stock lock)
        (101336182, 20.6666667, 0.0),           # Course151_Sub2
        (1778226157, 20.6666667, 0.0),          # Course152_Sub4
        (1019598315, 20.6666667, 0.0),          # Course153_Sub3
        (1607468536, 20.6666667, 0.0),          # Course411_Course Break Time! Wonder Token Tunes
        (3684305666, 20.6666667, 0.0),          # Course415_Course Break Time! Bouncy Tunes (framing approved)
        (2579434623, 20.6666667, 0.0),          # Course417_Course Break Time! Trottin' Piranha Plants (framing approved)
        (177084102, 20.6666667, 0.0),           # Course403_Course Break Time! Zip-Go-Round (awaiting play-test)
        (3214359175, 20.6666667, 0.0),          # Course008_Sub2 Angry Spikes Sinkin' Pipes (Wonder area)
        (2214662437, 20.6666667, 0.0),          # Course400_Course Break Time! Pop Up, Hoppo! (awaiting play-test)
        (1219170747, 20.6666667, 0.0),          # Course401
        (1474562704, 18.5, 0.0),                 # Course408
        (1725897490, 20.6666667, 0.0),          # Course404_Main
        (2395215932, 20.6666667, 0.0)]          # Course407
for _h, _g, _d in BOSS + [(0, G_LARGE, D_LARGE), (0, G_SMALL, D_SMALL)]:
    assert _d <= max(0.0, (27.5556 - _g * 4.0 / 3.0) / 2.0) + 1e-4, (_h, _g, _d)

# Autoscroll end stops: (RootAreaHash, end key). Key = rail final point X + 16:9 view half-width (27.5556 / 2).
# Only areas with intermediate pauses >= 120 frames are included. Terminated by hash 0.
AUTOSCROLL_ENDS = [
    (885847797, 247.25 + 27.5556 / 2),         # Course002_Main (002_歌って踊って パックンマーチ_Main)
    (2740185052, 693.00 + 27.5556 / 2),        # Course022_Main (022_氷つるつる ズンドコの谷_Main)
    (3839196513, 203.25 + 27.5556 / 2),        # Course062_Sub1 (062_ロングキラー スクランブル_Sub1（メインルート後半）)
    (4167497323, 18.50 + 27.5556 / 2),         # Course102_Main (102_マグマノ樹海の飛行戦艦_Main（スタートエリア）)
    (2931365200, 371.00 + 27.5556 / 2),        # Course290_Main (290_最後の戦い！ワガハイ・オン・ステージ_Main)
    (3856421716, 536.25 + 27.5556 / 2),        # Course857_Main (857_チャンピオンシップ みんなでつなぐマーチング_Main)
]


def f32(x): return struct.unpack('<I', struct.pack('<f', x))[0]
def b_(pc, t): return 0x14000000 | (((t - pc) >> 2) & 0x3FFFFFF)
def adrp(dst, pc, t):
    imm = ((t & ~0xFFF) - (pc & ~0xFFF)) >> 12
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | dst
def adr(dst, pc, t):
    imm = t - pc
    return 0x10000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | dst
def ldr_x(rt, rn, off): return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt
def ldr_w(rt, rn, off): return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt
def str_w(rt, rn, off): return 0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt
def str_x(rt, rn, off): return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt
def ldr_s(rt, rn, off): return 0xBD400000 | ((off // 4) << 10) | (rn << 5) | rt
def str_s(rt, rn, off): return 0xBD000000 | ((off // 4) << 10) | (rn << 5) | rt
def ldr_s_lit(rt, pc, t): return 0x1C000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | rt
def ldr_w_lit(rt, pc, t): return 0x18000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | rt
def ldrb_w(rt, rn, off): return 0x39400000 | (off << 10) | (rn << 5) | rt
def ldrsb_x(rt, rn, off): return 0x39800000 | (off << 10) | (rn << 5) | rt
def ldr_x_lsl3(rt, rn, rm): return 0xF8607800 | (rm << 16) | (rn << 5) | rt
def cbz_x(rt, pc, t): return 0xB4000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | rt
def cbz_w(rt, pc, t): return 0x34000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | rt
def tbz(rt, bit, pc, t):
    imm14 = ((t - pc) >> 2) & 0x3FFF
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1F
    return 0x36000000 | (b5 << 31) | (b40 << 19) | (imm14 << 5) | rt
def orr_x_bit32(dst, rn): return 0xB2600000 | (rn << 5) | dst
def bcond(c, pc, t): return 0x54000000 | ((((t - pc) >> 2) & 0x7FFFF) << 5) | c
EQ, NE, MI, GE, GT, LE = 0, 1, 4, 10, 12, 13
def cmn_x1(rn): return 0xB100041F | (rn << 5)
def cmp_w(rn, rm): return 0x6B00001F | (rm << 16) | (rn << 5)
def cmp_x(rn, rm): return 0xEB00001F | (rm << 16) | (rn << 5)
def add_x_imm(dst, rn, imm): return 0x91000000 | (imm << 10) | (rn << 5) | dst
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
def movz_w(dst, imm): return 0x52800000 | (imm << 5) | dst
def sub_w_imm(dst, rn, imm): return 0x51000000 | (imm << 10) | (rn << 5) | dst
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

words = []        # (address, word)


def emit(base, seq):
    for i, fn in enumerate(seq):
        words.append((base + 4 * i, fn(base + 4 * i)))
    return base + 4 * len(seq)


def pre_labels(base, items, ldict):
    pc = base
    for it in items:
        if isinstance(it, str):
            ldict[it] = pc
        else:
            pc += 4


def assemble(base, items, ldict=None):
    """items: label strings or lambdas pc -> word (labels resolved through ldict, default glab)."""
    if ldict is None:
        ldict = glab
    pre_labels(base, items, ldict)
    seq = [it for it in items if not isinstance(it, str)]
    return emit(base, seq)




# ------------------------------------------------------------------ cave A
A = 0x2138800
N_CODE = 56
DATA = A + 4 * N_CODE                      # literals follow the code
L_THR, L_G17, L_D17, L_G155, L_D155 = DATA, DATA + 4, DATA + 8, DATA + 12, DATA + 16
TABLE = 0x2138E00                          # area table (hash, G, delta) in free cave space, up to 0x2138F00
lab = {}
seq_a = [
    lambda pc: STR_X15_PUSH,                                             # 0
    lambda pc: adrp(17, pc, BSS),                                        # 1  init mailbox
    lambda pc: str_w(31, 17, 0xF04),                                     # 2  0x037D1F04 = 0 (no area hash yet, wzr=31)
    lambda pc: adrp(16, pc, 0x37B2000),                                  # 3
    lambda pc: ldr_x(16, 16, 0x128),                                     # 4
    lambda pc: cbz_x(16, pc, lab['small']),                              # 5
    lambda pc: ldr_x(16, 16, 0x50),                                      # 6
    lambda pc: cbz_x(16, pc, lab['small']),                              # 7
    lambda pc: ldr_w(17, 16, 0),                                         # 8
    lambda pc: cbz_w(17, pc, lab['small']),                              # 9
    lambda pc: ldrsb_x(17, 19, 0x10A),                                   # 10
    lambda pc: cmn_x1(17),                                               # 11
    lambda pc: bcond(EQ, pc, lab['small']),                              # 12
    lambda pc: ldr_x(16, 16, 8),                                         # 13
    lambda pc: ldr_x_lsl3(16, 16, 17),                                   # 14  x16 = area record
    lambda pc: ldr_w(15, 16, 0x90),                                      # 15  w15 = area hash
    lambda pc: ldr_s(16, 16, 0x94),                                      # 16  s16 = min x
    lambda pc: ldr_s(31, 16, 0xA0),                                      # 17  s31 = max x
    lambda pc: fsub_s(31, 31, 16),                                       # 18  s31 = width
    lambda pc: adrp(17, pc, BSS),                                        # 19
    lambda pc: str_s(31, 17, 0xF1C),                                     # 20  marker: width
    lambda pc: str_w(15, 17, 0xF04),                                     # 21  mailbox 0x037D1F04 = current area hash!
    lambda pc: adr(16, pc, TABLE),                                       # 22  x16 = boss table
    lambda pc: ldr_w(17, 16, 0),                                         # 23  LOOP
    lambda pc: cbz_w(17, pc, lab['notab']),                              # 24
    lambda pc: cmp_w(17, 15),                                            # 25
    lambda pc: bcond(EQ, pc, lab['found']),                              # 26
    lambda pc: add_x_imm(16, 16, 12),                                    # 27
    lambda pc: b_(pc, lab['loop']),                                      # 28
    lambda pc: ldr_w(15, 16, 4),                                         # 29  FOUND: G bits
    lambda pc: ldr_w(17, 16, 8),                                         # 30  delta bits
    lambda pc: b_(pc, lab['store']),                                     # 31
    lambda pc: ldr_s_lit(16, pc, L_THR),                                 # 32  NOTAB
    lambda pc: fcmp_s(31, 16),                                           # 33
    lambda pc: bcond(MI, pc, lab['small']),                              # 34
    lambda pc: ldr_w_lit(15, pc, L_G17),                                 # 35  large world area
    lambda pc: ldr_w_lit(17, pc, L_D17),                                 # 36
    lambda pc: b_(pc, ahlab['entry']),                                   # 37
    lambda pc: ldr_w_lit(15, pc, L_G155),                                # 38  SMALL room (or no area record)
    lambda pc: ldr_w_lit(17, pc, L_D155),                                # 39
    lambda pc: adrp(16, pc, BSS),                                        # 40  STORE
    lambda pc: str_w(15, 16, 0xF00),                                     # 41
    lambda pc: str_w(17, 16, 0xF18),                                     # 42
    lambda pc: str_x(19, 16, 0xF20),                                     # 43  debug: camera controller
    lambda pc: str_x(20, 16, 0xF28),                                     # 44  debug: camera subject
    lambda pc: struct.unpack_from('<I', img, 0x6C66DC)[0],               # 45  original: fsub s2, s7, s4
    lambda pc: fadd_s(7, 1, 3),                                          # 46
    lambda pc: FMOV_05(31),                                              # 47
    lambda pc: fmul_s(7, 7, 31),                                         # 48  s7 = centre
    lambda pc: fmov_s_w(31, 17),                                         # 49  s31 = delta
    lambda pc: fsub_s(16, 7, 31),                                        # 50
    lambda pc: fmin_s(1, 1, 16),                                         # 51
    lambda pc: fadd_s(16, 7, 31),                                        # 52
    lambda pc: fmax_s(3, 3, 16),                                         # 53
    lambda pc: LDR_X15_POP,                                              # 54
    lambda pc: b_(pc, 0x6C66E0),                                         # 55
]
A_HELPER = 0x2138988
A_HASH_290 = 2931365200
G_FIST_290 = 18.5
X0_FIST_290, X1_FIST_290 = 100.0, 112.0
ahlab = {}
A_HELPER_ITEMS = [
    'entry',
    lambda pc: adrp(16, pc, BSS),
    lambda pc: ldr_w(16, 16, 0xF04),                                        # w16 = current area RootAreaHash
    lambda pc: ldr_w_lit(15, pc, ahlab['hash']),                            # w15 = 2931365200
    lambda pc: cmp_w(16, 15),
    lambda pc: ldr_w_lit(15, pc, L_G17),                                    # restore w15 = f32(G_LARGE) (flags preserved)
    lambda pc: bcond(NE, pc, lab['store']),                                 # not Course290_Main -> store (15.75, 3.2778)
    lambda pc: b_(pc, B290),                                                # final boss arena check (cave B290)
    'fist',
    lambda pc: ldr_s(16, 20, 0x194),                                        # s16 = fixed X (subject+0x194)
    lambda pc: ldr_s_lit(31, pc, ahlab['x0']),                              # s31 = 100.0f
    lambda pc: fsub_s(16, 16, 31),                                          # s16 = fixed X - 100.0f
    lambda pc: fmov_imm(31, 0x28),                                          # s31 = 12.0f (112.0 - 100.0)
    lambda pc: fcmp_s(16, 31),
    lambda pc: bcond(GE, pc, lab['store']),                                 # fixed X >= 112.0 -> store (15.75, 3.2778)
    lambda pc: fmov_s_w(31, 31),                                            # s31 = 0.0f (wzr)
    lambda pc: fmax_s(16, 16, 31),                                          # s16 = max(fixed X - 100.0f, 0.0f)
    lambda pc: ldr_s_lit(31, pc, ahlab['slope_g']),                         # s31 = (15.75 - 18.5) / 12.0
    lambda pc: ldr_s_lit(30, pc, ahlab['g_fist']),                          # s30 = 18.5f
    lambda pc: fmadd_s(16, 16, 31, 30),                                     # s16 = G = 17.5 + slope * t
    lambda pc: fmov_w_s(15, 16),                                            # w15 = f32(G)
    lambda pc: ldr_s_lit(31, pc, blab['neg_2_3']),                          # s31 = -2.0 / 3.0
    lambda pc: ldr_s_lit(30, pc, blab['half_16_9']),                        # s30 = 27.5556 / 2.0
    lambda pc: fmadd_s(16, 16, 31, 30),                                     # s16 = delta = half_16_9 + neg_2_3 * G
    lambda pc: fmov_w_s(17, 16),                                            # w17 = f32(delta)
    lambda pc: b_(pc, lab['store']),
    'hash', lambda pc: A_HASH_290,
    'x0', lambda pc: f32(X0_FIST_290),
    'slope_g', lambda pc: f32((G_LARGE - G_FIST_290) / (X1_FIST_290 - X0_FIST_290)),
    'g_fist', lambda pc: f32(G_FIST_290),
]
pre_labels(A_HELPER, A_HELPER_ITEMS, ahlab)

# Cave B290 (0x02138F40, after cave H): Course290_Main final boss arena. The fight is not a separate room: it runs in
# Course290_Main (RootAreaHash 2931365200) around x 447; Course290_Sub is only a reference stage for the boss actor and
# is never the current area. Live probe (2026-11-27): during the fight the controller bounds are the union of the
# course's areas (y 19.5..91), not the arena's CameraAreaSignal, so bounds can't select it; the StopScroll side lock
# (controller+0x29 set, lock X controller+0x1A0 = 447) can: obj15745 is the course's only StopScroll. The game also
# applies its own fight zoom (subject+0x1F4 = 21.5/15.5 with +0x1BE set), which multiplies G, so G = 20.6667 gives the
# stock 16:9 fight width (38.2) at 4:3.
# There G eases from the previous frame's G (mailbox 0xF00) towards 20.6667 (full 16:9 width) by B290_STEP per frame,
# so the zoom-out does not pop, and delta = max(0, 27.5556/2 - G*2/3) reaches 0 (the StopScroll lock at x 447 holds,
# as stock). Otherwise falls through to the opening-zoom code in A_HELPER ('fist'). Uses x15-x17, s16, s30, s31 only.
B290 = 0x2138F40
B290_LOCKX_MIN = 400.0                     # the boss lock is at x 447; demo-camera overrides elsewhere are far left
G_BOSS_290 = 20.6666667
B290_STEP = 0.05                           # G per frame: 15.75 -> 20.6667 in ~98 frames
blab = {}
B290_ITEMS = [
    lambda pc: ldrb_w(16, 19, 0x29),                                        # w16 = side-lock flag
    lambda pc: cbz_w(16, pc, ahlab['fist']),                                # no lock -> opening-zoom code
    lambda pc: ldr_s(16, 19, 0x1A0),                                        # s16 = lock X
    lambda pc: ldr_s_lit(31, pc, blab['lockx']),                            # s31 = 400.0f
    lambda pc: fcmp_s(16, 31),
    lambda pc: bcond(MI, pc, ahlab['fist']),                                # not the boss lock -> opening-zoom code
    lambda pc: adrp(16, pc, BSS),
    lambda pc: ldr_s(16, 16, 0xF00),                                        # s16 = previous frame's G
    lambda pc: ldr_s_lit(31, pc, blab['step']),
    lambda pc: fadd_s(16, 16, 31),                                          # G + step
    lambda pc: ldr_s_lit(31, pc, blab['g_boss']),
    lambda pc: fmin_s(16, 16, 31),                                          # <= 20.6667
    lambda pc: ldr_s_lit(31, pc, L_G17),
    lambda pc: fmax_s(16, 16, 31),                                          # >= 15.75
    lambda pc: fmov_w_s(15, 16),                                            # w15 = f32(G)
    lambda pc: ldr_s_lit(31, pc, blab['neg_2_3']),
    lambda pc: ldr_s_lit(30, pc, blab['half_16_9']),
    lambda pc: fmadd_s(16, 16, 31, 30),                                     # s16 = 13.7778 - G * 2/3
    lambda pc: fmov_s_w(31, 31),                                            # s31 = 0.0f (wzr)
    lambda pc: fmax_s(16, 16, 31),                                          # delta >= 0
    lambda pc: fmov_w_s(17, 16),                                            # w17 = f32(delta)
    lambda pc: b_(pc, lab['store']),
    'lockx', lambda pc: f32(B290_LOCKX_MIN),
    'step', lambda pc: f32(B290_STEP),
    'g_boss', lambda pc: f32(G_BOSS_290),
    'neg_2_3', lambda pc: f32(-2.0 / 3.0),
    'half_16_9', lambda pc: f32(27.5556 / 2.0),
]
pre_labels(B290, B290_ITEMS, blab)

assert len(seq_a) == N_CODE, len(seq_a)
lab.update({'small': A + 4 * 38, 'loop': A + 4 * 23, 'found': A + 4 * 29, 'notab': A + 4 * 32, 'store': A + 4 * 40})
emit(A, seq_a)
words += [(L_THR, f32(THRESH)), (L_G17, f32(G_LARGE)), (L_D17, f32(D_LARGE)), (L_G155, f32(G_SMALL)), (L_D155, f32(D_SMALL))]
assert L_D155 + 4 <= 0x2138900, hex(L_D155)
t = TABLE
for h, g, dl in BOSS:
    words += [(t, h), (t + 4, f32(g)), (t + 8, f32(dl))]
    t += 12
words += [(t, 0), (t + 4, 0), (t + 8, 0)]
t += 12
TABLE_ENDS = t
for ah, aend in AUTOSCROLL_ENDS:
    words += [(t, ah), (t + 4, f32(aend))]
    t += 8
words += [(t, 0), (t + 4, 0)]
t += 8
assert t <= 0x2138F00, hex(t)       # cave H starts at 0x2138F00

# ------------------------------------------------------------------ cave B (view height base)
B = 0x2138900
emit(B, [lambda pc: struct.unpack_from('<I', img, 0x2E2B30)[0],            # fmov s1, #15.5
         lambda pc: adrp(16, pc, BSS), lambda pc: ldr_s(16, 16, 0xF00),
         lambda pc: fmax_s(1, 1, 16), lambda pc: b_(pc, 0x2E2B34)])


# ------------------------------------------------------------------ caves D / E (pipe display box)
def box_cave(base, orig, ret, mark):
    seq = [
        lambda pc: orig,
        lambda pc: adrp(16, pc, BSS),
        lambda pc: ldr_s(16, 16, 0xF00),
        lambda pc: fcmp_zero_s(16),
        lambda pc: bcond(EQ, pc, base + 4 * 23),
        lambda pc: FMOV_155(17),
        lambda pc: fdiv_s(17, 17, 16),                         # s17 = k = 15.5 / G
        lambda pc: str_s(17, 16, mark),
        lambda pc: lsr_x32(10, 8),
        lambda pc: fmov_s_w(19, 10),
        lambda pc: lsr_x32(11, 9),
        lambda pc: fmov_s_w(20, 11),
        lambda pc: fadd_s(21, 19, 20),
        lambda pc: FMOV_05(22),
        lambda pc: fmul_s(21, 21, 22),
        lambda pc: fsub_s(23, 19, 21),
        lambda pc: fmadd_s(19, 23, 17, 21),
        lambda pc: fsub_s(23, 20, 21),
        lambda pc: fmadd_s(20, 23, 17, 21),
        lambda pc: fmov_w_s(10, 19),
        lambda pc: bfi_x32(8, 10),
        lambda pc: fmov_w_s(11, 20),
        lambda pc: bfi_x32(9, 11),
        lambda pc: b_(pc, ret),
    ]
    emit(base, seq)


box_cave(0x2138B00, struct.unpack_from('<I', img, 0x833B00)[0], 0x833B04, 0xF10)
box_cave(0x2138C00, struct.unpack_from('<I', img, 0x5E428C)[0], 0x5E4290, 0xF14)

# ------------------------------------------------------------------ cave F1 / F2 (controller view half-extents)
F1, F2 = 0x2138D00, 0x2138D20
emit(F1, [lambda pc: struct.unpack_from('<I', img, 0x6C6358)[0],           # fmov s9, #15.5
          lambda pc: adrp(16, pc, BSS), lambda pc: ldr_s(31, 16, 0xF00),
          lambda pc: fmax_s(9, 9, 31), lambda pc: b_(pc, 0x6C635C)])
emit(F2, [lambda pc: struct.unpack_from('<I', img, 0x6C6364)[0],           # ldr s8, [x9, #0x9e8]
          lambda pc: fmul_s(8, 8, 9),
          lambda pc: ldr_s_lit(31, pc, F2 + 20),
          lambda pc: fdiv_s(8, 8, 31),
          lambda pc: b_(pc, 0x6C6368),
          lambda pc: f32(15.5)])

# ------------------------------------------------------------------ cave G (fixed-position camera)
# When the camera subject holds a fixed position (subject+0x1B4, written only by the SetAutoScrollPos node: autoscrolls
# and scripted holds; StopScroll locks use the controller+0x29 override instead, see cave H) the game targets
# subject+0x194. Target X = fixed X + offset, where the offset (mailbox 0x037D1F38) eases at STEP per frame towards:
#   0                                         while fixed X is moving (autoscroll; held HOLD frames after it stops),
#                                             so the camera rides the scroll exactly like stock and never drifts back
#   clamp(focus X - fixed X - delta, +/- delta) + delta   once fixed X has been still for HOLD frames (stopped scroll,
#                                                         vertical scroll): the 4:3 view pans inside [0, 2*delta]
# A fixed-X jump of more than 1 block in one frame (new area, respawn, cut) or a different controller (x19 != the one
# cave A stored at 0x037D1F20) resets to offset 0 with a full hold, so the camera starts on the game's position.
# Mailbox: 0x037D1F30 previous fixed X, 0x037D1F34 autoscroll hold counter, 0x037D1F38 current offset.
# Only s0 (dead here: the original overwrites it on one path and both paths reload it), s31, x9, x10 and x17 are used.
G_CAVE = 0x2138A00
HOLD, EPS, STEP = 120, 0.002, 0.08


def clamp_delta():                    # s0 = clamp(s0, -delta, +delta), delta = mailbox 0xF18
    return [lambda pc: ldr_s(31, 17, 0xF18), lambda pc: fmin_s(0, 0, 31), lambda pc: fneg_s(31, 31),
            lambda pc: fmax_s(0, 0, 31)]


def follow():                         # s0 = clamp(focus X - fixed X - delta, -delta, +delta) + delta  (range [0, 2*delta])
    return [lambda pc: ldr_s(0, 19, 0x130), lambda pc: ldr_s(31, 20, 0x194), lambda pc: fsub_s(0, 0, 31),
            lambda pc: ldr_s(31, 17, 0xF18), lambda pc: fsub_s(0, 0, 31), lambda pc: fmin_s(0, 0, 31),
            lambda pc: fneg_s(31, 31), lambda pc: fmax_s(0, 0, 31), lambda pc: fsub_s(0, 0, 31)]




# Cave G helper (0x02138914..0x02138988): when hold counter expires, check autoscroll end stops table.
# Free registers in G: s0, s31, w9, x10, x17.
# Bit 32 of x9 tracks whether the current area matched any entry in the table.
# In the helper compare fixed X + delta (delta = mailbox 0xF18) with the key (rail end + 13.7778):
# unlock if |fixed X + delta - key| <= 0.05.
# If area is in table and |(fixed X + delta) - key| <= 0.05 -> lock (follow player).
# If area is in table but not at an end stop -> not at end (desired offset 0, ease towards 0).
# If area is not in table at all -> lock (normal locked room, follow player).
G_HELPER = 0x2138914
ghlab = {}
G_HELPER_ITEMS = [
    'check_lock',
    lambda pc: ldr_w(9, 17, 0xF04),                                         # w9 = mailbox area hash
    lambda pc: ldr_s(31, 20, 0x194),                                        # s31 = current fixed X
    lambda pc: ldr_s(0, 17, 0xF18),                                         # s0 = delta (mailbox 0xF18)
    lambda pc: fadd_s(31, 31, 0),                                           # s31 = fixed X + delta
    lambda pc: adr(10, pc, TABLE_ENDS),                                     # x10 = TABLE_ENDS
    'loop',
    lambda pc: ldr_w(17, 10, 0),                                            # w17 = entry hash
    lambda pc: cbz_w(17, pc, ghlab['tbl_end']),                             # 0 = terminator
    lambda pc: cmp_w(17, 9),                                                # match area hash?
    lambda pc: bcond(NE, pc, ghlab['next']),
    lambda pc: orr_x_bit32(9, 9),                                           # bit 32 = 1 (matched flag)
    lambda pc: ldr_s(0, 10, 4),                                             # s0 = key (rail end + 13.7778)
    lambda pc: fsub_s(0, 31, 0),                                            # s0 = (fixed X + delta) - key
    lambda pc: fabs_s(0, 0),                                                # s0 = |diff|
    lambda pc: ldr_s_lit(31, pc, ghlab['thresh']),                          # s31 = 0.05f
    lambda pc: fcmp_s(0, 31),
    lambda pc: bcond(LE, pc, ghlab['lock']),                                # <= 0.05 -> lock camera
    # If not <= 0.05, reload s31 = fixed X + delta for next iteration
    lambda pc: adrp(17, pc, BSS),                                           # restore x17 to BSS
    lambda pc: ldr_s(31, 17, 0xF18),                                        # s31 = delta
    lambda pc: ldr_s(0, 20, 0x194),                                         # s0 = fixed X
    lambda pc: fadd_s(31, 31, 0),                                           # s31 = fixed X + delta
    'next',
    lambda pc: add_x_imm(10, 10, 8),                                        # next entry
    lambda pc: b_(pc, ghlab['loop']),
    'tbl_end',
    lambda pc: tbz(9, 32, pc, ghlab['lock']),                               # bit 32 == 0 -> locked room
    # not at end: desired offset 0, ease towards 0
    lambda pc: adrp(17, pc, BSS),                                           # restore x17
    lambda pc: fmov_s_w(0, 31),                                             # s0 = 0.0 (wzr)
    lambda pc: b_(pc, glab['step']),                                        # step offset towards 0
    'lock',
    lambda pc: adrp(17, pc, BSS),                                           # restore x17
    lambda pc: b_(pc, glab['locked']),                                      # locked camera -> follow player
    'thresh',
    lambda pc: f32(0.05),
]

glab = {}
G_ITEMS = [
    lambda pc: ldr_w(10, 20, 0x198), lambda pc: str_w(10, 19, 0x140),                  # fixed Y
    lambda pc: ldr_w(10, 20, 0x19C), lambda pc: str_w(10, 19, 0x144),                  # fixed Z
    lambda pc: adrp(17, pc, BSS),
    lambda pc: ldr_s(31, 20, 0x194), lambda pc: ldr_s(0, 17, 0xF30), lambda pc: str_s(31, 17, 0xF30),
    lambda pc: ldr_x(10, 17, 0xF20), lambda pc: cmp_x(10, 19), lambda pc: bcond(NE, pc, glab['jump']),   # other controller
    lambda pc: fsub_s(0, 31, 0), lambda pc: fabs_s(0, 0),                              # s0 = |fixed X movement|
    lambda pc: ldr_w(9, 17, 0xF34),                                                    # w9 = hold counter
    lambda pc: FMOV_1(31), lambda pc: fcmp_s(0, 31), lambda pc: bcond(GT, pc, glab['jump']),
    lambda pc: ldr_s_lit(31, pc, glab['eps']), lambda pc: fcmp_s(0, 31), lambda pc: bcond(LE, pc, glab['still']),
    lambda pc: movz_w(9, HOLD), lambda pc: b_(pc, glab['desired']),                    # scrolling: restart hold
    'still',
    lambda pc: cbz_w(9, pc, glab['desired']), lambda pc: sub_w_imm(9, 9, 1),
    'desired',
    lambda pc: str_w(9, 17, 0xF34),
    lambda pc: cbz_w(9, pc, ghlab['check_lock']),
    lambda pc: fmov_s_w(0, 31), lambda pc: b_(pc, glab['step']),                       # autoscroll: desired 0
    'locked',
    *follow(),                                                                         # locked room: follow
    'step',
    lambda pc: ldr_s(31, 17, 0xF38), lambda pc: fsub_s(0, 0, 31),                      # s0 = desired - offset
    lambda pc: ldr_s_lit(31, pc, glab['stepv']), lambda pc: fmin_s(0, 0, 31), lambda pc: fneg_s(31, 31),
    lambda pc: fmax_s(0, 0, 31),
    lambda pc: ldr_s(31, 17, 0xF38), lambda pc: fadd_s(0, 0, 31),                      # offset += clamped step
    lambda pc: ldr_s(31, 17, 0xF18),                                                   # s31 = delta
    lambda pc: fadd_s(31, 31, 31),                                                     # s31 = 2*delta
    lambda pc: fmin_s(0, 0, 31),                                                       # s0 = min(s0, 2*delta)
    lambda pc: fmov_s_w(31, 31),                                                       # s31 = 0.0 (wzr)
    lambda pc: fmax_s(0, 0, 31),                                                       # s0 = max(s0, 0.0)
    lambda pc: b_(pc, glab['write']),
    'jump',                                                                            # new area / respawn / cut:
    lambda pc: movz_w(9, HOLD), lambda pc: str_w(9, 17, 0xF34),                        # ride the fixed X (hold) and
    lambda pc: fmov_s_w(0, 31),                                                        # start at offset 0; the pan
    'write',                                                                           # eases in after HOLD still frames
    lambda pc: str_s(0, 17, 0xF38),
    lambda pc: ldr_s(31, 20, 0x194), lambda pc: fadd_s(0, 0, 31), lambda pc: str_s(0, 19, 0x13C),   # target X
    lambda pc: b_(pc, 0x6C6FE8),
    'eps', lambda pc: f32(EPS),
    'stepv', lambda pc: f32(STEP),
]
pre_labels(G_HELPER, G_HELPER_ITEMS, ghlab)
pre_labels(G_CAVE, G_ITEMS, glab)
G_HELPER_END = assemble(G_HELPER, G_HELPER_ITEMS, ghlab)
assert G_HELPER_END <= A_HELPER, hex(G_HELPER_END)
A_HELPER_END = assemble(A_HELPER, A_HELPER_ITEMS, ahlab)
assert A_HELPER_END <= 0x2138A00, hex(A_HELPER_END)
A_HELPER_DATA = {ahlab['hash'], ahlab['x0'], ahlab['slope_g'], ahlab['g_fist']}
G_END = assemble(G_CAVE, G_ITEMS, glab)
assert G_END <= 0x2138B00, hex(G_END)
G_DATA = {glab['eps'], glab['stepv']}

# ------------------------------------------------------------------ cave H (side-locked camera X override)
# StopScroll with lockSide (e.g. Course021 Up 'n' Down with Puffy Lifts, the Wonder shaft) sets controller+0x29 and the
# final camera write replaces the normally computed X (s13, already limited by the area and the reach rule) with the
# locked X at controller+0x1A0 (branch at 0x006C6ADC -> 0x006C7BEC). Use locked X + clamp(s13 - locked X, +/- delta)
# instead, so the 4:3 view can pan to the edges of the 16:9 frame the lock was designed for.
# Only s9 (the output), s0 (overwritten at 0x006C6AF4 before any read), s31 and x17 are used.
H_CAVE = 0x2138F00
H_END = emit(H_CAVE, [lambda pc: ldr_s(9, 19, 0x1A0),                                           # locked X
              lambda pc: fsub_s(0, 13, 9),                                              # s0 = normal X - locked X
              lambda pc: adrp(17, pc, BSS), lambda pc: ldr_s(31, 17, 0xF18),
              lambda pc: fmin_s(0, 0, 31), lambda pc: fneg_s(31, 31), lambda pc: fmax_s(0, 0, 31),
              lambda pc: fadd_s(9, 9, 0),
              lambda pc: b_(pc, 0x6C6AE0)])
assert H_END <= B290, hex(H_END)
B290_END = assemble(B290, B290_ITEMS, blab)
assert B290_END <= 0x2139000, hex(B290_END)
# Cave Y290 (after B290): Course290_Main final boss camera Y pin. The intro (LastBossKoopaHeadStart Event16) hands over
# at camera (447, 66.25) with ZoomRatio 1.387, and stock keeps the fight camera there; with the taller 4:3 view the first
# high jump raised the camera and it never came back down (tester, 2026-11-28). While the boss side lock is on and the
# fight zoom subject+0x1F4 is 1.387 (not the 1.5 step-change demo), the Y limits are both set to 66.25, so the camera
# centre stays at the stock height and the extra 4:3 height is split above and below. Entered from cave Y's area-hash
# branch with w17 = area hash; uses x16, s16, s31 and the limits s0/s2 only (as cave Y); returns to 0x006C66EC.
Y290_Y = 66.25
Y290_ZOOM_LO, Y290_ZOOM_HI = 1.38, 1.395
y2lab = {}
Y290_ITEMS = [
    lambda pc: ldr_w_lit(16, pc, y2lab['hash']),
    lambda pc: cmp_w(17, 16),
    lambda pc: bcond(NE, pc, y2lab['ret']),                                             # not Course290_Main
    lambda pc: ldrb_w(16, 19, 0x29),
    lambda pc: cbz_w(16, pc, y2lab['ret']),                                             # no side lock
    lambda pc: ldr_s(16, 20, 0x1F4),                                                    # fight zoom ratio
    lambda pc: ldr_s_lit(31, pc, y2lab['zlo']),
    lambda pc: fcmp_s(16, 31),
    lambda pc: bcond(MI, pc, y2lab['ret']),
    lambda pc: ldr_s_lit(31, pc, y2lab['zhi']),
    lambda pc: fcmp_s(16, 31),
    lambda pc: bcond(GT, pc, y2lab['ret']),
    lambda pc: ldr_s_lit(0, pc, y2lab['y']),                                            # lower limit = 66.25
    lambda pc: fmov_s_s(2, 0),                                                          # upper limit = lower
    'ret',
    lambda pc: b_(pc, 0x6C66EC),
    'hash', lambda pc: A_HASH_290,
    'zlo', lambda pc: f32(Y290_ZOOM_LO),
    'zhi', lambda pc: f32(Y290_ZOOM_HI),
    'y', lambda pc: f32(Y290_Y),
]
Y290 = B290_END
Y290_END = assemble(Y290, Y290_ITEMS, y2lab)
assert Y290_END <= 0x2139000, hex(Y290_END)
Y290_DATA = {y2lab['zlo'], y2lab['zhi'], y2lab['y']}
B290_DATA = {blab['lockx'], blab['step'], blab['g_boss'], blab['neg_2_3'], blab['half_16_9']}

# ------------------------------------------------------------------ cave Y (stock vertical camera centre, Course152_Sub4)
# The controller clamps camera Y to [min y + half-height, max y - half-height] (s0 / s2 at 0x006C66E8, half-height s4 =
# controller+0x1B4, the real view's). In an area taller than the view the camera then sits on the area bottom, and with
# the taller 4:3 view that is (half-height - stock half-height) higher than stock. Course152_Sub4 (W4 Bowser Jr.) releases
# its arena area after the opening cutscene and clamps to the union of the course's areas (y -5.5 to 20.25), so the fight
# camera rose from stock 3.25 to 6.17, and the Royal Seed, spawned at the camera position - 2, with it.
# Here the limits use the stock half-height s4 * 15.5 / G, so the camera centre stays where stock puts it and the extra
# 4:3 height is split above and below. Hook 0x006C66E8 (both the X-clamp and X-centre paths pass it); only x16, x17, s16
# (written at 0x006C6714 before any read) and s31 are used. With the fight zoom (stock half-height 8.75) the upper limit
# is set to the lower one, pinning the camera at stock 3.25; the opening cutscene (stock half-height 7.75) keeps both limits.
Y_CAVE = 0x2138D40
Y_HASH = 1778226157                        # Course152_Sub4
Y_PIN_IMM8 = 0x21                          # fmov #8.5: between the cutscene (7.75) and fight (8.75) stock half-heights
ylab = {}
Y_ITEMS = [
    lambda pc: struct.unpack_from('<I', img, 0x6C66E8)[0],                             # original: ldr s13, [sp, #0x68]
    lambda pc: adrp(16, pc, BSS),
    lambda pc: ldr_w(17, 16, 0xF04),                                                    # current area hash
    lambda pc: ldr_s(31, 16, 0xF00),                                                    # G
    lambda pc: ldr_w_lit(16, pc, ylab['hash']),
    lambda pc: cmp_w(17, 16),
    lambda pc: bcond(NE, pc, Y290),                                                     # other areas: Course290 pin check
    lambda pc: FMOV_155(16),
    lambda pc: fdiv_s(16, 16, 31),                                                      # 15.5 / G
    lambda pc: fmul_s(16, 4, 16),                                                       # stock half-height
    lambda pc: fmov_imm(31, Y_PIN_IMM8),
    lambda pc: fcmp_s(16, 31),                                                          # fight zoom (8.75) vs cutscene (7.75)
    lambda pc: fsub_s(16, 4, 16),                                                       # extra half-height
    lambda pc: fsub_s(0, 0, 16),                                                        # lower limit
    lambda pc: fadd_s(2, 2, 16),                                                        # upper limit
    lambda pc: fcsel_s(2, 0, 2, GE),                                                    # fight: upper = lower (pinned)
    'ret',
    lambda pc: b_(pc, 0x6C66EC),
    'hash', lambda pc: Y_HASH,
]
Y_END = assemble(Y_CAVE, Y_ITEMS, ylab)
assert Y_END <= 0x2138D88, hex(Y_END)
Y_DATA = {ylab['hash']}

# ------------------------------------------------------------------ cave K (Course152_Sub4 CameraBoundBox2f Y bounds for Bowser Jr. AI)
# In Course152_Sub4, pinning the 4:3 camera to y = 3.25 expands the camera frustum's vertical extents to [-8.417, 14.917].
# Bowser Jr.'s swim AI (_LocalModule_812900449ac9) queries GetCameraBoundBox2f and computes swim targets as minY + 3.0.
# With minY = -8.417, Target Y becomes -5.417 (1.42 blocks below the solid floor at -4.00), causing Jr to steer underground,
# hit the floor/corner, fail IsSuccessDis, and remain permanently stuck spinning in the corner.
# Hook 0x01781B70 (ldp x8, x9, [x8, #0x50] in GetCameraBoundBox2f): in Course152_Sub4 only, replaces minY with stock -5.50
# (upper 32 bits of x8) and maxY with stock 12.00 (upper 32 bits of x9). Jr's AI targets y = -2.50 (above the floor),
# navigating freely while the camera remains pinned at 3.25. Flags and x16/x17 are dead across 0x01781B70.
K_CAVE = 0x2138D88
K_HASH = 1778226157
klab = {}
K_ITEMS = [
    lambda pc: struct.unpack_from('<I', img, 0x1781B70)[0],                            # original: ldp x8, x9, [x8, #0x50]
    lambda pc: adrp(16, pc, BSS),
    lambda pc: ldr_w(17, 16, 0xF04),                                                    # current area hash
    lambda pc: ldr_w_lit(16, pc, klab['hash']),
    lambda pc: cmp_w(17, 16),
    lambda pc: bcond(NE, pc, klab['ret']),
    lambda pc: ldr_w_lit(16, pc, klab['miny']),                                         # -5.50f
    lambda pc: bfi_x32(8, 16),                                                          # x8<63:32> = minY = -5.50f
    lambda pc: ldr_w_lit(16, pc, klab['maxy']),                                         # 12.00f
    lambda pc: bfi_x32(9, 16),                                                          # x9<63:32> = maxY = 12.00f
    'ret',
    lambda pc: b_(pc, 0x1781B74),
    'hash', lambda pc: K_HASH,
    'miny', lambda pc: f32(-5.5),
    'maxy', lambda pc: f32(12.0),
]
K_END = assemble(K_CAVE, K_ITEMS, klab)
assert K_END <= TABLE, hex(K_END)
K_DATA = {klab['hash'], klab['miny'], klab['maxy']}

# ------------------------------------------------------------------ hooks
hooks = [(0x6C66DC, b_(0x6C66DC, A)), (0x2E2B30, b_(0x2E2B30, B)), (0x833B00, b_(0x833B00, 0x2138B00)),
         (0x5E428C, b_(0x5E428C, 0x2138C00)), (0x6C6358, b_(0x6C6358, F1)), (0x6C6364, b_(0x6C6364, F2)),
         (0x6C6FD0, b_(0x6C6FD0, G_CAVE)), (0x6C7BEC, b_(0x6C7BEC, H_CAVE)),
         (0x6C66E8, b_(0x6C66E8, Y_CAVE)), (0x1781B70, b_(0x1781B70, K_CAVE))]
allw = sorted(hooks + words)
seen = set()
for a, w in allw:
    assert a not in seen, hex(a)
    seen.add(a)
ENDS_DATA = {TABLE_ENDS + 4 * i for i in range(2 * (len(AUTOSCROLL_ENDS) + 1))}
G_HELPER_DATA = {ghlab['thresh']}
data_addrs = {L_THR, L_G17, L_D17, L_G155, L_D155, F2 + 20} | {TABLE + 4 * i for i in range(3 * (len(BOSS) + 1))} | ENDS_DATA | G_HELPER_DATA | A_HELPER_DATA | B290_DATA | Y290_DATA | {y2lab['hash']} | G_DATA | Y_DATA | K_DATA
if __name__ == '__main__':
    for a, w in allw:
        dis = list(md.disasm(struct.pack('<I', w), a))
        if a in data_addrs or not dis:
            if a in {TABLE + 12 * i for i in range(len(BOSS))} | {ylab['hash'], klab['hash'], ahlab['hash'], y2lab['hash']} | {TABLE_ENDS + 8 * i for i in range(len(AUTOSCROLL_ENDS) + 1)}:
                text = f"(data) 0x{w:08X} = hash {w}"
            else:
                text = f"(data) 0x{w:08X} = {struct.unpack('<f', struct.pack('<I', w))[0]:.6g}"
        else:
            text = f"{dis[0].mnemonic} {dis[0].op_str}"
        print(f"{a:08X} {struct.pack('<I', w).hex().upper()}   {text}")
    if len(sys.argv) > 1:
        out_path = sys.argv[1]
        allw_lines = '\n'.join(f"{a:08X} {struct.pack('<I', w).hex().upper()}" for a, w in allw)
        if os.path.exists(out_path):
            existing = open(out_path, 'r', encoding='utf-8').read()
            if '@stop' in existing:
                header_part = existing.split('002E2B30', 1)[0]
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
