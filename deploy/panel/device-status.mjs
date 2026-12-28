export const DEVICE_STATUS_PATH='/panel/api/collar/estado';
const DEVICE='nicecatch-sim-001';
const SUBJECT=/^telegram-pilot-[a-f0-9]{64}$/;
export async function storeConfirmedStatus(db,active,sentMs,confirmedMs){
  if(typeof active!=='boolean'||!Number.isSafeInteger(sentMs)||!Number.isSafeInteger(confirmedMs)||sentMs<=0||confirmedMs<sentMs)throw Error('invalid receipt');
  await db.prepare('INSERT INTO device_status_receipt(device_id,active,sent_ms,confirmed_ms) VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET active=excluded.active,sent_ms=excluded.sent_ms,confirmed_ms=excluded.confirmed_ms WHERE excluded.sent_ms>device_status_receipt.sent_ms')
    .bind(DEVICE,active?1:0,sentMs,confirmedMs).run();
}
export async function readConfirmedStatus(db,subject,now=Date.now()){
  if(typeof subject!=='string'||!SUBJECT.test(subject))return null;
  // Check the current owner again inside the query that accesses telemetry.
  const row=await db.prepare('SELECT p.device_id,r.active,r.sent_ms,r.confirmed_ms FROM telegram_pilot p LEFT JOIN device_status_receipt r ON r.device_id=p.device_id WHERE p.device_id=? AND p.owner_ref=?')
    .bind(DEVICE,subject).first();
  if(!row)return null;
  const data={device_id:DEVICE,virtual:true,source:'huawei_functiongraph_ack',live_connection_verified:false,status:null};
  if(row.confirmed_ms===null)return data;
  if(![0,1].includes(row.active)||!Number.isSafeInteger(row.sent_ms)||!Number.isSafeInteger(row.confirmed_ms)||row.confirmed_ms<row.sent_ms)throw Error('invalid receipt');
  data.status={active:row.active===1,received_at:new Date(row.sent_ms).toISOString(),huawei_confirmed_at:new Date(row.confirmed_ms).toISOString(),age_seconds:Math.max(0,Math.floor((now-row.confirmed_ms)/1000))};
  return data;
}

export const ownerHtml='<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NiceCatch | Mi collar</title><style>body{font:16px system-ui;background:#f5f2f5;color:#302630;margin:0;padding:24px}main{max-width:720px;margin:32px auto;background:white;border-radius:24px;padding:clamp(22px,5vw,36px);box-shadow:0 8px 32px #42203912}.brand{font-size:26px;color:#752145;letter-spacing:-1px;font-weight:750}h1{margin:24px 0 6px;font-size:28px}p{line-height:1.55}.muted{color:#72646f;font-size:14px}.badge{display:inline-block;color:#752145;background:#f4e7ec;border-radius:40px;padding:6px 12px;font-size:13px;font-weight:650}.card{background:#f9f7f8;border:1px solid #eddfe5;border-radius:18px;padding:20px;margin:22px 0}.label{color:#72646f;font-size:13px;margin:0 0 6px}.metric{font-size:25px;font-weight:700;margin:0 0 14px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:18px}.stamp{font-size:16px;font-weight:600}button{padding:12px 16px;border:0;background:#752145;color:white;border-radius:10px;cursor:pointer;font:600 15px system-ui}button.secondary{background:#f0e7ec;color:#752145}button:disabled{opacity:.6}a{color:#752145}footer{display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;border-top:1px solid #eddfe5;padding-top:20px}</style><main><div class="brand">nicecatch</div><h1>Mi collar virtual</h1><span class="badge">Titular verificado por Telegram</span><p class="muted">nicecatch-sim-001 &middot; simulador en PC, no dispositivo físico</p><section class="card" aria-labelledby="title-status"><div class="label" id="title-status">Último estado confirmado por Huawei</div><p class="metric" id="state" role="status">Consultando...</p><div class="grid"><div><div class="label">Recepción en Cloudflare</div><div id="received" class="stamp">—</div></div><div><div class="label">Confirmación de Huawei</div><div id="confirmed" class="stamp">—</div></div></div><p id="freshness" class="muted"></p><button id="refresh" type="button">Actualizar estado</button></section><p class="muted">Los datos corresponden a envíos del simulador que Huawei confirmó haber almacenado. No prueban conexión continua; las simulaciones de actividad, caídas y SOS aparecen abajo como pruebas aisladas. La demo contiene datos ficticios.</p><section class="card"><h2>Simulaciones recibidas</h2><p class="muted">Escenarios procesados por Huawei; las alertas son de prueba y no se envían por Telegram.</p><div id="events" role="status">Consultando...</div></section><footer><a href="/panel/demo/">Ver demo pública</a><button class="secondary" id="signout" type="button">Cerrar sesión</button></footer></main><script src="/panel/owner.js" defer></script></html>';

