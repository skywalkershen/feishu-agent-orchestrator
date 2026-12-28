import {useEffect} from 'react'
import './orchestra.css'

// Use platform base path, session cookie and CSRF header without copying Chat
// bodies into the SDK's optional Axios diagnostic payloads.
async function orchestraPost(body:unknown,signal:AbortSignal){
  const base=(process.env.CLIENT_BASE_PATH||'/').replace(/\/+$/,'')
  const endpoint=new URL(base+'/api/orchestra',location.origin)
  if(endpoint.origin!==location.origin)throw Error('Unexpected origin')
  const csrf=(window as Window & {csrfToken?:string}).csrfToken
  const headers:Record<string,string>={'Content-Type':'application/json','X-Orchestra':'1','X-Page-Route':location.pathname}
  if(csrf)headers['X-Suda-Csrf-Token']=csrf
  const response=await fetch(endpoint,{method:'POST',headers,credentials:'same-origin',redirect:'error',
    referrerPolicy:'no-referrer',cache:'no-store',body:JSON.stringify(body),signal})
  if(!response.ok)throw Object.assign(Error('Request failed'),{response:{status:response.status}})
  return response.json()
}
export default function Orchestra(){
  useEffect(()=>{
    const root=document.getElementById('orchestra')
    if(!root||root.dataset.ready)return
    root.dataset.ready='1'
    Object.assign(window,{orchestraPost})
    import('./orchestra.js').catch(()=>{root.textContent='工作台加载失败，请返回飞书重新打开。'})
  },[])
  return <div id="orchestra" dangerouslySetInnerHTML={{__html:__SHELL__}}/>
}
