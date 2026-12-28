// Node 24. Real in-memory PostgreSQL policies and the same SQL/query class as production.
import {PGlite} from '@electric-sql/pglite'
import {PgDialect} from 'drizzle-orm/pg-core'
import {stripTypeScriptTypes} from 'node:module'
import {createHash,randomUUID} from 'node:crypto'
import {gzipSync} from 'node:zlib'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import http from 'node:http'
const base=new URL('../../skills/feishu-agent-orchestrator/',import.meta.url)
const read=name=>fs.readFileSync(new URL(name,base),'utf8')
const ts=stripTypeScriptTypes(read('cloud/relay.ts')).replace("'drizzle-orm'",JSON.stringify(import.meta.resolve('drizzle-orm')))
const {Mailbox,Denied}=await import('data:text/javascript;base64,'+Buffer.from(ts).toString('base64'))
const db=new PGlite()
const owner='10000001'
await db.exec("create role service_role;create role authenticated;create type user_profile as (user_id text);")
await db.exec(read('cloud/schema.sql').replaceAll('__UID__',owner))
await db.exec('grant all on orchestra_mail to service_role,authenticated')
const dialect=new PgDialect()
const pin=createHash('sha256').update('fixture-proof').digest('hex')
function box(role,id=owner){
 return new Mailbox(async statement=>{
  const q=dialect.sqlToQuery(statement)
  return db.transaction(async tx=>{
   await tx.exec('set local role '+role)
   await tx.query("select set_config('app.user_id',$1,true)",[id])
   return (await tx.query(q.sql,q.params)).rows
  })
 },owner,pin)
}
const mobile=box('authenticated'),service=box('service_role')
const proof='fixture-proof'
await assert.rejects(mobile.mobile('other',true,{}),Denied)
await assert.rejects(mobile.mobile(owner,false,{}),Denied)
await assert.rejects(service.poll({proof:'wrong'}),Denied)
assert.deepEqual(await mobile.mobile(owner,true,{request:'{"op":"home"}'}),{offline:true})
await assert.rejects(db.transaction(async tx=>{
 await tx.exec("set local role authenticated; set local app.user_id='foreign'")
 await tx.query("insert into orchestra_mail(owner_id,channel,payload) values($1,'mobile','{}')",[owner])
}),/row-level security/)
const first=service.poll({proof})
await new Promise(r=>setTimeout(r,100))
const response=mobile.mobile(owner,true,{request:'{"op":"home"}'})
const {job}=await first
assert.equal(job.channel,'mobile')
const repeat=service.poll({proof})
const ack=service.poll({proof,id:job.id,answer:gzipSync('{"data":"ok"}').toString('base64')})
assert.deepEqual((await response).value,{data:'ok'})
assert.equal((await repeat).job,undefined)
assert.equal((await ack).job,undefined)
assert.equal((await db.query('select id from orchestra_mail where id=$1',[job.id])).rows.length,0)
console.log('PG PASS: schema, RLS rejection, owner, CSRF header, host proof, offline, single claim and consumed response')
if(!process.argv[2]){await db.close();process.exit(0)}
const dir=process.argv[2]
const paths={'/':'index.html','/ui.js':'ui.js','/ui.css':'ui.css','/marked.js':'node_modules/marked/lib/marked.umd.js','/purify.js':'node_modules/dompurify/dist/purify.min.js','/graph.js':'node_modules/mermaid/dist/mermaid.min.js','/canvas.js':'node_modules/html2canvas/dist/html2canvas.min.js'}
const server=http.createServer(async (req,res)=>{
 try{
  if(req.method==='GET' && process.env.ORCHESTRA_DIST){
   let file=req.url==='/'?'/client/index.html':req.url
   if(file!=='/client/index.html'&&!/^\/assets\/[A-Za-z0-9_.-]+\.(js|css)$/.test(file))throw new Denied()
   res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('css')?'text/css':'text/html')
   return res.end(fs.readFileSync(process.env.ORCHESTRA_DIST+file,'utf8').replace('{{{__platform__}}}','{}'))
  }
  if(req.method==='GET' && Object.hasOwn(paths,req.url)){
   const file=paths[req.url]
   res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('css')?'text/css':'text/html')
   return res.end(req.url==='/ui.js'?fs.readFileSync(dir+'/ui.js'):read('web/'+file))
  }
  let raw=''
  for await(const chunk of req)raw+=chunk
  const body=JSON.parse(raw)
  let out
  if(req.url==='/host')out=await service.poll(body)
  else if(req.url==='/node')out=await service.node(body)
  else if(req.url===(process.env.ORCHESTRA_DIST?'/app/app_test/api/orchestra':'/api/orchestra'))out=await mobile.mobile(owner,req.headers['x-orchestra']==='1',body)
  else throw new Denied()
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify(out))
 }catch(e){res.statusCode=e instanceof Denied?403:500;res.end('{}')}
})
server.listen(0,'127.0.0.1',()=>fs.writeFileSync(dir+'/port',String(server.address().port)))
