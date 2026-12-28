'use strict'
const $=s=>document.querySelector(s), body=$('#body'),bar=$('#bar'),bottom=$('#bottom'),sheet=$('#sheet'),dlg=$('dialog')
const slug=new URLSearchParams(location.hash.slice(1)), uid=()=>crypto.randomUUID(), sleep=ms=>new Promise(r=>setTimeout(r,ms))
history.replaceState(null,'',location.pathname)
let session=sessionStorage.getItem('session'),home,tab='home',current=null,version=0,disconnect,loading=false,toastTimer,graphReady
const labels={completed:'已完成',failed:'失败',unknown:'待核对',interrupted:'已停止',inProgress:'执行中',queued:'排队中',needsInput:'需回答',waiting:'等待',running:'执行中',dispatching:'投递中',timeout:'已超时',cancelled:'已取消',revoked:'已撤销'}
const pretty=x=>labels[x]||x,stamp=t=>t?new Date(t<1e12?t*1000:t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}):''
function el(tag,className,...kids){const n=document.createElement(tag);if(className)n.className=className;n.append(...kids);return n}
const line=(...xs)=>el('div','line',...xs),small=t=>el('small','',t),panel=(...xs)=>el('div','panel',...xs),empty=t=>el('div','empty',t)
function btn(text,fn,cls=''){let b=el('button',cls,text);b.onclick=async()=>{if(b.disabled)return;b.disabled=true;try{await fn()}catch(e){toast(e.message)}finally{b.disabled=false}};return b}
function choose(items,fn,value){let n=el('select');for(let [id,name] of items)n.add(new Option(name,id));if(value!==undefined)n.value=value;n.onchange=()=>fn?.(n.value);return n}
function field(t,multi=false){let n=el(multi?'textarea':'input');n.placeholder=t;n.setAttribute('aria-label',t);return n}
function toast(t){const n=$('output');(dlg.open?dlg:document.body).append(n);n.hidden=false;n.textContent=t;clearTimeout(toastTimer);toastTimer=setTimeout(()=>n.hidden=true,4800)}
function modal(title,...nodes){$('#label').textContent=title;sheet.replaceChildren(...nodes);if(!dlg.open)dlg.showModal();dlg.scrollTop=0}
$('#close').onclick=()=>dlg.close()
async function call(a,path='/api'){
 const ac=new AbortController(),timer=setTimeout(()=>ac.abort(),16000)
 try{
  const resp=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+session},body:JSON.stringify(a),signal:ac.signal})
  if(resp.status===403)throw Error('无权限或登录已过期，请在本人私聊发送「工作台」')
  if(!resp.ok)throw Error('参数无效或状态已改变，请刷新')
  return await resp.json()
 }finally{clearTimeout(timer)}
}
async function rpc(d,kind,args={}){
 const id=uid()
 await call({op:'rpc',id,device:d.id,job:{kind,...args}})
 for(let i=0;i<60;i++){
  await sleep(i?450:140)
  const {state,answer:a}=await call({op:'receipt',id})
  if(state==='done'){
   if(a.error||a.ok===false)throw Error(({writer:'桌面端独占，请在原客户端处理',offline:'控制服务不可用',unknown:'结果待核对，请勿重发',stale:'操作已过期',denied:'本次操作未获授权'})[a.reason]||a.error||a.reason||'请求失败')
   return a
  }
  if(!['claimed','waiting'].includes(state))break
 }
 throw Error('未取得回执，请核对原会话，勿重复提交')
}
function virtual(items,render,estimate=95,nearTop){
 disconnect?.()
 const track=el('div','track'), heights=items.map(()=>estimate),nodes=new Map()
 body.replaceChildren(track)
 let offsets,frame,dead=false
 function layout(){offsets=[0];for(let h of heights)offsets.push(offsets.at(-1)+h);track.style.height=offsets.at(-1)+'px'}
 function index(y){let a=0,b=items.length;while(a<b){let m=(a+b)>>1;if(offsets[m+1]<=y)a=m+1;else b=m}return a}
 const observer=new ResizeObserver(entries=>requestAnimationFrame(()=>{
  if(dead)return
  let y=body.scrollTop,delta=0,tail=body.scrollHeight-y-body.clientHeight<12
  for(let {target} of entries){let i=+target.dataset.i,h=target.offsetHeight;if(!h||nodes.get(i)!==target)continue
   if(offsets[i+1]<=y)delta+=h-heights[i]
   heights[i]=h
  }
  layout();body.scrollTop=tail&&nearTop?body.scrollHeight:y+delta;paint()
 }))
 function paint(){
  if(dead)return
  const y=body.scrollTop,a=index(Math.max(0,y-480)),b=Math.min(items.length,index(y+body.clientHeight+480)+1)
  for(let [i,n] of nodes)if(i<a||i>=b){observer.unobserve(n);n.remove();nodes.delete(i)}
  for(let i=a;i<b;i++){
   if(!nodes.has(i)){let n=el('div','row',render(items[i],i));n.dataset.i=i;nodes.set(i,n);track.append(n);observer.observe(n)}
   nodes.get(i).style.transform='translateY('+offsets[i]+'px)'
  }
 }
 body.onscroll=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(paint);if(nearTop&&body.scrollTop<80)nearTop()}
 disconnect=()=>{dead=true;observer.disconnect();body.onscroll=null;cancelAnimationFrame(frame)}
 layout();body.scrollTop=0;paint()
 return function scroll(i,offset=0){body.scrollTop=i==null?body.scrollHeight:offsets[i]+offset;paint()}
}
function clear(){
 disconnect?.();disconnect=null;bar.replaceChildren();body.replaceChildren();bottom.replaceChildren()
 if(current){for(let p of current.cache.values())p.then(URL.revokeObjectURL).catch(()=>{});for(let f of current.files)URL.revokeObjectURL(f.url)}
 current=null;version++;dlg.close()
}
function list(){
 const q=field('搜索项目或会话'),device=choose([['','所有设备'],...home.fleet.map(d=>[d.id,d.name])],draw)
 const filter=choose([['','最近'],['project','按项目'],['inProgress','执行中'],['needsInput','需回答'],['queued','排队中']],draw)
 bar.append(line(q,btn('新建',create,'primary')),line(device,filter))
 function draw(){
  const rows=home.fleet.flatMap(d=>d.rows.map(r=>({r,d}))).filter(({d,r})=>(!device.value||device.value===d.id)&&[r.project,r.title,d.name].join(' ').toLowerCase().includes(q.value.toLowerCase())&&(['','project'].includes(filter.value)||r.state===filter.value))
  rows.sort((a,b)=>(filter.value==='project'?a.r.project.localeCompare(b.r.project):0)||b.r.time-a.r.time)
  if(!rows.length){disconnect?.();body.replaceChildren(empty('暂无匹配会话 · 可在设备页登记工作机'));return}
  const y=body.scrollTop
  const scroll=virtual(rows,({d,r})=>{
   const n=btn('',()=>chat(d,r),'panel')
   n.append(line(el('b','grow clip',r.title),el('span','badge',d.online?pretty(r.state):'离线')),small([d.name,d.agent,r.project,stamp(r.time)].join(' · ')));return n
  })
  body.scrollTop=y
 }
 q.oninput=draw;draw();return draw
}
async function create(){
 let ds=home.fleet.filter(d=>d.online&&d.caps.includes('create'))
 if(!ds.length)return toast('没有已授权创建会话的在线工作机')
 const sel=choose(ds.map(d=>[d.id,d.name]),load),dest=el('div')
 modal('新建会话',sel,dest)
 async function load(){
  const d=ds.find(d=>d.id===sel.value)
  dest.replaceChildren(small('载入可写项目…'))
  const {projects}=await rpc(d,'create',{action:'projects'})
  if(sel.value!==d.id)return
  const project=choose(projects.map(p=>[p.pid,p.name])),title=field('标题'),text=field('首条任务（可选）',true)
  dest.replaceChildren(project,title,text,btn('创建',async()=>{
   let p=projects.find(x=>x.pid===project.value);if(!p)return
   const a=await rpc(d,'create',{action:'start',pid:p.pid,revision:p.revision,title:title.value,text:text.value,request:uid()})
   dlg.close();toast('已创建 · '+a.delivery)
  },'primary'))
 }
 await load()
}
function material(c,f){
 if(!c.cache.has(f.id)){
  const p=(async()=>{
   const chunks=[];let total=0
   while(total<f.size){
    if(current!==c)throw Error('已切换会话')
    const a=await rpc(c.d,'file',{chat:c.r.id,token:f.id,offset:total})
    const part=Uint8Array.from(atob(a.bytes),x=>x.charCodeAt(0))
    if(!part.length||a.total!==f.size||total+part.length>f.size)throw Error('文件已更新')
    chunks.push(part);total+=part.length
   }
   return URL.createObjectURL(new Blob(chunks,{type:f.mime}))
  })()
  c.cache.set(f.id,p);p.catch(()=>c.cache.delete(f.id))
 }
 return c.cache.get(f.id)
}
function media(c,f){
 let wrap=el('div'),url
 async function load(){
  wrap.className='skeleton';wrap.textContent='正在加载 '+f.name
  try{
   url=await material(c,f)
   const isVideo=f.mime.startsWith('video'),n=el(isVideo?'video':'img')
   n.controls=true;n.src=url;n.onerror=()=>wrap.replaceChildren(small('格式不支持'),download(url,f.name))
   if(!isVideo)n.onclick=()=>modal(f.name,elImage(url),download(url,f.name))
   wrap.replaceChildren(n)
  }catch{wrap.replaceChildren(btn('加载失败 · 重试',load))}
  finally{wrap.className=''}
 }
 if(c.cache.has(f.id)||f.mime.startsWith('image')&&f.size<=2*1024*1024)load()
 else wrap.append(btn('预览 '+f.name+' · '+(f.size/1048576).toFixed(1)+' MB',load))
 return wrap
}
function elImage(url){const n=el('img');n.src=url;return n}
function download(url,name){let a=el('a','','保存 '+name);a.href=url;a.download=name;return a}
async function preview(c,f){
 modal(f.name,empty('读取文件…'))
 const url=await material(c,f)
 let n
 if(f.mime==='text/markdown')n=markdown(await (await fetch(url)).text(),c)
 else if(f.mime==='text/html'){
  n=el('iframe');n.sandbox='';n.srcdoc='<meta http-equiv="Content-Security-Policy" content="default-src '+ "'none'; style-src 'unsafe-inline'; img-src data:"+'">'+DOMPurify.sanitize(await (await fetch(url)).text(),{FORBID_TAGS:['script','form','iframe','object','link','meta']})
 }else n=media(c,f)
 modal(f.name,n,download(url,f.name))
}
async function graph(n){
 if(!graphReady)graphReady=new Promise((yes,no)=>{const s=el('script');s.src='/graph.js';s.onload=()=>{mermaid.initialize({startOnLoad:false,securityLevel:'strict',maxTextSize:16000});yes()};s.onerror=no;document.head.append(s)})
 try{
  await graphReady
  const src=n.textContent.trim()
  if(src.length>16000||src.includes('%%{'))return
  const out=await mermaid.render('g'+uid().replaceAll('-',''),src)
  let box=el('div','graph');box.innerHTML=DOMPurify.sanitize(out.svg,{USE_PROFILES:{svg:true,svgFilters:true,html:true},FORBID_TAGS:['script','iframe','image','a']})
  n.parentElement.replaceWith(box)
 }catch{}
}
function markdown(text,c){
 const node=el('div')
 node.innerHTML=DOMPurify.sanitize(marked.parse(text),{ALLOWED_TAGS:'h1 h2 h3 h4 p b strong em del code pre blockquote table thead tbody tr th td ul ol li br hr a'.split(' '),ALLOWED_ATTR:['href','class']})
 for(const a of node.querySelectorAll('a')){
  let raw=a.getAttribute('href')||'',id=raw.startsWith('/file/')&&raw.slice(6)
  if(id&&c.assets[id])a.replaceWith(btn(a.textContent||'预览',()=>preview(c,c.assets[id]),'tint'))
  else if(/^https?:\/\//i.test(raw)){a.target='_blank';a.rel='noreferrer noopener'}
  else a.removeAttribute('href')
 }
 for(const n of node.querySelectorAll('pre code.language-mermaid,pre code.language-graph'))graph(n)
 return node
}
function bubble(c,m){
 const n=m.role==='进度'?el('details','',el('summary','','进度 · '+stamp(m.ts))):el('div','bubble'+(m.role==='我'?' mine':''),small(m.role+' · '+stamp(m.ts)))
 n.append(markdown(m.text,c))
 for(const id of m.refs||[]){let f=c.assets[id];if(f&&/^(image|video)/.test(f.mime))n.append(media(c,f))}
 return n
}
async function chat(d,r){
 clear();$('#nav').hidden=true;$('#back').hidden=false;$('#title').textContent=r.title
 const c=current={d,r,cache:new Map(),assets:{},files:[],messages:[],text:field('追加任务…',true),uploads:line(),refs:[]}
 const refBox=line()
 const action=(title,fun)=>btn(title,()=>fun(c))
 bar.append(line(action('轮次',rounds),action('产物',assets),action('队列 '+(r.queued||0),queue),action('长图',capture),btn('通知',async()=>{
  const on=!home.subs.some(([a,b])=>a===d.id&&b===r.id)
  await call({op:'notify',device:d.id,chat:r.id,on});await update();toast(on?'已订阅完成、失败和需回答':'已关闭通知')
 })))
 c.note=el('div');bar.append(c.note)
 if(r.canSubmit){
  const file=el('input');file.type='file';file.multiple=true;file.accept='image/png,image/jpeg,image/gif,image/webp,video/mp4,video/webm,video/quicktime';file.hidden=true
  function thumbs(){c.uploads.replaceChildren(...c.files.map(f=>{
   const n=btn('',()=>modal(f.file.name,f.file.type.startsWith('video')?movie(f.url):elImage(f.url)))
   let image=f.file.type.startsWith('video')?movie(f.url):elImage(f.url);image.className='thumb';n.append(image)
   return line(n,btn('移除',()=>{c.files.splice(c.files.indexOf(f),1);URL.revokeObjectURL(f.url);thumbs()}))
  }))}
  function attach(files){
   if(!d.caps.includes('upload'))return toast('本设备未授权上传')
   for(let f of files){
    if(c.files.length>=6||f.size>67108864||!f.size){toast('最多 6 项，每项不超过 64 MB');break}
    c.files.push({file:f,url:URL.createObjectURL(f)})
   }thumbs()
  }
  file.onchange=()=>{attach(file.files);file.value=''}
  c.text.onpaste=e=>{if(e.clipboardData.files.length){e.preventDefault();attach(e.clipboardData.files)}}
  c.showRefs=()=>refBox.replaceChildren(...c.refs.map(x=>btn('引用 · '+x.title+' ×',()=>{c.refs.splice(c.refs.indexOf(x),1);c.showRefs()})))
  const tools=el('footer','',file)
  if(d.caps.includes('upload'))tools.append(btn('附件',()=>file.click()))
  tools.append(btn('批注',()=>{const quote=c.selection;if(!quote)return toast('先在对话中选中文字');const n=field('批注内容',true);modal('选中内容',panel(quote.text),n,btn('加入草稿',()=>{c.text.value+='\n> '+quote.text.replaceAll('\n','\n> ')+'\n[消息 '+quote.id+'] '+n.value+'\n';dlg.close()}))}))
  if(d.caps.includes('reference'))tools.append(btn('引用',()=>pickRef(c)))
  c.control=el('span');tools.append(c.control,btn('追加',()=>submit(c,'queue'),'primary'))
  bottom.append(refBox,c.uploads,c.text,tools)
 }else bottom.append(small('当前会话只读'))
 body.append(empty('正在读取会话…'))
 await historyPage(c)
}
document.addEventListener('selectionchange',()=>{
 let s=getSelection()
 if(current&&s?.toString().trim()&&body.contains(s.anchorNode)){
  const i=s.anchorNode.parentElement.closest('.row')?.dataset.i
  if(i!==undefined)current.selection={text:s.toString().slice(0,1400),id:current.messages[i].id}
 }
})
function movie(url){let n=el('video');n.src=url;n.controls=true;return n}
async function historyPage(c,before='',target=''){
 if(current!==c||c.busy)return
 c.busy=true
 try{
  let h=await rpc(c.d,'history',{chat:c.r.id,before,target})
  if(c!==current)return
  Object.assign(c.assets,h.assets)
  const anchor=Array.from(body.querySelectorAll('.row')).find(n=>n.getBoundingClientRect().bottom>body.getBoundingClientRect().top)
  const previous=c.messages[anchor?.dataset.i],dy=anchor?body.getBoundingClientRect().top-anchor.getBoundingClientRect().top:0
  const tail=body.scrollHeight-body.scrollTop-body.clientHeight<65
  const last=c.messages.at(-1)
  let merged=target?h.messages:before?[...h.messages,...c.messages]:[...c.messages,...h.messages]
  if(!before&&!target&&last&&c.older!==undefined&&JSON.stringify(c.messages.slice(-h.messages.length))===JSON.stringify(h.messages)&&JSON.stringify(c.q)===JSON.stringify(h.question)&&c.state===h.state)return
  if(target||!c.messages.length||before)c.older=h.older
  if(target)c.pinned=true
  c.messages=Array.from(new Map(merged.map(m=>[m.id,m])).values())
  if(!before&&!target){
   c.turn=h.turn;c.state=h.state;c.q=h.question
   c.note.replaceChildren()
   if(h.question)c.note.append(btn('需要回答 · '+h.question.items[0].title.slice(0,22),()=>question(c,h.question),'tint'))
   c.control?.replaceChildren()
   if(h.state==='inProgress'&&c.control){
    if(c.d.caps.includes('steer'))c.control.append(btn('干预',()=>submit(c,'steer')))
    if(c.d.caps.includes('interrupt'))c.control.append(btn('停止',async()=>{if(confirm('只停止当前轮次？')){await rpc(c.d,'interrupt',{chat:c.r.id,turn:c.turn});toast('已请求停止，等待原客户端确认')}} ,'danger'))
   }
  }
  $('#status').textContent=c.d.name+' · '+pretty(c.state)+(c.pinned?' · 历史轮次':'')
  if(!c.messages.length){body.replaceChildren(empty('还没有消息'));return}
  const scroll=virtual(c.messages,m=>bubble(c,m),150,()=>{if(c.older)historyPage(c,c.older)})
  let pos=c.messages.findIndex(m=>m.id===previous?.id)
  if(target){scroll(0);c.note.replaceChildren(btn('返回最新',()=>{c.messages=[];c.pinned=false;return historyPage(c)}))}
  else if(pos>=0&&(!tail||before))scroll(pos,dy)
  else scroll()
 }catch(e){if(c===current){$('#status').textContent='读取中断 · 可刷新';if(!c.messages.length)body.replaceChildren(empty(e.message))}}
 finally{c.busy=false}
}
async function rounds(c){
 if(!c.d.caps.includes('rounds'))return toast('本适配器不支持定位轮次')
 const rows=await rpc(c.d,'rounds',{chat:c.r.id})
 modal('定位轮次',...rows.map(r=>line(btn('第 '+r.n+' 轮 · '+r.title,()=>{dlg.close();return historyPage(c,'',r.key)}))))
}
async function assets(c){
 if(!c.d.caps.includes('files'))return toast('当前设备未授权产物读取')
 const files=await rpc(c.d,'files',{chat:c.r.id})
 modal('产物 · '+files.length,...files.map(f=>line(btn(f.name+' · '+(f.size/1048576).toFixed(2)+' MB',()=>preview(c,f)))))
}
async function queue(c){
 if(!c.d.caps.includes('queue')||!c.r.canSubmit)return toast('当前会话未开放队列管理')
 const {items}=await rpc(c.d,'queue',{chat:c.r.id,action:'list'})
 modal('队列 · '+items.length,...items.map(i=>{
  async function change(action){
   const text=action==='edit'?prompt('修改原消息',i.text):undefined
   if(action==='edit'?!text:!confirm('确认操作此条原消息？'))return
   await rpc(c.d,'queue',{chat:c.r.id,action,id:i.id,token:i.token,text,prior:c.turn})
   await queue(c);toast(action==='start'?'等待执行确认':'已更新')
  }
  const tools=line(btn('删除',()=>change('delete'),'danger'))
  if(i.editable)tools.append(btn('编辑',()=>change('edit')))
  if(items.length===1&&c.d.caps.includes('steer')&&!c.q&&c.state!=='inProgress')tools.append(btn('立即执行',()=>change('start')))
  return panel(i.text,small(i.attachments?'含附件':'排队中'),tools)
 }))
}
function question(c,q){
 const fields=q.items.map(i=>{const n=i.choiceOnly?choose([['','请选择'],...i.options.map(x=>[x,x])]):field('你的回答',true)
  return {id:i.id,n,ui:panel(i.title,el('pre','',i.detail||''),n,line(...(i.choiceOnly?[]:(i.options||[]).map(x=>btn(x,()=>n.value=x)))))} })
 const direct=q.mode==='direct'
 modal(direct?'回答本轮':'查看问题',...fields.map(f=>f.ui),direct||q.mode==='followup'?btn(direct?'提交本轮回答':'作为后续消息排队',async()=>{
  if(fields.some(x=>!x.n.value.trim()))return toast('请回答所有问题')
  let a=await rpc(c.d,'submit',{chat:c.r.id,mode:direct?'direct':'queue',turn:q.turn,question:q.key,answers:Object.fromEntries(fields.map(x=>[x.id,x.n.value])),text:'',files:[],request:uid()})
  if(direct&&a.delivery!=='answered')throw Error('本轮未确认接收')
  dlg.close();toast(direct?'已确认本轮收到回答':'已排队')
 },'primary'):small('请在原客户端回答，未转成普通消息'))
}
function pickRef(c){
 const query=field('搜索设备、项目或会话'),list=el('div')
 const choices=home.fleet.filter(d=>d.caps.includes('reference')).flatMap(d=>d.rows.map(r=>({
  address:d.alias+'/'+r.id,title:r.title,label:[d.name,d.agent,r.project,r.title].join(' · ')
 }))).filter(x=>x.address!==c.d.alias+'/'+c.r.id&&!c.refs.some(r=>r.address===x.address))
 function draw(){
  const q=query.value.trim().toLowerCase()
  const rows=choices.filter(x=>(x.label+' '+x.address).toLowerCase().includes(q))
  list.replaceChildren(small('共 '+rows.length+' 条'+(rows.length>60?' · 可输入关键词缩小范围':'')),...rows.slice(0,60).map(x=>btn(x.label+' · '+x.address,()=>{
   c.refs.push(x);c.showRefs();dlg.close()
  })))
 }
 query.oninput=draw;draw()
 modal('只读引用 · 仅取最近完成的回答',query,list)
}
async function submit(c,mode){
 if(c.sending||(!c.text.value.trim()&&!c.files.length))return
 if(c.refs.length){
  if(c.files.length||mode!=='queue'||c.text.value.includes('\n'))return toast('引用请使用单行任务，不附文件')
  return review(c.refs.map(r=>'ref '+r.address).join('\n')+'\n'+c.d.alias+'/'+c.r.id+' '+c.text.value)
 }
 if(mode==='steer'&&c.files.length)return toast('干预仅支持文字')
 c.sending=true
 try{
  let files=[],text=c.text.value
  for(let {file} of c.files){
   let ext=({'image/jpeg':'jpg','image/png':'png','image/webp':'webp','image/gif':'gif','video/mp4':'mp4','video/webm':'webm','video/quicktime':'mov'})[file.type]
   if(!ext)throw Error('附件格式暂不支持')
   let key=uid().replaceAll('-','')+'.'+ext
   for(let i=0;i<file.size;i+=393216){
    toast('上传 '+file.name+' · '+Math.floor(i*100/file.size)+'%')
    let arr=new Uint8Array(await file.slice(i,i+393216).arrayBuffer()),str=''
    for(let j=0;j<arr.length;j+=8192)str+=String.fromCharCode(...arr.slice(j,j+8192))
    await rpc(c.d,'upload',{chat:c.r.id,key,offset:i,total:file.size,data:btoa(str)})
   }
   files.push(key)
  }
  let a=await rpc(c.d,'submit',{mode,text,files,request:uid(),chat:c.r.id,turn:c.turn})
  if(c.text.value===text)c.text.value=''
  for(let f of c.files)URL.revokeObjectURL(f.url)
  c.files=[];c.uploads.replaceChildren();toast(a.delivery==='steered'?'本轮已接收':'已入队 · 等待原会话启动')
 }finally{c.sending=false}
}
function capture(c){
 const msgs=c.messages.slice(),opts=msgs.map((m,i)=>[i,(i+1)+' · '+m.role+' '+m.text.slice(0,25)])
 const start=choose(opts),end=choose(opts,null,msgs.length-1)
 modal('一张长图 · 已载入的消息',small('起点'),start,small('终点'),end,btn('生成长图',async()=>{
  const div=el('div','capture')
  document.body.append(div)
  try{
   if(+start.value>+end.value)throw Error('起点需要早于终点')
   for(let m of msgs.slice(+start.value,+end.value+1)){
    const n=bubble(c,m);n.open=true;div.append(n)
   }
   await sleep(500)
   await Promise.all([...div.querySelectorAll('img')].map(x=>x.decode().catch(()=>{})))
   const scale=Math.min(2,15000/div.offsetHeight)
   if(scale<.5)throw Error('内容太长，请缩小截取范围')
   const canvas=await html2canvas(div,{scale,logging:false,windowWidth:620})
   let url=canvas.toDataURL();if(url==='data:,')throw Error('浏览器画布不足，请缩小范围')
   modal('长图',download(url,'conversation.png'),elImage(url))
  }finally{div.remove()}
 },'primary'))
}
async function review(text){
 let p=await call({op:'plan',text})
 const seconds=choose([[300,'5 分钟'],[900,'15 分钟'],[3600,'1 小时'],[86400,'24 小时']],null,900)
 const id=uid()
 modal('核对联动范围',small('引用会读取最近完成轮的回答。汇总会把所有指定前序结果发给最后一个目标。'),...([...p.refs,...p.nodes].map(n=>panel(small((!n.text?'只读引用':n.join?'收齐后执行':'并行执行')+' · '+n.agent+' · '+n.project),el('b','',n.title),small(n.address),n.text||'只读，不向此会话写入'))),line(seconds,btn('确认并启动',async()=>{
  await call({op:'launch',text,revision:p.revision,id,seconds:+seconds.value})
  dlg.close();await update();show('flows')
 },'primary')))
}
function flows(){
 const input=field('每行一个目标和任务',true);input.rows=5
 const choices=choose([['','选择已有会话'],...home.fleet.flatMap(d=>d.rows.map(r=>[d.alias+'/'+r.id,d.name+' · '+r.project+' · '+r.title]))])
 function add(prefix){if(choices.value)input.value+=(input.value?'\n':'')+prefix+choices.value+' '}
 bar.append(line(choices,btn('引用',()=>add('ref ')),btn('并行',()=>add('')),btn('汇总',()=>add('=> '))),input,line(small('ref 只读 · => 收齐后执行'),btn('核对目标',()=>review(input.value),'primary')))
 if(slug.get('draft')){call({op:'draft',id:slug.get('draft')}).then(x=>input.value=x.text).catch(e=>toast(e.message));slug.delete('draft')}
 return ()=>{
  let opened=new Set(Array.from(body.querySelectorAll('details[open]')).map(n=>n.id))
  body.replaceChildren(...home.flows.map(f=>{
   const b=panel(line(el('b','grow',pretty(f.state)),small('截止 '+stamp(f.deadline))))
   for(let n of [...f.refs,...f.nodes]){
    const t=el('details','',el('summary','',pretty(n.state)+' · '+n.title),small(n.address+' · '+n.id),el('pre','',n.text||'引用'),el('pre','',n.result||n.reason||n.outcome||'等待确认'))
    t.id=n.id;t.open=opened.has(n.id);b.append(t)
   }
   if(f.state==='running')b.append(btn('取消后续投递',async()=>{if(confirm('停止后续派发。已交给 Agent 的任务可能继续执行。')){await call({op:'cancel',id:f.id});await update()}},'danger'))
   return b
  }))
  if(!home.flows.length)body.append(empty('暂无联动记录'))
 }
}
function fleet(){
 bar.append(line(btn('添加工作机',async()=>{let {code}=await call({op:'invite'});modal('10 分钟单次邀请码',small('仅在另一台工作机的本地终端输入，随后在这里核对指纹。'),el('pre','',code),btn('复制',()=>navigator.clipboard.writeText(code)))}),btn('对话网关',gateway)))
 return ()=>body.replaceChildren(...home.fleet.map(d=>{
  const act=async(op,name)=>{await call({op,device:d.id,name});await update()}
  const tools=line()
  if(d.status==='pending')tools.append(btn('核对并授权',()=>{if(prompt('输入工作机本地显示的 16 位指纹')===d.id.slice(0,16))return act('approve');toast('未通过核对')},'primary'))
  else tools.append(btn('改名',()=>{const name=prompt('设备名称',d.name);if(name)return act('rename',name)}))
  tools.append(btn('撤销',()=>{if(confirm('撤销 '+d.name+' 的连接和未投递任务？'))return act('revoke')},'danger'))
  return panel(line(el('b','grow',d.name),el('span','badge',d.status==='pending'?'待登记':d.online?'在线':'离线')),small([d.alias,d.agent,'上次连接 '+stamp(d.last)].join(' · ')),small(d.caps.join(' · ')),tools)
 }))
}
function gateway(){
 const cfg=home.gateway
 if(!cfg.profiles.length)return modal('对话网关',small('在托管设备使用 chat_gateway.py 配置 HTTPS 网关和自己的密钥。'))
 const sel=choose(cfg.profiles.map(p=>[p.name,p.name]),draw,cfg.active)
 function draw(){
  const p=cfg.profiles.find(p=>p.name===sel.value),model=choose(p.models.map(m=>[m,m]),null,p.model)
  modal('对话网关',sel,small(p.url),model,btn('启用所选模型',()=>save(true)),btn('关闭模型',()=>save(false)))
  async function save(enabled){await call({op:'gateway',name:p.name,model:model.value,enabled,revision:cfg.revision});dlg.close();await update()}
 }
 draw()
}
function runner(){
 let ds=home.fleet.filter(d=>d.caps.includes('runner'))
 if(!ds.length){body.append(empty('尚无授权的 Runner'));return ()=>{}}
 const sel=choose(ds.map(d=>[d.id,d.name]),load),tasks=el('div'),form=el('div')
 bar.append(line(sel,btn('读取配置',load)));body.append(form,tasks)
 async function load(){
  const d=ds.find(x=>x.id===sel.value)
  const run=(action,a={})=>rpc(d,'runner',{action,...a})
  form.replaceChildren(small('正在获取设备配置…'))
  try{
   const a=await run('list'),s=a.settings
   const project=choose(a.projects.map(p=>[p.scope,p.name+' · '+p.mode])),text=field('独立 Runner 任务',true)
   const start=btn('启动',async()=>{if(text.value.trim()&&confirm('确认使用此项目、网关及权限执行任务？')){await run('start',{request:uid(),scope:project.value,text:text.value,revision:s.revision});await load()}},'primary')
   start.disabled=!s.ready||!a.enabled
   const gw=choose(s.profiles.map(p=>[p.name,p.name]),change,s.gateway),eff=choose(s.efforts.map(e=>[e,e]),null,s.effort)
   let model
   function change(){let p=s.profiles.find(p=>p.name===gw.value)
    model=choose((p?.models||[]).map(x=>[x,x]),null,p?.models.includes(s.model)?s.model:p?.models[0])
    form.replaceChildren(panel(small('已生效 · '+[s.gateway,s.model,s.effort].join(' / ')),gw,small(p?.url||'请先在工作机配置 Runner 网关'),line(model,eff),btn('保存配置',async()=>{await run('settings',{gateway:gw.value,model:model.value,effort:eff.value,revision:s.revision});await load()}),project,text,start))
   }change()
   tasks.replaceChildren(...a.tasks.map(t=>panel(small(pretty(t.state)+' · '+t.project),btn(t.title,async()=>{const v=await run('get',{request:t.id});modal('任务',el('pre','',v.task.output||v.task.note||pretty(v.task.state)),btn('停止任务',async()=>{if(confirm('停止该独立任务？')){await run('stop',{request:t.id});dlg.close();await load()}},'danger'))}))))
  }catch(e){form.replaceChildren(empty(e.message))}
 }
 load();return ()=>{}
}
let draw=()=>{}
function show(name){
 clear();tab=name
 $('#title').textContent='Orchestra';$('#nav').hidden=false;$('#back').hidden=true
 for(let n of document.querySelectorAll('nav button'))n.classList.toggle('active',name===n.dataset.tab)
 draw=({home:list,flows,fleet,runner})[name]();draw()
}
async function update(){
 if(loading)return
 loading=true
 try{
  let next=await call({op:'home'})
  let changed=!home||JSON.stringify(home.fleet.map(({last,...x})=>x))!==JSON.stringify(next.fleet.map(({last,...x})=>x))||JSON.stringify(home.flows)!==JSON.stringify(next.flows)
  home=next
  if(current){
   let d=home.fleet.find(d=>d.id===current.d.id),r=d?.rows.find(r=>r.id===current.r.id)
   if(!d||!r){show('home');toast('设备或会话授权已变更');return}
   if(!d.online){$('#status').textContent='设备离线 · '+stamp(d.last);return}
   if(!current.pinned)await historyPage(current)
  }else{
   $('#status').textContent=home.fleet.filter(d=>d.online).length+' 台在线 · '+stamp(Date.now())
   if(changed)draw()
  }
 }catch(e){$('#status').textContent='连接中断';if(!home)body.replaceChildren(empty(e.message))}
 finally{loading=false}
}
$('#sync').onclick=()=>update()
$('#back').onclick=()=>show('home')
for(let n of document.querySelectorAll('nav button'))n.onclick=()=>show(n.dataset.tab)
async function init(){
 if(session){try{await call({op:'home'})}catch{session=null}}
 if(slug.has('ticket')&&!session){
  let result=await call({ticket:slug.get('ticket')},'/login')
  if(result.handle){
   const handle=result.handle,code='批准登录 '+result.code
   body.replaceChildren(panel('只在你的机器人私聊发送以下指令，3 分钟内有效。切勿批准其他人发来的验证码。',el('pre','',code),btn('复制登录指令',()=>navigator.clipboard.writeText(code))))
   $('#status').textContent='等待本人私聊确认'
   while(!result.session){await sleep(1500);result=await call({handle},'/login')}
  }
  session=result.session;sessionStorage.setItem('session',session)
 }
 if(!session)throw Error('请在自己的飞书机器人私聊发送「工作台」，通过新卡片登录。')
 await update()
 if(!home)return
 show(slug.has('draft')||slug.get('view')==='flows'?'flows':'home')
 const d=home.fleet.find(d=>d.id===slug.get('device')),r=d?.rows.find(r=>r.id===slug.get('chat'))
 if(r)await chat(d,r)
 setInterval(()=>{if(!document.hidden)update()},4000)
}
init().catch(e=>{$('#status').textContent='等待登录';body.replaceChildren(empty(e.message))})
