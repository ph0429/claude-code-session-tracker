#!/usr/bin/env python3
"""Tests for session-monitor.sh and ccstatus.

Run:  python3 tests/test_session_monitor.py   (from cc-session-monitor/)

The real files live in this repo; ~/.claude/hooks and ~/.local/bin hold only
symlinks (see install.sh). Tests run through the symlinks deliberately — that
is the actual path Claude Code invokes, and a broken link is the one failure
mode that would otherwise go unnoticed until a session silently stops reporting.

The hook is tested by piping real payload shapes into it and asserting the spool
contents, because stdin/stdout is the actual Claude Code contract. The fail-open
cases carry regression-grade weight: their failure mode is a hung session.
"""

import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
HOOK_REAL = REPO / "hooks/session-monitor.sh"
CCSTATUS_REAL = REPO / "bin/ccstatus"
CCWATCH_REAL = REPO / "bin/ccwatch"
HOOK_LINK = pathlib.Path.home() / ".claude/hooks/session-monitor.sh"
CCSTATUS_LINK = pathlib.Path.home() / ".local/bin/ccstatus"
SID = "11111111-2222-3333-4444-555555555555"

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


def run_hook(payload, event="pretooluse", spool=None, env=None, hook=HOOK_LINK):
    """Fire the hook. Returns (returncode, stdout, stderr).

    Defaults to the symlink at ~/.claude/hooks — the path Claude Code actually
    calls — not the real file in this repo.
    """
    e = dict(os.environ, CC_MONITOR_SPOOL=str(spool))
    if env:
        e.update(env)
    proc = subprocess.run(
        ["sh", str(hook), event],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        env=e,
    )
    return proc.returncode, proc.stdout, proc.stderr


def marker(spool, sid=SID):
    path = pathlib.Path(spool) / f"{sid}.json"
    return json.loads(path.read_text()) if path.exists() else None


# --- regression: the install-time symlinks ----------------------------------
#
# session-monitor.sh and ccstatus now live in this repo, with ~/.claude/hooks
# and ~/.local/bin holding symlinks (install.sh). If a re-install, an editor,
# or a stray `mv` ever replaces a link with a real copy, the two files drift
# and Claude Code silently runs a stale version. Both must fail loudly instead.

print("\nregression: install symlinks")
check("hook location is a symlink, not a copy", HOOK_LINK.is_symlink(),
      f"{HOOK_LINK} is a real file — re-run install.sh")
check("hook symlink points at this repo",
      HOOK_LINK.resolve() == HOOK_REAL.resolve(),
      f"{HOOK_LINK} -> {HOOK_LINK.resolve()}, expected {HOOK_REAL.resolve()}")
check("ccstatus location is a symlink, not a copy", CCSTATUS_LINK.is_symlink(),
      f"{CCSTATUS_LINK} is a real file — re-run install.sh")
check("ccstatus symlink points at this repo",
      CCSTATUS_LINK.resolve() == CCSTATUS_REAL.resolve(),
      f"{CCSTATUS_LINK} -> {CCSTATUS_LINK.resolve()}, expected {CCSTATUS_REAL.resolve()}")

with tempfile.TemporaryDirectory() as spool:
    # Invoking through the symlink and through the real path must behave
    # identically — that is the whole premise the rest of this suite runs on.
    payload = {"session_id": SID, "cwd": "/x", "tool_name": "Bash"}
    run_hook(payload, "pretooluse", spool, hook=HOOK_LINK)
    via_link = marker(spool)
    run_hook({**payload, "session_id": SID}, "pretooluse", spool, hook=HOOK_REAL)
    via_real = marker(spool)
    check("symlink and real path behave identically",
          via_link and via_real and via_link["cwd"] == via_real["cwd"] == "/x")

# --- integration: the hook contract -----------------------------------------

print("\nintegration: hook contract")
with tempfile.TemporaryDirectory() as spool:
    payload = {
        "session_id": SID,
        "cwd": "/Users/x/Desktop/widgets/active/data-sync-scan",
        "tool_name": "Bash",
        "transcript_path": "/tmp/nonexistent.jsonl",
        "tool_input": {"command": "ls"},
    }
    rc, out, _ = run_hook(payload, "pretooluse", spool)
    rec = marker(spool)
    check("exits 0", rc == 0, f"rc={rc}")
    check("stdout empty", out == "", f"got {out!r}")
    check("marker written", rec is not None)
    check("session_id captured", rec and rec["session_id"] == SID)
    check("event captured", rec and rec["event"] == "pretooluse")
    check("cwd captured", rec and rec["cwd"].endswith("data-sync-scan"))
    check("tool_name captured", rec and rec["tool_name"] == "Bash")
    check("ts is numeric", rec and isinstance(rec["ts"], int))

