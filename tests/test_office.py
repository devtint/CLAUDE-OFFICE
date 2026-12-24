# Tests for the tracker, the hooks and the server. Run them from the main folder with:
#   python3 -m unittest discover tests
# They use a made-up home folder, so your own ~/.claude is never read or changed.
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix='office-test-')
os.environ['HOME'] = os.environ['USERPROFILE'] = HOME  # before the imports: they work out their paths then
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
import install  # noqa: E402
import tracker  # noqa: E402

spec = importlib.util.spec_from_file_location('claude_office', os.path.join(ROOT, 'claude-office.py'))
office = importlib.util.module_from_spec(spec)
spec.loader.exec_module(office)


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


def quietly(f, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return f(*args)


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(tracker.PROJECTS.startswith(HOME) and install.SETTINGS.startswith(HOME))
        shutil.rmtree(os.path.join(HOME, '.claude'), ignore_errors=True)
        folder = os.path.join(tracker.PROJECTS, '-code-app')
        os.makedirs(folder)
        self.path = os.path.join(folder, 's1.jsonl')
        self.tracker = tracker.Tracker()

    def line(self, kind, content, age=0, **message):
        """Adds a line to the transcript, as if it was written age seconds ago."""
        at = time.time() - age
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'type': kind, 'message': dict(message, content=content),
                                 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(at))}) + '\n')
        os.utime(self.path, (at, at))

    def tool(self, name, inp=None, tid='t', age=0):
        self.line('assistant', [{'type': 'tool_use', 'id': tid, 'name': name, 'input': inp or {}}], age,
                  model='claude-opus-5-5', usage={'input_tokens': 50000})

    def result(self, text, tid='t', error=False):
        self.line('user', [{'type': 'tool_result', 'tool_use_id': tid, 'content': text, 'is_error': error}])

    def hook(self, event, **fields):
        """Runs the real hook script the way Claude Code does. It must never print or fail."""
        data = dict(session_id='s1', transcript_path=self.path, hook_event_name=event, **fields)
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'office-hook.py')], input=json.dumps(data),
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', ''))

    def age_note(self, secs):
        path = os.path.join(tracker.HOOKS_DIR, 's1.json')
        with open(path, encoding='utf-8') as fh:
            note = json.load(fh)
        note['time'] = time.time() - secs
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(note, fh)

    @property
    def session(self):
        self.tracker.scan()
        return self.tracker.sessions[self.path]

    def state(self):
        return self.session.status()[0]


