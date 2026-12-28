import base64
import gzip
import json
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid
from linux_worker import Desktop,digest,project_message
from worker import CHUNK


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.a=self.base/'project A'
        self.b=self.base/'project B'
        self.a.mkdir()
        self.b.mkdir()
        self.ids=[str(uuid.uuid4()) for i in range(6)]
        self.tid=self.ids[0]
        self.cfg=dict(agent='codex',exe='/bin/false',secret=secrets.token_hex(32),
                      root=str(self.a),roots=[str(self.a),str(self.b)],
                      ownerHash=digest(json.dumps(['a','user'])),
                      capabilities=['watch','history','submit','files','file','rounds'],
                      write=True,writeRoots=[str(self.a)])
        db=sqlite3.connect(self.base/'state_5.sqlite')
        db.execute('create table threads (id,cwd,archived,creator_user_id,creator_account_id,name,title,updated_at,source,originator)')
        for n,i in enumerate(self.ids):
            db.execute('insert into threads values (?,?,?,?,?,?,?,?,?,?)',
                       (i,str(self.b if n==1 else self.base if n==2 else self.a),int(n==3),
                        'a' if n!=4 else 'other','user','example','ignored',100,
                        'exec' if n==5 else 'vscode','Codex Desktop'))
        db.commit()
        db.close()
        db=sqlite3.connect(self.base/'queue_1.sqlite')
        db.execute('create table queued_items (thread_id)')
        db.execute('insert into queued_items values (?)',(self.ids[1],))
        db.commit()
        db.close()
        db=sqlite3.connect(self.base/'thread_history_1.sqlite')
        db.execute('create table thread_turns (thread_id,turn_id,rollout_ordinal,status,first_user_item_id)')
        db.execute('create table thread_items (thread_id,turn_id,rollout_ordinal,item_id,item_type,item_json,created_at_ms)')
        db.execute("insert into thread_turns values (?,'t',0,'completed','0')",(self.tid,))
        for i in range(1001):
            item={'type':'agentMessage','text':'[demo](demo.mp4)' if i==1000 else str(i)}
            if i==0 or i==10:
                item={'type':'userMessage','content':[dict(type='text',text='hello')]}
            if i==1:
                item={'type':'reasoning','text':'private'}
            db.execute("insert into thread_items values (?,'t',?,?,?,?,?)",
                       (self.tid,i,str(i),item['type'],json.dumps(item),1000+i))
        db.commit()
        db.close()
        self.w=Desktop(self.cfg,self.base,self.base)
        self.addCleanup(self.w.db.close)

    def call(self,kind,**kwargs):
        return self.w.handle(dict(dict(device=self.w.device,chat=self.tid,kind=kind),**kwargs))

    def test_runner_is_independent_of_desktop_submit(self):
        job=dict(kind='runner',device=self.w.device,action='list')
        with self.assertRaises(PermissionError):self.w.handle(job)
        worker=Desktop(dict(self.cfg,capabilities=['watch','history','runner'],write=False,writeRoots=[]),self.base,self.base)
        self.addCleanup(worker.db.close)
        self.assertFalse(worker.handle(job)['enabled'])
        with self.assertRaises(PermissionError):worker.handle(dict(job,device='other'))
        with self.assertRaises(PermissionError):worker.handle(dict(job,kind='submit',text='no'))

    def test_open_question_and_scoped_queue(self):
        with sqlite3.connect(self.base/'thread_history_1.sqlite') as db:
            q=dict(type='agentMessage',id='need',phase='final_answer',questions=[
                dict(title='Proceed?',options=['Yes',{'label':'No'}])])
            db.execute("insert into thread_items values (?,'t',1002,'need','agentMessage',?,3000)",(self.tid,json.dumps(q)))
        self.assertEqual(next(r for r in self.call('watch')['rows'] if r['id']==self.tid)['state'],'needsInput')
        self.assertEqual(self.call('history')['question']['items'][0]['options'],['Yes','No'])
        with self.assertRaises(PermissionError):self.call('queue',action='list')
        self.w.allowed.add('queue')
        with self.assertRaises(PermissionError):self.call('queue',action='list',chat=self.ids[1])
        with patch('desktop_queue.manage_queue',return_value={'ok':True}):
            self.assertTrue(self.call('queue',action='list')['ok'])

    def test_create_scope(self):
        with self.assertRaises(PermissionError):self.call('create',action='projects')
        self.w.allowed.add('create')
        with sqlite3.connect(self.base/'state_5.sqlite') as db:
            db.executescript('create table projects(id,name,position);create table project_roots(project_id,path,position);')
            db.executemany('insert into projects values(?,?,?)',[('p','project',0),('mix','mixed',1)])
            db.executemany('insert into project_roots values(?,?,?)',[('p',str(self.a),0),('mix',str(self.a),0),('mix',str(self.b),1)])
        selected=self.call('create',action='projects')['projects']
        self.assertEqual([x['pid'] for x in selected],['p'])
        self.assertNotIn(str(self.a),json.dumps(selected))
        self.w.cfg['writeChat']=self.tid
        with self.assertRaises(PermissionError):self.call('create',action='projects')

    def test_isolation(self):
        a=self.call('watch')
        self.assertEqual({r['id'] for r in a['rows']},set(self.ids[:2]))
        self.assertEqual(len({r['pid'] for r in a['rows']}),2)
        self.assertNotIn('rows',self.call('watch',since=a['mark']))
        self.assertEqual(next(r for r in a['rows'] if r['id']==self.ids[1])['state'],'queued')
        for i in self.ids[2:]:
            with self.assertRaises(PermissionError):
                self.call('history',chat=i)
        with self.assertRaises(PermissionError):
            self.call('history',device='another')
        with self.assertRaises(PermissionError):
            self.call('interrupt')

    def test_archives(self):
        self.w.cfg['showArchived']=True
        rows=self.call('watch')['rows']
        self.assertEqual([r['id'] for r in rows if r['arch']],[self.ids[3]])
        self.assertEqual(self.call('submit',chat=self.ids[3])['reason'],'readonly')

    def test_history(self):
        pos=''
        msgs=[]
        while True:
            h=self.call('history',before=pos)
            msgs=h['messages']+msgs
            pos=h['older']
            if not pos:
                break
        self.assertEqual(len(msgs),1000)
        self.assertEqual(len({m['id'] for m in msgs}),1000)
        self.assertNotIn('private',str(msgs))
        self.assertTrue(msgs[9]['steer'])
        self.assertFalse(msgs[0]['steer'])
        self.assertEqual(len(self.call('rounds')),1)

    def test_delegation(self):
        item=dict(type='functionCallOutput',name='send_message_to_thread',namespace='codex_app',
                  output=f'<codex_delegation><source_thread_id>{self.tid}</source_thread_id><input>ok</input></codex_delegation>')
        role,text,meta=project_message(item,True)
        self.assertEqual((role,text,meta['source'],meta['steer']),('Agent','ok',self.tid[:8],True))
        for bad in [dict(kind='private'),dict(namespace='other'),dict(name='shell'),dict(output='bad')]:
            self.assertIsNone(project_message(dict(item,**bad),True))

    def test_file(self):
        path=self.a/'demo.mp4'
        path.write_bytes(b'0'*CHUNK+b'end')
        token=next(iter(self.call('history')['assets']))
        self.assertEqual(self.call('files')[0]['kind'],'视频')
        self.assertEqual(self.call('files')[0]['id'],token)
        self.assertIn('/file/'+token,self.call('history')['messages'][-1]['text'])
        self.assertEqual(base64.b64decode(self.call('file',token=token,offset=CHUNK)['bytes']),b'end')
        with self.assertRaises(PermissionError):
            self.call('file',token=token,chat=self.ids[1])
        with self.assertRaises(ValueError):
            self.call('file',token=token,offset=-1)
        path.write_bytes(b'new')
        with self.assertRaises(PermissionError):
            self.call('file',token=token)
        (self.a/'link.md').symlink_to(path)
        for s in ('../project B/other.md','link.md','.env.md','/etc/passwd','../project A/demo.mp4'):
            with self.assertRaises((KeyError,OSError,ValueError)):
                self.w.assets.metadata(self.tid,self.a,s)

    def test_write(self):
        data=dict(mode='queue',text='hello',request=str(uuid.uuid4()))
        with patch('worker.subprocess.run') as run:
            self.assertFalse(self.call('submit',chat=self.ids[1],**data)['ok'])
            self.assertFalse(self.call('submit',expiresAt=1,**data)['ok'])
            self.assertTrue(self.call('submit',**data)['ok'])
            self.assertTrue(self.call('submit',**data)['recovered'])
            self.assertFalse(self.call('submit',**dict(data,text='changed'))['ok'])
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs['cwd'],self.a)

    def mutate(self,file,statement):
        db=sqlite3.connect(self.base/file)
        try:
            with db:db.execute(statement,(self.tid,))
        finally:db.close()

    def test_expiry_and_legacy(self):
        def submit(**kw):
            return self.call('submit',request=str(uuid.uuid4()),mode='queue',text='fixture',**kw)
        with patch('worker.subprocess.run') as run:
            for expiry in (0,-1,1,1000000000001,'',None,True,float('nan'),float('inf'),'bad'):
                self.assertFalse(submit(expiresAt=expiry)['ok'])
            self.assertFalse(submit(expiresAt=9999999999,expires_at=1)['ok'])
            self.mutate('state_5.sqlite','update threads set creator_user_id=null,creator_account_id=null where id=?')
            self.w.cfg['includeLegacy']=True
            self.assertFalse(submit()['ok'])
            self.assertFalse(next(r for r in self.call('watch')['rows'] if r['id']==self.tid)['canSubmit'])
            run.assert_not_called()

    def test_stale_states_match(self):
        self.mutate('thread_history_1.sqlite',"update thread_turns set status='inProgress' where thread_id=?")
        self.assertEqual(self.call('rounds')[0]['status'],'待核实')
        self.assertEqual(self.call('history')['state'],'unknown')
        self.assertEqual(next(r for r in self.call('watch')['rows'] if r['id']==self.tid)['state'],'unknown')

    def test_restart_asset_version(self):
        from desktop_files import Assets
        p=self.a/'demo.mp4'
        p.write_bytes(b'demo')
        token=self.call('files')[0]['id']
        self.w.assets=Assets(self.cfg['secret'])
        self.assertEqual(self.call('file',token=token)['total'],4)
        p.write_bytes(b'new-version')
        self.w.assets=Assets(self.cfg['secret'])
        self.assertEqual(self.call('file',token=token)['error'],'missing')

    def test_reconnect(self):
        sent=[]
        class Stop:
            def wait(self,n): pass
            def is_set(self): return len(sent)>=4
        def exchange(cfg,b):
            sent.append(b)
            if len(sent) in (1,3):
                raise ConnectionError()
            if len(sent)==2:
                return [dict(id='1',request=json.dumps(dict(kind='diagnostic',device=self.w.device)))]
            return []
        self.w.serve('control',Stop(),exchange)
        self.assertEqual(sent[2],sent[3])
        self.assertTrue(json.loads(gzip.decompress(base64.b64decode(sent[3]['answer'])))['ok'])

class LiveAdapterTests(unittest.TestCase):
    def test_owner_callback_is_not_queue(self):
        import live_reply,threading,time
        from unittest.mock import patch
        case=DesktopTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        out=[]
        t=threading.Thread(target=live_reply.wait,args=(case.base,case.tid,'t',[dict(id='a',title='Choice',options=['red','blue'])],out.append),kwargs={'timeout':4})
        t.start()
        self.addCleanup(t.join,5)
        for i in range(80):
            if live_reply.pending(case.base):break
            time.sleep(.02)
        q=case.call('history')['question']
        args=dict(mode='direct',question=q['key'],turn='t',request=str(uuid.uuid4()),text='',files=[],answers={'a':'red'})
        with patch.object(case.w,'submit') as enqueue:
            self.assertFalse(case.call('submit',chat=case.ids[1],**args)['ok'])
            self.assertTrue(case.call('submit',**args)['ok'])
            self.assertTrue(case.call('submit',**args)['recovered'])
            enqueue.assert_not_called()
        self.assertEqual(out,[{'a':'red'}])
