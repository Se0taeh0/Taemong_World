"""Track restart notices separately from model replies."""
import json
import time
import re
import math

def notify(r,tg,interrupted=False):
    key = 'interrupted_notify' if interrupted else 'restart_notify'
    raw = r.kv_get(key)
    if not raw:
        return 0
    try:
        data = json.loads(raw)
        if interrupted:
            items = data
        else:
            items = [{'room':room,'ts':data.get('ts',0)} for room in
                     (data.get('rooms') or [data.get('room')])]
        grouped = {}
        for item in items:
            if not isinstance(item,dict) or not isinstance(item.get('room'),str):
                continue
            if not re.fullmatch(r'-?[0-9]{1,19}:[0-9]{1,19}',item['room']):
                continue
            try:
                age = time.time()-float(item.get('ts') or 0)
            except (ValueError, TypeError, OverflowError):
                continue
            if not math.isfinite(age) or age > (600 if interrupted else 1800):
                continue
            if interrupted and item.get('n') is None:
                continue
            grouped.setdefault(item['room'],[]).append(item)
    except (ValueError,TypeError,AttributeError):
        return 0
    pending = []
    sent = 0
    for room,entries in grouped.items():
        try:
            chat,topic = map(int,room.split(':'))
            if str(chat)==r.LIB or str(chat) not in r.ALLOWED_CHATS | {r.OWNER}:
                continue
            text = '✅ 서비스 재시작 완료'
            if interrupted:
                tags = ', '.join(dict.fromkeys('#'+str(e['n']) for e in entries))
                text = f'⚠️ 서비스 재시작/강제 중단으로 {tags} 작업이 중간에 끊겼어. 이어서 진행할지 알려줘.'
            result = tg.call('sendMessage',chat_id=chat,message_thread_id=topic or None,text=text,_to=8)
            if result.get('ok') is not True:
                pending.extend(entries)
                continue
            sent += 1
            try:
                r.store.record(r.DATA,r.scope(room),'assistant',text.removeprefix('✅ ')+('.' if not interrupted else ''))
            except Exception as exc:
                r.log.warning('notice history %s',type(exc).__name__)
        except Exception as exc:
            pending.extend(entries)
            r.log.warning('notification failed %s',type(exc).__name__)
    value = ''
    if pending:
        if interrupted:
            value = json.dumps(pending)
        else:
            rooms = list(dict.fromkeys(e['room'] for e in pending))
            value = json.dumps(dict(data,rooms=rooms,room=rooms[0]))
    with r._db_lock,r.DB:
        r.DB.execute('update kv set v=? where k=? and v=?',(value,key,raw))
    return sent


def resume_read_only(r):
    """Replay one interrupted first turn only when it could not have changed files."""
    db = r.DB
    for (marker,) in db.execute("select k from kv where k glob 'readonly-turn:*'").fetchall():
        suffix = marker.partition(':')[2]
        if not re.fullmatch(r'-?[0-9]{1,19}',suffix) or not -(2**63) <= int(suffix) < 2**63:
            db.execute('delete from kv where k=?',(marker,))
            continue
        uid = int(suffix)
        row = db.execute("""select t.room,t.n,t.mode from tasks t join inbound i on i.id=t.uid
                          where i.id=? and t.state='running' and i.state='effect'
                          and i.tries=1 and i.payload is not null""",(uid,)).fetchone()
        if row:
            scope,n,mode = row
            current = db.execute('select v from kv where k=?',('mode:'+scope,)).fetchone()
            cur_mode = current[0] if current else 'research'
            if cur_mode == mode and mode in ('chat','design','research'):
                r.control.event((scope,n),'queued')
                db.execute("update inbound set state='queued' where id=?",(uid,))
        db.execute('delete from kv where k=?',(marker,))
