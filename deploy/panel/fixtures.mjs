// Datos sintéticos, no provienen de personas, del collar ni de OBS.
const date = (offset) => new Date(Date.UTC(2026, 11, 26 + offset)).toISOString().slice(0,10);
const steps = [3100, 3650, 2880, 4210, 3900, 3450, 2700, 3280];
const days = Array.from({length:28}, (_, i) => ({
  fecha:date(i-27), pasos:i===24?null:i===27?1800:steps[i%steps.length],
  horas_con_datos:i===24?1:i===27?5:12, valido:i!==24&&i!==27, en_curso:i===27,
}));
const night = (i) => ({
  fecha:date(i-7), valida:i!==3,
  acostarse_t:Date.parse(date(i-7)+'T23:00:00-03:00')/1000,
  levantarse_t:Date.parse(date(i-6)+'T07:15:00-03:00')/1000,
  acostarse:'23:00', levantarse:'07:15', levantadas:i%3,
});
const personas = [
  {tg_id:'demo-titular',nombre:'Persona demo',rol:'titular',alertas:true,rutina:true},
  {tg_id:'demo-familiar',nombre:'Familiar demo',rol:'contacto',alertas:true,rutina:false},
];
const alertas = [{
  id:'demo-alerta-1', titulo:'Posible caída', cuando:'24/12, 11:24 (ejemplo)',
  estado:'resolved', estado_txt:'Resuelta', abierta:false, sos:false,
  atiende:'Familiar demo', clasificacion:'not_fall', clasificacion_txt:'No fue caída',
  linea:[{hora:'11:24',texto:'Aviso ficticio'},{hora:'11:26',texto:'Familiar demo: «Lo atiendo»'},{hora:'11:31',texto:'Familiar demo: «Resuelto»'}],
}];
export function demoData(route, period) {
  switch(route) {
    case 'yo': return {nombre:'Persona demo', persona:'Persona demo', rol:'titular', permisos:{alertas:true,rutina:true,titular:true}};
    case 'resumen': return {persona:'Persona demo',conectado:true,ultimo_dato:'26/12, 15:20 (ejemplo)',alertas_abiertas:[],alertas_7d:1,
      hoy:{pasos:1800,horas_con_datos:5},anoche:{en_cama_min:495,levantadas:1},cambios:[],aprendiendo:false,dias_base:12};
    case 'alertas': return {alertas};
    case 'actividad': return {dias:days.slice(period==='mes'?0:-7),rango:{desde:3100,hasta:3900,dias:12}};
    case 'noches': return {noches:Array.from({length:7},(_,i)=>night(i))};
    case 'recordatorios': return {recordatorios:[{tipo:'Actividad',texto:'Ejemplo: paseo de la tarde',cuando:'26/12, 17:00',repite:'cada día',cargado_por:'Persona demo'}]};
    case 'permisos': return {personas};
    case 'accesos': return {accesos:[{cuando:'26/12, 15:20',quien:'Familiar demo',que:'consultó alertas (ejemplo)'}]};
    case 'sesiones': return {sesiones:[{id:'demo-sesion',quien:'Persona demo',esta:true,desde:'26/12, 15:20',navegador:'Vista ficticia, no es una sesión real'}]};
    default: return null;
  }
}
