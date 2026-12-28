"""Optional official queue operations on scoped desktop threads only."""
from contextlib import contextmanager
import json, os, time

class Unavailable(Exception):
    pass

class Client:
    def __init__(self, process):
        self.p = process

        self.serial = 0

    def send(self,msg):
        self.p.send(json.dumps(msg))

    def request(self,method,params,timeout=6):
        self.serial += 1
        self.send(dict(id=self.serial,method=method,params=params))
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            msg=json.loads(self.p.recv(timeout=max(0,deadline-time.monotonic())))
            if 'method' in msg or msg.get('id')!=self.serial:
                continue
            if 'error' in msg:
                raise Unavailable(method+' '+str(msg['error'].get('code')))
            return msg['result']
        raise Unavailable('timeout')

# Short-lived stdio client for Codex's shared queue only. Never load, resume or run a turn.
@contextmanager
def queue_client(exe):
    import subprocess,selectors
    with subprocess.Popen([exe,'app-server','--listen','stdio://'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,bufsize=0) as proc:
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout,selectors.EVENT_READ)
            class Pipe:
                buf=b''
                def send(self,data):
                    packet=(data+'\n').encode()
                    while packet:packet=packet[os.write(proc.stdin.fileno(),packet):]
                def recv(self,timeout):
                    deadline=time.monotonic()+timeout
                    while b'\n' not in self.buf:
                        if not selector.select(max(0,deadline-time.monotonic())):raise Unavailable('timeout')
                        chunk=os.read(proc.stdout.fileno(),65536)
                        if not chunk or len(self.buf)>8388608:raise Unavailable('output')
                        self.buf+=chunk
                    line,self.buf=self.buf.split(b'\n',1)
                    return line
            try:
                rpc=Client(Pipe())
                rpc.request('initialize',dict(clientInfo=dict(name='feishu_queue',version='1.0.0'),capabilities=dict(experimentalApi=True)))
                rpc.send(dict(method='initialized'))
                yield rpc
            finally:
                proc.terminate()
                try:proc.wait(timeout=1)
                except subprocess.TimeoutExpired:proc.kill()

def manage_queue(row,job,exe):
    """Operate on an exact, still-pending entry. Never execute a turn or write Codex SQLite."""
    import hashlib
    tid=row['id']
    if row['arch'] or row.get('canSubmit') is False:raise PermissionError()
    op=job.get('action','list')
    if op not in ('list','edit','delete'):raise ValueError()
    def unpack(item):
        parts=item['input']
        texts=[x.get('text','') for x in parts if x.get('type')=='text']
        simple=len(parts)==len(texts)==1 and not parts[0].get('text_elements') and not parts[0].get('textElements')
        raw='\n'.join(texts)
        text,sep,files=raw.partition('\n\n以下是我从飞书追加的本机附件，请按需读取图片或视频。')
        token=hashlib.sha256(json.dumps([tid,item],sort_keys=True).encode()).hexdigest()
        return dict(id=item['id'],token=token,text=text[:6000],editable=simple and len(text)<=6000,
                    attachments=len(parts)-len(texts)+files.count('附件 · ')),sep+files
    with queue_client(exe) as rpc:
        def call(name,**args):
            return rpc.request('thread/queue/'+name,dict(threadId=tid,**args))
        cursor=None
        items=[]
        for _ in range(16):
            page=call('list',limit=16,cursor=cursor)
            for item in page['data']:
                public,suffix=unpack(item)
                if op=='list':
                    items.append(public)
                elif public['id']==job.get('id') and public['token']==job.get('token'):
                    if op=='delete':
                        done=call('delete',queuedSubmissionId=public['id'])['deleted']
                        return dict(ok=done,reason='' if done else 'stale')
                    text=job.get('text')
                    if not public['editable'] or not isinstance(text,str) or not 0<len(text.strip())<=6000 or '\0' in text:
                        return dict(ok=False,reason='invalid')
                    value=text.strip()+suffix
                    new=call('update',queuedSubmissionId=public['id'],input=[dict(type='text',text=value)])['queuedSubmission']
                    return dict(ok=new['id']==public['id'] and new['input'][0]['text']==value)
            cursor=page.get('nextCursor')
            if not cursor:break
        return dict(ok=True,items=items,truncated=bool(cursor)) if op=='list' else dict(ok=False,reason='stale')
