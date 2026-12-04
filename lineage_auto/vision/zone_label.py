"""rc13.10.2: the zone label over the hotbar, bottom right ("Normal zone" white, "Combat zone" red, "Safety zone"
light blue in a village). Read by the colour of its bright text: 061327 f_00289-323 (해적섬 village) 31 % of the bright
pixels are blue, every other frame of 061327 / 012315 / 002114 (grass, sand, water behind the label) <= 1 %."""
import cv2
import numpy as np

ROI = (1100, 712, 1280, 748)  # x0, y0, x1, y1 at 1280x960
BRIGHT_V = 190
BLUE_H = (95, 125)
BLUE_S = 70
SAFETY_SHARE = 0.15
MIN_BRIGHT = 150  # fewer bright pixels = no label read (a dialog / loading screen)


def read(frame_bgr):
    """-> "safety" / "other", or None when no label text is seen."""
    if frame_bgr is None:
        return None
    h, w = frame_bgr.shape[:2]
    f = w / 1280.0
    crop = frame_bgr[int(ROI[1] * f):int(ROI[3] * f), int(ROI[0] * f):int(ROI[2] * f)]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    bright = hsv[..., 2] >= BRIGHT_V
    n = int(bright.sum())
    if n < MIN_BRIGHT * f * f:
        return None
    blue = bright & (hsv[..., 0] >= BLUE_H[0]) & (hsv[..., 0] <= BLUE_H[1]) & (hsv[..., 1] >= BLUE_S)
    return "safety" if blue.sum() / n >= SAFETY_SHARE else "other"


def is_safety(frame_bgr):
    return read(frame_bgr) == "safety"


__all__ = ["read", "is_safety", "np"]
