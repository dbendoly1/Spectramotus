#!/bin/bash
# Starts the portrait. Run at boot by the desktop autostart entry
# (see install_autostart.sh); can also be run by hand: ./start.sh
#
# - waits up to 30 s for the character USB drive to be mounted
# - restarts the app if it fails to start or crashes
# - does NOT restart after a normal quit (a key press)
# - output goes to ~/spectramotus.log (previous run: ~/spectramotus.log.old)

cd "$(dirname "$0")" || exit 1
PYTHON="$HOME/spectramotus-venv/bin/python"
LOG="$HOME/spectramotus.log"
CHARACTER_FOLDER="spectramotus"   # same as character_folder in config.yaml

[ -f "$LOG" ] && mv "$LOG" "$LOG.old"

# The desktop mounts USB drives a few seconds after login.
for _ in $(seq 30); do
    ls -d /media/*/*/"$CHARACTER_FOLDER" /media/*/"$CHARACTER_FOLDER" >/dev/null 2>&1 && break
    sleep 1
done

while true; do
    echo "=== $(date) starting" >> "$LOG"
    "$PYTHON" main.py >> "$LOG" 2>&1 && break   # exit code 0 = quit with a key: stop here
    echo "=== $(date) stopped with an error; restarting in 5 s" >> "$LOG"
    sleep 5
done
