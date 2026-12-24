# What changed

Newest first. To update, see "Update from an older version" in the [README](README.md).

## December 2026

- **A Claude that needs you always gets a place in the room**, and one alert. With many helpers at work it could be
  left out, without a sound.
- **"Needs you", "Hit the rate limit" and "Waiting for background work" stay** until something really happens. A line
  Claude Code writes for itself, or a slow hook of your own, could end them early.
- **Two open windows no longer undo each other's settings.** A change in one shows in the other within seconds. This
  also matters for hiding the project names.
- Projects are named after their real folder: `my-app` is "My App", without the folders above it, and names in other
  scripts (ရုံး, ร้านค้า) show in the list and on the cards. A worktree counts as its project.
- A pinned card follows its Claude, and closes when it leaves.
- When the office stops, the page says so instead of looking live.
- The session list keeps its height while the wall screen plays in a narrow panel, the plant's card stays while the
  mouse moves, the Raspberry Pi is easier to tap, and a double-click on the cat, the tank and other things you can tap
  no longer turns on full screen.
- The session list and the settings work with the Tab key.
- **Cards and the session list show what each session is called:** the name you gave it with `/rename`, or the title
  Claude Code made up. Two sessions in one project are easy to tell apart now.
- **Hide project names, files and steps** works from the first moment. The names could show for a second or two
  each time the page was opened.
- A test, commit or push that runs in the background counts when it finishes, not when it starts, so a failing
  test is no longer shown as passed.
- Small fixes: helpers of older Claude Code versions show up on every system, a helper that works again stays until
  it is done, and two hooks at the same moment no longer lose a note.
- Removed the hourglass above a Claude that waits for background work: it looked like a usage limit. Its card
  still says what it waits for.
- **Removed the journal** and its weekly summary. It rewrote its whole file while you worked, up to every 20
  seconds, and that is not something a small window should do to your disk. The next start also deletes the file
  it left, `~/.claude/office-journal.json`.
- **A line in a transcript that looks different no longer freezes the room.** It is skipped, and the other
  sessions go on.
- The office starts at once on a Mac, where it could take half a minute.
- Turns on the Today board are no longer counted twice when a reply has more than one part.
- `install.py --hooks` keeps `settings.json` a link when it is one, and two offices can no longer start together.
- An error that keeps coming back is written to `office-error.log` once, not every second.
- **Tap a Claude** to pin its card, with its last steps and the command that resumes the session.
- **Start with Claude Code:** a setting that starts the office, or opens its window, when a session starts.
- **Postcards:** `P` saves a picture of the room with the day's numbers, without any names.
- **Hide project names, files and steps**, for a stream or a shared screen.
- A welcome on the first visit asks for your city. The browser tab counts the Claudes that need you.
- The settings are in four tabs, and the README is short: the details are in [the guide](docs/GUIDE.md).
- A command that commits and pushes counts as both, and a helper's reply no longer counts as a finished turn.
- The page works as a demo by itself, without the server.
- Every change is tested on Windows, macOS and Linux, and in a browser.
- The office can be installed as a Claude Code plugin, with its hooks included. A git clone in the skills
  folder keeps working as before.
- A Claude whose turn is over but who still has background work stands under the Raspberry Pi, and its
  card says what it is waiting for. The Pi's lights count the work that really runs.
  Needs the hooks; if you have them already, there is nothing to install again.
- Removed `?canvas=gpu` and `?everyframe`, which were only there to compare drawing speeds.
- The office only answers this computer's own address, and only its own stop command can stop it, so a
  website open in your browser cannot read it or shut it down.
- Task counts on the cards are right for long lists and after deleting tasks.
- The Raspberry Pi blinks FIX when your office hooks are out of date; tap it for the prompt that updates them.
- An office screen on the wall that plays Claude FM or your own YouTube link. It loads nothing until you tap it.
  The books on the shelf made way for it.
- More exact hooks (run `install.py --hooks` again to get them): permission prompts show at once instead
  of after about 6 seconds, forms from MCP servers count as "needs you", and interrupts, compacting and
  model switches show as they happen. The hooks run in the background, so Claude does not wait for them,
  and they now work on Windows without Git Bash.
- With the hooks and Claude Code 2.1.345 or newer, cards show how full the context is (50k of 1M tokens, 5%).

## Since the open-plan office

- It is now one room. The old `/rooms` and `/simple` pages are gone.
- The clock, sky and weather follow Bangkok by default; tap the Raspberry Pi on the shelf to pick
  another time zone and city. The page asks Open-Meteo for that city's weather every 10 minutes and
  sends nothing about you or your sessions; it can be turned off in the settings or with `?noweather`.
- Alert sounds moved from the intercom to the settings.
- The portal now opens only when needed, and the cat opens it. The whiteboard is gone.
- A plant by the window grows with your work, the cat plays with the Claudes, and there is optional
  ambient sound in the settings.
- New in the settings: the cat's coat (orange tabby, tuxedo or calico), seven views out of the
  window (city, mountain, ice mountain, shores, village, desert, forest, or a random one each day),
  each with its own wall and matching touches in the room, and a switch for each optional thing in
  the room (plant, tea cup, fish tank, cat, clock, calendar, Today board, mailbox, rug, decorations,
  moth).
- The Raspberry Pi blinks NEW when a newer version is on GitHub; tap it to copy the update prompt.
- Calm mode turns on by itself when your computer is set to reduce motion.
- A DISPLAY section in the settings: brightness, pixel shift against OLED burn-in, keep the screen
  awake, and full screen (also on `F`, a double-click, and optionally the desktop shortcut). Keys
  `S`, `M`, `[` and `]` open the settings, switch the sound and change the brightness.
- The room draws about three times faster in every view, pixel for pixel the same: still things (the
  wall, the scenery out of the window, the rug and the touches in the room) are drawn once and reused.
  The server checks old transcripts every 10 seconds instead of every second. The server also forgets sessions older than a day and a half, so it stays small.
- Fixes from testing on Windows: saving only some settings keeps the rest, Claudes come out of the
  portal one at a time so their names do not pile up, the calendar follows `?date=`, the tab icon
  loads, and rain and lines take a third of the fills they did.
- The room is drawn on the processor instead of the graphics card, which measured lower in total on
  Windows (about 37% of one core instead of 43% with five busy Claudes, half the graphics load).
- At 10, 15 and 20 fps the page sleeps between frames instead of waking on every screen refresh
  (resting: 20 wake-ups a second instead of 60). `install.py --uninstall` also removes the full
  screen window's browser profile.
- Seasons and holidays: Halloween, Christmas, New Year and Valentine's Day decorations, and petals
  or leaves outside the window in spring and autumn.
- The wall can be picked separately from the view, and the ambient sound has a volume.
- The room rests at 10 fps while no Claude is working, and is back at full speed the moment one is.
- A frame rate setting, 30 fps by default, so the room uses less CPU, also on high refresh monitors.
- Cards show the context tokens used (without the hooks there is no percentage, since transcripts do not record the window size).
- After adding the hooks, restart Claude Code (or start a new session) so it picks them up.
