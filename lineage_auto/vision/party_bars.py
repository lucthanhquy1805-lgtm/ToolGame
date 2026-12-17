"""rc12.3: party members on screen, from the small HP bar the client draws over every party member's head.

Monsters get no bar in this client; party members get a 70 px (at 1280) bar: a 1 px black frame, then 4 rows of
magenta-red (H ~172-176, S 145-240) filled from the left by their HP. Our own bar has the blue MP bar right under
it (mSKCU724/r191609 f_00003: a member's bar at y 271-274 over x 565-634, ours at 293-296 with blue at 297-300,
the character anchor (640, 380) 86 px under ours). A member's body anchor = bar left + BAR_W / 2, bar top + BODY_DY.
"""
import functools
import os

import cv2
import numpy as np

BASE_W = 1280
HUE = (166, 180)
SAT = 120
VAL = 50
BAR_W = 70
BAR_H = (3, 6)  # red rows of one bar
MIN_RED = 4  # px of red at the left (a member near 0 HP still shows a sliver)
BODY_DY = 86  # bar top -> body anchor (the character's own bar sits 86 px over CHAR)
FRAME_V = 60  # the black frame row above the red
OWN_DY = 14  # our own bar sits 86-95 px over the character anchor (r191609 f_00003 / f_00070)


def _red_bars(frame):
    """(hsv, [(x, y, w, h, mp_under)]): the framed red bar pieces of a frame (members / head_bars)."""
    h = frame.shape[0]
    f = frame.shape[1] / BASE_W
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[:, :, :3]), cv2.COLOR_BGR2HSV)
    hh, ss, vv = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    mask = ((hh >= HUE[0]) & (hh <= HUE[1]) & (ss >= SAT) & (vv >= VAL)).astype(np.uint8)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if not (BAR_H[0] <= bh <= BAR_H[1] * f + 1 and MIN_RED * f <= bw <= (BAR_W + 2) * f and area >= 0.8 * bw * bh):
            continue
        if y < 1 or vv[y - 1, x:x + bw].mean() > FRAME_V:
            continue  # no black frame over it: some red thing in the scene
        below = hsv[min(h - 1, y + bh + 1), x:x + bw]
        mp = bool((np.abs(below[:, 0].astype(int) - 106) <= 8).mean() > 0.5 and below[:, 1].mean() > 150)
        out.append((int(x), int(y), int(bw), int(bh), mp))
    return hsv, out


OWN_TIGHT_PX = 10  # rc13.11.46: our own bar's centre is within this of (char x, char y - BODY_DY)


def head_bars(frame, char=None):
    """rc13.11.46 Fix 1: [(centre x, top y)] of every party HP bar on screen but OUR own (the blue MP bar under it, or
    its centre within OWN_TIGHT_PX of our bar's place). Unlike members() a member's bar next to ours stays in
    (231147 f_00051: a member's bar 37 px right of ours, 13 px higher, is the person a box was drawn on)."""
    if frame is None:
        return []
    f = frame.shape[1] / BASE_W
    out = []
    for x, y, bw, _bh, mp in _red_bars(frame)[1]:
        cx = x + bw / 2.0
        own = char is not None and abs(cx - char[0]) <= OWN_TIGHT_PX * f and abs(
            y - (char[1] - BODY_DY * f)) <= OWN_TIGHT_PX * f
        if not (mp or own):
            out.append((cx, y))
    return out


def members(frame, char=None):
    """[(x, y)] body anchors (client px) of the OTHER party members on screen; ours (blue bar under it) is left out."""
    if frame is None:
        return []
    f = frame.shape[1] / BASE_W
    bars = []
    for x, y, bw, _bh, mp in _red_bars(frame)[1]:
        if mp:
            continue  # the blue MP bar under it: our own
        if (char is not None and abs(y - (char[1] - BODY_DY * f)) <= OWN_DY * f
                and x < char[0] + BAR_W * f / 2 + 2 and x + bw > char[0] - BAR_W * f / 2 - 2):
            continue  # ours, whatever covers it (f_00009: a hovered monster's name cut it in pieces)
        bars.append((int(x), int(y)))
    out = []
    for x, y in sorted(bars):  # a name drawn over a bar cuts it in pieces (f_00010): one member per bar
        if any(abs(y - y0) <= 3 and 0 <= x - x0 <= BAR_W * f for x0, y0 in out):
            continue
        out.append((x, y))
    return [(int(x + BAR_W * f / 2), int(y + BODY_DY * f)) for x, y in out]


