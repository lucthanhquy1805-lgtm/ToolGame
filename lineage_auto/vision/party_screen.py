"""rc12.5: the party leader's crown ON SCREEN - the small gold crown the client draws over the leader's HP bar.

The minimap crown (vision/party_minimap) hides under our own arrow when we stand within ~3 steps of the leader
(mG1RN30H/20261130_020417: 24 of 28 leader_steps null; 021013 f_00113: on top of the wizard, nothing read), and
next to the arrow it read a constant 3.5 steps E or W -> the walk home clicked E/W/E/W for 15 s. On screen the
member bar is a 1-2 px red line 64-66 px wide, centred on its character. How high over the character it sits
depends on the sprite: ours (prince) BAR_ABOVE 89 px, the wizard leader of both machines 137 px (184 frames where
the minimap read the crown >= 5 steps away: screen - minimap dx 0-1 px, dy 46-48 px). LeaderHome learns the
leader's own height from those pairs (``BAR_DY`` is the start value).
"""
import cv2
import numpy as np

from . import minimap

BAR_W = (55, 75)  # px at 1280 (64-66 measured)
BAR_ABOVE = 89  # own bar y 289-294 over the character at y 380 (021013 / 020417)
BAR_DY = 137  # the leader's bar -> its character (the wizard of m6TSP63T / mG1RN30H), px at 1280
CROWN_UP = (24, 4)  # the crown sits 8-20 px over its bar
CROWN_DX = 14  # crown centre within this of the bar centre
CROWN_MIN = 12  # gold px (hue 20-32, sat >= 85, val >= 180; the ground is hue 12-17, val <= 190)
PLAY_H = 760  # below: chat / HUD
PANEL_X = 130  # rc13.8: left of this is the party panel - its own crown is not the leader on the ground


def find(frame, char=None):
    """(x, y) client px of the centre of the crowned member bar (the leader's), or None. Our own bar is skipped."""
    if frame is None:
        return None
    h, w = frame.shape[:2]
    f = w / minimap.BASE_W
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[:int(PLAY_H * f), :, :3]), cv2.COLOR_BGR2HSV)
    hh, ss, vv = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    red = (((hh >= 168) | (hh <= 4)) & (ss >= 110) & (vv >= 170)).astype(np.uint8)
    red = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((1, max(3, int(15 * f))), np.uint8))
    gold = (hh >= 20) & (hh <= 32) & (ss >= 85) & (vv >= 180)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(red)
    best = None
    for i in range(1, n):
        x, y, bw, bh = (int(v) for v in st[i][:4])
        if not (BAR_W[0] * f <= bw <= BAR_W[1] * f) or bh > 4:
            continue
        cx = x + bw / 2
        if cx < PANEL_X * f:
            continue  # rc13.8: the party panel's own bars / crown
        if char is not None and abs(cx - char[0]) <= 6 * f and abs(y + BAR_ABOVE * f - char[1]) <= 8 * f:
            continue  # our own bar
        y0, y1 = max(0, int(y - CROWN_UP[0] * f)), max(0, int(y - CROWN_UP[1] * f))
        x0, x1 = max(0, int(cx - CROWN_DX * f)), int(cx + CROWN_DX * f)
        score = int(gold[y0:y1, x0:x1].sum())
        if score >= CROWN_MIN * f * f and (best is None or score > best[0]):
            best = (score, (int(round(cx)), y))
    return best[1] if best else None


def vec_of(p, char, client_w, bar_dy=BAR_DY):
    """(dx, dy) minimap px from the character to a crown point ``p`` already found."""
    if p is None or char is None:
        return None
    f = client_w / minimap.BASE_W
    k = minimap.SCALE * f  # client px per minimap px
    return (p[0] - char[0]) / k, (p[1] + bar_dy * f - char[1]) / k


def vec(frame, char, bar_dy=BAR_DY):
    """(dx, dy) minimap px (party_minimap.read units) from the character to the crowned member, or None."""
    if frame is None:
        return None
    return vec_of(find(frame, char), char, frame.shape[1], bar_dy)
