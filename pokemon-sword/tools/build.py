"""Build a native 4:3 UI layout set for Pokemon Sword v1.3.2 from ORIGINAL .arc archives.

usage:
  python pokemon-sword/tools/build.py <orig_appli_dir> <out_dir>
  (or set PKMNSW_ROMFS and pass only <out_dir>)

Writes ONLY archives this build changes to <out_dir>/romfs/bin/appli/... (preserving relative
paths; unchanged archives fall back to the game's own copy) and writes <out_dir>/build_report.json
(holds original values, so keep <out_dir> outside the git repo).
"""
import os
import sys
import struct
import json
import shutil
import collections

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
from lyt import (
    Pane, resolve_appli_dir, load_appli_dir, classify_arc,
    materials, material_offsets, parse_flan, base_rel_path, flan_pattern_textures,
)

ROOT_SY = 0.75                  # (4/3) / (16/9)
K = 1.0 / ROOT_SY               # 4/3
THRESH = 380.0                  # |y| (root-local) from which a pane counts as edge-anchored
SMALL_H = 220.0                 # small element outer-edge reach threshold (tightened for Sword grids)
OUTER_EDGE_THRESH = 420.0
OFFSCREEN_Y = 580.0             # panes parked off-screen (templates, slide-ins, scrolling maps)
OFFSCREEN_X = 1060.0

# Resource-only / dummy texture container archives (all 1280x720 non-parts + icon_type dummy).
# Leaving them untouched avoids shipping 41 unchanged texture containers.
SKIP_ARCHIVE_PREFIXES = ('tipsdata/', 'icon_language/', 'icon_sick/', 'icon_type/')

# Cursor archive: UIKit sums m_Translate up the parent chain without RootPane scale
# (0x157b800 / 0x157b760 -> 0x157b630 on cursor:all), so cursor.bflyt must use the same
# RootPane.sy = 0.75 as every other top-level layout while cursor_00 stays stock (1, 1).
ROOT_SKIP = set()
PART_SCALE_Y = {}

# Full-screen wallpapers inside a prt1 part embedded at (0,0) under a 0.75 top-level root:
# grow the wallpaper pic1 panes uniformly while leaving the part's RootPane at (1, 1).
PART_FILL_UNIFORM = {
    'pokebox/bin/pokebox_top.arc': {
        'pokebox_bg_box': {'P_bg_rgb_00', 'P_bg_repeat_00', 'P_mirror_v_00', 'P_mirror_hv_00'},
    },
}

# Screen-projected patterns (texgen source == 3) that follow the 16:9 screen rather than the
# 0.75 RootPane. Multiply their TexSRT[slot] scale X by ROOT_SY to keep tiles undistorted.
# (report_top_00 uses solid dummy_white_16px_00^s with texgen 3, so it needs no edit.)
PROJECTED_PATTERN = {
    'btl_spot/bin/btlspot_bg_00.arc': {'P_netbg_bg_01', 'P_netbg_bg_02', 'P_netbg_bg_06', 'P_netbg_bg_19'},
    'live_tournament/bin/live_tournament_bg_00.arc': {'P_netbg_bg_01', 'P_netbg_bg_02', 'P_netbg_bg_03', 'P_netbg_bg_04'},
    'net_bg/bin/net_bg_00.arc': {'P_netbg_bg_01', 'P_netbg_bg_02', 'P_netbg_bg_06', 'P_netbg_bg_19'},
    'place/bin/place_00.arc': {'P_slit_sequence_04'},
}

# Solid/dummy/fade textures that should fill HEIGHT-ONLY (1920x1440), never uniform zoom.
SOLID_TEX_PREFIXES = (
    'white4x4', 'dummy_white', 'dummy_black', 'dummy_alpha', 'dummy_bw', 'dummy_bg',
    'square_16', 'test_white', 'fade_00', 'C_capture',
)

# Full-screen illustrated art with overlaid aligned content: letterbox rather than crop/misalign.
NO_FILL = {
    'diploma/bin/diploma_00.arc': {'P_bg_00'},
    'diploma/bin/diploma_01.arc': {'P_bg_00'},
    'diploma/bin/diploma_02.arc': {'P_bg_00'},
    'pokecamp_cooking/bin/pokecamp_cooking_book_top_00.arc': {'P_bg_book_00'},
    'startup/bin/startup_demo_00.arc': {'P_bg_mvplayer_00'},   # page re-laid out from its own texture (VIDEO_SITE_43)
}

# Whole layouts excluded from automatic edge shifting (maps, illustrated frames, scrolling credits,
# animated logo transitions/cut-ins). Named overlays inside them can still go to the edges via CURATED_EDGE.
NO_SHIFT_LAYOUT = {
    'bag/bin/bag_top_itemlist_00.arc',          # giant 2400x2400 animated diagonal wipe polygons
    'chika/bin/chika_top_00.arc',               # Max Lair scrolling path map
    'chika/bin/chika_top_01.arc',
    'chika/bin/chika_top_02.arc',
    'credit/bin/credit_00.arc',                 # scrolling staff credits
    'diploma/bin/diploma_00.arc',               # certificate art with aligned text
    'diploma/bin/diploma_01.arc',
    'diploma/bin/diploma_02.arc',
    'fade/bin/fade_logo_champion_00.arc',       # animated transition wipes
    'fade/bin/fade_logo_company_00.arc',
    'fade/bin/fade_logo_g_01.arc',
    'fade/bin/fade_logo_g_05.arc',
    'fade/bin/fade_logo_g_07.arc',
    'fade/bin/fade_logo_g_09.arc',
    'fade/bin/fade_logo_g_10.arc',
    'fade/bin/fade_logo_g_11.arc',
    'fade/bin/fade_logo_g_14.arc',
    'fade/bin/fade_logo_g_15.arc',
    'fade/bin/fade_logo_g_16.arc',
    'fade/bin/fade_logo_g_17.arc',
    'fade/bin/fade_logo_league_00.arc',
    'fade/bin/fade_rotom_00.arc',
    'pokecamp_dining/bin/pokecamp_d_result_00.arc',  # animated curry result effects
    'pokecamp_dining/bin/pokecamp_dining_00.arc',    # animated curry dining HUD
    'pw/bin/pw_bg_00.arc',                      # animated slide-to-center background
    'title/bin/title_demo_k_00.arc',            # title logo + dust effects (P_press_00 shifted below)
    'title/bin/title_demo_t_00.arc',
    'titledemo/bin/titledemo_k_00.arc',         # animated title intro logo sequence
    'titledemo/bin/titledemo_t_00.arc',
    'townmap/bin/townmap_top_00.arc',           # Galar map with icons/labels placed on art
    'train/bin/train_01.arc',                   # fast-travel train map
}

