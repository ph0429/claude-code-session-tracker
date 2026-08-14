#!/bin/sh
# Reverses install.sh: removes this tool's hook entries from settings.json
# (backing it up first, same as install.sh does when adding them), removes
# the symlinks — but only the ones that actually point at this repo, so a
# stray file with the same name that isn't ours is left alone rather than
# silently deleted — and clears the spool.
set -e

HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK_LINK="$HOME/.claude/hooks/session-monitor.sh"
BIN_DIR="$HOME/.local/bin"

echo "Removing Claude Code hooks..."
python3 "$HERE/scripts/configure_hooks.py" "$HOOK_LINK" --remove "$@"

unlink_if_ours() {
  target="$1"
  if [ -L "$target" ]; then
    case "$(readlink "$target")" in
      "$HERE"/*)
        rm -f "$target"
        echo "removed $target"
        return
        ;;
    esac
  fi
  if [ -e "$target" ]; then
    echo "skipping $target — not a symlink into this repo, left alone" >&2
  fi
}

echo
unlink_if_ours "$HOOK_LINK"
unlink_if_ours "$BIN_DIR/ccstatus"
unlink_if_ours "$BIN_DIR/ccwatch"
unlink_if_ours "$BIN_DIR/ccwindow.command"

echo
if [ -d /tmp/cc-sessions ]; then
  rm -rf /tmp/cc-sessions
  echo "cleared /tmp/cc-sessions"
fi

echo
echo "Uninstalled. This repo folder itself was not touched — delete it"
echo "yourself if you don't want it around anymore."
