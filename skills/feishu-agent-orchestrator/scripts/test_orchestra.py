import json,os,secrets,sqlite3,sys,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import closing
from orchestra_store import Store,sha,uid,parse,dump
from orchestra_server import Hub
from orchestra_node import Node,exact
from orchestra_bot import Bot

class Case(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.s=Hub(self.root,dict(owner='owner',cli='fake',profile='test',origin='https://example.invalid'))
        self.caps=['watch','history','submit','reference','result']
        self.secrets={}
        for a in ('mac','lab','linux'):
            secret=self.secrets[a]=secrets.token_hex(32)
            self.s.enroll(sha(secret),a,'codex' if a!='linux' else 'stdio',self.caps)
            self.s.poll(secret,dict(rows=[dict(title=a+' chat',project='P',id=i,state='completed',canSubmit=i!='r') for i in ('a','b','r')]))
        self.prompt='mac/a client\nlinux/b server\n=> lab/a merge'
    def launch(self,prompt=None):
        text=prompt or self.prompt
        return self.s.launch(uid(),text,self.s.plan(text)['revision'])
    def poll(self,a,**data):return self.s.poll(self.secrets[a],data)
    def ack(self,a,job,**data):
        self.poll(a,ack=job['id'],answer=data,probe=True)
        self.s.tick()
    def test_isolation(self):
        with self.assertRaises(PermissionError):self.s.poll('x'*64,{})
        for text in ['mac/r write','mac/notfound write','ghost/a text','mac/a task\nmac/a other','=> lab/a merge','ref mac/a\nmac/a bad']:
            with self.assertRaises(PermissionError):self.s.plan(text)
        key=self.s.ticket();self.s.auth(key,'login',True)
        with self.assertRaises(PermissionError):self.s.auth(key,'login',True)
        other=tempfile.TemporaryDirectory();self.addCleanup(other.cleanup)
        with self.assertRaises(PermissionError):Store(Path(other.name)).auth(self.s.ticket('session'))
    def test_enroll_revoke(self):
        key=self.s.ticket('join')
        secret=secrets.token_hex(32)
        self.assertEqual('pending',self.s.enroll(sha(secret),'new','codex',self.caps,key))
        with self.assertRaises(PermissionError):self.s.enroll('a'*64,'bad','codex',self.caps,key)
        with self.assertRaises(PermissionError):self.s.poll(secret,{})
        self.s.manage(sha(secret),'approve')
        self.s.poll(secret,{})
        self.s.manage(sha(secret),'rename','office')
        self.s.manage(sha(secret),'revoke')
        with self.assertRaises(PermissionError):self.s.poll(secret,{})
        with self.assertRaises(PermissionError):self.s.enroll(sha(secret),'new','codex',self.caps,key)
    def test_same_revision_or_abort(self):
        rev=self.s.plan(self.prompt)['revision']
        self.poll('lab',rows=[])
        with self.assertRaises(PermissionError):self.s.launch(uid(),self.prompt,rev)
        self.assertFalse(self.poll('mac'))
    def test_fanout_recovery_and_join(self):
        key=self.launch()
        self.s.launch(key,self.prompt,self.s.plan(self.prompt)['revision'])
        a=self.poll('mac');b=self.poll('linux')
        self.assertFalse(self.poll('lab'))
        self.assertNotEqual(a['id'],b['id'])
        self.assertEqual(a['job']['text'],'client')
        self.assertFalse(self.poll('mac'))
        self.ack('lab',a,delivery='queued')
        self.assertEqual(self.s.receipt(a['id'])['state'],'claimed')
        self.ack('linux',b,delivery='queued')
        self.ack('mac',a,delivery='queued')
        self.assertFalse(self.poll('lab'))
        self.s=Store(self.root)
        self.ack('linux',self.poll('linux'),request=b['id'],state='completed',turn='turn2',text='BACK')
        self.assertFalse(self.poll('lab'))
        self.ack('mac',self.poll('mac'),request=a['id'],state='completed',turn='turn1',text='FRONT')
        join=self.poll('lab')
        self.assertIn('BACK',join['job']['text']);self.assertIn('FRONT',join['job']['text'])
        self.ack('lab',join,delivery='queued')
        self.ack('lab',self.poll('lab'),request=join['id'],state='completed',turn='turn3',text='REPORT')
        self.assertEqual(self.s.flows()[0]['state'],'completed')
        self.assertFalse(self.poll('lab'))
    def test_ref_never_sends(self):
        self.launch('ref mac/r\nlinux/b evaluate')
        task=self.poll('mac')
        self.assertEqual(task['job']['kind'],'reference')
        self.assertFalse(self.poll('linux'))
        self.ack('mac',task,text='info',turn='origin')
        self.assertIn('info',self.poll('linux')['job']['text'])
        self.assertFalse(self.poll('mac'))
    def test_lost_write_unknown_not_replayed(self):
        self.launch()
        j=self.poll('mac')
        with self.s.tx() as c:c.execute('update jobs set touched=0 where id=?',(j['id'],))
        self.s.tick()
        self.assertEqual(self.s.flows()[0]['state'],'unknown')
        self.ack('mac',j,delivery='queued')
        self.assertFalse(self.poll('mac'))
        self.assertFalse(self.poll('lab'))
    def test_cancel_and_timeout(self):
        self.s.cancel(self.launch());self.assertFalse(self.poll('mac'))
        self.launch()
        with self.s.tx() as c:c.execute('update flows set deadline=0')
        self.s.tick()
        self.assertEqual(self.s.flows()[0]['state'],'timeout')
        self.assertFalse(self.poll('linux'))
    def test_revoked_flow(self):
        self.launch()
        self.s.manage(sha(self.secrets['lab']),'revoke')
        self.assertEqual(self.s.flows()[0]['state'],'revoked')
        self.assertFalse(self.poll('mac'))
    def test_no_replay_after_offline_ack(self):
        key=self.s.rpc(sha(self.secrets['mac']),dict(kind='submit',mode='queue',chat='a',text='prompt'),uid())
        self.assertEqual(self.poll('mac')['id'],key)
        self.ack('mac',dict(id=key),delivery='queued')
        self.ack('mac',dict(id=key),delivery='duplicate')
        self.assertEqual(self.s.receipt(key)['answer']['delivery'],'queued')
    def test_exact_match_only(self):
        messages=[dict(role='我',text='new',roundKey='x'),dict(role='Codex',text='old',roundKey='w'),dict(role='进度',text='progress',roundKey='x')]
        self.assertNotEqual(exact(messages,sha('new'),'completed')['state'],'completed')
        messages.append(dict(role='Codex',text='ok',roundKey='x'))
        self.assertEqual(exact(messages,sha('new'),'completed')['text'],'ok')
        self.assertNotEqual(exact(messages,sha('new'),'inProgress')['state'],'completed')
    def test_bot_owner_event_and_no_implicit_dispatch(self):
        bot=Bot(self.s)
        bot.send=Mock(return_value='om_synthetic')
        bot.patch=Mock()
        event=dict(type='im.message.receive_v1',sender_type='user',sender_id='other',message_type='text',chat_type='p2p',message_id='om_test',create_time=int(time.time()*1000),content='联动\n'+self.prompt)
        bot.event(event);bot.send.assert_not_called()
        event['sender_id']='owner';bot.event(event);bot.event(event)
        bot.send.assert_called_once()
        bot.patch.assert_called_once()
        self.assertEqual(self.s.flows(),[])
        self.assertFalse(self.poll('mac'))
    def test_no_extra_context_grant(self):
        with self.s.tx() as c:c.execute("update devices set caps=? where alias='linux'",(dump(self.caps[:-2]+['result']),))
        with self.assertRaises(PermissionError):self.launch()
        self.launch('linux/a self')
    def test_device_cannot_inject_browser_jobs(self):
        with self.assertRaises(PermissionError):self.s.rpc(sha(self.secrets['lab']),dict(kind='submit',device='bad'),uid())
    def test_wrong_correlation_fails_closed(self):
        self.launch('mac/a task\n=> lab/a merge')
        j=self.poll('mac');self.ack('mac',j,delivery='queued')
        self.ack('mac',self.poll('mac'),state='completed',request=uid(),text='foreign',turn='x')
        self.assertFalse(self.poll('lab'))
        self.assertEqual(self.s.flows()[0]['state'],'unknown')

class DesktopCase(unittest.TestCase):
    def test_codex_owned_index_exact_final(self):
        from test_linux_worker import DesktopTests
        f=DesktopTests()
        f.setUp();self.addCleanup(f.doCleanups)
        cfg=dict(f.cfg,capabilities=f.cfg['capabilities']+['result','reference','upload'])
        n=Node(cfg,f.base,f.w)
        req=uid()
        with patch.object(f.w,'submit',return_value={'ok':True,'delivery':'queued'}) as send:
            n.handle(dict(kind='submit',device=n.device,chat=f.tid,request=req,text='task',flow=True,mode='queue',files=[]))
            message=send.call_args[0][1]['text']
        self.assertEqual(n.inspect(f.tid,req)['state'],'queued')
        with closing(sqlite3.connect(f.base/'thread_history_1.sqlite')) as db,db:
            db.execute("insert into thread_turns values (?,'fresh',1003,'completed','1003')",(f.tid,))
            for i,item in enumerate([dict(type='userMessage',content=[dict(type='text',text=message)]),dict(type='agentMessage',phase='commentary',text='waiting'),dict(type='agentMessage',phase='final_answer',text='same-turn')],1003):
                db.execute("insert into thread_items values (?,'fresh',?,?,?,?,?)",(f.tid,i,str(i),item['type'],dump(item),i))
        self.assertEqual(n.inspect(f.tid,req)['text'],'same-turn')
        self.assertEqual(n.inspect(f.tid)['turn'],'fresh')

class LoginAndInstall(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.h=Hub(self.root,dict(owner='owner',cli='stub',profile='test',origin='https://example.invalid'))
    def test_forwarded_link_cannot_login(self):
        t=self.h.ticket()
        login=self.h.login(t)
        self.assertEqual(self.h.collect(login['handle']),{})
        with self.assertRaises(PermissionError):self.h.login(t)
        bot=Bot(self.h);bot.send=Mock()
        event=dict(type='im.message.receive_v1',sender_type='user',sender_id='foreign',message_type='text',chat_type='p2p',message_id='om_login',create_time=int(time.time()*1000),content='批准登录 '+login['code'])
        bot.event(event)
        self.assertEqual(self.h.collect(login['handle']),{})
        event.update(sender_id='owner')
        bot.event(event)
        session=self.h.collect(login['handle'])['session']
        self.h.auth(session)
        with self.assertRaises(PermissionError):self.h.collect(login['handle'])
    def test_provision_resume_identity_and_publish_guard(self):
        import orchestra as o
        from types import SimpleNamespace
        args=SimpleNamespace(origin='https://example.invalid',profile='mill-self',port=8008,local=False,
            create_app=True,authorize=True,slash=True,group=None,service=True,model_routing=False)
        names=[]
        def create(*args):names.append(dict(name='mill-self',appId='app_fixture'))
        who=['ou_owner']
        def inspect(cmd,*args):
            if 'auth' in args:return dict(verified=True,identities=dict(user=dict(openId=who[0])))
            return dict(open_id='ou_bot')
        with patch.object(o,'profiles',side_effect=lambda _:names),patch.object(o,'onboard',side_effect=create) as new,patch.object(o,'inspect',side_effect=inspect),patch.object(o.shutil,'which',return_value='fake'),patch.object(o.subprocess,'run') as commands,patch.object(o,'service') as service,patch.object(o,'STATIC',{}):
            o.provision(self.root,args)
            o.provision(self.root,args)
            new.assert_called_once()
            self.assertEqual(sum('+slash-command-create' in c.args[0] for c in commands.call_args_list),1)
            self.assertTrue(all('--profile' in c.args[0] for c in commands.call_args_list))
            self.assertEqual(service.call_count,2)
            who[0]='ou_changed'
            with self.assertRaises(PermissionError):o.provision(self.root,args)
            self.assertEqual(o.read(self.root/'host.json')['owner'],'ou_owner')
    def test_hook_does_not_replace_existing_commands_or_trust(self):
        import orchestra as o
        path=self.root/'custom.json'
        path.write_text(dump(dict(hooks=dict(Stop=[dict(hooks=[dict(command='prior')])]))))
        for count in [3,0]:self.assertEqual(o.install_hooks(o.HERE.parent,path,self.root,'desk'),count)
        obj=json.loads(path.read_text())
        self.assertEqual(obj['hooks']['Stop'][0]['hooks'][0]['command'],'prior')
        self.assertNotIn('trust',dump(obj))
    def test_managers_without_installing(self):
        import orchestra as o
        with patch.object(o,'BASE',self.root),patch.object(Path,'home',return_value=self.root),patch.object(o.subprocess,'run',return_value=Mock(returncode=1)) as run:
            for system in ['darwin','linux']:
                with patch.object(sys,'platform',system):
                    o.service('reader');o.service('reader')
                    self.assertTrue(all('secret' not in str(x) for x in run.call_args_list))
                    o.service('reader',True)
    def test_pause_before_remaining_references(self):
        self.assertFalse(self.h.approve_login('foreign'))
        with self.assertRaises(PermissionError):self.h.auth('no-token')
    def test_invite_is_one_use(self):
        code=self.h.api({'op':'invite'})['code']
        self.h.enroll('1'*64,'dev','codex',['watch','history'],code)
        with self.assertRaises(PermissionError):self.h.enroll('2'*64,'copy','codex',['watch','history'],code)

class Upload(unittest.TestCase):
    def test_media_scope(self):
        import base64
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            w=Mock()
            w.handle.return_value={'rows':[dict(id='x'),dict(id='y')]}
            n=Node(dict(secret='secret',capabilities=['watch','history','upload','submit'],agent='codex',write=True),folder,w)
            key='a'*32+'.png'
            msg=dict(device=n.device,kind='upload',key=key,offset=0,chat='x',data=base64.b64encode(b'png').decode(),total=3)
            self.assertTrue(n.handle(msg)['ok'])
            with self.assertRaises(PermissionError):n.handle(msg)
            with self.assertRaises(PermissionError):n.handle(dict(msg,key='../x'))
            job=dict(device=n.device,kind='submit',chat='y',mode='queue',text='test',files=[key])
            with self.assertRaises(PermissionError):n.handle(job)
            n.handle(dict(job,chat='x'))
            self.assertIn(key,w.handle.call_args[0][0]['text'])


class BotDelivery(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        h=Hub(Path(folder.name),dict(cli='fake',profile='mill-one',owner='owner',bot='bot',groups=['room'],origin='https://example.invalid'))
        self.bot=Bot(h)
        self.event=dict(type='im.message.receive_v1',sender_type='user',sender_id='owner',message_type='text',
                        message_id='om_valid',create_time=int(time.time()*1000),chat_type='p2p',content='工作台')
    def test_card_updates_are_shared_and_forwarding_disabled(self):
        calls=[]
        def fake(command,**kwargs):
            data=json.loads(kwargs['input'])
            patching='patch' in command
            card=json.loads(data['content']) if patching else data
            self.assertIs(card['config']['update_multi'],True)
            self.assertIs(card['config']['enable_forward'],False)
            calls.append(command)
            return Mock(stdout=dump({'ok':True} if patching else {'ok':True,'data':{'message_id':'om_response'}}))
        with patch('orchestra_bot.subprocess.run',side_effect=fake):
            self.bot.event(self.event)
            self.bot.event(self.event)
        self.assertEqual(len(calls),2)
        self.assertIn('om_response',calls[-1])
        with self.bot.h.tx() as c:self.assertTrue(c.execute('select at from checks').fetchone())
    def test_group_privacy_and_owner(self):
        b=self.bot
        e=dict(self.event,chat_type='group',chat_id='room',mentions=[dict(id='bot',key='@bot')],content='@bot 提问')
        b.model=Mock(return_value='answer')
        b.send=Mock(return_value='om_reply')
        b.patch=Mock()
        for bad in [dict(e,sender_id='other'),dict(e,mentions=[]),dict(e,chat_id='foreign'),dict(e,content='no mention')]:
            b.event(bad)
        b.send.assert_not_called()
        b.event(e)
        self.assertEqual(b.send.call_args.kwargs['group'],'om_valid')
        self.assertIs(b.patch.call_args.args[-1],True)
        b.event(dict(e,message_id='om_private',content='@bot 私密\n提问'))
        self.assertIsNone(b.send.call_args.kwargs['group'])
        self.assertIs(b.patch.call_args.args[-1],False)
        b.model.assert_called_with('提问',False)
    def test_group_reply_has_no_ticket(self):
        with patch.object(self.bot,'call',return_value=dict(message_id='om_ack')) as call:
            self.bot.send('s','t','b',group='om_event')
            self.bot.patch('om_ack','t','b',public=True)
            self.assertNotIn('ticket',str(call.call_args_list))
            self.assertNotIn('打开个人工作台',str(call.call_args_list))
    def test_media_receipt_expires_without_losing_write_dedup(self):
        h=self.bot.h
        h.enroll(sha('c'*64),'one','codex',['watch','history','submit','upload'])
        for kind in ('upload','submit'):
            h.rpc(sha('c'*64),dict(kind=kind,mode='queue'),uid())
        with h.tx() as c:c.execute("update jobs set state='done',touched=?",(time.time()-130,))
        h.tick()
        with h.tx() as c:
            rows=c.execute('select body from jobs').fetchall()
            self.assertEqual([json.loads(r[0])['kind'] for r in rows],['submit'])

