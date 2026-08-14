#!/usr/bin/env python3
"""Merge this tool's hooks into ~/.claude/settings.json.

Run via install.sh, not directly, though nothing stops you.

Deliberately conservative:
  - Never touches a file it can't parse. A stranger's malformed settings.json
    is THEIRS to fix, not something this script silently steamrolls.
  - Never removes or reorders anything already there. Someone else's hooks
    under the same event names are appended alongside, not replaced.
  - Idempotent. Re-running after it already ran finds nothing to add and
    changes nothing — checked by comparing the exact command string, not just
    the event name, so this is safe even if run twice in a row.
  - Shows what it's about to add and asks before writing, unless --yes.
  - Backs up the existing file before any write, timestamped, never
    overwriting a previous backup.

CC_SETTINGS_PATH overrides the target path, for testing against a fixture
instead of a real ~/.claude/settings.json.
"""

import json
import os
import pathlib
import sys
import time

EVENTS = ["SessionStart", "UserPromptSubmit", "PreToolUse", "Notification",
          "Stop", "SessionEnd"]

# The event name Claude Code passes isn't the same string as the CLI arg this
# hook script expects (e.g. the SessionStart event fires our "start" arg) —
# see hooks/session-monitor.sh for the receiving side of this mapping.
EVENT_ARG = {
    "SessionStart": "start",
    "UserPromptSubmit": "prompt",
    "PreToolUse": "pretooluse",
    "Notification": "notification",
    "Stop": "stop",
    "SessionEnd": "sessionend",
}


def settings_path():
    override = os.environ.get("CC_SETTINGS_PATH")
    return pathlib.Path(override) if override else pathlib.Path.home() / ".claude/settings.json"


def load(path):
    """Returns (settings_dict, existed). Raises ValueError on malformed JSON
    rather than ever treating it as empty — a parse error must stop this
    script cold, not result in overwriting a file it didn't understand.
    """
    if not path.exists():
        return {}, False
    try:
        return json.loads(path.read_text()), True
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path} exists but is not valid JSON ({exc}). Not touching it — "
            f"fix or remove it by hand, then re-run this."
        )


def backup(path):
    """Never overwrites a previous backup — but a same-second collision (e.g.
    install then uninstall run back to back, well within a human's typing
    speed) must produce a SECOND backup, not a hard failure. Found exactly
    this way: a real install->uninstall smoke test failed here because the
    1-second-resolution timestamp collided between the two calls.
    """
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(int(os.environ.get(
        "CC_CONFIGURE_HOOKS_NOW", time.time()))))
    dest = path.with_name(f"{path.name}.bak-{stamp}")
    suffix = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.bak-{stamp}-{suffix}")
        suffix += 1
    dest.write_text(path.read_text())
    return dest


def hook_command(hook_script_path, event):
    return f"sh {hook_script_path} {EVENT_ARG[event]}"


def already_present(settings, event, command):
    for group in settings.get("hooks", {}).get(event, []):
        for h in group.get("hooks", []):
            if h.get("command") == command:
                return True
    return False


def merge(settings, hook_script_path):
    """Returns (new_settings, added_events). Does not mutate the input."""
    settings = json.loads(json.dumps(settings))  # deep copy, stdlib-only
    settings.setdefault("hooks", {})
    added = []
    for event in EVENTS:
        command = hook_command(hook_script_path, event)
        if already_present(settings, event, command):
            continue
        settings["hooks"].setdefault(event, []).append(
            {"hooks": [{"type": "command", "command": command}]}
        )
        added.append(event)
    return settings, added


def unmerge(settings, hook_script_path):
    """The reverse of merge(): removes exactly the hook groups this tool
    added, by exact command match, and nothing else. Returns
    (new_settings, removed_events). Does not mutate the input.

    An event key is dropped entirely once it's empty, rather than left as
    "Stop": [] — tidier, and matches how the file looked before this tool
    ever touched it, for someone who only ever had this tool's hooks there.
    """
    settings = json.loads(json.dumps(settings))
    removed = []
    for event in EVENTS:
        command = hook_command(hook_script_path, event)
        groups = settings.get("hooks", {}).get(event, [])
        kept = [g for g in groups
                if not any(h.get("command") == command for h in g.get("hooks", []))]
        if len(kept) != len(groups):
            removed.append(event)
        if kept:
            settings["hooks"][event] = kept
        elif event in settings.get("hooks", {}):
            del settings["hooks"][event]
    if "hooks" in settings and not settings["hooks"]:
        del settings["hooks"]
    return settings, removed


def main():
    yes = "--yes" in sys.argv
    removing = "--remove" in sys.argv
    hook_script_path = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else None
    if not hook_script_path:
        print("usage: configure_hooks.py <path-to-session-monitor.sh> [--yes] [--remove]",
              file=sys.stderr)
        return 1

    path = settings_path()
    try:
        settings, existed = load(path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if removing:
        if not existed:
            print(f"{path} doesn't exist — nothing to remove.")
            return 0
        new_settings, changed = unmerge(settings, hook_script_path)
        verb, changed_verb = "remove", "removed from"
    else:
        new_settings, changed = merge(settings, hook_script_path)
        verb, changed_verb = "add", "added to"

    if not changed:
        state = "present" if not removing else "absent"
        print(f"Nothing to do — every hook is already {state}.")
        return 0

    if removing:
        print(f"This will remove the following hooks from {path}:")
    elif existed:
        print(f"This will add the following hooks to {path}:")
    else:
        print(f"This will create {path} and add the following hooks:")
    for event in changed:
        print(f"  {event:<18} -> {hook_command(hook_script_path, event)}")
    if existed:
        untouched = [e for e in EVENTS if e not in changed]
        if untouched:
            print(f"\nExisting hooks under {', '.join(untouched)}, and "
                  f"everything else in {path}, are left exactly as they are.")
        else:
            print(f"\nEverything else in {path} is left exactly as it is.")

    if not yes:
        reply = input("\nProceed? [y/N] ").strip().lower()
        if reply not in ("y", "yes"):
            print("Aborted — nothing written.")
            return 1

    backup_path = backup(path)
    if backup_path:
        print(f"Backed up existing settings to {backup_path}")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new_settings, indent=2) + "\n")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
