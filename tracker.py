# Claude office: session tracker.
# Reads the Claude Code transcripts in ~/.claude/projects and keeps a live picture of each active
# session (model, state, current tool, recent steps) and its helpers (subagents).
# It never calls Claude or any server, so it costs no tokens.
# Taken from the Claude Pet box (claude-pet.pyw) so this skill works on its own.
import json
import os
import re
import threading
import time
import traceback
from collections import Counter, deque
from datetime import datetime

HOME = os.path.expanduser('~')
PROJECTS = os.path.join(HOME, '.claude', 'projects')
HERE = os.path.dirname(os.path.abspath(__file__))
ERROR_LOG = os.path.join(HERE, 'office-error.log')

ACTIVE_SECS = 10 * 60   # a session gets a Claude while its transcript changed in the last 10 min (settings: idle)
DAY = 36 * 3600         # only transcripts changed this recently are read
WAIT_SECS = 45          # one step running this long: Claude may be waiting for you
MAX_PETS = 8          # the room has space for eight Claudes (settings: max)
MAX_HELPERS = 6

MODEL_COLOURS = {
    'opus': '#D97757', 'sonnet': '#6A9BCC', 'haiku': '#7FA36B', 'fable': '#B08AD9',
    'mythos': '#4FA3A5',
}
OTHER_COLOUR = '#9a948a'
STATE_WORDS = {'working': 'Working', 'thinking': 'Thinking', 'waiting': 'May need you',
               'error': 'Fixing an error', 'done': 'Done', 'off': 'Idle',
               'background': 'Waiting for background work'}

TOOL_WORDS = {
    'Bash': 'Running a command', 'PowerShell': 'Running a command',
    'Edit': 'Writing code', 'Write': 'Writing code', 'NotebookEdit': 'Writing code',
    'Read': 'Reading files', 'Grep': 'Searching the code', 'Glob': 'Looking for files',
    'WebSearch': 'Searching the web', 'WebFetch': 'Reading a web page',
    'SubagentHandback': 'Reporting back', 'ToolSearch': 'Loading tools', 'Skill': 'Using a skill',
    'Agent': 'Calling a helper', 'Task': 'Calling a helper', 'Artifact': 'Publishing a page',
    'AskUserQuestion': 'Asking you a question', 'ExitPlanMode': 'Waiting for you to approve a plan',
    'MultiEdit': 'Writing code', 'EnterPlanMode': 'Making a plan', 'TodoWrite': 'Updating the task list',
    'TaskCreate': 'Updating the task list', 'TaskUpdate': 'Updating the task list', 'TaskList': 'Checking the task list',
    'Workflow': 'Running a workflow', 'LSP': 'Looking up the code', 'EnterWorktree': 'Opening a worktree',
    'ExitWorktree': 'Closing a worktree', 'CronCreate': 'Scheduling a task', 'PushNotification': 'Sending you a notification',
    'SendUserFile': 'Sending you a file', 'ReportFindings': 'Reporting review findings', 'REPL': 'Running code',
    'Monitor': 'Watching a process', 'ScheduleWakeup': 'Setting a reminder', 'SendMessage': 'Messaging a helper',
}
PAST_WORDS = {
    'Bash': 'Ran a command', 'PowerShell': 'Ran a command',
    'Edit': 'Edited', 'Write': 'Wrote', 'NotebookEdit': 'Edited', 'Read': 'Read',
    'Grep': 'Searched the code', 'Glob': 'Looked for files',
    'WebSearch': 'Searched the web', 'WebFetch': 'Read a web page',
    'Agent': 'Called a helper', 'Task': 'Called a helper', 'Artifact': 'Published a page',
    'SubagentHandback': 'Reported back', 'ToolSearch': 'Loaded tools', 'Skill': 'Used a skill',
    'AskUserQuestion': 'Asked you', 'ExitPlanMode': 'Shared a plan',
    'MultiEdit': 'Edited', 'EnterPlanMode': 'Made a plan', 'TodoWrite': 'Updated the task list',
    'TaskCreate': 'Updated the task list', 'TaskUpdate': 'Updated the task list', 'TaskList': 'Checked the task list',
    'Workflow': 'Ran a workflow', 'LSP': 'Looked up the code', 'EnterWorktree': 'Opened a worktree',
    'ExitWorktree': 'Closed a worktree', 'CronCreate': 'Scheduled a task', 'PushNotification': 'Sent you a notification',
    'SendUserFile': 'Sent you a file', 'ReportFindings': 'Reported review findings', 'REPL': 'Ran code',
    'Monitor': 'Watched a process', 'ScheduleWakeup': 'Set a reminder', 'SendMessage': 'Messaged a helper',
}
NO_COLON = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'Read')  # 'Edited app.js', not 'Edited: app.js'
KINDS = {
    'Bash': 'Commands', 'PowerShell': 'Commands', 'Edit': 'Edits', 'Write': 'Edits', 'NotebookEdit': 'Edits',
    'MultiEdit': 'Edits', 'Read': 'Reads', 'Grep': 'Searches', 'Glob': 'Searches', 'WebSearch': 'Web', 'WebFetch': 'Web',
    'Agent': 'Helpers', 'Task': 'Helpers', 'Workflow': 'Helpers', 'LSP': 'Searches', 'REPL': 'Commands',
}
# tools that stop and wait for you to answer, so the session needs you straight away
ASK_TOOLS = ('AskUserQuestion', 'ExitPlanMode')
# notifications (from the office hook) that mean the same
ASK_NOTICES = ('permission_prompt', 'elicitation_dialog', 'elicitation_url_dialog', 'quota_auto_resume_stale')
# PermissionRequest comes the moment Claude asks, but nothing says when you allowed it. The
# permission_prompt notification follows after about 6 seconds if you have not answered; without it
# the step is taken as allowed after this long, so a long command is not shown as waiting for you.
ANSWER_SECS = 15
COMPACT_SECS = 5 * 60   # compacting never takes longer; after this the PostCompact note was missed
# a turn that stopped on an API error (the StopFailure hook), in words for the room
FAIL_WORDS = {
    'rate_limit': 'Hit the rate limit', 'billing_error': 'Out of credit', 'account_on_hold': 'Account on hold',
    'authentication_failed': 'Signed out', 'oauth_org_not_allowed': 'Signed out',
    'cloud_credential_error': 'Cloud sign-in failed', 'server_error': 'Claude is overloaded',
    'model_not_found': 'Model not found', 'invalid_request': 'Request was refused',
    'max_output_tokens': 'Reply too long',
}
# a transcript line worth parsing: a user or assistant message, compact or spaced JSON
MESSAGE_LINE = re.compile(rb'"type"\s*:\s*"(?:user|assistant)"')
# the lines that name a session: the title Claude Code makes up, and the name you give it with /rename
TITLE_LINE = re.compile(rb'"type"\s*:\s*"(?:ai|custom)-title"')
# Lines Claude Code writes for itself, also when nothing happens: after a finished turn, or late (the summary
# of the Stop hooks waits for the slowest one). They must not make a note from the office hook look old.
OWN_LINES = ('ai-title', 'custom-title', 'last-prompt', 'data-flow-records', 'atis-latch', 'api-request-route',
             'cost-state', 'tools-used')
