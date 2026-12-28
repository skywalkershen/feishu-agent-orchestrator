"""Conversation-scoped file handles. No paths are accepted from the gateway."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from urllib.parse import unquote
from worker import CHUNK

TYPES = {'.md':'text/markdown','.markdown':'text/markdown','.html':'text/html',
         '.htm':'text/html','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
         '.webp':'image/webp','.gif':'image/gif','.mp4':'video/mp4','.webm':'video/webm',
         '.mov':'video/quicktime'}
LINK = re.compile(r'\]\(([^)\n]{1,2048})\)')
LIMIT = 256*1024*1024

def signature(st):
    if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1
            or not 0 < st.st_size <= LIMIT):
        raise PermissionError()
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def open_asset(root, parts):
    fd = os.open(root,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:
        for name in parts[:-1]:
            child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY,dir_fd=fd)
            os.close(fd)
            fd=child
        file=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        return os.fdopen(file,'rb')
    finally:
        os.close(fd)


class Assets:
    def __init__(self,secret):
        self.key=secret.encode()
        self.lock=threading.Lock()
        self.index={}

    def metadata(self,tid,root,link):
        s=unquote(link.strip().strip('<>').split('#',1)[0])
        if '://' in s or '\x00' in s:
            raise ValueError()
        p=Path(s)
        if not p.is_absolute():
            p=root/p
        parts=p.relative_to(root).parts
        mime=TYPES[p.suffix.lower()]
        if not parts or any(part.startswith('.') for part in parts):
            raise PermissionError()
        with open_asset(root,parts) as stream:
            stamp=signature(os.fstat(stream.fileno()))
        payload=json.dumps([tid,str(root),parts,stamp]).encode()
        token=hmac.new(self.key,payload,hashlib.sha256).hexdigest()[:24]
        with self.lock:
            if len(self.index)>=4096:
                self.index.pop(next(iter(self.index)))
            self.index[token]=(tid,root,parts,stamp,mime,time.monotonic()+3600)
        kind = '图片' if mime.startswith('image/') else '视频' if mime.startswith('video/') else '报告'
        return dict(id=token,name=p.name,mime=mime,size=stamp[2],kind=kind,
                    rel='/'.join(parts),ext=p.suffix.lower()[1:],auto=False)

    def collect(self,tid,root,messages):
        assets={}
        for msg in messages:
            if msg['role'] not in ('Codex','进度'):
                continue
            for link in LINK.findall(msg['text'])[:32]:
                if len(assets)>=256:
                    break
                try:
                    meta=self.metadata(tid,root,link)
                except (KeyError,ValueError,OSError):
                    continue
                assets[meta['id']]=meta
                msg['refs'].append(meta['id'])
                msg['text']=msg['text'].replace(']('+link+')','](/file/'+meta['id']+')')
                msg['text']=re.sub(r'!\[([^\]\n]*)\]\(/file/'+meta['id']+r'\)',
                                   lambda m:'['+(m[1] or meta['name'])+'](/file/'+meta['id']+')',
                                   msg['text'])
        return assets

    def chunk(self,tid,root,job):
        with self.lock:
            owner,path,parts,stamp,mime,until=self.index[job['token']]
        if time.monotonic()>=until:
            raise KeyError()
        if tid!=owner or root!=path:
            raise PermissionError()
        offset=int(job.get('offset',0))
        if not 0<=offset<stamp[2]:
            raise ValueError()
        with open_asset(root,parts) as f:
            if signature(os.fstat(f.fileno()))!=stamp:
                raise PermissionError()
            f.seek(offset)
            data=f.read(CHUNK)
            if signature(os.fstat(f.fileno()))!=stamp:
                raise PermissionError()
        return dict(total=stamp[2],mime=mime,bytes=base64.b64encode(data).decode())
