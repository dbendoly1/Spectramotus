import time
from collections import deque
from typing import Optional

import cv2

from detectors.events import Event


class WaveDetector:
    """
    Legacy, very lightweight wave detector (no MediaPipe). Tracks the largest
    bright blob and counts left/right direction changes. Used only when the
    MediaPipe gesture detector is disabled or unavailable.
    """

    def __init__(self, cfg: dict):
        self.min_magnitude = cfg.get("min_magnitude", 6.0)
        self.min_oscillations = int(cfg.get("min_oscillations", 2))
        self.history_seconds = cfg.get("history_seconds", 2.0)
        self.history = deque()

    def _find_largest_centroid(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, th = cv2.threshold(blur, 25, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        c = max(contours, key=cv2.contourArea)
        if cv2.contourArea(c) < 200:
            return None
        M = cv2.moments(c)
        if M["m00"] == 0:
            return None
        return int(M["m10"] / M["m00"])

    def update(self, frame) -> Optional[Event]:
        now = time.monotonic()
        cx = self._find_largest_centroid(frame)
        if cx is not None:
            self.history.append((now, cx))
        while self.history and now - self.history[0][0] > self.history_seconds:
            self.history.popleft()

        xs = [p[1] for p in self.history]
        if len(xs) < 3:
            return None

        # count sign changes in dx where the step is larger than min_magnitude
        dxs = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
        signs = [1 if d > self.min_magnitude else -1 for d in dxs if abs(d) > self.min_magnitude]
        oscillations = sum(1 for i in range(len(signs) - 1) if signs[i] != signs[i + 1])
        if oscillations >= self.min_oscillations:
            self.history.clear()  # avoid immediate re-trigger
            return Event("wave")
        return None
