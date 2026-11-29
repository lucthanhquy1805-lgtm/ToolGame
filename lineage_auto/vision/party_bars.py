"""rc12.3: party members on screen, from the small HP bar the client draws over every party member's head.

Monsters get no bar in this client; party members get a 70 px (at 1280) bar: a 1 px black frame, then 4 rows of
magenta-red (H ~172-176, S 145-240) filled from the left by their HP. Our own bar has the blue MP bar right under
it (mSKCU724/r191609 f_00003: a member's bar at y 271-274 over x 565-634, ours at 293-296 with blue at 297-300,
the character anchor (640, 380) 86 px under ours). A member's body anchor = bar left + BAR_W / 2, bar top + BODY_DY.
"""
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


def members(frame, char=None):
    """[(x, y)] body anchors (client px) of the OTHER party members on screen; ours (blue bar under it) is left out."""
    if frame is None:
        return []
    h, w = frame.shape[:2]
    f = w / BASE_W
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[:, :, :3]), cv2.COLOR_BGR2HSV)
    hh, ss, vv = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    mask = ((hh >= HUE[0]) & (hh <= HUE[1]) & (ss >= SAT) & (vv >= VAL)).astype(np.uint8)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(mask)
    bars = []
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if not (BAR_H[0] <= bh <= BAR_H[1] * f + 1 and MIN_RED * f <= bw <= (BAR_W + 2) * f and area >= 0.8 * bw * bh):
            continue
        if y < 1 or vv[y - 1, x:x + bw].mean() > FRAME_V:
            continue  # no black frame over it: some red thing in the scene
        below = hsv[min(h - 1, y + bh + 1), x:x + bw]
        if (np.abs(below[:, 0].astype(int) - 106) <= 8).mean() > 0.5 and below[:, 1].mean() > 150:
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
