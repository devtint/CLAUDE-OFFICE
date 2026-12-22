---
name: claude-office
description: Start, show or stop the Claude office, a pixel room inside the Claude desktop app's side panel where every active Claude Code session is a little Claude agent. Use when the user says "start the office", "show the office", "open Claude office", "stop the office", "close the office", "mini pet" or "pet in the sidebar".
---

# Claude office

A pixel room for the Claude desktop app's built-in browser panel, or any browser, where every active Claude Code
session is a little Claude. A small local server reads the transcripts in `~/.claude/projects`; it never calls
Claude. Only one runs at a time, so the start command is always safe to run.

For what the room shows, its settings and keys, read `docs/GUIDE.md` in this folder, but only when the user asks
about them. Two things they ask for often: the settings open by tapping the Raspberry Pi on the shelf (or `S`), and
the journal of the day by tapping the Today board (or `J`).

## Start or show

The launcher starts the server in the background and returns at once. Use the command for the OS.

Windows (PowerShell):

```powershell
Start-Process pythonw -ArgumentList ('"' + "${CLAUDE_SKILL_DIR}\open-office.pyw" + '"'), '--server'
```

macOS or Linux (Bash):

```bash
python3 "${CLAUDE_SKILL_DIR}/open-office.pyw" --server
```

Then open `http://127.0.0.1:7788` with the built-in browser's `preview_start` tool (`url` only, no
launch.json needed).

To try it without sessions: `http://127.0.0.1:7788/?demo` (made-up sessions that come and go).

## Stop

The same command with `--stop` in place of `--server`.

## Restart (after changing the files)

Run the stop command (in PowerShell add `-Wait`), then the start command, then reload the page.

Then reply in one short line, for example "The office is open in the side panel." Do not read the
scripts or explain how they work unless the user asks.

## Desktop shortcuts

`python "${CLAUDE_SKILL_DIR}/install.py"` (`python3` on macOS and Linux) makes two desktop shortcuts: `Claude Office`
starts the server if needed and opens the office in a small browser app window (Edge, Chrome, Brave
or Chromium), and `Claude Office Off` stops it. They are `.lnk` files on Windows, `.app` bundles on
macOS and `.desktop` files on Linux. Run it again if the shortcuts are lost or this folder moves;
`--uninstall` removes them. If the office is a Claude Code plugin, an update moves it to a new
folder: make the shortcuts again after one. Office windows opened by the launcher (URL with `?app`) close themselves
when the server stops; the side panel keeps its last picture.

## Hooks

A plugin brings its hooks. In a git clone, `install.py --hooks` adds them and `--uninstall-hooks` removes them.

If something is wrong, the last error is in `office-error.log` in this folder.