# Named panes moved one edge step (+1 up, -1 down) before the automatic edge pass, which then leaves them
# alone. For edge-hugging content the automatic pass cannot reach: panes inside NO_SHIFT_LAYOUT layouts,
# groups under a container offset from 0 (the pass only descends into containers at TY 0), and groups whose
# centre is under THRESH although their content touches the edge.
# - Title screen: the "Press any button" prompt only; logo and dust art stay centred.
# - Town map: the screen-fixed overlays only; the map art, its icons and the code-placed cursor stay.
#   N_navi_00 = quest banner (flag + text) with its destination photo N_navi_pic_vis_00 as a child,
#   L_info_00 = top-right place panel, plus the up/down scroll arrows. Without this they sat in the
#   centre 16:9 band, 180 units below the top edge (2026-12-17 screenshots).
# The rest come from the 2026-12-17 audit (edge-hugging panes the build left in place, see DEVELOPMENT.md
# section 12); each keeps its stock margin to the edge it touched in 16:9.
CURATED_EDGE = {
    'title/bin/title_demo_k_00.arc': {'P_press_00': -1},
    'title/bin/title_demo_t_00.arc': {'P_press_00': -1},
    'townmap/bin/townmap_top_00.arc': {
        'N_navi_00': +1, 'L_info_00': +1, 'L_scroll_indicator_up': +1, 'L_scroll_indicator_down': -1,
    },
    # Battle spectating HUD: the bottom row of HP plates (each side) and the input box between them;
    # the top team bars and the bottom field-effect bar of the same layout already move.
    'battle/bin/battle_kansen_00.arc': {'N_far_00': -1, 'N_near_00': -1, 'N_input_00': -1},
    # Screen title bars (30 units from the top in 16:9) under a container at TY -2/-3.
    'btl_spot/bin/btlspot_title_00.arc': {'N_maintitle_00': +1},
    'btl_tower/bin/btltower_rule_00.arc': {'N_title': +1},
    'live_tournament/bin/live_tournament_ttitle_00.arc': {'N_maintitle_00': +1},
    # Poke Camp notice stack: runs down from 16 units below the top (was held centred whole).
    'pokecamp/bin/pokecamp_notice_00.arc': {'N_inout_00': +1},
    # Curry result: bottom message window (6 units from the bottom), static, in a NO_SHIFT_LAYOUT.
    'pokecamp_dining/bin/pokecamp_d_result_00.arc': {'N_text_00': -1},
    # VS intro: Poke Balls 4-6 of each side (under N_vis_03/04 at TY -140) join balls 1-3 in the bottom
    # row, which already moves. The top banner key is flipped in FLIP_SHIFT_KEY.
    'vsdemo/bin/vsdemo_00.arc': {'N_vis_03': -1, 'N_vis_04': -1},
    # Flying taxi loading screen: Corviknight icon in the bottom-right corner (47 units from both edges).
    'loading_fly/bin/loading_fly_00.arc': {'P_crow_00': -1},
    # Train ride map (NO_SHIFT_LAYOUT): bottom caption strip and its station-name graphic.
    'train/bin/train_01.arc': {'N_text_base_00': -1, 'N_pos_06': -1},
}

# Subtrees kept together as central blocks/columns (prevent splitting stacked cards or lists).
NO_SHIFT_SUBTREE = {
    'battle/bin/battle_info_00.arc': {'N_obi_00'},
    'btl_pokeselect/bin/btl_pokeselect_00.arc': {'N_item_00'},
    'chika/bin/chika_record_00.arc': {'N_bg_00'},
    'live_comm/bin/live_comm_app_parts_00.arc': {'N_inout_00'},
    'pokedex/bin/pokedex_top.arc': {'list'},
    'pokelist/bin/pokelist_btl_00.arc': {'L_status_button_skill_00'},
    'status/bin/status_poke_info_00.arc': {'N_poke_info_00'},
    'status/bin/status_poke_skill_00.arc': {'N_tab_01'},
    'status/bin/status_poke_tnote_00.arc': {'N_tnote_poke_00', 'N_tnote_egg_00'},
    'status/bin/status_ribbon_00.arc': {'N_detail_ribbon_00'},
    'trlicence/bin/trlicence_card_prog_front_00.arc': {'N_info'},
    'trlicense_album/bin/trlicence_top_00.arc': {'N_top_00'},
}

# Cohesive edge blocks shifted as a whole unit in the given direction (+1 up, -1 down).
UNIT_SHIFT = {
    # Main dialogue box: moves W_00, background, text, cursor AND speaker nameplate (P_window_01/T_name_00)
    # together. Its top-screen toggle key (775.0) is handled by MSG_TOP_KEY below.
    'msg/bin/msg_00.arc': {'N_pos_00': -1},
    # Battle command stack (Fight/Bag/Pokemon/Run): cohesive bottom-right corner stack.
    'battle/bin/battle_commandSelect_00.arc': {'inout_00': -1},
    # Battle move list (4 moves + Max Moves): aligned bottom-right with Dynamax button L_GButton_00.
    'battle/bin/battle_skillSelect_00.arc': {'N_n_00': -1, 'N_g_00': -1},
    # Rotom notification banner: keeps L_notice_00 badge attached above the banner.
    'xmenu/bin/xmenu_rotom_00.arc': {'all': -1},
}

