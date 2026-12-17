import _paths
import datetime as dt
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from test_phase2 import r, Telegram
from test_control import msg
import usage_week as w


def ref():
    return dict(days={'2026-12-%02d' % n: [1, 100, 25] for n in range(8,15)}, whole=[5,500])


class Study(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        w.configure(self.db,dt.date(2026,12,18),ref())

    def test_kst_edges_and_baseline(self):
        self.db.executescript('''
        create table sessions(id text,source text);
        create table session_model_usage(session_id,task,api_call_count,first_seen,last_seen,
            input_tokens,output_tokens,cache_read_tokens,cache_write_tokens);
        create table messages(session_id,role,timestamp,observed,_compressed_summary,platform_message_id);
        insert into sessions values ('x','telegram'),('y','telegram'),('z','cron');
        ''')
        a=dt.datetime(2026,12,8,tzinfo=r.KST).timestamp()
        for sid, task, t in [('x','',a-10),('y','',a),('y','compression',a),('z','',a)]:
            self.db.execute('insert into session_model_usage values(?,?,2,?,?,10,10,60,20)',(sid,task,t,a+10))
            self.db.executemany('insert into messages values(?,?,?,?,?,?)',[
                (sid,'assistant',t,0,0,None),(sid,'assistant',a+10,0,0,None),
                (sid,'user',a,0,0,sid),(sid,'user',a+1,0,0,sid),
                (sid,'user',a+2,1,0,'ignore'),(sid,'user',a+3,0,1,'summary')])
        b=w.baseline(self.db,dt.date(2026,12,8))
        self.assertEqual(b['days']['2026-12-08'],[2,150,90])
        self.assertEqual(b['whole'],[1,100])
        self.assertEqual(len(b['days']),7)

    def test_restart_and_full_week(self):
        self.assertIn('측정 예정',w.render(self.db,'2026-12-17'))
        meter=SimpleNamespace()
        s=w.Sample()
        with s.round(meter):
            meter.week_sample.add(20,5,{'cached_input_tokens':10})
        with s.round(meter):
            meter.week_sample.add(20,5,{'cache_read_input_tokens':5})
        self.assertIsNone(meter.week_sample)
        for day in range(17,26):
            s.save(self.db,'2026-12-%02d'%day)
        self.assertEqual(self.db.execute('select count(*) from usage_week_day').fetchone()[0],7)
        self.assertIn('측정 중',w.render(self.db,'2026-12-24',finalize=True))
        w.configure(self.db,dt.date(2026,12,25),ref())
        text=w.render(self.db,'2026-12-25',finalize=True)
        self.assertIn('태몽월드 실측 7건',text)
        self.assertIn('요청당 100 → 50 (50.0% 감소)',text)
        self.assertIn('일평균 100 → 50',text)
        self.assertIn('캐시 읽기 제외 요청당 75 → 35',text)
        self.assertEqual(w.render(self.db,'2027-01-01'),text)

    def test_missing(self):
        sample=w.Sample()
        with sample.round(SimpleNamespace()):
            pass
        sample.save(self.db,'2026-12-20')
        text=w.render(self.db,'2026-12-25')
        self.assertIn('비교할 수 없어',text)
        self.assertNotIn('100.0% 감소',text)
        s=w.Sample()
        s.add(90,30,{})
        s.save(self.db,'2026-12-21')
        text=w.render(self.db,'2026-12-25')
        self.assertIn('20.0% 증가',text)
        self.assertIn('최대 120',text)
        self.assertIn('미보고 모델 호출 1회',text)

    def test_telegram_usage(self):
        now=dt.datetime.now(r.KST).date()
        with r.DB:
            w.configure(r.DB,now,ref())
        t=Telegram()
        calls=[]
        def model(*args):
            calls.append(1)
            r.measure('codex','test',dict(input_tokens=80,cached_input_tokens=50,output_tokens=20))
            return '{"relay_tool":"list"}' if len(calls)==1 else 'ok'
        with patch.object(r,'engine_fn',return_value=model),patch.object(r,'run_tool_step',return_value='done'):
            r.handle(t,msg('도구 시험 부탁해',477))
            r.handle(t,msg('/usage',477))
        self.assertEqual(r.DB.execute('select requests,tokens,reads from usage_week_day').fetchall(),[(1,200,100)])
        self.assertIn('측정 중 · 1건 · 요청당 200 토큰',str(t.events))
        self.assertEqual(r.DB.execute('select sum(inputs+outputs) from usage').fetchone()[0],200)