with tempfile.TemporaryDirectory() as spool:
    # A nested tool_input carrying its own "cwd" must not shadow the real field.
    payload = {
        "session_id": SID,
        "cwd": "/real/path",
        "tool_name": "Edit",
        "tool_input": {"cwd": "/decoy/path", "tool_name": "Decoy"},
    }
    run_hook(payload, "pretooluse", spool)
    rec = marker(spool)
    check("nested field does not shadow cwd", rec and rec["cwd"] == "/real/path",
          f"got {rec and rec['cwd']}")
    check("nested field does not shadow tool_name",
          rec and rec["tool_name"] == "Edit", f"got {rec and rec['tool_name']}")

with tempfile.TemporaryDirectory() as spool:
    # SessionEnd removes the row rather than leaving a stale marker. This is the
    # exact failure the leftover /tmp/crew.agents markers demonstrated.
    run_hook({"session_id": SID, "cwd": "/x"}, "start", spool)
    check("marker exists before sessionend", marker(spool) is not None)
    run_hook({"session_id": SID, "cwd": "/x"}, "sessionend", spool)
    check("sessionend clears marker", marker(spool) is None)

with tempfile.TemporaryDirectory() as spool:
    # Each event overwrites, so the marker is a state not a log.
    run_hook({"session_id": SID, "cwd": "/x"}, "prompt", spool)
    run_hook({"session_id": SID, "cwd": "/x"}, "notification", spool)
    files = list(pathlib.Path(spool).glob("*.json"))
    check("one marker per session", len(files) == 1, f"got {len(files)}")
    check("last event wins", marker(spool)["event"] == "notification")

# --- regression: fail open, always ------------------------------------------

print("\nregression: fail open")
for label, payload, event in [
    ("malformed json", "{not json at all", "pretooluse"),
    ("empty stdin", "", "pretooluse"),
    ("no session_id", '{"cwd":"/x"}', "pretooluse"),
    ("null session_id", '{"session_id":null}', "pretooluse"),
    ("unknown event", '{"session_id":"' + SID + '"}', "whatever"),
    ("no event arg", '{"session_id":"' + SID + '"}', ""),
]:
    with tempfile.TemporaryDirectory() as spool:
        rc, out, err = run_hook(payload, event, spool)
        check(f"{label}: exits 0", rc == 0, f"rc={rc} stderr={err.strip()!r}")
        check(f"{label}: stdout empty", out == "", f"got {out!r}")

with tempfile.TemporaryDirectory() as parent:
    # Unwritable spool: still silent, still exit 0.
    spool = pathlib.Path(parent) / "locked" / "spool"
    spool.parent.mkdir()
    spool.parent.chmod(0o500)
    try:
        rc, out, _ = run_hook({"session_id": SID}, "pretooluse", spool)
        check("unwritable spool: exits 0", rc == 0, f"rc={rc}")
        check("unwritable spool: stdout empty", out == "", f"got {out!r}")
    finally:
        spool.parent.chmod(0o700)

with tempfile.TemporaryDirectory() as spool:
    # A session id is used as a filename, so it must never carry a path.
    rc, out, _ = run_hook({"session_id": "../../etc/passwd"}, "pretooluse", spool)
    escaped = list(pathlib.Path(spool).parent.glob("passwd"))
    check("path traversal rejected", rc == 0 and not escaped)
    check("no marker for bad id", not list(pathlib.Path(spool).glob("*.json")))

with tempfile.TemporaryDirectory() as spool:
    # Quotes in a value must not produce unparseable JSON.
    rc, _, _ = run_hook('{"session_id":"' + SID + '","cwd":"/a\\"b/c"}',
                        "pretooluse", spool)
    try:
        rec = marker(spool)
        check("quote in value keeps marker parseable", rec is not None)
    except json.JSONDecodeError as exc:
        check("quote in value keeps marker parseable", False, str(exc))

# --- unit: state derivation and context parsing -----------------------------

