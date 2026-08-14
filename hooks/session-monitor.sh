#!/bin/sh
# Claude Code session monitor hook.
#
# Writes one JSON marker per live session into the spool directory. `ccstatus`
# renders that directory. The event name arrives as $1, the hook payload on stdin.
#
# Three deliberate constraints:
#
#   1. Pure POSIX sh, no jq. macOS only ships jq from 15 onward, and a monitor
#      that silently does nothing on older systems is worse than no monitor.
#   2. No python3 either. PreToolUse sits on the critical path of every single
#      tool call, and interpreter startup alone would blow the latency budget.
#   3. Always exit 0 with empty stdout. A monitor must never be able to block or
#      alter a session, whatever it is handed.

SPOOL="${CC_MONITOR_SPOOL:-/tmp/cc-sessions}"
event="${1:-unknown}"
in=$(cat 2>/dev/null)

# Every field in one awk pass. A per-field shell pipeline cost nine process
# spawns and measured 28ms, which is real money on every tool call.
#
# Splitting each line on , and { anchors a match to a field boundary, so a
# nested tool_input cannot shadow a real top-level field. Globals persist across
# records, so a pretty-printed multi-line payload works too.
{
  read -r sid
  read -r cwd
  read -r tool
  read -r transcript
} <<EOF
$(printf '%s' "$in" | awk '
function value(s) {
  sub(/^[ \t]*"[^"]*"[ \t]*:[ \t]*"/, "", s)
  sub(/".*$/, "", s)
  gsub(/["\\]/, "", s)       # never emit anything that breaks our own JSON
  return s
}
{
  n = split($0, p, /[,{]/)
  for (i = 1; i <= n; i++) {
    s = p[i]
    if (sid  == "" && s ~ /^[ \t]*"session_id"[ \t]*:[ \t]*"/)      sid  = value(s)
    if (cwd  == "" && s ~ /^[ \t]*"cwd"[ \t]*:[ \t]*"/)             cwd  = value(s)
    if (tool == "" && s ~ /^[ \t]*"tool_name"[ \t]*:[ \t]*"/)       tool = value(s)
    if (tp   == "" && s ~ /^[ \t]*"transcript_path"[ \t]*:[ \t]*"/) tp   = value(s)
  }
}
END { print sid; print cwd; print tool; print tp }
')
EOF

[ -z "$sid" ] && exit 0

# The session id becomes a filename, so it never gets to contain a path.
case "$sid" in
  *[!A-Za-z0-9_-]*) exit 0 ;;
esac

mkdir -p "$SPOOL" 2>/dev/null || exit 0

if [ "$event" = "sessionend" ]; then
  rm -f "$SPOOL/$sid.json" 2>/dev/null
  exit 0
fi

ts=$(date +%s)

# Write then rename, so ccstatus never reads a half-written marker.
tmp="$SPOOL/.$sid.$$"
printf '{"session_id":"%s","event":"%s","cwd":"%s","tool_name":"%s","transcript_path":"%s","ts":%s}\n' \
  "$sid" "$event" "$cwd" "$tool" "$transcript" "$ts" >"$tmp" 2>/dev/null || exit 0
mv -f "$tmp" "$SPOOL/$sid.json" 2>/dev/null

exit 0
