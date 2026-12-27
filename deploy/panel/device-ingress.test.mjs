import assert from 'node:assert/strict';
import worker from './worker.mjs';
import {DEVICE_PATH,eventFromDevice,handleDevice} from './device-ingress.mjs';
import {sha256} from './huawei-probe.mjs';
let DatabaseSync;try{({DatabaseSync}=await import('node:sqlite'));}catch(e){if(e.code!=='ERR_UNKNOWN_BUILTIN_MODULE')throw e;}
const now=Date.UTC(2026,11,27,2),key='a'.repeat(64);
const sqlite=DatabaseSync?new DatabaseSync(':memory:'):null;sqlite?.exec('CREATE TABLE device_ingress_rate(device_id TEXT PRIMARY KEY,last_ms INTEGER NOT NULL)');const fallback=new Map();
const db={prepare(sql){return {bind(...args){return {async first(){if(sqlite)return sqlite.prepare(sql).get(...args)??null;const [id,at,min]=args;if(fallback.has(id)&&fallback.get(id)>min)return null;fallback.set(id,at);return {device_id:id}}}}}}};
const env={NC_DEVICE_SHA256:await sha256(key),NC_DEVICE_EXPIRES_AT:new Date(now+3600000).toISOString(),NC_DEVICE_HU_AK:'test-ak',NC_DEVICE_HU_SK:'test-sk',PANEL_SESSIONS:db};
const body={device_id:'nicecatch-sim-001',message:{type:'status',active:true}};
const endpoint='https://nicecatch.com.ar'+DEVICE_PATH;
const req=(value=body,token=key,url=endpoint,method='POST')=>new Request(url,{method,headers:{authorization:'Bearer '+token,'content-type':'application/json'},...(method==='POST'?{body:JSON.stringify(value)}:{})});
let calls=0;
const fetchImpl=async (url,opts)=>{
  calls++;assert.match(url,/nicecatch%3Alatest\/invocations$/);
  assert.deepEqual(JSON.parse(opts.body),eventFromDevice(body));
  assert.match(opts.headers.authorization,/^SDK-HMAC-SHA256 Access=test-ak, SignedHeaders=content-type;host;x-sdk-date, Signature=[a-f0-9]{64}$/);
  return Response.json({statusCode:200,isBase64Encoded:false,body:JSON.stringify({device_id:'nicecatch-sim-001',type:'status',stored:true})});
};
for(const r of [req(body,'b'.repeat(64)),req(body,key,endpoint+'?x=1'),req(body,key,endpoint,'GET'),req(body,key,'https://nicecatch-panel.montiel-matias.workers.dev'+DEVICE_PATH)])assert.equal((await handleDevice(r,env,{now,fetchImpl})).status,404);
for(const x of [{...body,message:{type:'event',event:'sos'}},{...body,device_id:'other'},{...body,notify_data:{}},{...body,message:{type:'status',active:true,extra:'x'.repeat(2000)}}])assert.equal((await handleDevice(req(x),env,{now,fetchImpl})).status,400);
assert.equal(calls,0);assert.equal(sqlite?sqlite.prepare('SELECT count(*) n FROM device_ingress_rate').get().n:fallback.size,0);
assert.equal((await handleDevice(req(),{...env,NC_DEVICE_HU_SK:''},{now,fetchImpl})).status,503);
let r=await handleDevice(req(),env,{now,fetchImpl});assert.deepEqual(await r.json(),{ok:true,device_id:'nicecatch-sim-001',type:'status',stored:true});
assert.equal((await handleDevice(req(),env,{now:now+1000,fetchImpl})).status,429);
assert.equal((await handleDevice(req(),env,{now:now+16000,fetchImpl})).status,200);
assert.equal(calls,2);
assert.equal((await handleDevice(req(),env,{now:now+3600001,fetchImpl})).status,404);
assert.equal((await worker.fetch(req(),{})).status,404);
assert.equal((await handleDevice(req(),env,{now:now+32000,fetchImpl:async()=>Response.json({error_msg:'private'},{status:403})})).status,502);
console.log('Device ingress: fixed device, status only, authentication, bounded body, rate limit, signed Huawei call and sanitized errors OK');