class HookNotes(Base):
    def setUp(self):
        super().setUp()
        self.tool('Bash', {'command': 'npm test'}, age=20)

    def test_permission_shows_at_once(self):
        self.assertEqual(self.state(), 'working')
        self.hook('PermissionRequest', tool_name='Bash')
        self.assertEqual(self.session.status(), ('waiting', 'Bash'))

    def test_answered_permission_is_work_again(self):
        self.hook('PermissionRequest', tool_name='Bash')
        self.age_note(tracker.ANSWER_SECS + 1)
        self.assertEqual(self.state(), 'working')

    def test_unanswered_permission_keeps_waiting(self):
        self.hook('Notification', notification_type='permission_prompt', message='x')
        self.age_note(tracker.ANSWER_SECS + 1)
        self.assertEqual(self.state(), 'waiting')

    def test_other_notifications_change_nothing(self):
        self.hook('Notification', notification_type='permission_prompt', message='x')
        self.hook('Notification', notification_type='plugin_notification', message='hello')
        self.assertEqual(self.state(), 'waiting')

    def test_mcp_form(self):
        self.hook('Notification', notification_type='elicitation_dialog', message='x')
        self.assertEqual(self.state(), 'waiting')
        self.hook('Notification', notification_type='elicitation_response', message='x')
        self.assertEqual(self.state(), 'working')

    def test_helper_permission_ends_when_it_goes_on(self):
        self.hook('PermissionRequest', tool_name='Bash', agent_id='h1')
        self.assertEqual(self.state(), 'waiting')
        self.session.helper_mtime = time.time() + 5
        self.assertEqual(self.state(), 'working')

    def test_interrupt_and_stop(self):
        for event in ('Interrupt', 'Stop'):
            self.hook(event)
            self.assertEqual(self.state(), 'done', event)

    def test_api_error(self):
        self.hook('StopFailure', error='rate_limit')
        self.assertEqual((self.state(), self.session.failure()), ('error', 'Hit the rate limit'))

    def test_compacting(self):
        self.hook('PreCompact', trigger='manual')
        self.assertTrue(self.session.compacting())
        self.hook('SessionStart', source='compact')  # must not hide it
        self.assertTrue(self.session.compacting())
        self.hook('PostCompact', trigger='manual')
        self.assertFalse(self.session.compacting())
        self.assertEqual(self.state(), 'done')

    def test_model_switch_and_window(self):
        self.hook('Stop', context_window={'context_window_size': 1000000})
        self.assertEqual(self.session.context_text(), '50k of 1M tokens (5%)')
        self.hook('PostModelSwitch', from_model='claude-opus-5-5', to_model='claude-sonnet-5-6')
        self.assertEqual((self.session.name(), self.session.context_text()), ('Sonnet 5.6', '50k tokens'))

    def shown(self):
        self.tracker.scan()
        c = office.state(self.tracker)['claudes'][0]
        return c['state'], c['step'], c['background']

    def test_background_work(self):
        build = {'id': '1', 'type': 'shell', 'status': 'running', 'description': 'Build the app', 'command': 'make'}
        self.hook('Stop', background_tasks=[build, dict(build, id='2')], session_crons=[])
        self.assertEqual(self.shown(), ('background', 'Waiting for: Build the app and 1 more', 2))
        self.hook('Notification', notification_type='idle_prompt', message='Claude is waiting for your input')
        self.assertEqual(self.state(), 'background')  # a minute later it is still waiting
        self.tool('Read', {'file_path': 'a.py'}, age=-5)  # woken up: the next turn
        self.assertEqual(self.state(), 'working')

    def test_no_background_work(self):
        self.hook('Stop', background_tasks=[], session_crons=[])
        self.assertEqual(self.state(), 'done')
        self.hook('Stop')  # Claude Code from before it listed the background work
        self.assertEqual(self.state(), 'done')

    def test_wakeups(self):
        cron = {'id': '1', 'schedule': '0 9 * * 1-5', 'recurring': True, 'prompt': 'x'}
        self.hook('Stop', background_tasks=[], session_crons=[cron])
        self.assertEqual(self.state(), 'done')
        self.hook('Stop', background_tasks=[], session_crons=[dict(cron, recurring=False)])
        self.assertEqual(self.shown()[:2], ('background', 'Waiting for: a scheduled wake-up'))

    def test_idle_notice_alone(self):
        self.hook('Notification', notification_type='idle_prompt', message='Claude is waiting for your input')
        self.assertEqual(self.state(), 'done')

    def test_background_commands_without_a_note(self):
        self.tool('Bash', {'command': 'make', 'run_in_background': True}, 'b1')
        self.assertEqual(self.session.jobs(), 1)
        self.line('user', '<task-notification><tool-use-id>b1</tool-use-id><status>completed</status></task-notification>')
        self.assertEqual(self.session.jobs(), 0)

    def test_session_start_and_end(self):
        self.hook('SessionEnd', reason='other')
        self.assertTrue(self.session.gone())
        self.hook('SessionStart', source='resume')
        self.assertFalse(self.session.gone())


class Housekeeping(Base):
    """Claude Code also writes lines when nothing happens. They must not make a hook note look old."""

    def later(self, *lines):
        """The note is 60 seconds old, the message before it older, and these lines come now."""
        self.age_note(60)
        with open(self.path, 'a', encoding='utf-8') as fh:
            for d in lines:
                fh.write(json.dumps(d) + '\n')

    def test_notes_stay(self):
        own = [{'type': t} for t in tracker.OWN_LINES] + [{'type': 'system', 'subtype': 'stop_hook_summary'}]
        for event, fields, state in (
                ('Stop', {'background_tasks': [{'description': 'npm test'}]}, 'background'),
                ('StopFailure', {'error': 'rate_limit'}, 'error'),
                ('Notification', {'notification_type': 'permission_prompt'}, 'waiting')):
            self.setUp()
            self.tool('Bash', {'command': 'npm test'}, age=70)
            self.hook(event, **fields)
            self.later(*own)
            self.assertEqual(self.state(), state)  # the note, then the lines, read by an office that just started
            self.later(*own)
            self.assertEqual(self.state(), state)  # and by one that was running
            self.tool('Read')
            self.assertEqual(self.state(), 'working')

    def test_other_lines_still_count(self):
        for line in ({'type': 'something-new'}, {'type': 'call-started'}):
            self.setUp()
            self.tool('Bash', {'command': 'npm test'}, age=70)
            self.hook('Notification', notification_type='permission_prompt')
            self.later(line)
            self.assertEqual(self.state(), 'working')

    def test_an_ended_session_stays_away(self):
        self.tool('Bash', age=70)
        self.hook('SessionEnd', reason='other')
        self.later({'type': 'last-prompt'}, {'type': 'cost-state'})
        self.assertTrue(self.session.gone())


