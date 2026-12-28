"""Linux Codex Desktop adapter. All Codex databases are opened read-only."""
import argparse
import base64
from collections import deque
from contextlib import closing
import gzip
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
import uuid
from desktop_files import Assets
import live_reply
from worker import HOME, Worker, digest, exchange, incoming, fresh

LABELS = dict(needsInput="需要输入",completed="已完成", inProgress="执行中", failed="失败",
              interrupted="已停止", unknown="待核实", queued="排队中")
PRIVATE = re.compile(r'(?i)\b(?:Bearer\s+[\w.\-+/=]{10,}|(?:github_pat_|gh[pousr]_|sk-|xox[baprs]-)[\w-]{12,}|(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*["\x27]?[\w./+=-]{8,})')
def clean(text):
    text = re.sub(r'https://accounts\.feishu\.cn/oauth/[^\s)]+', '[授权链接已隐藏]',text)
    return PRIVATE.sub('[已隐藏]',text)


def question(c,source,turn,state):
    if not turn or state not in ('inProgress','uncertain','completed'):return
    # A later user response or final answer supersedes an older prompt. Progress
    # comments may continue during a nonblocking request_user_input_async.
    groups=[]
    for typ,raw in c.execute("""SELECT item_type,item_json FROM h.thread_items
        WHERE thread_id=? AND turn_id=? AND item_type IN ('agentMessage','userMessage')
        ORDER BY rollout_ordinal DESC""",(source,turn)):
        if typ=='userMessage':break
        obj=json.loads(raw)
        qs=obj.get('questions')
        if isinstance(qs,list) and qs and obj.get('id'):
            for i,q in reversed(list(enumerate(qs))):
                if not isinstance(q,dict):continue
                title=q.get('title') or q.get('question')
                if not isinstance(title,str) or not title.strip():continue
                groups.append(dict(id=obj['id']+'/'+str(i),title=title,
                    options=[s for x in q.get('options') or [] for s in [x.get('label') if isinstance(x,dict) else x] if isinstance(s,str) and s.strip()]))
        elif obj.get('phase')=='final_answer':
            # Explicit requests in an ordinary answer are NOT native permission decisions.
            text=(obj.get('text') or '').strip()
            if not groups and obj.get('id') and text.endswith(('？','?')) and re.search(r'(?:请(?:你)?(?:明确)?(?:确认是否|授权我|允许我)|是否(?:允许|同意|授权|确认)(?:我|在|仅|将|继续|执行|向|使用|为)|需要你(?:在.{0,20})?(?:授权|确认|批准)|(?:can|may) I (?:run|proceed|install|push)\b)',text[-480:],re.I):
                key=obj['id']+'/confirm'
                return dict(turn=turn,key=key,confirmation=True,items=[dict(id=key,title=text[-1600:],options=[])])
            break
    if groups:
        items=groups[::-1]
        return dict(turn=turn,key=items[-1]['id'],items=items)

def project_message(item, is_extra):
    kind = item.get('type')
    if kind == 'agentMessage' and item.get('phase') in (None,'commentary','final_answer'):
        return ('进度' if item.get('phase') == 'commentary' else 'Codex', item.get('text') or '', {})
    if kind == 'userMessage':
        body = '\n'.join(c['text'] for c in item['content'] if c.get('type') == 'text')
        return '我', body, {'steer': is_extra}
    if kind == 'functionCallOutput' and item.get('namespace') == 'codex_app':
        # 0.177.1 projects completed delegations without kind/is_steer.
        value = dict(item, type='FunctionCallOutput')
        value.setdefault('kind', 'delegation')
        value.setdefault('is_steer', value.get('isSteer', is_extra))
        msg = incoming(dict(type='item_completed', item=value))
        if msg:
            return 'Agent', *msg
    return None


