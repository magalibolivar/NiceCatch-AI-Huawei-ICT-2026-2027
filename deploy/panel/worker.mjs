import {listRecipients,setRecipients} from './alert-recipients.mjs';
import {isGuest,listInvites,changeInvite,readGuestPanel} from './guest-pilot.mjs';
import demoHtml from './dist/panel-demo-html.mjs';
import privateHtml from './dist/panel-private-html.mjs';
import { demoData } from './fixtures.mjs';
import { PROBE_PATH, handleProbe } from './huawei-probe.mjs';
import { DEVICE_PATH, handleDevice } from './device-ingress.mjs';
import {auth,getSubject,loginHtml,loginJs,smallBody} from './login.mjs';
import {CLAIM_PATH,BRIDGE_PATH,handleClaim,handleTelegram,isTelegramSubject} from './telegram-pilot.mjs';
import {DEVICE_STATUS_PATH,readConfirmedStatus} from './device-status.mjs';
import ownerHtml from './dist/panel-owner-html.mjs';
import ownerJs from './dist/panel-owner-js.mjs';
import {SIM_PATH,SIM_READ,handleSimulation,readSimulationReceipts} from './simulation-ingress.mjs';
const hosts=new Set(['nicecatch.com.ar','nicecatch-panel.montiel-matias.workers.dev']);
const baseHeaders={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','X-Robots-Tag':'noindex, nofollow'};
const csp="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
function json(data,status=200,head=false,headers={}){return new Response(head?null:JSON.stringify(data),{status,headers:{...baseHeaders,'Content-Type':'application/json; charset=utf-8',...headers}});}
const page=(html,head)=>new Response(head?null:html,{headers:{...baseHeaders,'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp}});
export default {
  async fetch(request,env={}){
    const url=new URL(request.url),path=url.pathname,head=request.method==='HEAD',read=head||request.method==='GET';
    if(path===PROBE_PATH)return handleProbe(request,env);
    if(!hosts.has(url.hostname)||url.protocol!=='https:')return json({error:'No encontrado'},404,head);
    if(path===DEVICE_PATH)return handleDevice(request,env);
    if(path===SIM_PATH)return handleSimulation(request,env);
    if(path===CLAIM_PATH)return handleClaim(request,env);
    if(path===BRIDGE_PATH)return handleTelegram(request,env);
    if(path==='/panel/api/canjear'||path==='/panel/api/salir')return auth(request,env,json);
    if(path==='/panel/api/collar/contactos-alertas'){
      try{
        const subject=await getSubject(request,env);
        if(!isTelegramSubject(subject))return json({error:'sin_permiso'},subject?403:401,head);
        if(url.search)return json({error:'solicitud_invalida'},400,head);
        if(read){const r=await listRecipients(env.PANEL_SESSIONS,subject);return r?json(r,200,head):json({error:'sin_permiso'},403,head);}
        if(request.method!=='POST')return json({error:'metodo'},405);
        if(request.headers.get('Origin')!==url.origin)return json({error:'origen'},403);
        let body;try{body=await smallBody(request);}catch{return json({error:'solicitud_invalida'},400);}
        const r=await setRecipients(env.PANEL_SESSIONS,subject,body,Math.floor(Date.now()/1000));
        return json(r.body??{error:'solicitud_no_aplicada'},r.status);
      }catch{return json({error:'no_disponible'},503,head);}
    }
    if(path==='/panel/api/collar/invitaciones'){
      try{
        const subject=await getSubject(request,env);
        if(!isTelegramSubject(subject))return json({error:'sin_permiso'},subject?403:401,head);
        if(url.search)return json({error:'solicitud_invalida'},400,head);
        const now=Math.floor(Date.now()/1000);
        if(read){const r=await listInvites(env.PANEL_SESSIONS,subject,now);return r?json(r,200,head):json({error:'sin_permiso'},403,head);}
        if(request.method!=='POST')return json({error:'metodo'},405);
        if(request.headers.get('Origin')!==url.origin)return json({error:'origen'},403);
        let body;try{body=await smallBody(request);}catch{return json({error:'solicitud_invalida'},400);}
        const r=await changeInvite(env.PANEL_SESSIONS,subject,body,now);
        return json(r.body??{error:'solicitud_no_aplicada'},r.status);
      }catch{return json({error:'no_disponible'},503,head);}
    }
    if(!read)return json({error:'Solo lectura'},405);
    if(path==='/'||path==='/panel')return new Response(null,{status:302,headers:{...baseHeaders,Location:'/panel/'}});
    if(path==='/panel/demo')return new Response(null,{status:302,headers:{...baseHeaders,Location:'/panel/demo/'}});
    if(path==='/panel/demo/')return page(demoHtml,head);
    if(path.startsWith('/panel/demo/api/')){
      const d=demoData(path.slice('/panel/demo/api/'.length),url.searchParams.get('periodo'));
      return d===null?json({error:'No disponible en demo'},404,head):json(d,200,head);
    }
    if(path==='/panel/login.js')return new Response(head?null:loginJs,{headers:{...baseHeaders,'Content-Type':'application/javascript; charset=utf-8'}});
    if(path==='/panel/owner.js')return new Response(head?null:ownerJs,{headers:{...baseHeaders,'Content-Type':'application/javascript; charset=utf-8'}});
    if(path==='/panel/entrar')return page(loginHtml,head);
    if(path==='/panel/') {
      try{const subject=await getSubject(request,env);return page(isTelegramSubject(subject)?ownerHtml:isGuest(subject)?ownerHtml.replace('<body>','<body data-mode="guest">'):subject==='synthetic-pilot'?privateHtml:loginHtml,head);}
      catch{return page(loginHtml,head);}
    }
    if(path.startsWith('/panel/api/')){
      try{
        const subject=await getSubject(request,env);
        if(path==='/panel/api/collar/invitado'){
          if(!isGuest(subject))return json({error:'sin_permiso'},subject?403:401,head);
          if(url.search)return json({error:'solicitud_invalida'},400,head);
          const data=await readGuestPanel(env.PANEL_SESSIONS,subject);
          return data?json(data,200,head):json({error:'sin_permiso'},403,head);
        }
        if(path===SIM_READ){
          if(!isTelegramSubject(subject))return json({error:'sin_permiso'},subject?403:401,head);
          if(url.search)return json({error:'solicitud_invalida'},400,head);
          const d=await readSimulationReceipts(env.PANEL_SESSIONS,subject);
          return d?json(d,200,head):json({error:'sin_permiso'},403,head);
        }
        if(path===DEVICE_STATUS_PATH){
          if(!isTelegramSubject(subject))return json({error:'sin_permiso'},subject?403:401,head);
          if(url.search)return json({error:'solicitud_invalida'},400,head);
          const status=await readConfirmedStatus(env.PANEL_SESSIONS,subject);
          return status?json(status,200,head):json({error:'sin_permiso'},403,head);
        }
        if(isTelegramSubject(subject))return path==='/panel/api/yo'?json({device_id:'nicecatch-sim-001',role:'titular',virtual:true},200,head):json({error:'datos_aun_no_integrados'},404,head);
        if(isGuest(subject))return json({error:'sin_permiso'},403,head);
        if(subject!=='synthetic-pilot')return json({error:'sin_sesion'},401,head);
        const d=demoData(path.slice('/panel/api/'.length),url.searchParams.get('periodo'));
        return d===null?json({error:'No disponible en prueba'},404,head):json(d,200,head);
      }catch{return json({error:'no_disponible'},503,head);}
    }
    return json({error:'No encontrado'},404,head);
  }
};