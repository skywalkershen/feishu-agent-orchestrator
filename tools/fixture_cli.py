#!/usr/bin/env python3
"""Synthetic CLI responses. Operates only on temporary fixture files."""
import sys,sqlite3,json,uuid,time
from pathlib import Path
from contextlib import closing
base=Path(__file__).resolve().parent
assert (base/'synthetic-only').is_file() and Path.home().resolve()==base
if sys.argv[1:]==['queue','--help']:
    print('--thread --message')
    sys.exit()
assert Path.cwd().parent==base
with Path('count').open('a') as f:f.write('1\n')
if sys.argv[1]=='queue':
    assert sys.argv[2]=='--thread' and sys.argv[4].startswith('--message=')
    tid,text=sys.argv[3],sys.argv[4][10:]
    assert 'approved-source' in text
    with closing(sqlite3.connect(base/'.codex/thread_history_1.sqlite')) as db,db:
        assert db.execute('select id from synthetic').fetchone()[0]==tid
        db.execute("insert into thread_turns values (?,'new',3,'completed','3')",(tid,))
        for i,item in enumerate([dict(type='userMessage',content=[dict(type='text',text=text)]),dict(type='agentMessage',phase='final_answer',text='desktop-finished')],3):
            db.execute("insert into thread_items values (?,'new',?,?,?,?,?)",(tid,i,str(i),item['type'],json.dumps(item),int(time.time()*1000)))
elif Path.cwd().name=='buddy':
    assert 'approved-source' in sys.argv[2]
    print(json.dumps(dict(session_id='synthetic-session',result='buddy-finished')))
else:
    assert all(s in sys.argv[2] for s in ['desktop-finished','buddy-finished'])
    print(json.dumps(dict(status='SUCCESS',conversation_id='synthetic-id',response='merged-ok')))