# rc13.2: a party member's NAME on screen is blue text: glyphs 15-20 px tall in
# H 116-126 (m6TSP63T/20261201_152244 f_00180 "길이": 488 px); the MP bars share the colour but are 4-5 px tall.
SCREEN_NAME_BOX = (-120, -140, 120, 20)  # around the mouse
NAME_GLYPH_H = 12
NAME_MIN_AREA = 150
NAME_HUE, NAME_SAT = (116, 126), 180
NAME_DX, NAME_DY = 45, (-70, 0)  # name line centre from the mouse: f_00180 "길이" +30 px right, 27 px up


def name_near(frame, x, y):
    """rc13.2: a party member's blue name near the mouse at (x, y) = the hover is on a member, not a monster."""
    if frame is None:
        return False
    h, w = frame.shape[:2]
    x0, y0 = max(0, int(x) + SCREEN_NAME_BOX[0]), max(0, int(y) + SCREEN_NAME_BOX[1])
    x1, y1 = min(w, int(x) + SCREEN_NAME_BOX[2]), min(h, int(y) + SCREEN_NAME_BOX[3])
    if x1 <= x0 or y1 <= y0:
        return False
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2HSV)
    # the name's blue is H 119-122 / S 193-255; blue clothes read H 105-114 (010936 f_00001, 011014 f_00394)
    mask = ((hsv[..., 0] >= NAME_HUE[0]) & (hsv[..., 0] <= NAME_HUE[1]) & (hsv[..., 1] > NAME_SAT)
            & (hsv[..., 2] > 90)).astype(np.uint8)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(cv2.dilate(mask, np.ones((3, 3), np.uint8)))
    # only glyphs right over the mouse: a leader's name is always drawn, often next to the monster we hover
    # (152244 f_00002 / f_00046 / f_00086, 153638 f_00059: "마도활" 60-100 px off an orc / a spider)
    glyphs = [(x0 + st[i][0] + st[i][2] / 2 - x, int(st[i][4])) for i in range(1, n) if st[i][3] >= NAME_GLYPH_H
              and NAME_DY[0] <= y0 + st[i][1] + st[i][3] / 2 - y <= NAME_DY[1]]
    area = sum(a for _dx, a in glyphs)
    # the line's area-weighted centre: f_00180 "길이" +30 px, f_00002 "마도활" next to an orc -54 px
    return area >= NAME_MIN_AREA and abs(sum(dx * a for dx, a in glyphs) / area) <= NAME_DX


