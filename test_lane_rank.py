import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_phase1 import r
import lane_rank as rank


class Ranking(unittest.TestCase):
    def setUp(self):
        rank._recent.clear()
        self.a=('B','claude','sonnet')
        self.b=('A','codex','gpt-5')
        self.lanes=[self.a,self.b]

    def test_cooldown(self):
        with patch.object(rank.time,'monotonic',return_value=10):
            rank.observe('x',self.a,0,True)
            self.assertEqual(rank.select('x',self.lanes,{}),self.b)
            self.assertEqual(rank.select('y',self.lanes,{}),self.a)
        with patch.object(rank.time,'monotonic',return_value=71):
            self.assertEqual(rank.select('x',self.lanes,{}),self.a)

    def test_latency(self):
        for _ in range(3):
            rank.observe('x',self.b,2)
        self.assertEqual(rank.select('x',self.lanes,{}),self.a)
        for _ in range(3):
            rank.observe('x',self.a,6)
        self.assertEqual(rank.select('x',self.lanes,{}),self.b)
        self.assertEqual(rank.select('x',self.lanes,{self.b:1}),self.a)

    def test_limit(self):
        day=str(r.datetime.datetime.now(r.KST).date())
        with r.DB:
            r.DB.execute('insert into usage values(?,?,?,?,?,?,?)',(day,'claude:sonnet','test',0,99,1,'B'))
        with patch.dict(r.CONF,limits={'claude:sonnet':100},failover_model={'codex':'gpt-5'}),patch.object(r,'_slot_available',return_value=True):
            self.assertEqual(r._next_failover('x','A','claude','sonnet',set()),self.b)
            self.assertIsNone(r._next_failover('x','A','claude','sonnet',set(self.lanes+[('B','codex','gpt-5')])))


if __name__=='__main__':
    unittest.main()
