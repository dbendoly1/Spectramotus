# Spectramotus – interactive NPC portrait

Shows a base image and plays short clips in response to people in front of the camera.
Built to run on a Raspberry Pi 5 (Pi 4 works with lighter settings).

## Setup

**Raspberry Pi** (Pi OS blocks `pip install` into the system Python, so the app gets its own
environment; `--system-site-packages` keeps the Pi's camera library and OpenCV from apt):

```bash
sudo apt update
sudo apt install -y python3-tk python3-opencv python3-picamera2 python3-pil vlc
python3 -m venv --system-site-packages ~/spectramotus-venv
~/spectramotus-venv/bin/pip install python-vlc mediapipe==1.4.0 pyyaml
~/spectramotus-venv/bin/python main.py      # always start the app with this Python
```

Check the startup log: it should say `Detection: MediaPipe faces + hand gestures` and must not
warn about the "OpenCV fallback" (that means VLC isn't being used and playback will be choppy).

**Laptop / desktop:** `pip install -r requirements.txt` (in a virtual environment) and install VLC.

Detection models (bundled in `models/`, from Google's MediaPipe model storage):
- `gesture_recognizer.task` – hand signs (wave, thumbs up):
  https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/latest/gesture_recognizer.task
- `blaze_face_short_range.tflite` – faces (is someone in front?):
  https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite

## Run

```bash
python main.py
```

Press any key (or Ctrl+C) to quit. Set `tuning_view: true` in `config.yaml` to see what the
detectors see (zones, moving shape, faces, hand sign and confidence) while tuning in the real room.

## What plays when

- **Someone in front** (a face within about 1 m): after half a second, the idle clips start and
  cycle in shuffled order (all of them before any repeats, never the same twice in a row), with a
  short pause between them, until the person leaves.
- **Walking away / passing by:** nobody in front and movement settles at the left or right edge
  → `look_left` / `look_right`, once per visit. Never while someone is in front.
- **Wave** → a wave clip. **Thumbs up** → a thumbs-up clip, or if the character has none, a wave
  or gesture clip.
- **Clips are never cut short.** A reaction detected during an idle clip waits (only one waits –
  thumbs up beats wave beats looks) and plays right after the idle, if it still makes sense
  (gestures: someone still in front; looks: nobody in front).
- After a reaction clip there are `clip_gap_seconds` of quiet. Holding a gesture doesn't replay it:
  the hand has to drop first.

## How it works

```text
camera (640x480) -> 320x240
   -> FaceDetector        is a face visible?                     (detectors/faces.py)
   -> PresenceDetector    in front? / look_left / look_right     (detectors/presence.py)
   -> gesture detector    wave / thumbs_up                       (detectors/mediapipe_gestures.py)
-> NPC                    idle cycling, waiting reaction, cooldowns   (npc.py)
-> MediaManager           one fullscreen window: base image + VLC     (media_manager.py)
```

- Detectors only report events; they never play clips. The NPC decides what plays.
- Detection is off during reaction clips (and the gap after them), and runs at
  `idle_frame_rate` while idle clips play, leaving CPU for video.
- If MediaPipe is disabled or unavailable, "in front" falls back to movement in the centre of
  the view and the lightweight legacy wave detector is used (no thumbs up).

## Characters (USB drives)

Each character is a folder named `spectramotus` at the top of a USB drive:

```text
spectramotus/
    base_img.jpg   still image between clips (any base*.jpg/.jpeg/.png)
    idle*.mp4  look_left*.mp4  look_right*.mp4  wave*.mp4  thumbs_up*.mp4  gesture*.mp4
```

Every clip type can have several clips: the name, or the name + `_` + anything
(`wave.mp4`, `wave_2.mp4`, `wave_both_hands.mp4`, …). They play in shuffled order.
Any file starting that way counts, so keep old/test clips off the drive.

At startup the app uses the first such folder it finds on a removable drive, otherwise the
project's `assets/` folder. To swap characters, swap the drive and restart the app. The startup
log lists how many clips each trigger has and which have none. On Raspberry Pi OS the desktop
auto-mounts drives under `/media/<user>/`; on Pi OS Lite you must mount the drive yourself.

For smooth playback, encode all clips at one resolution and codec. The Pi 5 has no hardware
H.264 decoder; if playback stutters there, re-encode at the screen resolution or as H.265.
