import time
import logging
from pathlib import Path

import cv2
import yaml

# Try to import Picamera2; fall back to OpenCV VideoCapture when unavailable.
try:
    from picamera2 import Picamera2
    PICAMERA2_AVAILABLE = True
except Exception:
    PICAMERA2_AVAILABLE = False

from media_manager import MediaManager
from detectors.presence import PresenceDetector
from detectors.faces import FaceDetector
from detectors.wave import WaveDetector
from detectors.mediapipe_gestures import MediaPipeGestureDetector
from npc import NPC
from utils import tuning_view
from utils.image_utils import resize_width
from utils.keys import KeyListener
from utils.assets import find_asset_root, build_clip_pools


def load_config(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(level_str: str):
    level = getattr(logging, level_str.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s: %(message)s")


def create_detectors(cfg: dict, logger):
    """
    Returns (face detector or None, gesture detector).
    MediaPipe face + hand gestures if enabled and available; otherwise no face
    detector (presence falls back to motion in the centre) and the legacy wave detector.
    """
    if cfg.get("gestures", {}).get("mediapipe_enabled", True):
        try:
            faces = FaceDetector(cfg.get("presence", {}))
            faces.start()
            gestures = MediaPipeGestureDetector(cfg.get("gestures", {}))
            gestures.start()
            logger.info("Detection: MediaPipe faces + hand gestures (wave, thumbs up)")
            return faces, gestures
        except Exception:
            logger.exception("MediaPipe unavailable; using motion-only presence and legacy wave detector")
    logger.info("Detection: motion-only presence + legacy wave detector (no thumbs up)")
    return None, WaveDetector(cfg.get("wave", {}))


def open_camera(cfg: dict, logger):
    """Returns a function that grabs one BGR frame (or None), and a function that closes the camera."""
    # Capture at a low resolution suited to detection, not the sensor default,
    # so the ISP/hardware does the downscaling instead of per-frame Python/cv2 work.
    capture_w = int(cfg.get("capture_width", 640))
    capture_h = int(cfg.get("capture_height", 480))

    if PICAMERA2_AVAILABLE:
        try:
            picam = Picamera2()
            native_bgr = False
            try:
                # Picamera2 names formats in libcamera (little-endian) order:
                # "RGB888" yields arrays in [B, G, R] order, i.e. exactly what
                # OpenCV expects, so no per-frame cv2.cvtColor is needed.
                picam.configure(picam.create_preview_configuration(
                    main={"size": (capture_w, capture_h), "format": "RGB888"}))
                native_bgr = True
            except Exception:
                logger.exception("Failed to apply low-res Picamera2 config; using default")
            picam.start()

            def grab():
                try:
                    frame = picam.capture_array()
                except Exception:
                    logger.exception("Picamera2 capture failed")
                    return None
                return frame if native_bgr else cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

            return grab, picam.stop
        except Exception:
            logger.exception("Failed to start Picamera2, falling back to OpenCV VideoCapture")

    cap = cv2.VideoCapture(int(cfg.get("camera_index", 0)))
    if not cap.isOpened():
        return None, None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, capture_w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, capture_h)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # we read slowly: always want the newest frame

    def grab():
        ok, frame = cap.read()
        return frame if ok else None

    return grab, cap.release


def main():
    root = Path(__file__).parent
    cfg = load_config(root / "config.yaml")
    setup_logging(cfg.get("log_level", "INFO"))
    logger = logging.getLogger("main")

    grab_frame, close_camera = open_camera(cfg, logger)
    if grab_frame is None:
        logger.error("Cannot open camera")
        return

    asset_root = find_asset_root(cfg)
    pools = build_clip_pools(asset_root, cfg)
    found = ", ".join(f"{t} x{len(c)}" for t, c in pools.items() if c)
    missing = [t for t, c in pools.items() if not c]
    logger.info(f"Character: {asset_root} | clips: {found}")
    if missing:
        logger.warning(f"No clips for: {', '.join(missing)}")

    media = MediaManager(cfg, asset_root)
    npc = NPC(cfg, media, pools)
    presence = PresenceDetector(cfg.get("presence", {}))
    faces, gestures = create_detectors(cfg, logger)

    detect_interval = 1.0 / float(cfg.get("frame_rate", 10))
    idle_detect_interval = 1.0 / float(cfg.get("idle_frame_rate", 5))  # lighter while idle clips play
    downscale_width = cfg.get("downscale_width", 320)
    show_tuning = bool(cfg.get("tuning_view", False))
    keys = KeyListener() if cfg.get("quit_on_any_key", True) else None
    next_detect = 0.0
    stats, stats_since = [], time.monotonic()  # detection timings, logged once a minute

    logger.info("Starting main loop (press any key or Ctrl+C to quit)")
    try:
        while True:
            now = time.monotonic()
            media.tick()  # keeps the display window alive and advances playback

            if media.closed or (keys and keys.pressed()):
                logger.info("Quit requested; shutting down")
                break

            # Detection is off during reaction clips and the quiet gap after
            # them, and runs at a lower rate while idle clips play.
            if not npc.detection_allowed(now) or now < next_detect:
                time.sleep(0.02)  # tick often so video/base-image switches are seamless
                continue
            next_detect = now + (idle_detect_interval if media.is_busy() else detect_interval)

            frame = grab_frame()
            if frame is None:
                time.sleep(0.1)
                continue
            small = resize_width(frame, downscale_width)

            started = time.monotonic()
            face_seen = faces.update(small) if faces else None
            events = [e for e in (presence.update(small, face_seen), gestures.update(small)) if e]
            stats.append(time.monotonic() - started)
            npc.update(events, presence.in_front)

            if now - stats_since >= 60:  # once a minute: how heavy is detection?
                logger.info(f"Detection: {len(stats)} checks in the last minute, "
                            f"avg {1000 * sum(stats) / len(stats):.0f} ms, max {1000 * max(stats):.0f} ms")
                stats, stats_since = [], now

            if show_tuning:
                tuning_view.show(small, presence, faces, gestures)

    except KeyboardInterrupt:
        logger.info("Shutting down")
    finally:
        try:
            close_camera()
        except Exception:
            logger.exception("Error closing camera")
        if keys:
            keys.close()
        tuning_view.close()
        media.shutdown()  # stops VLC / cv2 playback


if __name__ == "__main__":
    main()
