"""Positive grammar only. Unknown commands never reach the approver."""
import sys, socket, json, re


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate')
    return obj


def check():
    raw=sys.stdin.buffer.read(65537)
    if len(raw)>65536: return False
    data = json.loads(raw, object_pairs_hook=unique)
    if len(sys.argv)==4:
        from pathlib import Path
        root=Path(sys.argv[3]).resolve(strict=True)
        tool=data['tool_name']; args=data['tool_input']
        if tool not in ('Read','Write','Edit','Glob','Grep'):return False
        raw=args.get('path','.') if tool in ('Glob','Grep') else args['file_path']
        if not isinstance(raw,str) or not raw or raw.startswith('~'):return False
        if tool=='Glob' and ('..' in args['pattern'] or args['pattern'].startswith(('/','~'))):return False
        target=(root/raw).resolve()
        if not target.is_relative_to(root) or any(p.startswith('.') for p in target.relative_to(root).parts):
            return False
        if '.hermes' in target.parts or target.name in ('routes.json','routes.claude-backup.json','relay.env','state.db','state.db-wal','state.db-shm','history.sqlite3','history.sqlite3-wal','history.sqlite3-shm','poll.lock','approval.sock','bridge.sock','rollback.log') or target.name.endswith('.env'):
            return False
        if ('login' in target.parts or 'quota' in target.parts) and 'data' in target.parts:
            return False
        if tool in ('Glob','Grep') and (target == root or target.name == 'data' or ('data' in target.parts and 'work' not in target.parts)):
            return False
        if tool in ('Write','Edit'):
            rel_parts=target.relative_to(root).parts
            room_ok = False
            if 'work' in rel_parts and re.fullmatch(r'-?[0-9]+:[0-9]+',sys.argv[2]):
                widx = rel_parts.index('work')
                if widx + 1 < len(rel_parts) and rel_parts[widx + 1].startswith(sys.argv[2] + ':'):
                    room_ok = True
            if not room_ok:
                if not re.fullmatch(r'-?[0-9]+:[0-9]+',sys.argv[2]):return False
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(615)
                    client.connect(sys.argv[1])
                    client.sendall(json.dumps([sys.argv[2],f'{tool} {target}']).encode()+b'\n')
                    return client.recv(2)==b'1'
        return True
    if data.get('tool_name','Bash') != 'Bash' or len(sys.argv)!=3:
        return False
    cmd = data['tool_input']['command']
    if type(cmd) is not str or not cmd.strip() or not re.fullmatch(r'-?[0-9]+:[0-9]+',sys.argv[2]):
        return False
    if cmd in ('pwd','/usr/bin/pwd','ls','ls -l','ls -la','whoami','date','uname -a','git status'):
        return True
    if '.hermes' in cmd or any(x in cmd for x in ('routes.json','relay.env','state.db','history.sqlite3','approval.sock','bridge.sock','.credentials.json','TELEGRAM_BOT_TOKEN','GMAIL_REFRESH_TOKEN','GMAIL_ACCESS_TOKEN','NOTION_TOKEN','GEMINI_API_KEY')):
        return False
    if re.search(r'(?:^|[;&|]\s*)(?:rm\s+-[a-z]*r[a-z]*f\s+/(?:\s|$)|mkfs\b|dd\s+if=|systemctl\s+(?:--user\s+)?(?:stop|disable|mask|restart)\s+taemong-relay)', cmd):
        return False
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(615)
        client.connect(sys.argv[1])
        client.sendall(json.dumps([sys.argv[2],cmd]).encode()+b'\n')
        return client.recv(2)==b'1'


if __name__=='__main__':
    try:
        permitted = check()
    except BaseException:
        permitted = False
    if not permitted:
        print(json.dumps({'hookSpecificOutput':{'hookEventName':'PreToolUse',
              'permissionDecision':'deny','permissionDecisionReason':'Relay approval denied or unavailable. Do not retry.'}}))