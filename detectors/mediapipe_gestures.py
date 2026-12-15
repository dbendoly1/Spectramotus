import logging
import time
from collections import deque
from pathlib import Path
from typing import Optional

import cv2

from detectors.events import Event

logger = logging.getLogger("gestures")


class MediaPipeGestureDetector:
    """
    Detects a hand wave ("wave") and held hand signs (thumbs up ->
    "thumbs_up") using MediaPipe's gesture recognizer model, loaded once from
    a local file. Which sign maps to which event is set in config
    (gestures.hold_gestures).

    Wave: any tracked hand moving out and back, as long as it looked like an
    open palm in at least a couple of frames (a fast-moving hand is often
    too blurry to be classified on every frame).

    Each gesture fires once, then waits until the hand is dropped/released for
    release_seconds -- so holding a sign or waving on and on does not replay it.
    """

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.min_score = float(cfg.get("min_gesture_score", 0.5))
        hold_seconds = float(cfg.get("hold_seconds", 0.3))
        self.release_seconds = float(cfg.get("release_seconds", 0.6))
        # Gaps shorter than this (missed frames) don't break a gesture in progress.
        dropout_seconds = float(cfg.get("dropout_seconds", 0.25))
        # MediaPipe sign name -> event kind, e.g. {"Thumb_Up": "thumbs_up"}
        hold_gestures = cfg.get("hold_gestures") or {"Thumb_Up": "thumbs_up"}
        self._held = {
            sign: HeldSign(kind, hold_seconds, self.release_seconds, dropout_seconds)
            for sign, kind in hold_gestures.items()
        }
        self.wave_window_seconds = float(cfg.get("wave_window_seconds", 1.5))
        self.wave_min_swing = float(cfg.get("wave_min_swing", 0.05))   # fraction of frame width
        self.wave_min_swings = int(cfg.get("wave_min_swings", 2))      # 2 = out and back
        self.wave_min_palm_frames = int(cfg.get("wave_min_palm_frames", 2))

        model = Path(cfg.get("model_path", "models/gesture_recognizer.task"))
        if not model.is_absolute():
            model = Path(__file__).resolve().parent.parent / model
        self.model_path = model

        self._mp = None
        self._recognizer = None
        self._last_ts_ms = 0

        # wave state
        self._hand_xs = deque()  # (time, hand x as fraction of frame width, looked like open palm)
        self._wave_latched = False
        self._wave_released_since = None

        # For the tuning view
        self.last_sign = None     # (name, score) of the last classified hand sign
        self.hand_box = None      # (x, y, w, h) as fractions of the frame

    def start(self):
        """Load the model. Raises if mediapipe or the model file is missing."""
        if not self.model_path.exists():
            raise FileNotFoundError(f"Gesture model not found: {self.model_path}")

        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision

        options = vision.GestureRecognizerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=float(self.cfg.get("min_hand_detection_confidence", 0.4)),
            min_hand_presence_confidence=float(self.cfg.get("min_hand_presence_confidence", 0.4)),
            min_tracking_confidence=float(self.cfg.get("min_tracking_confidence", 0.4)),
        )
        self._recognizer = vision.GestureRecognizer.create_from_options(options)
        self._mp = mp

    def update(self, frame_bgr) -> Optional[Event]:
        now = time.monotonic()
        # MediaPipe VIDEO mode needs strictly increasing timestamps.
        ts_ms = max(int(now * 1000), self._last_ts_ms + 1)
        self._last_ts_ms = ts_ms

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._recognizer.recognize_for_video(image, ts_ms)

        name, score, hand_x = None, 0.0, None
        self.hand_box = None
        if result.gestures and result.gestures[0]:
            top = result.gestures[0][0]
            name, score = top.category_name, top.score
        if result.hand_landmarks and result.hand_landmarks[0]:
            lm = result.hand_landmarks[0]
            hand_x = (lm[0].x + lm[9].x) / 2.0  # between wrist and middle-finger base
            xs, ys = [p.x for p in lm], [p.y for p in lm]
            self.hand_box = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        self.last_sign = (name, score) if hand_x is not None else None

        if score < self.min_score:
            name = None

        # Every sign is updated every frame so each one tracks its own release.
        event = None
        for sign, held in self._held.items():
            if held.update(name == sign, now):
                event = Event(held.kind, confidence=score)
        waved = self._update_wave(hand_x, name == "Open_Palm", now)
        if event:
            return event  # held signs take priority over wave
        if waved:
            return Event("wave", confidence=score)
        return None

    # --- wave ---------------------------------------------------------------

    def _update_wave(self, hand_x: Optional[float], is_palm: bool, now: float) -> bool:
        while self._hand_xs and now - self._hand_xs[0][0] > self.wave_window_seconds:
            self._hand_xs.popleft()

        if hand_x is None:
            # No hand: after a wave, the hand must be gone for release_seconds before another.
            if self._wave_released_since is None:
                self._wave_released_since = now
            if self._wave_latched and now - self._wave_released_since >= self.release_seconds:
                self._wave_latched = False
            return False

        self._wave_released_since = None
        if self._wave_latched:
            return False

        self._hand_xs.append((now, hand_x, is_palm))
        xs = [x for _, x, _ in self._hand_xs]
        palm_frames = sum(1 for _, _, palm in self._hand_xs if palm)
        if (len(xs) >= 3 and palm_frames >= self.wave_min_palm_frames
                and count_swings(xs, self.wave_min_swing) >= self.wave_min_swings):
            self._wave_latched = True
            self._hand_xs.clear()
            return True
        return False


class HeldSign:
    """A hand sign that fires once when held for hold_seconds, then waits for release."""

    def __init__(self, kind: str, hold_seconds: float, release_seconds: float, dropout_seconds: float):
        self.kind = kind
        self.hold_seconds = hold_seconds
        self.release_seconds = release_seconds
        self.dropout_seconds = dropout_seconds
        self._since = None          # when the current hold started
        self._last_seen = None
        self._latched = False       # fired; waiting for release
        self._released_since = None

    def update(self, seen: bool, now: float) -> bool:
        if not seen:
            if self._released_since is None:
                self._released_since = now
            if self._latched and now - self._released_since >= self.release_seconds:
                self._latched = False
            if self._last_seen is not None and now - self._last_seen > self.dropout_seconds:
                self._since = None
            return False

        self._released_since = None
        if self._since is None or now - self._last_seen > self.dropout_seconds:
            self._since = now
        self._last_seen = now

        if not self._latched and now - self._since >= self.hold_seconds:
            self._latched = True
            return True
        return False


def count_swings(xs, min_swing: float) -> int:
    """
    Count back-and-forth movements: each run in one direction that travels at
    least min_swing counts as one swing. Out-and-back = 2 swings.
    """
    swings = 0
    direction = 0  # +1 moving right, -1 moving left, 0 not yet moving
    extreme = xs[0]
    for x in xs[1:]:
        if direction == 0:
            if abs(x - extreme) >= min_swing:
                direction = 1 if x > extreme else -1
                extreme = x
                swings = 1
        elif direction * (x - extreme) > 0:
            extreme = x  # still moving the same way; extend the swing
        elif abs(x - extreme) >= min_swing:
            direction = -direction  # reversed far enough: new swing
            extreme = x
            swings += 1
    return swings
