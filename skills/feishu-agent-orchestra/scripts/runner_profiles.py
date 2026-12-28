"""Local Responses gateways. Only public selections may cross the relay."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import chat_gateway as cg

EFFORT=['default','low','medium','high','xhigh']



def directory(folder):
    profiles={}
    local=cg.Gateway(folder/'runner-gateways.json').load()
    for name,p in local['profiles'].items():
        cg.endpoint(p['url'])
        if p.get('linked'):
            try:
                parent=cg.Gateway(folder.parent/'host'/'bot-gateway.json').load()['profiles'][p['linked']]
                if (p['grant']!=parent['grant'] or p['url']!=parent['url'] or parent['expires']<=time.time()):continue
            except (OSError,KeyError,ValueError,cg.Error):continue
        profiles[name]=dict(p,identity=local['revision'])
    return profiles


def settings(folder):
    path=folder/'runner-defaults.json'
    prefs={}
    if path.exists():
        if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode&0o077:raise PermissionError()
        prefs=json.loads(path.read_text())
    profiles=directory(folder)
    options=[dict(name=k,url=p['url'],models=p['models'],expires=p.get('expires',0)) for k,p in profiles.items()]
    name=prefs.get('gateway',next(iter(profiles),''))
    provider=profiles.get(name,{})
    model=prefs.get('model',provider.get('model',''))
    effort=prefs.get('effort',provider.get('effort','default'))
    valid=bool(model and model in provider.get('models',[]) and effort in EFFORT)
    # Do not silently switch to a different account after reauthorization.
    revision=hashlib.sha256(json.dumps([options,[p['identity'] for p in profiles.values()],name,model,effort],sort_keys=True).encode()).hexdigest()[:24]
    return dict(profiles=options,revision=revision,gateway=name,model=model,effort=effort,efforts=EFFORT,ready=valid)


def select(folder,job):
    cfg=settings(folder)
    profile=next((p for p in cfg['profiles'] if p['name']==job['gateway']),None)
    if (job['revision']!=cfg['revision'] or not profile or job['model'] not in profile['models']
        or job['effort'] not in EFFORT):raise PermissionError()
    with tempfile.NamedTemporaryFile(mode='w',dir=folder,delete=False) as f:
        json.dump({k:job[k] for k in ('gateway','model','effort')},f)
        f.flush();os.fsync(f.fileno())
    os.replace(f.name,folder/'runner-defaults.json')
    return settings(folder)


def binding(folder,name,model,effort):
    p=directory(folder)[name]
    if model not in p['models'] or effort not in EFFORT:raise PermissionError()
    return hashlib.sha256(json.dumps([name,p['identity'],p['url'],model,effort]).encode()).hexdigest()


def resolve(folder,row):
    name,model,effort=row['gateway'],row['model'],row['effort']
    p=directory(folder)[name]
    if row['binding']!=binding(folder,name,model,effort):raise PermissionError()
    if p.get('linked'):
        from gateway_device import runner_key
        secret=runner_key(folder,p,model)
    else:secret=p['key']
    cg.endpoint(p['url'])
    if not secret or any(ch in secret for ch in ('\n','\r','\0')):raise PermissionError()
    provider='model_providers.orchestra={name="Orchestra",base_url='+json.dumps(p['url'])+',env_key="ORCHESTRA_RUN_KEY",wire_api="responses",request_max_retries=0,stream_max_retries=0}'
    flags=['-c','model_provider="orchestra"','-c',provider,'-c','shell_environment_policy.inherit="none"','--model',model]
    if effort!='default':flags.extend(['--effort',effort])
    return flags,secret


if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description='Register a local HTTPS Responses gateway without sending the key to Feishu.')
    ap.add_argument('folder',type=Path)
    ap.add_argument('--gateway')
    ap.add_argument('--url')
    ap.add_argument('--model',action='append')
    ap.add_argument('--effort',default='default',choices=EFFORT)
    args=ap.parse_args()
    folder=args.folder.resolve(strict=True)
    if folder.stat().st_uid!=os.getuid() or folder.stat().st_mode&0o077:ap.error('expected owner-only profile')
    if args.gateway:
        if not args.url or not args.model or not sys.stdin.isatty():ap.error('Use a custom name, --url, --model and a private terminal')
        cg.endpoint(args.url)
        secret=getpass.getpass('Runner API key (local only): ').strip()
        if not secret:ap.error('empty credential')
        cg.Gateway(folder/'runner-gateways.json').register(args.gateway,args.url,args.model,args.model[0],key=secret,effort=args.effort)
    print(json.dumps(settings(folder),ensure_ascii=False))
