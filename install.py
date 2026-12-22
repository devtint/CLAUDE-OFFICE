# Makes the two desktop shortcuts for the Claude office: "Claude Office" (start and open) and
# "Claude Office Off" (stop). Works out every path when it runs, so it suits any computer.
#   python install.py               make the shortcuts (Windows .lnk, macOS .app, Linux .desktop)
#   python install.py --uninstall   remove them (and the full screen window's browser profile)
#   python install.py --hooks       add the office hooks to Claude Code (exact "needs you" and "done")
#   python install.py --uninstall-hooks   remove the hooks again
# Run it again after moving this folder.
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LAUNCHER = os.path.join(HERE, 'open-office.pyw')
SHORTCUTS = [  # name, launcher argument, icon
    ('Claude Office', '', 'office'),
    ('Claude Office Off', '--stop', 'office-off'),
]


def desktop():
    """The desktop folder, including one moved by OneDrive on Windows or by XDG on Linux."""
    if os.name == 'nt':
        try:
            out = subprocess.run(['powershell', '-NoProfile', '-Command',
                                  '[Environment]::GetFolderPath("Desktop")'],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            if out and os.path.isdir(out):
                return out
        except OSError:
            pass
    elif sys.platform != 'darwin':
        try:
            out = subprocess.run(['xdg-user-dir', 'DESKTOP'], capture_output=True, text=True).stdout.strip()
            if out and os.path.isdir(out):
                return out
        except OSError:
            pass
    return os.path.join(os.path.expanduser('~'), 'Desktop')


def ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


def windows(folder, remove):
    py = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    py = py if os.path.exists(py) else sys.executable
    for name, arg, icon in SHORTCUTS:
        path = os.path.join(folder, name + '.lnk')
        if remove:
            if os.path.exists(path):
                os.remove(path)
            continue
        args = f'"{LAUNCHER}"' + (f' {arg}' if arg else '')
        script = (f'$s=(New-Object -ComObject WScript.Shell).CreateShortcut({ps_quote(path)});'
                  f'$s.TargetPath={ps_quote(py)};$s.Arguments={ps_quote(args)};'
                  f'$s.WorkingDirectory={ps_quote(HERE)};'
                  f'$s.IconLocation={ps_quote(os.path.join(HERE, "icons", icon + ".ico") + ",0")};$s.Save()')
        subprocess.run(['powershell', '-NoProfile', '-Command', script], check=True)
        print('made', path)


def mac(folder, remove):
    for name, arg, icon in SHORTCUTS:
        app = os.path.join(folder, name + '.app')
        if os.path.exists(app):
            shutil.rmtree(app)
        if remove:
            continue
        macos = os.path.join(app, 'Contents', 'MacOS')
        res = os.path.join(app, 'Contents', 'Resources')
        os.makedirs(macos)
        os.makedirs(res)
        run = os.path.join(macos, 'run')
        with open(run, 'w', encoding='utf-8') as fh:
            fh.write('#!/bin/sh\n')
            fh.write(f'exec "{sys.executable}" "{LAUNCHER}"{" " + arg if arg else ""}\n')
        os.chmod(run, os.stat(run).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        info = {
            'CFBundleName': name, 'CFBundleDisplayName': name, 'CFBundleExecutable': 'run',
            'CFBundleIdentifier': 'local.claude-office.' + icon, 'CFBundlePackageType': 'APPL',
            'CFBundleVersion': '1.0', 'LSUIElement': True,  # no Dock icon for the launcher itself
        }
        png = os.path.join(HERE, 'icons', icon + '.png')
        icns = os.path.join(res, 'icon.icns')
        try:  # sips ships with macOS and turns the PNG into an app icon
            subprocess.run(['sips', '-s', 'format', 'icns', png, '--out', icns],
                           check=True, capture_output=True)
            info['CFBundleIconFile'] = 'icon'
        except (OSError, subprocess.CalledProcessError):
            pass
        with open(os.path.join(app, 'Contents', 'Info.plist'), 'wb') as fh:
            plistlib.dump(info, fh)
        print('made', app)


def linux(folder, remove):
    for name, arg, icon in SHORTCUTS:
        path = os.path.join(folder, name.replace(' ', '-').lower() + '.desktop')
        if remove:
            if os.path.exists(path):
                os.remove(path)
            continue
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('[Desktop Entry]\nType=Application\n'
                     f'Name={name}\n'
                     f'Exec="{sys.executable}" "{LAUNCHER}"{" " + arg if arg else ""}\n'
                     f'Icon={os.path.join(HERE, "icons", icon + ".png")}\nTerminal=false\n')
        os.chmod(path, 0o755)
        print('made', path)


# ---------- Claude Code hooks ----------
# The hook runs only when a session starts or ends, on permission prompts and notifications, when a turn
# finishes, is interrupted or stops on an API error, around compacting, on a model switch, and when a
# helper starts or stops. It never runs on every tool call. It writes a tiny file the tracker reads; it
# never calls Claude, so it costs no tokens. Versions of Claude Code without an event just skip it.

SETTINGS = os.path.join(os.path.expanduser('~'), '.claude', 'settings.json')
HOOK_SCRIPT = os.path.join(HERE, 'office-hook.py')
HOOK_EVENTS = ('SessionStart', 'SessionEnd', 'Notification', 'PermissionRequest', 'Stop', 'StopFailure', 'Interrupt',
               'PreCompact', 'PostCompact', 'PostModelSwitch', 'SubagentStart', 'SubagentStop')
# These run in the background, so Claude never waits for the office. The session's last moment cannot:
# Claude Code may be gone before a background hook finishes (and it ignores "async" on Interrupt).
IN_ORDER = ('SessionEnd', 'Interrupt')
MARKER = os.path.join(os.path.expanduser('~'), '.claude', 'office-hooks', '.installed')


def hook_entry(event):
    py = sys.executable
    if os.name == 'nt':  # pythonw: no console window flashing up
        w = os.path.join(os.path.dirname(py), 'pythonw.exe')
        py = w if os.path.exists(w) else py
        # started directly, without a shell: PowerShell (used when Git Bash is missing) prints a command
        # made of quoted paths instead of running it. Needs Claude Code 2.1.139 or newer.
        hook = {'type': 'command', 'command': py, 'args': [HOOK_SCRIPT]}
    else:
        hook = {'type': 'command', 'command': f'"{py}" "{HOOK_SCRIPT}"'}
    if event not in IN_ORDER:
        hook['async'] = True
    return hook


def is_ours(entry):
    return any('office-hook.py' in f"{h.get('command', '')} {h.get('args', '')}" for h in entry.get('hooks', []))


def hooks_state():
    """'off' without the office hooks, 'ok', or 'old': some are missing, they are written the old way,
    or they point at an office folder that is gone. Running --hooks again fixes 'old'. A plugin brings its
    own hooks, so any in the settings are left over from an earlier install, and 'old' too."""
    try:
        with open(SETTINGS, encoding='utf-8') as fh:
            hooks = json.load(fh).get('hooks') or {}
        ours = {event: [h for e in entries if is_ours(e) for h in e['hooks']] for event, entries in hooks.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return 'off'
    if not any(ours.values()):
        return 'off'
    if is_plugin():
        return 'old'
    for event in HOOK_EVENTS:
        want = hook_entry(event)
        for h in ours.get(event) or [{}]:
            # compared by shape, not by path: another Python or another copy of the office is fine
            if h.keys() != want.keys() or h.get('async') != want.get('async'):
                return 'old'
            script = h['args'][0] if h.get('args') else (re.findall(r'"([^"]*office-hook\.py)"', h['command']) or [''])[0]
            if not os.path.exists(script):
                return 'old'
    return 'ok'


def is_plugin():
    """This copy was installed by Claude Code as a plugin: it lives in Claude Code's plugin folder."""
    return '/plugins/cache/' in HERE.replace('\\', '/')


def set_hooks(add):
    """Adds or removes the office hooks in ~/.claude/settings.json, keeping everything else as it is."""
    if add and is_plugin():
        print('the plugin already brings the hooks, so only the ones from an earlier install are taken out')
        if hooks_state() == 'off':
            return
        add = False
    settings = {}
    if os.path.exists(SETTINGS):
        try:
            with open(SETTINGS, encoding='utf-8') as fh:
                settings = json.load(fh)
        except ValueError:
            print('could not read', SETTINGS, '(it is not valid JSON), so it was left unchanged')
            return
        backup = SETTINGS + '.office-backup'
        if add and not os.path.exists(backup):
            shutil.copy2(SETTINGS, backup)
    hooks = settings.setdefault('hooks', {})
    for event in HOOK_EVENTS:
        kept = [e for e in hooks.get(event, []) if not is_ours(e)]
        if add:
            kept.append({'hooks': [hook_entry(event)]})
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event, None)
    if not hooks:
        settings.pop('hooks', None)
    target = os.path.realpath(SETTINGS)  # a link into a dotfiles folder stays a link
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(settings, fh, indent=2)
    os.replace(target + '.tmp', target)
    if add:
        os.makedirs(os.path.dirname(MARKER), exist_ok=True)
        open(MARKER, 'w').close()
        print('added the office hooks to', SETTINGS)
    else:
        if os.path.exists(MARKER):
            os.remove(MARKER)
        print('removed the office hooks from', SETTINGS)


def main():
    if '--hooks' in sys.argv or '--uninstall-hooks' in sys.argv:
        set_hooks('--hooks' in sys.argv)
        return
    remove = '--uninstall' in sys.argv
    folder = desktop()
    os.makedirs(folder, exist_ok=True)
    if os.name == 'nt':
        windows(folder, remove)
    elif sys.platform == 'darwin':
        mac(folder, remove)
    else:
        linux(folder, remove)
    if remove:  # the small browser profile the full screen shortcut uses, if it was ever made
        shutil.rmtree(os.path.join(os.path.expanduser('~'), '.claude', 'office-browser'), ignore_errors=True)
    if is_plugin() and not remove:
        print('note: a plugin update moves the office to a new folder, so make the shortcuts again after one')
    print('removed the shortcuts' if remove else 'done: double-click "Claude Office" on the desktop')


if __name__ == '__main__':
    main()
