# Claude Office

[![Tests](https://github.com/devtint/CLAUDE-OFFICE/actions/workflows/tests.yml/badge.svg)](https://github.com/devtint/CLAUDE-OFFICE/actions/workflows/tests.yml)

**See what all your Claude Code sessions are doing, at a glance.** Each one is a little Claude in a pixel room:
typing at a computer, reading, waiting for a build, or picking up the intercom because it needs you.

**[Try it in your browser](https://devtint.github.io/CLAUDE-OFFICE/)**, with made-up sessions and nothing to install.

[![Claudes at work in the office: two at the computers, one waiting under an hourglass, and one going to the intercom to ask something](docs/office.gif)](https://devtint.github.io/CLAUDE-OFFICE/)

- **Know who needs you.** A Claude that waits for your permission or an answer goes to the intercom. The tab
  title counts it, and a chime and a notification are there if you want them.
- **Look back on your day.** Tap the board on the wall for the journal: time, projects, commits and tests, week
  by week and against the week before.
- **Get back to a session.** Tap a Claude to see its last steps and copy the command that resumes it.
- **A room worth keeping open.** Your city's weather in the window, a cat with its own plans, a plant that grows
  with your commits, music on the wall, and seven views to pick from.

It reads the transcripts Claude Code already saves on your computer. **It never calls Claude, so watching costs
no tokens**, and your sessions are never sent anywhere. Windows, macOS and Linux, with nothing but Python 3.8 or newer.

## Install

In Claude Code:

```text
/plugin marketplace add devtint/CLAUDE-OFFICE
/plugin install pixel-office@devtint
```

Start a new session and say *"start the office"*. In the Claude desktop app it opens beside your chat; anywhere
else, open <http://127.0.0.1:7788>. Say *"stop the office"* to close it.

To have it there without asking, tap the Raspberry Pi on the shelf, then OFFICE, and set **With Claude Code**.

<details>
<summary><b>Install with desktop shortcuts instead</b> (a git clone)</summary>

Best if you want to double-click an icon, or change the code.

Paste this into Claude Code (the terminal, the desktop app or an IDE) and it does the install for you:

```text
Please install Claude Office for me from https://github.com/devtint/CLAUDE-OFFICE

1. Check that Python 3.8 or newer and git are installed. If one is missing, tell me how to
   install it for my operating system and stop.
2. Clone the repository into my Claude Code skills folder:
   ~/.claude/skills/claude-office (on Windows: %USERPROFILE%\.claude\skills\claude-office).
   If that folder already exists, run "git pull" in it instead.
3. Read README.md and install.py before running anything, and tell me in one or two lines
   what they do.
4. Run install.py with Python from that folder to make the "Claude Office" and
   "Claude Office Off" desktop shortcuts.
5. Start the office with "open-office.pyw --server" and check that
   http://127.0.0.1:7788/state answers. If you are in the Claude desktop app, open
   http://127.0.0.1:7788 in the built-in browser panel.
6. Tell me how to open and stop it, and that from now on I can just say "start the office"
   or "stop the office".
```

Claude may ask for your OK before running commands. The office only reads your local session
files and never sends them anywhere.

Or do it yourself. Clone it into your Claude Code skills folder, so Claude can open it for you too:

```bash
git clone https://github.com/devtint/CLAUDE-OFFICE ~/.claude/skills/claude-office
```

On Windows (PowerShell):

```powershell
git clone https://github.com/devtint/CLAUDE-OFFICE "$env:USERPROFILE\.claude\skills\claude-office"
```

Then make the two desktop shortcuts, and if you like, add the office hooks:

```bash
cd ~/.claude/skills/claude-office
python3 install.py           # on Windows: python install.py
python3 install.py --hooks   # optional: exact arrivals, "needs you", "done" and API errors
```

</details>

## The journal

<img src="docs/journal.png" width="560" alt="The journal of one week: time, turns, commits and tests against the week before, each day as a bar, projects, models and commits, and twelve weeks at a glance">

Kept on your computer only. Press `P` for a postcard: a picture of your room with the day's numbers and no names,
to share.

## Good to know

| | |
|---|---|
| **Try it without sessions** | [The demo](https://devtint.github.io/CLAUDE-OFFICE/), or <http://127.0.0.1:7788/?demo> in your own office |
| **Keys** | `J` journal, `S` settings, `F` full screen, `T` music, `M` sound, `P` postcard |
| **On a stream or a shared screen** | Settings, OFFICE, **Hide project names, files and steps** |
| **What goes over the internet** | The weather for your city, a daily check for a new version, and YouTube only while the wall screen plays. The first two can be turned off |
| **Everything else** | [The guide](docs/GUIDE.md): every setting, the hooks, seasons and holidays, how it works |

## Update

The Raspberry Pi blinks **NEW** when there is a newer version. Tap it to copy the prompt that updates your
office. What changed is in the [changelog](CHANGELOG.md).

For the plugin, that is:

```bash
claude plugin marketplace update devtint
claude plugin update pixel-office@devtint
```

Then stop the office, and start it again in a new session.

<details>
<summary><b>From a git clone to the plugin</b></summary>

In the old folder run `install.py --uninstall-hooks` and `install.py --uninstall`, then delete the folder and
install the plugin. Your settings, plant and journal stay: they are kept in `~/.claude`. If old hooks are left
behind, the Raspberry Pi blinks **FIX**.

</details>

## Update from an older version

Already using Claude Office? Paste this into Claude Code to update it:

```text
Please update my Claude Office skill to the newest version from
https://github.com/devtint/CLAUDE-OFFICE

1. Find where I installed it. It is usually ~/.claude/skills/claude-office
   (on Windows: %USERPROFILE%\.claude\skills\claude-office). If it is not there, look for a
   folder containing claude-office.py and ask me if you are not sure it is the right one.
2. In that folder run "git status". If there are local changes, show them to me and ask before
   doing anything that would discard them. Otherwise run "git pull".
   If the folder is not a git clone, tell me and offer to replace it with a fresh clone.
3. Tell me in a few lines what changed, from "git log --oneline -5" and CHANGELOG.md.
4. Read install.py and office-hook.py, then ask me whether to add the optional office hooks.
   They make the office show permission prompts and finished turns immediately, run only on
   those events and cost no tokens. If I say yes, run install.py with --hooks using Python
   (python3 on macOS and Linux, python on Windows). Tell me "install.py --uninstall-hooks"
   removes them.
5. If I use the desktop shortcuts, run install.py again (without --hooks) to refresh them.
6. Restart the office: run open-office.pyw with --stop, wait a moment, then run it again
   with --server.
7. Check that http://127.0.0.1:7788/state answers with JSON. If you are in the Claude desktop
   app, open http://127.0.0.1:7788 in the built-in browser panel.
8. Tell me it is updated, that "start the office" and "stop the office" work as before, that
   http://127.0.0.1:7788/?demo shows made-up sessions to try it, and that tapping the Raspberry Pi
   on the shelf opens the settings (time zone, weather city, units, the window view, the cat,
   what to show in the room, sound, alerts and more).
```

## Remove

Say *"stop the office"*, then `/plugin uninstall pixel-office@devtint`. With a git clone, run
`install.py --uninstall-hooks` and `install.py --uninstall`, and delete the folder. What the office remembers is in
the `office-` files in `~/.claude`.

## Help out

Ideas and bug reports are welcome in the [issues](https://github.com/devtint/CLAUDE-OFFICE/issues). If something
broke, add what is in `office-error.log` next to the scripts. There is nothing to build: change a file, restart the
office, and run `python3 -m unittest discover tests`.

See also [Claude Pet](https://github.com/devtint/claude-pet), an always-on-top box with a pixel Claude for each session.

MIT license. A fan project, not made by Anthropic.
