/* NiceCatch — demo.
 * Lee window.NICECATCH_DEMO (data/ejemplos.js, generado por exportar_demo.py), reproduce la ventana
 * de 4 s que manda el collar y muestra qué decide cada versión. Sin dependencias ni build.
 * Además: la red v1 corre en el navegador (nicecatch_cnn.js + data/cnn_v1.js), modo presentación
 * (la historia en 4 pasos), cronómetro de 5 min y modo en vivo con el Master por USB (Web Serial). */
(function () {
  "use strict";

  var DATA = window.NICECATCH_DEMO;
  var HZ = 100, PRE = 150, N = 400, DUR = N / HZ;   // 4 s; el impacto en la muestra 150 (1,5 s)
  var COLORS = {
    serie: "#1b64be", serieTenue: "#b9c3cf", texto: "#191919", texto2: "#4a4a4a", grilla: "#e3e5e8",
    umbral: "#5f5f5f", confirmacion: "rgba(27,100,190,0.08)", quietud: "rgba(0,138,23,0.18)",
    cursor: "#b3261e", impacto: "#191919", caidaLibre: "rgba(242,166,0,0.28)"
  };
  var ACCION = {
    alert: "el collar y la IA coinciden",
    alert_collar: "la confirmó el collar (la IA la ve dudosa)",
    alert_ai: "la detectó la IA (el collar la había descartado)",
    alert_unverified: "la confirmó el collar, sin verificar por la IA",
    no_alert: "queda registrado, no se avisa a nadie"
  };

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function num(v, d) { return v.toFixed(d).replace(".", ","); }
  function pct(p) { return (p >= 0.995 && p < 1 ? num(p * 100, 1) : Math.round(p * 100)) + " %"; }
  function seg(i) { var t = (i - PRE) / HZ; return (t > 0 ? "+" : t < 0 ? "−" : "") + num(Math.abs(t), 2) + " s"; }

  if (!DATA || !DATA.ejemplos || !DATA.ejemplos.length) {
    document.body.insertBefore(el("p", "aviso",
      "No encuentro data/ejemplos.js. Generalo con: python demo/exportar_demo.py --fallalld <npz de FallAllD>"),
      document.body.firstChild);
    return;
  }

  // ------------------------------------------------------------------ gráficos (canvas)
  function Chart(canvas, opts) {
    this.c = canvas;
    this.o = opts;
    this.hover = -1;
    var self = this;
    this.tip = el("div", "tooltip");
    this.tip.hidden = true;
    canvas.parentNode.appendChild(this.tip);
    canvas.addEventListener("mousemove", function (ev) {
      var r = canvas.getBoundingClientRect();
      var x = ev.clientX - r.left;
      var i = Math.round((x - self.L) / (r.width - self.L - self.R) * (N - 1));
      self.hover = (i >= 0 && i < N) ? i : -1;
      self.draw();
    });
    canvas.addEventListener("mouseleave", function () { self.hover = -1; self.tip.hidden = true; self.draw(); });
  }
  Chart.prototype.L = 52;
  Chart.prototype.R = 62;
  Chart.prototype.set = function (serie, ymax, ff) { this.s = serie; this.ymax = ymax; this.ff = ff || []; };
  Chart.prototype.draw = function () {
    var c = this.c, o = this.o, s = this.s;
    if (!s) return;
    var dpr = window.devicePixelRatio || 1;
    var W = c.clientWidth, H = c.clientHeight;
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
      c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
    }
    var g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    var L = this.L, R = this.R, T = 6, B = 20, pw = W - L - R, ph = H - T - B, ymax = this.ymax;
    function X(i) { return L + i / (N - 1) * pw; }
    function Y(v) { return T + ph - Math.max(0, Math.min(v, ymax)) / ymax * ph; }

    // zonas: ventana de confirmación (y banda de quietud en la aceleración), caída libre
    g.fillStyle = COLORS.confirmacion;
    g.fillRect(X(PRE), T, X(N - 1) - X(PRE), ph);
    if (o.quietud) {
      g.fillStyle = COLORS.quietud;
      g.fillRect(X(PRE), Y(o.quietud[1]), X(N - 1) - X(PRE), Y(o.quietud[0]) - Y(o.quietud[1]));
    }
    if (o.caidaLibre) {
      g.fillStyle = COLORS.caidaLibre;
      for (var k = 0; k < this.ff.length; k++) g.fillRect(X(this.ff[k]) - pw / N / 2, T, pw / N + 0.5, ph);
    }
    // grilla y ejes (recesivos)
    g.font = "12px system-ui, sans-serif";
    g.fillStyle = COLORS.texto2;
    g.strokeStyle = COLORS.grilla;
    g.lineWidth = 1;
    g.textAlign = "right"; g.textBaseline = "middle";
    var step = niceStep(ymax);
    for (var v = 0; v <= ymax + 1e-9; v += step) {
      g.beginPath(); g.moveTo(L, Y(v) + 0.5); g.lineTo(L + pw, Y(v) + 0.5); g.stroke();
      g.fillText(fmtTick(v), L - 6, Y(v));
    }
    g.textAlign = "center"; g.textBaseline = "top";
    for (var t = -1.5; t <= 2.5 + 1e-9; t += 0.5) {
      var xi = X(PRE + t * HZ);
      g.fillText(t === 0 ? "impacto" : (t > 0 ? "+" : "−") + num(Math.abs(t), 1) + " s", xi, T + ph + 4);
    }
    // umbrales
    g.setLineDash([6, 4]);
    g.strokeStyle = COLORS.umbral;
    g.lineWidth = 1.5;
    (o.umbrales || []).forEach(function (u) {
      if (u.v > ymax) return;
      g.beginPath(); g.moveTo(L, Y(u.v)); g.lineTo(L + pw, Y(u.v)); g.stroke();
      // rótulo corto afuera del área de datos (a la derecha): no tapa la señal
      g.save(); g.setLineDash([]); g.textAlign = "left"; g.textBaseline = "middle";
      g.fillStyle = COLORS.texto; g.fillText(u.label, L + pw + 6, Y(u.v)); g.restore();
    });
    g.setLineDash([]);
    // impacto
    g.strokeStyle = COLORS.impacto; g.lineWidth = 2;
    g.beginPath(); g.moveTo(X(PRE), T); g.lineTo(X(PRE), T + ph); g.stroke();

    // la señal: completa en gris tenue, y en azul hasta el cursor
    var upto = state.cursor;
    line(g, s, 0, N - 1, X, Y, COLORS.serieTenue, 1.5);
    if (upto > 0) line(g, s, 0, Math.min(N - 1, Math.floor(upto)), X, Y, COLORS.serie, 2);
    // cursor
    if (upto > 0 && upto < N - 1) {
      g.strokeStyle = COLORS.cursor; g.lineWidth = 2;
      g.beginPath(); g.moveTo(X(upto), T); g.lineTo(X(upto), T + ph); g.stroke();
      var iv = Math.floor(upto);
      g.fillStyle = COLORS.cursor;
      g.beginPath(); g.arc(X(iv), Y(s[iv]), 4.5, 0, 2 * Math.PI); g.fill();
    }
    // hover
    if (this.hover >= 0) {
      var h = this.hover;
      g.strokeStyle = COLORS.texto; g.lineWidth = 1;
      g.beginPath(); g.moveTo(X(h) + 0.5, T); g.lineTo(X(h) + 0.5, T + ph); g.stroke();
      g.fillStyle = "#fff"; g.strokeStyle = COLORS.serie; g.lineWidth = 2;
      g.beginPath(); g.arc(X(h), Y(s[h]), 5, 0, 2 * Math.PI); g.fill(); g.stroke();
      this.tip.hidden = false;
      this.tip.textContent = seg(h) + " · " + num(s[h], o.dec) + " " + o.unidad;
      this.tip.style.left = X(h) + "px";
      this.tip.style.top = (c.offsetTop + Y(s[h])) + "px";
    }
  };
  function line(g, s, a, b, X, Y, color, w) {
    g.strokeStyle = color; g.lineWidth = w; g.lineJoin = "round"; g.lineCap = "round";
    g.beginPath();
    for (var i = a; i <= b; i++) { if (i === a) g.moveTo(X(i), Y(s[i])); else g.lineTo(X(i), Y(s[i])); }
    g.stroke();
  }
  function niceStep(max) {
    var raw = max / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p;
  }
  function fmtTick(v) { return Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : num(v, 1); }
  function niceMax(v, minimo) {
    var m = Math.max(v * 1.08, minimo), st = niceStep(m);
    return Math.ceil(m / st) * st;
  }

  // ------------------------------------------------------------------ estado y armado
  var state = { ej: null, cursor: 0, playing: false, t0: 0, revealed: false, timers: [] };
  var charts = {
    acc: new Chart($("g-acc"), {
      unidad: "g", dec: 2, quietud: [0.85, 1.15], caidaLibre: true,
      umbrales: [{ v: 0.6, label: "0,6 g" }, { v: 2.2, label: "2,2 g" }]
    }),
    giro: new Chart($("g-giro"), { unidad: "°/s", dec: 0, umbrales: [{ v: 150, label: "150 °/s" }] }),
    incl: new Chart($("g-incl"), { unidad: "°", dec: 0, umbrales: [{ v: 45, label: "45°" }] })
  };

  function maxOf(a) { var m = -Infinity; for (var i = 0; i < a.length; i++) if (a[i] > m) m = a[i]; return m; }

  function cargar(ej) {
    pararPlay();
    state.ej = ej;
    state.cursor = 0;
    state.revealed = false;
    var d = ej.derivadas, ms = ej.maquina_estados;
    var ff = [];
    for (var i = 0; i < PRE; i++) if (d.svm_g[i] < ms.caida_libre_g) ff.push(i);
    charts.acc.set(d.svm_g, niceMax(maxOf(d.svm_g), 3), ff);
    charts.giro.set(d.giro_dps, niceMax(maxOf(d.giro_dps), 200));
    charts.incl.set(d.inclinacion_deg, niceMax(maxOf(d.inclinacion_deg), 60));

    Array.prototype.forEach.call(document.querySelectorAll(".ejemplo"), function (b) {
      b.setAttribute("aria-pressed", b.dataset.id === ej.id ? "true" : "false");
    });
    if (location.hash !== "#" + ej.id) history.replaceState(null, "", "#" + ej.id);

    $("fuente").textContent = "Fuente: " + ej.fuente.texto;
    var v = $("verdad");
    v.textContent = "";
    v.appendChild(el("span", "rotulo", "Lo que pasó de verdad"));
    v.appendChild(el("strong", null, ej.verdad.texto));
    var quien = ej.fuente.tipo === "fallalld"
      ? (ej.fuente.actividad_es + " · persona " + ej.fuente.sujeto + " · actividad " + ej.fuente.actividad)
      : ej.fuente.tipo === "vivo" ? ej.fuente.detalle
      : (ej.fuente.etiqueta + " · " + ej.fuente.participante + " · toma " + ej.fuente.toma);
    v.appendChild(el("span", "detalle", "(" + quien + ")"));
    $("resumen").textContent = ej.resumen;
    tarjetasEsperando();
    actualizarEstado();
    dibujar();
  }

  function dibujar() { charts.acc.draw(); charts.giro.draw(); charts.incl.draw(); }

  function actualizarEstado() {
    var ej = state.ej, i = Math.min(N - 1, Math.floor(state.cursor)), d = ej.derivadas;
    $("reloj").textContent = seg(i);
    var fase;
    if (state.cursor <= 0) fase = "Listo para reproducir";
    else if (state.cursor >= N - 1) fase = "Fin de la ventana: decide cada versión";
    else if (i < PRE - 2) fase = d.svm_g[i] < ej.maquina_estados.caida_libre_g
      ? "Caída libre: la aceleración baja de 0,6 g" : "Antes del impacto";
    else if (i < PRE + 15) fase = ej.disparador
      ? "¡Impacto! Sin caída libre, la máquina no mira: el segundo disparador guarda la ventana"
      : "¡Impacto! El collar guarda la ventana y empieza a mirar";
    else if (ej.disparador) fase = "La ventana viaja a la IA (umbral 90 % por venir del segundo disparador)";
    else fase = "Las reglas miran 2,5 s: ¿queda quieta? ¿cambió la inclinación?";
    $("fase").textContent = fase;
    $("lecturas").textContent = state.cursor > 0
      ? "aceleración " + num(d.svm_g[i], 2) + " g · giro " + Math.round(d.giro_dps[i]) + " °/s · inclinación "
        + Math.round(d.inclinacion_deg[i]) + "°"
      : "";
  }

  // ------------------------------------------------------------------ reproducción
  function play() {
    if (state.playing) { pararPlay(); return; }
    if (state.cursor >= N - 1) { state.cursor = 0; tarjetasEsperando(); }
    state.playing = true;
    $("play").textContent = "⏸ Pausa";
    var vel = parseFloat($("velocidad").value) || 1;
    var start = performance.now() - state.cursor / HZ * 1000 / vel;
    function frame(now) {
      if (!state.playing) return;
      state.cursor = Math.min(N - 1, (now - start) / 1000 * vel * HZ);
      actualizarEstado(); dibujar();
      if (state.cursor >= N - 1) { pararPlay(); if (pres.on) pasoFinSenal(); else revelar(); return; }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
  function pararPlay() {
    state.playing = false;
    $("play").textContent = state.cursor >= N - 1 ? "↺ Repetir" : "▶ Reproducir";
  }
  function saltar() {
    state.playing = false;
    state.cursor = N - 1;
    pararPlay(); actualizarEstado(); dibujar(); revelar();
  }

  // ------------------------------------------------------------------ tarjetas
  var TARJETAS = [
    { k: "reglas", titulo: "1 · Solo reglas", quien: "máquina de estados del collar, sin IA" },
    { k: "ia_actual", titulo: "2 · IA (red de MindSpore, v1)", quien: "la que decide en Huawei Cloud y en el collar" },
    { k: "ia_ajustada", titulo: "3 · IA ajustada", quien: "versión corregida del modelo, si decidiera sola" },
    { k: "politica_final", titulo: "4 · Alerta final del sistema", quien: "lo que recibe el cuidador por Telegram", final: true }
  ];

  function tarjetasEsperando() {
    state.timers.forEach(clearTimeout); state.timers = [];
    state.revealed = false;
    var cont = $("tarjetas");
    cont.textContent = "";
    TARJETAS.forEach(function (t) {
      if (t.k === "ia_ajustada" && (!hayAjustado() || pres.on)) return;
      var c = el("article", "tarjeta esperando" + (t.final ? " final" : ""));
      c.id = "card-" + t.k;
      c.appendChild(el("h3", null, t.titulo));
      c.appendChild(el("div", "quien", t.quien));
      c.appendChild(el("div", "cuerpo", "Esperando el final de la ventana…"));
      cont.appendChild(c);
    });
  }

  function revelar() {
    if (state.revealed) return;
    state.revealed = true;
    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    TARJETAS.filter(function (t) { return $("card-" + t.k); }).forEach(function (t, n) {
      var f = function () { llenar(t); };
      if (reduce) f(); else state.timers.push(setTimeout(f, n * 450));
    });
  }

  function veredicto(alerta) {
    return el("span", "veredicto " + (alerta ? "alerta" : "no"), alerta ? "⚠ ALERTA" : "SIN ALERTA");
  }
  function acierto(alerta, esCaida) {
    if (esCaida == null) return el("div", "acierto nd", "En vivo: lo que pasó de verdad lo sabe quien lo hizo");
    var ok = alerta === esCaida;
    var txt = ok ? (alerta ? "✓ Acierta: avisa una caída real" : "✓ Acierta: no molesta por algo cotidiano")
      : (alerta ? "✗ Se equivoca: falsa alarma" : "✗ Se equivoca: se le pasa una caída");
    return el("div", "acierto " + (ok ? "bien" : "mal"), txt);
  }
  function barras(filas, umbral) {
    umbral = umbral || 0.5;
    var g = el("div", "barras");
    filas.forEach(function (f) {
      g.appendChild(el("span", null, f[0]));
      g.appendChild(el("span", "num", pct(f[1])));
      var b = el("div", "barra");
      b.setAttribute("role", "img");
      b.setAttribute("aria-label", f[0] + ": " + pct(f[1]) + " (umbral " + pct(umbral) + ")");
      var fill = el("span");
      fill.style.width = Math.max(0, Math.min(1, f[1])) * 100 + "%";
      b.appendChild(fill);
      var mk = el("i", "marca-umbral");
      mk.style.left = umbral * 100 + "%";
      mk.title = "umbral " + pct(umbral);
      b.appendChild(mk);
      g.appendChild(b);
    });
    return g;
  }

  function llenar(t) {
    var ej = state.ej, d = ej.decisiones, esCaida = ej.verdad.es_caida;
    var c = $("card-" + t.k);
    if (!c) return;
    c.className = "tarjeta revelada" + (t.final ? " final" : "") + (t.k === "ia_ajustada" && !d.ia_ajustada ? " ancha" : "");
    var body = el("div", "cuerpo");
    c.replaceChild(body, c.querySelector(".cuerpo"));

    if (t.k === "reglas" && !ej.maquina_estados.reglas.length) {
      body.appendChild(veredicto(d.reglas.alerta));
      body.appendChild(acierto(d.reglas.alerta, esCaida));
      body.appendChild(el("p", "detalle", (ej.maquina_estados.resultado === "sin_ventana" ? "No generó ventana: " : "")
        + ej.maquina_estados.motivo + "."));
      if (ej.disparador) {
        var dsp = el("div", "origen honesto", "Segundo disparador: " + ej.disparador.texto
          + ". No alarma por sí solo: solo le manda la ventana a la IA.");
        body.appendChild(dsp);
      }
    } else if (t.k === "reglas") {
      body.appendChild(veredicto(d.reglas.alerta));
      body.appendChild(acierto(d.reglas.alerta, esCaida));
      var ul = el("ul", "reglas");
      ej.maquina_estados.reglas.forEach(function (r) {
        var li = el("li");
        li.appendChild(el("span", r.cumple ? "ok" : "no", r.cumple ? "✓ " : "✗ "));
        li.appendChild(document.createTextNode(r.nombre + ": " + r.texto));
        ul.appendChild(li);
      });
      body.appendChild(ul);
      if (ej.fuente.tipo === "propio" && ej.fuente.firmware_confirmo != null) {
        body.appendChild(el("div", "origen", "En la grabación, el collar real "
          + (ej.fuente.firmware_confirmo ? "confirmó" : "no confirmó") + " la caída"
          + (ej.fuente.firmware_ia_aviso ? " y su IA avisó." : " y su IA no avisó.")));
      }
    } else if (t.k === "ia_actual") {
      var ia = ej.ia;
      body.appendChild(veredicto(d.ia_actual.alerta));
      body.appendChild(acierto(d.ia_actual.alerta, esCaida));
      var umbral = d.ia_actual.umbral || ia.umbral || 0.5;
      var filas = [["Red de MindSpore (decide)", ia.red]];
      if (ia.arboles != null) filas.push(["Árboles (línea base, no decide)", ia.arboles]);
      body.appendChild(barras(filas, umbral));
      var propia = ej.fuente.tipo === "propio";
      if (ej.fuente.tipo === "vivo") {
        body.appendChild(el("div", "origen honesto", "Calculada ahora en este navegador con la red v1 (la misma de la nube)"));
      } else {
        var o = el("div", "origen " + (ia.held_out ? "honesto" : "ojo"),
          ia.held_out ? (propia ? "✓ Modelo desplegado, entrenado solo con FallAllD: no vio estas tomas"
            : "✓ Held-out: " + ((ia.origen_texto && ia.origen_texto.red) || "estos modelos no vieron a esta persona al entrenar"))
            : "Ojo: modelo desplegado, que vio estos datos al entrenar (no es held-out)");
        body.appendChild(o);
      }
      var vivo = redEnNavegador(ej);
      if (vivo != null && ej.fuente.tipo !== "vivo") {
        body.appendChild(el("div", "origen", "Red v1 desplegada (vio a todas las personas), calculada ahora en este navegador: "
          + pct(vivo) + (ia.desplegado && ia.desplegado.red != null
            && Math.abs(ia.desplegado.red - vivo) < 0.001 ? " ✓ igual que en la nube" : "")));
      }
    } else if (t.k === "ia_ajustada") {
      if (!d.ia_ajustada) {
        body.appendChild(el("span", "veredicto nd", "Pendiente"));
        body.appendChild(el("p", "detalle", "Todavía no hay resultados validados del modelo ajustado. "
          + "Aparecen acá cuando modelo/comparar_versiones.py los genera y se vuelve a exportar la demo."));
      } else {
        body.appendChild(veredicto(d.ia_ajustada.alerta));
        body.appendChild(acierto(d.ia_ajustada.alerta, esCaida));
        body.appendChild(barras([["Ajustado", d.ia_ajustada.prob]]));
        var aj = ej.ia.ajustado || {};
        if (aj.nombre) body.appendChild(el("div", "origen", aj.nombre));
        if (aj.held_out != null) body.appendChild(el("div", "origen " + (aj.held_out ? "honesto" : "ojo"),
          aj.held_out ? "✓ Held-out: la persona evaluada no estuvo en el entrenamiento" : "Ojo: no es held-out"));
        if (aj.activada === false) body.appendChild(el("div", "origen ojo",
          "No pasó la regla de activación (modelo/comparar_versiones.py): el sistema sigue con la IA actual."
          + (aj.veredicto ? " " + aj.veredicto : "")));
        else if (aj.activada === true) body.appendChild(el("div", "origen honesto",
          "✓ Pasó la regla de activación de modelo/comparar_versiones.py"));
      }
    } else {
      var pf = d.politica_final;
      body.appendChild(veredicto(pf.alerta));
      body.appendChild(el("p", "detalle", (pf.alerta ? "Alerta: " : "Sin alerta: ") + (ej.disparador && pf.action === "alert_ai"
        ? "la detectó la IA con la ventana del segundo disparador" : (ACCION[pf.action] || pf.action))
        + ". Motivo: " + pf.reason + "."));
      body.appendChild(acierto(pf.alerta, esCaida));
      if (pf.alerta) body.appendChild(mensajeBot(ej, pf));
      if (d.politica_ajustada) {
        var pa = d.politica_ajustada;
        body.appendChild(el("p", "detalle", "Con la IA ajustada: " + (pa.alerta ? "⚠ ALERTA" : "SIN ALERTA")
          + " (" + (pa.acierta ? "✓ acierta" : "✗ se equivoca") + ")."));
      }
      var off = d.collar_sin_internet;
      if (off) body.appendChild(el("p", "detalle", "Sin Internet, el collar solo (reglas + su propia red): "
        + (off.alerta ? "⚠ ALERTA" : "SIN ALERTA") + " (" + (off.acierta ? "✓ acierta" : "✗ se equivoca") + ")."));
    }
  }


  // ------------------------------------------------------------------ red v1 en el navegador
  var MODELO = null;
  try {
    if (window.NiceCatchCNN && window.NICECATCH_CNN) MODELO = new window.NiceCatchCNN.Model(window.NICECATCH_CNN);
  } catch (e) { MODELO = null; }
  function redEnNavegador(ej) {
    if (!MODELO || !ej.senal || !ej.senal.muestras) return null;
    if (ej._redNav == null) ej._redNav = MODELO.predict(ej.senal.muestras, ej.senal.pre);
    return ej._redNav;
  }
  function hayAjustado() {
    return DATA.ejemplos.some(function (e) { return e.decisiones && e.decisiones.ia_ajustada; });
  }

  // ------------------------------------------------------------------ el mensaje que recibe la familia
  var CABEZA = {
    alert: "🚨 Caída detectada",
    alert_collar: "🚨 Posible caída (la confirmó el collar)",
    alert_ai: "🚨 Posible caída (la detectó la IA)",
    alert_unverified: "🚨 Posible caída (sin verificar por la IA)"
  };
  function mensajeBot(ej, pf) {
    var box = el("div", "mensaje-bot");
    box.appendChild(el("div", "mensaje-de", "Bot de NiceCatch → grupo de la familia (Telegram)"));
    var b = el("div", "burbuja");
    b.appendChild(el("strong", null, CABEZA[pf.action] || "Aviso"));
    b.appendChild(el("div", null, "Dispositivo: " + (ej.fuente.tipo === "vivo" ? "collar (en vivo)" : "collar-demo")));
    b.appendChild(el("div", null, "Ventana: " + (ej.fuente.ventana_id != null ? ej.fuente.ventana_id : ej.id)));
    if (pf.reason) b.appendChild(el("div", null, pf.reason.charAt(0).toUpperCase() + pf.reason.slice(1)));
    b.appendChild(el("div", "botones-bot", "[ Fue caída ]  [ No fue caída ]"));
    box.appendChild(b);
    return box;
  }

  // ------------------------------------------------------------------ modo presentación (la historia en 4 pasos)
  var pres = { on: false, paso: 0, ej: null };
  function ejemploHistoria() {
    return DATA.ejemplos.filter(function (e) { return e.disparador; })[0]
      || DATA.ejemplos.filter(function (e) { return e.caso === "a"; })[0] || DATA.ejemplos[0];
  }
  function textosHistoria(ej) {
    var ia = ej.decisiones.ia_actual, pf = ej.decisiones.politica_final;
    var quien = ej.fuente.tipo === "fallalld" ? " (FallAllD, persona " + ej.fuente.sujeto + ", caída simulada)" : "";
    return [
      { t: "Alguien se cae", d: (ej.fuente.actividad_es || ej.verdad.texto) + quien },
      { t: ej.maquina_estados.reglas.length ? (ej.decisiones.reglas.alerta ? "El collar la confirma" : "Las reglas del collar la descartan")
          : "Las reglas del collar no la ven", d: ej.maquina_estados.motivo || ej.decisiones.reglas.texto },
      { t: (ej.disparador ? "El segundo disparador se la manda a la IA: " : "La IA la revisa: ") + pct(ia.prob),
        d: ia.alerta ? "Es caída (umbral " + pct(ia.umbral || 0.5) + ")" : "No es caída (umbral " + pct(ia.umbral || 0.5) + ")" },
      { t: pf.alerta ? "Llega el aviso a la familia" : "No se molesta a nadie", d: pf.alerta ? "Por Telegram, con botones para confirmar" : "Queda registrado" }
    ];
  }
  function dibujarHistoria() {
    var box = $("historia"), pasos = textosHistoria(pres.ej);
    box.textContent = "";
    var ol = el("ol", "pasos");
    pasos.forEach(function (p, n) {
      var li = el("li", n + 1 < pres.paso ? "hecho" : n + 1 === pres.paso ? "actual" : "");
      li.appendChild(el("strong", null, p.t));
      if (n + 1 <= pres.paso) li.appendChild(el("span", null, p.d));
      ol.appendChild(li);
    });
    box.appendChild(ol);
    box.appendChild(el("p", "ayuda", pres.paso < 4 ? "→ siguiente paso · ← volver · Esc salir" : "Fin · ← volver · Esc salir"));
  }
  function irPaso(n) {
    pres.paso = Math.max(1, Math.min(4, n));
    cargar(pres.ej);
    var k = ["reglas", "ia_actual", "politica_final"];
    if (pres.paso === 1) { state.cursor = 0; play(); }
    else {
      state.playing = false; state.cursor = N - 1; pararPlay(); actualizarEstado(); dibujar();
      for (var i = 0; i < pres.paso - 1; i++) llenar(TARJETAS.filter(function (t) { return t.k === k[i]; })[0]);
      var c = $("card-" + k[pres.paso - 2]);
      if (c) {
        c.classList.add("foco");
        if (c.scrollIntoView) c.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
    dibujarHistoria();
  }
  function pasoFinSenal() { dibujarHistoria(); }
  function presentacion(on) {
    pres.on = on;
    document.body.classList.toggle("presentacion", on);
    $("historia").hidden = !on;
    $("btn-pres").setAttribute("aria-pressed", on ? "true" : "false");
    if (on) { pres.ej = ejemploHistoria(); irPaso(1); }
    else { cargar(state.ej); }
  }

  // ------------------------------------------------------------------ cronómetro (5 min de presentación)
  var crono = { t0: 0, acum: 0, corriendo: false, raf: 0 };
  function cronoTexto(ms) {
    var s = Math.floor(ms / 1000);
    return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
  }
  function cronoDibujar() {
    var ms = crono.acum + (crono.corriendo ? performance.now() - crono.t0 : 0), c = $("crono");
    c.hidden = false;
    c.querySelector(".tiempo").textContent = cronoTexto(ms);
    var s = ms / 1000;
    c.className = "crono" + (s >= 300 ? " fin" : s >= 285 ? " rojo" : s >= 240 ? " ambar" : "") + (crono.corriendo ? "" : " pausa");
    c.querySelector(".nota").textContent = s >= 300 ? "¡Tiempo!" : s >= 285 ? "Cerrá ya (meta 4:45)" : s >= 240 ? "Último minuto"
      : crono.corriendo ? "meta: terminar en 4:45" : "en pausa · C sigue · Shift+C reinicia";
    if (crono.corriendo) crono.raf = requestAnimationFrame(cronoDibujar);
  }
  function cronoToggle() {
    if (crono.corriendo) { crono.acum += performance.now() - crono.t0; crono.corriendo = false; }
    else { crono.t0 = performance.now(); crono.corriendo = true; }
    cancelAnimationFrame(crono.raf); cronoDibujar();
  }
  function cronoReset() { crono.acum = 0; crono.corriendo = false; cancelAnimationFrame(crono.raf); cronoDibujar(); }

  // ------------------------------------------------------------------ en vivo: el Master por USB (Web Serial)
  var vivo = { port: null, n: 0, ultimoEvento: null };
  function derivadasJS(w) {
    var b = [0, 0, 0], i;
    for (i = 0; i < 50; i++) { b[0] += w[i][0] / 50; b[1] += w[i][1] / 50; b[2] += w[i][2] / 50; }
    var bn = Math.max(Math.hypot(b[0], b[1], b[2]), 1e-6), out = { hz: HZ, svm_g: [], giro_dps: [], inclinacion_deg: [], vertical_g: [] };
    for (i = 0; i < w.length; i++) {
      var r = w[i], svm = Math.hypot(r[0], r[1], r[2]), vert = (r[0] * b[0] + r[1] * b[1] + r[2] * b[2]) / bn;
      out.svm_g.push(svm); out.giro_dps.push(Math.hypot(r[3], r[4], r[5])); out.vertical_g.push(vert);
      out.inclinacion_deg.push(Math.acos(Math.max(-1, Math.min(1, vert / Math.max(svm, 1e-6)))) * 180 / Math.PI);
    }
    return out;
  }
  var MOTIVO_VIVO = {
    fall_confirmed: "las reglas del collar confirmaron la caída (quieta e inclinada después del impacto)",
    false_alarm_not_still: "las reglas del collar la descartaron (no quedó quieta o no cambió la inclinación)",
    ai_trigger: "la máquina de estados no la tomó; la mandó el segundo disparador"
  };
  function ejemploVivo(msg) {
    var NC = window.NiceCatchCNN, rows = NC.decodeWindow(msg), w = NC.alignWindow(rows, msg.pre);
    var p = MODELO.predict(rows, msg.pre), confirmada = msg.outcome === "fall_confirmed";
    var umbral = msg.outcome === "ai_trigger" ? Math.max(MODELO.threshold, NC.AI_TRIGGER_THRESHOLD) : MODELO.threshold;
    var pf = NC.decide(p, msg.outcome, MODELO.threshold);
    var hora = new Date().toLocaleTimeString("es-AR");
    return {
      id: "vivo_" + msg.id + "_" + (++vivo.n), caso: "▶", titulo: "En vivo: ventana " + msg.id + " (" + hora + ")",
      resumen: "Ventana " + msg.id + " recibida del Master a las " + hora + ". La red v1 la evaluó en este navegador.",
      fuente: { tipo: "vivo", texto: "En vivo: collar NiceCatch por USB (Master)", detalle: "ventana " + msg.id + " · " + hora,
        ventana_id: msg.id },
      verdad: { es_caida: null, texto: "En vivo desde el collar" },
      senal: { hz: HZ, n: N, pre: PRE, muestras: w },
      derivadas: derivadasJS(w),
      maquina_estados: { resultado: msg.outcome, confirmada: confirmada, reglas: [], motivo: MOTIVO_VIVO[msg.outcome] || msg.outcome,
        caida_libre_g: 0.6, impacto_g: 2.2 },
      disparador: msg.outcome === "ai_trigger" ? { texto: "mandó la ventana el segundo disparador", umbral: 0.9 } : null,
      ia: { umbral: umbral, decide: "red", red: p, arboles: null, held_out: false },
      decisiones: {
        reglas: { alerta: confirmada, texto: MOTIVO_VIVO[msg.outcome] },
        ia_actual: { alerta: p >= umbral, prob: p, umbral: umbral },
        ia_ajustada: null, politica_final: pf, politica_ajustada: null, collar_sin_internet: null
      }
    };
  }
  function vivoEstado(txt) { $("vivo-estado").hidden = false; $("vivo-estado").textContent = txt; }
  function vivoLinea(line) {
    line = line.trim();
    if (line.charAt(0) !== "{") return;
    var msg;
    try { msg = JSON.parse(line); } catch (e) { return; }
    if (msg.type === "window") {
      if (!MODELO) { vivoEstado("Llegó una ventana pero falta data/cnn_v1.js: regenerá la demo"); return; }
      try {
        var ej = ejemploVivo(msg);
        DATA.ejemplos.push(ej);
        agregarBoton(ej, DATA.ejemplos.length);
        if (pres.on) presentacion(false);
        cargar(ej); play();
        vivoEstado("Ventana " + msg.id + " recibida · red v1: " + pct(ej.ia.red));
      } catch (e) { vivoEstado("No pude leer la ventana " + msg.id + ": " + e.message); }
    } else if (msg.type === "window_incomplete") {
      vivoEstado("Ventana " + msg.id + " incompleta (" + msg.received + " de " + msg.expected + " partes)");
    } else if (msg.type === "event") {
      vivo.ultimoEvento = msg;
      vivoEstado("Evento del collar: " + msg.event + " · pico " + num(msg.peak_impact_svm_g || 0, 1) + " g");
    } else if (msg.type === "link") {
      vivoEstado(msg.paired ? "Collar vinculado con el Master" : "Esperando al collar…");
    }
  }
  function conectarVivo() {
    if (!("serial" in navigator)) {
      vivoEstado("Este navegador no tiene Web Serial: usá Chrome o Edge de escritorio (y si no aparece, abrí la demo "
        + "con «python -m http.server» en vez de doble clic).");
      return;
    }
    navigator.serial.requestPort().then(function (port) {
      vivo.port = port;
      return port.open({ baudRate: 115200 }).then(function () {
        vivoEstado("Conectado al Master. Esperando ventanas…");
        $("btn-vivo").setAttribute("aria-pressed", "true");
        var reader = port.readable.pipeThrough(new TextDecoderStream()).getReader(), buf = "";
        function leer() {
          return reader.read().then(function (r) {
            if (r.done) { vivoEstado("Se desconectó el Master"); return; }
            buf += r.value;
            var lines = buf.split("\n");
            buf = lines.pop();
            lines.forEach(vivoLinea);
            return leer();
          });
        }
        return leer();
      });
    }).catch(function (e) { vivoEstado("No se conectó: " + e.message); });
  }
  window.NICECATCH_VIVO_LINEA = vivoLinea;   // para probar sin hardware (test_demo.py)

  // ------------------------------------------------------------------ selector, teclado, pie
  var nav = $("ejemplos");
  function agregarBoton(ej, n) {
    var b = el("button", "ejemplo");
    b.type = "button";
    b.dataset.id = ej.id;
    b.appendChild(el("span", "letra", ej.caso.toUpperCase()));
    b.appendChild(document.createTextNode(ej.titulo));
    b.appendChild(el("span", "chip", (ej.fuente.tipo === "fallalld" ? "FallAllD" : ej.fuente.tipo === "vivo" ? "En vivo"
      : "Toma propia") + " · " + ej.verdad.texto + (n <= 9 ? " · tecla " + n : "")));
    b.addEventListener("click", function () { if (pres.on) presentacion(false); cargar(ej); });
    nav.appendChild(b);
  }
  DATA.ejemplos.forEach(function (ej, n) { agregarBoton(ej, n + 1); });
  $("play").addEventListener("click", play);
  $("saltar").addEventListener("click", saltar);
  $("btn-pres").addEventListener("click", function () { presentacion(!pres.on); });
  $("btn-crono").addEventListener("click", cronoToggle);
  $("crono").addEventListener("dblclick", cronoReset);
  $("btn-vivo").addEventListener("click", conectarVivo);
  document.addEventListener("keydown", function (ev) {
    if (ev.target && /^(SELECT|INPUT|TEXTAREA)$/.test(ev.target.tagName)) return;
    if (ev.key === "c" || ev.key === "C") { if (ev.shiftKey) cronoReset(); else cronoToggle(); return; }
    if (ev.key === "p" || ev.key === "P") { presentacion(!pres.on); return; }
    if (pres.on) {
      if (ev.key === "Escape") presentacion(false);
      else if (ev.key === "ArrowRight" || ev.key === "PageDown" || ev.key === "Enter") { ev.preventDefault(); irPaso(pres.paso + 1); }
      else if (ev.key === "ArrowLeft" || ev.key === "PageUp") { ev.preventDefault(); irPaso(pres.paso - 1); }
      return;
    }
    if (ev.key === " " && ev.target.tagName !== "BUTTON") { ev.preventDefault(); play(); }
    var k = parseInt(ev.key, 10);
    if (k >= 1 && k <= DATA.ejemplos.length) cargar(DATA.ejemplos[k - 1]);
  });
  window.addEventListener("resize", dibujar);
  window.addEventListener("hashchange", function () {
    var e = DATA.ejemplos.filter(function (x) { return "#" + x.id === location.hash; })[0];
    if (e && e !== state.ej) cargar(e);
  });

  $("notas").textContent = (DATA.notas || []).join(" · ")
    + (DATA.generado ? " · Generado el " + DATA.generado.slice(0, 10) : "");
  var tipos = {};
  DATA.ejemplos.forEach(function (e) { tipos[e.fuente.tipo] = true; });
  $("metodo").textContent = "Probabilidades «held-out»: cada persona se evalúa con modelos que no la vieron al entrenar "
    + "(validación dejando una persona afuera). Decide la red de MindSpore (v1); los árboles son la línea base. "
    + "Umbral de la IA: 50 %, y 90 % para las ventanas del segundo disparador. "
    + (tipos.fallalld ? "FallAllD: caídas simuladas por voluntarios en laboratorio, con otro sensor; no son pruebas con "
      + "adultos mayores ni con nuestro collar. " : "")
    + (tipos.propio ? "Tomas propias: caídas actuadas con el collar NiceCatch. " : "");

  var hash0 = location.hash;
  var inicial = DATA.ejemplos.filter(function (e) { return "#" + e.id === hash0; })[0] || DATA.ejemplos[0];
  cargar(inicial);
  if (hash0 === "#presentacion") presentacion(true);
  if (!("serial" in navigator)) $("btn-vivo").title = "Necesita Chrome o Edge de escritorio (Web Serial)";
})();
