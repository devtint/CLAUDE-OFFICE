# Claude office: one pixel room where every active Claude Code session is a Claude agent, served as
# a small web page for the Claude desktop app's side panel (or any browser).
# It only reads ~/.claude/projects (see tracker.py) and costs no tokens.
#   pythonw claude-office.py           start it, then open http://127.0.0.1:7788
#   pythonw claude-office.py --stop    stop it
# Pages: / the room, /?demo the room with made-up sessions. /settings holds what the Pi on the shelf sets.
# The plant by the window keeps its growth in ~/.claude/office-plant.json. Once a day it asks GitHub
# whether a newer version exists (turn it off in the settings); the Raspberry Pi shows NEW if so.
# Only one runs at a time: a second start sees the port in use and exits.
import datetime
import json
import os
import re
import socket
import socketserver
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import install  # noqa: E402
import tracker as pet  # noqa: E402

PORT = 7788
# / is the room; everything happens in that one page
PAGES = {'/': 'workspace.html'}
STOP_HEADER = 'X-Claude-Office'  # sent by --stop here and in open-office.pyw
URL = f'http://127.0.0.1:{PORT}'


def claude(s, now, newest):
    """One Claude for the page."""
    st, tool = s.status()
    fail = s.failure() if st == 'error' else ''  # rate limit, overloaded, signed out (StopFailure hook)
    name, colour = pet.model_info(s.model or (s.parent.model if s.parent else ''))
    step = ''
    if s.recent:
        ts, tname, target = s.recent[-1]
        step = pet.step_text(tname, target, st in ('working', 'waiting'))  # still open while it waits
    if st == 'background':
        step = 'Waiting for: ' + s.waiting_for()
    return {
        'id': s.path,
        'parent': s.parent.path if s.parent else '',
        'name': s.name(),
        'project': s.project,
        'title': s.title(),
        'colour': colour,
        'state': st,
        'word': 'Stopped' if fail else 'Compacting' if s.compacting() else pet.STATE_WORDS.get(st, st),
        'doing': fail or ('Compacting the conversation' if s.compacting() else '') or (pet.tool_word(tool) if tool else ''),
        'step': step,
        'recent': [pet.hm(ts) + ' ' + pet.step_text(n, target, False) for ts, n, target in list(s.recent)[-6:-1]][::-1],
        'resume': s.resume(),
        'task': next((i['text'][:100] for i in s.todos if i['status'] == 'in_progress'), ''),
        'desc': s.desc,
        'turn': pet.ago(now - s.turn_start) if s.turn_start and st in ('working', 'thinking', 'waiting') else '',
        'steps': len(s.tools),
        'context': s.context_text(),
        'tool': tool,                                # the tool running now, for the office view
        'names': [r[1] for r in s.recent],           # recent tool names
        'kinds': dict(s.kinds),                      # every tool call so far, by kind
        'rate': sum(1 for t in s.tools if now - t < 600),  # steps in the last 10 minutes
        'newest': newest,
        # for the room: the task list, the latest edit and test, commits and pushes, and more
        'tasks': [sum(1 for i in s.todos if i['status'] == 'completed'), len(s.todos)],
        'edit': s.edit,
        'test': s.test,
        'test_age': round(now - s.test_time) if s.test_time else None,
        'commits': sum(1 for _, k in s.events if k == 'commit'),
        'pushes': sum(1 for _, k in s.events if k == 'push'),
        'compacting': s.compacting(),
        'compacted': round(now - s.compact_time) if s.compact_time else None,
        'background': s.jobs(),
        'streak': s.streak,
    }


def state(tracker):
    """The active Claudes as plain data for the page."""
    now = time.time()
    with tracker.lock:
        claudes, newest = tracker.snapshot
        out = []
        for s in claudes:
            try:
                out.append(claude(s, now, s is newest))
            except Exception:  # one odd session must not hide the others
                pet.log_error()
        today = day_numbers(tracker.sessions.values())
    return {'claudes': out, 'ready': tracker.ready, 'today': today, 'plant': plant(today),
            'update': update_badge(), 'hooks': hooks_state(), 'plugin': install.is_plugin(),
            'settings': pet.settings()}  # so every open window follows a change made in one of them


_hooks = {'mtime': None, 'state': 'off'}


def hooks_state():
    """'off', 'ok' or 'old' (see install.py), worked out again only when Claude Code's settings change."""
    try:
        mtime = os.stat(install.SETTINGS).st_mtime
    except OSError:
        mtime = 0
    if mtime != _hooks['mtime']:
        _hooks.update(mtime=mtime, state=install.hooks_state())
    return _hooks['state']