print("\nunit: ccstatus")
# ccstatus has no .py suffix, so the loader has to be named explicitly.
# Loaded through the symlink deliberately — see the symlink regression block.
spec = importlib.util.spec_from_loader(
    "ccstatus",
    importlib.machinery.SourceFileLoader("ccstatus", str(CCSTATUS_LINK)),
)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

check("notification ranks first", cc.STATES["notification"][1] == 0)
check("notification labelled clearly", cc.STATES["notification"][0] == "NEEDS YOU")
check("working ranks below done",
      cc.STATES["pretooluse"][1] > cc.STATES["stop"][1])
check("unknown event does not crash", cc.UNKNOWN[0] == "?")
check("every state carries a traffic-light symbol",
      all(len(v) == 4 and v[3] for v in cc.STATES.values()))
check("unknown state carries a symbol too", len(cc.UNKNOWN) == 4 and cc.UNKNOWN[3])

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    fh.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
    fh.write(json.dumps({"message": {"usage": {"input_tokens": 1000}}}) + "\n")
    fh.write(json.dumps({"message": {"usage": {
        "input_tokens": 10_000, "cache_read_input_tokens": 30_000,
        "output_tokens": 10_000}}}) + "\n")
    transcript = fh.name
# input-side fields only: 10_000 + 30_000 = 40_000 tokens against whatever
# cc.CONTEXT_WINDOW is set to (1M for the current Claude 5 models — see the
# comment on that constant; it used to be a stale 200K and, combined with
# output_tokens being summed in as well, produced 300%+ readings on live
# sessions with a large cache_read_input_tokens).
expected = round(100 * 40_000 / cc.CONTEXT_WINDOW)
check("context pct sums input-side fields only",
      cc.context_pct(transcript) == expected, f"got {cc.context_pct(transcript)}")
check("missing transcript returns None", cc.context_pct("/nope.jsonl") is None)
check("empty transcript path returns None", cc.context_pct("") is None)
os.unlink(transcript)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    # A large output_tokens on its own must not be able to push the reading
    # past 100% — the exact symptom the bug produced on live sessions.
    fh.write(json.dumps({"message": {"usage": {
        "input_tokens": 5_000, "cache_read_input_tokens": 10_000,
        "output_tokens": 500_000}}}) + "\n")
    huge_output = fh.name
check("a large output_tokens cannot push context over its true share",
      cc.context_pct(huge_output) == round(100 * 15_000 / cc.CONTEXT_WINDOW),
      f"got {cc.context_pct(huge_output)}")
os.unlink(huge_output)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    # The exact usage block pulled from a real running session that first
    # exposed this bug (cc-session-monitor/tests, 2026-08-13): reported 307%
    # before CONTEXT_WINDOW was corrected from 200K to 1M. A reading can be
    # informative or wrong, but it must never exceed 100.
    fh.write(json.dumps({"message": {"usage": {
        "input_tokens": 1, "cache_creation_input_tokens": 1899,
        "cache_read_input_tokens": 487_645, "output_tokens": 359}}}) + "\n")
    real_case = fh.name
check("the real session that exposed this bug no longer reads over 100%",
      cc.context_pct(real_case) <= 100, f"got {cc.context_pct(real_case)}")
os.unlink(real_case)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    fh.write('{"broken\n{"message":{"content":"no usage here"}}\n')
    nousage = fh.name
check("transcript with no usage returns None", cc.context_pct(nousage) is None)
os.unlink(nousage)

check("age formats seconds", cc.age(5) == "5s")
check("age formats minutes", cc.age(300) == "5m")
check("age formats hours", cc.age(7200) == "2h")

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    check("empty spool yields no rows", cc.load() == [])

    now = int(time.time())
    (pathlib.Path(spool) / "a.json").write_text(json.dumps(
        {"session_id": "a", "event": "pretooluse", "cwd": "/x/alpha", "ts": now}))
    (pathlib.Path(spool) / "b.json").write_text(json.dumps(
        {"session_id": "b", "event": "notification", "cwd": "/x/beta", "ts": now}))
    (pathlib.Path(spool) / "old.json").write_text(json.dumps(
        {"session_id": "old", "event": "pretooluse", "cwd": "/x/ghost",
         "ts": now - cc.TTL_SECONDS - 60}))
    (pathlib.Path(spool) / "junk.json").write_text("{half-written")

    rows = cc.load()
    ids = [r["session_id"] for r in rows]
    check("stale marker aged out", "old" not in ids, f"got {ids}")
    check("unparseable marker skipped", "junk" not in ids, f"got {ids}")
    check("needs-you sorts first", ids and ids[0] == "b", f"got {ids}")
    check("project is basename of cwd",
          rows[0]["project"] == "beta", f"got {rows[0]['project']}")

