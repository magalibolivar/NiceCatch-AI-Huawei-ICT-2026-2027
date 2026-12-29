import {registerConsent,claimDelivery,finishDelivery} from './alert-recipients.mjs';
import {acceptInvite,guestLogin} from './guest-pilot.mjs';
import {sha256} from './huawei-probe.mjs';
import {issue} from './private-session/sessions.mjs';
import {seal} from './login.mjs';
export const CLAIM_PATH='/panel/device/v1/claim', BRIDGE_PATH='/panel/internal/v1/telegram';
const DEVICE='nicecatch-sim-001', KEY=/^[a-f0-9]{64}$/, CODE=/^nc1_[A-Za-z0-9_-]{22}$/, SUBJECT=/^telegram-pilot-[a-f0-9]{64}$/;
const enc=new TextEncoder();
const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('');
async function mac(key,data){const k=await crypto.subtle.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['sign']);return hex(await crypto.subtle.sign('HMAC',k,enc.encode(data)));}
function eq(a,b){if(!KEY.test(a)||!KEY.test(b))return false;let d=0;for(let i=0;i<64;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
function result(body,status=200){return new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json','Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff'}});}
const denied=()=>result({error:'No encontrado'},404);
function route(req,path){const u=new URL(req.url);return u.origin==='https://nicecatch.com.ar'&&u.pathname===path&&!u.search&&req.method==='POST';}
async function bounded(req){
 const len=req.headers.get('content-length');if(len!==null&&(!/^\d+$/.test(len)||Number(len)>512))throw Error('size');
 if(!req.body) return '';
 const r=req.body.getReader(),b=new Uint8Array(512);let n=0;
 try{while(true){const {done,value}=await r.read();if(done)break;if(n+value.byteLength>512){void r.cancel().catch(()=>{});throw Error('size');}b.set(value,n);n+=value.byteLength;}return new TextDecoder('utf-8',{fatal:true}).decode(b.subarray(0,n));}finally{r.releaseLock();}
}
const dbReady=e=>KEY.test(e.NC_TELEGRAM_BRIDGE_KEY||'')&&KEY.test(e.PANEL_LOGIN_SIGNING_KEY||'')&&e.PANEL_SESSIONS;
export function isTelegramSubject(subject){return typeof subject==='string'&&SUBJECT.test(subject);}
export async function currentOwner(db,subject){
 if(!db||!isTelegramSubject(subject))return false;
 return !!await db.prepare('SELECT device_id FROM telegram_pilot WHERE device_id=? AND owner_ref=?').bind(DEVICE,subject).first();
}
export async function handleClaim(req,e,now=Date.now()){
 const token=req.headers.get('authorization')?.match(/^Bearer ([a-f0-9]{64})$/)?.[1], expiry=Date.parse(e.NC_DEVICE_EXPIRES_AT||'');
 if(!route(req,CLAIM_PATH)||!token||expiry<=now||!Number.isFinite(expiry)||expiry-now>604800000||!eq(await sha256(token),e.NC_DEVICE_SHA256||''))return denied();
 if(!dbReady(e))return result({error:'no_disponible'},503);
 try{
  if(await bounded(req)!=='')return result({error:'solicitud_invalida'},400);
  const t=Math.floor(now/1000),code='nc1_'+btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
  const row=await e.PANEL_SESSIONS.prepare('INSERT INTO telegram_pilot(device_id,claim_hash,claim_expires_at,claim_issued_at) VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET claim_hash=excluded.claim_hash,claim_expires_at=excluded.claim_expires_at,claim_issued_at=excluded.claim_issued_at WHERE owner_ref IS NULL AND claim_issued_at<=? RETURNING device_id').bind(DEVICE,await sha256(code),t+600,t,t-30).first();
  return row?result({ok:true,code,expires_in:600}):result({error:'ya_vinculado_o_espera_30s'},409);
 }catch{return result({error:'no_disponible'},503);}
}
export async function handleTelegram(req,e,now=Date.now()){
 if(!route(req,BRIDGE_PATH)||!dbReady(e))return denied();
 const ts=req.headers.get('x-nc-time')||'',sig=req.headers.get('x-nc-signature')||'',t=Math.floor(now/1000);
 if(!/^\d{10}$/.test(ts)||Math.abs(Number(ts)-t)>60||!KEY.test(sig))return denied();
 let raw,data;try{raw=await bounded(req);if(!eq(await mac(e.NC_TELEGRAM_BRIDGE_KEY,ts+'\n'+raw),sig))return denied();data=JSON.parse(raw);}catch{return denied();}
 if(!data||Array.isArray(data)||typeof data!=='object')return denied();
 // These service-only actions share the existing time-bounded HMAC bridge.
 try{
  if(data.action==='claim_alert'&&Object.keys(data).length===4)return result(await claimDelivery(e.PANEL_SESSIONS,e.NC_TELEGRAM_BRIDGE_KEY,data.batch_id,data.scenario,data.processed_unix,t));
  if(data.action==='finish_alert'&&Object.keys(data).length===3)return result({ok:await finishDelivery(e.PANEL_SESSIONS,data.batch_id,data.sent,t)});
 }catch{return result({error:'no_disponible'},503);}
 if(typeof data.telegram_id!=='string'||!/^[1-9]\d{0,15}$/.test(data.telegram_id))return denied();
 const ref='telegram-pilot-'+await mac(e.NC_TELEGRAM_BRIDGE_KEY,'owner:'+data.telegram_id);
 try{
  if(['consent_on','consent_off'].includes(data.action)&&Object.keys(data).length===2)return result({ok:await registerConsent(e.PANEL_SESSIONS,e.NC_TELEGRAM_BRIDGE_KEY,ref,data.telegram_id,data.action==='consent_on',t)});
  if(data.action==='claim'&&Object.keys(data).length===3&&typeof data.code==='string'&&CODE.test(data.code)){
   const row=await e.PANEL_SESSIONS.prepare('UPDATE telegram_pilot SET owner_ref=?,claim_hash=NULL,claim_expires_at=NULL,claimed_at=? WHERE device_id=? AND owner_ref IS NULL AND claim_hash=? AND claim_expires_at>? RETURNING device_id').bind(ref,t,DEVICE,await sha256(data.code),t).first();
   return result({ok:!!row});
  }
  if(data.action==='accept_invite'&&Object.keys(data).length===3&&typeof data.code==='string'){
   const accepted=await acceptInvite(e.PANEL_SESSIONS,ref,data.code,t);
   return result(accepted?{ok:true,verification:accepted.verification}:{ok:false});
  }
  if(data.action==='login'&&Object.keys(data).length===2){
   if(!await currentOwner(e.PANEL_SESSIONS,ref)){
    const guest=await guestLogin(e.PANEL_SESSIONS,ref,t);
    if(!guest)return result({ok:false,reason:'not_owner'});
    if(guest.wait)return result({ok:false,reason:'wait'});
    const link=await issue(e.PANEL_SESSIONS,guest.subject,t);
    return result({ok:true,role:'guest',url:'https://nicecatch.com.ar/panel/#'+await seal(e.PANEL_LOGIN_SIGNING_KEY,'link',link.link)});
   }
   const row=await e.PANEL_SESSIONS.prepare('UPDATE telegram_pilot SET last_link_at=? WHERE device_id=? AND owner_ref=? AND (last_link_at IS NULL OR last_link_at<=?) RETURNING device_id').bind(t,DEVICE,ref,t-15).first();
   if(!row)return result({ok:false,reason:'wait'});
   const link=await issue(e.PANEL_SESSIONS,ref,t);
   return result({ok:true,url:'https://nicecatch.com.ar/panel/#'+await seal(e.PANEL_LOGIN_SIGNING_KEY,'link',link.link)});
  }
  return denied();
 }catch{return result({error:'no_disponible'},503);}
}
