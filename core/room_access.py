"""Explicit owner grants for human guests. Never promote a guest to owner."""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

CAPS={'읽기':1,'파일읽기':1,'파일조회':1,'쓰기':3,'파일수정':3,'파일편집':3,
      '실행':4,'코드실행':4,'파이썬실행':4,'설정':8,'방설정':8,'개발':7,'관리자':15}
GRANT=re.compile(r'(읽기|파일읽기|파일조회|쓰기|파일수정|파일편집|실행|코드실행|파이썬실행|설정|방설정|개발|관리자)(?:자)?(?:권한)?(?:을|만)?(줘|주세요|주자|부여|부여해|부여해줘|허용해|추가|추가해줘|로변경|로바꿔|회수|회수해|회수해줘|취소|취소해|빼|빼줘)')
RESET={'권한회수','권한회수해','권한회수해줘','모든권한회수','권한취소','권한취소해','권한없애줘','권한다빼','일반으로변경','일반으로바꿔','일반권한줘'}
STATUS={'권한확인','권한조회','권한보여줘','무슨권한이야','내권한','권한'}
RUNNER=Path(__file__).with_name('room_python.py')

def parse(text):
    s=re.sub(r'^(?:태몽(?:아|이)?[ ,!]*)?', '',text.strip())
    if '\n' in s or '?' in s or '？' in s:return
    s=re.sub(r' +','',s).rstrip('.!')
    s=s.replace('권한을','권한').replace('부여해라','부여해').replace('회수해라','회수해').replace('권한주라','권한줘')
    s=re.sub(r'^(?:이방에서만|이방에서|이방|이주제방에서)?(?:이사람|얘|이친구|이분|이손님|이사용자)?(?:한테|에게|은|는)?','',s)
    if s in {'권한줘','권한부여해','권한부여','권한부여해줘'}:return ('help',0)
    if s in RESET:return ('set',0)
    if s in STATUS:return ('show',0)
    for phrase,role in [('파일읽고쓰기','쓰기'),('파일읽기쓰기','쓰기'),('파일읽기와쓰기','쓰기'),
                        ('파일수정과코드실행','개발'),('파일쓰기와실행','개발'),('개발자','개발')]:
        s=s.replace(phrase,role)
    m=GRANT.fullmatch(s)
    if m:
        action=m[2]
        return ('remove' if action.startswith(('회수','취소','빼')) else
                'add' if action.startswith('추가') else 'set', CAPS[m[1]])

def key(room,uid):
    return 'guest-grant:'+room+':'+hashlib.sha256(str(uid).encode()).hexdigest()

def describe(mask):
    return '일반 대화·검색'+''.join(' · '+label for bit,label in
        [(1,'파일 읽기'),(2,'파일 쓰기'),(4,'파이썬 실행'),(8,'손님 응답 설정')] if mask&bit)

def run_python(source):
    with tempfile.TemporaryFile() as output:
        try:
            result=subprocess.run(['/usr/bin/python3','-I','-S','-B',str(RUNNER)],
                input=source.encode(),stdout=output,stderr=subprocess.DEVNULL,
                env={},cwd='/',timeout=4,close_fds=True)
        except subprocess.TimeoutExpired:
            return '실행 시간 초과'
        if result.returncode:return '격리 실행 실패 또는 자원 제한 초과'
        output.seek(0)
        return output.read(3200).decode(errors='replace').strip() or '출력 없이 실행 완료'

def action(r,room,uid,cmd,owner=False):
    mask=15 if owner else int(r.kv_get(key(room,uid),'0'))
    if cmd.replace(' ','') in STATUS:return describe(mask)
    head,_,body=cmd.partition('\n')
    op,_,name=head.strip().partition(' ')
    name=name.strip()
    bit={'목록':1,'읽기':1,'쓰기':2,'실행':4,'답변설정':8}.get(op)
    if not bit:return
    if not mask&bit:return '이 방에서 해당 권한이 없어.'
    if op=='답변설정':
        if name not in ('짧게','자세히','기본'):return '짧게, 자세히, 기본 중 하나를 골라줘.'
        r.kv_set('guest-style:'+room,name)
        return '이 방 손님 답변 설정을 바꿨어. '+name
    # This namespace contains only guest-created text, never host paths.
    bucket='guest-docs:'+room
    docs=json.loads(r.kv_get(bucket,'{}'))
    if op=='목록':return '\n'.join(sorted(docs)) or '공유 파일이 없어.'
    if not re.fullmatch(r'[가-힣a-zA-Z0-9_-]{1,64}\.(?:txt|md|py|csv|json|js)',name):
        return '공유 파일명에 txt, md, py, csv, json, js 확장자를 붙여줘.'
    if op=='쓰기':
        if not body or len(body)>3500 or (name not in docs and len(docs)>=50):
            return '파일은 1~3,500자, 방당 최대 50개야.'
        if r.SECRET.search(body) or r.redact_chat(body)!=body:return '민감정보가 포함된 내용은 저장할 수 없어.'
        docs[name]=body
        r.kv_set(bucket,json.dumps(docs,ensure_ascii=False))
        return name+' 저장 완료'
    if name not in docs:return '공유 파일이 없어.'
    if op=='읽기':return docs[name]
    if not name.endswith('.py'):return '실행은 .py 파일만 가능해.'
    return run_python(docs[name])

def handle(r,msg,room):
    sender=msg.get('from') or {}
    uid=sender.get('id')
    if (str(msg['chat']['id'])!=r.LIB or type(uid)!=int or uid<=0 or sender.get('is_bot')
        or any(k in msg for k in ('sender_chat','forward_origin','forward_date','via_bot','_edited','edit_date','forward_from','external_reply','quote'))):
        return
    text=msg.get('text','').strip()
    if not text:return
    if r.BOT:text=re.sub(r'^@'+re.escape(r.BOT)+r'\s+','',text,flags=re.I)
    owner=str(uid)==r.OWNER
    request=parse(text)
    if owner and request:
        q=msg.get('reply_to_message') or {}
        user=q.get('from') or {}
        target=user.get('id')
        if (type(target)!=int or target<=0 or str(target)==r.OWNER or user.get('is_bot')
            or q.get('sender_chat') or q.get('forward_origin') or q.get('forward_date')
            or (q.get('chat') or {}).get('id',msg['chat']['id'])!=msg['chat']['id']
            or q.get('message_thread_id',msg.get('message_thread_id'))!=msg.get('message_thread_id')):
            return '이 방에서 권한을 줄 사람의 원본 메시지에 답장해줘.'
        k=key(room,target)
        op,bits=request
        if op=='help':return '읽기, 쓰기, 실행, 개발, 설정, 관리자 중 어떤 권한을 줄까?'
        mask=int(r.kv_get(k,'0'))
        if op!='show':
            if op=='set':mask=bits
            elif op=='add':mask|=bits
            else:
                mask &= ~(2 if bits==3 else bits)
                if not mask&1:mask &= ~2
            r.kv_set(k,mask)
            if int(r.kv_get(k,'0'))!=mask:raise RuntimeError('grant persistence failed')
        return '답장 대상의 이 방 권한 · '+describe(mask)
    if not text.startswith('태몽'):return
    cmd=re.sub(r'^태몽(?:아|이)?[ ,!]+','',text)
    if request and request[0]!='show':return '권한 변경은 소유자만 가능해.'
    return action(r,room,uid,cmd,owner=owner)
