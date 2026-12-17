import _paths
import unittest
from unittest.mock import patch
from test_control import r,Telegram
import room_access as acl

class Grants(unittest.TestCase):
    def setUp(self):
        self.t=Telegram()
        self.room=r.LIB+':934'
        self.values={}
        self.enterContext(patch.object(r,'kv_get',side_effect=self.values.get))
        self.enterContext(patch.object(r,'kv_set',side_effect=lambda k,v:self.values.__setitem__(k,str(v))))
        self.guest=434
    def msg(self,text,owner=True):
        m={'chat':{'id':int(r.LIB)},'message_id':44,'is_topic_message':True,'message_thread_id':934,
           'from':{'id':int(r.OWNER) if owner else self.guest},'text':text}
        if owner:m['reply_to_message']={'from':{'id':self.guest},'message_thread_id':934}
        return m
    def apply(self,text,owner=True):
        return acl.handle(r,self.msg(text,owner),self.room)
    def test_real_dispatch(self):
        for text,owner,want in [('이 사람한테 개발 권한 줘',True,'파일 쓰기'),
            ('태몽 쓰기 test.py\nprint(1)',False,'저장 완료'),('태몽 읽기 test.py',False,'print(1)'),
            ('권한 회수',True,'일반'),('태몽 읽기 test.py',False,'권한이 없어')]:
            r.original_handle(self.t,self.msg(text,owner))
            self.assertIn(want,self.t.events[-1][1]['text'])
    def test_isolation(self):
        self.apply('태몽아 개발 권한 줘')
        self.assertIn('권한이 없어',acl.action(r,r.LIB+':935',self.guest,'목록'))
        self.assertIn('권한이 없어',acl.action(r,self.room,99,'목록'))
        self.assertIn('파일명',self.apply('태몽 읽기 ../test.py',False))
        self.assertIn('소유자',self.apply('태몽 관리자 권한 줘',False))
        self.assertIn('권한이 없어',self.apply('태몽 답변설정 짧게',False))
        self.apply('설정 권한 추가해줘')
        self.assertIn('짧게',self.apply('태몽 답변설정 짧게',False))
        self.assertIn('파일 읽기',self.apply('실행 권한 회수'))
        self.assertNotIn('파이썬',self.apply('권한 확인'))
    def test_invalid_sources(self):
        for patch_data in ({'_edited':True},{'via_bot':{}},{'sender_chat':{}},{'forward_origin':{}},
                {'reply_to_message':{'from':{'id':434,'is_bot':True}}},{'reply_to_message':{}},
                {'reply_to_message':{'from':{'id':434},'message_thread_id':935}},
                {'text':'태몽 개발 권한 줘?'},{'text':'권한 부여 예시\n개발 권한 줘'}):
            acl.handle(r,{**self.msg('개발 권한 줘'),**patch_data},self.room)
            self.assertEqual(self.values,{})