# Mixed edge-opposite containers: split explicitly into per-child shifts.
# In battle_top_00, N_near_raid sits at top-left (+468) with allies L_near2..4_raid, while
# L_near1_raid counter-translates by -912 to bottom-left (-444) for the player's own HP bar.
SPLIT_UNIT_SHIFT = {
    'battle/bin/battle_top_00.arc': {
        'N_near_raid': {
            'L_near1_raid': -1,
            'L_near2_raid': +1,
            'L_near3_raid': +1,
            'L_near4_raid': +1,
        },
    },
    # Battle EXP / level-up party list: the 6 name plates and the slide-in group behind them (grey
    # diagonal panel, white row separators, shadow) go up together, so the list starts at the top
    # edge as in 16:9 (it sat 180 units low). The rotated panel still covers the left screen corners
    # after the move. The level-up stats box N_level_inout_00 is a centred pop-up and stays.
    'lvup/bin/lvup_window_00.arc': {
        'N_inout_00': {
            'N_f_inout_slide_00': +1,
            **{f'L_pokeplate_{i:02d}': +1 for i in range(6)},
        },
    },
}

# In msg_00_ptn_pos.bflan, N_pos_00 has key 0.0 (bottom dialogue) and 775.0 (top dialogue).
# Shifting N_pos_00 by -180 moves bottom from -417 -> -597; shifting the 775.0 key by +180 instead
# of -180 puts top dialogue at -417 + 955 = +538 (same 182-unit margin from +720 as +358 from +540).
# In vsdemo_00, N_text_top_00 (the player-name banner) is at -406 for 1 vs 1 (bottom) and keyed to 470
# for 2 vs 2 (top edge, 2 units above it). Shifting it -180 puts 1 vs 1 at -586; the 2 vs 2 key goes
# +180 to 650 instead of -180 to 290 (which left the banner 358 units below the 4:3 top).
FLIP_SHIFT_KEY = {
    ('msg/bin/msg_00.arc', 'N_pos_00', 'anim/msg_00_ptn_pos.bflan', 3.0, 775.0),
    ('vsdemo/bin/vsdemo_00.arc', 'N_text_top_00', 'anim/vsdemo_00_pattern_player_2vs2.bflan', 0.0, 470.0),
}

# In fade_logo_g_*.arc, S_scissor_00 slides from -1400 -> 0 while its child P_bg_00 counter-slides
# +1400 -> 0 so the background stays fixed during the wipe. Scale P_bg_00's TransY by K too.
COUNTER_SLIDE_FILL = {
    f'fade/bin/fade_logo_g_{n:02d}.arc': {'P_bg_00'}
    for n in (1, 5, 7, 9, 10, 11, 14, 15, 16, 17)
}

# Bottom-anchored full-screen wipe backgrounds whose own SY animates 0 -> 1 (saved at SY 0, so the
# normal fill pass cannot judge them). fade_logo_league_00 P_bg_01 is 1080 tall from y = -540; at the
# 0.75 root scale it only covered the middle 810 of 1080 screen px (the game-start league logo showed
# a sharp 16:9 band between stale blurred bars). Grow it to 1440 and move its bottom edge to -720.
BOTTOM_WIPE_FILL = {
    'fade/bin/fade_logo_league_00.arc': {'P_bg_01'},
}

# startup_demo_00 (game-start "video site" page: a player window that grows to full screen, then the
# real-time intro takes over; `parent_mv_00` scale 0.667 -> 1.0, frames 95..126). The page is one texture
# (`startup_bg_mvsite_00`, art laid out for 16:9 with a 16:9 black player area baked in) and the window
# picture `P_bg_mv_00` is a still 16:9 texture. Re-laid out for 4:3 (2026-11-26, maintainer's request):
# - the window shows a 4:3 crop of the still (UV u 0.125..0.875, W 1440), so it has the same framing as
#   the full-screen 4:3 3D after the handoff; its black overlay and play bar are cropped to match (the bar
#   by UV, keeping its icons at the left);
# - the page is rebuilt from rectangles of its own texture at one scale k (4/3: element sizes relative to
#   the screen height as in the original): `page` shows the left column (the middle 4:3 of the player area
#   plus the centred title, icons and divider), and new child panes (inserted into the BFLYT, `X43_*`)
#   show the header's left and right parts at the screen edges, the thumbnail column and the channel row.
#   Horizontal margins keep the original 140:40 margin-to-gap ratio. `page` gets the influenced-alpha flag
#   so the children fade with it;
# - the window starts exactly over the left column's player area (scale 0.667 * 4/3) and ends at scale
#   4/3, i.e. 1920x1440 centred.
VIDEO_SITE_43 = {
    'startup/bin/startup_demo_00.arc': {
        'page': 'P_bg_mvplayer_00', 'window': 'parent_mv_00',
        'picture': 'P_bg_mv_00', 'black': 'P_bg_black_00', 'bar': 'P_bar_00',
        'art': (1920.0, 1080.0),                 # page texture space (= its stock pane size)
        'player': (140.0, 136.0, 1420.0, 856.0), # baked 16:9 player area (= stock window rect)
        'column': (300.0, 100.0, 1260.0, 994.0), # left column: middle 4:3 of the player, title, divider
        'header_l': (0.0, 0.0, 960.0, 100.0),    # logo end of the header
        'header_r': (1200.0, 0.0, 1920.0, 100.0),# search box and menu end of the header
        'thumbs': (1460.0, 100.0, 1780.0, 1080.0),
        'channel': (140.0, 994.0, 520.0, 1080.0),
        'margin_gap': (140.0, 40.0),
    },
}

