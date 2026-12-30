# Spectramotus – interactive NPC portrait

A camera watches for people and gestures; a fullscreen portrait plays short character clips in
response. Runs on a Raspberry Pi 5 (Pi 4 with lighter settings). What plays when: [BEHAVIOUR.md](BEHAVIOUR.md).

## Install on a new Pi

1. Copy the project folder to the Pi.
2. Switch the desktop to X11: `sudo raspi-config` → Advanced Options → Wayland → **X11**, then reboot.
   - VLC can only draw the clips inside the app's window under X11, not Wayland.
3. Install everything (Pi OS doesn't allow `pip install` into the system Python, so the app gets its own environment):
   ```bash
   sudo apt update
   sudo apt install -y python3-tk python3-opencv python3-picamera2 python3-pil python3-venv vlc
   python3 -m venv --system-site-packages ~/spectramotus-venv
   ~/spectramotus-venv/bin/pip install python-vlc mediapipe==1.4.0 pyyaml
   ```

## Run

```bash
~/spectramotus-venv/bin/python main.py
```

- Plug in a USB drive with a `spectramotus` folder holding the character's clips (see [BEHAVIOUR.md](BEHAVIOUR.md)).
- Press any key to quit.

## Start automatically at power-on

1. `sudo raspi-config` → System Options → Boot / Auto Login → **Desktop Autologin**.
2. `sudo raspi-config` → Display Options → **Screen Blanking: off**.
3. From the project folder: `bash install_autostart.sh`.
4. File Manager → Edit → Preferences → Volume Management: untick **"Show available options for
   removable media when they are inserted"**.
5. Set `tuning_view: false` in `config.yaml`, then reboot.

- The app restarts itself if it crashes, and stays closed after a key press.
- Log: `~/spectramotus.log`.
- Turn auto-start off: `rm ~/.config/autostart/spectramotus.desktop`.

## Files

| File | What it does |
|---|---|
| `main.py` | Starts everything; main loop: camera → detectors → NPC |
| `npc.py` | Decides which clip plays: idles, reactions, the waiting reaction, pauses |
| `media_manager.py` | Fullscreen window: base image, with clips played by VLC |
| `detectors/faces.py` | Is there a face in front of the camera? |
| `detectors/presence.py` | Someone in front? Movement at the left/right edge (look_left / look_right) |
| `detectors/mediapipe_gestures.py` | Wave and thumbs up |
| `detectors/events.py` | The small "something happened" message detectors send to the NPC |
| `utils/assets.py` | Finds the character folder on the USB drive and its clips |
| `utils/keys.py` | Any-key-to-quit, including keyboards plugged in later |
| `utils/tuning_view.py` | Debug window showing what the detectors see (`tuning_view: true`) |
| `start.sh` | Launcher used at boot: waits for the USB drive, restarts on crash, logs |
| `install_autostart.sh` | One-time setup that makes `start.sh` run at login |
| `config.yaml` | All settings, with comments |
