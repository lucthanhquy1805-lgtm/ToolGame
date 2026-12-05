"""Giai đoạn B/C: the buffs on our own character - the icon column at the right edge of the client.

records_game/mage_video (1280x960): icons 56 px wide at x 1220-1276, 67 px apart from y 4 down, packed from the top
(an icon that runs out lets the ones under it move up). The buff's picture is the same art as its hotbar slot, so
the hotbar icon is matched on a white-glyph plane (vision.buff_icons): present 0.77-0.87, gone <= 0.60.
"""
from . import buff_icons

BASE_W = 1280
COLUMN = (1216, 1280, 0, 540)  # x0, x1, y0, y1 at 1280
MATCH = 0.7


def column(frame):
    h, w = frame.shape[:2]
    f = w / BASE_W
    x0, x1, y0, y1 = COLUMN
    return frame[round(y0 * f):min(h, round(y1 * f)), round(x0 * f):round(x1 * f)]


def score(frame, icon):
    if frame is None or icon is None:
        return 0.0
    return buff_icons.best_match_score(column(frame), icon, buff_icons.merge_buff_vision(None))


def has(frame, icon):
    """True when the buff drawn like ``icon`` is on us."""
    return score(frame, icon) >= MATCH


SLOT_Y0, SLOT_DY, SLOT_H = 4, 67, 56  # rc13.11.3: icon rows inside the column at 1280 (module docstring)
ICON_X = (6, 58)  # the 52 px picture inside the 64 px column (data/support/icons are 52 x 52)
NEW_DIFF = 25.0  # mean change of an icon row between two reads = something new there


def new_icon(before, after):
    """rc13.11.3 "capture icon": the 52 px picture of the icon row that changed most between two column crops
    (``column(frame)`` before / after a press by hand), None when nothing changed. Icons pack from the top, so a new
    one may also shift the rows under it - the biggest change wins; capture again if it took the wrong one."""
    import cv2
    if before is None or after is None or before.shape != after.shape:
        return None
    f = after.shape[1] / (COLUMN[1] - COLUMN[0])
    diff = cv2.absdiff(before, after).max(axis=2)
    best = None
    for i in range(16):
        y, h = round((SLOT_Y0 + SLOT_DY * i) * f), round(SLOT_H * f)
        if y + h > after.shape[0]:
            break
        d = float(diff[y:y + h].mean())
        if d >= NEW_DIFF and (best is None or d > best[0]):
            best = (d, y)
    if best is None:
        return None
    y, x0, x1 = best[1], round(ICON_X[0] * f), round(ICON_X[1] * f)
    return after[y + round(2 * f):y + round(54 * f), x0:x1].copy()
