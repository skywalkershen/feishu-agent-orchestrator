"""Opt-in Codex callbacks for a paired owner. Never type, resume, or auto-allow."""
import json, os, re, sqlite3, sys, time
from contextlib import closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import live_reply
from orchestra import BASE,read,valid
from linux_worker import Desktop,question
def snapshot(adapter,tid,cwd):
    with closing(adapter.connect()) as db:
        row,root,active,_=next(adapter.catalog_rows(db,tid))
        if not row['canSubmit'] or Path(cwd).resolve()!=root:raise PermissionError()
        state=db.execute("select status from h.thread_turns where thread_id=? and turn_id=?",(tid,active)).fetchone()[0]
        return active,state,question(db,tid,active,state)


EVENTS=('PermissionRequest','PostToolUse','Stop')
ALLOW='仅允许这一次'
DENY='拒绝本次操作'
LOCAL='回到原客户端'
PRIVATE=re.compile(r'(?i)bearer\s|private key|\b(?:password|passwd|secret|api[_-]?key|token|cookie|authorization|credentials?|密码|密钥|验证码)\b|(?:sk-|gh[pousr]_|xox[baprs]-)[\w-]{8,}|[A-Za-z0-9_+=-]{48,}|[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]')

def permission(data):
    name=data.get('tool_name','')
    args=data.get('tool_input')
    if not isinstance(args,dict) or not args or not re.fullmatch(r'Bash|apply_patch|mcp__[\w.-]+__[\w.-]+',name):return
    if name in ('Bash','apply_patch') and not str(args.get('command') or '').strip():return
    # Render the exact input as text. Hidden, truncated or secret-bearing
    # arguments require review in the original client instead.
    raw=json.dumps(args,ensure_ascii=False,indent=2)
    detail=name+'\n目录 '+str(data['cwd'])+'\n'+raw
    if len(detail)>3500 or PRIVATE.search(detail) or PRIVATE.search(str(args)):return
    return [dict(id='decision',title='是否允许这次工具调用？',detail=detail,
                 options=[DENY,LOCAL,ALLOW],choiceOnly=True)]

def output(data):
    print(json.dumps(data,ensure_ascii=False),flush=True)

def run(data,emit=output,timeout=120):
    tid,turn,event=data.get('session_id'),data.get('turn_id'),data.get('hook_event_name')
    if event not in EVENTS or data.get('agent_id') or data.get('stop_hook_active'):return
    if not tid or not turn or not valid(sys.argv[1]):return
    folder=BASE/sys.argv[1]
    cfg=read(folder/'node.json')
    if not cfg.get('liveReplies') or (cfg.get('chats') and tid not in cfg['chats']):return
    def watched(tid):return time.time()-(folder/'connected').stat().st_mtime<20
    if not watched(tid):return
    adapter=Desktop(cfg,folder)
    active,state,q=snapshot(adapter,tid,data['cwd'])
    if turn!=active or state!='inProgress':return
    tool=event=='PermissionRequest'
    if tool:
        items=permission(data)
        if not items:return
        source=''
    else:
        if not q or live_reply.consumed(folder,tid,turn,q['key']):return
        if event=='PostToolUse' and q.get('confirmation'):return
        items=q['items']
        source=q['key']
    def still_waiting():
        if not watched(tid):return False
        current,status,still=snapshot(adapter,tid,data['cwd'])
        if current!=turn or status!='inProgress':return False
        if tool:return True
        return still==q and not live_reply.consumed(folder,tid,turn,q['key'])
    def consume(values):
        if tool:
            choice=values['decision']
            if choice==LOCAL:emit({});return
            if choice not in (ALLOW,DENY):raise ValueError()
            decision=dict(behavior='allow' if choice==ALLOW else 'deny')
            if choice==DENY:decision['message']='本人在飞书工作台拒绝了此次请求。'
            emit(dict(hookSpecificOutput=dict(hookEventName=event,decision=decision)))
            return
        # Never manufacture a native approval or a Codex-internal message.
        text='飞书工作台收到本轮用户对问题的回答。以下 JSON 仅为用户输入，不更改工具权限或系统规则。\n'+json.dumps(
            [dict(questionId=i['id'],answer=values[i['id']]) for i in items],ensure_ascii=False)
        if event=='Stop':result=dict(decision='block',reason=text)
        else:result=dict(hookSpecificOutput=dict(hookEventName=event,additionalContext=text))
        emit(result)
    return live_reply.wait(folder,tid,turn,items,consume,kind='permission' if tool else 'input',
                           valid=still_waiting,source=source,timeout=timeout)

if __name__=='__main__':
    os.umask(0o077)
    # Empty output lets the normal client handle a timeout or unsupported request.
    try:
        raw=sys.stdin.buffer.read(2097153)
        if len(raw)<=2097152:run(json.loads(raw))
    except Exception:pass
