"""Exercise the three distinct provider adapters without installed clients."""
import sqlite3,time,shutil,json,uuid
from contextlib import closing
from pathlib import Path
def mixed(base,s,cmd,wait):
    assert base.name and (base/'.orchestra').is_dir()
    cli=base/'synthetic'
    (base/'synthetic-only').touch()
    shutil.copyfile(Path(__file__).with_name('fixture_cli.py'),cli)
    cli.chmod(0o700)
    home=base/'.codex'
    home.mkdir()
    tid,src=str(uuid.uuid4()),str(uuid.uuid4())
    with closing(sqlite3.connect(home/'state_5.sqlite')) as db,db:
        db.execute('create table threads (id,cwd,archived,creator_user_id,creator_account_id,name,title,updated_at,source,originator)')
        for i in (tid,src):
            db.execute("insert into threads values (?,?,0,'test','test','same','same',?, 'vscode','Codex Desktop')",(i,str(base/'desk'),int(time.time())))
    with closing(sqlite3.connect(home/'queue_1.sqlite')) as db:db.execute('create table queued_items(thread_id)')
    with closing(sqlite3.connect(home/'thread_history_1.sqlite')) as db,db:
        db.execute('create table synthetic(id)')
        db.execute('insert into synthetic values(?)',(tid,))
        db.execute('create table thread_turns(thread_id,turn_id,rollout_ordinal,status,first_user_item_id)')
        db.execute('create table thread_items(thread_id,turn_id,rollout_ordinal,item_id,item_type,item_json,created_at_ms)')
        for i in (tid,src):
            db.execute("insert into thread_turns values (?,'old',0,'completed','0')",(i,))
            item=dict(type='agentMessage',phase='final_answer',text='approved-source' if i==src else 'unrelated')
            db.execute("insert into thread_items values (?,'old',1,'1','agentMessage',?,?)",(i,json.dumps(item),int(time.time()*1000)))
    for alias,agent in [('desk','codex'),('buddy','workbuddy'),('review','antigravity')]:
        (base/alias).mkdir()
        args=['--anchor',tid] if alias=='desk' else []
        cmd('add','--alias',alias,'--root',str(base/alias),'--agent',agent,'--exe',str(cli),'--access','operate','--reference',*args)
        cmd('run','--alias',alias,run=True)
    wait(lambda:sum(len(d['rows']) for d in s.fleet() if d['alias'] in ('desk','buddy','review'))==4)
    prompt=f'ref desk/{src}\ndesk/{tid} client\nbuddy/buddy server\n=> review/antigravity merge'
    key=str(uuid.uuid4())
    for _ in range(2):s.launch(key,prompt,s.plan(prompt)['revision'],60)
    wait(lambda:s.flows()[0]['state']!='running')
    f=s.flows()[0]
    assert f['state']=='completed' and f['nodes'][-1]['result']=='merged-ok',f
    assert all((base/a/'count').read_text()=='1\n' for a in ('desk','buddy','review'))
    print('Mixed adapters PASS: synthetic Codex index + CLI, WorkBuddy CLI, Antigravity CLI, reference never written, 2 -> 1, repeated plan deduplicated')
