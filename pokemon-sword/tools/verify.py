"""Independently verify built Pokemon Sword 4:3 layouts against the ORIGINAL .arc files.

usage:
  python pokemon-sword/tools/verify.py <orig_appli_dir> <out_dir>
  (or pass <out_dir>/romfs/bin/appli as the second argument; build_report.json is optional if
   verifying mod/ directly, and checked in full whenever present alongside out_dir.)
"""
import os
import sys
import json
import struct
import collections

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
from lyt import (
    resolve_appli_dir, load_appli_dir, sarc_entries, classify_arc,
    parse_flyt, parse_flan, base_rel_path, materials, flan_pattern_textures,
)

VISUAL = {'pic1', 'txt1', 'wnd1', 'prt1'}

# Cohesive edge blocks intentionally moved as a unit even though they contain central-looking children.
REVIEWED_BLOCKS = {
    ('battle/bin/battle_commandSelect_00.arc', 'inout_00'),
    ('battle/bin/battle_skillSelect_00.arc', 'N_n_00'),
    ('battle/bin/battle_skillSelect_00.arc', 'N_g_00'),
    ('battle/bin/battle_top_00.arc', 'L_near2_raid'),
    ('battle/bin/battle_top_00.arc', 'L_near3_raid'),
    ('battle/bin/battle_top_00.arc', 'L_near4_raid'),
    ('lvup/bin/lvup_window_00.arc', 'N_f_inout_slide_00'),    # panel + row separators behind the plates
    ('townmap/bin/townmap_top_00.arc', 'N_navi_00'),          # quest banner + its destination photo
    ('pokecamp/bin/pokecamp_notice_00.arc', 'N_inout_00'),    # notice stack running down from the top
}

# Panes that must end exactly one edge step (+1 up, -1 down) from their original place, or stay (0)
# (build.py CURATED_EDGE / SPLIT_UNIT_SHIFT, 2026-12-17). Check 4i fails on a build without the move.
EDGE_MOVED = {
    'townmap/bin/townmap_top_00.arc': {
        'N_navi_00': +1, 'L_info_00': +1, 'L_scroll_indicator_up': +1, 'L_scroll_indicator_down': -1,
        'P_navi_pic_00': +1, 'L_cursor_00': 0, 'P_bg_00': 0,
    },
    'lvup/bin/lvup_window_00.arc': {
        'N_f_inout_slide_00': +1, 'P_bg_01': +1, 'P_bar_04': +1,
        **{f'L_pokeplate_{i:02d}': +1 for i in range(6)},
        'N_level_inout_00': 0, 'P_bg_00': 0,
    },
    'battle/bin/battle_kansen_00.arc': {
        'N_far_00': -1, 'N_near_00': -1, 'N_input_00': -1, 'far_02': -1, 'near_02': -1, 'L_time_far': -1,
        'W_bg_00': -1, 'L_fb_00': -1, 'L_far_temochi_00': +1,
    },
    'btl_spot/bin/btlspot_title_00.arc': {'W_btlspot_title_00': +1, 'T_btlspot_title_00': +1, 'W_btlspot_title_01': +1},
    'btl_tower/bin/btltower_rule_00.arc': {'W_title_00': +1, 'T_title_00': +1, 'L_button_00': 0, 'L_rank_00': 0},
    'live_tournament/bin/live_tournament_ttitle_00.arc': {'W_net_title_00': +1, 'W_net_title_01': +1},
    'pokecamp/bin/pokecamp_notice_00.arc': {'L_notice_00': +1, 'L_notice_07': +1},
    'pokecamp_dining/bin/pokecamp_d_result_00.arc': {
        'P_window_00': -1, 'T_text_00': -1, 'T_text_02': -1, 'P_medal_gtext_lv1': 0, 'P_g_text_bg_00': 0,
    },
    'live_comm/bin/live_comm_top_00.arc': {'L_balloon_00': 0, 'L_balloon_03': 0, 'W_base_00': -1},  # balloons: see DEVELOPMENT.md 12
    'vsdemo/bin/vsdemo_00.arc': {
        'L_ball_p1_00': -1, 'L_ball_p1_03': -1, 'L_ball_p2_00': -1, 'L_ball_p2_05': -1, 'L_ball_p3_00': 0,
        'N_text_top_00': -1, 'P_grpfont_vs_00': 0,
    },
    'loading_fly/bin/loading_fly_00.arc': {'P_crow_00': -1},
    'title/bin/title_demo_k_00.arc': {'P_press_00': -1, 'P_00': 0},
    'title/bin/title_demo_t_00.arc': {'P_press_00': -1, 'P_00': 0},
    'train/bin/train_01.arc': {'P_text_base_00': -1, 'P_text_base_01': -1, 'P_text_00': -1},
}

