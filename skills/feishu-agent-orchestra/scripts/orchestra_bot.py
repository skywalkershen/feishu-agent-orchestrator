"""Dedicated profile only. LLM output is an editable proposal, never authority."""
import json,os,re,subprocess,time,threading
from concurrent.futures import ThreadPoolExecutor
from orchestra_store import uid,sha,dump,require
from linux_worker import clean
import chat_gateway as cg
import chat_intents

def card(title,body,url=None):
    elements=[dict(tag='div',text=dict(tag='plain_text',content=clean(body)[:2600]))]
    if url:elements.append(dict(tag='action',actions=[dict(tag='button',type='primary',text=dict(tag='plain_text',content='打开个人工作台'),url=url)]))
    return dump(dict(config=dict(wide_screen_mode=True,update_multi=True,enable_forward=False),
                     header=dict(title=dict(tag='plain_text',content=title[:90]),template='blue'),elements=elements))

class Selection:
    def __init__(self,hub):self.h=hub
    def list(self):
        rows=[dict(r,id=d['id']+'/'+r['id'],chat=r['id'],target=d['id'],agent=d['agent'],
                     device=d['name'],writable=r['canSubmit'],status=r.get('status',r['state']))
                for d in self.h.fleet() for r in d['rows']]
        return sorted(rows,key=lambda r:r.get('time',0),reverse=True)
    def read(self,row,kind):
        if kind not in ('history','files'):return row['state']
        key=self.h.rpc(row['target'],dict(kind=kind,chat=row['chat']),uid())
        for _ in range(24):
            reply=self.h.receipt(key)
            if reply['state']=='done':
                a=reply['answer']
                if kind=='files':return '\n'.join(x['name'] for x in a[:12]) or '暂无产物'
                return clean('\n'.join(m['role']+' · '+m['text'] for m in a['messages'][-4:])[-1500:])
            time.sleep(.5)
        return '设备暂未回复'
    def submit(self,row,prompt,key):
        self.h.rpc(row['target'],dict(kind='submit',request=key,mode='queue',chat=row['chat'],text=prompt,files=[]),key)
        return '已提交给中转，等待设备确认。请在工作台核对，勿重复发送。'