# Label disambiguation. Regression: the first live run rendered two sessions in
# the same project directory as two identical rows.
print("\nunit: label disambiguation")
check("distinct basenames stay short",
      cc.unique_labels({"/a/alpha", "/b/beta"})
      == {"/a/alpha": "alpha", "/b/beta": "beta"})

labels = cc.unique_labels({"/x/work/api", "/y/work/api"})
check("colliding basenames deepen to the distinguishing segment",
      labels == {"/x/work/api": "x/work/api", "/y/work/api": "y/work/api"},
      f"got {labels}")
check("deepening stops as soon as it is unique",
      cc.unique_labels({"/a/deep/nest/api", "/a/deep/other/api"})
      == {"/a/deep/nest/api": "nest/api", "/a/deep/other/api": "other/api"},
      f"got {cc.unique_labels({'/a/deep/nest/api', '/a/deep/other/api'})}")
check("unknown cwd tolerated", cc.unique_labels({"?"}) == {"?": "?"})
check("empty set tolerated", cc.unique_labels(set()) == {})

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    # The real case: two sessions, same directory, no path can separate them.
    for sid in ("aaaa1111", "bbbb2222"):
        (pathlib.Path(spool) / f"{sid}.json").write_text(json.dumps(
            {"session_id": sid, "event": "pretooluse",
             "cwd": "/Users/x/Desktop/widgets", "ts": now}))
    projects = sorted(r["project"] for r in cc.load())
    check("same-dir sessions get distinct labels",
          len(set(projects)) == 2, f"got {projects}")
    check("same-dir labels keep the project name",
          all(p.startswith("widgets:") for p in projects), f"got {projects}")

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    # A lone session must not gain a noisy suffix.
    (pathlib.Path(spool) / "solo.json").write_text(json.dumps(
        {"session_id": "solo9999", "event": "stop",
         "cwd": "/Users/x/Desktop/widgets", "ts": now}))
    check("single session keeps a clean label",
          cc.load()[0]["project"] == "widgets", f"got {cc.load()[0]['project']}")

# --- unit: traffic-light rendering (--plain vs default) ---------------------

print("\nunit: traffic-light rendering")


def run_ccstatus(args, spool):
    proc = subprocess.run(
        [sys.executable, str(CCSTATUS_LINK), *args],
        capture_output=True, text=True,
        env=dict(os.environ, CC_MONITOR_SPOOL=str(spool)),
    )
    return proc.stdout


class _FakeTTY(io.StringIO):
    def isatty(self):
        return True


def run_ccstatus_coloured(spool):
    """Run ccstatus's own colour path in-process.

    subprocess.run's pipe is never a tty, so `run_ccstatus([], spool)` always
    takes the no-colour branch — it cannot exercise ANSI output at all. A real
    pty was tried here first (both `pty.openpty` and `script`) and neither
    behaved reliably in this sandbox, so this monkeypatches isatty() instead
    and calls cc.main() directly, in the same process, against the already
    -imported module.
    """
    cc.SPOOL = pathlib.Path(spool)
    fake = _FakeTTY()
    old_argv, old_stdout = sys.argv, sys.stdout
    sys.argv, sys.stdout = ["ccstatus"], fake
    try:
        cc.main()
    finally:
        sys.stdout, sys.argv = old_stdout, old_argv
    return fake.getvalue()


with tempfile.TemporaryDirectory() as spool:
    now = int(time.time())
    (pathlib.Path(spool) / "a.json").write_text(json.dumps(
        {"session_id": "a", "event": "notification", "cwd": "/x/alpha",
         "ts": now}))

    default_out = run_ccstatus([], spool)
    plain_out = run_ccstatus(["--plain"], spool)

    check("default output carries the red-light symbol",
          "\U0001f534" in default_out, f"got {default_out!r}")
    check("--plain strips the symbol",
          "\U0001f534" not in plain_out, f"got {plain_out!r}")
    check("--plain keeps the state label",
          "NEEDS YOU" in plain_out, f"got {plain_out!r}")
    check("--plain header has no leading blank column",
          plain_out.splitlines()[0].startswith("STATE"),
          f"got {plain_out.splitlines()[0]!r}")