# Cursor parts positioned by code (do not edge-shift; scroll_cursor_00 is a static tab arrow and OK).
CODE_CURSOR_PARTS = {'cursor_00', 'townmap_cursor_00', 'pokebox_cursor', 'pokebox_button_top_cursor'}

# In Pokemon Sword, scr1 panes are partial-screen scroll-list scissor masks, NOT full-screen HUD clips.
# Never descend into scr1 to shift individual scroll-list items.
CONTAINERS = {'pan1', 'ali1'}


def is_nominal_null(p):
    return p.kind == 'pan1' and (p.w, p.h) in ((0, 0), (30, 40), (32, 32), (40, 40), (60, 60))


def vert_origin(p):
    return (p.origin >> 2) & 3


def parent_vert_origin(p):
    return (p.origin >> 6) & 3


class Writer:
    def __init__(self, buf):
        self.buf = buf
        self.log = []          # (abs_off, old, new, what)

    def f32(self, off, val, what):
        old = struct.unpack_from('<f', self.buf, off)[0]
        if abs(old - val) < 1e-7:
            return
        struct.pack_into('<f', self.buf, off, val)
        self.log.append((off, old, val, what))

    def u8(self, off, val, what):
        old = self.buf[off]
        if old == val:
            return
        self.buf[off] = val
        self.log.append((off, old, val, 'u8 ' + what))


def annotate(root):
    """Absolute centre/size in root-local units (before RootPane's own scale)."""
    root.ax = root.ax_origin = root.ay = root.ay_origin = 0.0
    root.asx = root.asy = 1.0
    root.aw, root.ah = root.w, root.h
    root.arotz = 0.0

    def rec(p):
        for c in p.children:
            c.asx, c.asy = p.asx * c.sx, p.asy * c.sy
            c.arotz = p.arotz + c.rot[2]
            pvo = parent_vert_origin(c)
            base_local = 0.0
            if pvo:
                pv = vert_origin(p) if p is not root else 0
                rc = -p.h / 2 if pv == 1 else p.h / 2 if pv == 2 else 0.0
                base_local = rc + (p.h / 2 if pvo == 1 else -p.h / 2)
            px, py = p.ax_origin + p.asx * c.tx, p.ay_origin + p.asy * (base_local + c.ty)
            ho = c.origin & 3
            vo = vert_origin(c)
            hw = c.w * c.asx
            hh = c.h * c.asy
            c.ax_origin = px
            c.ay_origin = py
            c.ax = px + hw / 2 if ho == 1 else px - hw / 2 if ho == 2 else px
            c.ay = py - hh / 2 if vo == 1 else py + hh / 2 if vo == 2 else py
            c.ah, c.aw = abs(hh), abs(hw)
            c.parent_sy = p.asy
            rec(c)
    rec(root)


def is_solid_tex(tex_list):
    if not tex_list:
        return True
    return any(any(t.startswith(pr) for pr in SOLID_TEX_PREFIXES) for t in tex_list)