# ---- Giai đoạn B/C: the party PANEL (left, under the minimap), measured on records_game/mage_video (1280x960) ----
# Row i (0 = us) is 48 px under the one above: frame top 293 + 48 i, the HP bar's first row 320 (us, the MP bar
# under it at 327) / 326 + 48 i, bar x 80-204 (125 px). The selected member gets a yellow frame from x 27 to 214,
# rows top..top+43. A member out of range is drawn grey: name and class icon lose their colour.
# rc13.11.21: no fixed row count - rows are read down to PANEL_BOTTOM (the map name label at y ~733 and the HUD at ~758,
# 20261208_193955 f_00005): 9 rows fit at 1280x960 (us + 8). A row is a member only over the dark class icon box
# (median V 35-67 on real rows, the scene 83-164) with a bar under it. More members than fit = rows_hidden().
PANEL_TOP, PANEL_PITCH = 293, 48
PANEL_BOTTOM = 730
ICON_DARK_V = 75
PANEL_X = (27, 214)
ROW_H = 43
BAR_X, BAR_LEN = 80, 125
SELF_BAR_Y, BAR_Y0, MP_DY = 320, 326, 7
ICON_BOX = (32, 70, 6, 40)  # x0, x1, dy0, dy1 from the row top
GOLD_MIN = 30  # gold px of a coloured class icon (grey rows read 0-2, coloured 200+)
BAR_START = 3  # px: a living member's bar is red from its left end
FRAME_SHARE = 0.75  # share of the frame's top and bottom line that is yellow
# rc13.11.8 A1 (m7AJBUJV/20261206_052929: a poisoned member's bar turns GREEN - the row vanished for 30 s, no heal):
# the bar's filled part is read whatever its colour. The empty track reads V 26-45 (mage_video), a fill V > 90. A
# non-red fill counts only as a solid block (all 4 rows over its first FILL_RUN px) followed by a dark track - a
# dialog's yellow text over the panel (mage_video m_0170, H 34) is neither. status "poison" = green, else "h<hue>".
FILL_S, FILL_V = 100, 80
FILL_RUN = 3
TRACK_DARK_V, TRACK_DARK_SHARE = 60, 0.9
POISON_HUE = (36, 95)


def _red(px):
    return ((px[..., 0] <= 8) | (px[..., 0] >= 170)) & (px[..., 1] > 120) & (px[..., 2] > 90)


def _fill(px):
    return (px[..., 1] > FILL_S) & (px[..., 2] > FILL_V)


def _status_fill(strip):
    """rc13.11.8 A1: (filled columns, status) of a bar that is not red, or None when it is no bar."""
    fill = _fill(strip)
    solid = fill.all(0)
    run = int(solid.argmin()) if not solid.all() else solid.size
    if run < FILL_RUN:
        return None
    hue = int(np.median(strip[..., 0][fill]))
    filled = fill.any(0)
    end = int(len(filled) - filled[::-1].argmax()) if filled.any() else 0
    tail = strip[:, end:, 2]
    if tail.size and (tail.max(0) <= TRACK_DARK_V).mean() < TRACK_DARK_SHARE:
        return None  # bright bits past the fill: text over the panel, not a bar
    if filled[:end].mean() < TRACK_DARK_SHARE:
        return None  # holes in the "fill": glyphs
    return end, "poison" if POISON_HUE[0] <= hue <= POISON_HUE[1] else f"h{hue}"


def _yellow(px):
    return (np.abs(px[..., 0].astype(int) - 28) < 8) & (px[..., 1] > 120) & (px[..., 2] > 150)


# rc13.1: the NAME as a picture, to keep a member's own buff list when the rows move. The text sits in a fixed box over
# the HP bar (the scene shows through the panel). A grey name (out of range) is not read.
# rc13.11.17 (mLQC72HT: the old mask - any bright px - stored grass, sand and a white scene with the name, so no member
# was known again in the next place): only the letters are kept - the name's own colour (white / the leader's orange /
# poison green, whichever has the most px next to the black outline), in parts no bigger than a letter, from the left
# edge up to the first gap over NAME_GAP. Two names are compared letter by letter (CELL px) and the WORST letter counts:
# "길이" / "길이다", "따랑해형" / "따랑해영아" share all the others. Real frames of 5 members (1221 pairs of one member over
# sand, grass, night, poison, the yellow frame): >= 0.87; 5107 pairs of two members: <= 0.41.
# rc13.11.21 (user: "a long name is not read"): the box goes on to x 330 past the bar's end (206: 126 px = 6 syllables
# at most, 따랑해영아 = 5 already ends at x ~180); a gap ends the name only past one syllable (NAME_GAP 22, a space
# between two words is ~8). Pictures saved before are OLD_NAME_W wide: read back padded, and a name that touches its
# box's right edge (``sig_cut``) is compared on the part both show (whole CELLs) - it is the same member, not a new one.
NAME_BOX = (80, 330, 28, 3)  # x0, x1, from bar-y - 28 to bar-y - 3
OLD_NAME_W = 126
NAME_ROWS = (1, 22)  # rows of the box that hold text
NAME_GAP = 22
PART_GAP = 3  # columns apart: a new part of the name (a syllable or one of its jamo side by side)
PART_H, PART_PX = 8, 12  # a later part is more name only this tall and this full (scene dots past it are not)
CUT_PX = 3
LETTER = (22, 20, 3)  # biggest w, h and smallest area of one part of a letter
OUTLINE_V = 70
SIG_MIN_PX = 15
CELL, CELL_MIN = 20, 12
SIG_SAME = 0.7


