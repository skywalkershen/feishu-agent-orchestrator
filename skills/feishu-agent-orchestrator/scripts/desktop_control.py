"""Optional official local server. Never acquire a writer, forge approval or resume."""
import hashlib,json,os,time
from pathlib import Path
from desktop_queue import Client
from orchestra_store import require

def apply(node,tid,job):
    require(node.cfg['agent']=='codex' and 'steer' in node.caps)
    path=Path.home()/'.codex/app-server-control/app-server-control.sock'
    if not path.is_socket():return dict(ok=False,reason='offline')
    dest=path.resolve(strict=True)
    if path.is_symlink():
        require(dest.parent in [Path('/private/tmp')/('codex-daemon-'+str(os.getuid())),Path('/tmp')/('codex-daemon-'+str(os.getuid()))])
    for p in (path.parent,dest,dest.parent):
        st=p.lstat()
        require(st.st_uid==os.getuid() and not st.st_mode&0o022)
    from websockets.sync.client import unix_connect
    with unix_connect(str(dest),open_timeout=3,close_timeout=1,max_size=32*1024*1024) as ws:
        rpc=Client(ws)
        rpc.request('initialize',dict(clientInfo=dict(name='orchestra',version='1.0.0'),capabilities=dict(experimentalApi=True)))
        rpc.send(dict(method='initialized'))
        thread=rpc.request('thread/read',dict(threadId=tid,includeTurns=False))['thread']
        require(thread['id']==tid)
        status=thread['status']
        if status['type']=='notLoaded':return dict(ok=False,reason='writer')
        if job['kind']=='queue':
            require(status['type']=='idle')
            page=rpc.request('thread/queue/list',dict(threadId=tid,limit=2))
            require(len(page['data'])==1 and not page.get('nextCursor'))
            item=page['data'][0]
            require(item['id']==job['id'] and hashlib.sha256(json.dumps([tid,item],sort_keys=True).encode()).hexdigest()==job['token'])
            prior=node.raw(kind='history',chat=tid)
            require(prior['turn']==job['prior'] and not prior.get('question'))
            turn=rpc.request('thread/queue/start',dict(threadId=tid,queuedSubmissionId=item['id']))['turn']['id']
            require(turn and turn!=prior['turn'])
            return dict(ok=True,turn=turn,delivery='starting')
        require(status['type']=='active' and not status.get('activeFlags'))
        turn=job['turn']
        last=rpc.request('thread/turns/list',dict(threadId=tid,limit=1,sortDirection='desc'))['data'][0]
        require(last['id']==turn and last['status']=='inProgress')
        if job['kind']=='interrupt':
            require(rpc.request('turn/interrupt',dict(threadId=tid,turnId=turn))=={})
            return dict(ok=True,delivery='stopping')
        require(job.get('mode')=='steer' and not job.get('files') and 0<len(job['text'])<=6000)
        result=rpc.request('turn/steer',dict(threadId=tid,expectedTurnId=turn,input=[dict(type='text',text=job['text'])]))
        return dict(ok=result.get('turnId')==turn,delivery='steered')
