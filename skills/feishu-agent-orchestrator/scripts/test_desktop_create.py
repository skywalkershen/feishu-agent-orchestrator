import json,sqlite3,tempfile,unittest,uuid
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch
import desktop_create as dc

class Create(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve()
        self.db=self.root/'receipts.db'
        self.job=dict(kind='create',action='start',pid='public',title='test',text='check',request=str(uuid.uuid4()),revision='r')
        self.projects=lambda:{'public':('internal','Project',str(self.root),'r')}
        self.tid=str(uuid.uuid4())
        self.calls=[]
        self.wake=Mock(return_value=True)
        self.verify=Mock(return_value=True)
        self.lost=False

    def request(self,op,params,*args):
        self.calls.append(op)
        if op=='account/read':return {'account':{'type':'chatgpt'}}
        if op=='project/read':return {'project':{'id':'internal','roots':[{'path':str(self.root)}]}}
        if op=='thread/start':
            self.assertEqual(params,dict(projectId='internal',historyMode='paginated',ephemeral=False,cwd=str(self.root)))
            return {'thread':dict(params,id=self.tid,source='vscode',originator=getattr(self,'origin',None))}
        self.assertEqual(params['threadId'],self.tid)
        if op=='thread/name/set':return {}
        if op=='thread/queue/add':
            if self.lost:raise TimeoutError()
            return {'queuedSubmission':{'clientUserMessageId':self.job['request']}}
        self.fail('unexpected request')

    def send(self,**kwargs):
        return dc.create(dict(self.job,**kwargs),self.db,self.projects,lambda:nullcontext(self),self.verify,self.wake)

    def test_background_origin_needs_receipt(self):
        self.origin='feishu_queue'
        self.assertFalse(dc.registered_ids(self.db))
        self.assertEqual(self.send()['delivery'],'queued')
        self.assertEqual(dc.registered_ids(self.db),{self.tid})
    def test_foreign_origin_is_rejected(self):
        self.origin='unrelated'
        self.assertEqual(self.send()['reason'],'unsupported')
        self.assertFalse(dc.registered_ids(self.db))
        self.assertNotIn('thread/queue/add',self.calls)
    def test_once(self):
        self.assertEqual(self.send()['delivery'],'queued')
        self.assertTrue(self.send()['recovered'])
        self.assertEqual(self.send(text='changed')['reason'],'conflict')
        self.assertEqual(self.calls.count('thread/start'),1)
        self.assertEqual(self.calls.count('thread/queue/add'),1)
        self.wake.assert_called_once_with(self.tid)
    def test_empty(self):
        self.assertEqual(self.send(text='',title='')['delivery'],'empty')
        self.assertTrue(dc.waiting_for_first(self.db,self.tid))
        self.assertNotIn('thread/queue/add',self.calls)
        self.wake.assert_not_called()
    def test_guard(self):
        self.assertEqual(self.send(revision='moved')['reason'],'stale')
        self.assertEqual(self.send(pid='no')['reason'],'stale')
        self.assertEqual(self.send(cwd='/tmp')['reason'],'invalid')
        self.assertEqual(self.send(text='x'*6001)['reason'],'invalid')
        self.assertEqual(self.calls,[])
        self.verify.return_value=False
        with patch.object(dc.time,'sleep'):
            self.assertEqual(self.send()['reason'],'account')
        self.assertNotIn('thread/queue/add',self.calls)
    def test_unconfirmed(self):
        self.lost=True
        self.assertEqual(self.send()['delivery'],'unconfirmed')
        self.assertTrue(self.send()['recovered'])
        self.assertEqual(self.calls.count('thread/queue/add'),1)
        self.wake.assert_not_called()
    def test_no_desktop(self):
        self.wake.return_value=False
        self.assertEqual(self.send()['delivery'],'wakePending')
    def test_scope(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript('create table projects(id,name,position);create table project_roots(project_id,path,position);insert into projects values("p","test",0)')
        db.execute('insert into project_roots values(?,?,0)',('p',str(self.root)))
        self.assertFalse(dc.choices(db,lambda p,r:p,set()))
        choices=dc.choices(db,lambda p,r:p,{str(self.root)})
        self.assertIn('p',choices)
        value=dc.create(dict(kind='create',action='projects'),self.db,lambda:choices,None,None,None)
        self.assertNotIn(str(self.root),json.dumps(value))