def build_archive(rel, raw, ents):
    buf = bytearray(raw)
    W = Writer(buf)
    notes = []
    brel = base_rel_path(rel)

    if any(brel.startswith(pr) for pr in SKIP_ARCHIVE_PREFIXES):
        return buf, W.log, notes

    top_stem, flyts, part_stems, flans = classify_arc(raw, ents)

    # 1) Curated edits inside prt1 parts (RootPane of every part stays (1, 1))
    part_scales = PART_SCALE_Y.get(brel, {})
    part_fills = PART_FILL_UNIFORM.get(brel, {})
    for st in sorted(part_stems):
        nm, s, _, plw, plh, proot = flyts[st]
        if st in part_scales:
            for p in proot.walk():
                if p.name in part_scales[st]:
                    assert p.rot == (0.0, 0.0, 0.0), (rel, st, p.name)
                    W.f32(p.off + Pane.SY, p.sy * ROOT_SY, f'part-scale-y {st}:{p.name}')
                    notes.append(f'part-scale {st}:{p.name} sy x{ROOT_SY:g}')
        if st in part_fills:
            for p in proot.walk():
                if p.name in part_fills[st]:
                    W.f32(p.off + Pane.W, p.w * K, f'part-fill-w {st}:{p.name}')
                    W.f32(p.off + Pane.H, p.h * K, f'part-fill-h {st}:{p.name}')
                    notes.append(f'part-fill {st}:{p.name} uniform x{K:.4f}')

    # 2) Top-level layout
    nm, s, _, lw, lh, root = flyts[top_stem]
    assert lh == 1080.0, f'Unexpected non-1080p top-level layout {rel} ({lw}x{lh})'
    H, Wd = lh, lw
    half_vis = H / 2.0 * K        # 720
    delta_edge = half_vis - H / 2.0  # 180

    if brel in ROOT_SKIP:
        return buf, W.log, notes

    W.f32(root.off + Pane.SY, root.sy * ROOT_SY, 'root.sy')
    annotate(root)
    mats = materials(raw, s)

    # Only collect FLPA TransY animations OWNED by the top-level layout (never part bflans!)
    ty_keys = collections.defaultdict(list)
    for anm, as0, _ in flans.get(top_stem, []):
        for pane, is_mat, tmag, target, ctype, keys in parse_flan(raw, as0):
            if tmag == 'FLPA' and not is_mat and target == 1:
                assert ctype == 2, (rel, anm, pane, ctype)
                ty_keys[pane].append((anm, keys))
    # Textures switched in by top-level FLTP (texture pattern) animations, by material name. A pane saved
    # with a solid texture can switch to a picture (startup_demo_00 P_00 shows the 16:9 still
    # startup_bg_01 from frame 126 behind the fading window); it must then be filled uniformly.
    anim_tex = collections.defaultdict(set)
    for anm, as0, _ in flans.get(top_stem, []):
        for mname, texs in flan_pattern_textures(raw, as0).items():
            anim_tex[mname] |= texs

    # ---- Screen-projected patterns (texgen source == 3) ----
    if brel in PROJECTED_PATTERN:
        moffs = material_offsets(raw, s)
        for mname in sorted(PROJECTED_PATTERN[brel]):
            m = moffs[mname]
            flags = struct.unpack_from('<I', raw, m + 28)[0]
            ntex, nsrt, ngen = flags & 3, (flags >> 2) & 3, (flags >> 4) & 3
            srt0 = m + 0x2C + 4 * ntex
            gen0 = srt0 + 20 * nsrt
            for j in range(min(nsrt, ngen)):
                if raw[gen0 + 16 * j + 1] == 3:
                    sx_off = srt0 + 20 * j + 12
                    old_sx = struct.unpack_from('<f', raw, sx_off)[0]
                    W.f32(sx_off, old_sx * ROOT_SY, f'projected-pattern sx {mname}[{j}]')
                    notes.append(f'proj  {mname:<24} TexSRT[{j}] scale X x{ROOT_SY:g}')

    handled = set()

    def shift_pane(p, sign, why):
        d_local = sign * delta_edge / p.parent_sy
        W.f32(p.off + Pane.TY, p.ty + d_local, f'shift {p.name} ({why})')
        for an, keys in ty_keys.get(p.name, []):
            for k in keys:
                if (brel, p.name, an, round(k.frame, 1), round(k.value, 1)) in FLIP_SHIFT_KEY:
                    W.f32(k.off + 4, k.value - d_local, f'shift-anim-flip {p.name} {an}')
                else:
                    W.f32(k.off + 4, k.value + d_local, f'shift-anim {p.name} {an}')
        notes.append(f'shift {p.name:<24} y {p.ay:8.1f} -> {p.ay + sign * delta_edge:8.1f}  ({why})')
        handled.add(p.name)

    # ---- Full-screen fill pass ----
    fill = set()
    no_fill = NO_FILL.get(brel, set())
    counter_slides = COUNTER_SLIDE_FILL.get(brel, set())
    for p in root.walk():
        if p is root or p.name in no_fill:
            continue
        # Never fill cpt1 capture source panes (e.g. C_capture_00 in fade_common_00.arc).
        if p.kind == 'cpt1':
            continue
        # Handle ±90°-rotated full-screen fades (P_fade_U, P_fade_D in fade_common_00.arc):
        # screen vertical axis maps to local W, screen horizontal axis maps to local H.
        rz = abs(p.arotz % 360.0)
        if p.kind == 'pic1' and (abs(rz - 90.0) < 1.0 or abs(rz - 270.0) < 1.0):
            if H * 0.95 <= p.aw < H * K - 1.0 and p.ah >= Wd * 0.95 and abs(p.ay) <= 10.0:
                W.f32(p.off + Pane.W, p.w * K, f'fill-rot90-w {p.name}')
                fill.add(p.name)
                notes.append(f'fill  {p.name:<24} rot90-w  w {p.w:g} -> {p.w * K:g}')
                continue

        # Never apply axis-aligned full-screen fill to non-90°-rotated decorative sprites
        # (e.g. -15° orbital ring P_netbg_bg_11 in net_bg_00 / btlspot_bg_00).
        if abs(rz % 180.0) >= 1.0:
            continue

        edge_parent = p.kind == 'pan1' and any(parent_vert_origin(c) for c in p.children)
        if not (p.kind in ('pic1', 'wnd1', 'scr1') or edge_parent):
            continue
        if not (H * 0.95 <= p.ah < H * K - 1.0):
            continue
        animated_ty = p.name in ty_keys
        if abs(p.ay) > 10.0 and not (animated_ty and p.aw >= Wd * 0.95):
            continue
        assert parent_vert_origin(p) == 0, (rel, p.name, p.origin)
        vo = vert_origin(p)
        assert vo == 0 or not animated_ty, (rel, p.name)
        uniform = False
        tex = None
        if p.kind == 'pic1':
            mi = struct.unpack_from('<H', buf, p.off + 100)[0]
            mname, tex = mats[mi]
            picture_anim = any(not is_solid_tex([t]) for t in anim_tex.get(mname, ()))
            uniform = (not is_solid_tex(tex) or picture_anim) and p.aw >= Wd * 0.95
            if picture_anim:
                tex = list(tex) + sorted(anim_tex[mname] - set(tex))
        extra_h = (2.0 * abs(p.ay) / abs(p.asy)) if (not animated_ty and abs(p.ay) > 0.5) else 0.0
        W.f32(p.off + Pane.H, p.h * K + extra_h, f'fill-h {p.name}')
        if vo:
            grow = (p.h * K - p.h) / 2.0 * p.sy
            W.f32(p.off + Pane.TY, p.ty + (grow if vo == 1 else -grow), f'fill-recentre {p.name}')
        if uniform:
            W.f32(p.off + Pane.W, p.w * K, f'fill-w {p.name}')
        if animated_ty:
            W.f32(p.off + Pane.TY, p.ty * K, f'fill-ty {p.name}')
            for an, keys in ty_keys[p.name]:
                for k in keys:
                    W.f32(k.off + 4, k.value * K, f'fill-anim {p.name} {an}')
                    W.f32(k.off + 8, k.slope * K, f'fill-anim-slope {p.name} {an}')
        fill.add(p.name)
        notes.append(f"fill  {p.name:<24} {'uniform' if uniform else 'height '}  tex={tex}")

    # Counter-sliding children of animated full-screen scissor wipes (fade_logo_g_*.arc P_bg_00)
    if counter_slides:
        for p in root.walk():
            if p.name in counter_slides:
                W.f32(p.off + Pane.TY, p.ty * K, f'fill-counter-ty {p.name}')
                for an, keys in ty_keys.get(p.name, []):
                    for k in keys:
                        W.f32(k.off + 4, k.value * K, f'fill-counter-anim {p.name} {an}')
                        W.f32(k.off + 8, k.slope * K, f'fill-counter-slope {p.name} {an}')
                notes.append(f'cslide {p.name:<23} TransY x{K:.4f}')

    # Bottom-anchored wipe backgrounds animated by SY (fade_logo_league_00 P_bg_01)
    for p in root.walk():
        if p.name in BOTTOM_WIPE_FILL.get(brel, set()):
            assert p.kind == 'pic1' and vert_origin(p) == 2 and p.name not in ty_keys, (rel, p.name)
            assert abs(p.h - H) < 0.5 and abs(p.ty + H / 2.0) < 0.5, (rel, p.name, p.h, p.ty)
            W.f32(p.off + Pane.H, p.h * K, f'bgwipe-h {p.name}')
            W.f32(p.off + Pane.TY, p.ty * K, f'bgwipe-ty {p.name}')
            notes.append(f'bgwipe {p.name:<23} H {p.h:g} -> {p.h * K:g}, bottom edge {p.ty:g} -> {p.ty * K:g}')

    # Video-site page re-laid out for 4:3 from pieces of its own texture; 4:3 window (startup_demo_00)
    pieces_to_insert = None
    if brel in VIDEO_SITE_43:
        spec = VIDEO_SITE_43[brel]
        byname = {p.name: p for p in root.walk()}
        page, win = byname[spec['page']], byname[spec['window']]
        pic, blk, bar = byname[spec['picture']], byname[spec['black']], byname[spec['bar']]
        aw, ah = spec['art']
        assert page.name not in fill and page.kind == 'pic1' and vert_origin(page) == 0, (rel, page.name)
        assert abs(page.tx) < 0.5 and abs(page.ty) < 0.5 and (page.w, page.h) == (aw, ah) == (Wd, H), (rel, page.name)
        for q in (page, pic, bar):
            uv = struct.unpack_from('<8f', raw, q.off + 104)
            assert struct.unpack_from('<H', raw, q.off + 102)[0] == 1 and uv == (0, 0, 1, 0, 0, 1, 1, 1), (rel, q.name, uv)
        assert win.sx == win.sy and win.sy < 1.0 and (pic.w, pic.h) == (blk.w, blk.h) == (Wd, H), (rel, win.name)
        assert abs(pic.tx) < 0.5 and abs(pic.ty) < 0.5 and abs(blk.tx) < 0.5 and abs(blk.ty) < 0.5, rel
        k = K
        vis = H / 2.0 / ROOT_SY                                      # 720
        col, thumbs = spec['column'], spec['thumbs']
        m_ratio = spec['margin_gap'][1] / spec['margin_gap'][0]
        margin = (Wd - ((col[2] - col[0]) + (thumbs[2] - thumbs[0])) * k) / (2.0 + m_ratio)
        assert margin > 0, (rel, margin)
        hdr_h = spec['header_l'][3] * k

        def place(rect, left, top):
            """(art rect, screen left, screen top) -> centre x, centre y, w, h, uv tuple"""
            x0, y0, x1, y1 = rect
            w, h = (x1 - x0) * k, (y1 - y0) * k
            uv = (x0 / aw, y0 / ah, x1 / aw, y0 / ah, x0 / aw, y1 / ah, x1 / aw, y1 / ah)
            return left + w / 2.0, top - h / 2.0, w, h, uv

        col_left = -Wd / 2.0 + margin
        col_top = vis - hdr_h
        cx, cy, cw, chh, cuv = place(col, col_left, col_top)
        thumbs_left = col_left + (col[2] - col[0]) * k + margin * m_ratio
        pieces = [
            ('X43_header_l', place(spec['header_l'], -Wd / 2.0, vis)),
            ('X43_header_r', place(spec['header_r'], Wd / 2.0 - (spec['header_r'][2] - spec['header_r'][0]) * k, vis)),
            ('X43_thumbs', place(thumbs, thumbs_left, col_top)),
            ('X43_channel', place(spec['channel'], col_left, col_top - chh)),
        ]
        # page = left column
        W.f32(page.off + Pane.TX, cx, f'site43-page-tx {page.name}')
        W.f32(page.off + Pane.TY, cy, f'site43-page-ty {page.name}')
        W.f32(page.off + Pane.W, cw, f'site43-page-w {page.name}')
        W.f32(page.off + Pane.H, chh, f'site43-page-h {page.name}')
        for i, v in enumerate(cuv):
            W.f32(page.off + 104 + 4 * i, v, f'site43-page-uv {page.name}')
        W.u8(page.off + 8, raw[page.off + 8] | 2, f'site43-page-influenced-alpha {page.name}')
        # 4:3 window: picture cropped by UV, black overlay narrowed, play bar cropped by UV (icons kept)
        crop = (Wd - H * 4.0 / 3.0) / 2.0 / Wd                     # 0.125
        W.f32(pic.off + Pane.W, pic.w * (1 - 2 * crop), f'site43-pic-w {pic.name}')
        for i, v in enumerate((crop, 0, 1 - crop, 0, crop, 1, 1 - crop, 1)):
            W.f32(pic.off + 104 + 4 * i, v, f'site43-pic-uv {pic.name}')
        W.f32(blk.off + Pane.W, blk.w * (1 - 2 * crop), f'site43-black-w {blk.name}')
        W.f32(bar.off + Pane.W, bar.w * (1 - 2 * crop), f'site43-bar-w {bar.name}')
        for i, v in enumerate((0, 0, 1 - 2 * crop, 0, 0, 1, 1 - 2 * crop, 1)):
            W.f32(bar.off + 104 + 4 * i, v, f'site43-bar-uv {bar.name}')
        # window: starts on the column's player area, ends 4/3 (1920x1440) centred
        px0, py0, px1, py1 = spec['player']
        pl = max(px0, col[0]); pr = min(px1, col[2])
        wx = col_left + (pl - col[0]) * k + (pr - pl) * k / 2.0
        wy = col_top - (py0 - col[1]) * k - (py1 - py0) * k / 2.0
        curves = {}
        for anm, as0, _ in flans.get(top_stem, []):
            for pane, is_mat, tmag, target, ctype, keys in parse_flan(raw, as0):
                if tmag == 'FLPA' and not is_mat and pane in (page.name, win.name):
                    assert pane == win.name and target in (0, 1, 6, 7) and ctype == 2 and target not in curves, (rel, anm, pane, target)
                    curves[target] = (anm, keys)
        assert sorted(curves) == [0, 1, 6, 7], (rel, win.name, sorted(curves))
        first = {t: min(kk, key=lambda q: q.frame) for t, (_, kk) in curves.items()}
        last = {t: max(kk, key=lambda q: q.frame) for t, (_, kk) in curves.items()}
        assert abs(first[0].value - win.tx) < 1e-3 and abs(first[1].value - win.ty) < 1e-3, rel
        assert all(abs(first[t].value - win.sx) < 1e-6 and abs(last[t].value - 1.0) < 1e-6 for t in (6, 7)), rel
        assert abs(last[0].value) < 1e-3 and abs(last[1].value) < 1e-3, rel
        s0 = (pr - pl) * k / (pic.w * (1 - 2 * crop))               # 0.8889
        assert abs(s0 - win.sx * k) < 1e-4, (rel, s0)                # == stock scale x 4/3
        assert abs((py1 - py0) * k - H * s0) < 0.01, rel              # player area is exactly 4:3 here
        a = {0: wx / win.tx, 1: wy / win.ty, 6: k, 7: k}
        W.f32(win.off + Pane.TX, win.tx * a[0], f'site43-win-tx {win.name}')
        W.f32(win.off + Pane.TY, win.ty * a[1], f'site43-win-ty {win.name}')
        W.f32(win.off + Pane.SX, win.sx * k, f'site43-win-sx {win.name}')
        W.f32(win.off + Pane.SY, win.sy * k, f'site43-win-sy {win.name}')
        for target, (anm, keys) in curves.items():
            for q in keys:
                W.f32(q.off + 4, q.value * a[target], f'site43-key {win.name} {anm}')
                W.f32(q.off + 8, q.slope * a[target], f'site43-slope {win.name} {anm}')
        handled.update({page.name, win.name})   # keep the edge pass out of these subtrees
        pieces_to_insert = (page, [(n, cx_ - cx, cy_ - cy, w_, h_, uv_) for n, (cx_, cy_, w_, h_, uv_) in pieces])
        notes.append(f'site43 {page.name} window {win.name} k {k:.4f} margin {margin:.3f} column ({cx:.2f},{cy:.2f}) '
                     f'{cw:.2f}x{chh:.2f}; window ({wx:.2f},{wy:.2f}) s {s0:.4f} -> 0 0 s {k:.4f}; '
                     f'children ' + ' '.join(n for n, _ in pieces))

    # ---- Curated edge panes (CURATED_EDGE: explicit direction per pane) ----
    if brel in CURATED_EDGE:
        hits = [p for p in root.walk() if p.name in CURATED_EDGE[brel]]
        assert sorted(p.name for p in hits) == sorted(CURATED_EDGE[brel]), (rel, [p.name for p in hits])
        for p in hits:
            shift_pane(p, CURATED_EDGE[brel][p.name], 'curated edge')

    # ---- Shared bottom button guide bar (optionbar_00 prt1 placed at (0, 0)) ----
    for p in root.walk():
        if p.kind == 'prt1' and p.part_ref == 'optionbar_00' and abs(p.ay) < 1.0:
            shift_pane(p, -1, 'optionbar_00')

    # ---- Edge shift pass ----
    if brel not in NO_SHIFT_LAYOUT:
        units = UNIT_SHIFT.get(brel, {})
        splits = SPLIT_UNIT_SHIFT.get(brel, {})
        skip = NO_SHIFT_SUBTREE.get(brel, set())

        def is_edge(c):
            if c.name == 'mstxt':
                return False
            if c.kind == 'prt1' and c.part_ref in CODE_CURSOR_PARTS:
                return False
            if abs(c.ay) > OFFSCREEN_Y or (abs(c.ax) - c.aw / 2.0) > OFFSCREEN_X:
                return False
            h_eff = 0.0 if is_nominal_null(c) else c.ah
            return h_eff < 0.8 * H and (
                abs(c.ay) >= THRESH
                or abs(c.ay_origin) >= THRESH
                or (h_eff <= SMALL_H and abs(c.ay) + h_eff / 2.0 >= OUTER_EDGE_THRESH)
            )

        def consider(c, why):
            sign = 1 if c.ay > 0 else -1
            pivot = c.kind == 'pan1' and any(
                not is_edge(k) and k.name not in fill and k.ty * sign * c.asy <= -300.0
                for k in c.children
            )
            if pivot:
                notes.append(f'split {c.name:<24} (pivot: child counter-translates to centre)')
                for k in c.children:
                    if k.name in skip or k.name in fill:
                        continue
                    if is_edge(k):
                        consider(k, 'edge')
                return
            shift_pane(c, sign, why)

        def visit(p):
            for c in p.children:
                if c.name in skip or c.name in handled:
                    continue
                if c.name in splits:
                    child_map = splits[c.name]
                    for k in c.children:
                        if k.name in child_map:
                            shift_pane(k, child_map[k.name], 'split-unit')
                    continue
                if c.name in units:
                    shift_pane(c, units[c.name], 'unit')
                    continue
                if c.name in fill:
                    if c.kind in CONTAINERS and c.children and c.ty == 0 and c.rot == (0, 0, 0):
                        visit(c)
                    continue
                if c.ty != 0:
                    if is_edge(c):
                        consider(c, 'edge')
                    continue
                if c.kind in CONTAINERS and c.children and c.sy == 1 and c.rot == (0, 0, 0):
                    visit(c)
        visit(root)

    # Assert every curated pane for this archive was actually handled
    expected = set(UNIT_SHIFT.get(brel, ())) | set(CURATED_EDGE.get(brel, ()))
    for sub in SPLIT_UNIT_SHIFT.get(brel, {}).values():
        expected.update(sub.keys())
    for n in expected:
        if n not in handled:
            raise SystemExit(f'{rel}: curated pane {n} was not handled')

    # Insert new child panes last (all logged writes above use the original byte layout; verify.py removes
    # the inserted block again before checking them)
    if pieces_to_insert is not None:
        page, kids = pieces_to_insert
        blob = insert_child_pics(buf, ents, nm, page, kids)
        notes.append(f'insert {page.name} {len(kids)} panes {blob} bytes')

    return buf, W.log, notes


