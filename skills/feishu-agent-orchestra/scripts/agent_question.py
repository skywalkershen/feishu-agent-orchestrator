"""Optional stdin/stdout question tool for an active, explicitly enabled CLI.
Only ask for ordinary user input. Never translate an answer into a tool approval.
"""
import json, os, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from live_reply import wait


def ask(data,emit,env=os.environ):
    folder=Path(env['ORCHESTRA_REPLY_PROFILE'])
    chat=env['ORCHESTRA_REPLY_CHAT']
    turn=env['ORCHESTRA_REPLY_TURN']
    if not folder.is_absolute() or chat not in ('buddy','antigravity'):raise ValueError()
    if not isinstance(data,dict) or set(data)-{'title','options'}:raise ValueError()
    title=data.get('title')
    options=data.get('options',[])
    if (not isinstance(title,str) or not title.strip() or len(title)>1000
            or not isinstance(options,list) or len(options)>8
            or any(not isinstance(x,str) or not x.strip() or len(x)>120 for x in options)):
        raise ValueError()
    item=dict(id='choice',title=title,options=options)
    return wait(folder,chat,turn,[item],lambda values:emit({'answer':values['choice']}))


if __name__=='__main__':
    os.umask(0o077)
    def emit(data):print(json.dumps(data,ensure_ascii=False),flush=True)
    try:
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:raise ValueError()
        if not ask(json.loads(raw),emit):emit({'error':'expired'})
    except Exception:
        emit({'error':'unavailable'})
        sys.exit(1)
