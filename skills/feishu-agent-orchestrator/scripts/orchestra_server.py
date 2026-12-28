"""Authenticated, loopback-only web workbench. HTTPS lives at the owner's ingress."""
import json,re,threading,time,os,secrets
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from orchestra_store import Store,require,sha,dump,uid
from chat_gateway import Gateway

ROOT=Path(__file__).resolve().parents[1]/'web'
STATIC={'/':('index.html','text/html'),'/ui.css':('ui.css','text/css')}
for name,path in [('ui','ui.js'),('marked','node_modules/marked/lib/marked.umd.js'),('purify','node_modules/dompurify/dist/purify.min.js'),
                  ('graph','node_modules/mermaid/dist/mermaid.min.js'),('canvas','node_modules/html2canvas/dist/html2canvas.min.js')]:
    STATIC['/'+name+'.js']=(path,'text/javascript')

class Hub(Store):
    def __init__(self,folder,config):
        super().__init__(folder)
        self.config=config
        from gateway_device import credential
        self.gateway=Gateway(folder/'bot-gateway.json',provider=lambda p:credential(folder,p))
        with self.tx() as c:
            c.executescript("""create table if not exists checks(kind text primary key,at real);
                create table if not exists logins(handle text primary key, code text unique, expires real, approved integer);
                create table if not exists drafts(id text primary key, body text, expiry real);
                create table if not exists subscriptions(device text,chat text,primary key(device,chat));""")
    def login(self,token):
        self.auth(token,'login',True)
        if not self.config.get('owner'):return dict(session=self.ticket('session',8*3600))
        handle=secrets.token_urlsafe(32)
        code=secrets.token_hex(5)
        with self.tx() as c:
            c.execute('insert into logins values(?,?,?,0)',(sha(handle),code,time.time()+180))
        return dict(handle=handle,code=code)
    def approve_login(self,code):
        with self.tx() as c:
            return bool(c.execute('update logins set approved=1 where code=? and expires>? and approved=0',(code,time.time())).rowcount)
    def collect(self,handle):
        with self.tx() as c:
            row=c.execute('select approved from logins where handle=? and expires>?',(sha(handle),time.time())).fetchone()
            require(row)
            if not row[0]:return {}
            c.execute('delete from logins where handle=?',(sha(handle),))
        return dict(session=self.ticket('session',8*3600))
    def draft(self,text):
        key=uid()
        with self.tx() as c:
            c.execute('delete from drafts where expiry<?',(time.time(),))
            c.execute('insert into drafts values(?,?,?)',(key,text,time.time()+600))
        return key
    def api(self,a):
        op=a['op']
        if op=='home':
            with self.tx() as c:subs=[list(x) for x in c.execute('select device,chat from subscriptions')]
            return dict(fleet=self.fleet(),flows=self.flows(),gateway=self.gateway.public(),subs=subs)
        if op=='notify':
            with self.tx() as c:
                if a['on']:c.execute('insert or ignore into subscriptions values(?,?)',(a['device'],a['chat']))
                else:c.execute('delete from subscriptions where device=? and chat=?',(a['device'],a['chat']))
            return dict(ok=True)
        if op=='invite':return dict(code=self.ticket('join',600))
        if op in ('revoke','approve','rename'):return self.manage(a['device'],op,a.get('name'))
        if op=='plan':return self.plan(a['text'])
        if op=='launch':return dict(id=self.launch(a['id'],a['text'],a['revision'],a['seconds']))
        if op=='cancel':return self.cancel(a['id'])
        if op=='rpc':return dict(id=self.rpc(a['device'],a['job'],a['id']))
        if op=='receipt':return self.receipt(a['id'])
        if op=='gateway':return self.gateway.change(a['name'],a['model'],a['enabled'],a['revision'])
        if op=='draft':
            with self.tx() as c:
                row=c.execute('select body from drafts where id=? and expiry>?',(a['id'],time.time())).fetchone()
                require(row)
                return dict(text=row[0])
        raise ValueError()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,value,status=200,content='application/json'):
        data=value if isinstance(value,bytes) else dump(value).encode()
        self.send_response(status)
        self.send_header('Content-Type',content+'; charset=utf-8')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cache-Control','private, no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self' blob:; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src blob:; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path=='/health':return self.reply({'ok':True})
        if self.path not in STATIC:return self.reply({},404)
        path,mime=STATIC[self.path]
        try:data=(ROOT/path).read_bytes()
        except OSError:return self.reply({},503)
        self.reply(data,content=mime)
    def do_POST(self):
        hub=self.server.hub
        try:
            self.connection.settimeout(15)
            require(self.headers.get_content_type()=='application/json')
            n=int(self.headers.get('Content-Length',0))
            require(0<n<=5000000 and not self.headers.get('Transfer-Encoding'))
            a=json.loads(self.rfile.read(n))
            if self.path=='/worker':
                result=hub.poll(a.pop('secret'),a)
            elif self.path=='/join':
                require(re.fullmatch('[0-9a-f]{64}',a['secret']))
                require(isinstance(a.get('code'),str) and len(a['code'])>=32)
                result=dict(status=hub.enroll(sha(a['secret']),a['alias'],a['agent'],a['caps'],a['code']))
            else:
                require(self.headers.get('Origin')==hub.config['origin'])
                if self.path=='/login':
                    result=hub.login(a['ticket']) if 'ticket' in a else hub.collect(a['handle'])
                else:
                    require(self.path=='/api')
                    hub.auth(self.headers.get('Authorization','').removeprefix('Bearer '))
                    result=hub.api(a)
        except PermissionError:return self.reply({'error':'denied'},403)
        except Exception:return self.reply({'error':'invalid'},400)
        self.reply(result)

def serve(hub,port):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.hub=hub
    def maintain():
        while True:
            try:
                hub.tick()
                with hub.tx() as c:
                    c.execute('delete from drafts where expiry<?',(time.time(),))
                    c.execute('delete from logins where expires<?',(time.time(),))
                    c.execute('delete from tickets where expires<?',(time.time(),))
                    c.execute("delete from cards where id not in (select id from flows)")
            except Exception as e:print('scheduler',type(e).__name__,flush=True)
            time.sleep(.6)
    threading.Thread(target=maintain,daemon=True).start()
    import cloud_link
    cloud_link.start(hub)
    if hub.config.get('owner'):
        from orchestra_bot import Bot
        bot=Bot(hub)
        for fn in (bot.listen,bot.notify):
            threading.Thread(target=fn,daemon=True).start()
    return server
