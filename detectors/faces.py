import time
from pathlib import Path

import cv2


class FaceDetector:
    """
    Answers "is someone right in front of the portrait?" by looking for a face
    (MediaPipe BlazeFace short-range model, made for faces within ~2 m).

    Faces narrower than min_face_width (fraction of the frame width) are
    ignored, so people further back in the room don't count as "in front".
    """

    def __init__(self, cfg: dict):
        self.min_score = float(cfg.get("min_face_score", 0.3))
        self.min_face_width = float(cfg.get("min_face_width", 0.07))
        model = Path(cfg.get("face_model_path", "models/blaze_face_short_range.tflite"))
        if not model.is_absolute():
            model = Path(__file__).resolve().parent.parent / model
        self.model_path = model
        self._detector = None
        self._mp = None
        self._last_ts_ms = 0
        self.faces = []  # face boxes (x, y, w, h) from the last frame, for the tuning view

    def start(self):
        """Load the model. Raises if mediapipe or the model file is missing."""
        if not self.model_path.exists():
            raise FileNotFoundError(f"Face model not found: {self.model_path}")
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision

        options = vision.FaceDetectorOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=vision.RunningMode.VIDEO,
            min_detection_confidence=self.min_score,
        )
        self._detector = vision.FaceDetector.create_from_options(options)
        self._mp = mp

    def update(self, frame_bgr) -> bool:
        """True if a close-enough face is visible in this frame."""
        # MediaPipe VIDEO mode needs strictly increasing timestamps.
        ts_ms = max(int(time.monotonic() * 1000), self._last_ts_ms + 1)
        self._last_ts_ms = ts_ms
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        result = self._detector.detect_for_video(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb), ts_ms)

        min_w = self.min_face_width * frame_bgr.shape[1]
        self.faces = [
            (b.origin_x, b.origin_y, b.width, b.height)
            for b in (d.bounding_box for d in result.detections)
            if b.width >= min_w
        ]
        return bool(self.faces)