with tempfile.TemporaryDirectory() as spool:
    # An empty spool must say so plainly in both modes, not print a bare header.
    check("empty spool, default mode",
          run_ccstatus([], spool).strip() == "no live sessions")
    check("empty spool, --plain mode",
          run_ccstatus(["--plain"], spool).strip() == "no live sessions")

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    (pathlib.Path(spool) / "a.json").write_text(json.dumps(
        {"session_id": "a", "event": "pretooluse", "cwd": "/x", "ts": now}))
    row = cc.load()[0]
    check("row carries a symbol field", "symbol" in row and row["symbol"])
    check("--json output never leaks ANSI or emoji fields",
          not any(k in json.loads(run_ccstatus(["--json"], spool))[0]
                   for k in ("colour", "symbol")))

# --- unit / regression: stalled-session detection ---------------------------
#
# Built after a real miss: a session sat on an actual permission prompt for
# 400+s while showing plain green "working", because no hook fires for "now
# blocked awaiting your approval" — Notification never arrived for a
# background tab in a focused app. There is no event to trust here, only age
# on a `working` row, so this is a heuristic, not a fact — see the
# STALL_SECONDS comment for why 30s trades false positives for not repeating
# that miss.

print("\nunit: stalled-session detection")

check("stalled sits below NEEDS YOU, above done/working/idle",
      cc.STATES["notification"][1] < cc.STATES["stalled"][1] <
      cc.STATES["stop"][1] < cc.STATES["pretooluse"][1] <
      cc.STATES["start"][1],
      "rank ordering must be: notify < stalled < done < working < idle")
check("stalled keeps the working label, not a new state name",
      cc.STATES["stalled"][0] == "working")
check("stalled uses its own symbol, distinct from plain working",
      cc.STATES["stalled"][3] != cc.STATES["pretooluse"][3])

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    (pathlib.Path(spool) / "fresh.json").write_text(json.dumps(
        {"session_id": "fresh", "event": "pretooluse", "cwd": "/x/fresh",
         "ts": now - (cc.STALL_SECONDS - 1)}))
    (pathlib.Path(spool) / "stale.json").write_text(json.dumps(
        {"session_id": "stale", "event": "pretooluse", "cwd": "/x/stale",
         "ts": now - cc.STALL_SECONDS}))
    (pathlib.Path(spool) / "promptstale.json").write_text(json.dumps(
        {"session_id": "promptstale", "event": "prompt", "cwd": "/x/ps",
         "ts": now - cc.STALL_SECONDS - 5}))
    (pathlib.Path(spool) / "idlestale.json").write_text(json.dumps(
        # idle and done are never subject to staleness — only a pending
        # tool call or prompt implies a possible blocked permission dialog.
        {"session_id": "idlestale", "event": "start", "cwd": "/x/is",
         "ts": now - cc.STALL_SECONDS - 100}))
    by_id = {r["session_id"]: r for r in cc.load()}

    check("just under the threshold is not stalled",
          by_id["fresh"]["stalled"] is False)
    check("at the threshold, pretooluse is stalled",
          by_id["stale"]["stalled"] is True)
    check("at the threshold, an unresolved prompt is stalled too",
          by_id["promptstale"]["stalled"] is True)
    check("idle never gets flagged stalled regardless of age",
          by_id["idlestale"]["stalled"] is False)
    check("a stalled row still reports as the working state",
          by_id["stale"]["state"] == "working")
    check("a stalled row sorts below NEEDS YOU but above done/working/idle",
          by_id["stale"]["rank"] == cc.STATES["stalled"][1])

# --- unit / regression: context-warning threshold ---------------------------
#
# Independent of the stalled flag above — one answers "does this need me",
# the other "is it running out of room" — verified together here because a
# real row can carry both at once and neither should suppress the other.