class Background(Base):
    """A test, commit or push in the background counts when it reports back, not when it starts."""

    def report(self, status, tid='t'):
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'type': 'queue-operation', 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                 'content': f'<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>{tid}</tool-use-id>\n'
                                            f'<status>{status}</status>\n</task-notification>'}) + '\n')

    def kinds(self):
        return [k for _, k in self.session.events]

    def test_background_test(self):
        for status, kinds in (('completed', ['pass']), ('failed', ['fail']), ('killed', [])):
            self.setUp()
            self.tool('Bash', {'command': 'npm test', 'run_in_background': True})
            self.result('Command running in background with ID: b1')
            self.assertEqual((self.kinds(), self.session.jobs()), ([], 1))
            self.report(status)
            self.report(status)  # it can be written twice
            self.assertEqual((self.kinds(), self.session.jobs()), (kinds, 0))

    def test_moved_to_the_background(self):
        self.tool('Bash', {'command': 'git push'})
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'type': 'user', 'toolUseResult': {'backgroundTaskId': 'b1'}, 'message': {'content': [
                {'type': 'tool_result', 'tool_use_id': 't', 'content': 'moved'}]}}) + '\n')
        self.assertEqual(self.kinds(), [])
        self.report('completed')
        self.assertEqual(self.kinds(), ['push'])

    def test_could_not_start(self):
        self.tool('Bash', {'command': 'npm test', 'run_in_background': True})
        self.result('no such shell', error=True)
        self.assertEqual(self.kinds(), ['fail'])


class Titles(Base):
    def title(self, **line):
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(line) + '\n')
        return self.session.title()

    def test_titles(self):
        self.tool('Read')
        self.assertEqual(self.session.title(), '')
        self.assertEqual(self.title(type='ai-title', aiTitle='Fix the\nlogin page'), 'Fix the login page')
        self.assertEqual(self.title(type='custom-title', customTitle='login'), 'login')
        self.assertEqual(self.title(type='ai-title', aiTitle='Something else'), 'login')
        for odd in (5, None, ['x']):
            self.assertEqual(self.title(type='custom-title', customTitle=odd), 'login')
        self.assertEqual(office.state(self.tracker)['claudes'][0]['title'], 'login')


class Helpers(Base):
    def test_loose_helpers_in_any_order(self):
        """Older versions keep them beside the sessions, and a folder can be listed in any order."""
        self.tool('Agent', {'description': 'x'})
        session = self.path
        self.path = os.path.join(os.path.dirname(session), 'agent-9.jsonl')
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps({'type': 'user', 'sessionId': 's1', 'message': {'content': 'go'}}) + '\n')
        scandir = os.scandir
        for reverse in (False, True):
            t = tracker.Tracker()
            with mock.patch.object(tracker.os, 'scandir', lambda p: sorted(scandir(p), key=lambda f: f.name, reverse=reverse)):
                t.scan()
            self.assertEqual([s.helper for s in t.snapshot[0]], [False, True])

    def test_rewritten_transcript_keeps_the_shared_set(self):
        self.tool('Agent', {'description': 'x'})
        self.result('done')
        s = self.session
        helper = tracker.Session('agent-1.jsonl', s)
        with open(self.path, 'w', encoding='utf-8'):
            pass
        self.assertEqual(self.session.done_ids, set())
        self.assertIs(helper.done_ids, s.done_ids)


