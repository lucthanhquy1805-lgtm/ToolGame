"""rc13.10 self_active: is OUR character really attacking? (m6TSP63T/20261204_002259 t 33.8-58.4: a 25.4 s 'cap' fight
with every hover_probe reading 'attack' - the mouse sat on another orc of a crowd - while the elf stood still; the
user's video shows the same.)

Each fight beat reads a small grey ROI around the character (ROI_W x ROI_UP + ROI_DOWN px, under the HP bar and the
name) and its mean absolute change against the previous read. A character shooting / swinging changes the sprite all
the time, one standing still barely does. The threshold calibrates itself: the "attacking" level = the median of the
reads 0.5-1.5 s after a drag (the game is attacking then), the "still" level = the low quartile of all reads; the
threshold is half way, DEFAULT_THR until both are known; "still" acts only once calibrated() (a clear gap). No YOLO: one crop + one subtraction.
shortcut: a monster or a party member walking through the ROI reads as "active"; the refresh comes later then, never
wrongly sooner.
"""
import numpy as np

ROI_W = 70
ROI_UP = 75  # px over the character point (the sprite; the HP bar / name sit higher)
ROI_DOWN = 15
DEFAULT_THR = 3.0  # mean |grey change| per px before calibration
MIN_THR = 1.0
KEEP = 60  # reads kept for the calibration
ATTACK_WINDOW = (0.5, 1.5)  # s after a drag: the game is attacking
CALIB_GAP = 1.5  # attacking level >= this x the still level = calibrated


class SelfActive:
    def __init__(self):
        self.prev = None
        self.attack, self.all = [], []
        self.last_active = None
        self.last_swing = None  # rc13.11.30: a REAL swing read (reset() by a drag does not count): the damage sign
        self.reads = self.active_reads = 0

    @staticmethod
    def roi(frame, char):
        x, y = int(char[0]), int(char[1])
        h, w = frame.shape[:2]
        crop = frame[max(0, y - ROI_UP):min(h, y + ROI_DOWN), max(0, x - ROI_W // 2):min(w, x + ROI_W // 2)]
        if crop.ndim == 3:
            crop = crop.astype(np.float32).mean(axis=2)
        return crop.astype(np.float32)

    def levels(self):
        """(still, attacking) levels, or None until there are enough reads."""
        if len(self.attack) >= 3 and len(self.all) >= 10:
            return float(np.percentile(self.all, 25)), float(np.median(self.attack))
        return None

    def calibrated(self):
        """The attacking level stands clearly over the still one: only then may 'still' trigger anything."""
        lv = self.levels()
        return lv is not None and lv[1] >= max(MIN_THR, CALIB_GAP * lv[0])

    def threshold(self):
        if self.calibrated():
            still, hit = self.levels()
            return max(MIN_THR, (still + hit) / 2)
        return DEFAULT_THR

    def read(self, frame, char, now, since_drag=None):
        """-> the change of this read (None for the first one / no frame). Updates last_active."""
        if frame is None or char is None:
            return None
        cur = self.roi(frame, char)
        prev, self.prev = self.prev, cur
        if prev is None or prev.shape != cur.shape or not cur.size:
            self.last_active = now if self.last_active is None else self.last_active
            return None
        change = float(np.abs(cur - prev).mean())
        self.all = (self.all + [change])[-KEEP:]
        if since_drag is not None and ATTACK_WINDOW[0] <= since_drag <= ATTACK_WINDOW[1]:
            self.attack = (self.attack + [change])[-KEEP:]
        self.reads += 1
        if change >= self.threshold():
            self.active_reads += 1
            self.last_active = self.last_swing = now
        return change

    def idle_s(self, now):
        return 0.0 if self.last_active is None else now - self.last_active

    def reset(self, now):
        """A new attack started (a drag): idle counts from here."""
        self.last_active, self.prev = now, None