def insert_child_pics(buf, ents, flyt_name, parent, kids):
    """Insert pas1 + one pic1 per kid (copies of `parent`'s pic1 section) + pae1 right after `parent`'s
    section, inside the slack before the next SARC file. Updates the BFLYT size and section count and the
    SARC node end. Returns the number of inserted bytes."""
    s, e = ents[flyt_name]
    size = struct.unpack_from('<I', buf, parent.off + 4)[0]
    nxt = parent.off + size
    assert buf[nxt:nxt + 4] != b'pas1' and buf[nxt:nxt + 4] != b'usd1', 'parent already has children/user data'
    sec = bytes(buf[parent.off:parent.off + size])
    blob = bytearray(b'pas1' + struct.pack('<I', 8))
    for name, tx, ty, w, h, uv in kids:
        q = bytearray(sec)
        nb = name.encode('ascii')
        assert len(nb) < 24
        q[12:36] = nb + b'\0' * (24 - len(nb))
        q[8] = sec[8] & ~2 & 0xFF                     # plain visible flag, like the original page
        struct.pack_into('<fff', q, 44, tx, ty, 0.0)
        struct.pack_into('<fff', q, 56, 0.0, 0.0, 0.0)
        struct.pack_into('<ffff', q, 68, 1.0, 1.0, w, h)
        struct.pack_into('<8f', q, 104, *uv)
        blob += q
    blob += b'pae1' + struct.pack('<I', 8)
    n = len(blob)
    following = sorted(st for st, _ in ents.values() if st > s)
    nxt_file = following[0] if following else len(buf)
    assert e + n <= nxt_file and not any(buf[e:e + n]), 'no zero slack after the layout for the inserted panes'
    tail = bytes(buf[nxt:e])
    buf[nxt:nxt + n] = blob
    buf[nxt + n:e + n] = tail
    struct.pack_into('<I', buf, s + 0x0C, struct.unpack_from('<I', buf, s + 0x0C)[0] + n)
    struct.pack_into('<H', buf, s + 0x10, struct.unpack_from('<H', buf, s + 0x10)[0] + len(kids) + 2)
    # SARC node end for this file
    hlen = struct.unpack_from('<H', buf, 4)[0]
    data_off = struct.unpack_from('<I', buf, 0x0C)[0]
    count = struct.unpack_from('<H', buf, hlen + 6)[0]
    hit = 0
    for i in range(count):
        no = hlen + 12 + i * 16
        st, en = struct.unpack_from('<II', buf, no + 8)
        if data_off + st == s and data_off + en == e:
            struct.pack_into('<I', buf, no + 12, en + n)
            hit += 1
    assert hit == 1, 'SARC node for the layout not found'
    return n