class Tasks(Base):
    def create(self, n):
        self.tool('TaskCreate', {'subject': f'task {n}'}, f'c{n}')
        self.result(f'Task #{n} created successfully: task {n}', f'c{n}')

    def update(self, n, status):
        self.tool('TaskUpdate', {'taskId': str(n), 'status': status}, f'u{n}')

    def counts(self):
        self.tracker.scan()
        return office.state(self.tracker)['claudes'][0]['tasks']

    def test_long_list(self):
        for n in range(1, 15):
            self.create(n)
        self.update(1, 'completed')
        self.update(14, 'completed')
        self.assertEqual(self.counts(), [2, 14])
        self.assertEqual([t['text'] for t in self.session.todos if t['status'] == 'completed'], ['task 1', 'task 14'])

    def test_deleted_and_failed(self):
        for n in (1, 2, 3):
            self.create(n)
        self.update(1, 'deleted')
        self.update(3, 'completed')
        self.tool('TaskCreate', {'subject': 'no'}, 'bad')
        self.result('Something went wrong', 'bad', error=True)
        self.assertEqual(self.counts(), [1, 2])

    def test_created_together(self):  # parallel calls: both results come after both calls
        self.tool('TaskCreate', {'subject': 'a'}, 'a')
        self.tool('TaskCreate', {'subject': 'b'}, 'b')
        self.result('Task #2 created successfully: b', 'b')
        self.result('Task #1 created successfully: a', 'a')
        self.update(2, 'completed')
        self.assertEqual([t['text'] for t in self.session.todos if t['status'] == 'completed'], ['b'])

    def test_numbering_begins_again(self):
        self.create(1)
        self.create(2)
        self.create(1)
        self.assertEqual(self.counts(), [0, 1])

    def test_todo_write(self):
        self.tool('TodoWrite', {'todos': [{'content': str(i), 'status': 'completed' if i < 5 else 'pending'} for i in range(20)]})
        self.assertEqual(self.counts(), [5, 20])


