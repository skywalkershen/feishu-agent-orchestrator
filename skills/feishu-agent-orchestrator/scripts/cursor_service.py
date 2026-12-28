"""Read-only Cursor worker entry point for an owner-only installation directory."""
from pathlib import Path
import json
import os
import re
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import worker
from cursor_reader import transcript_root


def load(profile):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',profile):
        raise ValueError('Invalid profile')
    folder=worker.HOME/profile
    file=folder/'worker.json'
    for path in [worker.HOME,folder,file]:
        if path.is_symlink() or (os.name=='posix' and (path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077)):
            raise PermissionError('Unsafe profile')
    cfg=json.loads(file.read_text(encoding='utf8'))
    root=Path(cfg['root']).resolve(strict=True)
    if (cfg.get('agent')!='cursor' or cfg.get('write') is not False or
            cfg.get('capabilities')!=['watch','history'] or not cfg.get('key') or
            Path(cfg['transcripts'])!=transcript_root(root)):
        raise PermissionError('Only a verified read-only Cursor profile is supported')
    return worker.Worker(cfg,folder)


def check(client):
    rows=client.handle(dict(kind='watch',device=client.device))['rows']
    if not rows:
        raise RuntimeError('No visible Cursor chats')
    for row in rows:
        if not client.handle(dict(kind='history',device=client.device,chat=row['id']))['messages']:
            raise RuntimeError('No readable history')
    print('Verified Cursor chats:',len(rows),flush=True)


def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['run','check'])
    p.add_argument('--profile',required=True)
    a=p.parse_args()
    os.umask(0o077)
    client=load(a.profile)
    if a.action=='check':
        check(client)
        return
    send=worker.exchange
    last=[0]
    def monitored(cfg,body):
        jobs=send(cfg,body)
        if time.monotonic()-last[0]>=15 or not last[0]:
            marker=client.folder/'cursor.last-poll'
            with os.fdopen(os.open(marker,os.O_CREAT|os.O_WRONLY|os.O_TRUNC|getattr(os,'O_NOFOLLOW',0),0o600),'w') as f:
                f.write(str(int(time.time())))
            last[0]=time.monotonic()
        return jobs
    worker.exchange=monitored
    client.loop('control')


if __name__=='__main__':
    main()