def main(argv):
    if len(argv) == 1:
        orig_dir = resolve_appli_dir()
        out_dir = os.path.abspath(argv[0])
    elif len(argv) == 2:
        orig_dir = resolve_appli_dir(argv[0])
        out_dir = os.path.abspath(argv[1])
    else:
        raise SystemExit('usage: build.py [<orig_appli_dir>] <out_dir>')

    out_appli = os.path.join(out_dir, 'romfs', 'bin', 'appli')
    if os.path.isdir(out_appli):
        shutil.rmtree(out_appli)
    os.makedirs(out_appli, exist_ok=True)

    report = {}
    unchanged = []
    total_writes = 0
    for rel, _, raw, ents in load_appli_dir(orig_dir):
        buf, log, notes = build_archive(rel, raw, ents)
        assert len(buf) == len(raw), rel
        if bytes(buf) == raw:
            unchanged.append(rel)
            continue
        dst = os.path.join(out_appli, rel.replace('/', os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as f:
            f.write(buf)
        report[rel] = {'writes': [[o, a, b, w] for o, a, b, w in log], 'notes': notes}
        total_writes += len(log)

    # Copy any hand-edited archives over generated output (preserving relative paths under bin/appli/)
    hand_dir = os.path.join(TOOLS_DIR, 'hand-edited')
    if os.path.isdir(hand_dir):
        for rdir, _, files in os.walk(hand_dir):
            for fn in files:
                if fn.endswith('.arc'):
                    src = os.path.join(rdir, fn)
                    rel = os.path.relpath(src, hand_dir)
                    dst = os.path.join(out_appli, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(src, dst)
                    print(f'hand-edited archive kept: {rel}')

    report_path = os.path.join(out_dir, 'build_report.json')
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=1)

    base_written = len({base_rel_path(r) for r in report})
    print(f'{len(report)} archives written ({base_written} base + {len(report) - base_written} localized), '
          f'{len(unchanged)} unchanged and left out, {total_writes} total float writes')


if __name__ == '__main__':
    main(sys.argv[1:])
