import io
import logging
import sys
import time
import tkinter as tk
from pathlib import Path
from typing import Optional

import cv2
from PIL import Image, ImageOps

try:
    import vlc
    VLC_IMPORT_ERROR = None
except Exception as exc:  # python-vlc not installed, or the VLC library not found
    vlc = None
    VLC_IMPORT_ERROR = exc


def to_photo(img: Image.Image) -> tk.PhotoImage:
    """
    PIL image -> Tk image, via the uncompressed PPM format that Tk reads natively.
    (Avoids PIL.ImageTk, which Raspberry Pi OS ships as a separate package.)
    """
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PPM")
    return tk.PhotoImage(data=buf.getvalue(), format="PPM")


class MediaManager:
    """
    One persistent fullscreen window for the whole run. It shows the base image,
    and clips play inside the same window (VLC is embedded in it), so no player
    window opens or closes between clips.

    Everything runs on the main thread: VLC plays in the background by itself,
    and tick() -- called every main-loop iteration -- keeps the window
    responsive and switches between base image and video.
    """

    # Cover the video with the base image this long before the clip ends, so
    # the end of the clip never flashes black.
    END_MARGIN_MS = 150

    def __init__(self, cfg: dict, asset_root: Optional[Path] = None):
        self.asset_root = Path(asset_root) if asset_root else Path(__file__).parent / "assets"
        self.stop_file = Path(cfg.get("stop_file", "stop_media"))  # create this file to stop a clip
        self.logger = logging.getLogger("media")

        self.last_finished = float("-inf")  # time.monotonic() when the last clip ended
        self.closed = False                 # window was closed
        self._playing = None                # path of the clip currently playing
        self._video_shown = False
        self._cap = None                    # OpenCV fallback player

        # --- the window: a video area with the base image stacked on top ------
        self.win = tk.Tk()
        self.win.title("Spectramotus")
        self.win.configure(background="black", cursor="none")
        self.win.attributes("-fullscreen", True)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)
        self.width = self.win.winfo_screenwidth()
        self.height = self.win.winfo_screenheight()

        self.video = tk.Frame(self.win, background="black")
        self.video.place(x=0, y=0, relwidth=1, relheight=1)
        self.image = tk.Label(self.win, background="black", borderwidth=0)
        self.image.place(x=0, y=0, relwidth=1, relheight=1)
        self._base_photo = self._load_base_image(cfg.get("base_image", "baseimg.jpg"))
        self.image.configure(image=self._base_photo or "")
        self.win.update()  # window must exist before VLC can draw into it

        # --- VLC, drawing into the video area ----------------------------------
        self._vlc = None
        self._player = None
        if vlc is not None and cfg.get("use_vlc", True):
            try:
                args = ["--no-video-title-show", "--quiet"]
                if sys.platform.startswith("linux"):
                    args.append("--no-xlib")
                self._vlc = vlc.Instance(args)
                self._player = self._vlc.media_player_new()
                handle = self.video.winfo_id()
                if sys.platform == "win32":
                    self._player.set_hwnd(handle)
                else:
                    self._player.set_xwindow(handle)
                self._player.video_set_mouse_input(False)
                self._player.video_set_key_input(False)
            except Exception:
                self.logger.exception("VLC unavailable; using OpenCV playback (slower)")
                self._player = None
        if self._player is None:
            reason = f"python-vlc could not load: {VLC_IMPORT_ERROR}" if VLC_IMPORT_ERROR else "use_vlc is off or VLC failed to start"
            self.logger.warning(f"Playing clips with slow OpenCV fallback ({reason}). "
                                "Install with: pip install python-vlc (and the VLC app)")

    def _load_base_image(self, rel):
        path = self.asset_root / rel
        if not path.exists():
            # Forgiving fallback: any image named base* (base_img.jpg, baseimg.jpeg, base.png, ...)
            found = sorted(
                p for p in self.asset_root.glob("base*")
                if p.suffix.lower() in (".jpg", ".jpeg", ".png") and not p.name.startswith(".")
            )
            if found:
                path = found[0]
        try:
            img = ImageOps.fit(Image.open(path).convert("RGB"), (self.width, self.height))  # cover + centre crop
            self.logger.info(f"Loaded base image: {path}")
            return to_photo(img)
        except Exception:
            self.logger.warning(f"Base image not found or unreadable: {path}")
            return None

    # --- public API ---------------------------------------------------------

    def is_busy(self) -> bool:
        """True while a clip is playing (detection should be paused)."""
        return self._playing is not None

    def play_file(self, clip) -> bool:
        """Start playing a clip (non-blocking). Returns True if started."""
        if self._playing is not None:
            return False
        path = Path(clip)
        if not path.is_absolute():
            path = self.asset_root / path
        if not path.exists():
            self.logger.warning(f"Clip not found: {path}")
            return False

        if self._player is not None:
            self._player.set_media(self._vlc.media_new(str(path)))
            self._player.play()
            self._player.video_set_crop_geometry(f"{self.width}:{self.height}")  # fill screen, crop overflow
        else:
            self._cap = cv2.VideoCapture(str(path))
            if not self._cap.isOpened():
                self.logger.warning(f"Unable to open clip: {path}")
                self._cap = None
                return False
            fps = self._cap.get(cv2.CAP_PROP_FPS)
            self._frame_dt = 1.0 / fps if fps and fps > 1 else 1 / 30
            self._next_frame = time.monotonic()

        self.logger.info(f"Playing clip: {path.name}")
        self._playing = path
        self._video_shown = False
        return True

    def tick(self):
        """Call often from the main loop: advances playback and keeps the window alive."""
        if self.closed:
            return
        if self._playing is not None:
            if self._player is not None:
                self._tick_vlc()
            else:
                self._tick_cv2()
            if self._playing is not None and self.stop_file.exists():
                self.stop_file.unlink(missing_ok=True)
                self.logger.info("Stop file detected; stopping clip")
                self._finish()
        try:
            self.win.update()
        except tk.TclError:
            self.closed = True

    def shutdown(self):
        if self._player is not None:
            self._player.stop()
        if self._cap is not None:
            self._cap.release()
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    # --- internals ----------------------------------------------------------

    def _tick_vlc(self):
        p = self._player
        if p.get_state() in (vlc.State.Ended, vlc.State.Error, vlc.State.Stopped):
            self._finish()
            return
        t = p.get_time()
        # Keep the base image on top until VLC is actually drawing frames.
        if not self._video_shown and p.has_vout() and t > 0:
            self.video.lift()
            self._video_shown = True
        length = p.get_length()
        if self._video_shown and length > 0 and t >= length - self.END_MARGIN_MS:
            self.image.lift()

    def _tick_cv2(self):
        if time.monotonic() < self._next_frame:
            return
        ok, frame = self._cap.read()
        if not ok:
            self._finish()
            return
        img = ImageOps.fit(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), (self.width, self.height))
        self._frame_photo = to_photo(img)  # keep a reference or Tk drops it
        self.image.configure(image=self._frame_photo)
        self._next_frame += self._frame_dt

    def _finish(self):
        self.image.configure(image=self._base_photo or "")
        self.image.lift()
        self.win.update_idletasks()  # base image is on screen before the video stops
        details = ""
        if self._player is not None:
            details = self._playback_stats()
            self._player.stop()
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        self.logger.info(f"Finished clip: {self._playing.name}{details}")
        self._playing = None
        self.last_finished = time.monotonic()

    def _playback_stats(self) -> str:
        """VLC's frame counts for the clip that just played: dropped frames = visible choppiness."""
        try:
            stats = vlc.MediaStats()
            if self._player.get_media().get_stats(stats):
                return f" (frames shown {stats.displayed_pictures}, dropped {stats.lost_pictures})"
        except Exception:
            pass
        return ""

    def _on_close(self):
        self.closed = True
