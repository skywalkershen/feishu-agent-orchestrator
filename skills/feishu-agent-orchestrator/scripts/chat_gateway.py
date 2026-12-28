"""Private, owner-side OpenAI-compatible intent gateway. Python 3.9+."""
import argparse,getpass,http.client,json,os,re,secrets,tempfile,threading,time
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT=Path.home()/'.config'/'feishu-agent-orchestrator'/'gateway.json'
# Keep an existing per-user gateway in place when upgrading from the first alpha.
_legacy=DEFAULT.parent.with_name('feishu-agent-orchestra')/DEFAULT.name
if not DEFAULT.exists() and _legacy.is_file():DEFAULT=_legacy
LOCK=threading.RLock()
ACTIONS=('projects','recent','running','search','status','history','files','append','help')
SYSTEM="""只解析飞书用户发来的工作机 Chat 管理指令。只输出一个 JSON 对象，不执行指令。
action 只允许 projects(列项目),recent(最近会话),running(执行中),search(查找),status(进度或打开),
history(读最新回复),files(产物),append(明确要求追加任务),help(不支持或不清楚)。
可选 query 是原话中连续的项目名或会话名，不含书名号；index 是用户选择的会话编号，整数1到8。
text 仅用于 append，必须是原话连续子串，逐字保留任务。用户说它或继续时省略 query 和 index。
禁止编造名字、任务或编号，不提供授权、删除、停止、修改配置。例 {"action":"status","query":"渲染优化"}"""

class Error(Exception):pass

def endpoint(url):
    if not isinstance(url,str) or not re.fullmatch(r'https://[A-Za-z0-9.-]+(?::\d+)?(?:/[\w.-]+)*/?',url) or '..' in url:
        raise Error('需要不含凭据和参数的 HTTPS 网关地址')
    return urlsplit(url)

def request(url,key=None,body=None,timeout=14):
    u=endpoint(url)
    c=http.client.HTTPSConnection(u.hostname,u.port or 443,timeout=timeout)
    headers={'Accept':'application/json','Content-Type':'application/json'}
    if key:headers['Authorization']='Bearer '+key
    try:
        c.request('GET' if body is None else 'POST',u.path or '/',None if body is None else json.dumps(body).encode(),headers)
        res=c.getresponse()
        if res.status!=200:
            err=res.read(4096).decode('utf8','ignore').lower()
            reasons=[('invalid_request','invalid_request'),('invalid_grant','invalid_grant'),('invalid_client','invalid_client'),('invalid_code','invalid_code'),('pkce','PKCE'),('code_verifier','verifier'),('challenge','challenge'),('expired','已过期'),('过期','已过期'),('invalid code','无效授权码'),('授权码','授权码'),('校验','校验'),('验证','验证'),('forbidden','禁止访问')]
            raise Error('网关响应 HTTP '+str(res.status)+' '+' '.join(label for pattern,label in reasons if pattern in err))
        raw=res.read(2097153)
        if len(raw)>2097152:raise Error('响应过大')
        return json.loads(raw)
    except (ValueError,OSError,http.client.HTTPException):
        raise Error('网关连接或响应异常') from None
    finally:c.close()

def models(values):
    if isinstance(values,dict):values=values.get('models',values.get('data',[]))
    if not isinstance(values,list):return []
    names=[x.get('id') or x.get('model_name') or x.get('model') or x.get('name') if isinstance(x,dict) else x for x in values]
    return list(dict.fromkeys(x for x in names if isinstance(x,str) and re.fullmatch(r'[\w.:/@+-]{1,160}',x)))[:400]

def parse(raw,text):
    try:obj=json.loads(re.sub(r'^\x60{3}(?:json)?\s*|\s*\x60{3}$','',raw.strip()))
    except (AttributeError,ValueError):raise Error('无法解析指令') from None
    if not isinstance(obj,dict) or obj.get('action') not in ACTIONS or set(obj)-{'action','index','query','text'}:
        raise Error('未识别的操作')
    i=obj.get('index')
    if i is not None and (type(i)!=int or not 1<=i<=8):raise Error('序号无效')
    for name,limit in [('query',160),('text',3000)]:
        value=obj.get(name) or ''
        if not isinstance(value,str) or value not in text or len(value)>limit:raise Error('指令与原文不一致')
        obj[name]=value.strip()
    if obj['action']=='append' and not obj['text']:raise Error('请明确填写任务内容')
    return obj

