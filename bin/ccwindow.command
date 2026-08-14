#!/bin/sh
# Double-click this file to open a Terminal window parked in a fixed spot,
# running ccwatch. Adjust the numbers below to change size, position, or font.
#
# Limits worth knowing before relying on this: it is a normal window, so it
# goes behind whatever you click next, it shows up in the app switcher, and it
# does not follow you to other Spaces. If that turns out to be the annoyance
# that matters, the fix is a floating panel app, not this script.

LEFT=1400
TOP=40
WIDTH=760
HEIGHT=360
FONT_SIZE=13

# Resolved relative to this file's own location, not a hardcoded ~/.local/bin
# path — so double-clicking this straight out of a freshly cloned repo works
# with no install step at all, same reasoning as ccwatch's own SCRIPT_DIR.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

osascript <<EOF
tell application "Terminal"
  activate
  set w to do script "exec '$SCRIPT_DIR/ccwatch'"
  set bounds of front window to {$LEFT, $TOP, $LEFT + $WIDTH, $TOP + $HEIGHT}
  set font size of front window to $FONT_SIZE
end tell
EOF
