#!/usr/bin/env python3
"""Synthetic chats for isolated acceptance. No model calls."""
import json,sys
from pathlib import Path
job=json.load(sys.stdin)
kind=job['kind']
p=Path('synthetic.json')
def m(id,role,text,turn='old'):
    return dict(id=str(id),role=role,text=text,roundKey=turn,refs=[],ts=1700000000000+id)
messages=json.loads(p.read_text()) if p.exists() else [
    m(i,'我' if i%3==0 else '进度' if i%3==1 else 'Codex','校验记录 '+str(i)) for i in range(58)
]+[m(58,'Codex','## 验收图\n\n**确认结果**\n\n~~~mermaid\ngraph LR\nA --> B\n~~~')]
if kind=='watch':
    rows=[dict(id='c'+str(i),title='审阅 '+str(i),project='Isolated',pid='p',time=0,state='completed',arch=False,queued=0) for i in range(510)]
    out=dict(rows=rows)
elif kind=='history':
    end=int(job.get('before') or len(messages))
    out=dict(messages=messages[max(end-30,0):end],assets={},turn=messages[-1]['roundKey'],state='completed',older=str(end-30) if end>30 else '')
elif kind=='submit':
    text=job['text']
    with Path('count').open('a') as f:f.write(job['request']+'\n')
    if 'merge' in text:assert 'result-mac' in text and 'result-linux' in text
    messages.extend([m(len(messages),'我',text,job['request']),m(len(messages)+1,'Codex','result-'+Path.cwd().name,job['request'])])
    p.write_text(json.dumps(messages))
    out=dict(ok=True,delivery='queued')
else:raise ValueError()
print(json.dumps(out))
