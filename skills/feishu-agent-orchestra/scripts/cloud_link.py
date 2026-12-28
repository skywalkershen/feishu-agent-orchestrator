"""Outbound-only Feishu-hosted transport. Never follow redirects with a key."""
import base64,gzip,http.client,io,json,re,time,threading
from urllib.parse import quote,urlsplit
from orchestra_store import dump,require

def address(url):
    u=urlsplit(url)
    require(u.scheme=='https' and not u.username and not u.password and not u.port and not u.query and not u.fragment)
    require(re.fullmatch(r'[a-z0-9.-]+\.(?:feishuapp\.com|aiforce\.cloud)',u.hostname or ''))
    require(re.fullmatch(r'/app/app_[a-zA-Z0-9_-]+',u.path))
    return u

def link(cfg,view=''):
    url=cfg['cloud']['url']+('?' + view if view else '')
    return 'https://applink.feishu.cn/client/web_url/open?mode=window&url='+quote(url,safe='')

def pack(value):
    raw=dump(value).encode()
    require(len(raw)<=10000000)
    enc=base64.b64encode(gzip.compress(raw,compresslevel=3)).decode()
    require(len(enc)<=1650000)
    return enc

def unpack(value):
    require(isinstance(value,str) and len(value)<=1650000)
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(value,validate=True))) as z:
        raw=z.read(5000001)
    require(len(raw)<=5000000)
    return json.loads(raw)

def send(cfg,lane,body):
    u=address(cfg['url'])
    require(lane in ('host','node'))
    conn=http.client.HTTPSConnection(u.hostname,timeout=14)
    try:
        conn.request('POST',u.path+'/openapi/orchestra-'+lane,dump(body).encode(),
                     {'Content-Type':'application/json','Authorization':'Bearer '+cfg['key']})
        r=conn.getresponse()
        if r.status!=200:raise ConnectionError('Cloud HTTP '+str(r.status))
        data=json.loads(r.read(8000000))
        require(isinstance(data,dict) and data.get('ok',True) is not False)
        return data.get('data',data)
    finally:conn.close()

def node(cfg,path,body):
    if not cfg.get('cloud'):
        from orchestra_node import post
        return post(cfg['origin'],path,body)
    require(path in ('/worker','/join'))
    args=dict(body)
    secret=args.pop('secret')
    reply=send(cfg['cloud'],'node',dict(action=path[1:],secret=secret,packed=pack(args)))
    if not reply.get('ready'):raise ConnectionError('Coordinator offline or busy')
    val=reply['value']
    if val.get('error')=='denied':raise PermissionError()
    if 'data' not in val:raise ConnectionError('Unconfirmed delivery')
    return val['data']

class Bridge:
    def __init__(self,hub):
        self.h=hub
        self.cfg=hub.config['cloud']
        self.pending=None

    def handle(self,job):
        require(job['deadline']>time.time())
        a=json.loads(job['payload'])
        if job['channel']=='mobile':
            value=self.h.api(a)
            if a['op']=='home':
                with self.h.tx() as c:c.execute("insert or replace into checks values('cloudHome',?)",(time.time(),))
            return value
        require(job['channel']=='node' and re.fullmatch('[0-9a-f]{64}',a['device']))
        body=unpack(a['packed'])
        if a['action']=='join':
            require(isinstance(body['code'],str) and len(body['code'])>=32)
            return dict(status=self.h.enroll(a['device'],body['alias'],body['agent'],body['caps'],body['code']))
        require(a['action']=='worker')
        return self.h.poll_device(a['device'],body)

    def step(self):
        r=send(self.cfg,'host',dict(proof=self.cfg['proof'],**(self.pending or {})))
        self.pending=None
        if r.get('job'):
            j=r['job']
            try:
                value=self.handle(j)
                try:answer=pack(dict(data=value))
                except PermissionError:answer=pack(dict(error='tooLarge'))
            except PermissionError:answer=pack(dict(error='denied'))
            except Exception:answer=pack(dict(error='unconfirmed'))
            self.pending=dict(id=j['id'],answer=answer)
        with self.h.tx() as c:c.execute("insert or replace into checks values('cloudPoll',?)",(time.time(),))

    def run(self):
        delay=1
        while True:
            try:
                self.step()
                delay=1
            except Exception as e:
                print('Cloud waiting',type(e).__name__,flush=True)
                time.sleep(delay)
                delay=min(24,delay*2)

def start(hub):
    if 'cloud' in hub.config:
        threading.Thread(target=Bridge(hub).run,daemon=True).start()

