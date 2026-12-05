"""rc13.11.6: the chat INPUT line (bottom of the chat panel, right of the red "A" icon): closed / empty / text.

No real frame with the input box open was saved (06/12: 11,287 record frames + records_game/mage_video scanned, the
only bright line was a TeamViewer banner from x 735), so nothing fixed is known about the open box. The CLOSED line is
learned at run time instead: ``learn`` on a frame right after a proven cast (a key reached the game = the box was
closed). A read that differs from it by DIFF_OPEN = open; new bright glyph pixels over TEXT_PX = text typed in it.
No baseline yet = None (unsure): the caller then does NOT press Enter (Enter on a closed box opens it).
"""
import cv2
import numpy as np

BASE_W = 1280
LINE = (250, 932, 700, 958)  # x0, y0, x1, y1 at 1280x960: right of the "A" icon, left of overlays (TeamViewer at 735)
DIFF_OPEN = 12.0  # mean abs grey difference against the learned closed line
BRIGHT = 170
TEXT_PX = 40  # new bright px: typed text (a caret is a 1-2 px line, ~26 px)
LEARN_RATE = 0.2


def strip(frame):
    """The input line as float grey at 1280 scale, or None."""
    if not hasattr(frame, "shape") or frame.ndim != 3:
        return None
    f = frame.shape[1] / BASE_W
    x0, y0, x1, y1 = (round(v * f) for v in LINE)
    s = frame[y0:y1, x0:x1]
    if s.size == 0:
        return None
    g = cv2.cvtColor(np.ascontiguousarray(s[:, :, :3]), cv2.COLOR_BGR2GRAY)
    if f != 1.0:
        g = cv2.resize(g, (LINE[2] - LINE[0], LINE[3] - LINE[1]), interpolation=cv2.INTER_AREA)
    return g.astype(np.float32)


class ChatInput:
    def __init__(self):
        self.closed = None

    def learn(self, frame):
        """A frame where the box is known closed (a proven cast)."""
        s = strip(frame)
        if s is None:
            return
        self.closed = s if self.closed is None else (1 - LEARN_RATE) * self.closed + LEARN_RATE * s

    def read(self, frame):
        """"closed" / "empty" / "text", None = unsure (no learned closed line / no frame)."""
        s = strip(frame)
        if s is None or self.closed is None or s.shape != self.closed.shape:
            return None
        if float(np.abs(s - self.closed).mean()) < DIFF_OPEN:
            return "closed"
        new_bright = int(((s > BRIGHT) & (self.closed < BRIGHT - 50)).sum())
        return "text" if new_bright > TEXT_PX else "empty"
