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