# Animation TransY keys that must end at a given value (build.py FLIP_SHIFT_KEY: a key that puts the pane at
# the opposite edge moves the other way). (archive, bflan, pane, frame) -> value. Check 4j.
EXPECTED_TY_KEYS = {
    ('msg/bin/msg_00.arc', 'anim/msg_00_ptn_pos.bflan', 'N_pos_00', 3.0): 955.0,
    ('vsdemo/bin/vsdemo_00.arc', 'anim/vsdemo_00_pattern_player_2vs2.bflan', 'N_text_top_00', 0.0): 650.0,
}

# Elements that naturally touch the 16:9 edge inside deliberately unshifted scroll lists / maps /
# illustrated art / animated cut-ins.
EDGE_EXEMPT_LAYOUTS = {
    'bag/bin/bag_top_itemlist_00.arc',
    'chika/bin/chika_top_00.arc',
    'chika/bin/chika_top_01.arc',
    'chika/bin/chika_top_02.arc',
    'credit/bin/credit_00.arc',
    'diploma/bin/diploma_00.arc',
    'diploma/bin/diploma_01.arc',
    'diploma/bin/diploma_02.arc',
    'fade/bin/fade_logo_champion_00.arc',
    'fade/bin/fade_logo_company_00.arc',
    'fade/bin/fade_logo_league_00.arc',
    'fade/bin/fade_rotom_00.arc',
    'pokecamp_dining/bin/pokecamp_d_result_00.arc',
    'pokecamp_dining/bin/pokecamp_dining_00.arc',
    'pw/bin/pw_bg_00.arc',
    'title/bin/title_demo_k_00.arc',
    'title/bin/title_demo_t_00.arc',
    'titledemo/bin/titledemo_k_00.arc',
    'titledemo/bin/titledemo_t_00.arc',
    'townmap/bin/townmap_top_00.arc',
    'train/bin/train_01.arc',
} | {f'fade/bin/fade_logo_g_{n:02d}.arc' for n in (1, 5, 7, 9, 10, 11, 14, 15, 16, 17)}

EDGE_EXEMPT_PANES = {
    ('shop/bin/shop_list_00.arc', 'L_item_10'),         # bottom row of central scroll list
    ('tips/bin/tips.arc', 'L_btn_tips_title_00'),       # scroll list row inside S_scissor_00
    ('tips/bin/tips.arc', 'L_btn_tips_title_12'),
    ('trlicense_album/bin/trlicense_list_00.arc', 'L_cardlist_00'),  # scroll list row
    ('trlicense_album/bin/trlicense_list_00.arc', 'L_cardlist_12'),
    ('trlicense_album/bin/trlicense_list_00.arc', 'L_cardlist_13'),
    ('pokecamp_cooking/bin/pokecamp_cooking_book_top_00.arc', 'P_bg_book_00'),
}


# Solid fills that may be stretched on one axis (kept in sync by hand with build.py SOLID_TEX_PREFIXES).
PICTURE_EXEMPT_TEX = ('white4x4', 'dummy_white', 'dummy_black', 'dummy_alpha', 'dummy_bw', 'dummy_bg',
                      'square_16', 'test_white', 'fade_00', 'C_capture')


INSERT_PREFIX = 'X43_'   # names of panes build.py inserts (VIDEO_SITE_43)


