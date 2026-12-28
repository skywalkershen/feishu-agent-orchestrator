"""Resumable installer for a new single-owner Feishu full-stack app. Never imports another installation."""
import argparse,json,os,re,secrets,subprocess,sys,time
from pathlib import Path
import cloud_build,cloud_link
from orchestra import BASE,private,read,inspect,save
from orchestra_store import sha,require,dump

def apps(cfg,op,*flags,asset=None,stdin=None):
    cmd=[cfg['cli'],'--profile',cfg['profile'],'apps','+'+op,'--as','user']
    if asset:cmd+=['--app-id',asset]
    p=subprocess.run([*cmd,*flags],input=stdin,text=True,capture_output=True,timeout=420)
    if p.returncode:
        try:reason=json.loads(p.stdout).get('error',{}).get('subtype','')
        except Exception:reason=''
        raise SystemExit(f'{op} exit {p.returncode} {reason}. Check the dedicated profile and current stage before resuming.')
    if '--dry-run' in flags:
        try:preview=json.loads(p.stdout)
        except ValueError:preview={}
        require(not isinstance(preview,dict) or preview.get('ok') is not False)
        return {}
    doc=json.loads(p.stdout)
    require(doc.get('ok') is True)
    return doc.get('data') or {}

def identity(cfg):
    status=inspect([cfg['cli'],'--profile',cfg['profile']],'auth','status','--json','--verify')
    require(status.get('verified') is True and status['identities']['user']['openId']==cfg['owner'])
    info=apps(cfg,'user-id-convert','--convert-type','open-id-to-miaoda','--ids','-',stdin=cfg['owner'])
    rows=info['items']
    require(len(rows)==1 and rows[0]['source_id']==cfg['owner'] and not info.get('missed'))
    uid=rows[0]['target_id']
    require(re.fullmatch(r'[0-9]{6,25}',uid))
    return uid

def verify(cfg,asset=None):
    data=apps(cfg,'access-scope-get',asset=asset or cfg['cloud']['app'])
    users=data.get('users') or []
    require(data.get('scope')=='Range' and data.get('require_login') is True and len(users)==1)
    user=users[0]
    if isinstance(user,dict):user=user.get('open_id') or user.get('id') or user.get('user_id')
    require(user==cfg['owner'] and not any(data.get(x) for x in ('departments','chats','groups','user_groups')))
    require(not (data.get('apply_config') or {}).get('enabled'))
    return True

def url_for(asset,url):
    from urllib.parse import urlsplit
    u=urlsplit(url)
    require(not u.query and not u.fragment)
    value=url.rstrip('/')
    require(cloud_link.address(value).path=='/app/'+asset)
    return value