def _letters(mask):
    """The parts of ``mask`` small enough for a letter, from the left up to the first gap."""
    _n, lab, st, _c = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    keep = (st[:, 2] <= LETTER[0]) & (st[:, 3] <= LETTER[1]) & (
        (st[:, 4] >= LETTER[2]) | (st[:, 0] + st[:, 2] >= mask.shape[1]))  # a cut part keeps its few pixels
    keep[0] = False
    out = keep[lab]
    # runs of columns with ink, split at gaps over PART_GAP; the first run is the name's start, a later run goes on
    # only within NAME_GAP and only when it looks like a syllable (scene dots past the name do not)
    cols = np.flatnonzero(out.sum(0) >= 2)
    end, start = -1, None
    for x in list(cols) + [10 ** 6]:
        if start is not None and x - prev > PART_GAP:
            run = out[:, start:prev + 1]
            ys = np.flatnonzero(run.any(1))
            edge = prev >= out.shape[1] - CUT_PX  # a letter cut by the box's edge is any size
            if end >= 0 and start - end > NAME_GAP:
                break
            # a small part (a faint ㅇ under the selection frame, a scene dot) never ends the name, it only does not
            # stretch it: the next real part within NAME_GAP still counts (mage_video s_017 길이)
            if end < 0 or edge or (ys[-1] - ys[0] + 1 >= PART_H and run.sum() >= PART_PX):
                end = prev
            start = None
        if start is None:
            start = x
        prev = x
    out[:, max(end, 0) + 1:] = False
    if end < 0:
        out[:] = False
    return out


