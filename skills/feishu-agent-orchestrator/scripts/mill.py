"""Personal read-only board. No inbound ports or cloud service required."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from worker import Worker
from cursor_reader import read_project, transcript_root

NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}')
STATES = {'inProgress':'执行中','completed':'已完成','unknown':'待核实',
          'interrupted':'已中断','failed':'失败','offline':'不可达'}
def local(source):
    root = Path(source['path']).expanduser().resolve(strict=True)
    agent = source['agent']
    if not root.is_dir() or root in (Path.home(),Path(root.anchor)):
        raise ValueError('Use a dedicated project or transcript directory')
    if agent == 'Cursor':
        if root.name != 'agent-transcripts':
            raise ValueError('Expected agent-transcripts')
        catalog = read_project(root)
    elif agent == 'Codex':
        with tempfile.TemporaryDirectory() as tmp:
            worker = Worker(dict(root=str(root), secret=os.urandom(32).hex(),
                                 agent='codex', capabilities=['watch']), Path(tmp))
            try:
                catalog = worker.catalog()
            finally:
                worker.db.close()
    else:
        raise ValueError('Unknown reader')
    if not catalog:
        raise ValueError('No readable records')
    return [[agent,hashlib.sha256(k.encode()).hexdigest()[:10],state]
            for k,(_,state,_,_) in sorted(catalog.items(),key=lambda x:x[1][3],reverse=True)[:10]]


def remote(alias):
    if not NAME.fullmatch(alias):
        raise ValueError('Invalid SSH alias')
    # Only the fixed local profile on the remote host decides which project is read.
    reply = subprocess.run(['ssh','-T','-oBatchMode=yes','-oStrictHostKeyChecking=yes',
                            '-oClearAllForwardings=yes','-oForwardAgent=no','-oConnectTimeout=5',
                            alias,'python3 -I -B .local/share/mill/mill.py export'],
                           stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           check=True,timeout=12)
    return json.loads(reply.stdout)


def gather(config, reader=local, ssh=remote):
    rows = []
    sources = config['sources']
    if not isinstance(sources,dict) or not 1 <= len(sources) <= 8:
        raise ValueError('Choose 1–8 sources')
    for name,src in sources.items():
        if not NAME.fullmatch(name):
            raise ValueError('Invalid source alias')
        try:
            records = ssh(src['ssh']) if 'ssh' in src else reader(src)
            if not isinstance(records,list) or not 1 <= len(records) <= 10:
                raise ValueError()
            checked = []
            for agent,ref,state in records:
                if agent not in ('Codex','Cursor') or not re.fullmatch('[a-f0-9]{10}',ref) or state not in STATES:
                    raise ValueError()
                checked.append([name,agent,ref,state,'Chat '+ref,'只读状态。未导出标题或消息正文。'])
            rows.extend(checked)
        except (ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError):
            rows.append([name,'—','—','offline','无法读取','请检查授权、日志格式或工作机连接。'])
    return rows


def board(rows):
    data = json.dumps(dict(rows=rows,states=STATES),ensure_ascii=False).replace('<','\\u003c')
    return (HERE/'board.html').read_text(encoding='utf8').replace('/*DATA*/',data)


def status(event, owner, seen, now):
    if not isinstance(event,dict) or not isinstance(owner,str) or not re.fullmatch('ou_[a-zA-Z0-9_-]+',owner):
        return False
    fields = dict(type='im.message.receive_v1',sender_type='user',chat_type='p2p',
                  sender_id=owner,message_type='text',content='/mill')
    mid = event.get('message_id')
    stamp = event.get('create_time')
    if any(event.get(k)!=v for k,v in fields.items()) or not isinstance(mid,str) or not re.fullmatch('om_[a-zA-Z0-9_-]{1,128}',mid):
        return False
    if not isinstance(stamp,str) or not re.fullmatch('[0-9]{13}',stamp) or not -5 <= now-int(stamp)/1000 <= 120:
        return False
    for k in list(seen):
        if now-seen[k]>130:
            del seen[k]
    if mid in seen:
        return False
    seen[mid]=now
    return True


def bot(config):
    profile,owner=config['profile'],config['owner']
    if not NAME.fullmatch(profile) or not re.fullmatch('ou_[a-zA-Z0-9_-]+',owner):
        raise ValueError('Use a dedicated profile and verified owner')
    cmd=[shutil.which('lark-cli') or 'lark-cli','--profile',profile]
    seen={}
    with subprocess.Popen(cmd+['event','consume','im.message.receive_v1','--as','bot'],
                          stdout=subprocess.PIPE) as proc:
        try:
            for line in proc.stdout:
                try:
                    e=json.loads(line)
                except ValueError:
                    continue
                if not status(e,owner,seen,time.time()):
                    continue
                rows=gather(config)
                body='Feishu Agent Orchestrator · 最近会话状态\n'+'\n'.join(' / '.join((n,a,r,STATES[s])) for n,a,r,s,*_ in rows)
                try:
                    subprocess.run(cmd+['im','+messages-reply','--as','bot','--message-id',e['message_id'],
                                   '--idempotency-key',hashlib.sha256(e['message_id'].encode()).hexdigest()[:40],
                                   '--text','-'],input=body.encode(),stdout=subprocess.DEVNULL,
                                   check=True,timeout=20)
                except subprocess.SubprocessError:
                    print('Reply unconfirmed. Check in Feishu before requesting again.',file=sys.stderr)
        finally:
            if proc.poll() is None:
                proc.terminate()
    raise SystemExit('Feishu listener stopped. Check the CLI diagnostics.')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['init','board','export','bot'])
    p.add_argument('--enable-owner-replies',action='store_true')
    p.add_argument('--project',type=Path)
    p.add_argument('--agent',choices=['codex','cursor'],default='codex')
    p.add_argument('--alias',default='Studio')
    a=p.parse_args()
    os.umask(0o077)
    if a.action=='init':
        if not a.project or not NAME.fullmatch(a.alias):
            p.error('Provide --project and a short ASCII alias')
        root=a.project.expanduser().resolve(strict=True)
        if not root.is_dir() or root in (Path.home(), Path(root.anchor)):
            p.error('Choose one project directory')
        source=(dict(agent='Cursor',path=str(transcript_root(root))) if a.agent=='cursor'
                else dict(agent='Codex',path=str(root)))
        cfgfile=Path.home()/'.config/mill/config.json'
        if cfgfile.exists():
            p.error('Existing configuration preserved. Edit it locally.')
        local(source)
        cfgfile.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with cfgfile.open('x',encoding='utf8') as f:
            json.dump(dict(sources={a.alias:source}),f,ensure_ascii=False,indent=2)
        print('Read-only source added. Run board to refresh.')
        return
    cfg=json.loads((Path.home()/'.config/mill/config.json').read_text(encoding='utf8'))
    if a.action=='bot':
        if not a.enable_owner_replies:
            p.error('Owner replies require explicit opt-in')
        return bot(cfg)
    if a.action=='export':
        print(json.dumps(local(cfg['export'])))
        return
    rows=gather(cfg)
    target=Path(tempfile.mkdtemp(prefix='mill-'))/'index.html'
    target.write_text(board(rows),encoding='utf8')
    print(target.as_uri())
    if any(row[3]=='offline' for row in rows):
        raise SystemExit('Some sources are unavailable. See the board.')


if __name__=='__main__':
    main()
