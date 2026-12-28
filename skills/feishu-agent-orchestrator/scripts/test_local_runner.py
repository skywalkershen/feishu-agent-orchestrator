import json,os,sys,time,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import local_runner as r
import runner_profiles as profiles

class Runner(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        # A final task receipt can precede exit of the queue supervisors.
        # Wait for each real child before removing its SQLite working tree.
        start_process=r.subprocess.Popen
        def tracked(*args,**kwargs):
            proc=start_process(*args,**kwargs)
            self.addCleanup(proc.wait,timeout=35)
            return proc
        guard=patch.object(r.subprocess,'Popen',side_effect=tracked)
        guard.start()
        self.addCleanup(guard.stop)
        self.folder=Path(t.name).resolve()
        self.root=self.folder/'sample'
        self.root.mkdir(mode=0o700)
        self.exe=self.folder/'cli'
        self.exe.write_text('#!'+sys.executable+'''
import sys,json,os,time
prompt=sys.stdin.read()
assert "ORCHESTRA_RUN_KEY" in os.environ and "UNRELATED_SECRET" not in os.environ
assert os.environ["ORCHESTRA_RUN_KEY"] not in str(sys.argv)
assert "--sandbox" in sys.argv
if prompt.endswith("full-test"):
    assert "danger-full-access" in sys.argv and any(x.startswith("shell_environment_policy.set=") for x in sys.argv)
else:assert "read-only" in sys.argv
def send(t,**kwargs):print(json.dumps(dict(type=t,**kwargs)),flush=True)
send('turn.started')
send('item.completed',item={'type':'command_execution','aggregated_output':'never shown'})
if prompt=='wait':time.sleep(30)
if prompt=='failed':send('turn.failed');sys.exit(1)
if prompt=='uncertain':sys.exit()
send('item.completed',item=dict(type='agent_message',text=prompt+os.environ['ORCHESTRA_RUN_KEY']))
send('turn.completed')
''')
        self.exe.chmod(0o700)
        self.file=self.folder/'runner.json'
        self.file.write_text(json.dumps(dict(enabled=True,codex=str(self.exe),timeout=20,
            projects=[dict(root=str(self.root),name='demo',mode='read-only')])))
        self.file.chmod(0o600)
        profiles.cg.Gateway(self.folder/'runner-gateways.json').register('lab','https://example.invalid/v1',['m1','m2'],'m1',key='secure-key',effort='low')
        self.index=self.do('list')
    def do(self,act,**kw):return r.handle(self.folder,dict(kind='runner',action=act,**kw))
    def start(self,text,key=None):
        return self.do('start',scope=self.index['projects'][0]['scope'],revision=self.index['settings']['revision'],request=key or str(uuid.uuid4()),text=text)['task']
    def wait(self,task,state):
        until=time.time()+8
        while time.time()<until:
            obj=self.do('get',request=task['id'])['task']
            if obj['state']==state:return obj
            time.sleep(.08)
        self.fail(str(obj))
    def test_process_and_confirmation(self):
        with patch.dict(os.environ,UNRELATED_SECRET='bad'):
            a=self.start('wait')
            self.wait(a,'running')
            b=self.start('cancel');c=self.start('ok')
            self.assertEqual(self.do('stop',request=b['id'])['task']['state'],'stopped')
            self.assertEqual(self.do('stop',request=a['id'])['task']['state'],'stopping')
            self.wait(a,'stopped')
            self.assertIsNone(self.wait(b,'stopped')['started'])
            self.assertEqual(self.wait(c,'completed')['output'],'ok[隐藏]')
            self.assertEqual(self.do('stop',request=c['id'])['task']['state'],'completed')
    def test_local_consent_only(self):
        job=dict(kind='runner',action='start',scope=self.index['projects'][0]['scope'],
                 revision=self.index['settings']['revision'],request=str(uuid.uuid4()),text='full-test')
        with self.assertRaises(ValueError):r.handle(self.folder,dict(job,approved_full=True))
        with self.assertRaises(PermissionError):r.handle(self.folder,job,device='linux',approved_full=True)
        task=r.handle(self.folder,job,approved_full=True)['task']
        self.assertEqual(self.wait(task,'completed')['mode'],'danger-full-access')
        with self.assertRaises(PermissionError):r.handle(self.folder,job)
        self.assertEqual(self.wait(self.start('next'),'completed')['mode'],'read-only')
    def test_fail_closed(self):
        self.wait(self.start('uncertain'),'unknown')
        self.wait(self.start('failed'),'failed')
        self.assertNotIn('secure-key',json.dumps(self.do('list')))
    def test_replay(self):
        with patch.object(r,'launch') as spawn:
            a=self.start('one')
            self.start('one',a['id'])
            with self.assertRaises(PermissionError):self.start('two',a['id'])
            self.assertEqual(spawn.call_count,1)
            self.assertEqual(len(self.do('list')['tasks']),1)
            self.file.unlink()
            r.drain(self.folder)
            self.wait(a,'failed')
    def test_no_elevation(self):
        with self.assertRaises(PermissionError):self.do('list',device='other')
        for arg in ('cwd','exe','key','url','args','pid','mode'):
            with self.assertRaises(ValueError):self.do('list',**{arg:'other'})
        with self.assertRaises(PermissionError):self.do('start',scope='a'*24,revision=self.index['settings']['revision'],text='x',request=str(uuid.uuid4()))
        self.file.chmod(0o644)
        self.assertFalse(self.do('list')['enabled'])
    def test_stale_settings(self):
        with patch.object(r,'launch') as spawn:
            a=self.start('test')
            settings=dict(gateway='lab',model='m2',revision=self.index['settings']['revision'],effort='high')
            self.do('settings',**settings)
            self.assertEqual(self.do('get',request=a['id'])['task']['model'],'m1')
            with self.assertRaises(PermissionError):self.do('settings',**settings)
            self.assertEqual(self.do('start',scope=self.index['projects'][0]['scope'],revision=settings['revision'],text='z',request=str(uuid.uuid4()))['reason'],'changed')
            self.assertEqual(spawn.call_count,1)
    def test_recovery(self):
        with patch.object(r,'launch'):
            a=self.start('one');b=self.start('two')
            with r.database(self.folder) as db:
                db.execute("update runs set state='running' where id=?",(a['id'],))
                db.execute("update runs set created=1 where id=?",(b['id'],))
            r.drain(self.folder)
            self.wait(a,'unknown');self.wait(b,'expired')
