#!/usr/bin/env python3
"""Tests for scripts/configure_hooks.py — the installer's settings.json merge.

Run:  python3 tests/test_configure_hooks.py   (from cc-session-monitor/)

This is the one genuinely new piece of logic in the public release: something
that writes to a stranger's ~/.claude/settings.json unattended. Every test
here uses a CC_SETTINGS_PATH override — none of them ever touch a real
settings.json, including the one on this machine.
"""

import importlib.machinery
import importlib.util
import json
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts/configure_hooks.py"

spec = importlib.util.spec_from_loader(
    "configure_hooks", importlib.machinery.SourceFileLoader("configure_hooks", str(SCRIPT))
)
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

failures = []
passes = 0


def check(name, condition, detail=""):
    global passes
    if condition:
        passes += 1
        print(f"  ok    {name}")
    else:
        failures.append(f"{name}: {detail}")
        print(f"  FAIL  {name} {detail}")


HOOK_PATH = "/home/alex/.claude/hooks/session-monitor.sh"

# --- merge(): pure logic, no filesystem ------------------------------------

print("\nunit: merge() against an empty settings dict")
new_settings, added = ch.merge({}, HOOK_PATH)
check("all six events get added from empty", sorted(added) == sorted(ch.EVENTS),
      f"got {added}")
check("hooks key created", "hooks" in new_settings)
for event in ch.EVENTS:
    check(f"{event} has exactly one hook group",
          len(new_settings["hooks"][event]) == 1)
    cmd = new_settings["hooks"][event][0]["hooks"][0]["command"]
    check(f"{event} command uses the right event arg",
          cmd == f"sh {HOOK_PATH} {ch.EVENT_ARG[event]}", f"got {cmd!r}")

print("\nunit: merge() does not mutate its input")
original = {"hooks": {}}
ch.merge(original, HOOK_PATH)
check("input dict untouched", original == {"hooks": {}}, f"got {original}")

print("\nunit: merge() preserves unrelated existing hooks")
existing = {
    "hooks": {
        "PreToolUse": [{"hooks": [{"type": "command",
                                    "command": "bash ~/.claude/hooks/someone-elses-guard.sh"}]}],
    },
    "statusLine": {"type": "command", "command": "echo hi"},
    "permissions": {"defaultMode": "auto"},
}
new_settings, added = ch.merge(existing, HOOK_PATH)
check("someone else's PreToolUse hook survives",
      any(h["hooks"][0]["command"] == "bash ~/.claude/hooks/someone-elses-guard.sh"
          for h in new_settings["hooks"]["PreToolUse"]))
check("our PreToolUse hook is appended alongside it, not replacing it",
      len(new_settings["hooks"]["PreToolUse"]) == 2)
check("PreToolUse is in the added list even though the key already existed",
      "PreToolUse" in added)
check("statusLine, unrelated to hooks entirely, is untouched",
      new_settings["statusLine"] == {"type": "command", "command": "echo hi"})
check("permissions, unrelated to hooks entirely, is untouched",
      new_settings["permissions"] == {"defaultMode": "auto"})

print("\nunit: merge() is idempotent")
twice_settings, added_second_time = ch.merge(new_settings, HOOK_PATH)
check("re-merging an already-merged settings dict adds nothing",
      added_second_time == [], f"got {added_second_time}")
check("re-merging does not duplicate our own hook entries",
      len(twice_settings["hooks"]["PreToolUse"]) == 2,
      f"got {len(twice_settings['hooks']['PreToolUse'])} entries — expected "
      f"still 2 (someone else's + ours), a duplicate means idempotency broke")

print("\nunit: merge() detects our hook by exact command, not just event name")
# A settings dict that already has a PreToolUse entry for a DIFFERENT hook
# script path (e.g. an older install pointed somewhere else) must not be
# mistaken for "already configured" — the exact command string is what's
# compared, not merely whether the event key is present.
different_path_settings = {
    "hooks": {"PreToolUse": [{"hooks": [{"type": "command",
                                          "command": f"sh /old/path/session-monitor.sh pretooluse"}]}]}
}
merged, added = ch.merge(different_path_settings, HOOK_PATH)
check("a hook at a different path does not block adding the current one",
      "PreToolUse" in added)
check("both the old-path and new-path hooks end up present",
      len(merged["hooks"]["PreToolUse"]) == 2)

# --- unmerge(): the uninstaller's half -------------------------------------

print("\nunit: unmerge() removes exactly what merge() added, nothing else")
installed, _ = ch.merge({
    "hooks": {"PreToolUse": [{"hooks": [{"type": "command",
                                          "command": "bash ~/my-own-guard.sh"}]}]},
    "permissions": {"defaultMode": "auto"},
}, HOOK_PATH)
removed_settings, removed = ch.unmerge(installed, HOOK_PATH)
check("all six events reported as removed", sorted(removed) == sorted(ch.EVENTS),
      f"got {removed}")
