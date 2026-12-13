/* NiceCatch · landing. Motor mínimo que dibuja la plantilla (index.html, <template id="lp">)
   con los valores de Component.renderVals(): {{a.b}}, <sc-for list as>, <sc-if value>, onClick. */
"use strict";
class DCLogic {
  constructor(props) { this.props = props || {}; this.state = {}; }
  setState(patch) { this.state = Object.assign({}, this.state, patch); render(); }
}
function lookup(path, scope) {
  path = path.trim();
  if (path === "true") return true;
  if (path === "false") return false;
  let v = scope;
  for (const k of path.split(".")) { if (v == null) return undefined; v = v[k]; }
  return v;
}
const ONE = /^\{\{([^}]+)\}\}$/, ANY = /\{\{([^}]+)\}\}/g;
function interp(text, scope) {
  return text.replace(ANY, (_, p) => { const v = lookup(p, scope); return v == null ? "" : String(v); });
}
function build(node, scope, out) {
  if (node.nodeType === 3) { out.push(document.createTextNode(interp(node.nodeValue, scope))); return; }
  if (node.nodeType !== 1) return;
  const tag = node.tagName.toLowerCase();
  if (tag === "sc-for") {
    const list = lookup(node.getAttribute("list").replace(/[{}]/g, ""), scope) || [];
    const as = node.getAttribute("as");
    list.forEach((item) => { const s = Object.assign({}, scope, { [as]: item }); node.childNodes.forEach((c) => build(c, s, out)); });
    return;
  }
  if (tag === "sc-if") {
    if (lookup(node.getAttribute("value").replace(/[{}]/g, ""), scope)) node.childNodes.forEach((c) => build(c, scope, out));
    return;
  }
  const el = node.namespaceURI === "http://www.w3.org/2000/svg"
    ? document.createElementNS(node.namespaceURI, node.tagName) : document.createElement(node.tagName);
  for (const a of node.attributes) {
    if (a.name.startsWith("hint-")) continue;
    const m = a.value.match(ONE);
    if (/^on[a-z]/i.test(a.name) && m) {
      const fn = lookup(m[1], scope);
      if (typeof fn === "function") el.addEventListener(a.name.slice(2).toLowerCase(), fn);
      continue;
    }
    el.setAttribute(a.name, interp(a.value, scope));
  }
  const kids = [];
  (node.content || node).childNodes.forEach((c) => build(c, scope, kids));
  kids.forEach((k) => el.appendChild(k));
  out.push(el);
}
/* Inglés: los textos que no pasan por T.en se cambian después de dibujar (web/en.js). */
function traducir(root) {
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodos = [];
  let n;
  while ((n = w.nextNode())) nodos.push(n);
  for (const t of nodos) {
    const clave = t.nodeValue.replace(/\s+/g, " ").trim();
    const en = clave && EN_TEXTOS[clave];
    if (en) t.nodeValue = t.nodeValue.replace(/^(\s*)[\s\S]*?(\s*)$/, (_, a, b) => a + en + b);
  }
  root.querySelectorAll("[alt],[aria-label],[title]").forEach((e) => {
    for (const a of ["alt", "aria-label", "title"]) {
      const v = e.getAttribute(a);
      if (v && EN_TEXTOS[v.trim()]) e.setAttribute(a, EN_TEXTOS[v.trim()]);
    }
  });
}
let app, tpl, comp;
function render() {
  const vals = comp.renderVals();
  // los videos no se vuelven a crear (seguirían desde el principio): se reusan por id
  const videos = {};
  app.querySelectorAll("video[id]").forEach((v) => { videos[v.id] = v; });
  const focusables = [...app.querySelectorAll("a,button")];
  const fi = focusables.indexOf(document.activeElement);
  const out = [];
  tpl.content.childNodes.forEach((c) => build(c, vals, out));
  const frag = document.createDocumentFragment();
  out.forEach((n) => frag.appendChild(n));
  frag.querySelectorAll("video[id]").forEach((v) => { if (videos[v.id]) v.replaceWith(videos[v.id]); });
  app.replaceChildren(frag);
  const en = comp.state.lang === "en";
  document.documentElement.lang = en ? "en" : "es";
  if (en && typeof EN_TEXTOS === "object") traducir(app);
  if (fi >= 0) { const f = [...app.querySelectorAll("a,button")][fi]; if (f) f.focus({ preventScroll: true }); }
}

