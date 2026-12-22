# Claude office: the journal behind the Today board (tap it, or press J).
# Adds up each day from the Claude Code transcripts: when you worked, on which projects, turns finished,
# commits, pushes, tests and lines changed. Claude Code deletes old transcripts, so the days are kept in
# ~/.claude/office-journal.json, on this computer only. It never calls Claude, so it costs no tokens.
#
# Everything is kept as sets (five-minute blocks and events with their time), never as running totals.
# So a transcript that is read twice, or copied into a new one by a fork, does not count twice, and an
# hour with three sessions side by side is one hour.
import datetime
import json
import os
import re
import threading
import time

import tracker as pet

JOURNAL_FILE = os.path.join(pet.HOME, '.claude', 'office-journal.json')
BLOCK = 5               # minutes
FIRST_DAYS = 30         # the first time, transcripts from this many days are read
KEEP_DAYS = 366
SAVE_SECS = 5 * 60       # the file holds a year and is written as a whole, so not after every change
GRID_DAYS = 12 * 7      # days in the activity grid
CHUNK = 4 * 1024 * 1024
# '[main 1a2b3c4] Fix the login' or '[main (root-commit) 1a2b3c4] First version', from git itself
COMMITTED = re.compile(r'^\[[^\]\n]*\b[0-9a-f]{7,40}\] (.+)$', re.M)
MESSAGE_ARG = re.compile(r'''\s(?:-[a-z]*m|--message)[ =]?(?:"((?:[^"\\]|\\.)*)"|'([^']*)'|([^\s"'$;&|]+))''')
HEREDOC = re.compile(r'''<<-?\s*['"]?\w+['"]?\s*\n\s*(.+)''')  # -m "$(cat <<'EOF' and the message on the next line


def commit_text(command, output):
    """The first line of the commit message, from git's answer or else from the command (git commit -q)."""
    m = COMMITTED.search(output)
    if m:
        return m.group(1).strip()[:120]
    m = re.search(r'\bcommit\b', command)
    command = command[m.end():] if m else ''
    m = MESSAGE_ARG.search(command)
    text = next((g for g in m.groups() if g), '') if m else ''
    if not m or text.startswith('$('):
        m = HEREDOC.search(command)
        text = m.group(1) if m else ''
    return text.strip().split('\n')[0][:120]


def lines_changed(result):
    """(added, removed) of an edit, from the patch Claude Code keeps with its result."""
    if not isinstance(result, dict):
        return 0, 0
    patch = result.get('structuredPatch')
    lines = [str(x) for h in (patch if isinstance(patch, list) else []) if isinstance(h, dict) for x in h.get('lines') or []]
    if not lines and result.get('type') == 'create':
        return len(str(result.get('content') or '').splitlines()), 0
    return sum(x.startswith('+') for x in lines), sum(x.startswith('-') for x in lines)


def add(day, project, blocks=(), events=(), models=None):
    """Adds to one project of a day; adding the same thing again changes nothing."""
    p = day.setdefault(project, {'b': [], 'e': [], 'm': {}})
    p['b'] = sorted(set(p['b']).union(blocks))
    p['e'] = [list(e) for e in sorted({tuple(e) for e in p['e']} | {tuple(e) for e in events}, key=lambda e: (e[0], str(e[1:])))]
    for name, more in (models or {}).items():
        p['m'][name] = sorted(set(p['m'].get(name, [])).union(more))


def merge(into, day):
    for project, p in day.items():
        add(into, project, p['b'], p['e'], p['m'])


