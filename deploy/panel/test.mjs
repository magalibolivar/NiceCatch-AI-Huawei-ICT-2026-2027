import assert from 'node:assert/strict';
import worker from './worker.mjs';
import {seal} from './login.mjs';
import {issue} from './private-session/sessions.mjs';
const origin='https://nicecatch.com.ar', key='a'.repeat(64);
const rows=new Map();let hits=0;
const db={prepare(sql){hits++;return {bind(...a){return {
  async run(){if(sql.startsWith('INSERT'))rows.set(a[0],{subject_ref:a[1],link_expires_at:a[2]});else if(sql.startsWith('UPDATE'))for(const row of rows.values())if(row.session_hash===a[1])row.revoked_at=a[0];},
  async first(){if(sql.startsWith('UPDATE')){const row=rows.get(a[2]);if(!row||row.session_hash||row.revoked_at||row.link_expires_at<=a[3])return null;row.session_hash=a[0];row.session_expires_at=a[1];return {subject_ref:row.subject_ref};}
    const row=[...rows.values()].find(x=>x.session_hash===a[0]&&!x.revoked_at&&x.session_expires_at>a[1]);return row?{subject_ref:row.subject_ref}:null;}
}}}}};
const env={PANEL_LOGIN_SIGNING_KEY:key,PANEL_SESSIONS:db};
const req=(path,method='GET',headers={},body,host=origin)=>worker.fetch(new Request(host+path,{method,headers,...(body!==undefined?{body:JSON.stringify(body)}:{})}),env);
let r=await req('/');
assert.equal(r.status,302);assert.equal(r.headers.get('location'),'/panel/');
r=await req('/panel/');
assert.equal(r.status,200);assert.match(await r.text(),/Ingresá al panel/);
assert.equal(r.headers.get('cache-control'),'no-store');
assert.equal((await req('/panel/api/yo')).status,401);
assert.equal(hits,0);
r=await req('/panel/demo/');
assert.match(await r.text(),/\/panel\/demo\/api\//);
for(const route of ['yo','resumen','alertas','actividad','actividad?periodo=mes','noches','recordatorios','permisos','accesos','sesiones']){
  r=await req('/panel/demo/api/'+route);assert.equal(r.status,200,route);assert.ok(await r.json());
  assert.equal((await req('/panel/api/'+route)).status,401);
}
assert.equal((await req('/panel/demo/api/canjear','POST')).status,405);
assert.equal((await req('/panel/api/issue','POST')).status,405);
assert.equal((await req('/.git/config')).status,404);
assert.equal(await (await req('/panel/','HEAD')).text(),'');
const headers={Origin:origin,'Content-Type':'application/json'};
assert.equal((await req('/panel/api/canjear','POST',{...headers,Origin:'https://other.example'},{token:'x'})).status,403);
assert.equal((await req('/panel/api/canjear','POST',headers,{token:'x'.repeat(2500)})).status,400);
assert.equal((await req('/panel/api/canjear','POST',headers,{token:'a'.repeat(43)+'.'+'a'.repeat(64)})).status,401);
assert.equal(hits,0,'forged link must not query D1');
const link=await issue(db,'synthetic-pilot'),signed=await seal(key,'link',link.link);
r=await req('/panel/api/canjear','POST',headers,{token:signed});
assert.equal(r.status,200);const set=r.headers.get('Set-Cookie');assert.match(set,/; Secure; HttpOnly; SameSite=Strict$/);
const session=set.split(';')[0];
assert.equal((await req('/panel/api/canjear','POST',headers,{token:signed})).status,401);
assert.equal((await req('/panel/api/yo','GET',{Cookie:session})).status,200);
assert.equal((await req('/panel/api/collar/estado','GET',{Cookie:session})).status,403);
assert.equal((await req('/panel/api/collar/simulaciones','GET',{Cookie:session})).status,403);
r=await req('/panel/','GET',{Cookie:session});assert.match(await r.text(),/Acceso autenticado de prueba/);
assert.equal((await req('/panel/api/alertas/demo-alerta-1/resolver','POST',{...headers,Cookie:session},{})).status,405);
assert.equal((await req('/panel/api/yo','GET',{Cookie:session+'; '+session})).status,401);
assert.equal((await req('/panel/api/yo','GET',{Cookie:session},undefined,'https://other.example')).status,404);
assert.equal((await req('/panel/api/salir','POST',{...headers,Cookie:session},{})).status,200);
assert.equal((await req('/panel/api/yo','GET',{Cookie:session})).status,401);
assert.match(await (await req('/panel/','GET',{Cookie:session})).text(),/Ingresá al panel/);
console.log('Panel auth: login first, gated API, signed one-use link, secure cookie, logout, isolated public demo OK');