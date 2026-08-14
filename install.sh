#!/bin/sh
# Symlinks this folder's real files to where Claude Code and PATH expect them.
# Safe to re-run — it only ever replaces its own symlinks, never a real file.
set -e

HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK_LINK="$HOME/.claude/hooks/session-monitor.sh"
BIN_DIR="$HOME/.local/bin"

chmod +x "$HERE/bin/ccstatus" "$HERE/bin/ccwatch" "$HERE/bin/ccwindow.command" \
         "$HERE/hooks/session-monitor.sh"

link() {
  src="$1"; dest="$2"
  if [ -e "$dest" ] && [ ! -L "$dest" ]; then
    echo "refusing to overwrite a real file at $dest" >&2
    exit 1
  fi
  ln -sf "$src" "$dest"
  echo "linked $dest -> $src"
}

mkdir -p "$BIN_DIR" "$(dirname "$HOOK_LINK")"
link "$HERE/hooks/session-monitor.sh" "$HOOK_LINK"
link "$HERE/bin/ccstatus" "$BIN_DIR/ccstatus"
link "$HERE/bin/ccwatch" "$BIN_DIR/ccwatch"
link "$HERE/bin/ccwindow.command" "$BIN_DIR/ccwindow.command"

echo
echo "Configuring Claude Code hooks..."
python3 "$HERE/scripts/configure_hooks.py" "$HOOK_LINK" "$@"

echo
case ":$PATH:" in
  *":$BIN_DIR:"*)
    echo "$BIN_DIR is on your PATH — you can just type: ccwatch"
    ;;
  *)
    echo "$BIN_DIR is NOT on your PATH yet, so \"ccwatch\" won't be found as a"
    echo "bare command. Either add this line to ~/.zshrc (or ~/.bash_profile):"
    echo
    echo "    export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo
    echo "and open a new terminal, or just run it directly for now:"
    echo "    $BIN_DIR/ccwatch"
    ;;
esac

echo
echo "Run the test suite:"
echo "  python3 $HERE/tests/test_session_monitor.py"