class Transcript:
    """One transcript: how far it was read, and what it says about each day."""

    def __init__(self, path, project, helper, data=None):
        data = data or {}
        self.path, self.project, self.helper = path, project, helper
        self.at = data.get('at', 0)
        self.days = data.get('days', {})
        self.calls = data.get('calls', {})  # commands without a result yet: id -> [kinds, command]

    def data(self):
        return {'at': self.at, 'project': self.project, 'helper': self.helper, 'days': self.days, 'calls': self.calls}

    def read(self):
        """Reads what was added since last time. True if there was something."""
        size = os.path.getsize(self.path)
        if size < self.at:  # written again from the start
            self.at, self.days, self.calls = 0, {}, {}
        if size == self.at:
            return False
        with open(self.path, 'rb') as fh:
            fh.seek(self.at)
            rest = b''
            while True:
                data = fh.read(CHUNK)
                if not data:
                    break
                lines = (rest + data).split(b'\n')
                rest = lines.pop()  # the last line may still be being written
                self.take(lines)
                self.at = fh.tell() - len(rest)
                time.sleep(0.02)  # the first read can be large: leave the computer room to work
        return True

    def take(self, lines):
        found = {}  # day -> (blocks, events, models), added in one go
        for line in lines:
            if not pet.MESSAGE_LINE.search(line):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict) or d.get('type') not in ('user', 'assistant') or d.get('isMeta'):
                continue
            ts = int(pet.parse_ts(d.get('timestamp')))
            if not ts:
                continue
            at = time.localtime(ts)
            blocks, events, models = found.setdefault(time.strftime('%Y-%m-%d', at), (set(), set(), {}))
            block = (at.tm_hour * 60 + at.tm_min) // BLOCK
            blocks.add(block)
            msg = d.get('message') if isinstance(d.get('message'), dict) else {}
            content = msg.get('content')
            items = [x for x in content if isinstance(x, dict)] if isinstance(content, list) else []
            if d['type'] == 'assistant':
                if msg.get('model') and msg['model'] != '<synthetic>':
                    models.setdefault(pet.model_info(msg['model'])[0], set()).add(block)
                if msg.get('stop_reason') == 'end_turn' and not self.helper:
                    events.add((ts, 'done'))
                for x in items:
                    if x.get('type') == 'tool_use' and x.get('name') in ('Bash', 'PowerShell'):
                        command = str((x.get('input') or {}).get('command') or '')
                        kinds = pet.command_kinds(command)
                        if kinds and x.get('id'):
                            m = pet.COMMIT_RE.search(command)  # only the commit is needed later, for its message
                            self.calls[x['id']] = [kinds, command[m.start():][:1000] if m else '']
                continue
            for x in items:
                if x.get('type') != 'tool_result':
                    continue
                failed = bool(x.get('is_error'))
                kinds, command = self.calls.pop(x.get('tool_use_id'), ([], ''))
                for kind in pet.outcomes(kinds, failed):
                    events.add((ts, kind, commit_text(command, result_text(x))) if kind == 'commit' else (ts, kind))
                if not failed:
                    plus, minus = lines_changed(d.get('toolUseResult'))
                    if plus or minus:
                        events.add((ts, 'edit', plus, minus))
        for day, (blocks, events, models) in found.items():
            add(self.days.setdefault(day, {}), self.project, blocks, events, models)
        if len(self.calls) > 50:
            self.calls = dict(list(self.calls.items())[-20:])


def result_text(x):
    content = x.get('content')
    if isinstance(content, list):
        return '\n'.join(str(i.get('text') or '') for i in content if isinstance(i, dict))
    return str(content or '')