# commands worth noticing: tests (pass or fail), commits and pushes
TEST_RE = re.compile(r'\b(pytest|py\.test|unittest|tox|nox|jest|vitest|mocha|rspec|phpunit|ctest|'
                     r'(npm|pnpm|yarn|bun)( run)? test|go test|cargo test|dotnet test|mvn test|gradle\w* test|'
                     r'swift test|mix test|deno test)\b')
# git itself, then only options (-C folder, -c name=value, --no-pager), then the word: not 'git log --grep commit'
GIT_RE = r'''\bgit(?:\s+-[cC]\s+(?:"[^"]*"|'[^']*'|[^\s"'])+|\s+--?[\w-]+(?:=\S+)?)*\s+'''
COMMIT_RE = re.compile(GIT_RE + r'commit\b(?!-)')
TASK_RE = re.compile(r'Task #(\w+) created')  # the result of TaskCreate names the new task
PUSH_RE = re.compile(GIT_RE + r'push\b(?!-)')


def command_kinds(cmd):
    """What a shell command does that the room shows: any of 'test', 'commit' and 'push'."""
    return [k for k, r in (('test', TEST_RE), ('commit', COMMIT_RE), ('push', PUSH_RE)) if r.search(cmd)]


def outcomes(kinds, failed):
    """What came of it. A failed 'test && commit' is a failed test: the commit was never reached."""
    if failed:
        return ['fail'] if 'test' in kinds else []
    return ['pass' if k == 'test' else k for k in kinds]


# the office hooks (install.py --hooks) leave one small file per session here
HOOKS_DIR = os.path.join(HOME, '.claude', 'office-hooks')
HOOKS_MARKER = os.path.join(HOOKS_DIR, '.installed')

# ---------- Settings: set from the room (tap the Pi on the shelf), kept in one small file ----------

SETTINGS_FILE = os.path.join(HOME, '.claude', 'office-settings.json')
DEFAULTS = {
    'tz': 'Asia/Bangkok',  # IANA time zone for the clock and the sky, or 'auto' for this computer's
    'label': 'BKK',        # up to 4 letters under the clock
    'city': 'Bangkok', 'lat': 13.75, 'lon': 100.5,  # where the weather comes from
    'weather': True, 'units': 'C', 'clock24': True,
    'alerts': False,       # chime and desktop notification when a Claude needs you
    'idle': 10,            # minutes without changes before a session leaves the room
    'max': 8,              # Claudes in the room at once
    'helpers': True,       # show subagents as small Claudes
    'calm': False,         # fewer animations, for slower computers
    'view': 'city',        # what the window looks out on, with matching touches in the room
    'wall': 'view',        # the wall: 'view' follows the view, or one view's wall
    'cat': 'orange',       # the cat's coat: orange tabby, tuxedo or calico
    'plant': 'leafy',      # the plant in the pot: leafy, cactus or aloe (growth is kept apart, in office-plant.json)
    'claudes': 'claude',   # what the sessions look like in the room: little Claudes or ghosts
    'sound': False,        # ambient sound: rain, typing, purring
    'volume': 100,         # percent, 10 to 200
    'autostart': 'off',    # start the office with Claude Code (the SessionStart hook): 'server' or with its 'window'
    'private': False,      # hide project names, files and steps, for a stream or a shared screen
    'updates': True,       # ask GitHub once a day whether a newer version exists
    'fps': 30,             # frames a second the room is drawn at: 60, 30, 20 or 15
    'rest': True,          # slow to 10 fps while no Claude is working
    'brightness': 100,     # percent, darkens only the office page
    'shift': True,         # pixel shift: move the room a few pixels every two minutes (OLED burn-in)
    'awake': False,        # keep the screen from sleeping while the office is shown
    'full': False,         # the desktop shortcut opens the office in full screen
    # things in the room, each with its own switch
    'show_plant': True,
    'show_cup': True,
    'show_tank': True,
    'show_cat': True,
    'show_clock': True,
    'show_calendar': True,
    'show_today': True,
    'show_mailbox': True,
    'show_rug': True,
    'show_touches': True,
    'show_moth': True,
    'show_tv': True,       # the screen above the shelf; it plays nothing until it is tapped
    'tv': 'tRsQsTMvPNg',   # the YouTube video it plays: Claude FM, from the Claude channel
    'show_season': True,   # holiday and season decorations
}
VIEWS = ('city', 'mountain', 'ice', 'shore', 'village', 'desert', 'forest', 'random')
CHOICES = {'autostart': ('off', 'server', 'window'), 'units': ('C', 'F'), 'idle': (5, 10, 30, 60), 'max': (2, 4, 6, 8), 'view': VIEWS, 'cat': ('orange', 'tuxedo', 'calico'), 'plant': ('leafy', 'cactus', 'aloe'), 'claudes': ('claude', 'ghost'),
           'wall': ('view',) + VIEWS[:-1], 'volume': tuple(range(10, 201, 10)),
           'fps': (60, 30, 20, 15), 'brightness': tuple(range(30, 101, 10))}
