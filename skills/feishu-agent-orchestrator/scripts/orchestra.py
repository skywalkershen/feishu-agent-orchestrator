"""Private host + independently approved device installer. Python 3.9+."""
import argparse,getpass,json,os,plistlib,re,shlex,shutil,subprocess,sys,time
from pathlib import Path
from orchestra_node import Node,origin
import cloud_link
from orchestra_server import Hub,serve,ROOT,STATIC
from orchestra_store import require,valid,sha,dump
from setup_worker import prepare,save,executable
from setup_feishu import onboard,profiles
from worker import CLI_NAMES

HERE=Path(__file__).resolve()
BASE=Path.home()/'.orchestra'

def private(p):
    p.mkdir(mode=0o700,exist_ok=True)
    require(p.resolve()==p and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077)
    return p
def read(p):
    require(p.is_file() and p.resolve()==p and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077)
    return json.loads(p.read_text())

def inspect(cli,*args):
    p=subprocess.run([*cli,*args],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30,check=True)
    obj=json.loads(p.stdout)
    return obj.get('data',obj)

def install_hooks(root,config,backup,alias):
    import tempfile
    handler=root/'orchestra_hook.py'
    if not handler.is_file() or handler.is_symlink():raise ValueError('handler')
    if config.is_symlink() or config.exists() and config.stat().st_uid!=os.getuid():raise ValueError('config')
    old=config.read_bytes() if config.exists() else b'{}'
    data=json.loads(old)
    command=shlex.join([sys.executable,'-I','-B',str(handler),alias])
    hooks=data.setdefault('hooks',{})
    count=0
    for event in ('PermissionRequest','PostToolUse','Stop'):
        groups=hooks.setdefault(event,[])
        if any(h.get('command')==command for g in groups for h in g.get('hooks',[])):continue
        group={'hooks':[dict(type='command',command=command,timeout=135)]}
        if event=='PostToolUse':group['matcher']='^(request_user_input_async|.*__request_user_input_async|Bash|apply_patch)$'
        groups.append(group)
        count+=1
    if not count:return 0
    with (backup/'hooks.json').open('xb') as f:f.write(old)
    with tempfile.NamedTemporaryFile(dir=config.parent,delete=False) as f:
        f.write((json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode())
        f.flush();os.fsync(f.fileno())
    if (config.read_bytes() if config.exists() else b"{}")!=old:raise ValueError('concurrent modification')
    os.replace(f.name,config)
    return count

def provision(folder,a):
    path=folder/'host.json'
    cfg=read(path) if path.exists() else {}
    url=a.origin or cfg.get('origin') or 'http://127.0.0.1:'+str(a.port)
    u=origin(url)
    require(not cfg or (cfg['origin']==url and cfg['port']==a.port))
    if a.local:require(not a.origin and not cfg.get('owner') and not cfg.get('managed') and u.scheme=='http')
    if not a.local and u.scheme=='http':
        if cfg and not cfg.get('managed'):raise SystemExit('Keep local test data isolated. Use a fresh host for cloud setup.')
        cfg['managed']=True
        require(not a.origin)
    if a.origin:require(u.scheme=='https')
    if u.scheme=='http':require(u.port==a.port)
    cfg.update(port=a.port,origin=url)
    if not a.local:
        cli=shutil.which('lark-cli')
        require(cli and re.fullmatch('mill-[A-Za-z0-9_-]{1,28}',a.profile))
        require(cfg.get('profile',a.profile)==a.profile)
        ledger=folder/'creation.json'
        known=[p for p in profiles(cli) if p['name']==a.profile]
        if not known:
            if ledger.exists():raise SystemExit('Creation unconfirmed. Check the console before issuing another creation request.')
            if not a.create_app:raise SystemExit('Approve --create-app to open the private Feishu app wizard.')
            save(ledger,dict(profile=a.profile,phase='requested'))
            onboard(cli,a.profile,True)
            known=[p for p in profiles(cli) if p['name']==a.profile]
        require(len(known)==1 and known[0].get('appId') and known[0]['appId']==cfg.get('app',known[0]['appId']))
        if not ledger.exists() and not path.exists() and not a.adopt:raise SystemExit('Existing dedicated profile requires --adopt after owner check.')
        command=[cli,'--profile',a.profile]
        def status():
            try:
                s=inspect(command,'auth','status','--json','--verify')
                if s.get('verified') is True:return s['identities']['user']['openId']
            except (subprocess.SubprocessError,KeyError,ValueError):pass
        owner=status()
        if not owner and a.authorize:
            subprocess.run(command+['auth','login','--scope',a.scope],check=True)
            owner=status()
        require(owner and re.fullmatch('ou_[A-Za-z0-9_-]+',owner) and owner==cfg.get('owner',owner))
        bot=inspect(command,'api','GET','/open-apis/bot/v3/info','--as','bot')['open_id']
        require(bot and bot==cfg.get('bot',bot))
        subprocess.run(command+['event','consume','im.message.receive_v1','--as','bot','--dry-run'],check=True,stdout=subprocess.DEVNULL)
        if a.slash and not cfg.get('slash'):
            subprocess.run(command+['application','+slash-command-create','--command','mo','--description','打开个人工作台','--as','bot'],check=True)
            cfg['slash']=True
        cfg.update(app=known[0]['appId'],owner=owner,bot=bot,profile=a.profile,cli=cli)
        if a.group is not None:
            require(all(re.fullmatch('oc_[A-Za-z0-9_-]+',g) for g in a.group))
            cfg['groups']=a.group
        if getattr(a,'clear_groups',False):cfg['groups']=[]
        if a.model_routing:cfg['modelRouting']=True
    if not cfg.get('managed') and any(not (ROOT/path).is_file() for path,_ in STATIC.values()):
        subprocess.run(['npm','ci','--omit=dev','--ignore-scripts','--no-fund','--no-audit'],cwd=ROOT,check=True)
    require(cfg.get('managed') or all((ROOT/path).is_file() for path,_ in STATIC.values()))
    save(path,cfg,replace=path.exists())
    Hub(folder,cfg)
    if cfg.get('managed') and not cfg.get('cloud'):
        print('Bot bound. Complete cloud_setup.py before starting services or importing projects.')
        if a.service or getattr(a,'action','')=='install':raise SystemExit('Cloud pending. Resume after activation.')
        return
    print('Host ready:',cfg.get('cloud',{}).get('url',url),'· verify actual private message, event delivery and release visibility before adding workstations.')
    if a.service:service('host')

def add(folder,a):
    require(valid(a.alias) and a.alias!='host')
    path=folder/'node.json'
    saved=read(path) if path.exists() else None
    if a.remote:
        url=a.remote
        if '/app/' in url:cloud_link.address(url)
        else:require(origin(url).scheme=='https')
    else:
        host=private(BASE/'host')
        config=read(host/'host.json')
        require(not config.get('managed') or config.get('cloud'))
        url='http://127.0.0.1:'+str(config['port'])
    if saved:
        require(saved['origin']==url)
        if a.root:
            require(saved['agent']==a.agent and saved['root']==str(Path(a.root[0]).expanduser().resolve())
                    and saved['grant']==grant(a))
        cfg=saved
    else:
        require(a.root and a.access in ('operate','inspect'))
        write=a.access=='operate'
        require(not write or a.agent!='cursor')
        a.url='https://example.invalid/openapi/worker' # prepare checks the legacy transport; discard it.
        a.write_root=(a.write_root or a.root) if write else []
        require(not a.hooks or (write and a.agent in ('codex','antigravity','workbuddy')))
        a.jsonl=False
        a.legacy_readonly=False
        a.media=a.agent=='codex' and not a.no_media
        a.manage_queue=a.agent=='codex' and write and not a.no_queue
        a.allow_create=a.agent=='codex' and write and not a.chat and not a.no_create
        a.allow_runner=bool(a.runner)
        require(not a.runner or (write and not a.chat and a.agent=='codex'))
        cfg=prepare(a)
        cfg.pop('url')
        if a.remote and '/app/' in url:
            require(sys.stdin.isatty())
            key=getpass.getpass('Dedicated node-only OpenAPI key: ').strip()
            require(len(key)>12)
            cfg['cloud']=dict(url=url,key=key)
        cfg.update(alias=a.alias,origin=url,chats=a.chat,grant=grant(a),liveReplies=a.hooks)
        caps=cfg['capabilities']
        if write:
            caps.append('result')
            if a.agent=='codex' and a.media:caps.append('upload')
        if a.reference and a.agent!='cursor':caps.append('reference')
        if a.controls:
            require(write and a.agent=='codex')
            import websockets.sync.client
            caps.extend(['interrupt','steer'])
        if a.runner:
            import local_runner
            for p in cfg['writeRoots']:local_runner.project(p)
            runner=folder/'runner.json'
            data=dict(enabled=True,codex=cfg['exe'],projects=[dict(root=r,name=Path(r).name,mode=a.runner) for r in cfg['writeRoots']])
            if runner.exists():require(read(runner)==data)
            else:save(runner,data)
        node=Node(cfg,folder)
        rows=node.rows()
        require(not a.chat or set(a.chat)<={r['id'] for r in rows})
        save(path,cfg)
    if a.hooks and cfg.get('roots'):
        require(cfg.get('liveReplies') and cfg['write'])
        install_hooks(HERE.parent,Path.home()/'.codex/hooks.json',folder,a.alias)
    device=sha(cfg['secret'])
    if a.remote:
        # Re-use an already approved secret after an interrupted join.
        try:cloud_link.node(cfg,'/worker',dict(secret=cfg['secret'],probe=True));state='active'
        except PermissionError:
            code=getpass.getpass('Invitation from your own workbench: ')
            state=cloud_link.node(cfg,'/join',dict(secret=cfg['secret'],caps=cfg['capabilities'],agent=cfg['agent'],alias=a.alias,code=code))['status']
    else:
        state=Hub(host,config).enroll(device,a.alias,cfg['agent'],cfg['capabilities'])
    print(a.alias,device[:16],state,','.join(cfg['capabilities']))
    if state=='pending':print('Compare fingerprint on the owner workbench before approving.')
    if a.service:service(a.alias)

def grant(a):
    return [a.access,a.chat,a.runner,a.reference,a.controls,a.hooks,a.no_create,a.no_queue,a.no_media,a.archived,
            [str(Path(x).expanduser().resolve()) for x in a.root],
            [str(Path(x).expanduser().resolve()) for x in ((a.write_root or a.root) if a.access=='operate' else [])]]

def service(alias,remove=False):
    require(valid(alias))
    label='local.feishu.orchestra.'+alias
    cmd=[sys.executable,'-B',str(HERE),'run','--alias',alias]
    if sys.platform=='darwin':
        path=Path.home()/'Library/LaunchAgents'/(label+'.plist')
        target='gui/'+str(os.getuid())
        body=plistlib.dumps(dict(Label=label,ProgramArguments=cmd,RunAtLoad=True,KeepAlive=True,ThrottleInterval=10,
            EnvironmentVariables={'PATH':os.environ['PATH']},StandardErrorPath=str(BASE/alias/'service.log')))
        start=['launchctl','bootstrap',target,str(path)]
        stop=['launchctl','bootout',target+'/'+label]
    elif sys.platform.startswith('linux'):
        path=Path.home()/'.config/systemd/user'/(label+'.service')
        def quote(s):
            require(not any(ord(c)<32 for c in s))
            return '"'+s.replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$')+'"'
        body=('[Unit]\nDescription=Private Orchestra '+alias+'\n[Service]\nUMask=0077\nExecStart='+' '.join(map(quote,cmd))+'\nRestart=always\nRestartSec=8\n[Install]\nWantedBy=default.target\n').encode()
        start=['systemctl','--user','enable','--now',path.name]
        stop=['systemctl','--user','disable','--now',path.name]
    else:raise SystemExit('Unsupported supervisor. Use foreground run.')
    require(not path.is_symlink())
    if path.exists():require(path.read_bytes()==body)
    if remove:
        if path.exists():
            subprocess.run(stop,check=True)
            path.unlink()
        return
    path.parent.mkdir(exist_ok=True,parents=True)
    if not path.exists():
        with path.open('xb') as f:f.write(body)
    if sys.platform=='darwin':
        if subprocess.run(['launchctl','print',target+'/'+label],capture_output=True).returncode==0:return
    else:subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    subprocess.run(start,check=True)

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['install','init','add','run','status','service','disable','login','invite','revoke','doctor'])
    p.add_argument('--alias',default='host')
    p.add_argument('--profile',default='mill-private')
    p.add_argument('--origin')
    p.add_argument('--port',type=int,default=8787)
    p.add_argument('--scope',default='contact:user.base:readonly')
    p.add_argument('--group',action='append')
    p.add_argument('--agent',choices=['codex','cursor','workbuddy','antigravity','stdio'],default='codex')
    p.add_argument('--remote')
    p.add_argument('--access',choices=['inspect','operate'])
    p.add_argument('--root',action='append')
    p.add_argument('--write-root',action='append')
    p.add_argument('--chat',action='append')
    p.add_argument('--runner',choices=['read-only','workspace-write'])
    p.add_argument('--anchor')
    p.add_argument('--exe')
    for flag in ('service','local','create-app','adopt','authorize','slash','model-routing','controls','hooks','reference','no-media','no-queue','no-create','archived'):
        p.add_argument('--'+flag,action='store_true')
    a=p.parse_args()
    require(valid(a.alias) and 1024<=a.port<=65535)
    private(BASE)
    folder=private(BASE/a.alias)
    if a.action=='install':
        require(a.alias!='host' and a.root and a.access and not a.remote)
        provision(private(BASE/'host'),a)
        return add(folder,a)
    if a.action=='init':
        require(a.alias=='host')
        return provision(folder,a)
    if a.action=='add':return add(folder,a)
    if a.action in ('service','disable'):return service(a.alias,a.action=='disable')
    if a.alias=='host':
        cfg=read(folder/'host.json')
        if cfg.get('managed') and not cfg.get('cloud'):raise SystemExit('Cloud activation pending')
        hub=Hub(folder,cfg)
        if a.action=='run':
            if cfg.get('owner'):
                require(inspect([cfg['cli'],'--profile',cfg['profile']],'api','GET','/open-apis/bot/v3/info','--as','bot')['open_id']==cfg['bot'])
            serve(hub,cfg['port']).serve_forever()
        elif a.action=='status':print([(d['alias'],d['status'],d['online'],len(d['rows'])) for d in hub.fleet()])
        elif a.action=='doctor':
            import urllib.request
            require(json.load(urllib.request.urlopen(cfg['origin']+'/health',timeout=8))['ok'])
            if cfg.get('owner'):
                cmd=[cfg['cli'],'--profile',cfg['profile']]
                require(inspect(cmd,'api','GET','/open-apis/bot/v3/info','--as','bot')['open_id']==cfg['bot'])
                with hub.tx() as c:
                    proof=c.execute("select max(at) from checks where kind='ownerCard'").fetchone()[0]
                if not proof or proof<time.time()-900:
                    raise SystemExit('Host reachable. Send 工作台 from the owner chat and verify the returned card before proceeding.')
                if cfg.get('cloud'):
                    from cloud_setup import verify
                    verify(cfg)
                    with hub.tx() as c:
                        marks=dict(c.execute("select kind,at from checks"))
                    if marks.get('cloudPoll',0)<time.time()-40 or marks.get('cloudHome',0)<time.time()-900:
                        raise SystemExit('Cloud path not confirmed. Open the workbench from the owner chat and check the coordinator.')
                    print('Owner-only scope, recent relay heartbeat and workbench request verified.')
                print('Recent owner event and card update acknowledged by Feishu. Check rendering on phone.')
            print('Health OK.')
        elif a.action in ('login','invite'):
            require(sys.stdout.isatty())
            if cfg.get('cloud') and a.action=='login':return print(cloud_link.link(cfg))
            print(cfg['origin']+'/#ticket='+hub.ticket() if a.action=='login' else hub.ticket('join',600))
        else:p.error('Specify a device alias')
    elif a.action=='revoke':
        folder=private(BASE/'host')
        hub=Hub(folder,read(folder/'host.json'))
        hub.manage(next(d['id'] for d in hub.fleet() if d['alias']==a.alias),'revoke')
    else:
        cfg=read(folder/'node.json')
        if a.action=='run':
            import fcntl
            lock=(folder/'process.lock').open('a')
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            Node(cfg,folder).run()
        elif a.action in ('status','doctor'):
            cloud_link.node(cfg,'/worker',dict(secret=cfg['secret'],probe=True))
            print('Verified',cfg['alias'],cfg['capabilities'])
        else:p.error('Invalid action')

if __name__=='__main__':main()