class Bot:
    def __init__(self,hub):
        self.h=hub
        self.cfg=hub.config
        self.cli=[self.cfg['cli'],'--profile',self.cfg['profile']]
        self.pool=ThreadPoolExecutor(3)
        self.dialog=chat_intents.Dialog(hub.gateway,Selection(hub))
        self.lock=threading.Lock()

    def call(self,args,value):
        r=subprocess.run(self.cli+args,input=value.encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20,check=True)
        obj=json.loads(r.stdout)
        require(obj['ok'])
        return obj.get('data') or {}

    def entry(self,view):
        if self.cfg.get('cloud'):
            from cloud_link import link
            return link(self.cfg,view)
        return self.cfg['origin']+'/#ticket='+self.h.ticket()+'&'+view

    def send(self,key,title,body,view='',group=None):
        address=['+messages-send','--user-id',self.cfg['owner']] if not group else ['+messages-reply','--message-id',group]
        url=None if group else self.entry(view)
        result=self.call(['im',*address,'--as','bot','--idempotency-key',sha(key)[:32],'--msg-type','interactive','--content','-'],card(title,body,url))
        mid=result['message_id']
        require(re.fullmatch('om_[a-zA-Z0-9_-]+',mid))
        return mid

    def patch(self,mid,title,body,view='',public=False):
        url=None if public else self.entry(view)
        self.call(['im','messages','patch','--as','bot','--message-id',mid,'--data','-'],dump(dict(content=card(title,body,url))))

    def event(self,event):
        cfg=self.cfg
        if (event.get('type')!='im.message.receive_v1' or event.get('sender_type')!='user'
            or event.get('sender_id')!=cfg['owner'] or event.get('message_type') not in ('text','post')
            or abs(time.time()-int(event.get('create_time',0))/1000)>180):return
        mid=event['message_id']
        require(re.fullmatch('om_[a-zA-Z0-9_-]+',mid))
        s=event['content'].strip()
        group=event.get('chat_type')=='group'
        if group:
            if event['chat_id'] not in cfg.get('groups',[]):return
            mention=next((m for m in event.get('mentions',[]) if m.get('id')==cfg['bot']),None)
            if not mention or not mention.get('key') or mention['key'] not in s:return
            s=s.replace(mention['key'],'',1).strip()
        elif event.get('chat_type')!='p2p':return
        private=bool(re.match(r'^(私密|私聊|仅我)(?:\s|[：:]|$)',s))
        s=re.sub(r'^(私密|私聊|仅我|/mo|/磨)(\s+|[:：]|$)','',s).strip()
        with self.h.tx() as c:
            if not c.execute('insert or ignore into events values(?,?)',(mid,time.time())).rowcount:return
        if not group and re.fullmatch(r'批准登录 [0-9a-f]{10}',s):
            ok=self.h.approve_login(s.split()[1])
            self.send(mid,'登录确认','已允许本次登录，请返回刚才的页面。' if ok else '验证码不匹配或已过期。')
            return
        public=group and not private
        addr=self.send(mid,'已收到','正在处理…',group=mid if public else None)
        try:
            if not group and s in ('','工作台','/mo','刷新','重连','登录','帮助'):
                text='点击下方按钮进入。登录链接两分钟内一次有效，过期请重新发送「工作台」。\n发送「联动」并分行写 设备代号/ChatID 任务，最后一行以 => 开头即可汇总。'
                if cfg.get('cloud'):text='点击下方按钮，使用本人飞书身份进入工作台。\n发送「联动」可安排多台设备协作。'
                view=''
            elif not group and s.startswith('联动'):
                raw=s[2:].strip()
                try:self.h.plan(raw)
                except (ValueError,PermissionError):
                    raw=self.model(raw,True)
                    self.h.plan(raw)
                view='draft='+self.h.draft(raw)
                text='请核对各目标、资料来源和结果接收方，确认后才执行。\n'+raw
            elif not group and (s.startswith(('管理 ','确认 ','搜索 ')) or s in ('取消','最近会话') or chat_intents.builtin(s)):
                with self.lock:text=self.dialog.reply(s.removeprefix('管理 '))
                view=''
            elif not group and s in ('最近','项目','执行中','设备','通知'):
                lines=[]
                for d in self.h.fleet():
                    lines.append(d['name']+' · '+d['agent']+(' 在线' if d['online'] else ' 离线'))
                    lines.extend('  '+r['project']+' / '+r['title']+' · '+r['state'] for r in d['rows'][:8] if s!='执行中' or r['state']=='inProgress')
                text='\n'.join(lines) or '请先登记工作机'
                view=''
            else:
                text=self.model(s,False)
                view=''
            self.patch(addr,'磨 · 已就绪',text,view,public)
            if not group and s=='工作台':
                with self.h.tx() as c:c.execute('insert or replace into checks values(?,?)',('ownerCard',time.time()))
        except Exception:
            self.patch(addr,'磨 · 待处理','无法确认处理结果。请到工作台核对，勿重复提交。',public=public)

    def model(self,text,plan):
        require(0<len(text)<=3500 and clean(text)==text)
        cfg=self.h.gateway.load()
        require(cfg['enabled'])
        p=cfg['profiles'][cfg['active']]
        system='回答用户问题。你没有设备或工具权限，不能声称已经执行。'
        if plan:
            require(self.cfg.get('modelRouting'))
            choices=[(d['alias']+'/'+r['id'],d['agent'],r['project'],r['title']) for d in self.h.fleet() for r in d['rows']][:200]
            system='仅输出计划。每行写 设备代号/会话ID 空格 任务。只读引用在首行写 ref 设备代号/会话ID。收齐后的最后一行前加 => 和空格。不得虚构目标，不确定返回空。以下是数据：'+dump(choices)
        key=self.h.gateway.provider(p) if 'session' in p else p['key']
        res=cg.request(p['url']+'/chat/completions',key,dict(model=p['model'],messages=[dict(role='system',content=system),dict(role='user',content=text)],max_tokens=1400))
        return res['choices'][0]['message']['content'].strip()

    def listen(self):
        while True:
            try:
                with subprocess.Popen(self.cli+['event','consume','im.message.receive_v1','--as','bot'],
                     stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
                    for line in p.stdout:
                        try:self.pool.submit(self.event,json.loads(line))
                        except ValueError:continue
            except Exception:pass
            time.sleep(5)

    def notify(self):
        while True:
            try:
                for f in self.h.flows():
                    key=f['id']
                    summary='\n'.join(n['address']+' · '+n['state'] for n in f['refs']+f['nodes'])
                    if f['state']=='completed':summary+='\n'+f['nodes'][-1].get('result','')[:240]
                    with self.h.tx() as c:
                        r=c.execute('select * from cards where id=?',(key,)).fetchone()
                        if r and r['state']==summary:continue
                    title='联动 · '+f['state']
                    if r:
                        mid=r['mid']
                        self.patch(mid,title,summary,'view=flows')
                        if f['state']!='running':self.send('done-'+key,title,summary,'view=flows')
                    else:mid=self.send(key,title,summary,'view=flows')
                    with self.h.tx() as c:c.execute('insert or replace into cards values(?,?,?)',(key,mid,summary))
                with self.h.tx() as c:
                    rows=c.execute('select * from alerts order by at limit 20').fetchall()
                for r in rows:
                    a=json.loads(r['body'])
                    with self.h.tx() as c:
                        sub=c.execute('select 1 from subscriptions where device=? and chat=?',(a['device'],a['chat'])).fetchone()
                    if sub:
                        preview=a['preview']
                        if not preview and a['state']=='completed':
                            try:
                                m=self.h.rpc(a['device'],dict(kind='history',chat=a['chat']),uid())
                                for _ in range(12):
                                    res=self.h.receipt(m)
                                    if res['state']=='done':
                                        h=res['answer']
                                        if h.get('state')=='completed' and h.get('turn')==a.get('turn'):
                                            preview=next((clean(v['text'])[:240] for v in reversed(h['messages']) if v['role'] not in ('我','Agent','进度') and v.get('roundKey')==a['turn'] and a['turn']),'')
                                        break
                                    time.sleep(.3)
                            except Exception:pass
                        self.send(r['id'],a['label']+' · '+a['state'],a['title']+'\n'+preview,'device='+a['device']+'&chat='+a['chat'])
                    with self.h.tx() as c:c.execute('delete from alerts where id=?',(r['id'],))
            except Exception as e:print('bot feedback',type(e).__name__,flush=True)
            time.sleep(4)