PLANT_FILE = os.path.join(pet.HOME, '.claude', 'office-plant.json')
_plant = {'days': None, 'lock': threading.Lock()}


def plant(today):
    """The plant by the window grows with work: each day's points (a finished turn 1, a passing test
    run 1, a commit 2, a push 3) are kept for 30 days in ~/.claude/office-plant.json."""
    with _plant['lock']:
        days = _plant['days']
        if days is None:
            try:
                with open(PLANT_FILE, encoding='utf-8') as fh:
                    raw = json.load(fh).get('days', {})
                days = {k: int(v) for k, v in raw.items()
                        if re.fullmatch(r'\d{4}-\d\d-\d\d', str(k)) and isinstance(v, (int, float)) and v >= 0}
            except (OSError, ValueError, AttributeError):
                days = {}
            _plant['days'] = days
        key = time.strftime('%Y-%m-%d')
        points = today['done'] + today['pass'] + 2 * today['commit'] + 3 * today['push']
        if points > days.get(key, 0):  # today's sessions can drop out of the tracker, so keep the best count
            days[key] = points
            cutoff = time.strftime('%Y-%m-%d', time.localtime(time.time() - 30 * 86400))
            for k in [k for k in days if k < cutoff]:
                del days[k]
            try:
                with open(PLANT_FILE + '.tmp', 'w', encoding='utf-8') as fh:
                    json.dump({'days': days}, fh, indent=1)
                os.replace(PLANT_FILE + '.tmp', PLANT_FILE)
            except OSError:
                pass
        worked = [k for k, v in days.items() if v > 0]
        idle = (datetime.date.today() - datetime.date.fromisoformat(max(worked))).days if worked else None
        return {'total': sum(days.values()), 'today': days.get(key, 0), 'idle': idle}


def day_numbers(sessions):
    """Today's numbers across every session read: turns done, commits, pushes, tests, busiest model."""
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    counts, steps = {'done': 0, 'commit': 0, 'push': 0, 'pass': 0, 'fail': 0}, {}
    for s in sessions:
        for ts, kind in s.events:
            if ts >= midnight and kind in counts:
                counts[kind] += 1
        n = sum(1 for ts in s.tools if ts >= midnight)
        if n:
            colour = pet.model_info(s.model or (s.parent.model if s.parent else ''))[1]
            steps[colour] = steps.get(colour, 0) + n
    counts['top'] = max(steps, key=steps.get) if steps else ''
    return counts


REPO = 'devtint/CLAUDE-OFFICE'
UPDATE_FILE = os.path.join(pet.HOME, '.claude', 'office-update.json')


def local_commit():
    """The commit this copy is on, read straight from .git (no git needed), or for a plugin from the name
    of its folder, which Claude Code gives the commit's first letters; '' if there is neither."""
    if install.is_plugin():
        name = os.path.basename(HERE)
        return name if re.fullmatch(r'[0-9a-f]{7,40}', name) else ''
    git = os.path.join(HERE, '.git')
    try:
        with open(os.path.join(git, 'HEAD'), encoding='utf-8') as fh:
            head = fh.read().strip()
        if not head.startswith('ref: '):
            return head
        ref = head[5:]
        if os.path.exists(os.path.join(git, ref)):
            with open(os.path.join(git, ref), encoding='utf-8') as fh:
                return fh.read().strip()
        with open(os.path.join(git, 'packed-refs'), encoding='utf-8') as fh:
            for line in fh:
                if line.rstrip().endswith(' ' + ref):
                    return line.split()[0]
    except OSError:
        pass
    return ''


