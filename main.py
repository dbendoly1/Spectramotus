import sys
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
from detectors.mediapipe_gestures import MediaPipeGestureDetector
from npc import NPC
from utils import tuning_view
from utils.keys import KeyListener
from utils.assets import find_asset_root, build_clip_pools


def load_config(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(level_str: str):
    level = getattr(logging, level_str.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s: %(message)s")


def create_detectors(cfg: dict):
    """MediaPipe face + hand gesture detectors. Raises if mediapipe or a model file is missing."""
    faces = FaceDetector(cfg.get("presence", {}))
    faces.start()
    gestures = MediaPipeGestureDetector(cfg.get("gestures", {}))
    gestures.start()
    return faces, gestures


def open_camera(cfg: dict, logger):
    """Returns a function that grabs one BGR frame (or None), and a function that closes the camera."""
    # Ask the camera for exactly the detection size, so its own hardware does
    # the scaling instead of a per-frame resize in Python.
    capture_w = int(cfg.get("capture_width", 320))
    capture_h = int(cfg.get("capture_height", 240))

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


def main() -> int:
    """Returns 0 after a normal quit (key press), 1 if startup failed."""
    root = Path(__file__).parent
    cfg = load_config(root / "config.yaml")
    setup_logging(cfg.get("log_level", "INFO"))
    logger = logging.getLogger("main")

    try:
        faces, gestures = create_detectors(cfg)
    except Exception as exc:
        logger.error(f"MediaPipe is required: {exc}. Install it with: pip install mediapipe")
        return 1  # startup failed: start.sh retries
    logger.info("Detection: MediaPipe faces + hand gestures (wave, thumbs up)")

    asset_root = find_asset_root(cfg)
    pools = build_clip_pools(asset_root, cfg)
    found = ", ".join(f"{t} x{len(c)}" for t, c in pools.items() if c)
    missing = [t for t, c in pools.items() if not c]
    logger.info(f"Character: {asset_root} | clips: {found}")
    if missing:
        logger.warning(f"No clips for: {', '.join(missing)}")

    try:
        media = MediaManager(cfg, asset_root)
    except RuntimeError as exc:
        logger.error(str(exc))
        return 1  # startup failed: start.sh retries

    grab_frame, close_camera = open_camera(cfg, logger)
    if grab_frame is None:
        logger.error("Cannot open camera")
        media.shutdown()
        return 1  # startup failed: start.sh retries

    npc = NPC(cfg, media, pools)
    presence = PresenceDetector(cfg.get("presence", {}))

    detect_interval = 1.0 / float(cfg.get("frame_rate", 10))
    idle_detect_interval = 1.0 / float(cfg.get("idle_frame_rate", 5))  # lighter while idle clips play
    detect_size = (int(cfg.get("capture_width", 320)), int(cfg.get("capture_height", 240)))
    resize_warned = False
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
            if (frame.shape[1], frame.shape[0]) != detect_size:
                # Camera couldn't deliver the requested size: resize here instead (costs a little CPU).
                if not resize_warned:
                    logger.info(f"Camera gives {frame.shape[1]}x{frame.shape[0]}; resizing to {detect_size[0]}x{detect_size[1]}")
                    resize_warned = True
                frame = cv2.resize(frame, detect_size, interpolation=cv2.INTER_AREA)
            small = frame

            started = time.monotonic()
            face_seen = faces.update(small)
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
        media.shutdown()  # stops VLC and closes the window
    return 0  # normal quit: start.sh does not restart


if __name__ == "__main__":
    sys.exit(main())
