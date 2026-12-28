import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import mill


def event(**fields):
    data=dict(message_id='om_sample',create_time='1800000000000',chat_type='p2p',
              sender_type='user',sender_id='ou_example',message_type='text',content='/mill',
              type='im.message.receive_v1')
    return dict(data,**fields)


class Lite(unittest.TestCase):
    def test_owner(self):
        seen={}
        for override in [dict(chat_type='group'),dict(sender_id='ou_stranger'),dict(content='/mill run'),
                         dict(sender_type='bot'),dict(message_type='file'),dict(create_time='1'),
                         dict(create_time='1800000150000'),dict(message_id='-unexpected')]:
            self.assertFalse(mill.status(event(**override),'ou_example',seen,1800000000))
        self.assertTrue(mill.status(event(),'ou_example',seen,1800000000))
        self.assertFalse(mill.status(event(),'ou_example',seen,1800000000))

    def test_mixed(self):
        cfg={'sources':{'Mac':{},'WS':{'ssh':'linux'},'Off':{'ssh':'busy'}}}
        def remote(alias):
            if alias=='busy':
                raise subprocess.TimeoutExpired('ssh',1)
            return [['Cursor','abcde01234','unknown']]
        rows=mill.gather(cfg,lambda _: [['Codex','abcde01234','completed']],remote)
        self.assertEqual([r[3] for r in rows],['completed','unknown','offline'])
        self.assertNotEqual(rows[0][:3],rows[1][:3])

    def test_filter(self):
        with self.assertRaises(ValueError):
            mill.remote('-oProxyCommand=echo')
        cfg={'sources':{'WS':{'ssh':'linux'}}}
        for bad in [['Codex','secret','completed'],['Cursor','1111111111','unsafe']]:
            self.assertEqual(mill.gather(cfg,ssh=lambda _:[bad])[0][3],'offline')
        self.assertNotIn('</script><img',mill.board([['</script><img']]))
        self.assertNotIn('/*DATA*/',mill.board([]))

    def test_home(self):
        with tempfile.TemporaryDirectory() as td:
            home=Path(td).resolve()
            project=home/'project'
            project.mkdir()
            logs=home/'.codex/sessions'
            logs.mkdir(parents=True)
            records=[dict(type='session_meta',payload=dict(cwd=str(project),id='00000000-0000-4000-8000-000000000001')),
                     dict(type='response_item',timestamp='2026-01-01T10:00:00Z',
                          payload=dict(type='message',role='user',content=[dict(type='input_text',text='hidden-text')])),
                     dict(type='event_msg',payload=dict(type='task_complete'))]
            (logs/'a.jsonl').write_text('\n'.join(map(json.dumps,records)))
            def run(*args):
                return subprocess.run([sys.executable,'-I','-B',str(mill.HERE/'mill.py'),*args],
                         capture_output=True,text=True,env=dict(os.environ,HOME=td,USERPROFILE=td,TMPDIR=td,TEMP=td,TMP=td))
            first=run('init','--project',str(project))
            self.assertEqual(first.returncode,0,first.stderr)
            self.assertNotEqual(run('init','--project',str(project)).returncode,0)
            self.assertEqual(run('board').returncode,0)
            html=next(home.glob('mill-*/index.html')).read_text(encoding='utf8')
            self.assertIn('completed',html)
            self.assertNotIn('hidden-text',html)
            self.assertNotIn(str(project),html)
            self.assertNotEqual(run('bot').returncode,0)

    def test_mock_cli(self):
        import io
        from unittest.mock import MagicMock
        child=MagicMock()
        child.__enter__.return_value=child
        child.stdout=io.BytesIO(b'bad json\n'+b'\n'.join(json.dumps(e).encode() for e in
            [event(sender_id='ou_unknown'),event(),event(),event(chat_type='group')]))
        cfg=dict(owner='ou_example',profile='mill-example')
        with patch.object(mill.subprocess,'Popen',return_value=child), \
             patch.object(mill.subprocess,'run') as send, patch.object(mill.time,'time',return_value=1800000000), \
             patch.object(mill,'gather',return_value=[['node','Codex','aabbcc1234','inProgress','集成测试','回归']]),self.assertRaises(SystemExit):
            mill.bot(cfg)
        send.assert_called_once()
        self.assertIn('om_sample',send.call_args.args[0])
        body=send.call_args.kwargs['input'].decode()
        self.assertIn('aabbcc1234',body)
        self.assertNotIn('集成测试',body)
        self.assertNotIn('回归',body)

    def test_cursor_isolated_service(self):
        from cursor_reader import transcript_root
        with tempfile.TemporaryDirectory() as d:
            home=Path(d).resolve()
            project=home/'example'
            project.mkdir()
            transcripts=home/'.cursor/projects'/transcript_root(project).parent.name/'agent-transcripts'
            tid='00000000-0000-4000-8000-000000000003'
            folder=transcripts/tid
            folder.mkdir(parents=True)
            (folder/(tid+'.jsonl')).write_text(json.dumps(dict(role='assistant',message=dict(content=[dict(type='text',text='private-content')]))))
            env=dict(os.environ,HOME=str(home),USERPROFILE=str(home))
            def run(script,*args):
                return subprocess.run([sys.executable,'-IB',str(mill.HERE/script),*args],env=env,capture_output=True,text=True)
            self.assertEqual(run('mill.py','init','--agent','cursor','--project',str(project)).returncode,0)
            base=home/'.feishu-orchestra'
            base.mkdir(mode=0o700)
            profile=base/'test'
            profile.mkdir(mode=0o700)
            cfg=dict(agent='cursor',root=str(project),transcripts=str(transcripts),secret='test',key='fixture',
                     write=False,capabilities=['watch','history'])
            file=profile/'worker.json'
            file.write_text(json.dumps(cfg))
            file.chmod(0o600)
            result=run('cursor_service.py','check','--profile','test')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertNotIn('private-content',result.stdout)
            cfg.update(write=True)
            file.write_text(json.dumps(cfg))
            self.assertNotEqual(run('cursor_service.py','check','--profile','test').returncode,0)
