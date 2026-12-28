import { sha256, canonicalRequest } from './huawei-probe.mjs';
import {storeConfirmedStatus} from './device-status.mjs';
export const DEVICE_PATH='/panel/device/v1/events';
const DEVICE_ID='nicecatch-sim-001';
const HOST='functiongraph.sa-brazil-1.myhuaweicloud.com';
const PROJECT='01a2566ce4c37c708383c98704479968';
const ENCODER=new TextEncoder();
const hex=bytes=>Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('');
const response=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex, nofollow','Referrer-Policy':'no-referrer'}});
function equalHash(a,b){
  if(!/^[a-f0-9]{64}$/.test(a)||!/^[a-f0-9]{64}$/.test(b))return false;
  let diff=0;for(let i=0;i<64;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);return diff===0;
}
async function readBounded(req){
  const len=req.headers.get('content-length');
  if(len!==null&&(!/^\d+$/.test(len)||Number(len)>1024))return null;
  if(!req.body)return null;
  const reader=req.body.getReader();let size=0;const chunks=[];
  try {while(true){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>1024){void reader.cancel().catch(()=>{});return null;}chunks.push(value);}}
  finally{reader.releaseLock();}
  const bytes=new Uint8Array(size);let off=0;for(const chunk of chunks){bytes.set(chunk,off);off+=chunk.byteLength;}
  return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
}
const exactKeys=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
export function eventFromDevice(input){
  // First phase is status-only. Activity/link may send connection notices;
  // SOS/window may send emergency notifications; these are not enabled yet.
  if(!exactKeys(input,['device_id','message'])||input.device_id!==DEVICE_ID||
     !exactKeys(input.message,['type','active'])||input.message.type!=='status'||typeof input.message.active!=='boolean')return null;
  return {resource:'device.message',event:'report',notify_data:{header:{device_id:DEVICE_ID,node_id:DEVICE_ID},body:{content:{type:'status',active:input.message.active}}}};
}
export async function signDevice(event,ak,sk,now){
  const urn='urn:fss:sa-brazil-1:'+PROJECT+':function:default:nicecatch:latest';
  const path='/v2/'+PROJECT+'/fgs/functions/'+encodeURIComponent(urn)+'/invocations';
  const body=JSON.stringify(event),date=new Date(now).toISOString().replace(/[:-]|\.\d{3}/g,'');
  const headers={'content-type':'application/json','host':HOST,'x-sdk-date':date};
  const requestHash=await sha256(await canonicalRequest('POST',path,'',headers,body));
  const key=await crypto.subtle.importKey('raw',ENCODER.encode(sk),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const signature=hex(await crypto.subtle.sign('HMAC',key,ENCODER.encode('SDK-HMAC-SHA256\n'+date+'\n'+requestHash)));
  headers.authorization='SDK-HMAC-SHA256 Access='+ak+', SignedHeaders=content-type;host;x-sdk-date, Signature='+signature;
  return {url:'https://'+HOST+path,headers,body};
}
export async function handleDevice(req,env={},options={}){
  const now=options.now??Date.now(),expiry=Date.parse(env.NC_DEVICE_EXPIRES_AT||''),u=new URL(req.url);
  const token=req.headers.get('authorization')?.match(/^Bearer ([a-f0-9]{64})$/)?.[1];
  if(u.protocol!=='https:'||u.hostname!=='nicecatch.com.ar'||u.pathname!==DEVICE_PATH||u.search||req.method!=='POST'||
     !Number.isFinite(expiry)||expiry<=now||expiry-now>7*24*60*60*1000||!token||
     !equalHash(await sha256(token),env.NC_DEVICE_SHA256||''))return response({error:'No encontrado'},404);
  if(req.headers.get('content-type')?.split(';')[0].trim()!=='application/json')return response({error:'Se espera JSON'},415);
  let event;try{event=eventFromDevice(await readBounded(req));}catch{}
  if(!event)return response({error:'Evento no permitido'},400);
  if(!env.NC_DEVICE_HU_AK||!env.NC_DEVICE_HU_SK||!env.PANEL_SESSIONS)return response({error:'no_disponible'},503);
  try{
    const accepted=await env.PANEL_SESSIONS.prepare("INSERT INTO device_ingress_rate(device_id,last_ms) VALUES (?,?) ON CONFLICT(device_id) DO UPDATE SET last_ms=excluded.last_ms WHERE device_ingress_rate.last_ms<=? RETURNING device_id").bind(DEVICE_ID,now,now-15000).first();
    if(!accepted)return response({error:'esperá 15 segundos'},429);
    const signed=await signDevice(event,env.NC_DEVICE_HU_AK,env.NC_DEVICE_HU_SK,now);
    const upstream=await (options.fetchImpl??fetch)(signed.url,{method:'POST',headers:signed.headers,body:signed.body,redirect:'error',signal:AbortSignal.timeout(10000)});
    const code=upstream.headers.get('x-func-err-code');
    if(!upstream.ok||(code&&code!=='0')||upstream.headers.get('x-is-func-err')==='true')return response({error:'backend_no_disponible'},502);
    let parsed=await upstream.json();if(typeof parsed.result==='string')parsed=JSON.parse(parsed.result);
    if(parsed.statusCode!==200||parsed.isBase64Encoded!==false||typeof parsed.body!=='string')return response({error:'respuesta_invalida'},502);
    const b=JSON.parse(parsed.body);
    if(b.device_id!==DEVICE_ID||b.type!=='status'||b.stored!==true)return response({error:'respuesta_invalida'},502);
    let panel_synced=false;
    try{
      const confirmed=options.confirmedNow?.()??Date.now();
      await storeConfirmedStatus(env.PANEL_SESSIONS,event.notify_data.body.content.active,now,confirmed);
      panel_synced=true;
    }catch{/* Huawei already accepted; never say it failed or invent a receipt. */}
    return response({ok:true,device_id:DEVICE_ID,type:'status',stored:true,panel_synced});
  }catch{return response({error:'backend_no_disponible'},502);}
}

