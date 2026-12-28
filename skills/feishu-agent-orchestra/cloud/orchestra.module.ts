import {Body,Controller,ForbiddenException,Header,HttpCode,Inject,Injectable,Module,Post,Req,ServiceUnavailableException} from '@nestjs/common'
import {NeedLogin,PG_DATABASE,type PostgresJsDatabase} from '@lark-apaas/fullstack-nestjs-core'
import type {Request} from 'express'
import {Denied,Mailbox} from './relay'

@Injectable()
class PrivateMail extends Mailbox {
  constructor(@Inject(PG_DATABASE) db:PostgresJsDatabase){
    super(async q=>Array.from(await db.execute(q)) as Record<string,unknown>[],'__UID__','__PIN__')
  }
}
async function safe(run:()=>Promise<unknown>){
  try{return await run()}catch(e){
    if(e instanceof Denied)throw new ForbiddenException()
    // Never pass SQL exceptions or request parameters to platform logs.
    throw new ServiceUnavailableException('Relay unavailable')
  }
}
@Controller('api/orchestra')
@NeedLogin()
class Workbench {
  constructor(private readonly box:PrivateMail){}
  @Post() @HttpCode(200) @Header('Cache-Control','private, no-store')
  mobile(@Req() req:Request,@Body() a:{request?:string,id?:string}){
    return safe(()=>this.box.mobile(req.userContext?.userId||'',!!req.is('application/json') && req.get('x-orchestra')==='1',a))
  }
}
@Controller('openapi')
class Link {
  constructor(private readonly box:PrivateMail){}
  @Post('orchestra-host') @HttpCode(200) @Header('Cache-Control','no-store')
  host(@Body() a:Parameters<Mailbox['poll']>[0]){return safe(()=>this.box.poll(a))}
  @Post('orchestra-node') @HttpCode(200) @Header('Cache-Control','no-store')
  node(@Body() a:Parameters<Mailbox['node']>[0]){return safe(()=>this.box.node(a))}
}
@Module({controllers:[Workbench,Link],providers:[PrivateMail]})
export class OrchestraModule {}
