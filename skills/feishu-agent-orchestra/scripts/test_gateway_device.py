import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import gateway_device as dev
import runner_profiles as rp
import chat_gateway as cg
from orchestra import save
from orchestra_server import Hub
from orchestra_bot import Bot

class Device(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.host=self.base/'host'
        self.host.mkdir(mode=0o700)
        self.cfg=dict(cli='fixture',owner='ou_test',profile='mill-test',modelRouting=True)
        save(self.host/'host.json',self.cfg)
        self.spec=dict(portal='https://accounts.example.invalid',url='https://model.example.invalid/v1',
             login_path='/login',token_path='/token',identity_path='/me',directory_path='/catalog')
        self.user=dict(email='me@example.invalid',id='synthetic')
        self.models=['image-v1','write','chat']
        for mock in (patch.object(dev,'owner_identity',return_value=dict(email='me@example.invalid')),
                     patch.object(dev,'login',return_value=dict(access_token='temp-session',expires_in=3600)),
                     patch.object(cg,'request',side_effect=self.request)):
            mock.start()
            self.addCleanup(mock.stop)
        self.bot=Bot(Hub(self.host,self.cfg))
        self.grant=lambda:dev.bind(self.host,'org',self.spec,['chat'])
    def request(self,url,key=None,body=None):
        if url==self.spec['url']+'/chat/completions':
            self.assertEqual(key,'volatile')
            self.assertEqual(body['model'],'chat')
            return dict(choices=[dict(message=dict(content='{"action":"help"}'))])
        self.assertEqual(key,'temp-session')
        if url==self.spec['portal']+'/me':return dict(data=dict(user=self.user))
        self.assertEqual(url,self.spec['portal']+'/catalog')
        return dict(api_key='volatile',models=self.models)
    def test_binding_and_three_bot_paths(self):
        self.assertEqual(self.grant(),'chat')
        g=self.bot.h.gateway
        self.assertEqual(g.public()['profiles'][0]['models'],['write','chat'])
        self.assertNotIn('volatile',json.dumps(g.load()))
        self.assertNotIn('temp-session',json.dumps(g.public()))
        self.assertEqual(g.interpret('test')['action'],'help')
        for plan in (True,False):self.assertIn('help',self.bot.model('test',plan))
    def test_wrong_email_or_identity(self):
        self.user['email']='other@example.invalid'
        with self.assertRaises(cg.Error):self.grant()
        self.user['email']='me@example.invalid'
        self.grant()
        self.user['id']='changed'
        with self.assertRaises(cg.Error):self.grant()
        with self.assertRaises(cg.Error):self.bot.model('test',False)
    def test_expiry_and_scope(self):
        self.grant()
        self.models.remove('chat')
        with self.assertRaises(cg.Error):self.bot.model('test',False)
        self.models.append('chat')
        with patch.object(time,'time',return_value=time.time()+4000):
            with self.assertRaises(cg.Error):self.bot.model('test',False)
        with self.assertRaises(cg.Error):dev.route(dict(self.spec,login_path='//other.invalid'),'login_path')
    def test_runner_separate_explicit_and_revoked_on_reauth(self):
        self.grant()
        node=self.base/'worker'
        node.mkdir(mode=0o700)
        save(node/'node.json',dict(capabilities=['runner']))
        save(node/'runner.json',dict(enabled=True))
        self.assertFalse(rp.settings(node)['ready'])
        dev.share(self.host,'org','worker',['write'],'low')
        self.assertNotIn('temp-session',(node/'runner-gateways.json').read_text())
        self.assertEqual(self.bot.h.gateway.public()['profiles'][0]['model'],'chat')
        row=dict(gateway='org',model='write',effort='low',binding=rp.binding(node,'org','write','low'))
        self.assertEqual(rp.resolve(node,row)[1],'volatile')
        with self.assertRaises(PermissionError):rp.binding(node,'org','chat','low')
        self.grant()
        self.assertFalse(rp.settings(node)['ready'])
        with self.assertRaises(KeyError):rp.resolve(node,row)
    def test_owner_change_and_missing_runner(self):
        self.grant()
        with self.assertRaises(cg.Error):dev.share(self.host,'org','../host',['write'],'low')
        save(self.host/'host.json',dict(self.cfg,owner='ou_else'),replace=True)
        with self.assertRaises(cg.Error):self.bot.model('test',False)

