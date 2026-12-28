"""Outbound-only adapter. Relay data cannot select executables, roots or keys."""
import base64,http.client,json,os,re,sqlite3,time,uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from orchestra_store import valid,sha,dump,require
from worker import Worker,CLI_NAMES,CHUNK
from linux_worker import Desktop,clean

def origin(value):
    u=urlsplit(value)
    require(u.hostname and not u.username and not u.password and not u.query and not u.fragment and not u.path)
    require(u.scheme=='https' or (u.scheme=='http' and u.hostname=='127.0.0.1'))
    return u

def post(url,path,body):
    u=origin(url)
    client=http.client.HTTPSConnection if u.scheme=='https' else http.client.HTTPConnection
    conn=client(u.hostname,u.port,timeout=18)
    try:
        conn.request('POST',path,dump(body).encode(),{'Content-Type':'application/json'})
        res=conn.getresponse()
        if res.status==403:raise PermissionError()
        if res.status!=200:raise ConnectionError(res.status)
        return json.loads(res.read(5000000))
    finally:conn.close()

def exact(messages,code,latest):
    hit=None
    for m in messages:
        if m['role']=='我' and sha(m['text'])==code:
            hit=m.get('roundKey')
        elif hit and m.get('roundKey')==hit and m['role'] not in ('我','Agent','进度') and m.get('final',True) and latest=='completed':
            return dict(state='completed',turn=hit,text=m['text'])
    return dict(state=latest if hit and latest in ('inProgress','needsInput','failed','interrupted') else 'queued',turn=hit or '')

