"""Offline unit & handler tests for dashboard.py (no network sockets)."""
import io
import json
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest
from email.message import Message
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dashboard


def _invoke_handler(handler_cls, method, path, headers=None):
    """Run BaseHTTPRequestHandler in-memory without creating a real socket."""
    raw_headers = headers or {}
    buf = io.BytesIO()
    h = handler_cls.__new__(handler_cls)
    h.command = method
    h.path = path
    h.request_version = 'HTTP/1.1'
    h.requestline = f'{method} {path} HTTP/1.1'
    msg = Message()
    for k, v in raw_headers.items():
        msg[k] = v
    h.headers = msg
    h.rfile = io.BytesIO()
    h.wfile = buf
    h.client_address = ('127.0.0.1', 0)
    h.server = None
    h._headers_buffer = []
    h.responses = handler_cls.responses
    if method == 'GET':
        h.do_GET()
    elif method == 'POST':
        h.do_POST()
    raw = buf.getvalue().decode('utf-8', errors='replace')
    head, _, body = raw.partition('\r\n\r\n')
    status_line = head.splitlines()[0]
    status_code = int(status_line.split()[1])
    resp_headers = {}
    for ln in head.splitlines()[1:]:
        if ':' in ln:
            k, v = ln.split(':', 1)
            resp_headers[k.strip().lower()] = v.strip()
    return status_code, resp_headers, body


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = pathlib.Path(self.tmp.name)
        self.data = self.base / 'data'
        self.data.mkdir()

    def _seed_full(self):
        now = time.time()
        today = str(dashboard.datetime.datetime.now(dashboard.KST).date())
        (self.data / 'routes.json').write_text(json.dumps({
            'owner_id': 1,
            'allowed_chats': [-2, -4],
            'guest_chat': -4,
            'default': {'engine': 'codex', 'model': 'gpt-5'},
            'rooms': {'10': {'name': 'DevRoom', 'engine': 'agy', 'model': 'gemini-4-neon-high'}},
            'share_rooms': ['-2:10'],
            'job_rooms': {'daily': '-2:10'},
        }))
        (self.base / 'jobs.json').write_text(json.dumps({
            'jobs': [{'id': 'j1', 'name': 'daily', 'schedule': {'expr': '59 23 * * *'}, 'model': 'sonnet', 'script': None, 'no_agent': False}]
        }))
        qdir = self.data / 'quota'
        qdir.mkdir()
        (qdir / 'agy-A.json').write_text(json.dumps({
            'provider': 'agy', 'account': 'A', 'remaining_pct': 64.0, 'as_of': now, 'reset_at': now + 7200, 'source': 'agy_cli'
        }))
        adir = self.data / 'assets' / '-2:10:owner-1'
        (adir / 'memories').mkdir(parents=True)
        (adir / 'skills' / 'deploy-check').mkdir(parents=True)
        (adir / 'memories' / 'notes.md').write_text('Backup note with secret token=sk-supersecretvalue1234567890')
        (adir / 'skills' / 'deploy-check' / 'SKILL.md').write_text('Run offline tests before restart')
        (self.data / 'relay.log').write_text('INFO started\nWARN leak Bearer eyJhbGciOiJIUzI1NiJ9.payload\n')

        with sqlite3.connect(self.data / 'state.db') as db:
            db.executescript("""
                create table sessions(room text, engine text, session_id text, updated real);
                create table kv(k text primary key, v text);
                create table inbound(id int, payload text, cb int, state text, tries int, ready real, finished real);
                create table runs(job text, slot int, state text, attempts int, deadline real, token text);
                create table usage(day text, model text, room text, ts real, inputs int, outputs int, account text);
                create table shared_work(owner text, grp text, room text, ts real, engine text, model text, req text, ans text, decisions text, artifacts text, verify text, pending text, shared_ok int);
                create table tasks(room text, n int, uid int, state text, mode text);
                create table journal(room text, n int, event text, at real);
                create table reply_queue(uid int, scope text, chat int, topic int, reply int, parts text, state text, attempts int, due real, created real);
            """)
            db.execute("insert into kv values('mode:-2:10:owner-1','auto')")
            db.execute("insert into sessions values('-2:10:owner-1','agy','sess-1234',?)", (now,))
            db.execute("insert into tasks values('-2:10:owner-1',1,100,'success','auto')")
            db.execute("insert into tasks values('-2:10:owner-1',2,101,'running','auto')")
            db.execute("insert into journal values('-2:10:owner-1',1,'running',?)", (now - 10,))
            db.execute("insert into journal values('-2:10:owner-1',1,'success',?)", (now - 4,))
            db.execute("insert into journal values('-2:10:owner-1',2,'running',?)", (now - 2,))
            db.execute("insert into usage values(?,'agy:gemini-4-neon-high','-2:10',?,1200,300,'A')", (today, now))
            db.execute("insert into runs values('j1',1700000000,'done',1,1700000100,'t')")
            db.execute("insert into shared_work values('1','-2','-2:10:owner-1',?,'agy','neon','check api','ok sk-abcdef1234567890abcd','dec','','','',1)", (now,))

        with sqlite3.connect(self.data / 'history.sqlite3') as db:
            db.execute('create table history(seq integer primary key, origin text, room text, ts real, role text, body text)')
            db.execute("insert into history values(1,'o1','-2:10:owner-1',?,'user','Find database backup')", (now - 30,))
            db.execute("insert into history values(2,'o2','-2:10:owner-1',?,'assistant','Done; bot token 123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345')", (now - 20,))

    def test_empty_data_dir_graceful(self):
        dd = dashboard.DashboardData(self.base, self.data, 'fake.service')
        with patch.object(dashboard.subprocess, 'run', side_effect=OSError('no systemd')):
            ov = dd.overview()
            self.assertEqual(ov['counts']['active_tasks'], 0)
            self.assertEqual(ov['quotas'], [])
            self.assertEqual(dd.rooms()['rooms'], [])
            self.assertEqual(dd.tasks()['tasks'], [])
            self.assertEqual(dd.usage()['daily'], [])
            self.assertEqual(dd.memory_and_history()['history'], [])
            self.assertEqual(dd.cron()['jobs'], [])
            self.assertEqual(dd.logs()['lines'], [])

    def test_full_data_and_secret_redaction(self):
        self._seed_full()
        dd = dashboard.DashboardData(self.base, self.data, 'fake.service')
        with patch.object(dashboard.subprocess, 'run', side_effect=OSError('no systemd')):
            ov = dd.overview()
            self.assertEqual(ov['counts']['active_tasks'], 1)
            self.assertEqual(ov['counts']['today_calls'], 1)
            self.assertEqual(ov['counts']['today_in'], 1200)
            self.assertEqual(len(ov['quotas']), 1)
            self.assertEqual(ov['quotas'][0]['remaining_pct'], 64.0)

            rm = dd.rooms()['rooms']
            self.assertTrue(any('DevRoom' in x['label'] and x['mode'] == 'auto' for x in rm))

            tk = dd.tasks()['tasks']
            self.assertEqual(tk[0]['state'], 'running')
            self.assertEqual(tk[1]['duration_s'], 6.0)

            us = dd.usage()
            self.assertEqual(len(us['daily']), 1)
            self.assertEqual(us['by_model'][0]['model'], 'agy:gemini-4-neon-high')

            mh = dd.memory_and_history(query='')
            self.assertEqual(len(mh['memories']), 1)
            self.assertNotIn('sk-supersecretvalue', mh['memories'][0]['body'])
            self.assertIn('[REDACTED]', mh['memories'][0]['body'])
            self.assertEqual(len(mh['skills']), 1)
            self.assertNotIn('ABCDEFGHIJKLMNOPQRSTUVWXYZ', mh['history'][0]['body'])
            self.assertNotIn('sk-abcdef1234567890abcd', mh['shared_work'][0]['ans'])

            cr = dd.cron()['jobs']
            self.assertEqual(cr[0]['last_run']['state'], 'done')

            lg = dd.logs()
            self.assertEqual(lg['source'], 'relay.log')
            self.assertTrue(any('[REDACTED]' in ln for ln in lg['lines']))
            self.assertFalse(any('eyJhbGci' in ln for ln in lg['lines']))

    def test_http_handler_auth_headers_and_restart_guard(self):
        self._seed_full()
        dd = dashboard.DashboardData(self.base, self.data, 'fake.service', allow_control=False)
        hcls = dashboard.make_handler(dd, auth_token='secret-pin')

        code, _, _ = _invoke_handler(hcls, 'GET', '/api/overview')
        self.assertEqual(code, 401)

        with patch.object(dashboard.subprocess, 'run', side_effect=OSError('no systemd')):
            code, hdrs, body = _invoke_handler(hcls, 'GET', '/?token=secret-pin')
            self.assertEqual(code, 200)
            self.assertIn('Telegram Agent Relay', body)
            self.assertEqual(hdrs.get('x-frame-options'), 'DENY')
            self.assertEqual(hdrs.get('x-content-type-options'), 'nosniff')
            self.assertIn('dash_token=secret-pin', hdrs.get('set-cookie', ''))

            code, _, body = _invoke_handler(hcls, 'GET', '/api/overview', {'Authorization': 'Bearer secret-pin'})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)['counts']['today_calls'], 1)

            code, _, body = _invoke_handler(hcls, 'POST', '/api/restart', {'X-Dashboard-Token': 'secret-pin'})
            self.assertEqual(code, 403)

        # Control enabled
        (self.base / 'ops').mkdir()
        (self.base / 'ops' / 'self_restart.sh').write_text('#!/bin/sh\necho ok\n')
        dd_ctrl = dashboard.DashboardData(self.base, self.data, 'fake.service', allow_control=True)
        hcls_ctrl = dashboard.make_handler(dd_ctrl, auth_token='')
        with patch.object(dashboard.subprocess, 'run', return_value=Mock(returncode=0, stdout='scheduled ok', stderr='')) as mrun:
            code, _, body = _invoke_handler(hcls_ctrl, 'POST', '/api/restart')
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)['ok'])
            mrun.assert_called_once()


if __name__ == '__main__':
    unittest.main()
