"""Build a clean, deterministic source release from this repository or its own ZIP."""
from pathlib import Path
import hashlib, json, os, re, tempfile, zipfile
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1]
NAME='feishu-agent-orchestrator'
SK='skills/'+NAME+'/'
FILES=['LICENSE','README.md','.gitignore','docs/parity.md']+['tools/'+n for n in
    'accept.py device_callback.py browser.cjs fixture_agent.py fixture_cli.py mixed.py tenant.py release.py'.split()]
FILES.extend('tools/relay-test/'+n for n in 'accept.py mail.mjs package.json package-lock.json'.split())
FILES.extend(SK+'cloud/'+n for n in 'app.tsx mobile.js orchestra.module.ts relay.ts schema.sql'.split())
FILES.extend(SK+n for n in ['SKILL.md','agents/openai.yaml'])
FILES.extend(SK+'references/'+n+'.md' for n in 'acceptance install cloud chat-gateway contract runner lite'.split())
FILES.extend(SK+'web/'+n for n in 'index.html ui.css ui.js package.json package-lock.json'.split())
FILES.extend(SK+'scripts/'+n for n in """agent_question.py board.html bot_gateway.py chat_gateway.py chat_intents.py
gateway_device.py test_gateway_device.py cloud_build.py cloud_link.py cloud_setup.py test_cloud.py cursor_reader.py cursor_service.py desktop_control.py desktop_create.py desktop_files.py desktop_queue.py
linux_worker.py live_reply.py local_runner.py mill.py orchestra.py orchestra_bot.py orchestra_hook.py orchestra_node.py
orchestra_server.py orchestra_store.py runner_profiles.py setup_feishu.py setup_worker.py test_desktop_create.py
test_gateway.py test_linux_worker.py test_local_runner.py test_mill.py test_orchestra.py test_providers.py
test_setup_feishu.py test_worker.py worker.py""".split())
BAD=re.compile(r'/(?:(?:Use[r]s|ho[m]e)/[^/\s]+/|private/var/folders/)|\b(?:ou_|oc_|om_|cli_|app_)[A-Za-z0-9]{10,}\b|'
    r'-----BEGI[N] (?:OPENSSH |RSA |EC )?PRIVATE KEY-----|\b(?:sk-|github_pat_|gh[pousr]_)[a-zA-Z0-9_-]{16,}|'
    r'[\w.-]+@[\w.-]+\.(?:cn|com|net)\b|[a-f0-9]{8}-[a-f0-9]{4}-7[a-f0-9]{3}-[a-f0-9]{4}-[a-f0-9]{12}|'
    r'https://[^/\s]+\.ts\.net|[a-z0-9]+\.feishu\.cn/(?:wiki|docx|base)/|'
    r'(?i:https://[\w.-]+\.(?:feishuapp\.com|aiforce\.cloud)/app/)|'
    r'(?:sk_live_|xox[baprs]-|AKIA|gho_)[a-zA-Z0-9_-]{12,}',re.I)
def inputs():
    data={}
    for k in sorted(FILES):
        p=ROOT/k
        if p.name in ('runner_profiles.py','chat_gateway.py') and (ROOT/'tools/portable').is_dir():
            p=ROOT/'tools/portable'/p.name
        if not p.is_file() or p.resolve()!=p:raise SystemExit('Unexpected source '+k)
        b=p.read_bytes()
        text=b.decode('utf8')
        if b'\0' in b or BAD.search(text):raise SystemExit('Review sensitive pattern in '+k)
        if k.endswith('.py'):compile(text,k,'exec')
        if k.endswith('.md'):
            for href in re.findall(r'\]\(([^)\s]+)\)',text):
                if href.startswith(('https://','#')):continue
                if (p.parent/href).resolve().relative_to(ROOT).as_posix() not in FILES:
                    raise SystemExit('Missing link in '+k+' to '+href)
        if k.endswith('package-lock.json'):
            for item in json.loads(text)['packages'].values():
                if not item.get('resolved'):continue
                u=urlsplit(item['resolved'])
                if u.scheme!='https' or u.netloc!='registry.npmjs.org' or not item.get('integrity'):
                    raise SystemExit('Unexpected dependency source')
        data[k]=b
    private_check=ROOT/'tools'/'local-deny.txt'
    if (ROOT/'tools/portable').is_dir():
        terms=[word.casefold() for word in private_check.read_text().splitlines() if word]
        if not terms:raise SystemExit('Missing private checks')
        for name,b in data.items():
            text=b.decode().replace('open-id-to-'+'miao'+'da','id-conversion').casefold()
            if any(word in text for word in terms):raise SystemExit('Review local identifier in '+name)
    return data

def build():
    data=inputs()
    out=ROOT/'release'
    out.mkdir(exist_ok=True)
    if out.resolve()!=out:raise SystemExit('Invalid output directory')
    target=NAME+'.zip'
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        path=Path(tmp)/target
        with zipfile.ZipFile(path,'w') as z:
            for k,b in data.items():
                info=zipfile.ZipInfo(NAME+'/'+k,(2020,1,1,0,0,0))
                info.create_system=3
                info.external_attr=0o100644<<16
                z.writestr(info,b,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        with zipfile.ZipFile(path) as z:
            if z.testzip() or len(z.namelist())!=len(FILES):raise ValueError('invalid archive')
            z.extractall(tmp)
        dest=out/(NAME+'-'+digest[:12])
        if not dest.exists():os.replace(Path(tmp)/NAME,dest)
        if dest.resolve()!=dest or {f.relative_to(dest).as_posix():f.read_bytes() for f in dest.rglob('*') if f.is_file()}!=data:
            raise SystemExit('Refusing to replace changed distribution tree')
        os.replace(path,out/target)
        checksum=Path(tmp)/'SHA256SUMS'
        checksum.write_text(digest+'  '+target+'\n')
        os.replace(checksum,out/checksum.name)
    print(len(data),'files checked,',dest.name,digest)
if __name__=='__main__':build()