class Install(Base):
    def read(self):
        with open(install.SETTINGS, encoding='utf-8') as fh:
            return json.load(fh)

    def write(self, data):
        with open(install.SETTINGS, 'w', encoding='utf-8') as fh:
            json.dump(data, fh)

    def test_adds_once_and_removes_only_its_own(self):
        mine = {'model': 'opus', 'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'echo hi'}]}]}}
        self.write(mine)
        quietly(install.set_hooks, True)
        quietly(install.set_hooks, True)
        hooks = self.read()['hooks']
        self.assertEqual({e: len(v) for e, v in hooks.items()}, {e: 2 if e == 'Stop' else 1 for e in install.HOOK_EVENTS})
        quietly(install.set_hooks, False)
        self.assertEqual(self.read(), mine)

    def test_state(self):
        self.assertEqual(install.hooks_state(), 'off')
        self.write({'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'echo hi'}]}]}})
        self.assertEqual(install.hooks_state(), 'off')
        quietly(install.set_hooks, True)
        self.assertEqual(install.hooks_state(), 'ok')

    def test_state_missing_event(self):
        quietly(install.set_hooks, True)
        data = self.read()
        del data['hooks']['PermissionRequest']
        self.write(data)
        self.assertEqual(install.hooks_state(), 'old')

    def test_state_old_style(self):  # as written before the hooks ran in the background
        command = f'"{sys.executable}" "{install.HOOK_SCRIPT}"'
        self.write({'hooks': {e: [{'hooks': [{'type': 'command', 'command': command}]}] for e in install.HOOK_EVENTS}})
        self.assertEqual(install.hooks_state(), 'old')

    def test_state_moved_folder(self):
        with mock.patch.object(install, 'HOOK_SCRIPT', os.path.join(HOME, 'gone', 'office-hook.py')):
            quietly(install.set_hooks, True)
        self.assertEqual(install.hooks_state(), 'old')

    def test_windows_needs_no_shell(self):
        with mock.patch.object(install.os, 'name', 'nt'):
            hook = install.hook_entry('Stop')
            quietly(install.set_hooks, True)
            self.assertEqual(install.hooks_state(), 'ok')
        self.assertEqual(hook['args'], [install.HOOK_SCRIPT])
        self.assertNotIn('"', hook['command'])

    def test_session_end_is_waited_for(self):
        self.assertNotIn('async', install.hook_entry('SessionEnd'))
        self.assertTrue(install.hook_entry('Stop')['async'])


class Plugin(Base):
    def load(self, *path):
        with open(os.path.join(ROOT, *path), encoding='utf-8') as fh:
            return json.load(fh)

    def test_hooks_match_the_installer(self):
        hooks = self.load('hooks', 'hooks.json')['hooks']
        self.assertEqual(set(hooks), set(install.HOOK_EVENTS))
        for event, entries in hooks.items():
            self.assertEqual(entries[0]['hooks'][0].get('async'), install.hook_entry(event).get('async'), event)

    def test_no_manifest(self):
        """A plugin.json would turn the hooks on for everyone with a clone in ~/.claude/skills: Claude Code
        loads such a folder as a plugin by itself. The marketplace entry is the manifest instead."""
        self.assertFalse(os.path.exists(os.path.join(ROOT, '.claude-plugin', 'plugin.json')))
        self.assertEqual(self.load('.claude-plugin', 'marketplace.json')['plugins'][0]['source'], './')

    @unittest.skipIf(os.name == 'nt', 'runs the command in sh')
    def test_command(self):
        """The command works with either Python, both or none, and never prints to stdout or fails."""
        command = self.load('hooks', 'hooks.json')['hooks']['Stop'][0]['hooks'][0]['command']
        command = command.replace('${CLAUDE_PLUGIN_ROOT}', ROOT)
        note = os.path.join(tracker.HOOKS_DIR, 's1.json')
        for names in (['python3'], ['python'], ['python3', 'python'], []):
            bin = tempfile.mkdtemp(dir=HOME)
            for name in names:
                with open(os.path.join(bin, name), 'w', encoding='utf-8') as fh:
                    fh.write(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
                os.chmod(os.path.join(bin, name), 0o755)
            if os.path.exists(note):
                os.remove(note)
            r = subprocess.run(['/bin/sh', '-c', command], env=dict(os.environ, PATH=bin), capture_output=True, text=True,
                               input=json.dumps({'session_id': 's1', 'hook_event_name': 'Stop'}))
            self.assertEqual((r.returncode, r.stdout, os.path.exists(note)), (0, '', bool(names)), names)

    @unittest.skipUnless(os.name == 'nt', 'for the shells of Windows')
    def test_command_on_windows(self):
        """Claude Code uses Git Bash there, or PowerShell without it."""
        command = self.load('hooks', 'hooks.json')['hooks']['Stop'][0]['hooks'][0]['command']
        command = command.replace('${CLAUDE_PLUGIN_ROOT}', ROOT.replace(os.sep, '/'))
        bash = os.path.join(os.environ.get('ProgramFiles', ''), 'Git', 'bin', 'bash.exe')
        for name, shell in (('bash', [bash, '-c']), ('powershell', ['powershell', '-NoProfile', '-Command'])):
            r = subprocess.run(shell + [command], capture_output=True, text=True,
                               input=json.dumps({'session_id': name, 'hook_event_name': 'Stop'}))
            note = os.path.join(tracker.HOOKS_DIR, name + '.json')
            self.assertEqual((r.returncode, os.path.exists(note)), (0, True), name + ': ' + r.stdout + r.stderr)

    def test_plugin_copy(self):
        self.assertFalse(install.is_plugin())
        here = '/home/me/.claude/plugins/cache/devtint/pixel-office/0123456789ab'
        with mock.patch.object(install, 'HERE', here), mock.patch.object(office, 'HERE', here):
            self.assertEqual(office.local_commit(), '0123456789ab')
            quietly(install.set_hooks, True)
        self.assertFalse(os.path.exists(install.SETTINGS))
        quietly(install.set_hooks, True)  # an earlier install in the skills folder
        self.assertEqual(install.hooks_state(), 'ok')
        with mock.patch.object(install, 'HERE', here):
            self.assertEqual(install.hooks_state(), 'old')  # left over: they would run twice
            quietly(install.set_hooks, True)
        self.assertEqual(install.hooks_state(), 'off')
        with mock.patch.object(install, 'HERE', here.replace('/', '\\')):
            self.assertTrue(install.is_plugin())

    def test_long_step_is_not_waiting(self):
        self.tool('Bash', {'command': 'make'}, age=tracker.WAIT_SECS + 60)
        self.assertEqual(self.state(), 'waiting')  # no hooks: a guess
        self.hook('SessionStart', source='startup')  # the plugin's hooks are at work, so it would have said
        self.age_note(tracker.WAIT_SECS + 90)
        self.session.woke = 0
        self.assertEqual(self.state(), 'working')


class Commands(unittest.TestCase):
    def test_kinds(self):
        for cmd, kinds in {
            'git commit -m "x" && git push': ['commit', 'push'],
            'npm test && git commit -am x': ['test', 'commit'],
            'git -C "/a b" -c user.name="A B" commit -m x': ['commit'],
            'git --no-pager push origin main': ['push'],
            'git log --grep commit': [], 'git commit-graph write': [], 'git show push': [], 'echo merge commit': [],
        }.items():
            self.assertEqual(tracker.command_kinds(cmd), kinds, cmd)
        self.assertEqual(tracker.outcomes(['test', 'commit'], True), ['fail'])
        self.assertEqual(tracker.outcomes(['commit', 'push'], True), [])
        self.assertEqual(tracker.outcomes(['test', 'commit', 'push'], False), ['pass', 'commit', 'push'])


class Autostart(Base):
    def start(self, how, port_open=False):
        """Runs the SessionStart hook in this process and returns the command it started, if any."""
        spec = importlib.util.spec_from_file_location('office_hook', os.path.join(ROOT, 'office-hook.py'))
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        tracker.save_settings({'autostart': how})
        note = io.StringIO(json.dumps({'session_id': 's1', 'hook_event_name': 'SessionStart', 'source': 'startup'}))
        with mock.patch.object(sys, 'stdin', note), mock.patch('subprocess.Popen') as popen, \
                mock.patch('socket.socket.connect_ex', return_value=0 if port_open else 111):
            hook.main()
        return popen.call_args[0][0] if popen.called else None

    def test_autostart(self):
        self.assertIsNone(self.start('off'))
        self.assertIsNone(self.start('window', port_open=True))  # running already
        self.assertEqual(self.start('server')[1:], [os.path.join(ROOT, 'open-office.pyw'), '--server'])
        self.assertEqual(self.start('window')[1:], [os.path.join(ROOT, 'open-office.pyw')])


class Resume(Base):
    def test_command(self):
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'type': 'user', 'cwd': "/code/it's $HOME", 'message': {'content': 'Hi'}}) + '\n')
        s = tracker.Session(self.path)
        s.update()
        with mock.patch.object(tracker.os, 'name', 'nt'):
            self.assertEqual(s.resume(), "cd '/code/it''s $HOME'; claude --resume s1")
        with mock.patch.object(tracker.os, 'name', 'posix'):
            self.assertEqual(s.resume(), "cd '/code/it'\\''s $HOME'; claude --resume s1")
        s.cwd = '/code/a\nrm -rf b'
        self.assertEqual(s.resume(), 'claude --resume s1')


class Server(Base):
    def setUp(self):
        super().setUp()
        with mock.patch('socket.getfqdn', side_effect=AssertionError('slow on a Mac')):
            self.server = office.Server(('127.0.0.1', 0), office.Handler)
        office.Handler.tracker, office.Handler.server_ref = self.tracker, self.server
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def ask(self, path, data=None, **headers):
        url = f'http://127.0.0.1:{self.server.server_port}{path}'
        req = urllib.request.Request(url, data, {k.replace('_', '-'): v for k, v in headers.items()})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, ''

    def test_pages(self):
        for path in ('/', '/?demo', '/state', '/settings', '/favicon.ico'):
            if path != '/favicon.ico':  # an icon is not text
                self.assertEqual(self.ask(path)[0], 200, path)
        self.assertEqual(self.ask('/tracker.py')[0], 404)
        self.assertEqual(self.ask('/state', Host='localhost:7788')[0], 200)

    def test_other_names_are_refused(self):
        for host in ('evil.example', 'evil.example:7788', '127.0.0.1.evil.example', 'localhost.evil.example:7788'):
            self.assertEqual(self.ask('/state', Host=host)[0], 403, host)
            self.assertEqual(self.ask('/settings', b'{}', Host=host, Content_Type='application/json')[0], 403, host)

    def test_only_the_office_can_stop_it(self):
        self.assertEqual(self.ask('/quit')[0], 403)
        self.assertEqual(self.ask('/quit', Origin='https://evil.example', Sec_Fetch_Site='cross-site')[0], 403)
        self.assertTrue(self.thread.is_alive())
        self.assertEqual(self.ask('/quit', **{office.STOP_HEADER: 'stop'}), (200, 'bye'))
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_launcher_sends_the_header(self):
        with open(os.path.join(ROOT, 'open-office.pyw'), encoding='utf-8') as fh:
            self.assertIn(f"'{office.STOP_HEADER}': 'stop'", fh.read())

    def test_settings(self):
        save = lambda d: json.loads(self.ask('/settings', json.dumps(d).encode(), Content_Type='application/json')[1])
        self.assertEqual(save({'cat': 'tuxedo', 'tv': 'abcdefghijk'})['tv'], 'abcdefghijk')
        kept = save({'tv': '"><script>', 'cat': 'dog', 'unknown': 1})
        self.assertEqual((kept['tv'], kept['cat'], 'unknown' in kept), ('abcdefghijk', 'tuxedo', False))
        self.assertEqual(self.ask('/settings', b'{}', Content_Type='text/plain')[0], 404)

    def test_state_brings_the_settings(self):
        tracker.save_settings({'private': True})
        self.assertIs(office.state(self.tracker)['settings']['private'], True)

    def test_new_until_something_is_saved(self):
        new = lambda: json.loads(self.ask('/settings')[1])['new']
        self.assertTrue(new())
        self.ask('/settings', b'{}', Content_Type='application/json')
        self.assertFalse(new())

    def test_the_old_journal_is_removed(self):
        folder = os.path.join(HOME, '.claude')
        os.makedirs(folder, exist_ok=True)
        for name in ('office-journal.json', 'office-journal.json.tmp', 'office-journal.json.damaged', 'office-other.json'):
            with open(os.path.join(folder, name), 'w', encoding='utf-8') as fh:
                fh.write('{}')
        office.remove_journal()
        office.remove_journal()  # nothing left, no error
        self.assertEqual([n for n in os.listdir(folder) if n.startswith(('office-journal', 'office-other'))], ['office-other.json'])
        self.assertEqual(self.ask('/journal')[0], 404)

    def test_state_reports_hooks(self):
        hooks = lambda: json.loads(self.ask('/state')[1])['hooks']
        self.assertEqual(hooks(), 'off')
        quietly(install.set_hooks, True)
        self.assertEqual(hooks(), 'ok')


class Odd(Base):
    """Transcripts and notes in a shape nobody expected: the room goes on."""

    def lines(self, *lines):
        with open(self.path, 'a', encoding='utf-8') as fh:
            fh.write(''.join(json.dumps(x) + '\n' for x in lines))

    def said(self, content, **more):
        at = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime())
        return {'type': 'assistant', 'timestamp': at, 'message': dict(more, content=content)}

    def test_one_reply_is_one_turn(self):
        end = dict(id='m1', stop_reason='end_turn')
        self.lines(self.said([{'type': 'thinking', 'thinking': 'x'}], **end), self.said([{'type': 'text', 'text': 'Done'}], **end),
                   self.said('Next', id='m2', stop_reason='end_turn'))
        self.tracker.scan()
        self.assertEqual([k for _, k in self.tracker.sessions[self.path].events], ['done', 'done'])

    def test_odd_lines(self):
        for bad in ('text', [None], 5, {'content': [None, 'x', 3, {'type': 'tool_use', 'name': [], 'input': []}]},
                    {'content': [{'type': 'tool_result', 'tool_use_id': []}], 'usage': {'input_tokens': 'x'}, 'model': 7}):
            for kind in ('user', 'assistant'):
                self.lines({'type': kind, 'message': bad})
                self.tracker.scan()
                self.assertEqual(len(office.state(self.tracker)['claudes']), 1, bad)
        self.lines(self.said([{'type': 'tool_use', 'id': 'a', 'name': 'Read', 'input': {'file_path': 5}}], model='claude-opus-5-6'))
        self.tracker.scan()
        self.assertEqual(office.state(self.tracker)['claudes'][0]['name'], 'Opus 5.6')

    def test_odd_notes(self):
        self.lines(self.said('Hi'))
        os.makedirs(tracker.HOOKS_DIR, exist_ok=True)
        for note in ([], {'event': 'Stop', 'time': 'x', 'jobs': 3}, {'event': 'Stop', 'time': time.time() + 9, 'jobs': [None, {}]},
                     {'event': 'PostModelSwitch', 'time': [], 'model': {}}):
            if isinstance(note, dict):
                note['transcript'] = self.path
            with open(os.path.join(tracker.HOOKS_DIR, 'odd.json'), 'w', encoding='utf-8') as fh:
                json.dump(note, fh)
            self.tracker.scan()
            self.assertEqual(len(office.state(self.tracker)['claudes']), 1, note)

    def test_long_transcripts_in_parts(self):
        self.lines(*[self.said('x' * 300, id=str(i), stop_reason='end_turn') for i in range(20)])
        for size in (7, 100, 401, 5000):
            with mock.patch.object(tracker, 'CHUNK', size):
                s = tracker.Session(self.path)
                s.update()
            self.assertEqual((len(s.events), s.offset), (20, os.path.getsize(self.path)), size)

    @unittest.skipIf(os.name == 'nt', 'links need rights on Windows')
    def test_linked_settings_stay_linked(self):
        real = os.path.join(HOME, 'dotfiles.json')
        os.makedirs(os.path.dirname(install.SETTINGS), exist_ok=True)
        if os.path.exists(install.SETTINGS):
            os.remove(install.SETTINGS)
        with open(real, 'w', encoding='utf-8') as fh:
            fh.write('{"model": "opus"}')
        os.symlink(real, install.SETTINGS)
        quietly(install.set_hooks, True)
        self.assertTrue(os.path.islink(install.SETTINGS))
        quietly(install.set_hooks, False)
        os.remove(install.SETTINGS)
        with open(real, encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), {'model': 'opus'})