print("\nunit: context-warning threshold")

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    tokens_at_threshold = round(cc.CONTEXT_WARN_PCT * cc.CONTEXT_WINDOW / 100)
    fh.write(json.dumps({"message": {"usage": {
        "input_tokens": tokens_at_threshold, "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0}}}) + "\n")
    at_threshold = fh.name
with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    # A gap of a full percentage point, not a token or two — round() would
    # otherwise land back on the threshold and the test would prove nothing.
    one_pct = cc.CONTEXT_WINDOW // 100
    fh.write(json.dumps({"message": {"usage": {
        "input_tokens": tokens_at_threshold - one_pct,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}) + "\n")
    just_under = fh.name

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    (pathlib.Path(spool) / "hi.json").write_text(json.dumps(
        {"session_id": "hi", "event": "stop", "cwd": "/x/hi", "ts": now,
         "transcript_path": at_threshold}))
    (pathlib.Path(spool) / "lo.json").write_text(json.dumps(
        {"session_id": "lo", "event": "stop", "cwd": "/x/lo", "ts": now,
         "transcript_path": just_under}))
    by_id = {r["session_id"]: r for r in cc.load()}
    check(f"context_warn true at exactly {cc.CONTEXT_WARN_PCT}%",
          by_id["hi"]["context_warn"] is True,
          f"pct={by_id['hi']['context_pct']}")
    check("context_warn false just under the threshold",
          by_id["lo"]["context_warn"] is False,
          f"pct={by_id['lo']['context_pct']}")
os.unlink(at_threshold)
os.unlink(just_under)

with tempfile.TemporaryDirectory() as spool:
    # A row can be both stalled AND over the context threshold — the two
    # channels must coexist rather than one masking the other.
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
        fh.write(json.dumps({"message": {"usage": {
            "input_tokens": tokens_at_threshold, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0}}}) + "\n")
        both_transcript = fh.name
    (pathlib.Path(spool) / "both.json").write_text(json.dumps(
        {"session_id": "both", "event": "pretooluse", "cwd": "/x/both",
         "ts": now - cc.STALL_SECONDS, "transcript_path": both_transcript}))
    row = cc.load()[0]
    check("a row can be stalled and over the context threshold at once",
          row["stalled"] is True and row["context_warn"] is True)
    os.unlink(both_transcript)

with tempfile.TemporaryDirectory() as spool:
    # The real incident, replayed: the marker exactly as found in
    # /tmp/cc-sessions for the stuck session, frozen at the timestamp that
    # had already left it 401s stale. This is the case that must never
    # render as plain green "working" again.
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    (pathlib.Path(spool) / "stuck.json").write_text(json.dumps(
        {"session_id": "aaaa0000-1111-2222-3333-444455556666",
         "event": "pretooluse",
         "cwd": "/Users/alex/Desktop/widgets/active/billing-app",
         "tool_name": "Bash", "ts": now - 401}))
    row = cc.load()[0]
    check("the stuck-session incident now renders as stalled, not plain working",
          row["stalled"] is True and row["state"] == "working"
          and row["rank"] == cc.STATES["stalled"][1])

# --- regression: ccwatch redraw must not accumulate stale lines ------------
#
# The first version of ccwatch redrew in place: move the cursor up by the
# PREVIOUS frame's line count, clear each line, reprint. That broke the moment
# the row count changed between refreshes (a session ending or starting) — the
# cursor moved up by the new, shorter count, so the previous frame's extra
# line never got cleared and became a permanent orphan below the table. Each
# further change stacked another orphan on top of the last, which is exactly
# what produced a tower of stale header lines during real use on 2026-08-13.
# The fix clears the whole screen every cycle, so there is no previous frame
# to get wrong. These checks would have failed against that first version.

print("\nregression: ccwatch full-screen redraw")

ccwatch_src = CCWATCH_REAL.read_text()
check("ccwatch no longer tracks a previous-frame line count",
      "lines=" not in ccwatch_src and "$lines" not in ccwatch_src,
      "found line-count tracking — the orphan-line bug lived here")
check("ccwatch uses a full clear, not relative cursor-up",
      "\\033[2J" in ccwatch_src or "\\033[H" in ccwatch_src)
check("ccwatch source contains no relative cursor-up escape",
      "A' " not in ccwatch_src and "%dA" not in ccwatch_src,
      "found a \\033[<N>A pattern — that is the mechanism that drifted")
check("ccwatch also erases scrollback, not just the visible screen",
      "\\033[3J" in ccwatch_src,
      "expected \\033[3J — without it, \\033[2J alone leaves every past "
      "frame sitting in scrollback (a real user reported dozens of stacked "
      "tables on scroll-up / paste)")


def run_ccwatch_frames(spool, mutate_between_frames, interval="1", frames=4):
    """Run ccwatch for a few cycles, mutating the spool between frames, and
    return raw stdout. No pty: ccwatch emits its control codes unconditionally,
    it does not gate on isatty, so a plain pipe captures them faithfully.
    """
    proc = subprocess.Popen(
        ["sh", str(CCWATCH_REAL), interval],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        env=dict(os.environ, CC_MONITOR_SPOOL=str(spool)),
    )
    try:
        for _ in range(frames):
            time.sleep(float(interval) + 0.4)
            mutate_between_frames()
        time.sleep(float(interval) + 0.4)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=5)
    return out


with tempfile.TemporaryDirectory() as spool:
    spool = pathlib.Path(spool)
    now = int(time.time())
    ids = ["a", "b", "c"]
    for sid in ids:
        (spool / f"{sid}.json").write_text(json.dumps(
            {"session_id": sid, "event": "stop", "cwd": f"/x/{sid}", "ts": now}))

    # The exact real-world trigger: row count shrinks (a session ends),
    # regrows (a new one starts), then shrinks again — the sequence that
    # stacked orphans under the old cursor-relative version.
    churn = iter([
        lambda: (spool / "c.json").unlink(),
        lambda: (spool / "d.json").write_text(json.dumps(
            {"session_id": "d", "event": "stop", "cwd": "/x/d", "ts": now})),
        lambda: [(spool / f"{s}.json").unlink() for s in ("a", "d")],
        lambda: None,
    ])
    out = run_ccwatch_frames(spool, lambda: next(churn, lambda: None)())

    clears = out.count("\033[2J")
    scrollback_clears = out.count("\033[3J")
    headers = out.count("STATE")
    check("every full clear is followed by exactly one header, through churn",
          clears > 0 and clears == headers,
          f"clears={clears} headers={headers} — a mismatch means a redraw "
          f"either dropped its header or printed content without clearing")
    check("scrollback is erased exactly as often as the screen is cleared",
          scrollback_clears == clears,
          f"screen clears={clears} scrollback clears={scrollback_clears} — "
          f"a cycle that clears the screen but not scrollback is exactly "
          f"how old frames pile up for scroll-up or paste to find")
    check("no relative cursor-up escape reaches real output",
          not re.search(r"\x1b\[[0-9]+A", out),
          "found an \\033[<N>A sequence in live output")

# --- regression: the CTX-amber / row-colour collision ----------------------
#
# The first version hardcoded the same escape code, \033[0;33m, for BOTH the
# stalled-row colour and the CTX-over-threshold marker. On a `done` row (bold
# yellow, same base hue) the two were visually indistinguishable — a real user
# reported a 70%-context row not reading as flagged at all. The fix switched
# the CTX marker to reverse video, a different mechanism entirely rather than
# a different colour, so it cannot collide with ANY row colour by construction.

print("\nregression: CTX-amber must never collide with a row colour")

ccstatus_src = CCSTATUS_REAL.read_text()
check("the amber marker is reverse video, not a foreground colour",
      "\\033[1;7m" in ccstatus_src,
      "expected the literal escape \\033[1;7m — if this changed, re-verify "
      "by hand that it still can't collide with every STATES colour below")
all_row_colours = {v[2] for v in cc.STATES.values()} | {cc.UNKNOWN[2]}
check("no row colour anywhere in STATES equals the amber escape",
      "\033[1;7m" not in all_row_colours,  # real ESC byte, not source text
      f"a row colour matched the amber marker: {all_row_colours!r}")

with tempfile.TemporaryDirectory() as spool:
    # The exact reported scenario: a `done` (bold yellow) row at 70% context.
    now = int(time.time())
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
        fh.write(json.dumps({"message": {"usage": {
            "input_tokens": 700_000, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0}}}) + "\n")
        transcript = fh.name
    (pathlib.Path(spool) / "done70.json").write_text(json.dumps(
        {"session_id": "done70", "event": "stop", "cwd": "/x/report-app",
         "ts": now, "transcript_path": transcript}))
    out = run_ccstatus_coloured(spool)
    check("a flagged CTX value on a done row carries its own escape, "
          "distinct from the row's bold-yellow colour",
          "\x1b[1;7m 70%\x1b[0m" in out, f"got {out!r}")
    os.unlink(transcript)

# --- unit: session title -----------------------------------------------------

print("\nunit: session title")

check("truncate passes short text through unchanged",
      cc.truncate("short", 28) == "short")
check("truncate leaves text at exactly the limit alone",
      cc.truncate("x" * 28, 28) == "x" * 28)
check("truncate cuts and marks anything over the limit",
      cc.truncate("x" * 29, 28) == "x" * 27 + "…")
check("truncate never returns something longer than the limit",
      len(cc.truncate("x" * 200, 28)) == 28)
check("truncate renders a missing title as a dash",
      cc.truncate(None, 28) == "-")

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    fh.write(json.dumps({"type": "custom-title",
                          "customTitle": "First title"}) + "\n")
    fh.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
    fh.write(json.dumps({"type": "custom-title",
                          "customTitle": "Renamed later"}) + "\n")
    transcript = fh.name
check("session_title returns the most recent custom-title, not the first",
      cc.session_title(transcript) == "Renamed later",
      f"got {cc.session_title(transcript)!r}")
check("missing transcript path returns no title",
      cc.session_title("/nope.jsonl") is None)
check("empty transcript path returns no title",
      cc.session_title("") is None)
os.unlink(transcript)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
    fh.write(json.dumps({"type": "user", "message": {"content": "no title here"}}) + "\n")
    no_title = fh.name
check("a transcript with no custom-title entry returns None, not a crash",
      cc.session_title(no_title) is None)
os.unlink(no_title)

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
        fh.write(json.dumps({"type": "custom-title",
                              "customTitle": "Session status dashboard"}) + "\n")
        transcript = fh.name
    (pathlib.Path(spool) / "t.json").write_text(json.dumps(
        {"session_id": "t", "event": "stop", "cwd": "/x/t",
         "ts": now, "transcript_path": transcript}))
    row = cc.load()[0]
    check("load() attaches the session's title",
          row["title"] == "Session status dashboard", f"got {row['title']!r}")
    os.unlink(transcript)

with tempfile.TemporaryDirectory() as spool:
    cc.SPOOL = pathlib.Path(spool)
    now = int(time.time())
    (pathlib.Path(spool) / "notitle.json").write_text(json.dumps(
        {"session_id": "notitle", "event": "stop", "cwd": "/x/nt", "ts": now}))
    check("a session with no transcript_path gets title=None, not a crash",
          cc.load()[0]["title"] is None)

with tempfile.TemporaryDirectory() as spool:
    # --json must expose the FULL title, not the display-truncated version —
    # truncation is a rendering concern for the fixed-width terminal table,
    # not something the machine-readable path should lose data to.
    now = int(time.time())
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
        long_title = "A very long session title that exceeds the display width by a fair margin"
        fh.write(json.dumps({"type": "custom-title",
                              "customTitle": long_title}) + "\n")
        transcript = fh.name
    (pathlib.Path(spool) / "long.json").write_text(json.dumps(
        {"session_id": "long", "event": "stop", "cwd": "/x/long",
         "ts": now, "transcript_path": transcript}))
    json_row = json.loads(run_ccstatus(["--json"], spool))[0]
    check("--json keeps the full, untruncated title",
          json_row["title"] == long_title, f"got {json_row['title']!r}")

    default_out = run_ccstatus([], spool)
    check("the default table truncates a long title for display",
          long_title not in default_out and "…" in default_out,
          f"got {default_out!r}")
    os.unlink(transcript)

# --- performance: PreToolUse latency budget ---------------------------------

print("\nperformance: hook latency")
with tempfile.TemporaryDirectory() as spool:
    payload = json.dumps({"session_id": SID, "cwd": "/x", "tool_name": "Bash"})
    run_hook(payload, "pretooluse", spool)  # warm the page cache
    runs = 20
    start = time.perf_counter()
    for _ in range(runs):
        run_hook(payload, "pretooluse", spool)
    per_call_ms = (time.perf_counter() - start) / runs * 1000
    # Measured from a plain shell loop the hook costs ~14ms; this figure adds
    # python's own subprocess spawn, hence the 25ms line. The guard exists because
    # the first version used a per-field shell pipeline and cost 28ms. That is the
    # regression being fenced off, not the last millisecond.
    check(f"under 25ms per call ({per_call_ms:.1f}ms measured)",
          per_call_ms < 25, f"{per_call_ms:.1f}ms")

# --- result -----------------------------------------------------------------

print(f"\n{passes} passed, {len(failures)} failed")
for f in failures:
    print(f"  - {f}")
sys.exit(1 if failures else 0)
