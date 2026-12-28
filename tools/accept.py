"""Isolated home, loopback, one host, three real worker processes, synthetic stdio."""
from pathlib import Path
import json,os,socket,subprocess,sys,tempfile,time,shutil
ROOT=Path(__file__).resolve().parents[1]
S=ROOT/'skills/feishu-agent-orchestrator/scripts'
sys.path.insert(0,str(S))
from orchestra_node import post
from orchestra_store import Store,uid
from orchestra import read
def wait(fn,timeout=30):
    until=time.time()+timeout
    while time.time()<until:
        if fn():return
        time.sleep(.3)
    raise RuntimeError('fixture timeout')
def trial(base):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    url='http://127.0.0.1:'+str(port)
    env=dict(os.environ,HOME=str(base),PYTHONDONTWRITEBYTECODE='1')
    script=base/'fixture'
    shutil.copyfile(ROOT/'tools/fixture_agent.py',script)
    script.chmod(0o700)
    children=[]
    def cmd(*args,run=False):
        argv=[sys.executable,'-B',str(S/'orchestra.py'),*args]
        if run:
            proc=subprocess.Popen(argv,env=env,cwd=base)
            children.append(proc)
            return proc
        subprocess.run(argv,env=env,cwd=base,check=True)
    def stop(p):
        if p.poll() is None:
            p.terminate();p.wait(timeout=8)
    try:
        cmd('init','--local','--port',str(port))
        cmd('init','--local','--port',str(port))
        cmd('run',run=True)
        host=base/'.orchestra'/'host'
        s=Store(host)
        for a in ['mac','linux','hub']:
            (base/a).mkdir()
            args=['add','--alias',a,'--root',str(base/a),'--agent','stdio','--exe',str(script),'--access','operate','--reference']
            cmd(*args);cmd(*args)
            cmd('run','--alias',a,run=True)
        wait(lambda:len([d for d in s.fleet() if d['online'] and len(d['rows'])==510])==3)
        print('Empty home, repeat install and 3 outbound processes PASS',flush=True)
        if '--browser' in sys.argv:
            subprocess.run(['node',str(ROOT/'tools/browser.cjs')],input=json.dumps(dict(url=url,one=s.ticket(),two=s.ticket())).encode(),check=True,timeout=145)
        else:
            text='mac/c0 client\nlinux/c0 server\n=> hub/c0 merge'
            plan=s.plan(text)
            key=uid()
            s.launch(key,text,plan['revision'])
            s.launch(key,text,plan['revision'])
        wait(lambda:s.flows() and s.flows()[0]['state']=='completed')
        assert all(len((base/a/'count').read_text().splitlines())==1 for a in ('mac','linux','hub'))
        flow=s.flows()[0]
        assert flow['nodes'][-1]['result']=='result-hub'
        print('3 exact matching results, one dispatch per target, no duplicate PASS')
        node=read(base/'.orchestra/linux/node.json')
        stop(children[2])
        s.manage(next(d['id'] for d in s.fleet() if d['alias']=='linux'),'revoke')
        try:post(url,'/worker',dict(secret=node['secret'],probe=True))
        except PermissionError:print('HTTP revoked worker rejected PASS')
        else:raise AssertionError('revoked credential accepted')
        from mixed import mixed
        mixed(base,s,cmd,wait)
    finally:
        for p in children[::-1]:stop(p)
if __name__=='__main__':
    from tenant import exercise
    exercise(S,wait)
    with tempfile.TemporaryDirectory() as tmp:trial(Path(tmp).resolve())
