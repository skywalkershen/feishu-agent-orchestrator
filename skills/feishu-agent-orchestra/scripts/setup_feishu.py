"""Start a dedicated Feishu app wizard. Never select the first sender as owner."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def profiles(cli):
    data=json.loads(subprocess.check_output([cli,'profile','list'],timeout=15))
    if not isinstance(data,list) or any(not isinstance(p,dict) or not p.get('name') for p in data):
        raise SystemExit('Unknown profile list format. Inspect CLI version before proceeding.')
    return data


def onboard(cli, name, create=False):
    if not re.fullmatch(r'mill-[A-Za-z0-9_-]{1,28}',name):
        raise SystemExit('Choose a dedicated mill- profile')
    current=profiles(cli)
    if any(row['name'].casefold()==name.casefold() for row in current):
        print('Existing profile preserved. Confirm it belongs to your personal bot before binding.')
        return
    if not create:
        print('No dedicated app yet. The owner must approve creation and complete Feishu confirmation.')
        return
    previous={p['name'] for p in current if p.get('active')}
    subprocess.run([cli,'config','init','--new','--name',name,'--brand','feishu'],check=True)
    after=profiles(cli)
    if not any(p['name']==name for p in after):
        raise SystemExit('App creation unconfirmed. Inspect Feishu before retrying.')
    if previous and previous!={p['name'] for p in after if p.get('active')}:
        raise SystemExit('Check active profile before continuing. No automatic profile switches.')
    print('Named profile found. Check bot, visibility and event permissions before binding.')


def bind(cli,name,path):
    if not re.fullmatch(r'mill-[A-Za-z0-9_-]{1,28}',name):
        raise SystemExit('Choose a dedicated mill- profile')
    entries=[r for r in profiles(cli) if r['name']==name]
    if len(entries)!=1 or not entries[0].get('appId'):
        raise SystemExit('Verify the dedicated profile first.')
    if not path.is_file() or path.is_symlink() or path.resolve()!=path.absolute():
        raise SystemExit('First initialize a local board with mill.py init.')
    if os.name=='posix' and (path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077
                             or path.parent.stat().st_uid!=os.getuid() or path.parent.stat().st_mode & 0o077):
        raise SystemExit('Use a private configuration folder and file.')
    cfg=json.loads(path.read_text(encoding='utf8'))
    if not cfg.get('sources') or cfg.get('profile',name)!=name:
        raise SystemExit('Check existing sources and profile. Nothing changed.')
    result=json.loads(subprocess.check_output(
        [cli,'--profile',name,'auth','status','--json','--verify'],timeout=25))
    auth=result.get('data',result)
    owner=auth.get('identities',{}).get('user',{}).get('openId','')
    if (auth.get('verified') is not True or not re.fullmatch(r'ou_[A-Za-z0-9_-]+',owner)
            or cfg.get('owner',owner)!=owner):
        raise SystemExit('Owner not verified or changed. Check your dedicated login.')
    cfg.update(owner=owner,profile=name)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf8') as out:
        json.dump(cfg,out,ensure_ascii=False,indent=2)
    os.replace(out.name,path)
    print('Verified user bound locally. Bot replies remain off.')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--profile',default='mill-private')
    options=p.add_mutually_exclusive_group()
    options.add_argument('--create',action='store_true')
    options.add_argument('--bind-verified-owner',action='store_true')
    args=p.parse_args()
    os.umask(0o077)
    cli=shutil.which('lark-cli')
    if not cli:p.error('Install lark-cli and check its version first.')
    if args.bind_verified_owner:
        bind(cli,args.profile,Path.home()/'.config/mill/config.json')
    else:
        onboard(cli,args.profile,args.create)
