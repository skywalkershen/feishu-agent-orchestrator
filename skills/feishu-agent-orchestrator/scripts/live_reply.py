"""One-shot, local agent callbacks. No queue or execution fallback.

Only the waiting adapter receives the answer. A submitted response is not a
delivery receipt until that same adapter consumes it. Never log the payload.
"""
from contextlib import closing
import hashlib, json, os, secrets, sqlite3, time, uuid

NAME='live-replies.sqlite'


def _db(folder):
    path=folder/NAME
    if folder.is_symlink() or folder.stat().st_uid!=os.getuid() or folder.stat().st_mode&0o077:
        raise PermissionError('private profile required')
    if path.is_symlink():raise PermissionError()
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        if os.fstat(fd).st_uid!=os.getuid() or os.fstat(fd).st_mode&0o077:raise PermissionError()
    finally:os.close(fd)
    c=sqlite3.connect(path,timeout=1)
    c.execute('pragma trusted_schema=off')
    c.execute('pragma secure_delete=on')
    c.execute("""create table if not exists live(
        id text primary key, chat text, turn text, source text, expires real, beat real,
        question text, request text unique, digest text, reply text, taken integer default 0)""")
    return c


def pending(folder):
    if not (folder/NAME).exists():return {}
    now=time.time()
    with closing(_db(folder)) as c:
        out={}
        for chat,turn,raw in c.execute("""select chat,turn,question from live
                where expires>? and beat>? and taken=0 and request is null order by rowid""",(now,now-4)):
            out.setdefault((chat,turn),json.loads(raw))
        return out


def consumed(folder,chat,turn,source):
    if not source or not (folder/NAME).exists():return False
    with closing(_db(folder)) as c:
        return bool(c.execute('select 1 from live where chat=? and turn=? and source=? and taken=1',
                              (chat,turn,source)).fetchone())


def wait(folder,chat,turn,items,consume,*,kind='input',timeout=120,valid=lambda:True,source=''):
    """Called by the agent in the original request handler, never by the UI."""
    key='live-'+secrets.token_hex(20)
    expires=time.time()+min(300,timeout)
    if not chat or not turn or not items or kind not in ('input','permission'):raise ValueError()
    q=dict(key=key,turn=turn,items=items,kind=kind,mode='direct',expires=int(expires),source=source)
    with closing(_db(folder)) as c:
        with c:
            c.execute('delete from live where expires<?',(time.time()-86400,))
            c.execute("update live set question=null,reply=null where expires<? and question is not null",(time.time(),))
            if source and c.execute('select 1 from live where chat=? and turn=? and source=? and (taken=1 or (beat>? and expires>?))',
                                    (chat,turn,source,time.time()-4,time.time())).fetchone():return False
            c.execute('insert into live(id,chat,turn,source,expires,beat,question) values(?,?,?,?,?,?,?)',
                      (key,chat,turn,source,expires,time.time(),json.dumps(q,ensure_ascii=False)))
        try:
            beat=0
            while time.time()<expires:
                if time.time()-beat>=1:
                    if not valid():return False
                    beat=time.time()
                    with c:c.execute('update live set beat=? where id=?',(beat,key))
                row=c.execute('select reply from live where id=?',(key,)).fetchone()
                if not row:return False
                if row[0]:
                    if not valid() or time.time()>=expires:return False
                    consume(json.loads(row[0]))
                    with c:c.execute('update live set taken=1,question=null,reply=null where id=?',(key,))
                    return True
                time.sleep(.12)
            return False
        finally:
            with c:c.execute('delete from live where id=? and taken=0',(key,))


def submit(folder,chat,job):
    """Compare-and-set one exact request. Never resend after an uncertain result."""
    def fail(reason):return dict(ok=False,reason=reason)
    if job.get('mode')!='direct' or job.get('text') or job.get('files'):return fail('invalid')
    uid=job.get('request')
    if not isinstance(uid,str):return fail('invalid')
    try:
        if str(uuid.UUID(uid))!=uid:return fail('invalid')
    except ValueError:return fail('invalid')
    if not (folder/NAME).exists():return fail('stale')
    values=job.get('answers')
    digest=hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()
    args=(job.get('question'),chat,job.get('turn'))
    with closing(_db(folder)) as c:
        with c:
            c.execute('begin immediate')
            row=c.execute('select request,digest,question,taken,expires,beat from live where id=? and chat=? and turn=?',args).fetchone()
            if not row:return fail('stale')
            previous,old,raw,taken,end,beat=row
            if previous:
                if previous!=uid or old!=digest:return fail('conflict')
                if taken:return dict(ok=True,delivery='answered',recovered=True)
            else:
                if end<=time.time() or beat<time.time()-4 or not raw:return fail('stale')
                q=json.loads(raw)
                if not isinstance(values,dict) or set(values)!={v['id'] for v in q['items']}:return fail('invalid')
                for item in q['items']:
                    value=values[item['id']]
                    if not isinstance(value,str) or not value.strip() or len(value)>3000 or '\0' in value:return fail('invalid')
                    if (item.get('choiceOnly') or q['kind']=='permission') and value not in item['options']:return fail('invalid')
                if c.execute('select 1 from live where request=?',(uid,)).fetchone():return fail('conflict')
                c.execute('update live set request=?,digest=?,reply=? where id=?',(uid,digest,json.dumps(values),args[0]))
        deadline=time.monotonic()+2.5
        while time.monotonic()<deadline:
            row=c.execute('select taken from live where id=? and request=?',(args[0],uid)).fetchone()
            if not row:break
            if row[0]:return dict(ok=True,delivery='answered')
            time.sleep(.08)
    return fail('unknown')
