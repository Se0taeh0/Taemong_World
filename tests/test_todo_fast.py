import _paths
import unittest
from unittest.mock import Mock, patch
from test_phase1 import r, root

class TodoFast(unittest.TestCase):
    def setUp(self):
        self.path = root/'vault'/'Notes'/'할일-목록.md'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text('## 과제\n- A\n## 할 것\n- 1/1 [B](https://example.org/?a=b&c=d)\n## 보류\n- 참여번호 TEST\n## 완료\n- hidden')
        self.msg = dict(chat=dict(id=42), message_id=1, message_thread_id=2, is_topic_message=True, text='할 일')
        self.msg['from'] = dict(id=42)

    def invoke(self):
        tg=Mock()
        tg.call.return_value={'ok':True}
        with patch.multiple(r, OWNER='42', LIB='33', ALLOWED_CHATS={'42'}, _check_msg_dedup=Mock(return_value=False), route_for=Mock(return_value={})), patch.object(r.control,'parse',side_effect=LookupError):
            r.process(tg,self.msg,True)
        tg.call.assert_called_once()
        kw=tg.call.call_args.kwargs
        self.assertEqual(kw['message_thread_id'],2)
        return kw['text']

    def test_read(self):
        out=self.invoke()
        for value in ('총 3개','참여번호 TEST','1/1','href="https://example.org/?a=b&amp;c=d"'):
            self.assertIn(value,out)
        self.assertNotIn('hidden',out)
        self.path.write_text(self.path.read_text().replace('- A','- A\n- D'))
        self.assertIn('총 4개',self.invoke())

    def test_skip(self):
        for change in [{'from':dict(id=11)}, {'text':'할 일 추가'}, {'chat':dict(id=33)}, {'forward_origin':{'type':'user'}}]:
            with patch.dict(self.msg,change), self.assertRaises(LookupError):
                self.invoke()

    def test_missing(self):
        self.path.unlink()
        self.assertIn('읽지 못했어', self.invoke())
