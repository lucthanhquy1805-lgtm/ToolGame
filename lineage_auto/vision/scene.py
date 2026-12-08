"""rc13.11.17: is the character somewhere else now (return scroll, teleport)?

Patches of the new picture are searched anywhere in the old one, so a walk of a few steps or a moving monster is not a
change. Median of the patches' best match on 274 pairs 2-6 s apart of 4 hunts (fights, walks, night): >= 0.67 (2 % under
0.84); against pictures of another place (the 061327 village): <= 0.60.
"""
import cv2
import numpy as np

SAME = 0.63
W = 320  # both pictures at this width
AREA = (10, 178, 55, 320)  # y0, y1, x0, x1: the play area without the minimap / party panel / HUD
PATCH = (36, 60)  # h, w
AT = [(y, x) for y in (40, 90, 118) for x in (90, 150, 220)]


def _small(frame):
    f = W / frame.shape[1]
    gray = cv2.cvtColor(np.ascontiguousarray(frame[:, :, :3]), cv2.COLOR_BGR2GRAY)
    return cv2.GaussianBlur(cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), (3, 3), 0)


def similarity(before, now):
    a, b = _small(before)[AREA[0]:AREA[1], AREA[2]:AREA[3]], _small(now)
    return float(np.median([cv2.matchTemplate(a, b[y:y + PATCH[0], x:x + PATCH[1]], cv2.TM_CCOEFF_NORMED).max()
                            for y, x in AT]))


def changed(before, now):
    return similarity(before, now) < SAME
