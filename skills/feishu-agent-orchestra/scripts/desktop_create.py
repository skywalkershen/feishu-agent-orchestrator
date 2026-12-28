"""Create a durable Codex Desktop chat. Never accept a caller-supplied path or run a turn."""
import hashlib,json,os,sqlite3,subprocess,time,uuid
from pathlib import Path
from contextlib import closing

def choices(db, public, allowed=None):
    result={}
    for project,name,raw in db.execute('''select p.id,p.name,r.path from projects p join project_roots r
        on r.project_id=p.id and r.position=0 order by p.position'''):
        path=Path(raw)
        if allowed is not None and raw not in allowed:continue
        if not path.is_absolute() or path in (Path.home(),Path(path.anchor)):continue
        try:
            if not path.is_dir() or path.resolve(strict=True)!=path or path.stat().st_uid!=os.getuid():continue
            st=path.stat()
        except (OSError,RuntimeError):continue
        revision=hashlib.sha256(json.dumps([project,name,raw,st.st_dev,st.st_ino]).encode()).hexdigest()[:24]
        pid=public(project,raw)
        if pid and pid not in result:result[pid]=(project,name,raw,revision)
    return result

def wake(tid,platform):
    if str(uuid.UUID(tid))!=tid:return False
    url='codex://threads/'+tid
    if platform=='darwin':
        cmd=['/usr/bin/open','-g','-a','/Applications/ChatGPT.app',url]
    elif platform=='linux':
        # Do not send a thread ID to an unrelated custom URL handler.
        if not (os.getenv('WAYLAND_DISPLAY') or os.getenv('DISPLAY')):return False
        try:
            handler=subprocess.check_output(['/usr/bin/xdg-mime','query','default','x-scheme-handler/codex'],
                                            stderr=subprocess.DEVNULL,timeout=3).decode().strip()
        except (OSError,subprocess.SubprocessError,UnicodeError):return False
        if handler not in ('codex.desktop','com.openai.codex.desktop'):return False
        cmd=['/usr/bin/xdg-open',url]
    else:return False
    try:
        return subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=4).returncode==0
    except (OSError,subprocess.SubprocessError):return False

def create(job,dbpath,projects,client,verify,activate):
    action=job.get('action')
    if action=='projects':
        return dict(projects=[dict(pid=k,name=v[1],revision=v[3]) for k,v in projects().items()])
    if action!='start' or set(job)-{'kind','device','action','pid','revision','request','title','text'}:
        return dict(ok=False,reason='invalid')
    uid=job.get('request')
    try:
        if not isinstance(uid,str) or str(uuid.UUID(uid,version=4))!=uid:raise ValueError()
    except ValueError:return dict(ok=False,reason='invalid')
    title,text,pid=(job.get(k) for k in ('title','text','pid'))
    if not all(isinstance(x,str) for x in (title,text,pid)) or len(text)>6000 or '\0' in text or len(title)>80 or any(ord(c)<32 for c in title):
        return dict(ok=False,reason='invalid')
    text=text.strip()
    title=title.strip() or ' '.join(text.split())[:48] or time.strftime('新对话 · %m/%d %H:%M')
    digest=hashlib.sha256(json.dumps(job,sort_keys=True).encode()).hexdigest()
    with closing(sqlite3.connect(dbpath,timeout=5)) as db:
        with db:
            db.execute('create table if not exists new_chats(id text primary key,digest text,tid text,status text,created integer)')
            old=db.execute('select digest,tid,status from new_chats where id=?',(uid,)).fetchone()
        if old:
            if old[0]!=digest:return dict(ok=False,reason='conflict')
            if old[2] in ('empty','queued','wakePending','unconfirmed') and verify(old[1],pid):
                return dict(ok=True,chat=old[1],delivery=old[2],recovered=True)
            return dict(ok=False,reason='unknown')
        project=projects().get(pid)
        if not project or project[3]!=job.get('revision'):return dict(ok=False,reason='stale')
        project_id,name,cwd,_=project
        tid=''
        def record(status):
            with db:db.execute('update new_chats set tid=?,status=? where id=?',(tid,status,uid))
        claimed=False
        try:
            with client() as rpc:
                if (rpc.request('account/read',{}).get('account') or {}).get('type')!='chatgpt':
                    return dict(ok=False,reason='account')
                live=rpc.request('project/read',{'projectId':project_id})['project']
                if live['id']!=project_id or live['roots'][0]['path']!=cwd or projects().get(pid)!=project:
                    return dict(ok=False,reason='stale')
                with db:
                    claimed=bool(db.execute("insert or ignore into new_chats values(?,?,'','pending',?)",
                                            (uid,digest,int(time.time()))).rowcount)
                if not claimed:return dict(ok=False,reason='unknown')
                t=rpc.request('thread/start',dict(cwd=cwd,projectId=project_id,historyMode='paginated',ephemeral=False),18)['thread']
                tid=str(uuid.UUID(t['id']))
                if (t['cwd']!=cwd or t.get('projectId')!=project_id or t.get('ephemeral') is not False
                    or t.get('source')!='vscode' or t.get('originator') not in (None,'Codex Desktop','feishu_queue')
                    or t.get('attachedToThreadId') or t.get('parentThreadId') or t.get('turns')):
                    return dict(ok=False,reason='unsupported')
                record('starting')
                rpc.request('thread/name/set',dict(threadId=tid,name=title))
            for _ in range(12):
                if verify(tid,pid):break
                time.sleep(.12)
            else:return dict(ok=False,reason='account')
            delivery='empty'
            if text:
                # The desktop owns execution. Only enqueue after checking the durable owner and project.
                record('unconfirmed')
                try:
                    with client() as rpc:
                        if not verify(tid,pid):raise PermissionError()
                        receipt=rpc.request('thread/queue/add',dict(threadId=tid,clientUserMessageId=uid,
                                            input=[dict(type='text',text=text)]))['queuedSubmission']
                        if receipt['clientUserMessageId']!=uid:raise ValueError()
                    delivery='queued' if activate(tid) else 'wakePending'
                except Exception:delivery='unconfirmed'
            record(delivery)
            return dict(ok=True,chat=tid,delivery=delivery)
        except Exception:
            return dict(ok=False,reason='unknown' if claimed else 'unavailable')

def registered_ids(dbpath):
    """Only accept our own app-server origin when a local creation receipt matches."""
    try:
        if not dbpath.is_file() or dbpath.is_symlink() or dbpath.stat().st_uid!=os.getuid():return set()
        with closing(sqlite3.connect(dbpath.absolute().as_uri()+'?mode=ro',uri=True,timeout=.5)) as db:
            db.execute('pragma trusted_schema=off')
            return {r[0] for r in db.execute("select tid from new_chats where tid<>'' and status in ('starting','empty','queued','wakePending','unconfirmed')")}
    except (sqlite3.Error,OSError):return set()

def waiting_for_first(dbpath,tid):
    with closing(sqlite3.connect(dbpath,timeout=3)) as db:
        if not db.execute("select 1 from sqlite_master where type='table' and name='new_chats'").fetchone():return False
        return bool(db.execute("select 1 from new_chats where tid=? and status in ('empty','wakePending','unconfirmed')",(tid,)).fetchone())