class Component extends DCLogic {
  constructor(p) {
    super(p);
    this.state = { lang: 'es', menu: false, paso: 0, perfil: 0, faq: 0, pausado: false, parejaPausada: false, casaPausada: false };
  }
  renderVals() {
    const S = this.state, en = S.lang === 'en';
    const IC = {"camoff": "M3 3l18 18M9 5h6l1.5 2H19a2 2 0 0 1 2 2v8M17.5 19H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1M9.5 10.5a3 3 0 0 0 4 4", "micoff": "M3 3l18 18M9 9v2a3 3 0 0 0 5 2.2M15 10V5a3 3 0 0 0-5.8-1M19 11a7 7 0 0 1-1.2 3.9M5 11a7 7 0 0 0 11 5.7M12 19v3", "pinoff": "M3 3l18 18M9.5 5.2A7 7 0 0 1 19 11c0 2-1 4-2.4 5.8M14.5 18.6C13.3 20 12 21 12 21s-7-6-7-11c0-.9.2-1.8.5-2.6", "wifi": "M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01M2 9a14 14 0 0 1 20 0", "users": "M16 20v-1a4 4 0 0 0-8 0v1M12 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM21 20v-1a3 3 0 0 0-2.5-2.9M17 6.2a3 3 0 0 1 0 5.6M3 20v-1a3 3 0 0 1 2.5-2.9M7 6.2a3 3 0 0 0 0 5.6", "pendant": "M6 3c0 4 2.7 7 6 7s6-3 6-7M12 10v2M9 12h6a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2zM12 15.5h.01", "houserx": "M3 11l9-7 9 7M5 10v10h14V10M10 17a2.8 2.8 0 0 1 4 0M8.3 14.5a5.2 5.2 0 0 1 7.4 0", "cloud": "M7 18a4 4 0 0 1-.6-8A6 6 0 0 1 18 9a4.5 4.5 0 0 1-.5 9zM9.5 13.5l2 2 3.5-3.5", "phonebell": "M8 3h8a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM11 18h2M12 7.5a2.5 2.5 0 0 1 2.5 2.5v2l1 1.5h-7l1-1.5v-2A2.5 2.5 0 0 1 12 7.5z", "sparkles": "M12 3l1.8 4.7 4.7 1.8-4.7 1.8L12 16l-1.8-4.7-4.7-1.8 4.7-1.8zM19 15l.8 2.2 2.2.8-2.2.8L19 21l-.8-2.2-2.2-.8 2.2-.8z", "bell": "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0", "chart": "M4 20V10M10 20V4M16 20v-7M21 20H3", "chat": "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z", "shield": "M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6zM8.5 12l2.5 2.5 4.5-4.5", "lock": "M6 11h12v10H6zM8 11V8a4 4 0 0 1 8 0v3M12 15v2", "key": "M15 7a4 4 0 1 1-3.5 6L4 20.5V17h3v-3h3l1.5-1.5A4 4 0 0 1 15 7zM16 9h.01", "info": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01", "target": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 12h.01", "chip": "M7 7h10v10H7zM10 10h4v4h-4zM9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4", "refresh": "M20 11A8 8 0 0 0 5.3 6.3L3 9M3 4v5h5M4 13a8 8 0 0 0 14.7 4.7L21 15M21 20v-5h-5", "database": "M12 8c4.4 0 8-1.3 8-3s-3.6-3-8-3-8 1.3-8 3 3.6 3 8 3zM4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3", "sliders": "M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4", "phonecall": "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z", "coin": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM14.5 9.5A2.5 2 0 0 0 12 8c-1.4 0-2.5.8-2.5 2s1.1 1.6 2.5 2 2.5.8 2.5 2-1.1 2-2.5 2a2.5 2 0 0 1-2.5-1.5M12 6.5V8M12 16v1.5", "heart": "M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z", "user": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0", "handheart": "M11 14h2a2 2 0 0 0 0-4h-3c-.6 0-1.1.2-1.4.6L3 16M7 20l1.6-1.4c.3-.4.8-.6 1.4-.6h4c1.1 0 2.1-.4 2.8-1.2l4.6-4.4a2 2 0 0 0-2.8-2.8l-4.2 3.9M2 15l6 6M19.5 8.5c.7-.7 1.5-1.6 1.5-2.7A2.2 2.2 0 0 0 17 4.5a2.2 2.2 0 0 0-4 1.3c0 1.2.8 2 1.5 2.7L17 11z", "building": "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M16 9h2a2 2 0 0 1 2 2v10M3 21h18M8 7h4M8 11h4M8 15h4", "battery": "M3 8h15v8H3zM21 11v2M6 11v2", "pause": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM10 9v6M14 9v6", "home": "M3 11l9-7 9 7M5 10v10h5v-6h4v6h5V10", "alert": "M10.3 3.9L2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01", "list": "M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01", "steps": "M8 14c-1.7 0-3-2-3-5s1.3-5 3-5 3 2 3 5-1.3 5-3 5zM5.5 17l5 .8M16 20c-1.7 0-3-2-3-5s1.3-5 3-5 3 2 3 5-1.3 5-3 5z", "moon": "M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z", "clock": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2", "globe": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18", "arrow": "M5 12h14M13 6l6 6-6 6", "check": "M5 12l5 5L19 7", "power": "M12 3v9M7.5 6.5a7 7 0 1 0 9 0", "help": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5V14M12 17h.01", "eye": "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "play": "M8 5v14l11-7z", "usb": "M12 3v15M9 6l3-3 3 3M8 11v2l4 3M16 9v3l-4 3M12 21a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z"};
    const FLOW = [{ label: 'Collar', icon: IC.pendant }, { label: 'Receptor', icon: IC.houserx }, { label: 'Nube', icon: IC.cloud }, { label: 'Personas', icon: IC.phonebell }];
    const FON = [0, 0, 2, 3];
    const T = {
      es: { lang: 'es', nav: [['Qué es', '#producto'], ['Cómo funciona', '#como'], ['Para quién', '#para'], ['Tecnología', '#tecnologia'], ['Nosotros', '#nosotros']],
        access: 'Entrar al panel', kicker: 'Un collar que avisa si te caés', h1a: 'Tu casa, tu rutina.', h1b: 'Y si te caés, alguien se entera.',
        lead: 'NiceCatch es un collar que detecta posibles caídas y avisa a las personas que vos elijas. Sin cámaras ni micrófonos. Un botón para pedir ayuda cuando lo necesites.',
        cta1: 'Conocé NiceCatch', cta2: 'Ver el collar por dentro', videoKicker: 'Video', videoTitle: 'El collar, por dentro',
        probTitle: 'Vivir sola o solo es una elección. Una caída no tendría que quedar sin respuesta.', howKicker: 'Cómo funciona', howTitle: 'Del collar a quien vos elegís, en cuatro pasos',
        ecoKicker: 'Conocé NiceCatch', ecoTitle: 'Un collar, un receptor y una nube que avisan', forTitle: 'Quién decide y quién acompaña',
        panelKicker: 'Panel de la familia', panelTitle: 'Lo que ven las personas que elegiste', panelCta: 'Explorar el panel de ejemplo',
        techKicker: 'Tecnología', techTitle: 'Inteligencia en el collar y en la nube', privTitle: 'Tus datos, tus decisiones',
        impactTitle: 'Tecnología que respeta las decisiones de cada persona', teamTitle: 'Quiénes somos', faqTitle: 'Preguntas frecuentes',
        closeTitle: 'La tecnología avisa. Las personas acompañan.', contact: 'Escribirnos' },
      en: { lang: 'en', note: 'The full English version is in progress: some sections are still in Spanish.', nav: [['What it is', '#producto'], ['How it works', '#como'], ['Who it’s for', '#para'], ['Technology', '#tecnologia'], ['About us', '#nosotros']],
        access: 'Open the panel', kicker: 'A pendant that speaks up if you fall', h1a: 'Your home, your routine.', h1b: 'And if you fall, someone knows.',
        lead: 'NiceCatch is a pendant that detects possible falls and alerts the people you choose. No cameras or microphones. One button to ask for help whenever you need it.',
        cta1: 'Discover NiceCatch', cta2: 'See inside the pendant', videoKicker: 'Video', videoTitle: 'Inside the pendant',
        probTitle: 'Living alone is a choice. A fall shouldn’t go unanswered.', howKicker: 'How it works', howTitle: 'From the pendant to the people you choose, in four steps',
        ecoKicker: 'Meet NiceCatch', ecoTitle: 'A pendant, a receiver and a cloud that warn in time', forTitle: 'One solution, four ways to care',
        panelKicker: 'Family panel', panelTitle: 'What the people you chose can see', panelCta: 'Explore the sample panel',
        techKicker: 'Technology', techTitle: 'Intelligence in the pendant and in the cloud', privTitle: 'Your data, your decisions',
        impactTitle: 'Technology that respects each person’s decisions', teamTitle: 'Who we are', faqTitle: 'Frequently asked questions',
        closeTitle: 'Technology alerts. People care.', contact: 'Contact us' }
    };
    const t0 = T[S.lang];
    const t = { ...t0, nav: t0.nav.map(([label, href]) => ({ label, href })) };
    const langs = ['es', 'en'].map((k) => ({ label: k.toUpperCase(), on: String(S.lang === k), pick: () => this.setState({ lang: k }),
      fondo: S.lang === k ? '#881230' : 'transparent', color: S.lang === k ? '#FFFFFF' : '#661125' }));

    const PASOS = [
      { titulo: 'Lo usás colgado del cuello', texto: 'Un solo botón: mantenerlo 3 segundos pide ayuda; un toque corto pausa o reanuda la detección. Se carga por USB-C.', donde: 'En el cuello', grande: 'Mide el movimiento 100 veces por segundo', detalle: 'Un sensor de aceleración y giro, como el de los celulares, sigue el movimiento. No graba imágenes ni sonido. Si lo pausás, deja de medir.', chips: ['ESP32-C3', 'Sensor de movimiento', 'Botón propio'] },
      { titulo: 'Reconoce movimientos bruscos', texto: 'Las reglas y la IA del collar intentan distinguir una caída de sentarse de golpe. A veces se equivocan, y por eso avisan igual.', donde: 'En el collar, sin Internet', grande: 'Dos oportunidades de darse cuenta', detalle: 'Si las reglas confirman la caída, el collar avisa enseguida, si hay Internet en la casa. Si dudan, un segundo disparador le pasa la señal a la IA que corre en el collar.', chips: ['Reglas', 'Segunda revisión', 'IA dentro del collar'] },
      { titulo: 'Revisa antes de avisar', texto: 'La nube vuelve a mirar la señal con otro modelo. Si lo que confirmó el collar es claro, avisa enseguida.', donde: 'En Huawei Cloud', grande: 'Una segunda opinión en la nube', detalle: 'La nube nunca silencia lo que confirmó el collar. Próximamente, ante una duda el collar va a pitar para que la persona pueda decir «estoy bien»: el pitido todavía no está en el prototipo.', chips: ['Revisión en la nube', 'Segunda IA', 'Nunca silencia al collar'] },
      { titulo: 'Avisa a quien vos elegiste', texto: 'Las personas elegidas reciben el aviso en Telegram y una de ellas llama o va.', donde: 'En el celular', grande: 'Si nadie responde en 2 minutos, avisa a la siguiente persona', detalle: 'Con «Lo atiendo» el resto sabe que alguien va. El aviso propone primero llamar, y si hace falta, ir o pedir ayuda al 107 o al 911.', chips: ['Telegram', 'Orden de aviso', 'Lo atiendo · Resuelto'] }
    ];
    const PIC = [IC.pendant, IC.sparkles, IC.cloud, IC.phonebell];
    const pasos = PASOS.map((p, i) => ({ ...p, n: i + 1, icon: PIC[i], on: String(S.paso === i), pick: () => this.setState({ paso: i }),
      borde: S.paso === i ? '#881230' : '#F1E6E9', fondo: S.paso === i ? '#FFFFFF' : 'transparent',
      numFondo: S.paso === i ? '#881230' : '#F7EEF1', numColor: S.paso === i ? '#FFFFFF' : '#881230' }));

    const PERF = [
      { label: 'Quien lo usa', frase: 'Seguir con tu vida a tu manera, y que si te caés alguien se entere.', items: [
        ['Sin pantallas', 'Un botón y una luz. Se aprende en unos minutos.'], ['Ayuda cuando la pedís', 'Manteniendo apretado el botón 3 segundos, pedís ayuda (SOS).'],
        ['Vos decidís', 'Quién recibe las alertas, quién ve tu rutina y cuándo pausar el collar (los permisos los cambiás desde el panel; sumar un contacto nuevo todavía lo hace el equipo con vos).'], ['Lo mínimo', 'Sin cámaras, micrófono ni GPS. Registra movimiento, y solo lo ven las personas que vos autorizás.']] },
      { label: 'La familia', frase: 'Enterarte rápido si algo pasa. Las llamadas, para charlar.', items: [
        ['Avisos en Telegram', 'Las posibles caídas y los pedidos de ayuda llegan por Telegram, si hay Internet en la casa, con lo que conviene hacer.'], ['Saber quién va', 'Con «Lo atiendo», todos saben quién se está ocupando.'],
        ['Su rutina, solo si te la comparte', 'Un resumen de actividad, solo si la persona lo autoriza.'], ['Lo que la app no sabe', 'Cómo se siente. Para eso, hablar con ella.']] },
      { label: 'Cuidadores', frase: 'Saber cuándo hace falta ir, sin mirar todo el día.', items: [
        ['Orden de aviso', 'Si la primera persona no responde en 2 minutos, el aviso pasa a la siguiente.'], ['Historial claro', 'Cada alerta con su hora, quién la atendió y cómo terminó.'],
        ['Recordatorios', 'Turnos y medicación, cargados desde el chat, para quien la persona elija.'], ['Solo lo necesario', 'Un cuidador puede recibir solo alertas, sin ver la rutina.']] },
      { label: 'Residencias', explora: true, frase: 'Cada residente decide si lo usa.', items: [
        ['Voluntario', 'Nunca como condición para vivir en la residencia ni para evaluar al personal.'], ['Avisos al personal de turno', 'El mismo orden de aviso, con el equipo de la residencia.'],
        ['Sin cámaras en las habitaciones', 'Cuidado que respeta la intimidad de cada residente.'], ['Solo alertas', 'Sin métricas de actividad. Antes de ofrecerlo, consulta regulatoria (ANMAT).']] }
    ];
    const PERI = [IC.user, IC.users, IC.handheart, IC.building];
    const perfiles = PERF.map((p, i) => ({ label: p.label, icon: PERI[i], on: String(S.perfil === i), pick: () => this.setState({ perfil: i }),
      borde: S.perfil === i ? '#881230' : '#E8D9DD', fondo: S.perfil === i ? '#881230' : '#FFFFFF', color: S.perfil === i ? '#FFFFFF' : '#661125' }));
    const P = PERF[S.perfil];
    const ITI = [[IC.camoff, IC.power, IC.sliders, IC.lock], [IC.bell, IC.users, IC.chart, IC.chat], [IC.list, IC.clock, IC.bell, IC.key], [IC.handheart, IC.bell, IC.camoff, IC.info]][S.perfil];
    const perfil = { frase: P.frase, explora: !!P.explora, icon: PERI[S.perfil], items: P.items.map(([titulo, texto], k) => ({ titulo, texto, icon: ITI[k] || IC.check })) };

    const ok = ['Demostrado', '#DFF2E7', '#1E5C38'], dev = ['En desarrollo', '#FDF0D5', '#6E4700'], inv = ['En investigación', '#E6EAF3', '#2E3A52'];
    const ciclo = [
      ['Datos', 'FallAllD (voluntarios jóvenes); tomas propias con el collar, en curso', dev], ['Entrenamiento', 'ModelArts con MindSpore', ok],
      ['Compuerta', 'Solo pasa si no empeora la detección', ok], ['Aprobación', 'Firma digital del equipo', ok],
      ['Sombra', 'El modelo nuevo opina sin decidir, para compararlo', ok], ['Actualización', 'Por aire hasta el collar, firmada y con vuelta atrás', dev],
      ['Personalización', 'Ajustar la IA a cada persona, con su permiso', inv]
    ].map(([paso, que, e], k) => ({ paso, que, icon: [IC.database, IC.chip, IC.shield, IC.key, IC.eye, IC.refresh, IC.user][k], estado: e[0], fondo: e[1], color: e[2] }));

    const FAQ = [
      ['¿Necesita Internet para funcionar?', 'El collar detecta posibles caídas aunque no haya Internet, y el receptor guarda los avisos importantes hasta que vuelve la conexión. Para que el aviso llegue al celular de alguien sí hace falta Internet en la casa.'],
      ['¿Cómo llegan las alertas?', 'Por Telegram, a las personas que elige quien usa el collar. Si la primera no responde en 2 minutos, el aviso pasa a la siguiente. En un grupo familiar llegan solo las alertas: el resumen y la rutina van por chat privado a quien vos habilites.'],
      ['¿Utiliza cámaras?', 'No. Tampoco micrófono ni GPS: un sensor de movimiento y un botón.'],
      ['¿Qué información registra?', 'Cada minuto: pasos, si está erguida o acostada y cuánto tiempo quieta. Alrededor de cada posible caída, unos segundos de señal. También los avisos, quién respondió y los recordatorios. No mide pulso, sueño ni presión. Las alertas de caída y los recordatorios de medicación son datos de salud y los tratamos como sensibles.'],
      ['¿Quién puede acceder a mis datos?', 'Solo las personas que vos elegís, y podés cambiarlas cuando quieras. Los datos están en Huawei Cloud, en San Pablo (Brasil). Todavía no se borran solos: si pedís tus datos o que los borremos, lo hacemos. Objetivo: borrarlos a los 90 días.'],
      ['¿Qué sucede si detecta una posible caída?', 'Avisa a la primera persona de la lista y le propone llamar; si no contesta, ir o pedir ayuda al 107 o al 911. Si nadie responde en 2 minutos, avisa a la siguiente. Que el collar pite para que puedas decir «estoy bien» está en desarrollo.'],
      ['¿Cómo se carga el collar?', 'Con un cable USB-C. Cuánto dura la batería todavía no lo medimos, y hoy el collar no avisa cuando se está quedando sin carga: es una de las próximas mejoras.'], ['¿Puedo pausarlo o dejar de usarlo?', 'Sí. Un toque corto al botón pausa o reanuda la detección, y podés dejar de usarlo cuando quieras. Mientras está pausado no detecta caídas.'],
      ['¿Funciona fuera de casa?', 'Hoy no: el collar necesita estar cerca del receptor de la casa para que los avisos lleguen. Salir no es un problema ni genera alertas.'],
      ['¿Reemplaza un servicio de emergencia?', 'No. NiceCatch acompaña y avisa a la familia, pero no reemplaza a un servicio de emergencias ni a la atención médica. Ante una emergencia, llamá al 107 o al 911.']
    ];
    const FQI = [IC.wifi, IC.bell, IC.camoff, IC.list, IC.key, IC.alert, IC.battery, IC.pause, IC.home, IC.phonecall];
    const faqs = FAQ.map(([q, a], i) => ({ q, a, icon: FQI[i] || IC.help, abierta: S.faq === i, open: String(S.faq === i), signo: S.faq === i ? '−' : '+',
      toggle: () => this.setState({ faq: S.faq === i ? -1 : i }) }));

    const pausaVideo = () => { const v = document.getElementById('lp-hero-video'); if (v) { if (S.pausado) v.play(); else v.pause(); } this.setState({ pausado: !S.pausado }); };
    const pausaPareja = () => { const v = document.getElementById('lp-pareja-video'); if (v) { if (S.parejaPausada) v.play(); else v.pause(); } this.setState({ parejaPausada: !S.parejaPausada }); };
    return { t, langs, notaEn: false, pausaVideo, pausaPareja, parejaPausada: String(S.parejaPausada), parejaBoton: S.parejaPausada ? 'Reproducir' : 'Pausar', videoPausado: String(S.pausado), videoBoton: S.pausado ? 'Reproducir' : 'Pausar', menu: S.menu, menuOpen: String(S.menu), toggleMenu: () => this.setState({ menu: !S.menu }),
      pasos, paso: { ...PASOS[S.paso], icon: PIC[S.paso], flow: FLOW.map((f, k) => ({ ...f, flecha: k < 3, fondo: FON[S.paso] === k ? '#881230' : '#FFFFFF', color: FON[S.paso] === k ? '#FFFFFF' : '#661125', iconoFondo: FON[S.paso] === k ? 'rgba(255,255,255,.18)' : '#F7E9ED' })) }, perfiles, perfil, ciclo, faqs };
  }
}


document.addEventListener("DOMContentLoaded", () => {
  app = document.getElementById("app");
  tpl = document.getElementById("lp");
  comp = new Component({});
  render();
  // menú del celular: Escape lo cierra y devuelve el foco al botón; elegir una opción lo cierra
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && comp.state.menu) {
      comp.setState({ menu: false });
      const b = document.getElementById("lp-burger");
      if (b) b.focus();
    }
  });
  app.addEventListener("click", (e) => {
    if (comp.state.menu && e.target.closest("#lp-menu a")) comp.setState({ menu: false });
  });
  // quien pide menos movimiento: los videos arrancan en pausa (se pueden reproducir con el botón)
  if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) {
    ["lp-hero-video", "lp-pareja-video"].forEach((id) => { const v = document.getElementById(id); if (v) { v.autoplay = false; v.pause(); } });
    comp.setState({ pausado: true, parejaPausada: true });
  }
  if (location.hash) { const t = document.getElementById(location.hash.slice(1)); if (t) t.scrollIntoView(); }
});