class Journal(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.files = {}   # transcript path -> Transcript
        self.old = {}     # days from transcripts that Claude Code has deleted
        self.ready = False
        self.changed = False  # something is not in the file yet
        self.saved = 0
        self.saving = threading.Lock()
        self.load()

    def run(self):
        while True:
            try:
                self.scan()
                if self.changed and not 0 <= time.time() - self.saved < SAVE_SECS:
                    self.save()
            except Exception:
                pet.log_error()
            self.ready = True
            time.sleep(20)

    def load(self):
        try:
            with open(JOURNAL_FILE, encoding='utf-8') as fh:
                d = json.load(fh)
            files = {p: Transcript(p, f['project'], f['helper'], f) for p, f in d['files'].items()}
            for t in list(files.values()):  # a damaged file is noticed here, not in the middle of a day
                merge({}, {k: v for day in t.days.values() for k, v in day.items()})
            for day in d['days'].values():
                merge({}, day)
            self.files, self.old = files, d['days']
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            try:  # start again, but keep the damaged one: its older days cannot be read a second time
                os.replace(JOURNAL_FILE, JOURNAL_FILE + '.damaged')
            except OSError:
                pass

    def save(self):
        """Losing the last minutes does no harm: the transcripts are read on from where the file says."""
        with self.saving:
            self.write()

    def close(self):
        """The office stops: keep what is not in the file yet."""
        if self.changed:
            self.save()

    def write(self):
        with self.lock:
            self.changed = False
            data = json.dumps({'version': 1, 'files': {p: t.data() for p, t in self.files.items()}, 'days': self.old},
                              separators=(',', ':'))
        os.makedirs(os.path.dirname(JOURNAL_FILE), exist_ok=True)
        with open(JOURNAL_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            fh.write(data)
        os.replace(JOURNAL_FILE + '.tmp', JOURNAL_FILE)
        self.saved = time.time()

    def scan(self):
        """Reads what is new, newest transcripts first. True if anything changed."""
        found = {}
        try:
            folders = [f for f in os.scandir(pet.PROJECTS) if f.is_dir()]
        except OSError:
            return False  # no transcripts to be seen: that is not the same as deleted
        for folder in folders:
            for root, _, names in os.walk(folder.path):
                for name in names:
                    if name.endswith('.jsonl'):
                        path = os.path.join(root, name)
                        try:
                            found[path] = (os.stat(path).st_mtime, folder.name, root != folder.path or name.startswith('agent-'))
                        except OSError:
                            pass
        changed, first = False, time.time() - FIRST_DAYS * 86400
        for path, (mtime, folder, helper) in sorted(found.items(), key=lambda f: -f[1][0]):
            known = self.files.get(path)
            if not known and mtime < first:
                continue
            t = Transcript(path, pet.project_name(folder), helper, json.loads(json.dumps(known.data())) if known else None)
            try:
                if (known is None or os.path.getsize(path) != known.at) and t.read():
                    with self.lock:
                        self.files[path] = t
                    changed = True
            except OSError:
                pass
        with self.lock:
            for path in [p for p in self.files if p not in found]:
                for day, projects in self.files.pop(path).days.items():
                    merge(self.old.setdefault(day, {}), projects)
                changed = True
            oldest = (datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
            for day in [d for d in self.old if d < oldest]:
                del self.old[day]
            self.changed = self.changed or changed
        return changed

    def day(self, date):
        """One day, all transcripts together: {project: {'b', 'e', 'm'}}. Hold the lock."""
        out = {}
        for days in [self.old] + [t.days for t in self.files.values()]:
            if date in days:
                merge(out, days[date])
        return out

    def report(self, date='', week=False):
        """What the journal panel shows: one day (today if none is given), or the week it is in, from Monday."""
        today = datetime.date.today()
        try:
            shown = min(datetime.date.fromisoformat(date), today)
        except ValueError:
            shown = today
        monday = shown - datetime.timedelta(days=shown.weekday())
        dates = [monday + datetime.timedelta(days=i) for i in range(7)] if week else [shown]
        with self.lock:
            blocks = {}  # date -> blocks worked
            for days in [self.old] + [t.days for t in self.files.values()]:
                for d, projects in days.items():
                    for p in projects.values():
                        blocks.setdefault(d, set()).update(p['b'])
            read = [self.day(d.isoformat()) for d in dates]
            before = [self.day((d - datetime.timedelta(days=7)).isoformat()) for d in dates] if week else []
        streak, d = 0, today if blocks.get(today.isoformat()) else today - datetime.timedelta(days=1)
        while blocks.get(d.isoformat()):
            streak, d = streak + 1, d - datetime.timedelta(days=1)
        start = today - datetime.timedelta(days=GRID_DAYS - 1)
        out = dict(summary(read), date=shown.isoformat(), today=today.isoformat(), ready=self.ready, streak=streak,
                   days=[{'date': (start + datetime.timedelta(days=i)).isoformat(),
                          'minutes': len(blocks.get((start + datetime.timedelta(days=i)).isoformat(), ())) * BLOCK}
                         for i in range(GRID_DAYS)])
        if week:
            out['week'] = [{'date': d.isoformat(), 'minutes': len(blocks.get(d.isoformat(), ())) * BLOCK} for d in dates]
            if monday <= today <= dates[-1]:  # not over yet: only as much of the week before
                before = before[:today.weekday() + 1]
                now = time.localtime()
                before[-1] = until(before[-1], (now.tm_hour * 60 + now.tm_min) // BLOCK)
            last = summary(before)
            out['before'] = {k: last[k] for k in ('minutes', 'done', 'commit', 'push', 'pass', 'fail')}
        return out


def until(day, block):
    """The part of a day up to a five-minute block, that one included."""
    def early(e):
        at = time.localtime(e[0])
        return (at.tm_hour * 60 + at.tm_min) // BLOCK <= block
    return {name: {'b': [b for b in p['b'] if b <= block], 'e': [e for e in p['e'] if early(e)],
                   'm': {m: [b for b in bl if b <= block] for m, bl in p['m'].items()}} for name, p in day.items()}


def summary(days):
    """The numbers, projects, models and commits of one or more days together."""
    minutes, hours, events, projects, models, commits = 0, [0] * 24, [], {}, {}, []
    for day in days:  # a block is a time of day, so they are counted day by day
        worked, by_model = set(), {}
        for name, p in day.items():
            worked.update(p['b'])
            row = projects.setdefault(name, {'minutes': 0, 'events': []})
            row['minutes'] += len(p['b']) * BLOCK
            row['events'] += p['e']
            events += p['e']
            commits += [(e[0], name, e[2]) for e in p['e'] if e[1] == 'commit']
            for m, bl in p['m'].items():
                by_model.setdefault(m, set()).update(bl)
        minutes += len(worked) * BLOCK
        for b in worked:
            hours[b * BLOCK // 60] += BLOCK
        for m, bl in by_model.items():
            models[m] = models.get(m, 0) + len(bl) * BLOCK
    commits.sort(reverse=True)
    return dict(count(events), minutes=minutes, hours=hours,
                projects=sorted((dict(count(p['events']), name=name, minutes=p['minutes']) for name, p in projects.items()),
                                key=lambda r: -r['minutes']),
                commit_list=[{'date': time.strftime('%Y-%m-%d', time.localtime(ts)), 'time': pet.hm(ts), 'project': name, 'text': text}
                             for ts, name, text in commits[:60]],
                models=[{'name': m, 'colour': pet.MODEL_COLOURS.get(m.split()[0].lower(), pet.OTHER_COLOUR), 'minutes': n}
                        for m, n in sorted(models.items(), key=lambda x: -x[1])])


def count(events):
    out = {k: sum(1 for e in events if e[1] == k) for k in ('done', 'commit', 'push', 'pass', 'fail')}
    out['added'] = sum(e[2] for e in events if e[1] == 'edit')
    out['removed'] = sum(e[3] for e in events if e[1] == 'edit')
    return out
