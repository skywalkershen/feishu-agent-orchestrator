"""Materialize only public sources into an isolated, new full-stack scaffold."""
import json,re
from pathlib import Path
from orchestra_store import require
ROOT=Path(__file__).resolve().parents[1]
C=ROOT/'cloud'
WEB=ROOT/'web'
def module_js():
    s=(WEB/'ui.js').read_text()
    s=s.replace('location.hash.slice(1)','location.search.slice(1)').replace("history.replaceState(null,'',location.pathname)","")
    s=s.replace("session=sessionStorage.getItem('session'),","")
    start=s.index('  const resp=await fetch(')
    end=s.index(' }finally{clearTimeout(timer)}',start)
    s=s[:start]+'  return await cloudCall(a,path,ac.signal)\n'+s[end:]
    start=s.index(' if(session){')
    s=s[:start]+s[s.index(' await update()\n if(!home)return',start):]
    s=s.replace("if(!home)return\n show(","if(!home){setTimeout(init,6000);return}\n show(")
    i=s.index(' if(!graphReady)')
    j=s.index('\n try{',i)
    s=s[:i]+""" if(!graphReady)graphReady=import('mermaid').then(x=>{
   mermaid=x.default;mermaid.initialize({startOnLoad:false,securityLevel:'strict',maxTextSize:16000})
 })"""+s[j:]
    require(not any(x in s for x in ('ticket=',"'/login'",'sessionStorage','fetch(path','/graph.js')))
    return (C/'mobile.js').read_text()+'\n'+s
def schema(uid):
    require(re.fullmatch('[0-9]{6,25}',uid))
    return (C/'schema.sql').read_text().replace('__UID__',uid)
def materialize(dest,uid,pin,locked=False):
    require(dest.is_dir() and dest.resolve()==dest)
    module=dest/'server/app.module.ts'
    main=dest/'server/main.ts'
    app=dest/'client/src/app.tsx'
    manifest=dest/'package.json'
    for p in (module,main,app,manifest):require(p.is_file() and p.resolve()==p)
    s=module.read_text()
    require('ViewModule,' in s and 'PlatformModule.forRoot(' in s)
    begin='// ====== @route-section: business-modules START ======'
    end='// ====== @route-section: business-modules END ======'
    require(s.count(begin)==s.count(end)==1 and s.index(end)<s.rindex('ViewModule,'))
    # A new scaffold only. Do not replace other applications or business modules.
    region=s.split(begin,1)[1].split(end,1)[0]
    for line in region.splitlines():
        v=line.split('//')[0].strip()
        require(not v or v in ('HelloModule,','ProbeModule,','OrchestraModule,'))
    s=s.split(begin,1)[0]+begin+'\n    '+('' if locked else 'OrchestraModule,\n    ')+end+s.split(end,1)[1]
    s=re.sub(r'^import \{ (?:Hello|Probe|Orchestra)Module \} from [^\n]+\n','',s,flags=re.M)
    if not locked:s="import { OrchestraModule } from './modules/orchestra.module';\n"+s
    files={'server/app.module.ts':s,'client/src/app.tsx':'export default function Locked(){return <main>尚未开放</main>}\n',
        'docs/openapi.json':'{"paths":{}}\n'}
    if not locked:
        schema(uid)
        require(re.fullmatch('[0-9a-f]{64}',pin))
        shell=(WEB/'index.html').read_text().split('<body>',1)[1].split('</body>')[0]
        files.update({
           'client/src/app.tsx':(C/'app.tsx').read_text().replace('__SHELL__',json.dumps(shell,ensure_ascii=False)),
           'client/src/orchestra.js':module_js(),
           'client/src/orchestra.d.ts':'export {}\n',
           'client/src/orchestra.css':(WEB/'ui.css').read_text(),
           'server/modules/orchestra.module.ts':(C/'orchestra.module.ts').read_text().replace('__UID__',uid).replace('__PIN__',pin),
           'server/modules/relay.ts':(C/'relay.ts').read_text()})
        body=main.read_text()
        if 'useBodyParser(' not in body:
            require(body.count('await configureApp(app,')==1)
            body=body.replace('await configureApp(app,',"app.useBodyParser('json', { limit: '2mb' });\n  await configureApp(app,")
        require(re.search(r"useBodyParser\(['\"]json['\"].*['\"]2mb",body))
        files['server/main.ts']=body
        pkg=json.loads(manifest.read_text())
        pkg['dependencies'].update(json.loads((WEB/'package.json').read_text())['dependencies'])
        files['package.json']=json.dumps(pkg,ensure_ascii=False,indent=2)+'\n'
        paths={}
        for lane,params in [('host',['proof','id','answer','ping']),('node',['action','secret','packed'])]:
            obj={'type':'object','properties':{k:{'type':'boolean' if k=='ping' else 'string'} for k in params}}
            paths['/openapi/orchestra-'+lane]={'post':{'operationId':'sync'+lane.capitalize(),'summary':'Private '+lane+' transport',
                'requestBody':{'required':True,'content':{'application/json':{'schema':obj}}},
                'responses':{'200':{'description':'Relay response','content':{'application/json':{'schema':{'type':'object'}}}}}}}
        files['docs/openapi.json']=json.dumps({'paths':paths},indent=2)+'\n'
    for key,text in files.items():
        p=dest/key
        require(p.resolve()==p)
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text)
    return sorted(files)