_saving = threading.Lock()
_settings = {'mtime': None, 'data': dict(DEFAULTS)}


def clean_settings(d, base=None):
    """Only known keys with sensible values; anything else falls back to base (the defaults)."""
    out = dict(base or DEFAULTS)
    if not isinstance(d, dict):
        return out
    for k, default in DEFAULTS.items():
        v = d.get(k)
        if v is None:
            continue
        if isinstance(default, bool):
            if isinstance(v, bool):
                out[k] = v
        elif k in CHOICES:
            if v in CHOICES[k] and type(v) is type(default):
                out[k] = v
        elif k == 'tz':
            if isinstance(v, str) and re.fullmatch(r'auto|[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}', v) and len(v) <= 40:
                out[k] = v
        elif k == 'label':
            if isinstance(v, str):
                out[k] = re.sub(r'[^A-Z0-9]', '', v.upper())[:4]
        elif k == 'tv':
            if isinstance(v, str) and re.fullmatch(r'[A-Za-z0-9_-]{11}', v):
                out[k] = v
        elif k == 'city':
            if isinstance(v, str):
                out[k] = ''.join(c for c in v if c.isprintable())[:40]
        elif k in ('lat', 'lon'):
            lim = 90 if k == 'lat' else 180
            if isinstance(v, (int, float)) and not isinstance(v, bool) and -lim <= v <= lim:
                out[k] = round(float(v), 4)
    return out


def settings():
    """The saved settings, read again only when the file changes."""
    try:
        mtime = os.stat(SETTINGS_FILE).st_mtime
    except OSError:
        mtime = 0
    if mtime != _settings['mtime']:
        data = {}
        if mtime:
            try:
                with open(SETTINGS_FILE, encoding='utf-8') as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
        _settings.update(mtime=mtime, data=clean_settings(data))
    return _settings['data']


def save_settings(d):
    # keys left out, or sent with a bad value, keep their saved values
    with _saving:  # two windows can save at the same moment
        data = clean_settings(d, settings())
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2)
        os.replace(SETTINGS_FILE + '.tmp', SETTINGS_FILE)
    return data


def apply_settings():
    """How long sessions stay and how many Claudes fit, from the settings."""
    global ACTIVE_SECS, MAX_PETS, MAX_HELPERS
    st = settings()
    ACTIVE_SECS = st['idle'] * 60
    MAX_PETS = st['max']
    MAX_HELPERS = 6 if st['helpers'] else 0
# helpers

def tool_word(name):
    if name in TOOL_WORDS:
        return TOOL_WORDS[name]
    if 'Browser' in name or 'chrome' in name:
        return 'Using the browser'
    return 'Using ' + name.split('__')[-1].replace('_', ' ')


def kind_of(name):
    if name in KINDS:
        return KINDS[name]
    if 'Browser' in name or 'chrome' in name:
        return 'Browser'
    return 'Other'


def model_info(model):
    """'claude-opus-5-5' -> ('Opus 5.5', colour).

    Also reads dated IDs ('claude-haiku-4-5-20251001'), Vertex IDs ('claude-opus-4-5@20251101'),
    Bedrock IDs ('us.anthropic.claude-opus-5-5'), context suffixes ('claude-sonnet-5-5[1m]'),
    fast deployments ('claude-opus-5-5-fast') and the older order ('claude-3-5-sonnet-20241022').
    """
    m = re.search(r'claude-([a-z]+)((?:-\d{1,2}(?!\d))*)', model or '')
    if m:
        family, digits = m.group(1), m.group(2)
    else:
        m = re.search(r'claude-((?:\d{1,2}-)+)([a-z]+)', model or '')
        if not m:
            return 'Claude', OTHER_COLOUR
        family, digits = m.group(2), m.group(1)
    version = '.'.join(p for p in digits.split('-') if p)
    name = family.capitalize() + (' ' + version if version else '')
    return name, MODEL_COLOURS.get(family, OTHER_COLOUR)


def step_text(name, target, now):
    """A recent step: present tense while it runs ('Running a command: ...'), past tense after."""
    if now:
        verb = tool_word(name)
    elif name in PAST_WORDS:
        verb = PAST_WORDS[name]
    elif 'Browser' in name or 'chrome' in name:
        verb = 'Used the browser'
    else:
        verb = 'Used ' + name.split('__')[-1].replace('_', ' ')
    if not target:
        return verb
    return f'{verb} {target}' if name in NO_COLON and not now else f'{verb}: {target}'


def describe(name, inp):
    """(tool name, target) for the recent list, like ('Edit', 'app.js')."""
    target = ''
    path = inp.get('file_path') or inp.get('notebook_path') or inp.get('path')
    if path and name not in ('Grep', 'Glob'):
        target = os.path.basename(str(path).rstrip('/\\'))
    elif inp.get('description'):
        target = inp['description']
    elif isinstance(inp.get('questions'), list) and inp['questions'] and isinstance(inp['questions'][0], dict):
        target = inp['questions'][0].get('question') or ''  # AskUserQuestion: the first question
    elif inp.get('pattern'):
        target = inp['pattern']
    elif inp.get('query'):
        target = inp['query']
    elif inp.get('url'):
        target = re.sub(r'^https?://', '', str(inp['url']))
    return name, str(target)


def ago(secs):
    secs = int(max(0, secs))
    if secs < 60:
        return f'{secs}s'
    if secs < 3600:
        return f'{secs // 60}m {secs % 60:02d}s'
    return f'{secs // 3600}h {secs % 3600 // 60:02d}m'


def short(n):
    if n >= 1_000_000:
        return f'{n / 1_000_000:.1f}M'.replace('.0M', 'M')
    if n >= 1000:
        return f'{n / 1000:.0f}k'
    return str(int(n))


def hm(ts):
    return datetime.fromtimestamp(ts).strftime('%H:%M') if ts else ''


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
    except (ValueError, AttributeError):
        return 0


