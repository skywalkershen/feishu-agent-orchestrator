import {createHash, randomUUID} from 'node:crypto'
import {gunzipSync} from 'node:zlib'
import {setTimeout as sleep} from 'node:timers/promises'
import {sql, type SQL} from 'drizzle-orm'

type Row=Record<string,unknown>
type Query=(q:SQL)=>Promise<Row[]>
type Packet={id?:string,answer?:string,proof?:string,ping?:boolean}
const beat='00000000-0000-0000-0000-000000000000'
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const digest=(s:string)=>createHash('sha256').update(s).digest('hex')
export class Denied extends Error {}
function check(b:unknown):asserts b {if(!b)throw new Denied()}
export function unpack(raw:string){
  return JSON.parse(gunzipSync(Buffer.from(raw,'base64'),{maxOutputLength:10000000}).toString())
}
export class Mailbox {
  db:Query
  owner:string
  pin:string
  constructor(db:Query,owner:string,pin:string){this.db=db;this.owner=owner;this.pin=pin}
  async mobile(uid:string,sameApp:boolean,a:{id?:string,request?:string}){
    check(uid===this.owner && sameApp)
    if(a.id!==undefined){check(uuid.test(a.id)&&a.request===undefined);return this.take(a.id,'mobile')}
    check(typeof a.request==='string' && Buffer.byteLength(a.request)<=900000)
    const req=JSON.parse(a.request)
    check(req && typeof req.op==='string')
    return this.enqueue('mobile',a.request)
  }
  async node(a:{secret:string,action:string,packed:string}){
    check(typeof a.secret==='string' && /^[a-f0-9]{64}$/.test(a.secret))
    check(['worker','join'].includes(a.action) && typeof a.packed==='string' && a.packed.length<=1650000)
    // The original credential is never placed on the mailbox.
    return this.enqueue('node',JSON.stringify({device:digest(a.secret),action:a.action,packed:a.packed}))
  }
  async enqueue(channel:string,payload:string){
    const [alive]=await this.db(sql`select id from orchestra_mail where id=${beat} and owner_id=${this.owner} and expires>now()`)
    if(!alive)return {offline:true}
    const id=randomUUID()
    await this.db(sql`insert into orchestra_mail(id,owner_id,channel,payload) values(${id},${this.owner},${channel},${payload})`)
    return this.take(id,channel)
  }
  async take(id:string,channel:string){
    const until=Date.now()+(channel==='node'?8500:3600)
    do{
      await sleep(120)
      const [row]=await this.db(sql`delete from orchestra_mail where id=${id} and owner_id=${this.owner}
        and channel=${channel} and reply is not null and expires>now() returning reply`)
      if(row)return {ready:true,value:unpack(String(row.reply))}
      await sleep(140)
    }while(Date.now()<until)
    return {ready:false,id}
  }
  async poll(a:Packet){
    check(typeof a.proof==='string' && digest(a.proof)===this.pin)
    if(a.ping){
      await this.db(sql`select id from orchestra_mail limit 1`)
      return {verified:true}
    }
    if(a.id!==undefined || a.answer!==undefined){
      check(a.id && uuid.test(a.id) && typeof a.answer==='string' && a.answer.length<=1650000)
      await this.db(sql`update orchestra_mail set reply=${a.answer},payload='' where id=${a.id}
        and owner_id=${this.owner} and claimed and reply is null and expires>now()`)
    }
    await this.db(sql`delete from orchestra_mail where expires<=now()`)
    await this.db(sql`insert into orchestra_mail(id,owner_id,channel,payload,claimed,expires)
        values(${beat},${this.owner},'presence','',true,now()+interval '25 seconds')
        on conflict(id) do update set expires=excluded.expires where orchestra_mail.expires<now()+interval '15 seconds'`)
    // Never lease a claimed message twice. A missing write response is ambiguous.
    for(let i=0;i<8;i++){
      const [job]=await this.db(sql`update orchestra_mail set claimed=true where id=(
        select id from orchestra_mail where owner_id=${this.owner} and expires>now()+interval '2 seconds' and not claimed
        order by _created_at limit 1 for update skip locked)
        returning id,channel,payload,extract(epoch from expires)::float8 as deadline`)
      if(job)return {job}
      await sleep(i<3?120:420)
    }
    return {}
  }
}