check("someone else's PreToolUse hook survives uninstall",
      any(h["hooks"][0]["command"] == "bash ~/my-own-guard.sh"
          for h in removed_settings["hooks"]["PreToolUse"]))
check("our PreToolUse entry is gone, theirs is the only one left",
      len(removed_settings["hooks"]["PreToolUse"]) == 1)
check("an event with ONLY our hook is dropped entirely, not left as []",
      "SessionStart" not in removed_settings.get("hooks", {}))
check("unrelated top-level keys survive uninstall",
      removed_settings["permissions"] == {"defaultMode": "auto"})

print("\nunit: unmerge() on settings with nothing of ours installed")
untouched_settings, removed = ch.unmerge({"hooks": {}}, HOOK_PATH)
check("nothing reported removed when nothing was there", removed == [])
check("empty hooks dict left as empty hooks dict",
      untouched_settings == {} or untouched_settings == {"hooks": {}},
      f"got {untouched_settings}")

print("\nunit: unmerge() does not mutate its input")
original = json.loads(json.dumps(installed))
ch.unmerge(installed, HOOK_PATH)
check("input dict untouched", installed == original)

print("\nunit: merge() then unmerge() round-trips to the original settings")
starting = {
    "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "notify-send done"}]}]},
    "statusLine": {"type": "command", "command": "echo hi"},
}
after_merge, _ = ch.merge(starting, HOOK_PATH)
after_unmerge, _ = ch.unmerge(after_merge, HOOK_PATH)
check("a full install followed by a full uninstall restores the original",
      after_unmerge == starting, f"got {after_unmerge}")

# --- load(): malformed JSON must stop the script cold -----------------------

print("\nunit: load() refuses malformed JSON rather than treating it as empty")
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
    fh.write("{not valid json at all")
    bad_path = pathlib.Path(fh.name)
try:
    ch.load(bad_path)
    check("malformed JSON raises rather than silently returning {}", False,
          "load() returned normally instead of raising")
except ValueError as exc:
    check("malformed JSON raises ValueError", True)
    check("the error names the file", str(bad_path) in str(exc), f"got {exc}")
bad_path.unlink()

print("\nunit: load() treats a missing file as empty, not an error")
missing = pathlib.Path(tempfile.mkdtemp()) / "does-not-exist.json"
settings, existed = ch.load(missing)
check("missing file returns an empty dict", settings == {})
check("missing file is reported as not having existed", existed is False)

print("\nunit: load() round-trips real JSON correctly")
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
    json.dump({"hooks": {"Stop": []}, "other": 1}, fh)
    real_path = pathlib.Path(fh.name)
settings, existed = ch.load(real_path)
check("existing valid file loads intact",
      settings == {"hooks": {"Stop": []}, "other": 1})
check("existing valid file is reported as having existed", existed is True)
real_path.unlink()

# --- backup(): never silently overwrites a previous backup -----------------

print("\nunit: backup()")
with tempfile.TemporaryDirectory() as tmp:
    target = pathlib.Path(tmp) / "settings.json"
    target.write_text('{"a": 1}')
    dest = ch.backup(target)
    check("backup file created", dest is not None and dest.exists())
    check("backup content matches the original exactly",
          dest.read_text() == '{"a": 1}')
    check("original file left untouched by backup()",
          target.read_text() == '{"a": 1}')

    # Force TWO backups at the exact same timestamp (env override pins it
    # deterministically, no reliance on real-clock timing). A real
    # install-then-uninstall smoke test hit this for real: same-second calls
    # used to raise FileExistsError instead of producing a second backup.
    import os
    os.environ["CC_CONFIGURE_HOOKS_NOW"] = "1700000000"
    try:
        first = ch.backup(target)
        second = ch.backup(target)
        check("a same-second collision does not raise",
              True)
        check("the second backup gets a distinct name, not the first one again",
              second != first, f"both were {first}")
        check("both backups exist on disk afterward",
              first.exists() and second.exists())
        check("neither backup was overwritten by the other",
              first.read_text() == second.read_text() == '{"a": 1}')
    except FileExistsError as exc:
        check("a same-second collision does not raise", False, str(exc))
    finally:
        del os.environ["CC_CONFIGURE_HOOKS_NOW"]

with tempfile.TemporaryDirectory() as tmp:
    missing_target = pathlib.Path(tmp) / "nope.json"
    check("backing up a file that doesn't exist returns None, not an error",
          ch.backup(missing_target) is None)

# --- result -----------------------------------------------------------------

print(f"\n{passes} passed, {len(failures)} failed")
for f in failures:
    print(f"  - {f}")
sys.exit(1 if failures else 0)