def collapse_inserted(raw, o, ents, oents):
    """If exactly one .bflyt grew by an inserted `pas1 + X43_* pic1... + pae1` block (build.py
    insert_child_pics), return (collapsed archive with the block removed and the size fields restored,
    info dict). Returns (None, None) if nothing was inserted, or raises ValueError on any other difference."""
    if set(ents) != set(oents):
        raise ValueError('SARC file names differ from original')
    grown = [n for n in ents if ents[n] != oents[n]]
    if not grown:
        return None, None
    if len(grown) != 1 or not grown[0].endswith('.bflyt'):
        raise ValueError(f'SARC entries differ from original: {grown}')
    name = grown[0]
    s, e_new = ents[name]
    s0, e_old = oents[name]
    n = e_new - e_old
    if s != s0 or n <= 0 or any(raw[e_new:min(st for st, _ in oents.values() if st > s0)]):
        raise ValueError(f'{name}: unexpected growth or non-zero slack')
    hlen = struct.unpack_from('<H', raw, s + 6)[0]
    nsec = struct.unpack_from('<H', raw, s + 0x10)[0]
    pos, prev_pane, block = s + hlen, None, None
    secs = []
    for _ in range(nsec):
        secs.append((pos, raw[pos:pos + 4], struct.unpack_from('<I', raw, pos + 4)[0]))
        pos += secs[-1][2]
    for i, (q, mag, size) in enumerate(secs):
        if mag != b'pas1':
            continue
        j, names = i + 1, []
        while j < len(secs) and secs[j][1] == b'pic1':
            names.append(raw[secs[j][0] + 12:secs[j][0] + 36].split(b'\0')[0].decode('ascii', 'replace'))
            j += 1
        if names and all(x.startswith(INSERT_PREFIX) for x in names) and j < len(secs) and secs[j][1] == b'pae1' \
                and secs[j][0] + 8 - q == n:
            pq, pmag, _ = secs[i - 1]
            prev_pane = raw[pq + 12:pq + 36].split(b'\0')[0].decode('ascii', 'replace')
            block = (q, names)
            break
    if block is None:
        raise ValueError(f'{name}: grew by {n} bytes but no inserted {INSERT_PREFIX}* block of that size')
    q, names = block
    c = bytearray(raw)
    c[q:e_old] = raw[q + n:e_new]
    c[e_old:e_new] = bytes(n)
    struct.pack_into('<I', c, s + 0x0C, struct.unpack_from('<I', c, s + 0x0C)[0] - n)
    struct.pack_into('<H', c, s + 0x10, nsec - len(names) - 2)
    shlen = struct.unpack_from('<H', c, 4)[0]
    data_off = struct.unpack_from('<I', c, 0x0C)[0]
    count = struct.unpack_from('<H', c, shlen + 6)[0]
    for i in range(count):
        no = shlen + 12 + i * 16
        st, en = struct.unpack_from('<II', c, no + 8)
        if data_off + st == s and data_off + en == e_new:
            struct.pack_into('<I', c, no + 12, en - n)
    return bytes(c), {'flyt': name, 'parent': prev_pane, 'names': names, 'bytes': n}


def bounds(root):
    """Static absolute bounds (root-local units, root scale excluded) for every pane."""
    out = {}

    def rec(p, ax, ay_o, asx, asy, arot, vis):
        for c in p.children:
            csx, csy = asx * c.sx, asy * c.sy
            crot = arot + c.rot[2]
            pvo = (c.origin >> 6) & 3
            base_local = 0.0
            if pvo:
                pv = (p.origin >> 2) & 3 if p.parent is not None else 0
                rc = -p.h / 2.0 if pv == 1 else p.h / 2.0 if pv == 2 else 0.0
                base_local = rc + (p.h / 2.0 if pvo == 1 else -p.h / 2.0)
            px, py = ax + asx * c.tx, ay_o + asy * (base_local + c.ty)
            hh, hw = abs(c.h * csy), abs(c.w * csx)
            vo = (c.origin >> 2) & 3
            cy = py - hh / 2.0 if vo == 1 else py + hh / 2.0 if vo == 2 else py
            cvis = vis and c.sx != 0 and c.sy != 0
            out[c.name] = (c, px, cy, hw, hh, crot, cvis)
            rec(c, px, py, csx, csy, crot, cvis)
    rec(root, 0.0, 0.0, 1.0, 1.0, 0.0, True)
    return out


