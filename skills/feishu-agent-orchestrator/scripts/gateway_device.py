"""Optional loopback PKCE gateway. All endpoints are selected in a private terminal."""
import argparse,base64,datetime,getpass,hashlib,hmac,json,math,os,re,secrets,subprocess,sys,time,webbrowser
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlencode,urlsplit
import chat_gateway as cg

def check(value):
    if not value:raise cg.Error('设备授权、模型或身份不匹配，请在本机核对')

def unwrap(value):
    check(isinstance(value,dict))
    return value['data'] if isinstance(value.get('data'),dict) else value

def route(spec,field):
    portal=spec['portal']
    check(not cg.endpoint(portal).path)
    path=spec[field]
    check(re.fullmatch(r'/[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*',path) and '..' not in path)
    return portal+path

def login(spec,open_page=webbrowser.open,seconds=600):
    verifier=secrets.token_urlsafe(32)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    nonce=secrets.token_urlsafe(32)
    codes=[]
    class Callback(BaseHTTPRequestHandler):
        timeout=3
        def log_message(self,*args):pass
        def do_GET(self):
            args=parse_qs(urlsplit(self.path).query)
            state=args.get('state',[])
            code=args.get('code',[])
            ok=(self.headers.get('Host') in ('127.0.0.1:'+str(port),'localhost:'+str(port))
                and len(state)==len(code)==1 and hmac.compare_digest(state[0].encode(),nonce.encode())
                and 0<len(code[0])<=4096 and not codes)
            if ok:codes.append(code[0])
            self.send_response(200 if ok else 400)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            self.wfile.write(("<script>history.replaceState(null,'','/')</script>已收到回调，请返回终端核对结果。" if ok else '请求无效').encode())
    with HTTPServer(('127.0.0.1',0),Callback) as server:
        port=server.server_port
        server.timeout=.5
        check(open_page(route(spec,'login_path')+'?'+urlencode(dict(port=port,state=nonce,code_challenge=challenge))))
        until=time.monotonic()+seconds
        while not codes and time.monotonic()<until:server.handle_request()
    check(codes)
    return unwrap(cg.request(route(spec,'token_path'),body=dict(code=codes[0],code_verifier=verifier)))

def read_private(path):
    check(path.resolve()==path and path.is_file() and path.stat().st_uid==os.getuid() and not path.stat().st_mode&0o077)
    return json.loads(path.read_text())

def local_owner(folder):
    cfg=read_private(folder/'host.json')
    check(cfg.get('owner') and cfg.get('profile') and cfg.get('cli'))
    return cfg

def owner_identity(cfg):
    args=[cfg['cli'],'--profile',cfg['profile'],'api','GET','/open-apis/authen/v1/user_info','--as','user']
    data=unwrap(json.loads(subprocess.check_output(args,timeout=20,stderr=subprocess.DEVNULL)))
    check(data.get('open_id')==cfg['owner'])
    return data

def subject(user):
    for field in ('union_id','feishu_union_id','user_id','id','email','open_id','sub','username'):
        if user.get(field):return hashlib.sha256((field+'='+str(user[field])).encode()).hexdigest()
    raise cg.Error('网关未返回可核对的用户标识')

def identity(spec,token):
    data=unwrap(cg.request(route(spec,'identity_path'),token))
    return data.get('user') or data

def catalog(spec,token):
    data=unwrap(cg.request(route(spec,'directory_path'),token))
    key=data.get('api_key') or data.get('key') or data.get('token')
    check(isinstance(key,str) and key and '*' not in key and not re.search(r'\s|\x00',key))
    names=[m for m in cg.models(data) if not re.search(r'image|embed|audio|speech|tts|realtime|video|rerank|whisper|music|ocr|dall-e|veo-|sora-',m,re.I)]
    check(names)
    return names,key

def expiry(data,user):
    now=time.time()
    raw=data.get('expires_at') or user.get('expires_at')
    limits=[now+30*86400]
    if raw is not None:
        if isinstance(raw,str) and not raw.isdigit():raw=datetime.datetime.fromisoformat(raw.replace('Z','+00:00')).timestamp()
        value=float(raw)
        check(math.isfinite(value))
        limits.append(value/1000 if value>1e12 else value)
    if 'expires_in' in data:
        ttl=float(data['expires_in'])
        check(math.isfinite(ttl))
        limits.append(now+ttl)
    check(min(limits)>now)
    return int(min(limits))