class Desktop(Worker):
    def __init__(self, cfg, folder, codex=None):
        self.base = codex or Path.home()/'.codex'
        self.roots = {str(p):p for p in map(Path,cfg['roots'])
                      if p.is_absolute() and p not in (Path.home(), Path(p.anchor)) and p.is_relative_to(self.base if codex else Path.home())
                      and p.is_dir() and p.stat().st_uid == os.getuid() and p.resolve()==p}
        if not self.roots or cfg['agent'] != 'codex':
            raise PermissionError()
        super().__init__(dict(cfg,root=next(iter(self.roots))),folder)
        self.assets = Assets(cfg['secret'])
        self.allowed = set(cfg['capabilities'])
        self.writable = set(cfg.get('writeRoots', [])) & set(self.roots)

    def connect(self):
        def uri(name):
            path = self.base/(name+'.sqlite')
            if not path.is_file() or path.is_symlink() or path.stat().st_uid != os.getuid():
                raise PermissionError()
            return path.as_uri()+'?mode=ro'
        db = sqlite3.connect(uri('state_5'), uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        db.execute('pragma trusted_schema=off')
        db.execute('pragma query_only=on')
        db.execute('attach ? as h',(uri('thread_history_1'),))
        db.execute('attach ? as q',(uri('queue_1'),))
        db.execute('begin')
        return db

    def catalog_rows(self, db, tid=None):
        from desktop_create import registered_ids
        receipts=registered_ids(self.folder/'state.sqlite')
        db.create_function('created_here',1,receipts.__contains__)
        projects = ','.join('?' for _ in self.roots)
        params = list(self.roots)
        sql = f"""select t.id,t.cwd,t.archived,t.creator_user_id,t.creator_account_id,
            substr(coalesce(nullif(t.name,''),nullif(t.title,''),'Codex'),1,100) title,
            t.updated_at,tt.status,tt.turn_id,
            (select count(*) from q.queued_items where thread_id=t.id) queued,
            (select max(rollout_ordinal) from h.thread_items where thread_id=t.id) last_item,
            (select created_at_ms from h.thread_items where thread_id=t.id
              order by rollout_ordinal desc limit 1) last_ms
            from threads t left join h.thread_turns tt on tt.rowid=(
              select rowid from h.thread_turns where thread_id=t.id order by rollout_ordinal desc limit 1)
            where t.source='vscode' and (t.originator='Codex Desktop' or t.originator is null
              or (t.originator='feishu_queue' and t.creator_account_id is not null
                  and t.creator_user_id is not null and created_here(t.id)))
            and t.cwd in ({projects})"""
        columns={r[1] for r in db.execute('pragma table_info(threads)')}
        if 'attached_thread_parent_id' in columns:
            sql+=' and t.attached_thread_parent_id is null'
        if not self.cfg.get('showArchived'):
            sql+=' and t.archived=0'
        if tid is not None:
            sql += ' and t.id=?'
            params.append(str(uuid.UUID(tid)))
        waiting=live_reply.pending(self.folder)
        for r in db.execute(sql,params):
            ids = [r['creator_user_id'],r['creator_account_id']]
            if any(ids) and digest(json.dumps(ids)) != self.cfg['ownerHash']:
                continue
            if not any(ids) and not self.cfg.get('includeLegacy'):
                continue
            if self.cfg.get('onlyChat') and self.cfg['onlyChat'] != r['id']:
                continue
            root = self.roots[r['cwd']]
            if root.resolve()!=root or not root.is_dir() or root.stat().st_uid != os.getuid():
                continue
            stamp = max(r['updated_at'] or 0,(r['last_ms'] or 0)//1000)
            state = r['status'] if r['status'] in LABELS else 'unknown'
            if state == 'inProgress' and time.time()-stamp>600:
                state = 'unknown'
            if not r['archived'] and question(db,r['id'],r['turn_id'],'uncertain' if state=='unknown' else state):
                state='needsInput'
            if r['queued'] and state not in ('inProgress','needsInput'):
                state = 'queued'
            row = dict(id=r['id'],turn=r['turn_id'] or '',pid=digest(str(root))[:20],project=root.name,
                       title=clean(r['title']),arch=bool(r['archived']),time=stamp,state=state,
                       status=LABELS[state],queued=r['queued'],lastConfirmed=stamp,
                       canSubmit=bool(all(ids) and not r['archived'] and str(root) in self.writable
                                      and self.cfg.get('write') and 'submit' in self.allowed
                                      and self.cfg.get('writeChat') in (None,'',r['id'])))
            live=waiting.get((r['id'],r['turn_id']))
            if live and row['canSubmit']:row.update(state='needsInput',status=LABELS['needsInput'],replyKey=live['key'])
            yield row,root,r['turn_id'] or '',r['last_item']

    def watch(self, db, job):
        entries = sorted(self.catalog_rows(db), key=lambda x:(-x[0]['time'],x[0]['id']))
        rows = [r for r,*_ in entries]
        marks = {r['id']:digest(json.dumps([r,turn,pos])) for r,_,turn,pos in entries}
        mark = digest(json.dumps(marks))
        result = dict(mark=mark,detail=marks.get(job.get('chat'),mark))
        if mark != job.get('since'):
            result['rows'] = rows
        return result

    def timeline(self, db, tid, turn, *, before=None, target=None):
        seen = set()
        sql = """select i.item_json,i.item_id,i.turn_id,i.created_at_ms,i.rollout_ordinal,
                    tt.first_user_item_id,tt.status
                 from h.thread_items i join h.thread_turns tt using(thread_id,turn_id)
                 where i.thread_id=? and (i.item_type in ('agentMessage','userMessage')
                   or (i.item_type='functionCallOutput' and
                      json_extract(i.item_json,'$.namespace')='codex_app' and
                      json_extract(i.item_json,'$.name') in ('create_thread','send_message_to_thread')))
                 """
        params=[tid]
        if target:
            sql+=' and i.turn_id=?'
            params.append(target)
        if before is not None:
            sql+=' and i.rollout_ordinal<? order by i.rollout_ordinal desc'
            params.append(before)
        else:
            sql+=' order by i.rollout_ordinal'
        for r in db.execute(sql,params):
            if r['item_id'] in seen:
                continue
            seen.add(r['item_id'])
            k = r['turn_id']
            item = json.loads(r['item_json'])
            extra = bool(r['first_user_item_id'] and r['first_user_item_id']!=r['item_id'])
            if not r['first_user_item_id'] and item.get('type')=='functionCallOutput':
                extra = bool(db.execute("""select 1 from h.thread_items where thread_id=? and turn_id=?
                    and rollout_ordinal<? and item_type in ('agentMessage','userMessage') limit 1""",
                    (tid,k,r['rollout_ordinal'])).fetchone())
            message = project_message(item, extra)
            if not message:
                continue
            role,text,meta = message
            if not text:
                continue
            yield dict(id=str(r['rollout_ordinal']),role=role,text=clean(text),
                       ts=r['created_at_ms'],refs=[],current=k==turn,roundKey=k,**meta)

    def history(self, db, tid, turn, state, job, root):
        before = int(job.get('before') or 2**63-1)
        page = deque(maxlen=31)
        for msg in self.timeline(db,tid,turn,before=before,target=job.get('target')):
            page.appendleft(msg)
            if len(page)==31:
                break
        older = ''
        if len(page)>30:
            page.popleft()
            older = page[0]['id']
        assets = self.assets.collect(tid,root,page) if 'file' in self.allowed else {}
        q=question(db,tid,turn,'completed') if state=='needsInput' and not job.get('target') and not job.get('before') else None
        if state=='needsInput' and not job.get('before') and not job.get('target'):
            live=live_reply.pending(self.folder).get((tid,turn))
            if live:q=live
            elif q:
                raw=db.execute('select status from h.thread_turns where thread_id=? and turn_id=?',(tid,turn)).fetchone()
                q['mode']='followup' if raw and raw[0]=='completed' else 'unavailable'
        return dict(messages=list(page),assets=assets,turn=turn,state=state,older=older,question=q)

    def rounds(self, db, tid, turn, state):
        rounds = {}
        for m in self.timeline(db,tid,turn):
            k = m['roundKey']
            if k not in rounds:
                rounds[k] = dict(n=len(rounds)+1,key=k,ts=m['ts'],title=m['text'][:100],additional=[])
            elif m['role'] in ('我','Agent'):
                rounds[k]['additional'].append(m['text'][:100])
        for k,status in db.execute('select turn_id,status from h.thread_turns where thread_id=?',(tid,)):
            if k in rounds:
                rounds[k]['status']=LABELS.get(state if k==turn else status,'待核实')
        return list(reversed(rounds.values()))

    def creation(self,job):
        import desktop_create as dc
        from desktop_queue import queue_client
        if ('submit' not in self.allowed or not self.cfg.get('write') or not self.writable or
                self.cfg.get('onlyChat') or self.cfg.get('writeChat') or not fresh(job)):
            raise PermissionError()
        def projects():
            with closing(self.connect()) as db:
                # Sending the project id never authorizes access to any additional root.
                result=dc.choices(db,lambda project,raw:project,self.writable)
                roots={}
                for pid,path in db.execute('select project_id,path from project_roots'):
                    roots.setdefault(pid,set()).add(path)
                return {k:v for k,v in result.items() if roots[k]<=self.writable}
        def owned(tid,pid):
            with closing(self.connect()) as db:
                entry=next(self.catalog_rows(db,tid),None)
                return bool(entry and entry[0]['canSubmit'] and db.execute(
                    'select 1 from threads where id=? and project_id=?',(tid,pid)).fetchone())
        result=dc.create(job,self.folder/'state.sqlite',projects,lambda:queue_client(self.cfg['exe']),
                         owned,lambda tid:dc.wake(tid,sys.platform))
        if 'projects' in result:
            current=projects()
            for p in result['projects']:
                if p['pid'] in current:p['listPid']=digest(current[p['pid']][2])[:20]
        return result

    def handle(self,job):
        if job.get('device')!=self.device:
            raise PermissionError()
        kind = job['kind']
        if kind=='diagnostic':
            return dict(ok=True,device=self.device)
        if kind not in self.allowed:
            raise PermissionError()
        if kind=='runner':
            if 'runner' not in self.cfg['capabilities'] or not fresh(job):raise PermissionError()
            from local_runner import handle
            return handle(self.folder,job,self.device)
        if kind=='create':return self.creation(job)
        with closing(self.connect()) as db:
            if kind=='watch':
                return self.watch(db,job)
            tid=job['chat']
            entry=next(self.catalog_rows(db,tid),None)
            if entry is None or entry[0]['id']!=tid:
                raise PermissionError()
            row,root,turn,_=entry
            if kind=='history':
                return self.history(db,tid,turn,row['state'],job,root)
            if kind=='files':
                assets = self.assets.collect(tid,root,self.timeline(db,tid,turn))
                return list(assets.values())
            if kind=='file':
                try:
                    return self.assets.chunk(tid,root,job)
                except KeyError:
                    # Rebuild a lost handle once. A changed file has a different token.
                    if not re.fullmatch('[a-f0-9]{24}',job.get('token','')):
                        raise PermissionError()
                    index=self.assets.collect(tid,root,self.timeline(db,tid,turn))
                    if job['token'] not in index:
                        return dict(error='missing')
                    return self.assets.chunk(tid,root,job)
            if kind=='rounds':
                return self.rounds(db,tid,turn,row['state'])
        if kind=='queue':
            if not row['canSubmit'] or not fresh(job):
                raise PermissionError()
            from desktop_queue import manage_queue
            return manage_queue(row,job,self.cfg['exe'])
        if kind=='submit':
            if not row['canSubmit']:
                return dict(ok=False,reason='readonly')
            if self.cfg.get('writeChat') and self.cfg['writeChat']!=tid:
                return dict(ok=False,reason='readonly')
            if not fresh(job):
                return dict(ok=False,reason='stale')
            try:
                if job.get('mode')=='direct':
                    return live_reply.submit(self.folder,tid,job)
                if job.get('question') is not None:
                    with closing(self.connect()) as check:
                        now=next(self.catalog_rows(check,tid),None)
                        if not now or not now[0]['canSubmit'] or now[0]['state']!='needsInput' or job.get('turn')!=now[2]:
                            return dict(ok=False,reason='stale')
                        raw=check.execute('select status from h.thread_turns where thread_id=? and turn_id=?',(tid,now[2])).fetchone()
                        if not raw or raw[0]!='completed' or now[0].get('replyKey') or job.get('mode')!='queue':
                            return dict(ok=False,reason='noSteer')
                        q=question(check,tid,now[2],'completed')
                    if not q or q['key']!=job['question']:return dict(ok=False,reason='stale')
                    values=job['answers']
                    if not isinstance(values,dict) or set(values)!={x['id'] for x in q['items']} or any(
                        not isinstance(v,str) or not v.strip() or len(v)>3000 for v in values.values()):
                        return dict(ok=False,reason='invalid')
                    job=dict(job,answers=None,text='回复刚才的提问\n'+'\n'.join(
                        x['title']+'\n我的回答：'+values[x['id']] for x in q['items']))
                result=self.submit(tid,job,cwd=root)
                if result.get('ok') and not turn and 'create' in self.allowed:
                    import desktop_create as dc
                    if dc.waiting_for_first(self.folder/'state.sqlite',tid):dc.wake(tid,sys.platform)
                return result
            except (KeyError,TypeError,ValueError):
                return dict(ok=False,reason='invalid')
            except Exception:
                return dict(ok=False,reason='unknown')
        raise PermissionError()

    def serve(self,lane,stop,send=exchange):
        delay, answer, online = 1,{},False
        while not stop.is_set():
            try:
                jobs=send(self.cfg,dict(answer,lane=lane))
                answer,delay={},1
                if not online:
                    print(lane,'connected',flush=True)
                    online=True
                if not jobs:
                    stop.wait(2)
                    continue
                item=jobs[0]
                try:
                    job=json.loads(item['request'])
                    if lane=='media' and job.get('kind') not in ('file','files','diagnostic'):
                        raise PermissionError()
                    result=self.handle(job)
                    raw=gzip.compress(json.dumps(result,ensure_ascii=False).encode(),compresslevel=4)
                    if len(raw)>1050000:
                        raise ValueError()
                except Exception as exc:
                    print(lane,'rejected',type(exc).__name__,flush=True)
                    code='denied' if isinstance(exc,PermissionError) else 'missing' if isinstance(exc,(KeyError,FileNotFoundError)) else 'unavailable'
                    raw=gzip.compress(json.dumps(dict(error=code)).encode())
                answer=dict(id=item['id'],answer=base64.b64encode(raw).decode())
            except Exception as exc:
                online=False
                print(lane,'unavailable',type(exc).__name__,flush=True)
                stop.wait(delay)
                delay=min(delay*2,60)


def config(profile='default'):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',profile):
        raise ValueError('invalid profile')
    folder=HOME/profile
    path=folder/'worker.json'
    for f in (HOME,folder,path):
        if f.is_symlink() or f.stat().st_uid!=os.getuid() or f.stat().st_mode & 0o077:
            raise PermissionError('unsafe profile')
    cfg=json.loads(path.read_text())
    if not re.fullmatch('[0-9a-f]{64}',cfg['secret']):
        raise ValueError('invalid profile')
    return cfg,folder


def main():
    import fcntl
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['doctor','local','run'])
    p.add_argument('--profile',default='default')
    args=p.parse_args()
    cfg,folder=config(args.profile)
    if args.action=='run':
        lock=(folder/'worker.lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    w=Desktop(cfg,folder)
    rows=w.handle(dict(kind='watch',device=w.device))['rows']
    print('Linux / codex',len({r['pid'] for r in rows}),'projects',len(rows),'chats',flush=True)
    if args.action=='local':
        return
    if not cfg['key']:
        sys.exit('Missing worker key')
    if args.action=='doctor':
        if exchange(cfg,{'probe':True}):
            raise RuntimeError('probe returned work')
        print('Authenticated. No jobs claimed.')
        return
    stop=threading.Event()
    if 'file' in w.allowed:
        threading.Thread(target=w.serve,args=('media',stop),daemon=True).start()
    w.serve('control',stop)


if __name__=='__main__':
    os.umask(0o077)
    main()
