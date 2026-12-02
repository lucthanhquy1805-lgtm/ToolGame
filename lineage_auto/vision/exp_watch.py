"""rc13.7: the HUD EXP % (e.g. "39.3343%", left of the chat, under LEV) changing = something died for us or the party.

No OCR: the white glyphs of a small crop are compared with the last read; TICK_PX changed glyph pixels = a tick.
A grab of the crop alone costs a few ms (combat._exp_crop).
"""
import cv2
import numpy as np

from ..winapi.window import ClientRect

# 1280x960: the EXP text sits at x 127-208, y 777-790 (mSKCU724/225134 f_00001)
ROI = (120, 772, 216, 796)
BASE = (1280, 960)
GLYPH_V = 170  # the digits are white on a dark bar
TICK_PX = 6


def roi(rect):
    """The EXP crop of the client ``rect`` as a screen ClientRect."""
    fx, fy = rect.w / BASE[0], rect.h / BASE[1]
    x0, y0, x1, y1 = (int(ROI[0] * fx), int(ROI[1] * fy), int(ROI[2] * fx), int(ROI[3] * fy))
    return ClientRect(rect.x + x0, rect.y + y0, max(1, x1 - x0), max(1, y1 - y0))


def crop(frame):
    """The EXP crop of a full client frame (replays / tests)."""
    h, w = frame.shape[:2]
    fx, fy = w / BASE[0], h / BASE[1]
    return frame[int(ROI[1] * fy):int(ROI[3] * fy), int(ROI[0] * fx):int(ROI[2] * fx)]


class ExpWatch:
    def __init__(self):
        self.mask = None

    def reset(self):
        self.mask = None

    def observe(self, img):
        """True when the EXP glyphs changed since the last read (the first read only sets the baseline)."""
        if img is None or not hasattr(img, "shape") or img.size == 0:
            return False
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        mask = gray >= GLYPH_V
        prev, self.mask = self.mask, mask
        if prev is None or prev.shape != mask.shape or not mask.any():
            return False
        return int(np.count_nonzero(prev ^ mask)) >= TICK_PX
