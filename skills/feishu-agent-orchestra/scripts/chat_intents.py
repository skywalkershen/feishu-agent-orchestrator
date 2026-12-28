"""Owner-scoped, short-lived Chat selector. The host authenticates and deduplicates first."""
import re,secrets,time,uuid
from chat_gateway import Error

HELP="""可试试
• 哪些会话还在执行？
• 找一下「渲染优化」的 Chat
• 看第 1 个的进度、最近回复或产物
• 给「会话名」追加：请再检查一次
• 网关设置 / 模型列表 / 切换模型 模型名
写入需要核对目标，再回复一次性确认码。"""
def compact(value):
    return re.sub(r'[\s·/_.-]+','',value.casefold())

def builtin(s):
    if s in ('帮助','操作帮助','怎么用','help'):return {'action':'help'}
    if re.fullmatch(r'(?:查看|列出|有哪些|看看)?(?:全部|所有|我的)?项目(?:列表|有哪些)?[？?]?',s):return {'action':'projects'}
    if re.fullmatch(r'(?:看看|查看|列出|打开)?最近(?:的)?(?:会话|对话|任务|chat)?[？?]?',s,re.I):return {'action':'recent'}
    if re.fullmatch(r'(?:查看|看看|列出|现在|当前)?(?:哪些)?(?:会话|任务|chat)?(?:还在|正在)?(?:执行|运行|进行)中?(?:的)?(?:任务|会话|chat)?[？?]?',s,re.I):return {'action':'running'}
    match=re.fullmatch(r'(?:搜索|查找|找一下|找找|找)\s*[「“]?(.+?)[」”]?(?:的\s*(?:会话|chat))?[？?]?',s,re.I)
    if match:return dict(action='search',query=match[1])
    match=re.fullmatch(r'(?:给|向)?[「“]?([^：:\n]*?)[」”]?\s*(?:追加(?:任务)?|发送任务)\s*[：:]\s*(.+)',s,re.S)
    if match:return dict(action='append',query=match[1].strip(),text=match[2].strip())
    match=re.fullmatch(r'(?:查看|看看|看|打开)?(?:第?\s*([1-8一二三四五六七八])\s*个?)?(?:会话|对话|它)?的?(进度|状态|最近回复|最新回复|历史|产物|文件)?[？?]?',s)
    if match and (match[1] or match[2]):
        digit=match[1]
        return dict(action={'产物':'files','文件':'files','历史':'history','最近回复':'history','最新回复':'history'}.get(match[2],'status'),
                    index=(int(digit) if digit.isdigit() else ' 一二三四五六七八'.index(digit)) if digit else None)
    return None

class Dialog:
    def __init__(self,gateway,adapter):
        self.gateway=gateway
        self.adapter=adapter
        self.last=0
        self.ids=[]
        self.selected=None
        self.draft=None

    def reply(self,text):
        s=text.strip()
        now=time.monotonic()
        if now-self.last>900:self.ids=[];self.selected=None
        self.last=now
        draft,self.draft=self.draft,None
        if s in ('取消','取消发送'):return '已取消，未发送任务。'
        if s.startswith('确认'):
            if not draft or now>=draft[0] or s!='确认 '+draft[1]:return '没有匹配的待确认任务，未发送。请重新指定会话和任务。'
            _,_,row,prompt,uid=draft
            current=next((r for r in self.adapter.list() if r['id']==row['id']),None)
            if not current or not current.get('writable') or any(current[k]!=row[k] for k in ('title','project','device','agent')):
                return '目标已变化或只读，未发送。请重新选择。'
            return self.adapter.submit(current,prompt,uid)
        intent=builtin(s)
        if intent is None:
            try:intent=self.gateway.interpret(s)
            except Error as e:return str(e)+'。\n'+HELP
        kind=intent['action']
        if kind=='help':return HELP
        rows=self.adapter.list()
        query=compact(intent.get('query',''))
        if kind=='projects':
            self.ids=[];self.selected=None
            labels=list(dict.fromkeys(r['project'] for r in rows))
            return '项目 · '+str(len(labels))+'\n'+'\n'.join(labels[:25])
        if kind=='running':rows=[r for r in rows if r['state'] in ('inProgress','needsInput')]
        if query:
            exact=[r for r in rows if compact(r['title'])==query]
            rows=exact or [r for r in rows if query in compact(r['title']) or query in compact(r['project'])]
        if intent.get('index'):
            n=intent['index']-1
            if n>=len(self.ids):return '请先查询会话，再选择列表中的编号。'
            rows=[r for r in rows if r['id']==self.ids[n]]
        elif kind in ('history','files','status','append') and not query:
            rows=[r for r in rows if r['id']==self.selected]
        if not rows:return '没有匹配的会话。请先发送「最近会话」或「搜索 会话名」。'
        if kind in ('recent','running','search') or len(rows)>1:
            self.ids=[r['id'] for r in rows[:8]]
            self.selected=self.ids[0] if len(self.ids)==1 else None
            title='匹配到多个目标，尚未发送。' if kind=='append' else '会话 · '+str(len(rows))
            return title+'\n'+'\n'.join(str(i+1)+'. '+r['title'][:52]+' · '+r['project']+' · '+r['status'] for i,r in enumerate(rows[:8]))+'\n可回复「看第 1 个的进度」。'
        row=rows[0]
        self.selected=row['id']
        head=' · '.join(row[k] for k in ('device','agent','project','title','status'))
        if kind=='append':
            if not row.get('writable'):return head+'\n只读，未发送。'
            prompt=intent['text']
            if not 0<len(prompt)<=3000 or prompt not in s:return '请直接提供 1 到 3000 字的任务原文。'
            code=str(secrets.randbelow(900000)+100000)
            self.draft=(now+180,code,row,prompt,str(uuid.uuid4()))
            return head+' · '+row['id'][-8:]+'\n待追加，尚未发送\n'+prompt+'\n\n3 分钟内回复「确认 '+code+'」加入队列，或回复「取消」。'
        return head+'\n'+self.adapter.read(row,kind)
