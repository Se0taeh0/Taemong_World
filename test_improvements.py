"""Regression tests for P0/P1/P2 improvements (failover, recovery, backoff, auto mode, memory, daily, quota)."""
import json
import sqlite3
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_control import msg, Telegram, r, root
import lane_rank
import recovery
import store
import work_card


class Improvements(unittest.TestCase):
    def setUp(self):
        lane_rank._recent.clear()
        with r._db_lock, r.DB:
            for table in ('reply_queue', 'tasks', 'inbound', 'journal', 'kv', 'controls', 'versions'):
                r.DB.execute('delete from ' + table)
        r.meter.update = None
        self.addCleanup(setattr, r.meter, 'update', None)
        self.t = Telegram()

    def test_agy_bidirectional_failover_and_quota_utilization(self):
        qdir = r.DATA / 'quota'
        qdir.mkdir(exist_ok=True, mode=0o700)
        now = time.time()
        cl_f = qdir / 'claude-A.json'
        cx_f = qdir / 'codex-A.json'
        ag_f = qdir / 'agy-A.json'
        cl_f.write_text(json.dumps(dict(provider='claude', account='A', remaining_pct=0, as_of=now, reset_at=now + 3600)))
        cx_f.write_text(json.dumps(dict(provider='codex', account='A', remaining_pct=80, as_of=now, reset_at=now + 3600)))
        ag_f.write_text(json.dumps(dict(provider='agy', account='A', remaining_pct=60, as_of=now, reset_at=now + 3600)))
        for f in (cl_f, cx_f, ag_f):
            f.chmod(0o600)
            self.addCleanup(lambda p=f: p.unlink(missing_ok=True))

        choices = [
            {'engine': 'claude', 'model': 'sonnet'},
            {'engine': 'codex', 'model': 'gpt-5'},
            {'engine': 'agy', 'model': 'gemini-4-neon-high'},
        ]
        with patch.dict(r.CONF, choices=choices, failover_model={}), patch.object(r, '_slot_available', side_effect=lambda e, a: a == 'A'):
            # AGY rate-limited -> fails over to Codex (skips exhausted Claude at 0%)
            nxt = r._next_failover('-2:18273', 'A', 'agy', 'gemini-4-neon-high', {('A', 'agy', 'gemini-4-neon-high')})
            self.assertEqual(nxt, ('A', 'codex', 'gpt-5'))
            # Codex rate-limited -> fails over to AGY when Claude is exhausted
            nxt2 = r._next_failover(
                '-2:18273', 'A', 'codex', 'gpt-5',
                {('A', 'codex', 'gpt-5')},
            )
            self.assertEqual(nxt2, ('A', 'agy', 'gemini-4-neon-high'))

        # In auto mode, AGY RateLimitError automatically fails over to Codex without stopping
        t_auto = Telegram()
        r.kv_set('model:' + r.scope('-2:18273'), json.dumps({'engine': 'agy', 'model': 'gemini-4-neon-high'}))
        r.kv_set('mode:' + r.scope('-2:18273'), 'auto')
        with patch.object(r, 'ACCOUNT', 'A'), \
             patch.dict(r.CONF, choices=choices, failover_model={'codex': 'gpt-5'}), \
             patch.object(r, '_slot_available', side_effect=lambda e, a: a == 'A'), \
             patch.object(r, 'run_agy', side_effect=r.RateLimitError('agy limit')) as mock_agy, \
             patch.object(r, 'run_codex', return_value='자동 전환 완료') as mock_codex:
            r.handle(t_auto, msg('계속 고쳐', 18273))
        mock_agy.assert_called_once()
        mock_codex.assert_called_once()

    def test_default_research_mode_recovery_without_explicit_kv(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        fake_r = SimpleNamespace(DB=db, control=Mock())
        db.executescript("""
            create table kv(k text primary key, v text);
            create table tasks(uid, room, n, mode, state);
            create table inbound(id, state, tries, payload);
            insert into tasks values(101, '-2:18273:owner-1', 1, 'research', 'running');
            insert into inbound values(101, 'effect', 1, '{"ok":1}');
            insert into kv values('readonly-turn:101', '1');
            insert into tasks values(102, '-2:18273:owner-1', 2, 'research', 'running');
            insert into inbound values(102, 'effect', 1, '{"ok":1}');
            insert into kv values('readonly-turn:102', '1');
        """)
        # Default mode (no kv mode row) -> replays safely
        recovery.resume_read_only(fake_r)
        self.assertEqual(fake_r.control.event.call_count, 2)
        self.assertEqual(db.execute("select count(*) from inbound where state='queued'").fetchone(), (2,))

        # Switched to auto mode -> must NOT replay read-only
        db.executescript("""
            delete from inbound; delete from tasks; delete from kv;
            insert into tasks values(103, '-2:18273:owner-1', 3, 'research', 'running');
            insert into inbound values(103, 'effect', 1, '{"ok":1}');
            insert into kv values('readonly-turn:103', '1'), ('mode:-2:18273:owner-1', 'auto');
        """)
        fake_r.control.event.reset_mock()
        recovery.resume_read_only(fake_r)
        fake_r.control.event.assert_not_called()
        self.assertEqual(db.execute("select state from inbound where id=103").fetchone(), ('effect',))

    def test_work_card_backoff_on_flood_and_failure(self):
        calls = []
        flooded = [True]
        def upd(text):
            calls.append(text)
            return False
        wc = work_card.WorkCard(upd, tick_s=0.5, is_flooded=lambda: flooded[0])
        try:
            time.sleep(0.65)
            # Skipped while flooded
            self.assertEqual(len(calls), 0)
            flooded[0] = False
        finally:
            wc.close('완료')
        dc = work_card.DeferredCard(lambda lbl: 99, lambda mid, lbl: False, delay_s=60)
        dc.mid = 99
        self.assertFalse(dc.update('진행'))

    def test_auto_mode_and_natural_trigger(self):
        priv = lambda text: dict(msg(text, 18273), chat={'id': -2, 'type': 'supergroup'})
        r.handle(self.t, priv('/mode 자율'))
        self.assertEqual(r.control.mode('-2:18273'), 'auto')
        self.assertEqual(r._native_access('-2:18273', {}), 'develop')
        self.assertEqual(r._native_access(f'{r.LIB}:326', {}), 'web')
        sn_auto = r.system_note(-2, 18273, {'engine': 'agy', 'model': 'gemini-4-neon-high', 'name': 't'}, room_mode='auto')
        self.assertIn('[자율실행모드]', sn_auto)
        self.assertIn('[답변형식]', sn_auto)
        with patch.dict(r.CONF, reply_style='1/3 분량 요약 + 원본 링크 유지'):
            sn_custom = r.system_note(-2, 18273, {'engine': 'agy', 'model': 'gemini-4-neon-high', 'name': 't'}, room_mode='auto')
            self.assertIn('1/3', sn_custom)
            self.assertIn('원본 링크', sn_custom)
        sn_trig = r.system_note(-2, 18273, {'engine': 'agy', 'model': 'gemini-4-neon-high', 'name': 't'}, room_mode='research', auto_exec=True)
        self.assertIn('[자율실행모드]', sn_trig)
        sn_lib = r.system_note(int(r.LIB), 326, {'engine': 'agy', 'model': 'gemini-4-neon-high', 'name': 'lib'}, room_mode='auto', auto_exec=True)
        self.assertNotIn('[자율실행모드]', sn_lib)
        self.assertTrue(r.AUTO_EXEC_PAT.search('자율 실행해봐'))
        self.assertTrue(r.AUTO_EXEC_PAT.search('묻지말고 끝까지 진행해'))
        self.assertIsNone(r.AUTO_EXEC_PAT.search('오늘 날씨 어때'))

    def test_global_policy_and_skill_propagation_across_owner_rooms(self):
        k1 = r.scope('-2:101')
        k2 = r.scope('-2:102')
        out = '저장 완료\n[REMEMBER:policy_style|핵심만 짧게]\n[REMEMBER:local_note|이방전용메모]\n[TEACH:fast-audit|빠른 점검 절차]'
        cleaned = r.extract_memories(k1, out)
        self.assertIn('기억 저장', cleaned)
        self.assertIn('스킬 학습', cleaned)
        s2, d2 = r._asset_notes_split(k2, '/skill fast-audit')
        self.assertIn('핵심만 짧게', s2)
        self.assertIn('빠른 점검 절차', d2)
        self.assertNotIn('이방전용메모', s2 + d2)

    def test_packets_group_aggregates_rooms_and_filters_system_noise(self):
        now = time.time()
        k1 = r.scope('-2:6')
        k2 = r.scope('-2:18273')
        with store.connect(r.DATA) as db:
            store.insert(db, k1, 'user', '오늘 과제 정리해줘', now, 'g1')
            store.insert(db, k1, 'user', '[Cron delivery: 하루 정리 보고] failed', now + 1, 'g2')
            store.insert(db, k2, 'user', '독립에이전트 버그 수정', now + 2, 'g3')
            store.insert(db, k2, 'user', '[User A] [ASYNC DELEGATION BATCH COMPLETE — deleg_1] done', now + 3, 'g4')
        joined = '\n'.join(store.packets_group(r.DATA, k1, now - 60, now + 60))
        self.assertIn('T:6', joined)
        self.assertIn('T:18273', joined)
        self.assertIn('오늘 과제 정리해줘', joined)
        self.assertIn('독립에이전트 버그 수정', joined)
        self.assertNotIn('Cron delivery', joined)
        self.assertNotIn('ASYNC DELEGATION', joined)
        h = r.history('-2:18273')
        self.assertIn('독립에이전트 버그 수정', h)
        self.assertNotIn('ASYNC DELEGATION', h)

    def test_maybe_sync_quota_throttled(self):
        r._last_quota_sync = 0.0
        called = threading.Event()
        def fake_sync(data, conf, acc):
            called.set()
            return {}
        with patch.dict(r.CONF, quota_providers=['agy'], quota_sync_interval_s=120), patch('quota_sync.sync', side_effect=fake_sync) as m:
            r._maybe_sync_quota()
            self.assertTrue(called.wait(2))
            r._maybe_sync_quota()
            self.assertEqual(m.call_count, 1)


if __name__ == '__main__':
    unittest.main()
