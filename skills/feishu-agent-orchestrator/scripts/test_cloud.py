import json,re,secrets,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import cloud_build as build
import cloud_setup as setup
import cloud_link as link
from orchestra import read,save
from orchestra_store import sha,dump
from orchestra_bot import Bot
from orchestra_server import Hub

class Cloud(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home=Path(t.name).resolve()
        self.cfg=dict(owner='ou_owner',managed=True,profile='mill-fixture',cli='mock')
        self.a=SimpleNamespace(name='Private',alias=None,enable_database=True,approve_database_change=True,
                               existing_dev=True,reason='Private test build')
        self.meta=dict(scope='Range',users=[dict(open_id=self.cfg['owner'])],require_login=True)
        self.base='https://isolated.'+'feishuapp'+'.com/app/app_test'
    def test_no_implicit_import(self):
        import orchestra
        a=SimpleNamespace(local=False,origin=None,port=9876)
        save(self.home/'host.json',dict(origin='http://127.0.0.1:9876',port=a.port))
        with self.assertRaisesRegex(SystemExit,'isolated'):orchestra.provision(self.home,a)
        self.assertNotIn('managed',read(self.home/'host.json'))
    def test_scope(self):
        for bad in [dict(scope='All'),dict(chats=['foreign']),dict(users=['ou_other']),dict(users=['ou_owner','ou_other']),
                    dict(apply_config={'enabled':True}),dict(require_login=False)]:
            with patch.object(setup,'apps',return_value=dict(self.meta,**bad)):
                with self.assertRaises(PermissionError):setup.verify(self.cfg,'app_test')
        with patch.object(setup,'apps',return_value=self.meta):
            self.assertTrue(setup.verify(self.cfg,'app_test'))
    def test_private_link_without_ticket(self):
        b=Bot(Hub(self.home,dict(self.cfg,cloud={'url':self.base,'key':'hidden'})))
        url=b.entry('view=flows')
        self.assertIn('applink.feishu.cn/',url)
        for token in ['ticket','hidden','127.0.0.1']:self.assertNotIn(token,url)
    def test_no_key_redirect(self):
        for url in ['https://example.org/app/app_test',self.base.replace('https','http'),self.base+'?a=1',self.base+'/../other',self.base.replace('isolated','user@isolated')]:
            with self.assertRaises(PermissionError):link.address(url)
        with self.assertRaises(PermissionError):setup.url_for('app_other',self.base)
    def test_pack(self):
        self.assertEqual(link.unpack(link.pack({'msg':'试验'})),{'msg':'试验'})
        with self.assertRaises(PermissionError):link.unpack(link.pack({'mass':'x'*5000010}))
    def test_no_relay_credential_in_frontend(self):
        js=build.module_js()
        for x in ['ticket=','/login','sessionStorage','/openapi','Bearer ','/graph.js','127.0.0.1']:self.assertNotIn(x,js)
        self.assertIn('packet={id:r.id}',js)
    def test_unknown_creation_stops(self):
        with patch.object(setup,'identity',return_value='10000001'),patch.object(setup,'apps',side_effect=TimeoutError) as api:
            self.a.step='create'
            with self.assertRaises(TimeoutError):setup.stage(self.home,self.cfg,self.a)
            with self.assertRaises(PermissionError):setup.stage(self.home,self.cfg,self.a)
            api.assert_called_once()
    def test_full_flow_with_synthetic_cli_and_git(self):
        events=[]
        work=self.home/'cloud-source'
        def api(cfg,name,*args,asset=None,stdin=None):
            if name!='create':self.assertEqual(asset,'app_test')
            events.append(name)
            if name=='init':
                (work/'server').mkdir(parents=True);(work/'client/src').mkdir(parents=True)
                (work/'client/src/app.tsx').touch()
                (work/'server/main.ts').write_text('await configureApp(app, {})')
                (work/'package.json').write_text('{"dependencies":{}}')
                (work/'server/app.module.ts').write_text("""PlatformModule.forRoot(),
// ====== @route-section: business-modules START ======
HelloModule,
// ====== @route-section: business-modules END ======
ViewModule,""")
            if name=='db-execute':
                self.assertIn('ROW LEVEL SECURITY',stdin)
                self.assertIn('10000001',stdin)
            if name=='openapi-key-create':
                self.assertIn('POST /openapi/orchestra-host',args)
                self.assertNotIn('--scope-all',args)
                if '--dry-run' not in args:return dict(api_key='hidden',api_key_id='key1')
            return {'create':{'app':{'app_id':'app_test'}},'features':{'features':[{'name':'database','enabled':False}]},
                'feature-enable':{'feature':{'enabled':True}},'release-create':{'release_id':'1'},
                'release-get':{'status':'finished','online_url':self.base,'commit_id':'revision'},
                'access-scope-get':self.meta}.get(name,{})
        def git(cmd,**kwargs):
            self.assertEqual(cmd[:3],['git','-C',str(work)])
            return {'branch':'sprint/default','remote':'isolated','rev-parse':'revision','ls-remote':'revision refs/heads/sprint/default'}.get(cmd[3],'')
        def run(step):
            self.a.step=step
            setup.stage(self.home,self.cfg,self.a)
        save(self.home/'host.json',self.cfg)
        with patch.object(setup,'identity',return_value='10000001'),patch.object(setup,'apps',side_effect=api),patch.object(setup.subprocess,'check_output',side_effect=git),patch.object(link,'send',return_value={'verified':True}):
            for step in ['create','create','init','lock','push','release']:run(step)
            self.assertNotIn('OrchestraModule',(work/'server/app.module.ts').read_text())
            self.assertFalse((work/'server/modules/relay.ts').exists())
            with self.assertRaises(PermissionError):run('render')
            for step in ['scope','db-init','db-promote','render','push','release','activate','activate']:run(step)
        self.assertEqual(events.count('create'),1)
        self.assertEqual(events.count('release-create'),2)
        self.assertEqual(events.count('openapi-key-create'),2) # one dry run, one actual request
        c=read(self.home/'host.json')['cloud']
        self.assertEqual(c['key'],'hidden')
        self.assertIn(sha(c['proof']),(work/'server/modules/orchestra.module.ts').read_text())
        self.assertNotIn(c['proof'],(work/'server/modules/orchestra.module.ts').read_text())
        self.assertEqual(set(json.loads((work/'docs/openapi.json').read_text())['paths']),{'/openapi/orchestra-node','/openapi/orchestra-host'})
    def test_failure_after_write_only_resubmits_answer(self):
        h=Hub(self.home,{'cloud':{'proof':'fake'}})
        b=link.Bridge(h)
        import time
        first={'job':dict(id='receipt',deadline=time.time()+20,channel='mobile',payload=dump(dict(op='home')))}
        with patch.object(link,'send',side_effect=[first,ConnectionError(),{}]) as send,patch.object(h,'api',return_value={}) as api:
            b.step()
            with self.assertRaises(ConnectionError):b.step()
            b.step()
            self.assertEqual(send.call_args_list[1],send.call_args_list[2])
            api.assert_called_once()