class Node:
    def __init__(self,cfg,folder,adapter=None):
        self.cfg,self.folder=cfg,folder
        self.device=sha(cfg['secret'])
        self.caps=set(cfg['capabilities'])
        self.adapter=adapter or (Desktop if cfg.get('roots') else Worker)(cfg,folder)
        with self.db() as db:
            db.execute("create table if not exists outgoing(id text primary key,chat text,hash text,at real)")
            db.execute("create table if not exists answers(id text primary key,body text)")
    def db(self):return sqlite3.connect(self.folder/'node.sqlite')
    def raw(self,**job):return self.adapter.handle(dict(job,device=self.device))
    def rows(self):
        rows=self.raw(kind='watch')['rows']
        result=[]
        for r in rows:
            if self.cfg.get('chats') and r['id'] not in self.cfg['chats']:continue
            r['canSubmit']=bool(r.get('canSubmit',True) and not r.get('arch') and 'submit' in self.caps and self.cfg['write'])
            result.append(r)
        return result
    def inspect(self,tid,request=None):
        if request:
            with closing(self.db()) as db:
                row=db.execute("select hash from outgoing where id=? and chat=?",(request,tid)).fetchone()
            require(row)
        if isinstance(self.adapter,Desktop):
            with closing(self.adapter.connect()) as db:
                _,_,current,_=next(self.adapter.catalog_rows(db,tid))
                sql="""select i.item_json,i.turn_id,tt.status from h.thread_items i join h.thread_turns tt using(thread_id,turn_id)
                    where i.thread_id=? and i.item_type in ('userMessage','agentMessage') order by i.rollout_ordinal desc limit 2000"""
                finals={}
                for raw,turn,status in db.execute(sql,(tid,)):
                    item=json.loads(raw)
                    if item['type']=='agentMessage' and item.get('phase')=='final_answer' and status=='completed' and item.get('text'):
                        if not request:return dict(turn=turn,text=clean(item['text']))
                        finals.setdefault(turn,clean(item['text']))
                    if request and item['type']=='userMessage':
                        body='\n'.join(x['text'] for x in item['content'] if x.get('type')=='text')
                        if sha(body)!=row[0]:continue
                        if turn in finals:return dict(request=request,state='completed',turn=turn,text=finals[turn])
                        return dict(request=request,state=status if status in ('interrupted','failed','inProgress') else 'queued',turn=turn)
                if request:return dict(request=request,state='queued')
                return {}
        hist=self.raw(kind='history',chat=tid)
        msgs=hist['messages']
        if self.cfg['agent'] in CLI_NAMES:
            turn=''
            for m in msgs:
                if m['role']=='我':turn='cli-'+m['id']
                m['roundKey']=turn
        if request:return dict(request=request,**exact(msgs,row[0],hist['state']))
        for m in reversed(msgs):
            if m['role'] not in ('我','Agent','进度') and m.get('roundKey') and hist['state']=='completed':
                return dict(text=clean(m['text']),turn=m['roundKey'])
        return {}
    def upload(self,job):
        tid=job['chat']
        require(valid(tid))
        key=job['key']
        require(re.fullmatch(r'[0-9a-f]{32}\.(png|jpg|webp|gif|mp4|mov|webm)',key))
        base=self.folder/'incoming'/tid
        base.mkdir(mode=0o700,parents=True,exist_ok=True)
        require(base.resolve()==base)
        path=base/key
        off=job['offset']
        total=job['total']
        data=base64.b64decode(job['data'],validate=True)
        require(0<len(data)<=CHUNK and 0<=off<off+len(data)<=total<=64*1024*1024)
        part=path.with_suffix(path.suffix+'.part')
        require(not path.exists() and not part.is_symlink() and (part.stat().st_size if part.exists() else 0)==off)
        with part.open('ab') as f:f.write(data)
        if off+len(data)==total:part.rename(path)
        return dict(ok=True,next=off+len(data))
    def handle(self,job):
        job=dict(job)
        require(job.pop('device')==self.device and job['kind'] in self.caps)
        kind=job['kind']
        if kind=='runner':return self.raw(**job)
        if kind=='create':
            require(not self.cfg.get('chats'))
            return self.raw(**job)
        tid=job.get('chat')
        require(valid(tid))
        row=next((r for r in self.rows() if r['id']==tid),None)
        require(row)
        if kind in ('submit','upload','queue','interrupt','steer'):require(row['canSubmit'])
        if kind=='upload':return self.upload(job)
        if kind=='reference':return self.inspect(tid)
        if kind=='result':return self.inspect(tid,job['request'])
        if kind=='submit':
            mode=job.get('mode')
            require(mode in ('queue','direct','steer'))
            if job.get('files'):
                require(mode=='queue' and 'upload' in self.caps and len(job['files'])<=6 and not job.get('question'))
                text=job.get('text','')+'\n\n以下是我从飞书追加的本机附件，请按需读取图片或视频。'
                for key in job['files']:
                    require(re.fullmatch(r'[0-9a-f]{32}\.(png|jpg|webp|gif|mp4|mov|webm)',key))
                    path=self.folder/'incoming'/tid/key
                    require(path.resolve()==path and path.is_file() and time.time()-path.stat().st_mtime<86400)
                    text+='\n附件 · '+str(path)
                job.update(files=[],text=text)
            if job.pop('flow',False):
                require('result' in self.caps and mode=='queue')
                req=job['request']
                text=job['text'].strip()+'\n\n[Orchestra '+req+']'
                require(len(text)<=6000 and str(uuid.UUID(req))==req)
                with closing(self.db()) as c,c:
                    require(c.execute('insert or ignore into outgoing values(?,?,?,?)',(req,tid,sha(text),time.time())).rowcount)
                job['text']=text
            if mode=='steer':
                require('steer' in self.caps)
                return self.control(tid,job)
        if kind=='interrupt':return self.control(tid,job)
        if kind=='queue' and job.get('action')=='start':return self.control(tid,job)
        return self.raw(**job)
    def control(self,tid,job):
        from desktop_control import apply
        return apply(self,tid,job)
    def cycle(self,now):
        with closing(self.db()) as db:
            prior=db.execute('select id,body from answers limit 1').fetchone()
        packet=dict(secret=self.cfg['secret'])
        if prior:packet.update(ack=prior[0],answer=json.loads(prior[1]))
        watch=not prior and now>=getattr(self,'next_watch',0)
        if watch:
            rows=self.rows()
            digest=sha(dump(rows))
            if not self.cfg.get('cloud') or digest!=getattr(self,'last_digest',None) or now>=getattr(self,'full_watch',0):
                packet['rows']=rows
        if now>=getattr(self,'cleanup',0):
            for p in (self.folder/'incoming').glob('*/*'):
                if p.is_file() and not p.is_symlink() and p.resolve()==p and now-p.stat().st_mtime>=86400:p.unlink()
            self.cleanup=now+600
        from cloud_link import node
        msg=node(self.cfg,'/worker',packet)
        if watch:
            self.next_watch=now+4
            if 'rows' in packet:
                self.last_digest=digest
                self.full_watch=now+60
        if self.cfg.get('liveReplies'):(self.folder/'connected').touch()
        if prior:
            with closing(self.db()) as db,db:db.execute("delete from answers where id=?",(prior[0],))
        if not msg:return False
        try:
            require(msg['until']>time.time())
            result=self.handle(msg['job'])
            if len(dump(result).encode())>1900000:result=dict(error='tooLarge')
        except PermissionError:result=dict(ok=False,reason='denied')
        except Exception:result=dict(ok=False,reason='unknown')
        with closing(self.db()) as db,db:
            db.execute('insert into answers values(?,?)',(msg['id'],dump(result)))
        self.active_until=time.time()+4
        return True
    def run(self):
        delay=1
        while True:
            try:
                more=self.cycle(time.time())
                delay=1
                if not more:time.sleep(.075 if time.time()<getattr(self,'active_until',0) else (2 if self.cfg.get('cloud') else .8))
            except Exception as e:
                print('waiting for relay',type(e).__name__,flush=True)
                time.sleep(delay)
                delay=min(30,delay*2)
