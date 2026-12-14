#!/usr/bin/env bash
# Installs Driftwrite for the current user: a launcher in ~/.local/bin and a
# desktop entry so it shows up in your app launcher.  No root needed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

if ! python3 -c "import gi; gi.require_version('Gtk','4.0')" 2>/dev/null; then
  echo "Missing dependencies. On Arch / Omarchy run:"
  echo "    sudo pacman -S --needed gtk4 python-gobject"
  exit 1
fi

icons="$HOME/.local/share/icons/hicolor"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$icons/scalable/apps" "$icons/256x256/apps"
ln -sf "$here/bin/driftwrite" "$HOME/.local/bin/driftwrite"
cp "$here/data/io.github.driftwrite.Driftwrite.desktop" "$HOME/.local/share/applications/"
cp "$here/data/icons/io.github.driftwrite.Driftwrite.svg" "$icons/scalable/apps/"
cp "$here/data/icons/io.github.driftwrite.Driftwrite.png" "$icons/256x256/apps/"
gtk-update-icon-cache -q -t "$icons" 2>/dev/null || true
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Installed. Run 'driftwrite' (make sure ~/.local/bin is on your PATH)."
