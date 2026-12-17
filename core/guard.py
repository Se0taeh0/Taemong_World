"""Positive grammar only. Unknown commands never reach the approver."""
import sys, socket, json, re


_SENSITIVE_NAMES = frozenset({
    'routes.json', 'routes.claude-backup.json',
    'relay.env', 'dashboard.env', 'telethon.env',
    'telethon_readonly.session',
    'state.db', 'state.db-wal', 'state.db-shm',
    'history.sqlite3', 'history.sqlite3-wal', 'history.sqlite3-shm',
    'poll.lock', 'approval.sock', 'bridge.sock', 'browser.sock',
    'rollback.log', '.credentials.json',
})
_SENSITIVE_DOT_DIRS = frozenset({'.ssh', '.gnupg', '.aws', '.config', '.hermes'})
_SENSITIVE_DATA_CHILDREN = frozenset({'login', 'quota', 'relay.log', 'cron', 'inbox', 'development', 'assets'})

_BASH_DENY_SUBSTRS = (
    '.hermes', '.ssh', '.gnupg', '.aws',
    'relay.env', 'dashboard.env', 'telethon.env', 'telethon_readonly.session',
    'state.db', 'history.sqlite3',
    'approval.sock', 'bridge.sock', 'browser.sock',
    'data/login', 'data/quota', 'data/relay.log', 'data/cron', 'data/assets', 'data/inbox',
    '.credentials.json',
    'TELEGRAM_BOT_TOKEN', 'DASHBOARD_TOKEN',
    'GMAIL_REFRESH_TOKEN', 'GMAIL_ACCESS_TOKEN', 'GMAIL_CLIENT_SECRET',
    'NOTION_TOKEN', 'GEMINI_API_KEY',
    'id_rsa', 'id_ed25519',
)

_BASH_DENY_PATTERNS = (
    re.compile(r'(?:^|[\s/])routes(?:\S*\.json|[*?\[]\S*|\*)'),
    re.compile(r'(?:^|[\s/])(?:\S*\.env|\.env\S*)(?:\s|$|[;|&)`])'),
    re.compile(r'(?:^|[\s/])\S*\.(?:sock|sqlite\S*|db(?:-[\w-]+|\.\S*)?|pem|key)(?:\s|$|[;|&)`])'),
    re.compile(r'(?:^|[\s/])data/(?!work/)[^\s]*[*?\[]'),
)

_BASH_DESTRUCTIVE_RE = re.compile(
    r'(?:^|[;&|\n`]|\$\()\s*(?:'
    r'rm\s+(?:-[a-zA-Z]*[rR][a-zA-Z]*[fF]|-[a-zA-Z]*[fF][a-zA-Z]*[rR]|-r\s+-f|-f\s+-r)\s+(?:--\S+\s+)*/(?:\s|$|[;&|)])|'
    r'mkfs\b|'
    r'dd\s+if=|'
    r'systemctl\s+(?:--user\s+)?(?:stop|disable|mask|restart)\s+(?:--\s+)?taemong-'
    r')'
)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate')
    return obj


def _prompt(sock_path, room, payload):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(615)
        client.connect(sock_path)
        client.sendall(json.dumps([room, payload]).encode() + b'\n')
        return client.recv(2) == b'1'


def _is_sensitive_target(target, rel_parts):
    if any(p.startswith('.') for p in rel_parts):
        return True
    if any(p in _SENSITIVE_DOT_DIRS for p in target.parts):
        return True
    name = target.name
    if name in _SENSITIVE_NAMES:
        return True
    if name.endswith(('.env', '.pem', '.key', '.sock')):
        return True
    if name.startswith(('id_rsa', 'id_ed25519')):
        return True
    if '.sqlite' in name or re.search(r'\.db(?:$|[._-])', name):
        return True
    tparts = target.parts
    for i, part in enumerate(tparts):
        if part == 'data' and i + 1 < len(tparts) and tparts[i + 1] in _SENSITIVE_DATA_CHILDREN:
            return True
    return False


