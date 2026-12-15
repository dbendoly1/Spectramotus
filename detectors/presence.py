import time
from typing import Optional

import cv2

from detectors.events import Event


class PresenceDetector:
    """
    Answers two questions every frame:

    1. Is someone in front of the portrait?  (self.in_front)
       Comes from the face detector: a face for arrive_seconds -> in front;
       no face for leave_seconds -> gone. (Without a face detector, movement
       in the front area is used instead.)

    2. Did someone move at the very left or right edge while the front is clear?
       (walking out of view, passing by) -> Event("look_left") / Event("look_right"),
       once per visit to that edge.

    The view is split into a thin strip at each edge (side_zone, e.g. 5%) and
    the front area in between (e.g. 90%). Movement is found by comparing each
    frame with a learned picture of the empty room.
    """

    def __init__(self, cfg: dict):
        self.side_zone = cfg.get("side_zone", 0.05)                # width of each edge strip
        self.side_min_pixels = cfg.get("side_min_pixels", 150)     # movement in a strip that counts
        self.front_max_pixels = cfg.get("front_max_pixels", 1500)  # more movement than this = front not clear
        self.settle_seconds = cfg.get("side_settle_seconds", 0.2)
        self.arrive_seconds = cfg.get("arrive_seconds", 0.5)
        self.leave_seconds = cfg.get("leave_seconds", 1.5)
        # Let the background model settle (camera auto-exposure etc.) before reporting.
        self.warmup_until = time.monotonic() + cfg.get("warmup_seconds", 2.0)

        self.bg_sub = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=16, detectShadows=False)
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

        self.in_front = False
        self._face_since = None
        self._face_last = float("-inf")
        self._side = None            # edge with movement right now
        self._side_since = None
        self._side_fired = None      # edge we already looked at during this visit

        # For the tuning view
        self.mask = None             # movement pixels (white) of the last frame
        self.left_px = self.right_px = self.front_px = 0
        self.front_clear = False

    def update(self, frame, face_seen: Optional[bool]) -> Optional[Event]:
        """face_seen: from the face detector, or None if there is none."""
        now = time.monotonic()
        self._measure_motion(frame)
        if now < self.warmup_until:
            return None

        moving_in_front = self.front_px >= self.front_max_pixels
        if face_seen is None:
            face_seen = moving_in_front  # no face detector: movement in front means "in front"
        self._update_in_front(face_seen, now)
        self.front_clear = not face_seen and not moving_in_front
        return self._update_side(now)

    def _measure_motion(self, frame):
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        mask = self.bg_sub.apply(gray)
        _, mask = cv2.threshold(mask, 200, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)  # drop specks of flicker
        self.mask = mask

        w = mask.shape[1]
        strip = max(1, int(self.side_zone * w))
        self.left_px = cv2.countNonZero(mask[:, :strip])
        self.right_px = cv2.countNonZero(mask[:, w - strip:])
        self.front_px = cv2.countNonZero(mask[:, strip:w - strip])

    def _update_in_front(self, face_seen: bool, now: float):
        if face_seen:
            if self._face_since is None:
                self._face_since = now
            self._face_last = now
            if not self.in_front and now - self._face_since >= self.arrive_seconds:
                self.in_front = True
        elif now - self._face_last > self.leave_seconds:
            self.in_front = False
            self._face_since = None

    def _update_side(self, now: float) -> Optional[Event]:
        moving = {s: px for s, px in (("left", self.left_px), ("right", self.right_px)) if px >= self.side_min_pixels}
        side = max(moving, key=moving.get) if moving else None
        if side is None:
            self._side = None
            self._side_fired = None  # edge went quiet: the next visit can fire again
            return None
        if not self.front_clear:
            self._side = None  # someone (or something) in front: never look away
            return None
        if side != self._side:
            self._side = side
            self._side_since = now
        if self._side_fired != side and now - self._side_since >= self.settle_seconds:
            self._side_fired = side
            return Event(f"look_{side}")
        return None