def read_update():
    try:
        with open(UPDATE_FILE, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def check_update():
    """Once a day, ask GitHub how many commits main is ahead of this copy. Only the commit id is sent."""
    local = local_commit()
    if not local or not pet.settings()['updates']:
        return
    last = read_update()
    if last.get('local') == local and isinstance(last.get('checked'), (int, float)) \
            and time.time() - last['checked'] < 86400:
        return
    try:
        req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/compare/{local}...main',
                                     headers={'User-Agent': 'claude-office', 'Accept': 'application/vnd.github+json'})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
        behind = d.get('ahead_by', 0) if d.get('status') in ('ahead', 'diverged') else 0
        commits = d.get('commits') or []
        latest = commits[-1]['commit']['message'].split('\n')[0][:120] if commits and behind else ''
        data = {'checked': time.time(), 'local': local, 'behind': behind, 'latest': latest}
    except Exception:  # offline, rate limited, or a commit GitHub does not know: try again in a day
        data = {'checked': time.time(), 'local': local, 'behind': 0, 'latest': ''}
    try:
        with open(UPDATE_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump(data, fh)
        os.replace(UPDATE_FILE + '.tmp', UPDATE_FILE)
    except OSError:
        pass


def update_badge():
    """What the Pi shows: how many changes are waiting, or None when this copy is current."""
    d = read_update()
    if not pet.settings()['updates'] or not d.get('behind') or d.get('local') != local_commit():
        return None  # turned off, nothing new, or already updated since the last check
    return {'behind': d['behind'], 'latest': d.get('latest', '')}


def update_loop():
    while True:
        check_update()
        time.sleep(3600)  # wakes hourly; check_update itself asks GitHub at most once a day


class Handler(BaseHTTPRequestHandler):
    tracker = None
    server_ref = None

    def send(self, body, kind):
        data = body.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        """Only this computer's own address is answered. A website can point its own name at 127.0.0.1 and
        would then be allowed to read the sessions; its requests still carry that name as the Host."""
        host = re.sub(r':\d+$', '', self.headers.get('Host') or '').lower()
        if host in ('127.0.0.1', 'localhost'):
            return True
        self.send_error(403)
        return False

    def do_GET(self):
        if not self.local():
            return
        self.path = self.path.split('?')[0]
        if self.path == '/settings':
            # new: nothing was ever saved, so the page says hello and asks for the city
            self.send(json.dumps(dict(pet.settings(), new=not os.path.exists(pet.SETTINGS_FILE))), 'application/json')
        elif self.path == '/state':
            self.send(json.dumps(state(self.tracker)), 'application/json')
        elif self.path == '/favicon.ico':  # the tab icon, so browsers do not log a missing file
            try:
                with open(os.path.join(HERE, 'icons', 'office.ico'), 'rb') as fh:
                    data = fh.read()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'image/x-icon')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'max-age=86400')
            self.end_headers()
            self.wfile.write(data)
        elif self.path == '/quit':
            if not self.headers.get(STOP_HEADER):  # a website can ask for this address, but not with the header
                self.send_error(403)
                return
            self.send('bye', 'text/plain')
            threading.Thread(target=self.server_ref.shutdown, daemon=True).start()
        elif self.path in PAGES:
            page = PAGES[self.path]
            with open(os.path.join(HERE, page), encoding='utf-8') as fh:
                self.send(fh.read(), 'text/html; charset=utf-8')
        else:
            self.send_error(404)

    def do_POST(self):
        # settings from the room; JSON only, so another site cannot post here without asking first
        if not self.local():
            return
        if self.path != '/settings' or 'application/json' not in (self.headers.get('Content-Type') or ''):
            self.send_error(404)
            return
        try:
            size = int(self.headers.get('Content-Length') or 0)
            data = json.loads(self.rfile.read(max(0, min(size, 4096))) or b'{}')
        except ValueError:
            self.send_error(400)
            return
        self.send(json.dumps(pet.save_settings(data)), 'application/json')

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    # on Windows this would let two offices share the port; elsewhere it only allows a quick restart
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        """As in HTTPServer, but without asking the network for this computer's name: on a Mac that can
        take half a minute, and the office does not use it."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def remove_journal():
    """Versions of December 2026 kept a journal file. It is gone, so what it left behind goes too."""
    for end in ('', '.tmp', '.damaged'):
        try:
            os.remove(os.path.join(pet.HOME, '.claude', 'office-journal.json' + end))
        except OSError:  # not there
            pass


def running():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(('127.0.0.1', PORT)) == 0


def main():
    if '--stop' in sys.argv:
        try:
            urllib.request.urlopen(urllib.request.Request(URL + '/quit', headers={STOP_HEADER: 'stop'}), timeout=2)
        except OSError:
            pass
        return
    if running():
        return
    try:
        server = Server(('127.0.0.1', PORT), Handler)
    except OSError:  # another one started at the same moment
        return
    tracker = pet.Tracker()
    tracker.start()
    Handler.tracker, Handler.server_ref = tracker, server
    remove_journal()
    threading.Thread(target=update_loop, daemon=True).start()
    server.serve_forever()


if __name__ == '__main__':
    main()
