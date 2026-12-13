/* NiceCatch — la red 1D (v1, MindSpore) corriendo en el navegador.
 * Port de nube/nicecatch/cnn.py (canales + inferencia) y de nube/nicecatch/policy.py decide().
 * Los pesos vienen de data/cnn_v1.js (window.NICECATCH_CNN, copia de nube/nicecatch/cnn.json).
 * test_demo.py verifica con Node que da lo mismo que Python.
 * Sirve en el navegador (window.NiceCatchCNN) y en Node (module.exports). */
(function (root) {
  "use strict";

  var WIN = 400, PRE = 150, BASELINE = 50, DOWNSAMPLE = 2, STEPS = WIN / DOWNSAMPLE;
  var AI_TRIGGER = "ai_trigger", AI_TRIGGER_THRESHOLD = 0.9, CONFIRMED = "fall_confirmed";

  /* Lleva la ventana a 400 muestras con el impacto en la 150 (repite los bordes si falta). */
  function alignWindow(sig, pre) {
    var out = new Array(WIN), n = sig.length;
    for (var i = 0; i < WIN; i++) {
      var k = Math.min(n - 1, Math.max(0, i + (pre - PRE)));
      out[i] = sig[k];
    }
    return out;
  }

  /* sig: 400 filas [ax, ay, az (g), gx, gy, gz (°/s)] → 4 canales × 200 pasos (50 Hz). */
  function channels(sig) {
    var svm = new Float64Array(WIN), gm = new Float64Array(WIN), vert = new Float64Array(WIN),
      tilt = new Float64Array(WIN), b = [0, 0, 0], i, r;
    for (i = 0; i < BASELINE; i++) { b[0] += sig[i][0]; b[1] += sig[i][1]; b[2] += sig[i][2]; }
    b = b.map(function (v) { return v / BASELINE; });
    var bnorm = Math.max(Math.sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2]), 1e-6);
    var bn = b.map(function (v) { return v / bnorm; });
    for (i = 0; i < WIN; i++) {
      r = sig[i];
      svm[i] = Math.sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2]);
      gm[i] = Math.sqrt(r[3] * r[3] + r[4] * r[4] + r[5] * r[5]);
      vert[i] = r[0] * bn[0] + r[1] * bn[1] + r[2] * bn[2];
      var c = vert[i] / Math.max(svm[i], 1e-6);
      tilt[i] = Math.acos(Math.min(1, Math.max(-1, c))) * 180 / Math.PI;
    }
    return [svm, gm, tilt, vert].map(function (s) {
      var o = new Float64Array(STEPS);
      for (var j = 0; j < STEPS; j++) o[j] = (s[2 * j] + s[2 * j + 1]) / 2;
      return o;
    });
  }

  /* x: C filas de largo L; w[o][c][k]; padding k//2 (correlación, como MindSpore/PyTorch). */
  function conv1d(x, w, bias) {
    var O = w.length, C = x.length, L = x[0].length, K = w[0][0].length, P = Math.floor(K / 2), out = [];
    for (var o = 0; o < O; o++) {
      var y = new Float64Array(L);
      for (var t = 0; t < L; t++) {
        var acc = bias[o];
        for (var c = 0; c < C; c++) {
          var wc = w[o][c], xc = x[c];
          for (var k = 0; k < K; k++) {
            var idx = t + k - P;
            if (idx >= 0 && idx < L) acc += wc[k] * xc[idx];
          }
        }
        y[t] = acc;
      }
      out.push(y);
    }
    return out;
  }
  function relu(x) { return x.map(function (r) { return r.map(function (v) { return v > 0 ? v : 0; }); }); }
  function pool2(x) {
    return x.map(function (r) {
      var L = Math.floor(r.length / 2), o = new Float64Array(L);
      for (var i = 0; i < L; i++) o[i] = Math.max(r[2 * i], r[2 * i + 1]);
      return o;
    });
  }
  function dense(w, b, z) {
    return w.map(function (row, i) {
      var s = b[i];
      for (var j = 0; j < row.length; j++) s += row[j] * z[j];
      return s;
    });
  }

  function Model(spec) {
    if (!spec || spec.format !== "nicecatch-cnn-v1") throw new Error("cnn.json no es nicecatch-cnn-v1");
    this.spec = spec;
    this.p = spec.params;
    this.threshold = spec.threshold;
  }
  Model.prototype.logit = function (sig, pre) {
    var p = this.p, m = this.spec.norm_mean, sd = this.spec.norm_std;
    var ch = channels(alignWindow(sig, pre)).map(function (r, c) {
      return r.map(function (v) { return (v - m[c]) / sd[c]; });
    });
    var h = pool2(relu(conv1d(ch, p["conv1.w"], p["conv1.b"])));
    h = pool2(relu(conv1d(h, p["conv2.w"], p["conv2.b"])));
    h = relu(conv1d(h, p["conv3.w"], p["conv3.b"]));
    var z = h.map(function (r) { var s = 0; for (var i = 0; i < r.length; i++) s += r[i]; return s / r.length; })
      .concat(h.map(function (r) { var mx = -Infinity; for (var i = 0; i < r.length; i++) if (r[i] > mx) mx = r[i]; return mx; }));
    z = dense(p["fc1.w"], p["fc1.b"], z).map(function (v) { return v > 0 ? v : 0; });
    return dense(p["fc2.w"], p["fc2.b"], z)[0];
  };
  Model.prototype.predict = function (sig, pre) { return 1 / (1 + Math.exp(-this.logit(sig, pre))); };

  /* Mensaje {"type":"window"} del Master → filas en g y °/s. */
  function decodeWindow(msg) {
    var bin = typeof atob === "function" ? atob(msg.data) : Buffer.from(msg.data, "base64").toString("binary");
    var n = msg.n, ga = msg.accel_lsb_per_g, gg = msg.gyro_lsb_per_dps, rows = [];
    if (bin.length < n * 12) throw new Error("ventana incompleta: " + bin.length + " bytes de " + n * 12);
    for (var i = 0; i < n; i++) {
      var r = [];
      for (var a = 0; a < 6; a++) {
        var o = (i * 6 + a) * 2, v = bin.charCodeAt(o) | (bin.charCodeAt(o + 1) << 8);
        if (v >= 32768) v -= 65536;
        r.push(a < 3 ? v / ga : v / gg);
      }
      rows.push(r);
    }
    return rows;
  }

  /* Igual que nicecatch/policy.py decide() (sin umbral de urgencia: toda alerta de la IA es urgente). */
  function decide(p, outcome, threshold) {
    var confirmed = outcome === CONFIRMED;
    if (outcome === AI_TRIGGER) threshold = Math.max(threshold, AI_TRIGGER_THRESHOLD);
    if (p == null) return confirmed ? { action: "alert_unverified", alerta: true } : { action: "no_alert", alerta: false };
    var pct = (p >= 0.995 && p < 1 ? (p * 100).toFixed(1) : String(Math.round(p * 100))) + "%";
    if (confirmed && p >= threshold) return { action: "alert", alerta: true, reason: "el collar y la IA coinciden: caída (" + pct + ")" };
    if (confirmed) return { action: "alert_collar", alerta: true, reason: "el collar confirmó la caída; la IA la ve dudosa (" + pct + ")" };
    if (p >= threshold) return { action: "alert_ai", alerta: true, reason: outcome === AI_TRIGGER
      ? "las reglas del collar no la vieron; el segundo disparador mandó la ventana y la IA la clasifica como caída (" + pct + ")"
      : "el collar no la confirmó, pero la IA la clasifica como caída (" + pct + ")" };
    return { action: "no_alert", alerta: false, reason: "el collar la descartó y la IA también (" + pct + " < " + Math.round(threshold * 100) + "%)" };
  }

  var api = { Model: Model, channels: channels, alignWindow: alignWindow, decodeWindow: decodeWindow, decide: decide,
    AI_TRIGGER_THRESHOLD: AI_TRIGGER_THRESHOLD };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.NiceCatchCNN = api;
})(this);