def check():
    raw = sys.stdin.buffer.read(65537)
    if len(raw) > 65536:
        return False
    data = json.loads(raw, object_pairs_hook=unique)
    if len(sys.argv) == 4:
        from pathlib import Path
        room = sys.argv[2]
        if not re.fullmatch(r'-?[0-9]+:[0-9]+', room):
            return False
        root = Path(sys.argv[3]).resolve(strict=True)
        base = Path(__file__).resolve().parent.parent
        tool = data['tool_name']
        args = data['tool_input']
        if tool not in ('Read', 'Write', 'Edit', 'Glob', 'Grep'):
            return False
        raw_path = args.get('path', '.') if tool in ('Glob', 'Grep') else args['file_path']
        if not isinstance(raw_path, str) or not raw_path or raw_path.startswith('~'):
            return False
        if tool == 'Glob':
            pat = args['pattern']
            if not isinstance(pat, str) or '..' in pat or pat.startswith(('/', '~')) or any(x in pat for x in ('.hermes', '.ssh', '.gnupg', '.aws', '.config', '.env')):
                return False
        target = (root / raw_path).resolve()
        if not target.is_relative_to(root):
            return False
        rel_parts = target.relative_to(root).parts
        if _is_sensitive_target(target, rel_parts):
            return False

        scope_pat = re.compile(re.escape(room) + r':(?:owner-[0-9]+|shared)')
        tparts = target.parts
        for i in range(len(tparts) - 1):
            if tparts[i] == 'data' and tparts[i + 1] == 'work':
                if i + 2 >= len(tparts) or not scope_pat.fullmatch(tparts[i + 2]):
                    return False

        if tool in ('Glob', 'Grep') and (target == root or target.name == 'data' or ('data' in target.parts and 'work' not in target.parts)):
            return False

        in_room_work = False
        if 'work' in rel_parts:
            widx = rel_parts.index('work')
            if widx >= 1 and rel_parts[widx - 1] == 'data' and widx + 1 < len(rel_parts) and scope_pat.fullmatch(rel_parts[widx + 1]):
                in_room_work = True
        if not in_room_work:
            rparts = root.parts
            if len(rparts) >= 3 and rparts[-3] == 'data' and rparts[-2] == 'work' and scope_pat.fullmatch(rparts[-1]):
                in_room_work = True

        in_base_safe = False
        if target.is_relative_to(base):
            base_rel = target.relative_to(base).parts
            if base_rel and 'data' not in base_rel and not any(p.startswith('.') for p in base_rel):
                in_base_safe = True

        if tool in ('Write', 'Edit'):
            if in_room_work:
                return True
            return _prompt(sys.argv[1], room, f'{tool} {target}')

        if in_room_work or in_base_safe:
            return True
        return _prompt(sys.argv[1], room, f'{tool} {target}')

    if data.get('tool_name', 'Bash') != 'Bash' or len(sys.argv) != 3:
        return False
    cmd = data['tool_input']['command']
    if type(cmd) is not str or not cmd.strip() or not re.fullmatch(r'-?[0-9]+:[0-9]+', sys.argv[2]):
        return False
    if cmd in ('pwd', '/usr/bin/pwd', 'ls', 'ls -l', 'ls -la', 'whoami', 'date', 'uname -a', 'git status'):
        return True
    dequoted = re.sub(r"""['"\\]""", '', cmd)
    for variant in (cmd, dequoted):
        if any(x in variant for x in _BASH_DENY_SUBSTRS):
            return False
        if any(pat.search(variant) for pat in _BASH_DENY_PATTERNS):
            return False
        if _BASH_DESTRUCTIVE_RE.search(variant):
            return False
    return _prompt(sys.argv[1], sys.argv[2], cmd)


if __name__ == '__main__':
    try:
        permitted = check()
    except BaseException:
        permitted = False
    if not permitted:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
              'permissionDecision': 'deny', 'permissionDecisionReason': 'Taemong World approval denied or unavailable. Do not retry.'}}))