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
function metricsCards(a){return '<div class="grid">'+kpi('Pasos (estimados)',a.samples?num.format(a.steps):'—','En los lotes recientes')+kpi('Actividad',a.samples?a.active+' min':'—',a.samples?a.minutes+' min de datos simulados':'Sin datos')+kpi('Postura acostada',a.samples?a.lying+' min':'—','No mide sueño')+kpi('Incidentes simulados',a.incidents,'No se enviaron avisos')+'</div>'}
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
    return '<h1>Alertas</h1><div class="aviso" style="background:var(--rosa);color:var(--oscuro)"><b>Solo simulaciones.</b> No son emergencias reales y no se enviaron a Telegram.</div>'+
      (incidents.length?incidents.map(e=>'<section class="card"><div class="fila"><span class="ico" style="background:var(--rojof);color:var(--rojo)">'+ico('alertas')+'</span><div><b>'+esc(title(e))+'</b><div class="muted">'+esc(date(e.received_at))+'</div></div><span class="chip" style="background:var(--rosa);color:var(--bordo);margin-left:auto">Prueba confirmada</span></div><div class="grid">'+kpi('Incidentes',e.simulated_incidents,'Procesados por Huawei')+kpi('Mensajes',e.message_count,'Del simulador')+'</div>'+(e.decision?'<div class="aviso" style="background:var(--azul)">'+esc(decision(e))+'</div>':'')+'<p class="muted" style="margin:0">Avisos externos: '+e.external_notifications+'. No corresponde atender ni resolver esta prueba.</p></section>').join(''):'<section class="card">Todavía no hay incidentes de prueba confirmados.</section>');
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
  if(view==='permisos')return '<h1>Personas y permisos</h1><section class="card"><b>Titular verificado por Telegram</b><span class="muted">Acceso al collar virtual nicecatch-sim-001. Todavía no está integrada la invitación de otros usuarios ni la gestión de permisos desde este panel.</span></section>';
  if(view==='recordatorios')return '<h1>Recordatorios</h1><section class="card"><b>Integración pendiente</b><span class="muted">El simulador no envía recordatorios. No se muestran recordatorios ficticios como datos reales.</span></section>';
  return '<h1>Sesiones</h1><section class="card"><b>Sesión de titular activa</b><span class="muted">Ingresa desde el bot de Telegram. Todavía no está integrada la administración de otras sesiones.</span><button class="btn2" id="signout-view">Cerrar esta sesión</button></section>';
}
if(typeof document!=='undefined'){
 let events=[],status=null,view=SECC.some(x=>x[0]===location.hash.slice(1))?location.hash.slice(1):'inicio',loaded=false,loading=false,error=false;
 const root=document.getElementById('raiz');
 const nav=()=>SECC.map(([k,n])=>'<button class="nav-b" data-view="'+k+'" '+(view===k?'aria-current="page"':'')+'>'+ico(k)+esc(n)+'</button>').join('');
 const mobile=()=>SECC.slice(0,4).map(([k,n])=>'<button class="tab" data-view="'+k+'" '+(view===k?'aria-current="page"':'')+'>'+ico(k)+esc(n)+'</button>').join('')+'<button class="tab" data-view="mas" '+(SECC.slice(4).some(x=>x[0]===view)?'aria-current="page"':'')+'>'+ico('mas')+'Más</button>';
 function render(){
   root.innerHTML='<div class="app"><aside class="side"><span class="marca">nice<b>catch</b></span><nav aria-label="Secciones">'+nav()+'</nav><div class="muted" style="margin-top:auto">Titular verificado por Telegram<br><a href="/panel/demo/">Ver demo con datos ficticios</a><br><button id="signout" class="btn2" style="margin-top:10px;width:100%">Cerrar sesión</button></div></aside><div class="main"><header class="top"><span class="marca">nice<b>catch</b></span><span class="chip" style="background:var(--rosa);color:var(--bordo)">Collar virtual</span></header><main id="vista" tabindex="-1"><div class="fila" style="justify-content:space-between"><span class="muted">Datos sintéticos confirmados por Huawei</span><button id="refresh" class="btn2" '+(loading?'disabled':'')+'>'+ (loading?'Actualizando…':'Actualizar')+'</button></div>'+(error?'<div class="aviso" role="status" style="background:var(--rojof)">No se pudieron consultar los datos. Intentá actualizar.</div>':loaded?(view==='mas'?'<h1>Más</h1><section class="card">'+SECC.slice(4).map(([k,n])=>'<button class="nav-b" data-view="'+k+'">'+ico(k)+esc(n)+'</button>').join('')+'<a href="/panel/demo/">Ver demo ficticia</a></section>':renderView(view,events,status)):'<div class="card" role="status">Consultando los datos de Huawei…</div>')+'</main><nav class="tabs" aria-label="Secciones">'+mobile()+'</nav></div></div>';
   root.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;history.replaceState(null,'','#'+view);render();document.getElementById('vista').focus();});
   document.getElementById('refresh').onclick=load;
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
