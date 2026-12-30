#!/bin/bash
# One-time setup: start the portrait automatically when the Pi desktop starts.
# Run from the project folder:  bash install_autostart.sh
# To turn autostart off again:  rm ~/.config/autostart/spectramotus.desktop

cd "$(dirname "$0")" || exit 1
chmod +x start.sh
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/spectramotus.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Spectramotus
Comment=Interactive portrait
Exec=$(pwd)/start.sh
Terminal=false
EOF
echo "Autostart installed: $HOME/.config/autostart/spectramotus.desktop -> $(pwd)/start.sh"