class Errors(unittest.TestCase):
    def test_a_repeating_error_is_written_once(self):
        log = os.path.join(HOME, 'error.log')

        def fail(what):
            try:
                raise ValueError(what)
            except ValueError:
                tracker.log_error()
        with mock.patch.object(tracker, 'ERROR_LOG', log), mock.patch.object(tracker, '_logged', ''):
            fail('one')
            os.remove(log)
            fail('one')
            self.assertFalse(os.path.exists(log))
            fail('two')
            self.assertTrue(os.path.exists(log))


class Page(unittest.TestCase):
    def test_defaults_match(self):
        """The page and tracker.py each keep a list of the default settings; they must agree."""
        with open(os.path.join(ROOT, 'workspace.html'), encoding='utf-8') as fh:
            body = re.search(r'const DEFAULTS = \{(.*?)\};', fh.read(), re.S).group(1)
        text = re.sub(r"'([^']*)'", r'"\1"', re.sub(r'(\w+):(?= )', r'"\1":', body))
        self.assertEqual(json.loads('{' + text + '}'), tracker.DEFAULTS)


class Names(unittest.TestCase):
    def test_projects(self):
        for cwd, name in (('/srv/code/my-app', 'My App'), ('/srv/code/my_app/', 'My App'), ('C:\\work\\shop', 'Shop'),
                          ('/srv/ရုံး', 'ရုံး'), ('/srv/งาน/ร้านค้า', 'ร้านค้า'),
                          ('/srv/app/.claude/worktrees/fix-login', 'App'), (tracker.HOME, 'Home')):
            folder = re.sub(r'[^A-Za-z0-9]', '-', cwd)
            self.assertEqual(tracker.project_name(folder, cwd), name)
        self.assertEqual(tracker.project_name('-srv-code-app', '/somewhere/else'), 'Srv Code App')
        self.assertEqual(tracker.project_name('-', '/'), '-')

    def test_models(self):
        for model, name in {'claude-opus-5-6': 'Opus 5.6', 'claude-haiku-4-5-20251001': 'Haiku 4.5',
                            'us.anthropic.claude-opus-5-5': 'Opus 5.5', 'claude-sonnet-5-6[1m]': 'Sonnet 5.6',
                            'claude-3-5-sonnet-20241022': 'Sonnet 3.5', '': 'Claude'}.items():
            self.assertEqual(tracker.model_info(model)[0], name)


if __name__ == '__main__':
    unittest.main()
