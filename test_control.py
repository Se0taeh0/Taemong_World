import sys, threading, time, unittest, os, subprocess, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_phase2 import Telegram,r,root,tmp

def msg(text,n=301,uid=1):
    return {'chat':{'id':-2},'message_id':10,'message_thread_id':n,'is_topic_message':True,'from':{'id':uid},'text':text}

class Tests(unittest.TestCase):
    def setUp(self):
        self.t=Telegram()
    def send(self,*args):r.handle(self.t,msg(*args))
    def test_fast(self):
        with r.room_lock('-2:301'):
            t=threading.Thread(target=self.send,args=('/stop',),daemon=True);t.start();t.join(.4)
            self.assertFalse(t.is_alive(),'stop blocked behind room worker')
        self.assertTrue(self.t.events)

    def states(self,n):
        with r._db_lock:return [x for x, in r.DB.execute('select event from journal where room=? order by rowid',(r.scope(f'-2:{n}'),))]
    def test_lane(self):
        r.enqueue([dict(update_id=i,message=msg(s,302)) for i,s in enumerate(['a','b','/cancel 2','/jobs'],int(r.kv_get('offset',100)))])
        with r.room_lock('-2:302'):
            self.assertTrue(r.dispatch_one(self.t,2));self.assertTrue(r.dispatch_one(self.t,2))
        self.assertIn('#2 대기→취소',str(self.t.events));self.assertIn('#1 대기',str(self.t.events))
        self.send('/cancel 1',302);self.assertFalse(r.dispatch_one(self.t))
    def test_recovery(self):
        with r._db_lock,r.DB:
            for state in ('running','approval','executing'):
                key=r.control.register('-2:303',None);r.control.event(key,state)
        r.recover_inbound();self.send('/status',303)
        self.assertIn('복구필요 2',str(self.t.events));self.assertIn('승인대기→취소',str(self.t.events))
        self.send('/mode 설계',303);self.send('/jobs',303);self.assertIn('#4',str(self.t.events))
    def test_steer(self):self.steer(304,False)
    def test_uncertain(self):self.steer(305,True)
    def steer(self,n,unknown):
        started=threading.Event();calls=[]
        def model(room,prompt,*args):
            calls.append(prompt)
            if len(calls)==1:
                started.set();j=r.control.current();j.stop.wait(2)
                if unknown:raise subprocess.TimeoutExpired('fake',1)
                raise r.control.Halt()
            return 'corrected'
        with patch.object(r,'run_claude',model),patch.object(r,'run_codex',model):
            t=threading.Thread(target=self.send,args=('original',n));t.start();self.assertTrue(started.wait(1))
            self.send('/stop',n,8);self.send('/stop',999);self.send('/stop 7',n);self.assertTrue(t.is_alive())
            self.send('/steer 1 new-instruction',n);t.join(2);self.assertFalse(t.is_alive())
        self.assertEqual(len(calls),1 if unknown else 2)
        if not unknown:self.assertIn('new-instruction',calls[-1])
        self.assertEqual(self.states(n)[-1],'unknown' if unknown else 'success')
    def test_child(self):
        j=r.control.Job(('fixture',1));done=[];marker=root/'start'
        def run():
            try:r.control.child(j,['/usr/bin/python3','-I','-B','-c',f'import time;open({str(marker)!r},"w").close();time.sleep(4)'],input='x',capture_output=True,text=True,timeout=5)
            except r.control.Halt:done.append(True)
        t=threading.Thread(target=run);t.start()
        for _ in range(80):
            if marker.exists():break
            time.sleep(.01)
        self.assertTrue(marker.exists());j.stop.set();t.join(1);self.assertEqual(done,[True])
    def dev(self,n):
        self.send('/mode 개발',n);return root/'development'/r.scope(f'-2:{n}')/'a.py'
    def write(self,n,body,cancel=False):
        self.t=Telegram();t=threading.Thread(target=self.send,args=('/write a.py '+body,n),daemon=True);t.start();self.assertTrue(self.t.ready.wait(1))
        data=self.t.data();self.assertIn('권한',self.t.click(data,chat=-2,tid=n,uid=8))
        if cancel:self.send('/cancel',n)
        else:self.t.click(data,chat=-2,tid=n)
        t.join(1);self.assertFalse(t.is_alive());self.assertIn('권한',self.t.click(data,chat=-2,tid=n))
    def test_cancel(self):
        p=self.dev(306);self.write(306,'abc',True);self.assertFalse(p.exists());self.assertEqual(self.states(306)[-1],'cancelled')
    def test_restore(self):
        p=self.dev(307);self.write(307,'old');self.write(307,'hidden')
        self.assertEqual(self.states(307)[-4:],['approval','approved','executing','success'])
        self.t.events.clear();self.send('/diff 3',307);self.send('/rollback 3',307)
        code=self.t.events[-1][1]['text'].splitlines()[-1];self.assertNotIn('hidden',str(self.t.events));self.assertIn('confirm',code)
        self.send(code,307,8);self.assertEqual(p.read_text(),'hidden');self.send(code,307);self.assertEqual(p.read_text(),'old')
        self.send(code,307);self.assertEqual(self.states(307)[-1],'failed')
    def test_drift(self):
        p=self.dev(308);self.write(308,'new');self.send('/rollback 2',308);code=self.t.events[-1][1]['text'].splitlines()[-1]
        p.write_text('changed');self.send(code,308);self.assertEqual(p.read_text(),'changed');self.assertEqual(self.states(308)[-1],'failed')
    def test_links(self):
        p=self.dev(309);self.send('/write ../a.py x',309);self.assertEqual(self.states(309)[-1],'failed')
        other=root/'unrelated';other.write_text('keep');p.symlink_to(other);self.send('/write a.py test',309);self.assertEqual(self.states(309)[-1],'failed');self.assertEqual(other.read_text(),'keep')
    def test_policy(self):
        def fake_codex(cmd,**kw):
            self.assertIn('--sandbox',cmd);self.assertEqual(cmd[cmd.index('--sandbox')+1],'read-only')
            self.assertIn('features.shell_tool=false',cmd);self.assertIn('web_search="disabled"',cmd)
            Path(cmd[cmd.index('-o')+1]).write_text('safe-codex')
            return subprocess.CompletedProcess(cmd,0,json.dumps({'type':'turn.completed'}))
        with patch.object(r.control,'managed',True),patch.object(r.subprocess,'Popen') as pop,patch.object(r.control,'run',side_effect=fake_codex):
            for mode in ('조사','설계','검증'):
                self.send('/mode '+mode,310);self.send('/write a.py x',310);self.assertEqual(self.states(310)[-1],'failed')
            self.assertEqual(r.run_codex('-2:310','x',{'model':'gpt-5'},''),'safe-codex')
            self.send('/deploy abc',310);self.assertEqual(self.states(310)[-1],'failed');pop.assert_not_called()
    def test_live_lane_child(self):
        marker=root/'lane_start';other=root/'lane_other'
        def model(room,prompt,*args):
            path=marker if room=='-2:312' else other
            return r.control.run(['/usr/bin/python3','-I','-B','-c',f'import time;open({str(path)!r},"w").close();time.sleep(3 if {path==marker} else .6);print("ok")'],input=prompt,capture_output=True,text=True,timeout=5).stdout
        with patch.object(r.control,'managed',True),patch.object(r,'run_claude',model),patch.object(r,'run_codex',model):
            r.enqueue([dict(update_id=i,message=msg('text',n)) for i,n in ((200,312),(201,313))])
            threads=[threading.Thread(target=r.dispatch_one,args=(self.t,)) for _ in range(2)]
            for t in threads:t.start()
            for _ in range(100):
                if marker.exists() and other.exists():break
                time.sleep(.01)
            self.assertTrue(marker.exists() and other.exists())
            r.enqueue([dict(update_id=202,message=msg('/stop 1',312))]);self.assertTrue(r.dispatch_one(self.t,2))
            for t in threads:t.join(1.5)
            self.assertEqual(self.states(312)[-1],'cancelled');self.assertEqual(self.states(313)[-1],'success')
    def test_secret(self):
        self.send('password=hiddenXYZ',311);self.send('/jobs',311);self.assertNotIn('hiddenXYZ',str(self.t.events)+str(list(r.DB.execute('select * from journal'))))

if __name__=='__main__':unittest.main()
