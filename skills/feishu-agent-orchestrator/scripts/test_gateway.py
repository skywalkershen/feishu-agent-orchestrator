import tempfile,json,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import chat_gateway as cg
from chat_intents import Dialog,builtin

class GatewayTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.g=cg.Gateway(Path(t.name)/'profile.json')
        self.g.register('demo','https://example.invalid/v1',['a','b'],'a',key='private')
        self.adapter=Mock()
        self.row=dict(id='one',title='蓝色方块',project='图形',status='执行中',state='inProgress',device='local',agent='test',writable=True)
        self.adapter.list.return_value=[self.row,dict(self.row,title='蓝色背景',id='two')]
        self.adapter.read.return_value='mock answer'
        self.d=Dialog(self.g,self.adapter)
        p=patch.object(cg,'request',side_effect=AssertionError('network'))
        self.http=p.start()
        self.addCleanup(p.stop)
    def test_no_credential_in_view(self):
        view=self.g.public()
        self.assertNotIn('private',str(view))
        self.g.change('demo','b',True,view['revision'])
        with self.assertRaises(cg.Error):self.g.change('demo','a',True,view['revision'])
        for name,model in [('bad','a'),('demo','secret')]:
            with self.assertRaises(cg.Error):self.g.change(name,model,True,self.g.public()['revision'])
    def test_endpoint(self):
        for url in ['http://example.org','https://key@example.org','https://example.org?a=key','https://example.org/v1#key']:
            with self.assertRaises(cg.Error):cg.endpoint(url)
    def test_inference_is_just_the_message(self):
        self.http.side_effect=None
        self.http.return_value={'choices':[{'message':{'content':'{"action":"running"}'}}]}
        self.assertIn('蓝色方块',self.d.reply('干活的都有谁'))
        args=self.http.call_args.args
        self.assertEqual(args[2]['messages'][1],{'role':'user','content':'干活的都有谁'})
        self.assertNotIn('蓝色方块',str(args[2]))
        self.adapter.submit.assert_not_called()
    def test_expiry(self):
        self.g.register('demo','https://example.invalid/v1',['a'],'a',session='hidden',expires=1)
        with self.assertRaises(cg.Error):self.g.interpret('hello')
        self.http.assert_not_called()
    def test_injection(self):
        for obj in [dict(action='shell'),dict(action='status',id='other'),dict(action='append',text='extra'),dict(action='search',index=True),dict(action='search',query='invented')]:
            with self.assertRaises(cg.Error):cg.parse(json.dumps(obj),'abc')
        with self.assertRaises(cg.Error):self.g.interpret('password: private')
    def test_ambiguous_and_confirmation(self):
        self.assertIn('多个',self.d.reply('给「蓝色」追加：画图'))
        self.assertIsNone(self.d.draft)
        self.assertIn('mock answer',self.d.reply('看第 1 个的进度'))
        self.d.reply('追加：画图')
        code=self.d.draft[1]
        self.adapter.submit.assert_not_called()
        self.d.reply('确认 '+code)
        self.d.reply('确认 '+code)
        self.adapter.submit.assert_called_once()
        self.assertEqual(self.adapter.submit.call_args.args[:2],(self.row,'画图'))
    def test_recheck(self):
        self.d.reply('给「蓝色方块」追加：画图')
        code=self.d.draft[1]
        self.adapter.list.return_value=[dict(self.row,writable=False)]
        self.assertIn('未发送',self.d.reply('确认 '+code))
        self.adapter.submit.assert_not_called()
    def test_cancellation_expiry(self):
        for cmd in ('取消','确认 000000'):
            self.d.reply('给「蓝色方块」追加：画图')
            code=self.d.draft[1]
            self.d.reply(cmd)
            self.d.reply('确认 '+code)
        self.d.reply('给「蓝色方块」追加：画图')
        code=self.d.draft[1]
        with patch('chat_intents.time.monotonic',return_value=time.monotonic()+190):self.d.reply('确认 '+code)
        self.adapter.submit.assert_not_called()
    def test_simple(self):
        for s in ('最近会话','哪些会话还在执行？','找一下「蓝色方块」的 Chat','看第1个的最近回复','产物','看第二个的历史'):
            self.assertIsNotNone(builtin(s),s)

if __name__=='__main__':unittest.main()
