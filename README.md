# Claude Code session tracker

A small tool that shows you, at a glance, what all your open Claude Code sessions are doing right now — which one is working, which one finished, and which one is stuck waiting for you to approve something.

It runs entirely on your own Mac. No server, no account, no data sent anywhere. It works by reading files that Claude Code itself already writes on your machine.

Built after trying [Tablo](https://github.com/unravel-team/tablo) (a similar idea, as a menu-bar app) and wanting something simpler: a plain table in a Terminal window instead of a menu-bar icon.

## Before you start

You need:

- A Mac
- Claude Code already installed and used at least once (this reads Claude Code's own files, so it needs to have run before)

That's it. `git`, `python3`, and `sh` all come with macOS already — nothing else to install.

## Install

**Step 1 — get the files onto your Mac.**

Easiest way, no `git` needed:

1. Go to [github.com/ph0429/claude-code-session-tracker](https://github.com/ph0429/claude-code-session-tracker)
2. Click the green **Code** button, then **Download ZIP**
3. Find the downloaded ZIP (usually in your Downloads folder) and double-click it to unzip
4. Move the unzipped folder wherever you'd like to keep it — your Desktop is fine

If you're comfortable with `git`, this works too:
```
git clone https://github.com/ph0429/claude-code-session-tracker.git
```

**Step 2 — open Terminal.**

Press `Cmd + Space`, type `Terminal`, press `Enter`.

**Step 3 — move into the folder you just downloaded.**

Type `cd ` (with a trailing space), then drag the unzipped folder from Finder straight into the Terminal window — it will fill in the full path for you — then press `Enter`.

**Step 4 — run the installer.**
```
./install.sh
```

It will show you exactly what it's about to do before it does anything, and ask you to confirm by typing `y`. It backs up your existing Claude Code settings first, so nothing you already have gets lost.

**Step 5 — start (or restart) Claude Code.**

If Claude Code was already open, close that session and start a new one — it only picks up the change on a fresh session.

## Using it

Open the folder in Finder and double-click **`bin/ccwindow.command`**. A Terminal window opens in a fixed spot on your screen, showing a live table that refreshes every 2 seconds.

If you'd rather type a command instead: open Terminal and run
```
bin/ccwatch
```
from inside the folder (or just `ccwatch`, from anywhere, once you've run the installer).

Press `Ctrl + C` to stop it.

## What you'll see

```
  STATE      TITLE                    PROJECT        CTX   AGE  TOOL
🔴 NEEDS YOU  Fix the login bug        my-app          61%   14s  Bash
🟠 working    Refactor the API layer   billing-app     20%   45s  Bash
🟡 done       Update the README        my-app          85%    2m
🟢 working    Add dark mode            widget-app      34%    6s  Read
⚪ idle       Notes                     scratch          2%   41s
```

| Symbol | Meaning |
|---|---|
| 🔴 **needs you** | It's stopped and is asking your permission to do something. Go look. |
| 🟠 **working (stalled?)** | It's supposedly busy, but hasn't moved in 30+ seconds. This is a guess, not a certainty — it might genuinely be running something long, or it might be silently stuck on a permission prompt (see the note below on why this exists). Worth a glance. |
| 🟡 **done** | Finished, waiting for your next instruction. |
| 🟢 **working** | Busy right now — the TOOL column shows what it's doing. |
| ⚪ **idle** | Open, but you haven't asked it anything yet. |

A CTX number in a highlighted block means that session's memory is over 60% full.

## Removing it

```
./uninstall.sh
```

Same posture as install: shows you what it's about to remove, backs up your settings first, asks for confirmation.

## Things worth knowing before you rely on this

- **It only works for Claude Code, not the plain Claude Chat website.** This depends on files Claude Code specifically writes on your machine — a regular claude.ai chat conversation doesn't have those, so there's nothing for this to read.
- **macOS only.** Everything here — the escape codes, the double-clickable `.command` file, the paths — was built and tested on macOS. It has not been tried on Windows or Linux, and probably needs changes to work there.
- **The 🟠 "stalled" state is a guess, not a fact.** No signal exists for "Claude Code is right now waiting on your permission" — the closest thing, a `Notification` hook, turned out not to fire reliably (in testing, it didn't fire at all for a background tab while the app was in focus on something else). So instead, this flags any session that's been "working" for more than 30 seconds without moving. That's short enough that a real long-running command — a build, a big search — will trip it too. Better an occasional false alarm than missing the real thing, but it means don't panic the instant you see orange.
- **Session titles and folder paths are written to a temporary file** (`/tmp/cc-sessions/`) that any other user account on the same Mac could read. Irrelevant on a personal laptop used by just you; worth knowing if the Mac is shared or managed by someone else.

## License

MIT — see [LICENSE](LICENSE).
