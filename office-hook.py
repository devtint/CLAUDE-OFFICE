# Claude Code hook for the Claude office. Claude Code runs it when a session starts or ends, asks for
# permission, shows a notification, finishes a turn, is interrupted or stops on an API error, compacts
# the conversation or changes model, and when a helper (subagent) starts or stops, so the office knows
# at once instead of guessing. It writes one small file per session (one more for a model switch, and
# one per helper) and prints nothing: what a hook prints can steer Claude Code, and this one only watches.
# Added to ~/.claude/settings.json by "install.py --hooks"; "install.py --uninstall-hooks" removes it.
import json
import os
import sys
import time

# notifications that say what the session is doing; the others (signed in, a plugin's message, another
# session finished) must not replace a note that does
NOTICES = ('', 'permission_prompt', 'idle_prompt', 'elicitation_dialog', 'elicitation_url_dialog',
           'elicitation_complete', 'elicitation_response', 'quota_auto_resume_fired',
           'quota_auto_resume_stale', 'quota_auto_resume_disabled')
FOLDER = os.path.join(os.path.expanduser('~'), '.claude', 'office-hooks')


def last_event(name):
    try:
        with open(os.path.join(FOLDER, name + '.json'), encoding='utf-8') as fh:
            return json.load(fh).get('event')
    except (OSError, ValueError):
        return ''


def autostart():
    """Starts the office with Claude Code, if the settings ask for it. The launcher does nothing when it runs."""
    try:
        with open(os.path.join(os.path.expanduser('~'), '.claude', 'office-settings.json'), encoding='utf-8') as fh:
            how = json.load(fh).get('autostart')
    except (OSError, ValueError, AttributeError):
        return
    if how not in ('server', 'window'):
        return
    import socket
    import subprocess
    with socket.socket() as s:
        s.settimeout(0.3)
        if s.connect_ex(('127.0.0.1', 7788)) == 0:
            return  # running already, so its window (if any) is left as it is
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'open-office.pyw')]
    if how == 'server':
        cmd.append('--server')
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == 'nt':  # no console window, and not ended together with the hook
        subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP, **quiet)
    else:
        subprocess.Popen(cmd, start_new_session=True, **quiet)


def main():
    try:
        d = json.load(sys.stdin)
    except ValueError:
        return

    def clean(v):
        return ''.join(c for c in str(v or '') if c.isalnum() or c in '-_')[:80]

    sid = clean(d.get('session_id'))
    if not sid:
        return
    event = d.get('hook_event_name') or ''
    if event == 'Notification' and (d.get('notification_type') or '') not in NOTICES:
        return
    if event == 'SessionStart' and d.get('source') == 'compact':
        return  # the same session goes on after compacting; PostCompact says how it went
    os.makedirs(FOLDER, exist_ok=True)
    window = d.get('context_window')
    note = {
        'event': event,
        'type': d.get('notification_type') or d.get('error') or d.get('reason') or d.get('source')
        or d.get('trigger') or '',
        'message': str(d.get('message') or d.get('error_details') or '')[:200],
        'transcript': d.get('transcript_path') or '',
        'model': d.get('to_model') or d.get('model') or '',
        'tool': str(d.get('tool_name') or '')[:80],
        'agent': clean(d.get('agent_id')),  # set when it happened inside a helper
        'window': window.get('context_window_size') if isinstance(window, dict) else None,
        'time': time.time(),
    }
    name = sid
    if event in ('SubagentStart', 'SubagentStop'):
        aid = clean(d.get('agent_id'))
        aid = aid[len('agent-'):] if aid.startswith('agent-') else aid  # sent both ways
        if not aid:
            return
        name = sid + '.agent-' + aid  # a helper's note never replaces its session's
        note.update(agent_id=aid, agent_type=str(d.get('agent_type') or '')[:80],
                    agent_transcript=d.get('agent_transcript_path') or '')
    elif event == 'PostModelSwitch':
        name = sid + '.model'  # it can come together with SessionStart, so it never replaces that note
    elif event == 'Stop':  # what still runs and will wake the session up again
        jobs, crons = d.get('background_tasks'), d.get('session_crons')
        note['jobs'] = [str(j.get('description') or j.get('command') or j.get('name') or j.get('tool')
                            or j.get('agent_type') or j.get('type') or '')[:80]
                        for j in (jobs if isinstance(jobs, list) else []) if isinstance(j, dict)][:20]
        # a repeating schedule can be days away, so only a one-time wake-up counts as waiting
        note['wakeups'] = sum(1 for c in (crons if isinstance(crons, list) else [])
                              if isinstance(c, dict) and c.get('recurring') is False)
    elif event == 'Notification' and note['type'] == 'idle_prompt' and last_event(name) == 'Stop':
        return  # it only repeats that the turn is over, and the Stop note says more
    path = os.path.join(FOLDER, name + '.json')
    tmp = f'{path}.{os.getpid()}.tmp'  # hooks can run side by side, so each writes its own
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(note, fh)
    for wait in (0.02, 0.05, 0.1, 0.2, None):
        try:
            os.replace(tmp, path)
            break
        except OSError:  # Windows refuses while the office reads the old note
            if wait is None:
                os.remove(tmp)
                raise
            time.sleep(wait)
    if event == 'SessionStart':
        autostart()


if __name__ == '__main__':
    try:
        main()
    except Exception:  # a hook must never get in Claude Code's way
        pass
