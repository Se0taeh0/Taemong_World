import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from unittest.mock import patch
from test_phase1 import r
import memory_rank

class MemoryRank(unittest.TestCase):
    def test_particle_and_spacing(self):
        entries=[('',s,'',300) for s in ('서버 점검','오라클 서버에서 백업 진행','고양이')]
        self.assertEqual(list(memory_rank.rank('오라클서버는 백업을 어떻게?',entries)),
                         ['오라클 서버에서 백업 진행','서버 점검'])

    def test_exact_first_and_stable(self):
        entries=[('',s,'',300) for s in ('백업','서버 백업 계획','서버 백업 문서')]
        self.assertEqual(list(memory_rank.rank('서버 백업',entries)),
                         ['서버 백업 계획','서버 백업 문서','백업'])

    def test_scope_and_budget(self):
        room='-2:902'
        body='x'*600+'데이터베이스에서 백업 진행'
        with patch.object(r,'clean_assets',return_value={'memory':{}}), \
             patch.object(r,'sharing',return_value=False), \
             patch.object(r,'search_shared') as shared, \
             patch.object(r.store,'search',return_value=[('user',body)]) as search:
            result=r.recall_memories(room,'데이터베이스는 백업을 어떻게?')
            self.assertEqual(result.count('백업'),1)
            self.assertLessEqual(len(result),1750)
            shared.assert_not_called()
            self.assertLessEqual(search.call_count,5)
            self.assertTrue(all(c.args[1]==r.scope(room) for c in search.call_args_list))

    def test_secret_filter_and_long_memory(self):
        with patch.object(r,'clean_assets',return_value={'memory':{'long':'백업'*900}}), \
             patch.object(r,'sharing',return_value=False), \
             patch.object(r,'SECRET',__import__('re').compile('FILTER_ME')), \
             patch.object(r.store,'search',return_value=[('user','백업 FILTER_ME')]):
            result=r.recall_memories('-2:903','백업')
            self.assertIn('[memory:long]',result)
            self.assertLessEqual(len(result),1750)
            self.assertNotIn('FILTER_ME',result)


if __name__ == "__main__":
    unittest.main()
