"""Offline integration check. Only the generated loopback callback is contacted."""
import base64,hashlib,http.client,sys,threading
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,urlencode
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/feishu-agent-orchestrator/scripts'))
import gateway_device as dev

def check():
    spec=dict(portal='https://auth.example.invalid',login_path='/start',token_path='/token')
    results=[]
    challenge=[]
    def launch(url):
        u=urlsplit(url)
        assert u.hostname=='auth.example.invalid' and u.path=='/start'
        fields=parse_qs(u.query)
        challenge.append(fields['code_challenge'][0])
        def callback():
            for state in ['wrong',fields['state'][0]]:
                c=http.client.HTTPConnection('127.0.0.1',int(fields['port'][0]),timeout=3)
                c.request('GET','/callback?'+urlencode(dict(state=state,code='sample')))
                r=c.getresponse()
                results.append(r.status)
                r.read()
                c.close()
        th=threading.Thread(target=callback)
        workers.append(th)
        th.start()
        return True
    workers=[]
    def token(url,body):
        assert url=='https://auth.example.invalid/token' and body['code']=='sample'
        assert challenge==[base64.urlsafe_b64encode(hashlib.sha256(body['code_verifier'].encode()).digest()).decode().rstrip('=')]
        return dict(data=dict(token='synthetic'))
    with patch.object(dev.cg,'request',side_effect=token) as mock:
        assert dev.login(spec,launch,seconds=5)=={'token':'synthetic'}
        mock.assert_called_once()
    for worker in workers:worker.join()
    assert results==[400,200]
    print('Device callback PASS: wrong state rejected, PKCE challenge verified, one simulated exchange')
if __name__=='__main__':check()
