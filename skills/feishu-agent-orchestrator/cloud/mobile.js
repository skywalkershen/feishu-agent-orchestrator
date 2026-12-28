// Keep this code and all assets under the platform-provided application prefix.
import {marked} from 'marked'
import DOMPurify from 'dompurify'
import html2canvas from 'html2canvas'
let mermaid
async function cloudCall(a,path,signal){
 if(path!=='/api')throw Error('请在飞书中打开工作台')
 let packet={request:JSON.stringify(a)}
 for(let i=0;i<3;i++){
  let r
  try{r=await window.orchestraPost(packet,signal)}
  catch(e){
   if([401,403].includes(e.response?.status))throw Error('请使用已授权的飞书账号登录')
   throw Error('网络中断，请核对原会话，勿重复提交')
  }
  if(r?.offline)throw Error('协调机离线，请检查常驻服务')
  if(r?.ready){
   if(r.value?.error)throw Error(({denied:'权限不足或目标已变化',invalid:'参数无效',tooLarge:'本次内容过大，请缩小范围'})[r.value.error]||'回执不明，请先核对原会话')
   return r.value.data
  }
  if(!r?.id)break
  packet={id:r.id}
 }
 throw Error('等待设备超时，请核对原会话，勿重复提交')
}
