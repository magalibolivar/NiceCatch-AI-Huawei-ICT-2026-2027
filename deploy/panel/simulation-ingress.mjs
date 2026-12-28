import {sha256} from './huawei-probe.mjs';
import {signDevice} from './device-ingress.mjs';
import {storeConfirmedStatus} from './device-status.mjs';
export const SIM_PATH='/panel/device/v1/simulation', SIM_READ='/panel/api/collar/simulaciones';
const DEVICE='nicecatch-sim-001', KEY=/^[a-f0-9]{64}$/, ID=/^[a-f0-9]{32}$/, OWNER=/^telegram-pilot-[a-f0-9]{64}$/;
const shapes={inicio:['link','status'],caminar:['activity'],reposo:['activity'],noche:['activity'],caida:['link','status','free_fall_suspected','impact_detected','fall_confirmed','window'],sos:['sos','sos','sos'],solo_ia:['impact_detected','false_alarm_not_still','window'],enlace:['link'],estado:['status']};
const events={free_fall_suspected:'free_fall',impact_detected:'impact_confirm',fall_confirmed:'fall_confirmed',false_alarm_not_still:'idle',sos:'idle'};
const int=(x,l=0,h=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(x)&&x>=l&&x<=h;
const num=(x,l,h)=>Number.isFinite(x)&&x>=l&&x<=h;
const exact=(o,k)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===k.length&&k.every(x=>Object.hasOwn(o,x));
function valid(m){
 if(!m||typeof m!=='object')return false;
 if(m.type==='status')return exact(m,['type','active'])&&typeof m.active==='boolean';
 if(m.type==='link')return exact(m,['type','paired'])&&typeof m.paired==='boolean';
 if(m.type==='activity')return exact(m,['type','seq','rx_unix','min'])&&int(m.seq)&&int(m.rx_unix,1,4102444800)&&Array.isArray(m.min)&&m.min.length===15&&m.min.every(row=>Array.isArray(row)&&row.length===8&&row.every((v,i)=>int(v,0,[65535,600,60,3,60,60,65535,60][i])));
 if(m.type==='event')return exact(m,['type','event','state','ts_ms','svm_g','peak_impact_svm_g','peak_gyro_dps','tilt_change_deg'])&&typeof m.event==='string'&&Object.hasOwn(events,m.event)&&m.state===events[m.event]&&int(m.ts_ms)&&num(m.svm_g,0,100)&&num(m.peak_impact_svm_g,0,100)&&num(m.peak_gyro_dps,0,10000)&&num(m.tilt_change_deg,0,360);
 if(m.type==='window')return exact(m,['type','id','impact_ts_ms','outcome','hz','pre','n','accel_lsb_per_g','gyro_lsb_per_dps','data'])&&int(m.id)&&int(m.impact_ts_ms)&&['fall_confirmed','false_alarm_not_still'].includes(m.outcome)&&m.hz===100&&m.pre===150&&m.n===400&&m.accel_lsb_per_g===4096&&m.gyro_lsb_per_dps===65.5&&typeof m.data==='string'&&/^[A-Za-z0-9+/]{6400}$/.test(m.data);
 return false;
}
export function validBatch(b){
 if(!exact(b,['device_id','batch_id','scenario','messages'])||b.device_id!==DEVICE||typeof b.batch_id!=='string'||!ID.test(b.batch_id)||typeof b.scenario!=='string'||!Object.hasOwn(shapes,b.scenario)||!Array.isArray(b.messages)||b.messages.length!==shapes[b.scenario].length||!b.messages.every(valid))return false;
 if(b.messages.some((m,i)=>(m.type==='event'?m.event:m.type)!==shapes[b.scenario][i]))return false;
 if(b.scenario==='sos'&&b.messages.some(m=>Object.keys(m).some(k=>m[k]!==b.messages[0][k])))return false;
 if(b.scenario==='caida'||b.scenario==='solo_ia')return b.messages.at(-1).outcome===(b.scenario==='caida'?'fall_confirmed':'false_alarm_not_still');
 return true;
}
function response(body,status=200){return new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}});}
function equal(a,b){if(!KEY.test(a)||!KEY.test(b))return false;let d=0;for(let i=0;i<64;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
async function bounded(req){
 const len=req.headers.get('content-length');if(len!==null&&(!/^\d+$/.test(len)||Number(len)>12288))throw Error('size');
 if(!req.body)throw Error('body');
 const r=req.body.getReader(),bytes=new Uint8Array(12288);let n=0;
 try{while(true){const {done,value}=await r.read();if(done)break;if(n+value.byteLength>bytes.length){void r.cancel().catch(()=>{});throw Error('size');}bytes.set(value,n);n+=value.byteLength;}return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes.subarray(0,n)));}finally{r.releaseLock();}
}
function checkedReceipt(r,b){
 if(!exact(r,['ok','stored','virtual','device_id','batch_id','scenario','message_count','simulated_incidents','simulated_notifications','external_notifications','metrics','decision','paired','active','processed_unix']))return false;
 if(r.ok!==true||r.stored!==true||r.virtual!==true||r.device_id!==DEVICE||r.batch_id!==b.batch_id||r.scenario!==b.scenario||r.message_count!==b.messages.length||!int(r.simulated_incidents,0,6)||!int(r.simulated_notifications,0,12)||r.external_notifications!==0||!int(r.processed_unix,1,4102444800))return false;
 if(r.metrics!==null&&(!exact(r.metrics,['minutes','steps','active_minutes','lying_minutes','simulated_end_unix'])||!int(r.metrics.minutes,0,15)||!int(r.metrics.steps,0,9000)||!int(r.metrics.active_minutes,0,15)||!int(r.metrics.lying_minutes,0,15)||!int(r.metrics.simulated_end_unix,1,4102444800)))return false;
 if(r.decision!==null&&(!exact(r.decision,['action','level','probability'])||!['alert','alert_collar','alert_ai','alert_unverified','no_alert'].includes(r.decision.action)||!['urgent','check','none'].includes(r.decision.level)||(r.decision.probability!==null&&!num(r.decision.probability,0,1))))return false;
 return [r.paired,r.active].every(x=>x===null||typeof x==='boolean');
}
export async function handleSimulation(req,env={},options={}){
 const now=options.now??Date.now(),expiry=Date.parse(env.NC_DEVICE_EXPIRES_AT||''),u=new URL(req.url);
 const token=req.headers.get('authorization')?.match(/^Bearer ([a-f0-9]{64})$/)?.[1];
 if(u.origin!=='https://nicecatch.com.ar'||u.pathname!==SIM_PATH||u.search||req.method!=='POST'||!Number.isFinite(expiry)||expiry<=now||expiry-now>604800000||!token||!equal(await sha256(token),env.NC_DEVICE_SHA256||''))return response({error:'No encontrado'},404);
 if(!env.NC_DEVICE_HU_AK||!env.NC_DEVICE_HU_SK||!env.PANEL_SESSIONS)return response({error:'no_disponible'},503);
 if(req.headers.get('content-type')?.split(';')[0].trim()!=='application/json')return response({error:'JSON requerido'},415);
 let b;try{b=await bounded(req);}catch{return response({error:'lote_invalido'},400);}
 if(!validBatch(b))return response({error:'lote_invalido'},400);
 const hash=await sha256(JSON.stringify(b)), db=env.PANEL_SESSIONS;
 try{
  const prior=await db.prepare('SELECT payload_hash,receipt FROM simulation_receipts WHERE batch_id=? AND device_id=?').bind(b.batch_id,DEVICE).first();
  if(prior){if(!equal(hash,prior.payload_hash))return response({error:'lote_conflicto'},409);return response({...JSON.parse(prior.receipt),already_received:true});}
  const day=Math.floor(now/86400000);
  const accepted=await db.prepare('INSERT INTO simulation_rate(device_id,last_ms,day,count) VALUES(?,?,?,1) ON CONFLICT(device_id) DO UPDATE SET last_ms=excluded.last_ms,day=excluded.day,count=CASE WHEN simulation_rate.day=excluded.day THEN simulation_rate.count+1 ELSE 1 END WHERE simulation_rate.last_ms<=? AND (simulation_rate.day<>excluded.day OR simulation_rate.count<120) RETURNING device_id').bind(DEVICE,now,day,now-2000).first();
  if(!accepted)return response({error:'limite_simulacion'},429);
  const signed=await signDevice({accion:'nicecatch_virtual_batch_v1',batch:b},env.NC_DEVICE_HU_AK,env.NC_DEVICE_HU_SK,now);
  const up=await (options.fetchImpl??fetch)(signed.url,{method:'POST',headers:signed.headers,body:signed.body,redirect:'error',signal:AbortSignal.timeout(20000)});
  if(!up.ok||(up.headers.get('x-func-err-code')&&up.headers.get('x-func-err-code')!=='0')||up.headers.get('x-is-func-err')==='true')return response({error:'huawei_no_disponible'},502);
  let p=await up.json();if(typeof p.result==='string')p=JSON.parse(p.result);
  if(p.statusCode!==200||p.isBase64Encoded!==false||typeof p.body!=='string')return response({error:'huawei_no_confirmo'},502);
  const r=JSON.parse(p.body);if(!checkedReceipt(r,b))return response({error:'respuesta_invalida'},502);
  const received=options.confirmedNow?.()??Date.now();
  await db.prepare('INSERT INTO simulation_receipts(batch_id,device_id,payload_hash,received_ms,receipt) VALUES(?,?,?,?,?) ON CONFLICT(batch_id) DO NOTHING').bind(b.batch_id,DEVICE,hash,received,JSON.stringify(r)).run();
  if(r.active!==null)await storeConfirmedStatus(db,r.active,now,received);
  return response(r);
 }catch{return response({error:'no_disponible'},502);}
}
export async function readSimulationReceipts(db,subject){
 if(typeof subject!=='string'||!OWNER.test(subject))return null;
 const owner=await db.prepare('SELECT device_id FROM telegram_pilot WHERE device_id=? AND owner_ref=?').bind(DEVICE,subject).first();
 if(!owner)return null;
 const rows=await db.prepare('SELECT r.received_ms,r.receipt FROM simulation_receipts r JOIN telegram_pilot p ON p.device_id=r.device_id WHERE p.device_id=? AND p.owner_ref=? ORDER BY r.received_ms DESC LIMIT 20').bind(DEVICE,subject).all();
 return {device_id:DEVICE,virtual:true,events:rows.results.map(row=>({received_at:new Date(row.received_ms).toISOString(),...JSON.parse(row.receipt)}))};
}
