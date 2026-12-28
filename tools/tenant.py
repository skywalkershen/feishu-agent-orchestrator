#!/usr/bin/env python3
"""Private installation rehearsal. A fake CLI, a real bot listener and HTTP host."""
import http.client,json,os,secrets,shutil,socket,subprocess,sys,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs

def cli():
    base=Path.home()
    assert base==Path(__file__).resolve().parent and (base/'fixture-only').is_file()
    a=sys.argv[1:]
    def show(x):print(json.dumps(x),flush=True)
    def once(name):(base/name).touch(exist_ok=False)
    if a==['profile','list']:
        show([dict(name='mill-fresh',appId='synthetic')] if (base/'created').exists() else [])
        return
    if a==['config','init','--new','--name','mill-fresh','--brand','feishu']:
        once('created')
        return
    assert a[:2]==['--profile','mill-fresh']
    a=a[2:]
    if a[:2]==['auth','status']:
        show(dict(verified=(base/'authorized').exists(),identities=dict(user=dict(openId='ou_test'))))
    elif a[:2]==['auth','login']:once('authorized')
    elif a[:2]==['api','GET']:show(dict(ok=True,data=dict(open_id='ou_bot')))
    elif a[:2]==['application','+slash-command-create']:once('slash')
    elif a[:2]==['event','consume']:
        if '--dry-run' in a:return
        for name in ['foreign','entry','approve']:
            path=base/name
            for _ in range(250):
                if os.getppid()==1:return
                if path.exists():break
                time.sleep(.08)
            else:return
            show(dict(type='im.message.receive_v1',sender_type='user',sender_id='ou_test' if name!='foreign' else 'ou_other',
                      message_type='text',message_id='om_'+name,chat_type='p2p',create_time=int(time.time()*1000),content=path.read_text()))
    elif a[:2]==['im','+messages-send']:
        assert a[a.index('--user-id')+1]=='ou_test'
        assert json.load(sys.stdin)['config']['update_multi']
        with (base/'sent').open('a') as f:f.write('1\n')
        show(dict(ok=True,data=dict(message_id='om_card')))
    elif a[:3]==['im','messages','patch']:
        card=json.loads(json.load(sys.stdin)['content'])
        assert card['config']['update_multi'] and 'om_card' in a
        (base/'temp').write_text(card['elements'][1]['actions'][0]['url'])
        os.replace(base/'temp',base/'url')
        show(dict(ok=True))
    else:raise AssertionError('unexpected fake command')

def managed(work):
    with tempfile.TemporaryDirectory() as name:
        base=Path(name).resolve()
        (base/'fixture-only').touch()
        fake=base/'lark-cli'
        shutil.copyfile(Path(__file__),fake)
        fake.chmod(0o700)
        env=dict(os.environ,HOME=str(base),PATH=str(base)+os.pathsep+os.environ['PATH'])
        cmd=[sys.executable,'-B',str(work/'orchestra.py')]
        def run(*args):
            return subprocess.run(cmd+list(args),cwd=base,env=env,capture_output=True,text=True,timeout=10)
        init=['init','--profile','mill-fresh','--create-app','--authorize']
        for _ in range(2):
            result=run(*init)
            assert result.returncode==0 and 'cloud_setup.py' in result.stdout,result.stderr
        cfg=json.loads((base/'.orchestra/host/host.json').read_text())
        assert cfg['managed'] and 'cloud' not in cfg and 'owner' in cfg
        assert run('run').returncode and run('init','--local').returncode
        assert not (base/'sent').exists()
        print('Fresh managed init, repeat and pre-activation blocking PASS')

def exercise(work,wait):
    managed(work)
    with tempfile.TemporaryDirectory() as name,socket.socket() as sock:
        base=Path(name).resolve()
        (base/'fixture-only').touch()
        fake=base/'lark-cli'
        shutil.copyfile(Path(__file__),fake)
        fake.chmod(0o700)
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1];sock.close()
        env=dict(os.environ,HOME=str(base),PATH=str(base)+os.pathsep+os.environ['PATH'])
        origin='https://isolated.invalid'
        cmd=[sys.executable,'-B',str(work/'orchestra.py')]
        for _ in range(2):
            subprocess.run(cmd+['init','--port',str(port),'--origin',origin,'--profile','mill-fresh','--create-app','--authorize','--slash'],
                           cwd=base,env=env,check=True,stdout=subprocess.DEVNULL)
        for flag in ['created','authorized','slash']:assert (base/flag).is_file()
        proc=subprocess.Popen(cmd+['run'],cwd=base,env=env)
        def request(path,body,token='',expected=200):
            conn=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
            try:
                conn.request('POST',path,json.dumps(body),{'Content-Type':'application/json','Origin':origin,'Authorization':'Bearer '+token})
                res=conn.getresponse()
                assert res.status==expected,(path,res.status)
                return json.loads(res.read())
            finally:conn.close()
        try:
            for name in ['foreign','entry']:(base/name).write_text('工作台')
            wait(lambda:(base/'url').exists(),12)
            link=urlsplit((base/'url').read_text())
            assert link.hostname=='isolated.invalid'
            login=dict(ticket=parse_qs(link.fragment)['ticket'][0])
            challenge=request('/login',login)
            request('/login',login,expected=403)
            assert request('/login',dict(handle=challenge['handle']))=={}
            (base/'answer').write_text('批准登录 '+challenge['code'])
            os.replace(base/'answer',base/'approve')
            wait(lambda:(base/'sent').read_text().count('\n')==2,10)
            token=request('/login',dict(handle=challenge['handle']))['session']
            request('/api',dict(op='home'),expected=403)
            invite=request('/api',dict(op='invite'),token)['code']
            secret=secrets.token_hex(32)
            join=dict(secret=secret,code=invite,alias='extra',agent='stdio',caps=['history','watch'])
            assert request('/join',join)['status']=='pending'
            probe=dict(secret=secret,probe=True)
            request('/worker',probe,expected=403)
            request('/join',dict(join,secret=secrets.token_hex(32),alias='other'),expected=403)
            device=request('/api',dict(op='home'),token)['fleet'][0]['id']
            request('/api',dict(op='approve',device=device),token)
            request('/worker',probe)
            request('/api',dict(op='revoke',device=device),token)
            request('/worker',probe,expected=403)
            print('Simulated tenant PASS: one wizard + owner login + slash on two installs, private event, card PATCH, browser challenge, join / approve / revoke over real loopback HTTP')
        finally:
            proc.terminate();proc.wait(timeout=5)
if __name__=='__main__':cli()