# Claude Code names each project folder after its path with every other character turned into '-':
# C:\Users\me\code\app -> C--Users-me-code-app, /Users/me/code/app -> -Users-me-code-app
HOME_KEY = re.sub(r'[^A-Za-z0-9]', '-', HOME).lower()


def project_name(folder, cwd=''):
    """The project for the cards. The folder's name has lost what the path looked like (and every letter
    that is not English), so the last part of cwd, the path itself, is used when it is that folder's."""
    low = folder.lower()
    if low == HOME_KEY:
        return 'Home'
    if 'scratch-workspaces' in low:  # a desktop app session started without a folder
        return 'No Folder'
    if cwd and re.sub(r'[^A-Za-z0-9]', '-', cwd).lower() == low:
        path = re.split(r'[\\/]\.claude[\\/]worktrees[\\/]', cwd)[0]  # a worktree belongs to its project
        last = re.split(r'[\\/]', path.rstrip('\\/'))[-1]
        name = ' '.join(re.sub(r'[-_]', ' ', last).split())
        if name and name.isprintable():
            return name.title() if name.isascii() else name
    if low.startswith(HOME_KEY + '-'):
        name = folder[len(HOME_KEY) + 1:]
    else:
        name = folder.split('--', 1)[-1] if '--' in folder else folder
    return name.replace('-', ' ').strip().title() or folder


# reading the transcripts

CHUNK = 8 * 1024 * 1024  # a long transcript is read in parts, so it never sits in memory as a whole


def message(line):
    """A transcript line as a message in the shape the office expects, or None. The format is Claude Code's
    own and can change, so a part that looks different is left out instead of stopping the room."""
    try:
        d = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(d, dict) or d.get('type') not in ('user', 'assistant') or d.get('isMeta'):
        return None
    msg = d.get('message')
    msg = dict(msg) if isinstance(msg, dict) else {}
    content = msg.get('content')
    if isinstance(content, list):
        items = []
        for x in content:
            if isinstance(x, dict):
                x = dict(x)
                for k in ('id', 'name', 'tool_use_id', 'text'):
                    if k in x and not isinstance(x[k], str):
                        x[k] = ''
                if x.get('type') == 'tool_use' and not isinstance(x.get('input'), dict):
                    x['input'] = {}
                items.append(x)
        msg['content'] = items
    elif not isinstance(content, str):
        msg['content'] = ''
    for k in ('id', 'model'):
        if not isinstance(msg.get(k), str):
            msg[k] = ''
    usage = msg.get('usage')
    msg['usage'] = {k: v for k, v in usage.items() if type(v) is int} if isinstance(usage, dict) else {}
    d['message'] = msg
    return d


def hook_note(path):
    """A note from the office hook, with every part of the right kind, or None."""
    with open(path, encoding='utf-8') as fh:
        d = json.load(fh)
    if not isinstance(d, dict):
        return None
    note = {k: d[k] if isinstance(d.get(k), str) else '' for k in (
        'event', 'type', 'message', 'transcript', 'model', 'tool', 'agent', 'agent_id', 'agent_type', 'agent_transcript')}
    for k in ('time', 'window', 'wakeups'):
        note[k] = d[k] if type(d.get(k)) in (int, float) else 0
    if isinstance(d.get('jobs'), list):
        note['jobs'] = [j if isinstance(j, str) else '' for j in d['jobs']]
    return note