def credential(folder,p):
    spec=p['device']
    check(local_owner(folder)['owner']==p['owner'] and p['url']==spec['url'] and p['expires']>time.time())
    check(subject(identity(spec,p['session']))==p['subject'])
    names,key=catalog(spec,p['session'])
    check(p['model'] in p['models'] and p['model'] in names)
    return key

def bind(folder,name,spec,prefer):
    cfg=local_owner(folder)
    person=owner_identity(cfg)
    for field in ('login_path','token_path','identity_path','directory_path'):route(spec,field)
    cg.endpoint(spec['url'])
    g=cg.Gateway(folder/'bot-gateway.json')
    before=g.load()
    old=before['profiles'].get(name)
    if old:check(old.get('device')==spec and old.get('owner')==cfg['owner'])
    data=login(spec)
    token=data.get('access_token') or data.get('session_token') or data.get('token')
    check(isinstance(token,str) and token)
    user=identity(spec,token)
    who=subject(user)
    if old:check(old['subject']==who)
    else:
        email=person.get('enterprise_email') or person.get('email')
        if not email:email=getpass.getpass('飞书未返回邮箱，请在本机核对并输入本人企业邮箱：')
        check('@' in email and '*' not in email and email.strip().casefold()==str(user.get('email') or '').strip().casefold())
    names,_=catalog(spec,token)
    model=next((m for m in [(old or {}).get('model'),*prefer] if m in names),names[0])
    check(before['revision']==g.load()['revision'])
    g.register(name,spec['url'],names,model,owner=cfg['owner'],device=spec,subject=who,session=token,
               expires=expiry(data,user),grant=secrets.token_hex(16))
    return model

def share(folder,name,alias,models,effort):
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,48}',alias) and alias!='host')
    node=folder.parent/alias
    check('runner' in read_private(node/'node.json')['capabilities'] and read_private(node/'runner.json')['enabled'])
    p=cg.Gateway(folder/'bot-gateway.json').load()['profiles'][name]
    check(models and set(models)<=set(p['models']))
    credential(folder,dict(p,model=models[0]))
    target=cg.Gateway(node/'runner-gateways.json')
    old=target.load()['profiles'].get(name)
    check(not old or old.get('linked')==name)
    target.register(name,p['url'],models,models[0],linked=name,grant=p['grant'],expires=p['expires'],effort=effort)

def runner_key(folder,p,model):
    host=folder.parent/'host'
    src=cg.Gateway(host/'bot-gateway.json').load()['profiles'][p['linked']]
    check(src['grant']==p['grant'] and src['url']==p['url'] and model in p['models'])
    return credential(host,dict(src,model=model))

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='command',required=True)
    device=sub.add_parser('login')
    for field in ('portal','login-path','token-path','identity-path','directory-path','url'):
        device.add_argument('--'+field,required=True)
    device.add_argument('--prefer',action='append',default=[])
    node=sub.add_parser('link-runner')
    node.add_argument('--alias',required=True)
    node.add_argument('--model',action='append',required=True)
    node.add_argument('--effort',default='low',choices=['default','low','medium','high','xhigh'])
    for op in (device,node,sub.add_parser('forget')):op.add_argument('name')
    a=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch('[a-zA-Z0-9_-]{1,32}',a.name))
    folder=Path.home()/'.orchestra/host'
    if a.command=='login':
        spec={k:v.rstrip('/') for k,v in vars(a).items() if k not in ('name','command','prefer')}
        print('授权完成，Bot 模型',bind(folder,a.name,spec,a.prefer))
    elif a.command=='link-runner':
        share(folder,a.name,a.alias,a.model,a.effort)
        print('已登记同机 Runner 模型，请核对工作台设置')
    else:
        g=cg.Gateway(folder/'bot-gateway.json')
        c=g.load()
        check(c['profiles'][a.name].get('device'))
        del c['profiles'][a.name]
        if c['active']==a.name:c.update(enabled=False,active='')
        g.save(c)
        print('本机已解除绑定。请在网关撤销设备会话。')
if __name__=='__main__':
    try:main()
    except (Exception,KeyboardInterrupt) as e:
        raise SystemExit('未完成。请在本机核对飞书身份、邮箱、授权有效期和接口。错误类型 '+type(e).__name__) from None