def stage(folder,cfg,a):
    path=folder/'cloud-install.json'
    state=read(path) if path.exists() else {}
    require(cfg.get('managed') and state.get('owner',cfg['owner'])==cfg['owner'])
    work=folder/'cloud-source'
    def put(**fields):
        state.update(fields)
        save(path,state,replace=path.exists())
    op=a.step
    if op=='status':
        print('Stage markers:',','.join(sorted(k for k in state if k not in ('proof','owner','uid'))))
        return
    if op=='create':
        if state.get('app'):return print('Already created. Continue with init.')
        require(not state.get('creating'))
        uid=identity(cfg)
        put(owner=cfg['owner'],uid=uid,creating=True,proof=secrets.token_hex(32))
        asset=apps(cfg,'create','--name',a.name,'--app-type','full_stack')['app']['app_id']
        require(re.fullmatch('app_[a-zA-Z0-9_-]+',asset))
        put(creating=False,app=asset)
        return print('Dedicated app created:',asset)
    if not state.get('app'):raise SystemExit('Verify creation in the console. Do not repeat an uncertain creation.')
    asset=state['app']
    require(identity(cfg)==state['uid'])
    def app(name,*args,stdin=None):return apps(cfg,name,*args,asset=asset,stdin=stdin)
    def git(*args):
        require(work.resolve()==work)
        return subprocess.check_output(['git','-C',str(work),*args],stderr=subprocess.DEVNULL,text=True,timeout=160).strip()
    if op=='init':
        if state.get('remote'):return print('Checkout already initialized.')
        features=app('features')
        entries=features if isinstance(features,list) else features.get('features',[])
        database=next((f for f in entries if f['name']=='database'),None)
        require(database)
        if database['enabled'] is not True:
            if not a.enable_database:raise SystemExit('Database disabled. Obtain approval for --enable-database.')
            require(app('feature-enable','--feature','database')['feature']['enabled'] is True)
        require(not work.exists() or state.get('checkout'))
        put(checkout=True)
        app('init','--dir',str(work))
        require(git('branch','--show-current')=='sprint/default')
        put(remote=sha(git('remote','get-url','origin')),base=git('rev-parse','HEAD'))
        return print('Read scaffold AGENTS and local skills before continuing.',work)
    require(state.get('remote') and sha(git('remote','get-url','origin'))==state['remote'])
    require(git('branch','--show-current')=='sprint/default')
    if op=='scope':
        require(state.get('lockedLive'))
        app('access-scope-set','--scope','specific','--targets',json.dumps([dict(type='user',id=cfg['owner'])]),'--apply-enabled=false')
        verify(cfg,asset)
        put(private=True)
        return print('Owner-only scope verified.')
    if op in ('db-split','db-init','db-promote'):
        require(state.get('private'))
        verify(cfg,asset)
        if state.get(op):return print('Already applied:',op)
        name,flags={'db-split':('db-env-create',['--environment','dev']),
                    'db-init':('db-execute',['--environment','dev','--sql','-']),
                    'db-promote':('db-env-migrate',[])}[op]
        if op=='db-promote':require(state.get('db-init'))
        if op=='db-init':require(state.get('db-split') or a.existing_dev)
        body=cloud_build.schema(state['uid']) if op=='db-init' else None
        if not a.approve_database_change:
            app(name,*flags,'--dry-run',stdin=body)
            print('Dry run only. Review the SQL and the dev/online schema difference before explicit approval.')
            return
        require(not state.get('dbPending'))
        put(dbPending=op)
        app(name,*flags,'--yes',stdin=body)
        put(**{'dbPending':'',op:True})
        return
    if op in ('lock','render'):
        locked=op=='lock'
        if locked:require(not state.get('private') and not state.get('lockedLive'))
        else:
            require(state.get('db-promote'))
            verify(cfg,asset)
        require(not git('status','--porcelain') and git('rev-parse','HEAD')==state['base'])
        files=cloud_build.materialize(work,state['uid'],sha(state['proof']),locked)
        put(files=files,phase='locked' if locked else 'app')
        print('Generated',len(files),'files. Review and run template install, type checks and production build.')
        return
    phase=state.get('phase')
    require(phase in ('locked','app'))
    if phase=='app':verify(cfg,asset)
    if op=='push':
        if state.get(phase+'Commit'):return print('Already pushed.')
        allowed=set(state['files'])|{'package-lock.json'}
        require(not git('diff','--cached','--name-only'))
        require(git('rev-parse','HEAD')==state['base'])
        require(set(git('diff','--name-only').splitlines())<=allowed)
        require(set(git('ls-files','--others','--exclude-standard').splitlines())<=allowed)
        paths=[v for v in allowed if (work/v).is_file()]
        git('add','--',*paths)
        require(set(git('diff','--cached','--name-only').splitlines())<=allowed)
        git('commit','-m','Install private Orchestra '+phase)
        put(local=git('rev-parse','HEAD'),localPhase=phase)
        op='resume-push'
    if op=='resume-push':
        require(state.get('localPhase')==phase and git('rev-parse','HEAD')==state['local'] and not git('status','--porcelain'))
        require(set(git('diff','--name-only',state['base'],'HEAD').splitlines())<=set(state['files'])|{'package-lock.json'})
        git('push','origin','HEAD:refs/heads/sprint/default')
        put(**{phase+'Commit':state['local'],'base':state['local']})
        return
    commit=state.get(phase+'Commit')
    require(commit and git('ls-remote','origin','refs/heads/sprint/default').split()[0]==commit)
    if op=='release':
        key=phase+'Release'
        if not state.get(key):
            require(not state.get('releasing') and a.reason and len(a.reason.strip())>=4)
            put(releasing=True)
            rid=app('release-create','--branch','sprint/default','--apply-reason',a.reason)['release_id']
            put(**{key:str(rid),'releasing':False})
        for _ in range(24):
            data=app('release-get','--release-id',state[key])
            r=data.get('release',data)
            if r['status']=='finished':
                require(not r.get('commit_id') or r['commit_id']==commit)
                if phase=='app':
                    verify(cfg,asset)
                    put(url=url_for(asset,r['online_url']))
                put(**{phase+'Live':True})
                return print('Release verified:',phase)
            if r['status']=='failed':raise SystemExit('Release failed. Review build logs.')
            if (r.get('current_node_info') or {}).get('current_status')=='PENDING':
                raise SystemExit('Awaiting approval. Check the same release in the official console.')
            time.sleep(5)
        raise SystemExit('Publication pending. Resume release with the same ID.')
    require(phase=='app' and state.get('appLive') and state['url'])
    if op=='activate':
        keyfile=folder/'cloud-host-key.json'
        lane='host'
    else:
        require(op=='node-key' and re.fullmatch('[a-zA-Z0-9_-]{1,48}',a.alias or ''))
        keyfile=folder/('node-'+a.alias+'.json')
        lane='node'
    if not keyfile.exists():
        require(not state.get('issuing'))
        args=['--scope-api','POST /openapi/orchestra-'+lane,'--name','Orchestra '+(a.alias if lane=='node' else 'host')]
        app('openapi-key-create',*args,'--dry-run')
        put(issuing=lane)
        data=app('openapi-key-create',*args)
        try:save(keyfile,dict(key=data['api_key'],id=str(data['api_key_id'])))
        except Exception:
            app('openapi-key-disable','--key-id',str(data['api_key_id']))
            raise
        put(issuing='')
    if lane=='node':return print('Deliver this single node key privately, never in chat:',keyfile)
    cloud=dict(app=asset,url=state['url'],proof=state['proof'],**read(keyfile))
    require(cloud_link.send(cloud,'host',dict(proof=cloud['proof'],ping=True)).get('verified'))
    require(not cfg.get('cloud') or cfg['cloud']==cloud)
    save(folder/'host.json',dict(cfg,cloud=cloud),replace=True)
    print('Owner scope and host key verified. Start host, then verify the owner chat and mobile page.')

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('step',choices='status create init lock push resume-push release scope db-split db-init db-promote render activate node-key'.split())
    p.add_argument('--alias')
    p.add_argument('--name',default='Feishu Agent Orchestrator')
    p.add_argument('--reason')
    for key in ('enable-database','approve-database-change','existing-dev'):p.add_argument('--'+key,action='store_true')
    folder=private(BASE/'host')
    import fcntl
    with (folder/'installer.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        stage(folder,read(folder/'host.json'),p.parse_args())