def _name_mask(hsv, by, f):
    x0, x1, dy0, dy1 = NAME_BOX
    b = hsv[by - round(dy0 * f):by - round(dy1 * f), round(x0 * f):round(x1 * f)]
    if f != 1.0:
        b = cv2.resize(b, (x1 - x0, dy0 - dy1), interpolation=cv2.INTER_NEAREST)
    hue, sat, val = (b[..., i].astype(int) for i in range(3))
    outline = cv2.dilate((val < OUTLINE_V).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    best = None
    for ink in ((val > 165) & (sat < 36), (val > 120) & (hue >= 17) & (hue <= 26) & (sat > 125),
                (val > 150) & (hue >= 44) & (hue <= 68) & (sat > 45) & (sat < 150)):
        ink[:NAME_ROWS[0]] = ink[NAME_ROWS[1]:] = False
        m = _letters(ink)
        score = int((m & outline).sum())
        if best is None or score > best[0]:
            best = (score, m)
    return best[1] if best[1].sum() >= SIG_MIN_PX else None


def _sig_str(mask):
    return np.packbits(mask.astype(np.uint8).flatten()).tobytes().hex()


def _sig_w(sig):
    """Width of the box a stored name was cut from (NAME_BOX now, OLD_NAME_W before rc13.11.21), None = no picture."""
    h = NAME_BOX[2] - NAME_BOX[3]
    n = len(sig or "") * 4
    for w in (NAME_BOX[1] - NAME_BOX[0], OLD_NAME_W):
        if n == -(-w * h // 8) * 8:
            return w
    return None


@functools.lru_cache(maxsize=4096)
def _sig_bits(sig):
    w = _sig_w(sig)
    if w is None:
        return None
    try:
        bits = np.unpackbits(np.frombuffer(bytes.fromhex(sig), np.uint8))[:w * (NAME_BOX[2] - NAME_BOX[3])]
    except (ValueError, TypeError):
        return None
    img = np.zeros((NAME_BOX[2] - NAME_BOX[3], NAME_BOX[1] - NAME_BOX[0]), np.uint8)
    img[:, :w] = bits.reshape(-1, w) * 255
    img.flags.writeable = False
    return img


def sig_image(sig):
    """The name's mask (0/255, NAME_BOX size; an old narrower picture padded) from its stored string; None for "" /
    "self"."""
    img = _sig_bits(sig) if isinstance(sig, str) else None
    return None if img is None else img.copy()


def sig_cut(sig):
    """The width the name is cut at when its letters run into its box's right edge (more name than the box), else
    None."""
    w, img = _sig_w(sig) if isinstance(sig, str) else None, _sig_bits(sig) if isinstance(sig, str) else None
    if img is None or w is None:
        return None
    return w if img[:, w - CUT_PX:w].any() else None


def _cells(*masks):
    for x in range(0, masks[0].shape[1], CELL):
        yield [m[:, x:x + CELL] for m in masks]


@functools.lru_cache(maxsize=4096)
def sig_similarity(a, b):
    """The worst letter's correlation (-1..1) of two names; 0 when either is not a picture or one has a letter more."""
    ia, ib = sig_image(a), sig_image(b)
    if ia is None or ib is None:
        return 0.0
    cut = [c for c in (sig_cut(a), sig_cut(b)) if c]
    if cut:  # rc13.11.21: one of them is cut at its box's edge - the whole letters both show
        lim = min(cut) // CELL * CELL
        ia, ib = ia[:, :lim], ib[:, :lim]
    fa, fb = (cv2.GaussianBlur(i.astype(np.float32), (3, 3), 0) for i in (ia, ib))
    out = []
    for p, q, va, vb in _cells(ia, ib, fa, fb):
        na, nb = int((p > 0).sum()), int((q > 0).sum())
        if max(na, nb) < CELL_MIN:
            continue
        if min(na, nb) < CELL_MIN / 2:
            return 0.0
        va, vb = va - va.mean(), vb - vb.mean()
        den = float(np.sqrt((va * va).sum() * (vb * vb).sum()))
        out.append(float((va * vb).sum() / den) if den else 0.0)
    return min(out, default=0.0)


# rc13.11.17: a name saved by an older build has the scene in it - sig_similarity cannot know it again. A clean name IS
# in such a picture when its letters are bright there and the px around them dark (worst letter; mLQC72HT's 8 pictures:
# the right name 0.78-0.98, another 0.23 at most - except a name that starts like it, "길이" in "길이다": the tail test).
OLD_SAME = 0.6
TAIL_H = 17  # a part this tall right after the name = the old picture's name goes on


@functools.lru_cache(maxsize=4096)
def in_old_sig(sig, old):
    """True when the clean name ``sig`` is the one in ``old``, a picture saved by a build before rc13.11.17."""
    ia, io = sig_image(sig), sig_image(old)
    if ia is None or io is None or not ia.any():
        return False
    ia, io = ia > 0, io > 0
    ring = (cv2.dilate(ia.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~ia
    score = min((float(o[p].mean() - o[r].mean()) for p, r, o in _cells(ia, ring, io)
                 if p.sum() >= CELL_MIN and r.any()), default=0.0)
    end = sig_width(sig)
    _n, _lab, st, _c = cv2.connectedComponentsWithStats(io[:, end + 2:end + 2 + LETTER[0]].astype(np.uint8),
                                                        connectivity=4)
    goes_on = any(TAIL_H <= h <= LETTER[1] and w <= LETTER[1] for _x, _y, w, h, _a in st[1:])
    return score >= OLD_SAME and not goes_on


def sig_width(sig):
    """Columns of the name's picture up to its last letter."""
    img = sig_image(sig)
    cols = np.flatnonzero(img.any(0)) if img is not None else ()
    return int(cols[-1]) + 1 if len(cols) else 0


def row_top(i, f=1.0):
    return round((PANEL_TOP + PANEL_PITCH * i) * f)


def bar_y(i, f=1.0):
    return round((SELF_BAR_Y if i == 0 else BAR_Y0 + PANEL_PITCH * i) * f)


def max_rows(h=None, f=1.0):
    """Rows whose bar fits over PANEL_BOTTOM (and the frame's bottom): 9 at 1280x960."""
    bottom = min(PANEL_BOTTOM * f, h if h is not None else 1e9)
    n = 0
    while bar_y(n, f) + 4 * f < bottom:
        n += 1
    return n


def rows_hidden(rows, h=None, f=1.0):
    """rc13.11.21: True when the last row that fits holds a member - more may stand under it, never read."""
    last = max_rows(h, f) - 1
    return any(r["row"] == last for r in rows)


def row_click(i, f=1.0):
    """Client point on member ``i``'s name (a click there selects the member; it never walks)."""
    return round(130 * f), row_top(i, f) + round(18 * f)


def read_panel(frame):
    """[dict(row, hp, mp, status, grey, selected, name_key)] of the party panel, top (us) first; [] without a panel.

    hp / mp are 0-100 (mp only for row 0), name_key a small picture hash of the name (grey or white alike), sig the
    name picture (rc13.1, sig_similarity; "self" on row 0, None when grey / unreadable). status "" = a red bar,
    "poison" = green, "h<hue>" = another colour (rc13.11.8)."""
    if frame is None:
        return []
    h, w = frame.shape[:2]
    f = w / BASE_W
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[:, :, :3]), cv2.COLOR_BGR2HSV)
    x0, n = round(BAR_X * f), round(BAR_LEN * f)
    rows = []
    ix0, ix1, iy0, iy1 = (round(v * f) for v in ICON_BOX)
    for i in range(max_rows(h, f)):
        top = row_top(i, f)
        by = bar_y(i, f)
        if float(np.median(hsv[top + iy0:top + iy1, ix0:ix1, 2])) > ICON_DARK_V:
            continue  # rc13.11.21: no dark class icon box = the scene, no row (rows past the last member)
        strip = hsv[by:by + 4, x0:x0 + n]
        red = _red(strip).any(0)
        hp, status = int(red.sum()), ""
        if not red[:BAR_START].any():
            other = _status_fill(strip)  # rc13.11.8 A1: a green (poison) / other coloured bar keeps its row
            if other is None:
                continue  # no fill at the bar's start = nobody alive on this row (night ground is as dark as a track)
            hp, status = other
        name = hsv[top + round(4 * f):by - 2, x0:x0 + n]
        icon = hsv[top + iy0:top + iy1, ix0:ix1]
        gold = int(((np.abs(icon[..., 0].astype(int) - 25) < 10) & (icon[..., 1] > 100) & (icon[..., 2] > 120)).sum())
        mp = None
        if i == 0:
            mpx = hsv[by + round(MP_DY * f):by + round((MP_DY + 4) * f), x0:x0 + n]
            mp = round(100.0 * ((np.abs(mpx[..., 0].astype(int) - 110) < 15) & (mpx[..., 1] > 120)
                                & (mpx[..., 2] > 90)).any(0).sum() / n)
        fx0, fx1 = round(PANEL_X[0] * f), round(PANEL_X[1] * f)
        band = lambda y: _yellow(hsv[max(0, y - 1):y + 2, fx0:fx1]).any(0).mean()  # noqa: E731
        selected = band(top) >= FRAME_SHARE and band(top + round(ROW_H * f)) >= FRAME_SHARE
        mask = None if i == 0 or gold < GOLD_MIN else _name_mask(hsv, by, f)  # grey: the scene, not a name
        key = cv2.resize((name[..., 2] > 90).astype(np.uint8) * 255, (24, 6), interpolation=cv2.INTER_AREA)
        rows.append({"row": i, "hp": round(100.0 * hp / n), "mp": mp, "status": status,
                     "grey": gold < GOLD_MIN, "selected": bool(selected),
                     "name_key": "".join("1" if v > 96 else "0" for v in key.flatten()),
                     "sig": "self" if i == 0 else (_sig_str(mask) if mask is not None else None)})
    return rows


def selected_row(rows):
    return next((r["row"] for r in rows if r["selected"]), None)


# rc13.5: the class icon on row 1 of the party panel (us) - prince = crown, elf = wing, wizard = flask; cut from
# records_game/new/20261202_034542_hunt/f_00010 (data/class_icons). rc13.11.31: knight = the fist, cut from
# mG1RN30H/rc131130_1212_2120/20261212_231455_hunt/f_00050 row 7 (사랑을훔칠걸) - the only icon of the party that was
# none of the three known ones (shortcut: taken as the knight by elimination; no knight row confirmed by its name yet).
CLASS_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "class_icons")
CLASS_SCORE = 0.75  # rc13.6: 0.6 -> 0.75, and the best must beat the next by CLASS_MARGIN, else None (unsure)
CLASS_MARGIN = 0.2
# rc13.6 (mSKCU724 202202..203905: the elf 마도활 shows the flask, 0.86-0.88, like the wizard 길이다; m6TSP63T shows
# 마도활 with the flask too): an icon -> the classes it may stand for. A class in the list = no warning.
ICON_CLASSES = {"wizard": ("wizard", "elf"), "elf": ("elf",), "prince": ("prince",), "knight": ("knight",)}
_CLASS_ICONS = {}


def _gold(bgr):
    hsv = cv2.cvtColor(np.ascontiguousarray(bgr[:, :, :3]), cv2.COLOR_BGR2HSV)
    return (((np.abs(hsv[..., 0].astype(int) - 25) < 10) & (hsv[..., 1] > 100) & (hsv[..., 2] > 120))
            .astype(np.float32))


def _class_icons():
    if not _CLASS_ICONS and os.path.isdir(CLASS_ICON_DIR):
        for name in sorted(os.listdir(CLASS_ICON_DIR)):
            img = cv2.imread(os.path.join(CLASS_ICON_DIR, name))
            if img is not None:
                _CLASS_ICONS[os.path.splitext(name)[0]] = _gold(img)[3:-3, 3:-3]  # margin: +-3 px shift
    return _CLASS_ICONS


# rc13.11.30 (11 / 12): icons of the classes that fight in melee (the F6 split / the pull rotation count only these).
# rc13.11.31: the knight picture exists (data/class_icons/knight.png) - a knight member counts as melee.
MELEE_ICONS = ("prince", "knight")


def own_class(frame):
    """"prince" / "elf" / "wizard" from the class icon on OUR row of the party panel, or None (no panel / grey /
    no picture is close enough)."""
    return row_class(frame, 0)


def row_class(frame, row):
    """rc13.11.30: the class icon of party panel row ``row`` (0 = us) - own_class for any row."""
    if frame is None:
        return None
    f = frame.shape[1] / BASE_W
    x0, x1, dy0, dy1 = (round(v * f) for v in ICON_BOX)
    top = row_top(row, f)
    icon = frame[top + dy0:top + dy1, x0:x1]
    if icon.size == 0:
        return None
    if f != 1.0:
        icon = cv2.resize(icon, (ICON_BOX[1] - ICON_BOX[0], ICON_BOX[3] - ICON_BOX[2]))
    gold = _gold(icon)
    if gold.sum() < GOLD_MIN:
        return None
    scores = {k: float(cv2.matchTemplate(gold, t, cv2.TM_CCOEFF_NORMED).max()) for k, t in _class_icons().items()}
    ranked = sorted(scores.values(), reverse=True) + [0.0]
    best = max(scores, key=scores.get, default=None)
    sure = best is not None and scores[best] >= CLASS_SCORE and ranked[0] - ranked[1] >= CLASS_MARGIN
    return best if sure else None


def icon_fits(seen, cls):
    """rc13.6: the class set on the Main tab is final - only an icon that can NOT be that class says otherwise."""
    return seen is None or cls in ICON_CLASSES.get(seen, (seen,))