export const ownerJs=String.raw`
const state=document.getElementById('state'), received=document.getElementById('received'), confirmed=document.getElementById('confirmed'), freshness=document.getElementById('freshness'), refresh=document.getElementById('refresh');
const fmt=new Intl.DateTimeFormat('es-AR',{dateStyle:'short',timeStyle:'medium',timeZone:'America/Argentina/Buenos_Aires'});
function reset(t){state.textContent=t;received.textContent='—';confirmed.textContent='—';freshness.textContent='';}
async function load(){
  refresh.disabled=true;reset('Consultando...');
  try{
    const r=await fetch('/panel/api/collar/estado',{credentials:'same-origin',cache:'no-store'});
    if(r.status===401||r.status===403){location.replace('/panel/');return;}
    if(!r.ok)throw Error('http');
    const data=await r.json();
    if(!data.status){reset('Todavía sin recepción confirmada');freshness.textContent='Enviá un estado desde el simulador y actualizá.';return;}
    const s=data.status;
    state.textContent=s.active?'Activo (estado informado)':'Inactivo (estado informado)';
    received.textContent=fmt.format(new Date(s.received_at));
    confirmed.textContent=fmt.format(new Date(s.huawei_confirmed_at));
    const sec=s.age_seconds;
    freshness.textContent='Última confirmación hace '+(sec<60?sec+' s':sec<3600?Math.floor(sec/60)+' min':Math.floor(sec/3600)+' h')+' · hora de Argentina · no es un indicador de conexión en vivo.';
  }catch{reset('No se pudo consultar el estado');freshness.textContent='Intentá actualizar de nuevo.';}
  finally{refresh.disabled=false;}
}
async function loadEvents(){
  const box=document.getElementById('events');box.textContent='Consultando...';
  try{
    const r=await fetch('/panel/api/collar/simulaciones',{credentials:'same-origin',cache:'no-store'});
    if(r.status===401||r.status===403){location.replace('/panel/');return;}
    if(!r.ok)throw Error('http');
    const d=await r.json();box.textContent='';
    if(!d.events.length){box.textContent='Todavía no hay simulaciones confirmadas.';return;}
    const names={inicio:'Inicio del collar',caminar:'Caminata',reposo:'Reposo',noche:'Acostado',caida:'Caída simulada',sos:'SOS simulado',solo_ia:'Impacto / solo IA',enlace:'Enlace simulado',estado:'Estado'};
    for(const e of d.events){
      const p=document.createElement('p'),title=document.createElement('strong');title.textContent=names[e.scenario]||'Simulación';p.append(title);
      const parts=[fmt.format(new Date(e.received_at)),e.message_count+' mensajes'];
      if(e.metrics)parts.push(e.metrics.minutes+' min de datos',e.metrics.steps+' pasos',e.metrics.active_minutes+' min activos');
      if(e.decision)parts.push('IA: '+e.decision.action+(e.decision.probability===null?'':' ('+Math.round(100*e.decision.probability)+'%)'));
      if(e.paired!==null)parts.push(e.paired?'enlace recuperado':'enlace cortado');
      if(e.simulated_incidents)parts.push(e.simulated_incidents+' incidente(s) de prueba');
      p.append(document.createElement('br'),document.createTextNode(parts.join(' · ')));box.append(p);
    }
  }catch{box.textContent='No se pudieron consultar las simulaciones.';}
}
refresh.onclick=()=>{void load();void loadEvents();};void load();void loadEvents();
document.getElementById('signout').onclick=async()=>{const r=await fetch('/panel/api/salir',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'});if(r.ok)location.replace('/panel/');};
`;
