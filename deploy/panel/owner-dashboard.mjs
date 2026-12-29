// Authenticated virtual-collar view. Reuses the demo's design tokens, not its data.
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=new Intl.NumberFormat('es-AR');
const fmt=new Intl.DateTimeFormat('es-AR',{dateStyle:'short',timeStyle:'short',timeZone:'America/Argentina/Buenos_Aires'});
const simTime=new Intl.DateTimeFormat('es-AR',{hour:'2-digit',minute:'2-digit',timeZone:'America/Argentina/Buenos_Aires'});
const date=t=>t?fmt.format(new Date(t)):'Sin datos';
const names={inicio:'Inicio del collar',estado:'Estado informado',enlace:'Enlace simulado',caminar:'Caminata',reposo:'Reposo',noche:'Acostado',caida:'Caída simulada',sos:'SOS simulado',solo_ia:'Impacto / solo IA'};
const paths={inicio:'M3 11l9-7 9 7M5 10v10h5v-6h4v6h5V10',alertas:'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0',actividad:'M3 12h4l3-7 4 14 3-7h4',noches:'M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z',recordatorios:'M8 3v4M16 3v4M4 9h16M5 5h14v15H5z',permisos:'M16 20v-1a4 4 0 0 0-8 0v1M12 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM21 20v-1a3 3 0 0 0-2.5-2.9',sesiones:'M6 11h12v10H6zM8 11V8a4 4 0 0 1 8 0v3',mas:'M5 12h.01M12 12h.01M19 12h.01'};
const ico=k=>'<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[k]+'"></path></svg>';
const SECC=[['inicio','Inicio'],['alertas','Alertas'],['actividad','Actividad'],['noches','Noches'],['recordatorios','Recordatorios'],['permisos','Personas y permisos'],['sesiones','Sesiones']];
const title=e=>names[e.scenario]||'Simulación';
const decision=e=>e.decision?({alert:'Reglas + IA',alert_collar:'Detección del collar',alert_ai:'Detección por IA',alert_unverified:'Sin verificar',no_alert:'No generó incidente'}[e.decision.action]||'Resultado IA')+(e.decision.probability==null?'':' · '+num.format(Math.round(e.decision.probability*1000)/10)+'% de probabilidad del modelo'):'';
export function aggregate(events){
  const metrics=events.filter(e=>e.metrics);
  const sum=k=>metrics.reduce((n,e)=>n+e.metrics[k],0);
  return {samples:metrics.length,steps:sum('steps'),minutes:sum('minutes'),active:sum('active_minutes'),lying:sum('lying_minutes'),incidents:events.reduce((n,e)=>n+e.simulated_incidents,0),messages:events.reduce((n,e)=>n+e.message_count,0)};
}
function kpi(label,value,sub){return '<div class="kpi"><span class="muted">'+esc(label)+'</span><span class="v">'+esc(value)+'</span><span class="muted">'+esc(sub)+'</span></div>'}
function metricsCards(a){return '<div class="grid">'+kpi('Pasos (estimados)',a.samples?num.format(a.steps):'—','En los lotes recientes')+kpi('Actividad',a.samples?a.active+' min':'—',a.samples?a.minutes+' min de datos simulados':'Sin datos')+kpi('Postura acostada',a.samples?a.lying+' min':'—','No mide sueño')+kpi('Incidentes simulados',a.incidents,'Consultar entrega de prueba en permisos')+'</div>'}
function eventRows(events){
  if(!events.length)return '<p class="muted">Todavía no hay envíos confirmados.</p>';
  return events.map(e=>'<div class="sw event"><span><b>'+esc(title(e))+'</b><br><span class="muted">'+esc(date(e.received_at))+' · '+e.message_count+' mensaje(s)'+(e.metrics?' · '+num.format(e.metrics.steps)+' pasos · '+e.metrics.minutes+' min':'')+(e.paired===null?'':e.paired?' · enlace recuperado':' · enlace cortado')+(e.active===null?'':e.active?' · activo informado':' · inactivo informado')+'</span></span>'+(e.simulated_incidents?'<span class="chip" style="background:var(--rojof);color:var(--rojo)">'+e.simulated_incidents+' prueba</span>':'')+'</div>').join('');
}
function statsNotice(events){return '<p class="muted">Resumen de los últimos '+events.length+' envíos confirmados (máximo 20). Son intervalos sintéticos; no representan el total diario ni un seguimiento clínico.</p>'}
export function renderView(view,events,status){
  const a=aggregate(events);
  if(view==='inicio'){
    const link=events.find(e=>typeof e.paired==='boolean');
    const stat=status?.status;
    const label=stat?(stat.active?'Activo informado':'Inactivo informado'):'Sin estado confirmado';
    return '<div><h1>Mi collar virtual</h1><p class="muted" style="margin:0">Titular verificado por Telegram · nicecatch-sim-001</p></div>'
      +'<section class="estado" style="background:var(--azul);color:var(--azult)"><b>'+esc(label)+'</b><span>Última confirmación de Huawei: '+esc(date(stat?.huawei_confirmed_at))+'</span><span>'+(!link?'Sin evento de enlace':link.paired?'Último enlace simulado: recuperado':'Último enlace simulado: cortado')+'. No verifica conexión continua.</span></section>'
      +metricsCards(a)+'<div class="dos"><section class="card"><h2>Simulaciones recibidas</h2>'+eventRows(events.slice(0,6))+'<button class="btn2" data-view="actividad">Ver actividad</button></section><section class="card"><h2>Incidentes de prueba</h2>'+eventRows(events.filter(e=>e.simulated_incidents).slice(0,4))+'<button class="btn2" data-view="alertas">Ver alertas simuladas</button></section></div>'
      +statsNotice(events);
  }
  if(view==='alertas'){
    const incidents=events.filter(e=>e.simulated_incidents);
    return '<h1>Alertas</h1><div class="aviso" style="background:var(--rosa);color:var(--oscuro)"><b>Solo simulaciones.</b> No son emergencias reales. Si activaste avisos de prueba, consultá su resultado en Personas y permisos.</div>'+
      (incidents.length?incidents.map(e=>'<section class="card"><div class="fila"><span class="ico" style="background:var(--rojof);color:var(--rojo)">'+ico('alertas')+'</span><div><b>'+esc(title(e))+'</b><div class="muted">'+esc(date(e.received_at))+'</div></div><span class="chip" style="background:var(--rosa);color:var(--bordo);margin-left:auto">Prueba confirmada</span></div><div class="grid">'+kpi('Incidentes',e.simulated_incidents,'Procesados por Huawei')+kpi('Mensajes',e.message_count,'Del simulador')+'</div>'+(e.decision?'<div class="aviso" style="background:var(--azul)">'+esc(decision(e))+'</div>':'')+'<p class="muted" style="margin:0">No corresponde atender ni resolver esta prueba. Consultá la entrega de Telegram en Personas y permisos.</p></section>').join(''):'<section class="card">Todavía no hay incidentes de prueba confirmados.</section>');
  }
  if(view==='actividad'){
    const samples=events.filter(e=>e.metrics).slice().reverse();
    const max=Math.max(1,...samples.map(e=>e.metrics.steps));
    return '<h1>Actividad</h1>'+metricsCards(a)+'<section class="card"><h2>Pasos por intervalo simulado</h2>'+(samples.length?'<div class="owner-bars" role="list">'+samples.map(e=>'<div class="owner-bar-row" role="listitem"><span>'+esc(title(e))+'<br><small class="muted">'+esc(simTime.format(new Date(e.metrics.simulated_end_unix*1000)))+'</small></span><span class="owner-track"><span style="width:'+Math.max(0,100*e.metrics.steps/max)+'%"></span></span><b>'+num.format(e.metrics.steps)+'</b></div>').join('')+'</div>':'<p class="muted">Enviá una caminata, reposo o postura acostada desde el simulador.</p>')+'</section><section class="card"><h2>Historial de los últimos envíos</h2>'+eventRows(events)+'</section>'+statsNotice(events);
  }
  if(view==='noches'){
    const m=events.filter(e=>e.metrics&&e.metrics.lying_minutes>0);
    return '<h1>Noches (estimadas por movimiento)</h1><div class="aviso" style="background:var(--azul);color:var(--azult)"><b>No mide sueño.</b> Solo se muestran los minutos de postura acostada que confirmó Huawei; no hay noches completas ni hora de acostarse real.</div><section class="card"><h2>Postura acostada</h2><span style="font-size:30px;font-weight:800;color:var(--bordo)">'+(m.length?a.lying+' min':'Sin datos')+'</span>'+m.map(e=>'<div class="sw"><span>'+esc(title(e))+'<br><small class="muted">'+esc(date(e.received_at))+'</small></span><b>'+e.metrics.lying_minutes+' min</b></div>').join('')+'</section>'+statsNotice(events);
  }
  if(view==='permisos')return '<h1>Personas y permisos</h1><section class="card"><h2>Contactos de alertas</h2><p>Para aceptar avisos de prueba, cada persona debe escribir <b>/activar_alertas</b> en el chat privado del bot. Podés elegir a quién avisar y ordenar la lista. En este collar virtual solo se envían avisos marcados SIMULACIÓN al primer contacto activo; no hay escalamiento todavía.</p><div class="fila"><a href="https://t.me/nicecatch_alertas_bot" target="_blank" rel="noopener">Abrir bot</a><button class="btn2" id="contacts-refresh">Actualizar contactos</button></div><div id="contacts-list" role="status">Consultando.</div><p id="contacts-message" role="status"></p><button class="btn" id="contacts-save" disabled>Guardar orden y activar avisos de prueba</button></section><section class="card"><b>Invitar a alguien al panel virtual</b><p class="muted">Los permisos son solo de lectura. No agregan a nadie a los avisos de emergencia de Telegram.</p><form id="invite-form" style="display:grid;gap:10px"><label>Nombre para identificar a la persona<br><input name="label" maxlength="40" required placeholder="Ej. Amigo de prueba" style="padding:10px; width:100%; border:1px solid var(--borde);border-radius:8px"></label><label>Qué puede ver<br><select name="scope" style="padding:10px;width:100%;border:1px solid var(--borde);border-radius:8px">'+scopeOptions('activity')+'</select></label><button class="btn">Crear invitación (15 min)</button></form><div id="invite-message" role="status" style="overflow-wrap:anywhere"></div></section><div class="fila" style="justify-content:space-between"><h2>Invitaciones y accesos</h2><button class="btn2" id="invite-refresh">Actualizar lista</button></div><div id="invite-list" style="display:grid;gap:12px">Consultando…</div>';
  if(view==='recordatorios')return '<h1>Recordatorios</h1><section class="card"><b>Integración pendiente</b><span class="muted">El simulador no envía recordatorios. No se muestran recordatorios ficticios como datos reales.</span></section>';
  return '<h1>Sesiones</h1><section class="card"><b>Sesión de titular activa</b><span class="muted">Ingresa desde el bot de Telegram. Todavía no está integrada la administración de otras sesiones.</span><button class="btn2" id="signout-view">Cerrar esta sesión</button></section>';
}
if(typeof document!=='undefined'&&document.body.dataset.mode!=='guest'){
 let events=[],status=null,view=SECC.some(x=>x[0]===location.hash.slice(1))?location.hash.slice(1):'inicio',loaded=false,loading=false,error=false;
 const root=document.getElementById('raiz');
 const nav=()=>SECC.map(([k,n])=>'<button class="nav-b" data-view="'+k+'" '+(view===k?'aria-current="page"':'')+'>'+ico(k)+esc(n)+'</button>').join('');
 const mobile=()=>SECC.slice(0,4).map(([k,n])=>'<button class="tab" data-view="'+k+'" '+(view===k?'aria-current="page"':'')+'>'+ico(k)+esc(n)+'</button>').join('')+'<button class="tab" data-view="mas" '+(SECC.slice(4).some(x=>x[0]===view)?'aria-current="page"':'')+'>'+ico('mas')+'Más</button>';
 function render(){
   root.innerHTML='<div class="app"><aside class="side"><span class="marca">nice<b>catch</b></span><nav aria-label="Secciones">'+nav()+'</nav><div class="muted" style="margin-top:auto">Titular verificado por Telegram<br><a href="/panel/demo/">Ver demo con datos ficticios</a><br><button id="signout" class="btn2" style="margin-top:10px;width:100%">Cerrar sesión</button></div></aside><div class="main"><header class="top"><span class="marca">nice<b>catch</b></span><span class="chip" style="background:var(--rosa);color:var(--bordo)">Collar virtual</span></header><main id="vista" tabindex="-1"><div class="fila" style="justify-content:space-between"><span class="muted">Datos sintéticos confirmados por Huawei</span><button id="refresh" class="btn2" '+(loading?'disabled':'')+'>'+ (loading?'Actualizando…':'Actualizar')+'</button></div>'+(error?'<div class="aviso" role="status" style="background:var(--rojof)">No se pudieron consultar los datos. Intentá actualizar.</div>':loaded?(view==='mas'?'<h1>Más</h1><section class="card">'+SECC.slice(4).map(([k,n])=>'<button class="nav-b" data-view="'+k+'">'+ico(k)+esc(n)+'</button>').join('')+'<a href="/panel/demo/">Ver demo ficticia</a></section>':renderView(view,events,status)):'<div class="card" role="status">Consultando los datos de Huawei…</div>')+'</main><nav class="tabs" aria-label="Secciones">'+mobile()+'</nav></div></div>';
   root.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;history.replaceState(null,'','#'+view);render();document.getElementById('vista').focus();});
   document.getElementById('refresh').onclick=load;
   if(view==='permisos'&&loaded&&!error){void invitationUI();void recipientsUI();}
   for(const id of ['signout','signout-view']){const el=document.getElementById(id);if(el)el.onclick=async()=>{try{const r=await fetch('/panel/api/salir',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'});if(!r.ok)throw Error();location.replace('/panel/');}catch{alert('No se pudo cerrar la sesión.');}};}
 }
 async function load(){if(loading)return;loading=true;error=false;render();try{
   const rs=await Promise.all(['/panel/api/collar/estado','/panel/api/collar/simulaciones'].map(p=>fetch(p,{credentials:'same-origin',cache:'no-store'})));
   if(rs.some(r=>r.status===401||r.status===403)){location.replace('/panel/');return;}
   if(rs.some(r=>!r.ok))throw Error('http');
   const [s,d]=await Promise.all(rs.map(r=>r.json()));
   if(s.virtual!==true||d.virtual!==true||!Array.isArray(d.events))throw Error('invalid');
   status=s;events=d.events;loaded=true;
 }catch{events=[];status=null;loaded=false;error=true;}finally{loading=false;render();}}
 void load();
}

// The invitation code stays in the titular's browser only. No email/Telegram send
// happens here, and the candidate must provide a separate bot verification code.
const scopeNames={activity:'Actividad y noches',alerts:'Alertas simuladas',both:'Actividad y alertas'};
const scopeOptions=current=>Object.entries(scopeNames).map(([k,n])=>'<option value="'+k+'" '+(k===current?'selected':'')+'>'+esc(n)+'</option>').join('');
async function invitationUI(){
 const box=document.getElementById('invite-list'),form=document.getElementById('invite-form'),info=document.getElementById('invite-message');
 if(!box||!form||!info)return;
 const api='/panel/api/collar/invitaciones';
 async function request(body){
   const opt={credentials:'same-origin',cache:'no-store'};
   if(body){opt.method='POST';opt.headers={'Content-Type':'application/json'};opt.body=JSON.stringify(body);}
   const r=await fetch(api,opt);
   if(r.status===401||r.status===403){location.replace('/panel/');throw Error('access');}
   if(!r.ok)throw Error(r.status===409?'La solicitud venció, ya se aplicó o alcanzaste el límite.':'No se pudo completar la operación.');
   return r.json();
 }
 function setInfo(t){info.textContent=t}
 function toggleBusy(b){for(const e of [...form.querySelectorAll('button,input,select'),...box.querySelectorAll('button,input,select')])e.disabled=b;}
 async function reload(){
   try{const {invites}=await request();if(!box.isConnected)return;
     box.innerHTML=invites.length?invites.map(g=>{
       const status={pending:'Esperando a la persona',accepted:'Esperando tu aprobación',approved:'Acceso autorizado'}[g.state];
       return '<section class="card"><div class="fila" style="justify-content:space-between"><b>'+esc(g.label)+'</b><span class="chip" style="background:var(--rosa);color:var(--bordo)">'+esc(status)+'</span></div><span class="muted">'+esc(scopeNames[g.scope])+(g.state==='approved'?'':' · vence '+esc(date(g.expires_at*1000)))+'</span>'+
       (g.state==='accepted'?'<label>Escribí el código de verificación que te compartió esa persona por fuera del bot.<br><input maxlength="8" autocomplete="off" spellcheck="false" data-verify="'+esc(g.id)+'" placeholder="8 caracteres" style="padding:10px;border:1px solid var(--borde);border-radius:8px;width:100%"></label><button class="btn" data-action="approve" data-id="'+esc(g.id)+'">Aprobar invitado</button>':'')+
       (g.state==='approved'?'<label>Permisos del panel <select data-scope="'+esc(g.id)+'" style="width:100%;padding:10px;border:1px solid var(--borde);border-radius:8px">'+scopeOptions(g.scope)+'</select></label><button class="btn2" data-action="scope" data-id="'+esc(g.id)+'">Guardar permisos</button>':'')+
       '<button class="btn2" data-action="revoke" data-id="'+esc(g.id)+'">'+(g.state==='approved'?'Revocar acceso':'Cancelar invitación')+'</button></section>';
     }).join(''):'<section class="card"><b>Por ahora solo vos tenés acceso.</b><span class="muted">Creá una invitación para probar con otra cuenta de Telegram.</span></section>';
     box.querySelectorAll('[data-action]').forEach(btn=>btn.onclick=async()=>{
       const {action,id}=btn.dataset,body={action,id};
       if(action==='approve'){
         body.verification=box.querySelector('[data-verify="'+id+'"]').value.trim().toUpperCase();
         if(!/^[A-F0-9]{8}$/.test(body.verification)){setInfo('Ingresá los 8 caracteres que te envió la persona.');return;}
         if(!confirm('¿Confirmás que la persona que te dio ese código es la que querés autorizar?'))return;
       }
       if(action==='scope') {body.scope=box.querySelector('[data-scope="'+id+'"]').value;if(!confirm('¿Confirmás el cambio de permisos del panel?'))return;}
       if(action==='revoke'&&!confirm('¿Cancelar este acceso? La persona dejará de recibir datos al consultar nuevamente.'))return;
       toggleBusy(true);try{await request(body);setInfo(action==='approve'?'Invitado autorizado. Ya puede pedir /panel en Telegram.':action==='scope'?'Permisos actualizados.':'Acceso cancelado.');await reload();}catch(e){setInfo(e.message);}finally{toggleBusy(false);}
     });
   }catch(e){box.textContent='No se pudieron consultar las invitaciones.';setInfo(e.message);}
 }
 form.onsubmit=async e=>{
   e.preventDefault();const label=form.elements.label.value.trim(),scope=form.elements.scope.value;if(!label)return;
   toggleBusy(true);
   try{const r=await request({action:'create',label,scope});const cmd='/aceptar '+r.code;info.textContent='Copiá este comando y compartilo únicamente con la persona que querés invitar. Debe enviarlo al bot privado de NiceCatch dentro de 15 minutos.';
     const output=document.createElement('p');output.style.overflowWrap='anywhere';const b=document.createElement('b');b.textContent=cmd;output.append(b);info.append(output);
     const copy=document.createElement('button');copy.type='button';copy.className='btn2';copy.textContent='Copiar comando';copy.onclick=async()=>{try{await navigator.clipboard.writeText(cmd);copy.textContent='Copiado';}catch{copy.textContent='Seleccioná el comando y copialo';}};info.append(copy);
     form.reset();await reload();
   }catch(e){setInfo(e.message);}finally{toggleBusy(false);}
 };
 document.getElementById('invite-refresh').onclick=reload;
 await reload();
}
function guestActivity(rows){
 const total=k=>rows.reduce((n,e)=>n+e.metrics[k],0),max=Math.max(1,...rows.map(e=>e.metrics.steps));
 return '<div class="grid">'+kpi('Pasos estimados',rows.length?num.format(total('steps')):'—','Intervalos compartidos')+kpi('Actividad',rows.length?total('active_minutes')+' min':'—',total('minutes')+' min de datos')+kpi('Postura acostada',rows.length?total('lying_minutes')+' min':'—','No mide sueño')+'</div><section class="card"><h2>Actividad compartida</h2>'+(rows.length?'<div class="owner-bars">'+rows.slice().reverse().map(e=>'<div class="owner-bar-row"><span>'+esc(title(e))+'<br><small class="muted">'+esc(simTime.format(new Date(e.metrics.simulated_end_unix*1000)))+'</small></span><span class="owner-track"><span style="width:'+100*e.metrics.steps/max+'%"></span></span><b>'+num.format(e.metrics.steps)+'</b></div>').join('')+'</div>':'<p class="muted">Todavía no hay datos compartidos.</p>')+'</section>';
}
function guestAlerts(rows){return '<section class="card"><h2>Alertas simuladas compartidas</h2><p class="muted">No son emergencias reales. Los avisos de prueba se configuran por separado.</p>'+(rows.length?rows.map(e=>'<div class="sw"><span><b>'+esc(title(e))+'</b><br><span class="muted">'+esc(date(e.received_at))+(e.decision?' · '+esc(decision(e)):'')+'</span></span><span class="chip" style="background:var(--rosa);color:var(--bordo)">'+e.simulated_incidents+' prueba</span></div>').join(''):'<p class="muted">Todavía no hay incidentes de prueba compartidos.</p>')+'</section>';}
export function renderGuest(view,d){
 const a=d.activity,b=d.alerts;
 const activity=Array.isArray(a),alert=Array.isArray(b);
 if(view==='actividad'&&activity)return '<h1>Actividad</h1>'+guestActivity(a);
 if(view==='noches'&&activity)return '<h1>Noches</h1><section class="card"><h2>Postura acostada</h2><b>'+a.reduce((n,e)=>n+e.metrics.lying_minutes,0)+' min registrados</b><p class="muted">No mide sueño. No hay noches completas verificadas.</p></section>';
 if(view==='alertas'&&alert)return '<h1>Alertas</h1>'+guestAlerts(b);
 return '<h1>Collar virtual compartido</h1><p>Tu acceso es de solo lectura. El titular decide qué podés ver.</p>'+(activity?guestActivity(a):'')+(alert?guestAlerts(b):'');
}
if(typeof document!=='undefined'&&document.body.dataset.mode==='guest'){
 let d=null,view='inicio',busy=false,failure='';
 const root=document.getElementById('raiz');
 const available=()=>SECC.filter(([k])=>k==='inicio'||(k==='alertas'&&Array.isArray(d?.alerts))||(['actividad','noches'].includes(k)&&Array.isArray(d?.activity)));
 function render(message=''){
   if(d&&!available().some(([k])=>k===view))view='inicio';
   const nav=cl=>available().map(([k,n])=>'<button class="'+cl+'" data-v="'+k+'" '+(k===view?'aria-current="page"':'')+'>'+ico(k)+esc(n)+'</button>').join('');
   root.innerHTML='<div class="app"><aside class="side"><span class="marca">nice<b>catch</b></span><nav>'+nav('nav-b')+'</nav></aside><div class="main"><header class="top"><span class="marca">nice<b>catch</b></span><span class="chip" style="background:var(--rosa);color:var(--bordo)">Invitado · solo lectura</span></header><main id="vista" tabindex="-1"><div class="fila"><button class="btn2" id="guest-refresh" '+(busy?'disabled':'')+'>Actualizar</button><button class="btn2" id="guest-exit">Cerrar sesión</button></div>'+(d?renderGuest(view,d):'<div class="card" role="status">'+esc(message||failure||'Consultando permisos…')+'</div>')+'</main><nav class="tabs">'+nav('tab')+'</nav></div></div>';
   root.querySelectorAll('[data-v]').forEach(b=>b.onclick=()=>{view=b.dataset.v;void load();});
   document.getElementById('guest-refresh').onclick=load;
   document.getElementById('guest-exit').onclick=async()=>{try{const r=await fetch('/panel/api/salir',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'});if(r.ok)location.replace('/panel/');}catch{}};
 }
 async function load(){if(busy)return;busy=true;d=null;failure='';render();try{const r=await fetch('/panel/api/collar/invitado',{credentials:'same-origin',cache:'no-store'});if(r.status===401||r.status===403){location.replace('/panel/');return;}if(!r.ok)throw Error();const next=await r.json();if(next.role!=='invitado'||next.virtual!==true)throw Error();d=next;render();}catch{d=null;failure='No se pudieron consultar los datos.';}finally{busy=false;render();}}
 void load();
}

async function recipientsUI(){
 const box=document.getElementById('contacts-list'),msg=document.getElementById('contacts-message'),save=document.getElementById('contacts-save'),refresh=document.getElementById('contacts-refresh');
 if(!box||!msg||!save||!refresh)return;
 let data=null,order=[],busy=false;
 const api='/panel/api/collar/contactos-alertas';
 async function req(body){
   const opt={credentials:'same-origin',cache:'no-store'};
   if(body){opt.method='POST';opt.headers={'Content-Type':'application/json'};opt.body=JSON.stringify(body);}
   const r=await fetch(api,opt);
   if(!r.ok)throw Error(r.status===409?'Un contacto cambió. Actualizá la lista.':'No se pudo consultar o guardar.');
   return r.json();
 }
 const find=id=>data.available.find(c=>c.id===id);
 function render(){
   if(!box.isConnected||!data)return;
   const label=id=>esc(find(id)?.label||'Contacto');
   box.innerHTML='<h3>Orden de aviso</h3>'+(order.length?order.map((id,i)=>'<div class="sw"><span><b>'+(i+1)+'. '+label(id)+'</b>'+(i===0?' · Principal':'')+'</span><span><button class="btn2" data-cmd="up" data-id="'+esc(id)+'" '+(i===0?'disabled':'')+'>↑</button> <button class="btn2" data-cmd="down" data-id="'+esc(id)+'" '+(i===order.length-1?'disabled':'')+'>↓</button> <button class="btn2" data-cmd="remove" data-id="'+esc(id)+'">Quitar</button></span></div>').join(''):'<p class="muted">Ningún destinatario activado.</p>')+
   '<h3>Contactos que aceptaron recibir avisos</h3>'+(data.available.filter(c=>!order.includes(c.id)).map(c=>'<div class="sw"><span>'+esc(c.label)+'</span><button class="btn2" data-cmd="add" data-id="'+esc(c.id)+'">Agregar</button></div>').join('')||'<p class="muted">No hay otros contactos disponibles. Enviá /activar_alertas al bot y actualizá.</p>')+
   '<h3>Últimos envíos automáticos de prueba</h3>'+(data.deliveries.length?data.deliveries.map(d=>'<div class="sw"><span>'+esc(names[d.scenario]||d.scenario)+' · '+esc(date(d.created_at*1000))+'</span><b>'+esc({sent:'Aceptado por Telegram',failed:'Falló',claimed:'Sin confirmación'}[d.state])+'</b></div>').join(''):'<p class="muted">Sin entregas automáticas.</p>');
   save.disabled=busy;
   box.querySelectorAll('[data-cmd]').forEach(b=>b.onclick=()=>{
     const id=b.dataset.id,i=order.indexOf(id);
     if(b.dataset.cmd==='add'&&i<0&&order.length<5)order.push(id);
     if(b.dataset.cmd==='remove'&&i>=0)order.splice(i,1);
     if(b.dataset.cmd==='up'&&i>0)[order[i-1],order[i]]=[order[i],order[i-1]];
     if(b.dataset.cmd==='down'&&i>=0&&i<order.length-1)[order[i+1],order[i]]=[order[i],order[i+1]];
     msg.textContent='Cambios sin guardar.';render();
   });
 }
 async function load(){try{data=await req();order=[...data.order];render();}catch(e){box.textContent=e.message;save.disabled=true;}}
 refresh.onclick=load;
 save.onclick=async()=>{
   if(busy)return;
   if(!confirm(order.length?'¿Activar avisos de simulación al contacto principal de esta lista?':'¿Desactivar los avisos de simulación?'))return;
   busy=true;save.disabled=true;
   try{await req({recipients:order});msg.textContent='Orden guardado.';await load();}
   catch(e){msg.textContent=e.message;}
   finally{busy=false;if(data)render();}
 };
 await load();
}