class Session:
    def __init__(self, path, parent=None):
        self.path = path
        self.parent = parent  # the main Session, for a helper (subagent)
        self.project = parent.project if parent else project_name(os.path.basename(os.path.dirname(path)))
        self.label = ''       # helper type, like 'Explore'
        self.desc = ''        # helper task, from the Agent call
        self.agents = []      # Agent calls in this session: (time, description, type, call id)
        self.tool_id = ''     # for a helper: the id of the Agent call that started it
        # Agent calls that have reported back; helpers share their main session's set, so
        # helpers started by helpers finish too
        self.done_ids = parent.done_ids if parent else set()
        self.helper_mtime = 0  # for a main session: when one of its helpers last wrote
        self.offset = 0
        self.mtime = 0
        self.said = 0         # when something last happened in it: its mtime, but without OWN_LINES
        self.model = ''
        self.titles = {}      # what the session is called: 'custom-title' (from /rename) and 'ai-title'
        self.cwd = ''         # the folder the session was started in
        self.last = None
        self.started = 0
        self.turn_start = 0
        self.tools = []       # times of tool calls
        self.kinds = Counter()  # tool calls by kind, like 'Edits'
        self.files = {}       # edited file path -> last edit time
        self.errors = 0
        self.context = 0      # tokens Claude read on its latest reply: how full the context is
        self.window = 0       # the size of the context window, from the office hook (0: not known)
        self.switched = 0     # when the PostModelSwitch hook last changed the model
        self.recent = deque(maxlen=14)  # (time, tool name, target)
        self.fake = None      # demo mode: a made-up (state, tool)
        self.todos = []       # the task list, from TodoWrite or the task tools: {'id', 'text', 'status'}
        self.new_tasks = {}   # TaskCreate call id -> its task, until the result says its number
        self.todo_time = 0
        self.pending = {}     # tool call id -> ['test', 'commit', 'push'], until its result arrives
        self.events = []      # (time, kind) for today's numbers: done, commit, push, pass, fail
        self.test = ''        # the latest test run: 'pass' or 'fail'
        self.test_time = 0
        self.edit = None      # the latest edit: {'file', 'added', 'removed'}
        self.compact_time = 0  # when the conversation was last compacted
        self.background = []  # background commands not reported finished yet: (start time, call id)
        self.streak = 0       # tool errors in a row
        self.turn_id = ''     # the message that ended the latest turn
        self.hook = None      # the latest note from the office hook, if installed
        self.woke = 0         # when the SessionStart hook said this session started or resumed
        self.ended = 0        # when the SessionEnd hook said this session ended
        self.stopped = 0      # for a helper: when the SubagentStop hook said it finished

    def update(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return
        self.mtime = max(st.st_mtime, self.woke)  # a resumed session counts as fresh
        if st.st_size < self.offset:  # the file was rewritten: read it again
            woke, done_ids = self.woke, self.done_ids
            self.__init__(self.path, self.parent)
            self.woke = woke
            if not self.parent:  # the helpers hold the same set
                done_ids.clear()
                self.done_ids = done_ids
            self.mtime = max(st.st_mtime, woke)
            if self.parent:
                read_meta(self)
        if st.st_size == self.offset:
            return
        with open(self.path, 'rb') as fh:
            fh.seek(self.offset)
            rest = b''  # the start of a line whose end is in the next part
            while True:
                part = fh.read(CHUNK)
                end = part.rfind(b'\n')
                if end >= 0:
                    data, rest = rest + part[:end], part[end + 1:]
                    self.offset += len(data) + 1
                    self.said = self.happened(data, st.st_mtime) or self.said
                    self.read(data)
                else:
                    rest += part
                if len(part) < CHUNK:
                    return

    @staticmethod
    def happened(data, mtime):
        """When the last line that is not one of OWN_LINES was written, or 0 if there is none."""
        for line in reversed(data.split(b'\n')):
            try:
                d = json.loads(line)
            except (ValueError, RecursionError):
                return mtime
            if not isinstance(d, dict):
                return mtime
            if d.get('type') in OWN_LINES or d.get('subtype') == 'stop_hook_summary':
                continue
            return min(parse_ts(d.get('timestamp')) or mtime, mtime)
        return 0

    def read(self, data):
        """Takes in whole lines of the transcript."""
        for line in data.split(b'\n'):
            if b'<task-notification>' in line:
                # a background helper finished
                for tid, status in re.findall(rb'<tool-use-id>([^<]+)</tool-use-id>.*?<status>([a-z]+)</status>', line):
                    if status != b'running':
                        self.done_ids.add(tid.decode())
                        self.background = [b for b in self.background if b[1] != tid.decode()]
                        if tid.decode() in self.pending:  # a test, commit or push that ran in the background
                            self.settle(tid.decode(), status, line)
            if b'compact_boundary' in line:  # the conversation was compacted
                try:
                    self.compact_time = parse_ts(json.loads(line).get('timestamp')) or time.time()
                except (ValueError, AttributeError):
                    pass
            if TITLE_LINE.search(line):
                self.read_title(line)
            if not MESSAGE_LINE.search(line):
                continue
            d = message(line)
            if not d:
                continue
            self.last = d
            msg = d['message']
            ts = parse_ts(d.get('timestamp'))
            if ts and not self.started:
                self.started = ts
            if not self.cwd and isinstance(d.get('cwd'), str):
                self.cwd = d['cwd']
                if not self.helper:
                    self.project = project_name(os.path.basename(os.path.dirname(self.path)), self.cwd)
            content = msg.get('content')
            items = content if isinstance(content, list) else []
            if d['type'] == 'user':
                for x in items:
                    if x.get('type') == 'tool_result' and 'Async agent launched' not in str(x.get('content'))[:300]:
                        self.done_ids.add(x.get('tool_use_id'))
                    if x.get('type') == 'tool_result':
                        more = d.get('toolUseResult')
                        self.result(x, ts, isinstance(more, dict) and bool(more.get('backgroundTaskId')))
                if any(x.get('type') == 'tool_result' for x in items):
                    self.errors += sum(1 for x in items if x.get('type') == 'tool_result' and x.get('is_error'))
                else:
                    text = content if isinstance(content, str) else ' '.join(
                        x.get('text', '') for x in items if x.get('type') == 'text')
                    if text.strip() and not text.lstrip().startswith('<') and 'Request interrupted' not in text:
                        self.turn_start = ts
                continue
            usage = msg.get('usage')
            if usage and msg.get('model') != '<synthetic>':
                ctx = sum(usage.get(k) or 0 for k in (
                    'input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
                if ctx:
                    self.context = ctx
            if msg.get('model') and msg['model'] != '<synthetic>':
                self.model = msg['model']
            # a helper's reply is part of the turn; one reply can be several lines (thinking, then text)
            if msg.get('stop_reason') == 'end_turn' and not self.helper and (not msg['id'] or msg['id'] != self.turn_id):
                self.turn_id = msg['id']
                self.events.append((ts, 'done'))
            for x in items:
                if x.get('type') != 'tool_use':
                    continue
                self.tools.append(ts)
                inp = x.get('input') or {}
                name = x.get('name', '')
                self.notice(name, inp, x.get('id'), ts)
                self.kinds[kind_of(name)] += 1
                path = inp.get('file_path') or inp.get('notebook_path')
                if isinstance(path, str) and path and name in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
                    self.files[path] = ts
                if name in ('Agent', 'Task'):
                    self.agents.append((ts, inp.get('description') or '', inp.get('subagent_type') or '', x.get('id') or ''))
                self.recent.append((ts,) + describe(name, inp))

    def read_title(self, line):
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            return
        kind = d.get('type') if isinstance(d, dict) else ''
        key = {'custom-title': 'customTitle', 'ai-title': 'aiTitle'}.get(kind if isinstance(kind, str) else '')
        if key and isinstance(d.get(key), str):
            self.titles[kind] = ' '.join(d[key].split())[:80]

    def title(self):
        """The session's name: yours if you gave it one, else the title Claude Code made up, else ''."""
        return '' if self.helper else self.titles.get('custom-title') or self.titles.get('ai-title') or ''

    def notice(self, name, inp, tid, ts):
        """Remembers what the office shows: the task list, edits, tests, commits, background jobs."""
        if name == 'TodoWrite' and isinstance(inp.get('todos'), list):
            self.todos = [{'id': '', 'text': str(t.get('content') or t.get('activeForm') or ''), 'status': str(t.get('status') or '')}
                          for t in inp['todos'] if isinstance(t, dict)]
            self.todo_time = ts
        elif name == 'TaskCreate':
            task = {'id': '', 'text': str(inp.get('subject') or inp.get('description') or ''), 'status': 'pending'}
            self.todos.append(task)
            self.new_tasks[tid] = task
            self.todo_time = ts
        elif name == 'TaskUpdate' and inp.get('taskId') and inp.get('status'):
            task = next((t for t in self.todos if t['id'] == str(inp['taskId'])), None)
            if task:
                if inp['status'] == 'deleted':
                    self.todos.remove(task)
                else:
                    task['status'] = str(inp['status'])
                self.todo_time = ts
        elif name in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
            edits = inp.get('edits') if isinstance(inp.get('edits'), list) else [inp]
            edits = [e for e in edits if isinstance(e, dict)]
            lines = lambda v: len(str(v).splitlines()) if v else 0
            path = inp.get('file_path') or inp.get('notebook_path') or ''
            self.edit = {'file': os.path.basename(str(path)),
                         'added': sum(lines(e.get('new_string') or e.get('content') or e.get('new_source')) for e in edits),
                         'removed': sum(lines(e.get('old_string')) for e in edits)}
        elif name in ('Bash', 'PowerShell'):
            kinds = command_kinds(str(inp.get('command') or ''))
            if kinds and tid:
                self.pending[tid] = kinds
            if inp.get('run_in_background'):
                self.background.append((ts, tid))

    def result(self, x, ts, moved=False):
        """A tool result: counts error streaks and finishes tests, commits and pushes. A command in the
        background (moved: put there while it ran) has only started, and reports back later."""
        err = bool(x.get('is_error'))
        self.streak = self.streak + 1 if err else 0
        task = self.new_tasks.pop(x.get('tool_use_id'), None)
        if task:
            number = TASK_RE.search(str(x.get('content')))
            if err:
                self.todos = [t for t in self.todos if t is not task]
            elif number:
                if any(t['id'] == number.group(1) for t in self.todos):  # numbering began again: a new list
                    self.todos = [t for t in self.todos if not t['id']]
                task['id'] = number.group(1)
        tid = x.get('tool_use_id')
        if err or not (moved or any(b[1] == tid for b in self.background)):
            self.finish(tid, err, ts)

    def settle(self, tid, status, line):
        """A background command reported back: 'completed', 'failed', or stopped, which says nothing."""
        try:
            ts = parse_ts(json.loads(line).get('timestamp'))
        except (ValueError, AttributeError, RecursionError):
            ts = 0
        if status in (b'completed', b'failed'):
            self.finish(tid, status == b'failed', ts or self.mtime)
        else:
            self.pending.pop(tid, None)

    def finish(self, tid, err, ts):
        for kind in outcomes(self.pending.pop(tid, []), err):
            if kind in ('pass', 'fail'):
                self.test, self.test_time = kind, ts
            self.events.append((ts, kind))
        if len(self.events) > 400:
            self.events = self.events[-300:]

    @property
    def helper(self):
        return self.parent is not None

    def name(self):
        """'Opus 5.5' for a session, the helper type (like 'Explore') for a helper."""
        return (self.label or 'Helper') if self.helper else model_info(self.model)[0]

    def resume(self):
        """The command that opens this session again, for the shell of this computer."""
        sid = os.path.basename(self.path)[:-len('.jsonl')]
        if self.helper or not re.fullmatch(r'[0-9A-Za-z_-]+', sid):
            return ''
        if not self.cwd or not self.cwd.isprintable():
            return 'claude --resume ' + sid
        # single quotes keep every character as it is, in PowerShell and in the other shells
        quoted = self.cwd.replace("'", "''" if os.name == 'nt' else "'\\''")
        return f"cd '{quoted}'; claude --resume {sid}"

    def gone(self):
        """The SessionEnd hook said it ended, and nothing was written after that."""
        return bool(self.ended) and self.ended >= self.said - 2

    def failure(self):
        """'Hit the rate limit' while the latest turn stopped on an API error (the StopFailure hook)."""
        h = self.hook
        if h and h.get('event') == 'StopFailure' and h.get('time', 0) >= self.said - 2:
            return FAIL_WORDS.get(h.get('type'), 'API error')
        return ''

    def compacting(self):
        """The PreCompact hook ran and PostCompact has not yet: the conversation is being summed up."""
        h = self.hook
        return bool(h) and h.get('event') == 'PreCompact' and h.get('time', 0) >= self.said - 2 \
            and time.time() - h.get('time', 0) < COMPACT_SECS

    def resting(self):
        """The Stop note, while nothing was written after it; it says what still runs (Claude Code lists it)."""
        h = self.hook
        return h if h and h.get('event') == 'Stop' and h.get('time', 0) >= self.said - 2 else {}

    def jobs(self):
        """How many background commands and helpers run: exact after a finished turn with the hooks,
        otherwise the commands started in the last 15 minutes that have not reported back."""
        jobs = self.resting().get('jobs')
        return len(jobs) if jobs is not None else sum(1 for ts, _ in self.background if time.time() - ts < 900)

    def waiting_for(self):
        """'npm test and 2 more' when the turn is over but background work or a wake-up will go on with it."""
        note = self.resting()
        jobs, wakeups = note.get('jobs') or [], note.get('wakeups') or 0
        if jobs:
            return (jobs[0] or 'a task') + (f' and {len(jobs) - 1} more' if len(jobs) > 1 else '')
        return 'a scheduled wake-up' if wakeups else ''

    def context_text(self):
        # transcripts do not record the window size; the office hook does (Claude Code 2.1.345 or newer)
        if self.context and self.window >= self.context:
            return f'{short(self.context)} of {short(self.window)} tokens ({self.context * 100 // self.window}%)'
        return f'{short(self.context)} tokens' if self.context else ''

    def status(self):
        """(state, tool). state: off, thinking, working, waiting, done, error."""
        if self.fake:
            return self.fake
        now = time.time()
        age = now - self.mtime
        d = self.last
        if self.helper and self.tool_id and self.tool_id in self.done_ids:
            return 'done', ''
        if self.helper and self.stopped and self.stopped >= self.said - 2:  # the SubagentStop hook
            return 'done', ''
        if not d and self.woke and age < ACTIVE_SECS:  # just started, no message yet: awake, waiting for you
            return 'done', ''
        if not d or age > ACTIVE_SECS:
            return 'off', ''
        # the office hook knows for sure, as long as nothing was written after it
        h = self.hook
        if h and h.get('agent') and self.helper_mtime > h.get('time', 0) + 2:
            h = None  # a helper asked, and has gone on since
        if h and h.get('time', 0) >= self.said - 2:
            event, kind = h.get('event'), str(h.get('type') or '')
            if self.compacting():
                return 'thinking', ''
            if event == 'PermissionRequest' and now - h.get('time', 0) < ANSWER_SECS:
                return 'waiting', h.get('tool') or ''
            text = (str(h.get('type', '')) + ' ' + str(h.get('message', ''))).lower()
            if event == 'Notification' and (kind in ASK_NOTICES if kind else 'permission' in text):
                items = (d.get('message') or {}).get('content')
                tools = [x for x in (items if isinstance(items, list) else []) if x.get('type') == 'tool_use']
                return 'waiting', tools[-1].get('name', '') if tools else ''
            if event == 'StopFailure':  # rate limit, overloaded, signed out: it stopped and needs a look
                return ('error' if age < ACTIVE_SECS else 'off'), ''
            if event == 'SessionStart' and h.get('time', 0) >= self.said:  # nothing since: waiting for you
                return 'done', ''
            if event in ('Stop', 'Interrupt') or (event == 'PostCompact' and kind == 'manual') or (event == 'Notification' and ('waiting for your input' in text or 'idle' in text)):
                return ('background' if self.waiting_for() else 'done'), ''
        msg = d.get('message') or {}
        content = msg.get('content')
        if d['type'] == 'assistant':
            items = content if isinstance(content, list) else []
            tools = [x for x in items if x.get('type') == 'tool_use']
            if tools:
                name = tools[-1].get('name', '')
                if name in ASK_TOOLS:  # a question or a plan to approve: it needs you now
                    return 'waiting', name
                # waiting on its own helper is normal work, not waiting for you
                busy_helper = name in ('Agent', 'Task') or now - self.helper_mtime < 30
                # with the hooks installed a permission prompt is reported exactly, so a long step is just work;
                # a helper's long step is work too (a prompt it raises shows up on its main session)
                guess = (age > WAIT_SECS and not busy_helper and not self.helper
                         and not self.hook and not os.path.exists(HOOKS_MARKER))  # the plugin has no marker
                return ('waiting' if guess else 'working'), name
            if msg.get('stop_reason') == 'end_turn':
                return 'done', ''
            return ('thinking' if age < 180 else 'off'), ''
        if isinstance(content, str):
            text = content
        else:
            items = content if isinstance(content, list) else []
            if any(x.get('type') == 'tool_result' and x.get('is_error') for x in items):
                return ('error' if age < 120 else 'off'), ''
            text = ' '.join(x.get('text', '') for x in items if x.get('type') == 'text')
        if 'Request interrupted' in text:
            return 'done', ''
        return ('thinking' if age < 180 else 'off'), ''


def read_meta(s):
    """agent-<id>.meta.json next to a helper transcript holds its type, task and Agent call id."""
    meta = s.path[:-len('.jsonl')] + '.meta.json'
    try:
        with open(meta, encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return
    if not isinstance(d, dict):
        return
    d = {k: v for k, v in d.items() if isinstance(v, str)}
    s.label = d.get('agentType') or d.get('subagent_type') or d.get('type') or s.label
    s.desc = d.get('description') or s.desc
    s.tool_id = d.get('toolUseId') or s.tool_id


def parent_id(path):
    """The session a loose helper transcript belongs to, from the sessionId on its first lines."""
    try:
        with open(path, 'rb') as fh:
            head = fh.read(8192)
    except OSError:
        return ''
    m = re.search(rb'"sessionId"\s*:\s*"([0-9A-Za-z_-]+)"', head)
    return m.group(1).decode() if m else ''


class Tracker(threading.Thread):
    """Background thread: keeps the sessions up to date. Hold self.lock to read them."""

    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.sessions = {}
        self.snapshot = ([], None)  # (active Claudes: sessions then helpers, the newest session)
        self.ready = False
        # Folders hold months of old transcripts. Each second only the recent ones are looked at, and
        # folders whose own time changed (a file was added); every 10 seconds everything is listed again,
        # so an old session that is resumed still shows up.
        self.listing = {}    # folder -> (folder mtime, recent .jsonl paths)
        self.next_full = 0
        self.parents = {}    # loose helper transcript -> its session id

    def run(self):
        while True:
            try:
                self.scan()
            except Exception:
                log_error()
            self.ready = True
            time.sleep(1)

    def scan(self):
        now = time.time()
        apply_settings()
        try:
            folders = [d.path for d in os.scandir(PROJECTS) if d.is_dir()]
        except OSError:
            folders = []
        fresh = set()  # session transcripts changed in the last day and a half
        full = now >= self.next_full
        if full:
            self.next_full = now + 10
            self.listing = {k: v for k, v in self.listing.items() if k in folders}
        for folder in folders:
            try:
                stamp = os.stat(folder).st_mtime
                known = self.listing.get(folder)
                if full or not known or known[0] != stamp:
                    files = [(f.path, f.stat().st_mtime) for f in os.scandir(folder) if f.name.endswith('.jsonl')]
                else:
                    files = []
                    for path in known[1]:
                        try:
                            files.append((path, os.stat(path).st_mtime))
                        except OSError:
                            pass
            except OSError:
                continue
            recent = [path for path, mtime in files if now - mtime <= DAY]
            self.listing[folder] = (stamp, recent)
            loose = {}  # older Claude Code keeps helper transcripts (agent-*.jsonl) beside the sessions
            # those first, so they are known when their session's turn comes
            for path in sorted(recent, key=lambda p: not os.path.basename(p).startswith('agent-')):
                try:
                    fresh.add(path)
                    if os.path.basename(path).startswith('agent-'):
                        if path not in self.parents:
                            self.parents[path] = parent_id(path)
                        parent = self.parents[path]
                        if parent:
                            loose.setdefault(os.path.join(folder, parent + '.jsonl'), []).append(path)
                        continue
                    with self.lock:
                        s = self.sessions.get(path)
                        if not s:
                            s = self.sessions[path] = Session(path)
                        s.update()
                        if now - s.mtime < ACTIVE_SECS:
                            self.scan_helpers(s, now, loose.get(path, []))
                except Exception:
                    log_error()
        fresh |= self.read_hooks(now)
        with self.lock:
            # forget sessions not written for a day and a half (and their helpers), so a server left
            # running for weeks stays small
            gone = [p for p, s in self.sessions.items()
                    if (s.parent.path not in fresh if s.parent else p not in fresh) or now - s.mtime > DAY]
            for p in gone:
                del self.sessions[p]
            self.parents = {p: v for p, v in self.parents.items() if p in fresh}
            mains = sorted((s for s in self.sessions.values() if not s.helper), key=lambda s: -s.mtime)
            active = [s for s in mains if now - s.mtime < ACTIVE_SECS and not s.gone()][:MAX_PETS]
            helpers = []
            for s in self.sessions.values():
                if s.helper and s.parent in active:
                    # a helper stays while it works, and a few seconds after it finishes
                    if s.status()[0] == 'done':
                        s.done_at = getattr(s, 'done_at', 0) or (now if now - s.mtime < 60 else 1)
                        if now - s.done_at < 15:
                            helpers.append(s)
                    else:
                        s.done_at = 0  # it works, maybe again
                        if now - s.mtime < 300:
                            helpers.append(s)
            helpers.sort(key=lambda s: s.started)
            self.snapshot = (active + helpers[:MAX_HELPERS], mains[0] if mains else None)

    def read_hooks(self, now):
        """Notes from the office hook: one small file per session and one per helper; day-old ones
        are tidied away. Returns the transcripts a SessionStart note keeps in the room, even before
        Claude Code has written to them."""
        keep = set()
        try:
            files = [f for f in os.scandir(HOOKS_DIR) if f.name.endswith('.json')]
        except OSError:
            return keep
        key = lambda p: os.path.normcase(os.path.abspath(os.path.expanduser(str(p or ''))))
        with self.lock:
            by_path = {key(p): s for p, s in self.sessions.items()}
        for f in files:
            try:
                if now - f.stat().st_mtime > DAY:
                    os.remove(f.path)
                    continue
                note = hook_note(f.path)
            except (OSError, ValueError, RecursionError):
                continue
            if not note:
                continue
            event, at = note.get('event'), note.get('time', 0)
            if event in ('SubagentStart', 'SubagentStop'):
                # a helper's transcript sits in the session's folder: <session>/subagents/agent-<id>.jsonl
                path = note.get('agent_transcript') or os.path.join(
                    str(note.get('transcript') or '')[:-len('.jsonl')], 'subagents',
                    'agent-' + str(note.get('agent_id') or '') + '.jsonl')
                s = by_path.get(key(path))
                if s and s.helper:
                    with self.lock:
                        if note.get('agent_type') and not s.label:
                            s.label = note['agent_type']
                        if event == 'SubagentStop':
                            s.stopped = max(s.stopped, at)
                        elif at > s.stopped:  # started again (a resumed helper)
                            s.stopped = 0
                continue
            path = str(note.get('transcript') or '')
            s = by_path.get(key(path))
            if not s and event == 'SessionStart' and path.endswith('.jsonl') and now - at < ACTIVE_SECS:
                # a new session comes in through the portal straight away, before its first message
                with self.lock:
                    s = self.sessions.setdefault(path, Session(path))
                by_path[key(path)] = s
            if not s:
                continue
            if event == 'PostModelSwitch':
                with self.lock:  # its Claude changes colour now, not at the next reply
                    if at > s.switched and at >= s.said - 2 and note.get('model'):
                        s.model, s.switched, s.window = note['model'], at, 0
                continue
            with self.lock:
                s.hook = note
                window = note.get('window')
                if isinstance(window, int) and window > 0 and not note.get('agent') and at > s.switched:
                    s.window = window
                if event == 'SessionStart' and at > s.woke:
                    s.woke, s.ended = at, 0
                    s.mtime = max(s.mtime, at)
                    s.model = s.model or note.get('model') or ''
                elif event == 'SessionEnd':
                    s.ended = at
            if s.woke and now - s.woke < ACTIVE_SECS:
                keep.add(s.path)
        return keep

    def scan_helpers(self, main, now, loose=()):
        """Subagent transcripts live in a folder named after the session (older versions: beside it)."""
        folder = main.path[:-len('.jsonl')]
        found = list(loose)
        for root, _, names in os.walk(folder):
            for n in names:
                if n.endswith('.jsonl'):
                    found.append(os.path.join(root, n))
        if not found:
            return
        new = False
        for p in found:
            s = self.sessions.get(p)
            if not s:
                try:
                    if now - os.stat(p).st_mtime > DAY:
                        continue
                except OSError:
                    continue
                s = self.sessions[p] = Session(p, main)
                new = True
                read_meta(s)
            s.update()
            main.helper_mtime = max(main.helper_mtime, s.mtime)
        if new or any(not self.sessions[p].label for p in found if p in self.sessions):
            # without a meta file, match helpers to the session's Agent calls in the order they started
            mine = sorted((s for s in self.sessions.values() if s.parent is main and s.started),
                          key=lambda s: s.started)
            for s, (_, desc, kind, tid) in zip(mine, main.agents):
                s.desc = s.desc or desc
                s.tool_id = s.tool_id or tid
                s.label = s.label or kind or 'Helper'
            for s in mine:
                s.label = s.label or 'Helper'


_logged = ''


def log_error():
    """Keeps the last error in office-error.log, so a problem can be found without stopping the office.
    The same error can come back every second, so it is only written when it is a different one."""
    global _logged
    text = traceback.format_exc()
    if text == _logged:
        return
    _logged = text
    try:
        with open(ERROR_LOG, 'w', encoding='utf-8') as fh:
            fh.write(datetime.now().isoformat() + '\n' + text)
    except OSError:
        pass