def resolve_out_paths(arg):
    p = os.path.abspath(arg)
    cand = os.path.join(p, 'romfs', 'bin', 'appli')
    if os.path.isdir(cand):
        appli = cand
        rep = os.path.join(p, 'build_report.json')
    else:
        appli = p
        rep = os.path.join(p, os.pardir, os.pardir, os.pardir, 'build_report.json')
    return appli, (rep if os.path.isfile(rep) else None)


def main(argv):
    if len(argv) == 1:
        orig_dir = resolve_appli_dir()
        out_arg = argv[0]
    elif len(argv) == 2:
        orig_dir = resolve_appli_dir(argv[0])
        out_arg = argv[1]
    else:
        raise SystemExit('usage: verify.py [<orig_appli_dir>] <out_dir_or_appli_dir>')

    out_appli, report_path = resolve_out_paths(out_arg)
    report = json.load(open(report_path, encoding='utf-8')) if report_path else None
    orig = {rel: raw for rel, _, raw, _ in load_appli_dir(orig_dir)}

    problems = []
    stats = collections.Counter()
    seen = set()

    for rel, _, raw, ents in load_appli_dir(out_appli):
        seen.add(rel)
        brel = base_rel_path(rel)
        if rel not in orig:
            problems.append(f'{rel}: stray archive not present in originals')
            continue
        o = orig[rel]
        stats['archives'] += 1

        # 1) Never ship an unchanged original archive; preserve exact size & SARC table
        if raw == o:
            problems.append(f'{rel}: unchanged original shipped (build must omit unchanged archives)')
        if len(raw) != len(o):
            problems.append(f'{rel}: byte size changed ({len(o)} -> {len(raw)})')
            continue
        oents = sarc_entries(o)
        raw_new, ents_new, inserted = raw, ents, None
        if ents != oents:
            try:
                collapsed, inserted = collapse_inserted(raw, o, ents, oents)
            except ValueError as ex:
                problems.append(f'{rel}: {ex}')
                continue
            raw, ents = collapsed, oents
            stats['inserted_panes'] += len(inserted['names'])

        # 2) Verify build_report.json writes match byte-for-byte
        if report is not None:
            if rel not in report:
                problems.append(f'{rel}: missing from build_report.json')
                continue
            writes = report[rel]['writes']
            logged = {w[0]: (1 if w[3].startswith('u8 ') else 4) for w in writes}
            for i in range(len(o)):
                if raw[i] != o[i]:
                    if not any(off <= i < off + ln for off, ln in logged.items()):
                        problems.append(f'{rel}: unlogged byte change at {i:#x}')
                        break
            for off, old, new, what in writes:
                got = raw[off] if what.startswith('u8 ') else struct.unpack_from('<f', raw, off)[0]
                if abs(got - new) > 1e-3 * max(1.0, abs(new)):
                    problems.append(f'{rel}: write {what!r} at {off:#x} not present (got {got}, expected {new})')
            stats['writes'] += len(writes)

        # 3) Re-parse every BFLYT and BFLAN cleanly, check part roots & animation invariants
        top_stem, flyts, part_stems, flans = classify_arc(raw, ents)
        _, oflyts, _, oflans = classify_arc(o, oents)

        # Ensure no part BFLAN was altered by a top-level shift
        for pst in part_stems:
            for anm, as0, ae0 in flans.get(pst, []):
                if raw[as0:ae0] != o[as0:ae0]:
                    problems.append(f'{rel}: part animation {anm} unexpectedly modified')
                parse_flan(raw, as0)
                stats['bflan'] += 1
            _, ps, pe, _, _, proot = flyts[pst]
            stats['bflyt'] += 1
            if (proot.sx, proot.sy) != (1.0, 1.0):
                problems.append(f'{rel}: part {pst} root scale ({proot.sx},{proot.sy}) != (1,1)')
            if brel == 'cursor/bin/cursor.arc' and pst == 'cursor_00':
                _, ops, ope, _, _, _ = oflyts[pst]
                if raw[ps:pe] != o[ops:ope]:
                    problems.append(f'{rel}: part {pst} unexpectedly modified')
                for p in proot.walk():
                    if (p.sx, p.sy) != (1.0, 1.0):
                        problems.append(f'{rel}: part {pst}:{p.name} scale ({p.sx},{p.sy}) != (1,1)')

        # Check top-level BFLANs: no RootPane anims, collect size-animated panes
        size_anim_panes = set()
        for anm, as0, _ in flans.get(top_stem, []):
            stats['bflan'] += 1
            for pn, is_mat, tmag, tgt, _, _ in parse_flan(raw, as0):
                if not is_mat and tmag == 'FLPA':
                    if pn == 'RootPane':
                        problems.append(f'{rel}: {anm} animates RootPane (target {tgt})')
                    if tgt in (8, 9):
                        size_anim_panes.add((pn, tgt))

        # 4) Top-level BFLYT geometry checks
        _, ts, _, lw, lh, root = flyts[top_stem]
        _, _, _, olw, olh, oroot = oflyts[top_stem]
        stats['bflyt'] += 1

        if abs(root.sy - 0.75) > 1e-4 or abs(root.sx - 1.0) > 1e-4:
            problems.append(f'{rel}: unexpected top-level root scale ({root.sx},{root.sy})')

        vis_half = lh / 2.0 / root.sy   # 720.0
        nb, ob = bounds(root), bounds(oroot)

        # 4a) Capture geometry check (fade_common_00.arc: C_capture_00 stays 1920x1080, use panes fill to 1440)
        for name, (c, x, y, hw, hh, crot, vis) in nb.items():
            if c.kind == 'cpt1':
                if abs(c.w - lw) > 0.5 or abs(c.h - lh) > 0.5:
                    problems.append(f'{rel}: capture source {name} resized to ({c.w},{c.h}); must stay ({lw},{lh})')
                stats['capture_sources'] += 1

        # 4b) Bounds check: no on-screen visual pane pushed past visible half-extent
        for name, (c, x, y, hw, hh, crot, vis) in nb.items():
            _, ox, oy, ohw, ohh, ocrot, ovis = ob[name]
            moved = abs(y - oy) > 0.01 or abs(hh - ohh) > 0.01
            if not moved:
                continue
            stats['moved_panes'] += 1
            if c.kind in VISUAL and vis and abs(crot % 180.0) < 1.0:
                was_in = abs(oy) + ohh / 2.0 <= lh / 2.0 + 1.0
                now_in = abs(y) + hh / 2.0 <= vis_half + 1.0
                if was_in and not now_in and hh < lh * 0.9:
                    problems.append(f'{rel}: {c.kind} {name} pushed off-screen: y {oy:.0f}->{y:.0f} h {hh:.0f}')

        # 4c) Central-drag regression check on shifted panes
        if report is not None:
            shifted = set()
            for _, _, _, what in report[rel]['writes']:
                if what.startswith('shift '):
                    shifted.add(what.split()[1])
            for sname in shifted:
                if (brel, sname) in REVIEWED_BLOCKS:
                    continue
                if sname not in nb:
                    continue
                c = nb[sname][0]
                for d in c.walk():
                    if d is c or d.kind not in VISUAL:
                        continue
                    _, ox, oy, ohw, ohh, _, ovis = ob[d.name]
                    if ovis and abs(oy) < 250.0:
                        problems.append(f'{rel}: shifted {sname} carries central {d.kind} {d.name} (orig y {oy:.0f})')

        # 4d) Full-width elements hugging the 16:9 edge should reach the 4:3 edge
        if brel not in EDGE_EXEMPT_LAYOUTS:
            for name, (c, x, y, hw, hh, crot, vis) in nb.items():
                _, ox, oy, ohw, ohh, ocrot, ovis = ob[name]
                if c.kind not in VISUAL or not ovis or ohh >= lh * 0.9 or ohw < lw * 0.5:
                    continue
                if abs(ocrot % 180.0) >= 1.0 or (brel, name) in EDGE_EXEMPT_PANES:
                    continue
                for sgn in (1, -1):
                    if abs(sgn * oy + ohh / 2.0 - lh / 2.0) <= 5.0 and abs(sgn * y + hh / 2.0 - vis_half) > 5.0:
                        problems.append(f'{rel}: {c.kind} {name} touched 16:9 edge (y {oy:.0f}) but not 4:3 edge (y {y:.0f})')

        # 4e) Fill coverage, centering, and no size animation on grown axis
        if report is not None:
            for line in report[rel]['notes']:
                if line.startswith('fill '):
                    parts = line.split()
                    n, mode = parts[1], parts[2]
                    c, x, y, hw, hh, crot, vis = nb[n]
                    if mode == 'rot90-w':
                        if abs(y) > 1.0 or hw / 2.0 < vis_half - 1.0:
                            problems.append(f'{rel}: rot90 fill {n} does not cover screen: y {y:.1f} half-w {hw/2:.1f}')
                        if (n, 8) in size_anim_panes:
                            problems.append(f'{rel}: rot90 fill {n} has SizeW animation')
                    else:
                        animated = any(w[3].startswith(f'fill-anim {n} ') for w in report[rel]['writes'])
                        if (not animated and (hh / 2.0 - abs(y)) < vis_half - 1.0) or (animated and hh / 2.0 < vis_half - 1.0):
                            problems.append(f'{rel}: fill {n} does not cover screen: y {y:.1f} half-h {hh/2:.1f}')
                        if (n, 9) in size_anim_panes:
                            problems.append(f'{rel}: fill {n} has SizeH animation')
                        if mode == 'uniform' and (n, 8) in size_anim_panes:
                            problems.append(f'{rel}: uniform fill {n} has SizeW animation')
                    stats['fill_panes'] += 1

        # 4h) A pane whose texture-pattern (FLTP) animation switches in a picture must keep its aspect:
        # if its height grew, its width must have grown by the same factor (startup_demo_00 P_00 shows the
        # 16:9 still behind the fading window; a height-only fill squeezed it for 2-3 frames at the handoff).
        mats_v = materials(raw, ts)
        anim_pics = collections.defaultdict(set)
        for anm, as0, _ in flans.get(top_stem, []):
            for mname, texs in flan_pattern_textures(raw, as0).items():
                anim_pics[mname] |= {t for t in texs if not t.startswith(PICTURE_EXEMPT_TEX)}
        for n, rec in nb.items():
            c = rec[0]
            if c.kind != 'pic1' or n not in ob:
                continue
            if not anim_pics.get(mats_v[struct.unpack_from('<H', raw, c.off + 100)[0]][0]):
                continue
            oc = ob[n][0]
            if abs(c.h - oc.h) > 0.5 and abs(c.w / oc.w - c.h / oc.h) > 1e-3:
                problems.append(f'{rel}: {n} switches to a picture by animation but was stretched '
                                f'{oc.w:.0f}x{oc.h:.0f} -> {c.w:.0f}x{c.h:.0f}')
            stats['anim_picture_panes'] += 1

        # 4i) Curated edge moves (EDGE_MOVED): each listed pane moved by exactly sign * edge step
        # (180 root-local units at the 0.75 root), and 0-listed panes did not move.
        step = vis_half - lh / 2.0
        for n, sgn in EDGE_MOVED.get(brel, {}).items():
            if n not in nb or n not in ob:
                problems.append(f'{rel}: EDGE_MOVED pane {n} not found')
                continue
            dy = nb[n][2] - ob[n][2]
            if abs(dy - sgn * step) > 0.01:
                problems.append(f'{rel}: {n} moved {dy:.1f}, expected {sgn * step:.1f}')
            stats['edge_moved_panes'] += 1

        # 4j) Flipped animation keys (EXPECTED_TY_KEYS)
        want = {k[1:]: v for k, v in EXPECTED_TY_KEYS.items() if k[0] == brel}
        if want:
            found = {}
            for anm, as0, _ in flans.get(top_stem, []):
                for pn, is_mat, tmag, tgt, _, keys in parse_flan(raw, as0):
                    if not is_mat and tmag == 'FLPA' and tgt == 1:
                        for q in keys:
                            if (anm, pn, round(q.frame, 1)) in want:
                                found[(anm, pn, round(q.frame, 1))] = q.value
            for key, v in want.items():
                if key not in found:
                    problems.append(f'{rel}: expected TY key {key} not found')
                elif abs(found[key] - v) > 0.01:
                    problems.append(f'{rel}: TY key {key} is {found[key]:.1f}, expected {v:.1f}')
                stats['flipped_keys'] += 1

        # 4f) Bottom-anchored SY-animated wipe backgrounds (build.py BOTTOM_WIPE_FILL, saved at SY 0):
        # fully extended (SY 1, centred unscaled parent) the pane must reach both visible edges.
        if report is not None:
            for line in report[rel]['notes']:
                if line.startswith('bgwipe '):
                    n = line.split()[1]
                    c = nb[n][0]
                    if (c.origin >> 2) & 3 != 2:
                        problems.append(f'{rel}: bgwipe {n} is not bottom-anchored')
                    bottom, top = c.ty, c.ty + c.h
                    if bottom > -vis_half + 0.5 or top < vis_half - 0.5:
                        problems.append(f'{rel}: bgwipe {n} spans y {bottom:.0f}..{top:.0f}, '
                                        f'needs {-vis_half:.0f}..{vis_half:.0f}')
                    stats['wipe_panes'] += 1

        # 4g) Video-site page re-laid out for 4:3 (build.py VIDEO_SITE_43), checked on the shipped bytes:
        # every page piece (the page pane and its inserted children) shows a texture rectangle at one common
        # scale (no stretching), stays on screen, and the header spans the full width; the window picture is
        # an undistorted 4:3 crop; the window starts exactly on the column's player area and ends covering
        # the screen exactly.
        if report is not None and inserted is None and any(x.startswith('insert ') for x in report[rel]['notes']):
            problems.append(f'{rel}: build_report.json lists inserted panes but the archive has none')
        if inserted is not None:
            nlw, nlh, nroot = parse_flyt(raw_new, ents_new[inserted['flyt']][0])
            nby = {q.name: q for q in nroot.walk()}
            page = nby[inserted['parent']]
            kids = [nby[x] for x in inserted['names']]
            if [q.name for q in page.children] != inserted['names'] or not (raw_new[page.off + 8] & 2):
                problems.append(f'{rel}: site43 children/influenced-alpha of {page.name} wrong')
            aw, ah = ob[page.name][0].w, ob[page.name][0].h      # page texture space = stock pane size
            scales, rects = set(), []
            for q in [page] + kids:
                uv = struct.unpack_from('<8f', raw_new, q.off + 104)
                u0, v0, u1, v1 = uv[0], uv[1], uv[6], uv[7]
                if not (uv[2] == u1 and uv[3] == v0 and uv[4] == u0 and uv[5] == v1 and 0 <= u0 < u1 <= 1 and 0 <= v0 < v1 <= 1):
                    problems.append(f'{rel}: site43 {q.name} UV not an axis-aligned rectangle: {uv}')
                    continue
                kx, ky = q.w / ((u1 - u0) * aw), q.h / ((v1 - v0) * ah)
                if abs(kx - ky) > 1e-4 or (q.sx, q.sy) != (1.0, 1.0) or q.rot != (0.0, 0.0, 0.0):
                    problems.append(f'{rel}: site43 {q.name} stretched (scale {kx:.4f} x {ky:.4f})')
                scales.add(round(kx, 4))
                cxq = q.tx + (page.tx if q is not page else 0.0)
                cyq = q.ty + (page.ty if q is not page else 0.0)
                rects.append((q.name, cxq - q.w / 2, cyq + q.h / 2, cxq + q.w / 2, cyq - q.h / 2))
            if len(scales) != 1:
                problems.append(f'{rel}: site43 pieces use different scales {sorted(scales)}')
            for nm_, l_, t_, r_, b_ in rects:
                if l_ < -lw / 2 - 0.5 or r_ > lw / 2 + 0.5 or t_ > vis_half + 0.5 or b_ < -vis_half - 0.5:
                    problems.append(f'{rel}: site43 {nm_} off screen ({l_:.0f},{t_:.0f})..({r_:.0f},{b_:.0f})')
            heads = [r for r in rects if abs(r[2] - vis_half) < 0.5]
            if not heads or min(r[1] for r in heads) > -lw / 2 + 0.5 or max(r[3] for r in heads) < lw / 2 - 0.5:
                problems.append(f'{rel}: site43 header does not span the screen width')
            # window
            win = next(q for q in nroot.walk() if q.name != page.name and any(k.name == 'P_bg_mv_00' for k in q.children))
            pic = next(k for k in win.children if k.name == 'P_bg_mv_00')
            uv = struct.unpack_from('<8f', raw_new, pic.off + 104)
            opic = ob['P_bg_mv_00'][0]
            if abs((pic.w / pic.h) - (uv[6] - uv[0]) / (uv[7] - uv[1]) * opic.w / opic.h) > 1e-4 or abs(pic.w / pic.h - 4 / 3) > 1e-4:
                problems.append(f'{rel}: site43 window picture is not an undistorted 4:3 crop ({pic.w:.0f}x{pic.h:.0f}, UV {uv})')
            first, last = {}, {}
            for anm, as0, _ in flans.get(top_stem, []):
                for pn, is_mat, tmag, tgt, _, keys in parse_flan(raw, as0):
                    if pn == win.name and not is_mat and tmag == 'FLPA':
                        first[tgt] = min(keys, key=lambda k: k.frame).value
                        last[tgt] = max(keys, key=lambda k: k.frame).value
            ou0, ov0, ou1, ov1 = (struct.unpack_from('<8f', raw_new, page.off + 104)[i] for i in (0, 1, 6, 7))
            oc = ob[win.name][0]
            # stock window rect in page texture space (stock page is centred, 1:1)
            pl, pr = aw / 2 + oc.tx - opic.w * oc.sx / 2, aw / 2 + oc.tx + opic.w * oc.sx / 2
            pt, pb = ah / 2 - oc.ty - opic.h * oc.sy / 2, ah / 2 - oc.ty + opic.h * oc.sy / 2
            pl, pr = max(pl, ou0 * aw), min(pr, ou1 * aw)
            kk = scales.pop() if len(scales) == 1 else 4 / 3
            ex_l = page.tx - page.w / 2 + (pl - ou0 * aw) * kk
            ex_t = page.ty + page.h / 2 - (pt - ov0 * ah) * kk
            ex = (ex_l + (pr - pl) * kk / 2, ex_t - (pb - pt) * kk / 2, (pr - pl) * kk, (pb - pt) * kk)
            got = (first.get(0, win.tx), first.get(1, win.ty), pic.w * first.get(6, win.sx), pic.h * first.get(7, win.sy))
            if any(abs(a_ - b_) > 0.05 for a_, b_ in zip(got, ex)):
                problems.append(f'{rel}: site43 window starts at {tuple(round(x, 2) for x in got)}, '
                                f'player area is {tuple(round(x, 2) for x in ex)}')
            end = (last.get(0, win.tx), last.get(1, win.ty), pic.w * last.get(6, win.sx), pic.h * last.get(7, win.sy))
            if any(abs(a_ - b_) > 0.05 for a_, b_ in zip(end, (0.0, 0.0, lw, 2 * vis_half))):
                problems.append(f'{rel}: site43 window ends at {tuple(round(x, 2) for x in end)}, not the full 4:3 screen')
            stats['site43_pieces'] += len(rects)

    if report is not None:
        missing = sorted(set(report) - seen)
        for m in missing:
            problems.append(f'{m}: present in build_report.json but missing from output directory')

    if stats['archives'] == 0:
        problems.append('No .arc archives found in output directory')

    print(dict(stats))
    print(f'{len(problems)} problem(s)')
    for p in problems[:80]:
        print('  ' + p)
    if len(problems) > 80:
        print(f'  ... and {len(problems) - 80} more')
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main(sys.argv[1:])