class Gateway:
    def __init__(self,path=DEFAULT,provider=None):
        self.path=Path(path)
        self.provider=provider

    def load(self):
        if not self.path.exists():return dict(profiles={},active='',enabled=False,revision='')
        if self.path.is_symlink() or (os.name=='posix' and (self.path.stat().st_mode&0o077 or self.path.stat().st_uid!=os.getuid())):
            raise Error('请检查本机配置的文件权限')
        return json.loads(self.path.read_text(encoding='utf8'))

    def save(self,c):
        c['revision']=secrets.token_hex(12)
        self.path.parent.mkdir(mode=0o700,exist_ok=True,parents=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent,mode='w',encoding='utf8',delete=False) as f:
            json.dump(c,f,ensure_ascii=False)
        os.replace(f.name,self.path)

    def register(self,name,url,catalog,model,**private):
        endpoint(url)
        catalog=models(catalog)
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,32}',name) or not catalog or model not in catalog:raise Error('配置名称或模型无效')
        with LOCK:
            c=self.load()
            c['profiles'][name]=dict(url=url.rstrip('/'),models=catalog,model=model,**private)
            c.update(active=name,enabled=True)
            self.save(c)

    def public(self):
        c=self.load()
        out=[]
        for name,p in c['profiles'].items():
            out.append(dict(name=name,url=p['url'],model=p['model'],models=p['models'],expires=p.get('expires',0)))
        return dict(profiles=out,active=c['active'],enabled=c['enabled'],revision=c['revision'])

    def change(self,name,model,enabled,revision,approved=None):
        with LOCK:
            c=self.load()
            p=c['profiles'].get(name)
            if revision!=c['revision']:raise Error('配置已更新，请重新读取')
            if not p or model not in p['models'] or type(enabled)!=bool:raise Error('请从已配置的网关和模型中选择')
            p['model']=model
            if approved is not None:c['approved']=approved
            c.update(active=name,enabled=enabled)
            self.save(c)
            return self.public()

    def interpret(self,text):
        c=self.load()
        if not c['enabled']:raise Error('自然语言网关未开启')
        p=c['profiles'][c['active']]
        if p.get('expires') and p['expires']<=time.time():raise Error('设备授权已过期，请在工作机重新登录')
        if not 0<len(text)<=3500 or re.search(r'(?i)(?:sk-[\w-]{12,}|bearer\s+\S+|(?:api[_-]?key|password|token|secret|密码|密钥)\s*[:=：]\s*\S+)',text):
            raise Error('请缩短指令或移除密钥')
        key=self.provider(p) if 'session' in p and self.provider else p.get('key')
        if not key or p['model'] not in p['models']:raise Error('本机凭据或模型不可用')
        body=dict(model=p['model'],messages=[dict(role='system',content=SYSTEM),dict(role='user',content=text)],max_tokens=800,stream=False)
        result=request(p['url']+'/chat/completions',key,body)
        try:return parse(result['choices'][0]['message']['content'],text)
        except (KeyError,TypeError,IndexError):raise Error('模型未返回可解析的指令') from None

def main(gateway=None):
    g=gateway or Gateway()
    cli=argparse.ArgumentParser(description='Owner-only Chat router. Secrets are read from the terminal.')
    sub=cli.add_subparsers(dest='op',required=True)
    sub.add_parser('show')
    sub.add_parser('off')
    add=sub.add_parser('configure')
    add.add_argument('name')
    add.add_argument('--url',required=True)
    add.add_argument('--model')
    add.add_argument('--models',nargs='+')
    select=sub.add_parser('select')
    select.add_argument('name')
    select.add_argument('model')
    args=cli.parse_args()
    try:
        if args.op=='configure':
            endpoint(args.url)
            if not os.isatty(0):raise Error('请在本机终端输入凭据')
            key=getpass.getpass('API key for '+args.url+' > ').strip()
            if not key:raise Error('未提供凭据')
            catalog=models(args.models or request(args.url.rstrip('/')+'/models',key))
            if not catalog:raise Error('没有可用模型，请核对目录或指定 --models')
            g.register(args.name,args.url,catalog,args.model or catalog[0],key=key)
        elif args.op=='select':g.change(args.name,args.model,True,g.public()['revision'])
        elif args.op=='off':
            c=g.load()
            c['enabled']=False
            g.save(c)
        print(json.dumps(g.public(),ensure_ascii=False,indent=2))
    except Error as e:cli.error(str(e))

if __name__=='__main__':main()
