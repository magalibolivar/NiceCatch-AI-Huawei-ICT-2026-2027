import {isGuest,guestGrant} from './guest-pilot.mjs';
import {redeem,sessionSubject,revoke} from './private-session/sessions.mjs';
const COOKIE='__Host-nc_panel';
const tokenPattern=/^[A-Za-z0-9_-]{43}$/;
const signPattern=/^[a-f0-9]{64}$/;
const enc=new TextEncoder();
const hex=b=>Array.from(new Uint8Array(b),n=>n.toString(16).padStart(2,'0')).join('');
const keyValid=key=>typeof key==='string'&&/^[a-f0-9]{64}$/.test(key);
async function signature(key,kind,value){
  const k=await crypto.subtle.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  return hex(await crypto.subtle.sign('HMAC',k,enc.encode(kind+':'+value)));
}
export async function seal(key,kind,value){return value+'.'+await signature(key,kind,value);}
async function unseal(key,kind,sealed){
  if(!keyValid(key)||typeof sealed!=='string')return null;
  const parts=sealed.split('.');
  if(parts.length!==2||!tokenPattern.test(parts[0])||!signPattern.test(parts[1]))return null;
  const want=await signature(key,kind,parts[0]);
  let diff=0;for(let i=0;i<64;i++)diff|=want.charCodeAt(i)^parts[1].charCodeAt(i);
  return diff===0?parts[0]:null;
}
const cookie=(value,maxAge)=>COOKIE+'='+value+'; Path=/; Max-Age='+maxAge+'; Secure; HttpOnly; SameSite=Strict';
function getCookie(req){
  const found=(req.headers.get('Cookie')||'').split(';').map(s=>s.trim()).filter(s=>s.startsWith(COOKIE+'='));
  return found.length===1?found[0].slice(COOKIE.length+1):null;
}
export const configured=env=>keyValid(env.PANEL_LOGIN_SIGNING_KEY)&&!!env.PANEL_SESSIONS;
async function allowedSubject(env,subject){
  const db=env.PANEL_SESSIONS;
  if(subject==='synthetic-pilot')return true;
  if(isGuest(subject))return keyValid(env.NC_TELEGRAM_BRIDGE_KEY)&&!!await guestGrant(db,subject);
  return keyValid(env.NC_TELEGRAM_BRIDGE_KEY)&&typeof subject==='string'&&/^telegram-pilot-[a-f0-9]{64}$/.test(subject)&&!!await db.prepare('SELECT device_id FROM telegram_pilot WHERE device_id=? AND owner_ref=?').bind('nicecatch-sim-001',subject).first();
}
export async function getSubject(req,env){
  if(!configured(env)) return null;
  const raw=await unseal(env.PANEL_LOGIN_SIGNING_KEY,'session',getCookie(req));
  const subject=raw?await sessionSubject(env.PANEL_SESSIONS,raw):null;
  return await allowedSubject(env,subject)?subject:null;
}
export async function smallBody(req){
  if(!/^application\/json(?:\s*;|$)/i.test(req.headers.get('Content-Type')||'')) throw new Error('content');
  const n=req.headers.get('Content-Length');
  if(n!==null&&(!/^\d+$/.test(n)||Number(n)>1024))throw new Error('size');
  if(!req.body)throw new Error('body');
  const reader=req.body.getReader(), bytes=new Uint8Array(1024);
  let off=0;
  try{while(true){const {done,value}=await reader.read();if(done)break;
      if(off+value.byteLength>1024){void reader.cancel().catch(()=>{});throw new Error('size');}
      bytes.set(value,off);off+=value.byteLength;}
    const body=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes.subarray(0,off)));
    if(!body||typeof body!=='object'||Array.isArray(body))throw new Error('shape');
    return body;
  }finally{reader.releaseLock();}
}
export async function auth(req,env,json){
  const url=new URL(req.url), route=url.pathname;
  if(req.method!=='POST')return json({error:'metodo'},405);
  if(url.search||req.headers.get('Origin')!==url.origin)return json({error:'origen'},403);
  if(!configured(env))return json({error:'no_disponible'},503);
  let body;try{body=await smallBody(req);}catch{return json({error:'solicitud_invalida'},400);}
  try{
    if(route==='/panel/api/canjear'){
      if(Object.keys(body).length!==1||typeof body.token!=='string')return json({error:'solicitud_invalida'},400);
      // A forged code cannot consume D1 reads/writes. Issuance is deliberately not a public route.
      const raw=await unseal(env.PANEL_LOGIN_SIGNING_KEY,'link',body.token);
      if(!raw)return json({error:'enlace_invalido'},401);
      const r=await redeem(env.PANEL_SESSIONS,raw);
      if(!r||!await allowedSubject(env,r.subject)){
        if(r)await revoke(env.PANEL_SESSIONS,r.session);
        return json({error:'enlace_invalido'},401);
      }
      const signed=await seal(env.PANEL_LOGIN_SIGNING_KEY,'session',r.session);
      return json({ok:true},200,false,{'Set-Cookie':cookie(signed,Math.max(0,r.expiresAt-Math.floor(Date.now()/1000)))});
    }
    if(route==='/panel/api/salir'){
      if(Object.keys(body).length)return json({error:'solicitud_invalida'},400);
      const raw=await unseal(env.PANEL_LOGIN_SIGNING_KEY,'session',getCookie(req));
      if(raw)await revoke(env.PANEL_SESSIONS,raw);
      return json({ok:true},200,false,{'Set-Cookie':cookie('',0)});
    }
    return json({error:'no_encontrado'},404);
  }catch{return json({error:'no_disponible'},503);}
}
export const loginHtml='<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>NiceCatch | Iniciar sesión</title><style>body{margin:0;background:#f5f2f5;color:#302630;font:16px system-ui,sans-serif;min-height:100vh;display:grid;place-items:center}main{width:min(420px,calc(100% - 56px));background:#fff;border-radius:22px;padding:32px;box-shadow:0 12px 40px #42203916}.brand{font-size:27px;color:#752145;letter-spacing:-1.2px}h1{font-size:26px;margin:24px 0 12px}p{line-height:1.6;color:#655761}label{display:block;margin:20px 0 8px;font-weight:600}input{box-sizing:border-box;width:100%;padding:12px;border:1px solid #c6b9c5;border-radius:10px;font:inherit}button{width:100%;margin-top:14px;padding:13px;border:0;border-radius:11px;background:#752145;color:#fff;font:600 17px system-ui;cursor:pointer}a{color:#752145}small{display:block;border-top:1px solid #eee;padding-top:18px;margin-top:20px;color:#655761}</style><main><div class="brand">nice<b>catch</b></div><h1>Ingresá al panel</h1><p>El acceso está protegido. Usá el enlace personal que te entrega el bot de Telegram o un código de prueba del equipo NiceCatch.</p><form id="login"><label for="code">Código de acceso</label><input id="code" autocomplete="off" spellcheck="false" required type="password"><button>Iniciar sesión</button></form><p id="status" role="status"></p><small>Acceso piloto · aún no muestra datos reales del collar.<br><a href="/panel/demo/">Ver demo pública con datos ficticios</a></small></main><script src="/panel/login.js" defer></script></html>';
export const loginJs=`
const code=document.getElementById('code'),status=document.getElementById('status');
async function enter(token){code.value='';status.textContent='Verificando el acceso…';try{const r=await fetch('/panel/api/canjear',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});if(r.ok)location.replace('/panel/');else status.textContent=r.status===503?'El acceso todavía no está disponible.':'El código no es válido o ya fue utilizado.';}catch{status.textContent='No se pudo conectar.';}}
document.getElementById('login').onsubmit=e=>{e.preventDefault();void enter(code.value.trim());};
const fragment=location.hash.slice(1);if(fragment){history.replaceState(null,'','/panel/');void enter(fragment);}
`;