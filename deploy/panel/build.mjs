// Build only the existing panel UI; never copy OBS data or real sessions.
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const src = new URL('../../nube/nicecatch/panel_web/index.html', import.meta.url);
const dist = new URL('./dist/', import.meta.url);
let html = readFileSync(src, 'utf8');
function replaceOnce(before, after) {
  if (html.split(before).length !== 2) throw new Error('Panel source changed; review demo adapter: ' + before);
  html = html.replace(before, after);
}
replaceOnce('<title>NiceCatch · Panel</title>', '<title>NiceCatch · Panel de prueba</title>');
replaceOnce('<body>', '<body><div role="note" style="padding:10px 18px;background:#661125;color:white;text-align:center;font:600 14px Montserrat,Arial,sans-serif">DEMO · Datos ficticios · Solo lectura · Sin conexión al collar ni a Telegram</div>');
replaceOnce('document.getElementById("salir").onclick = salir;', 'document.getElementById("salir").hidden = true;');
replaceOnce('el.querySelectorAll("[data-act]").forEach((b) => b.onclick = () => ACCIONES[b.dataset.act](b.dataset));',
  'el.querySelectorAll("[data-act]").forEach((b) => { if (["atender","confirmar","resolver","clasificar","permiso","cerrarSesion"].includes(b.dataset.act)) { b.disabled = true; b.title = "Acción deshabilitada en la demo"; } else b.onclick = () => ACCIONES[b.dataset.act](b.dataset); });');
mkdirSync(dist, { recursive: true });
writeFileSync(new URL('panel-html.mjs', dist), 'export default ' + JSON.stringify(html) + ';\n');
const demoHtml=html.replace('const API = BASE + "/api/";','const API = "/panel/demo/api/";');
if(demoHtml===html)throw new Error('Demo API anchor missing');
writeFileSync(new URL('panel-demo-html.mjs',dist),'export default '+JSON.stringify(demoHtml)+';\n');
const privateHtml=html
  .replace('document.getElementById("salir").hidden = true;','document.getElementById("salir").onclick = async () => { const r=await fetch(API+"salir",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:"{}"}); if(r.ok)location.replace("/panel/"); else alert("No se pudo cerrar la sesión."); };')
  .replace('Solo lectura','Solo lectura · Acceso autenticado de prueba')
  .replace('Sin conexión al collar ni a Telegram','Sin conexión al collar ni a Telegram <button id="pilot-exit" type="button" style="margin-left:10px">Cerrar sesión</button>')
  .replace('const raiz = document.getElementById("raiz");','const raiz = document.getElementById("raiz"); document.getElementById("pilot-exit").onclick=async()=>{ const r=await fetch("/panel/api/salir",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:"{}"});if(r.ok)location.replace("/panel/");else alert("No se pudo cerrar la sesión."); };');
if(privateHtml===html||!privateHtml.includes('pilot-exit'))throw new Error('Private panel anchors missing');
writeFileSync(new URL('panel-private-html.mjs',dist),'export default '+JSON.stringify(privateHtml)+';\n');
console.log('Panel de prueba generado: ' + fileURLToPath(src));
