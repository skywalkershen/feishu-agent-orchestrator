"""No account, no live app. Browser and workers reach the coordinator only through the test mailbox."""
from pathlib import Path
from unittest.mock import patch
import json,os,shutil,subprocess,sys,tempfile,threading,time,hashlib,secrets
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SK=ROOT/'skills/feishu-agent-orchestrator'
sys.path.insert(0,str(SK/'scripts'))
import cloud_build,cloud_link
from orchestra_server import Hub
from orchestra_store import uid,sha
from orchestra_node import post,Node
def wait(fn,seconds=40):
    until=time.time()+seconds
    while time.time()<until:
        if fn():return
        time.sleep(.2)
    raise RuntimeError('timeout')
def trial(tmp):
    js=cloud_build.module_js()
    # The fixture preloads the same local modules as browser globals.
    js='\n'.join(line for line in js.splitlines() if not line.startswith('import '))
    js=js.replace("import('mermaid')","new Promise(resolve=>{const s=document.createElement('script');s.src='/graph.js';s.onload=()=>resolve({default:window.mermaid});document.head.append(s)})")
    js="""window.orchestraPost=async(body,signal)=>(await fetch('/api/orchestra',{method:'POST',headers:{'Content-Type':'application/json','X-Orchestra':'1'},body:JSON.stringify(body),signal})).json()
    """+js
    (tmp/'ui.js').write_text(js)
    proc=subprocess.Popen(['node',str(HERE/'mail.mjs'),str(tmp)])
    try:
        wait(lambda:(tmp/'port').is_file() or proc.poll()!=None)
        url='http://127.0.0.1:'+(tmp/'port').read_text()
        h=Hub(tmp,{'cloud':{'proof':'fixture-proof'}})
        def send(cfg,lane,body):return post(url,'/'+lane,body)
        cloud_link.send=send
        bridge=cloud_link.Bridge(h)
        end=threading.Event()
        def pump():
            while not end.is_set():
                try:bridge.step();h.tick()
                except Exception:
                    if not end.is_set():raise
        threading.Thread(target=pump,daemon=True).start()
        wait(lambda:has_mark(h))
        script=tmp/'fixture'
        shutil.copyfile(ROOT/'tools/fixture_agent.py',script)
        script.chmod(0o700)
        configs={}
        for alias in ('mac','linux','hub'):
            folder=tmp/alias
            folder.mkdir(mode=0o700)
            cfg=dict(agent='stdio',root=str(folder),exe=str(script),write=True,secret=secrets.token_hex(32),
                     capabilities=['watch','history','submit','result','reference'],cloud={'key':'fake'})
            configs[alias]=cfg
            status=cloud_link.node(cfg,'/join',dict(secret=cfg['secret'],alias=alias,agent='stdio',caps=cfg['capabilities'],code=h.ticket('join',600)))
            assert status=={'status':'pending'}
            h.manage(sha(cfg['secret']),'approve')
            node=Node(cfg,folder)
            def cycle(n):
                while not end.is_set():
                    try:more=n.cycle(time.time())
                    except Exception:
                        if not end.is_set():raise
                        return
                    if not more:time.sleep(.25)
            threading.Thread(target=cycle,args=(node,),daemon=True).start()
        wait(lambda:sum(len(d['rows']) for d in h.fleet())==1530)
        print('Three outbound adapters enrolled via SQL relay PASS',flush=True)
        if '--browser' in sys.argv:
            subprocess.run(['node',str(ROOT/'tools/browser.cjs')],input=json.dumps(dict(url=url,one='discard',two='discard',cloud=True)).encode(),check=True,timeout=160)
        else:
            text='mac/c0 client\nlinux/c0 server\n=> hub/c0 merge'
            answer=post(url,'/host',dict(proof='fixture-proof',ping=True))
            assert answer['verified']
            h.launch(uid(),text,h.plan(text)['revision'])
        wait(lambda:h.flows() and h.flows()[0]['state']=='completed')
        assert h.flows()[0]['nodes'][-1]['result']=='result-hub'
        assert all(len((tmp/a/'count').read_text().splitlines())==1 for a in configs)
        print('Cloud transport: 2 -> 1, all exact replies, one dispatch each PASS',flush=True)
    finally:
        if 'end' in locals():end.set()
        proc.terminate();proc.wait(timeout=6)
def has_mark(h):
    h.tick()
    with h.tx() as c:return c.execute("select 1 from checks where kind='cloudPoll'").fetchone()
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as name:trial(Path(name).resolve())
