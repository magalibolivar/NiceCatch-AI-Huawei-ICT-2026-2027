// Restricted, temporary diagnostic: no public API proxy or production invocation.
const HOST = 'functiongraph.sa-brazil-1.myhuaweicloud.com';
export const PROBE_PATH = '/__nicecatch_huawei_probe';
const WORKER_HOST = 'nicecatch-panel.montiel-matias.workers.dev';
const encoder = new TextEncoder();
const hex = bytes => Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2,'0')).join('');
export async function sha256(value) { return hex(await crypto.subtle.digest('SHA-256',encoder.encode(value))); }
const sdkDate = time => new Date(time).toISOString().replace(/[:-]|\.\d{3}/g,'');
const escapeSegment = str => encodeURIComponent(str).replace(/[!'()*]/g, c => '%' + c.charCodeAt(0).toString(16).toUpperCase());
export function canonicalURI(path) {
  const encoded = path.split('/').map(segment=>escapeSegment(decodeURIComponent(segment))).join('/');
  return encoded.endsWith('/') ? encoded : encoded+'/';
}
export async function canonicalRequest(method, path, query, headers, body) {
  const normalized = Object.entries(headers).map(([k,v])=>[k.toLowerCase(),String(v).trim().replace(/\s+/g,' ')]).sort(([a],[b])=>a.localeCompare(b));
  return [method,canonicalURI(path),query,normalized.map(([k,v])=>k+':'+v+'\n').join(''),normalized.map(([k])=>k).join(';'),await sha256(body)].join('\n');
}
export async function signProbe(projectId, ak, sk, now) {
  if (!/^[a-z0-9]{32}$/i.test(projectId) || !ak || !sk) throw new Error('configuration');
  const urn = 'urn:fss:sa-brazil-1:'+projectId+':function:default:nicecatch-panel-probe:latest';
  const path = '/v2/'+projectId+'/fgs/functions/'+encodeURIComponent(urn)+'/invocations';
  const body = JSON.stringify({httpMethod:'GET',path:'/panel/api/health'});
  const date = sdkDate(now);
  const headers = {'content-type':'application/json','host':HOST,'x-sdk-date':date};
  const signed = 'content-type;host;x-sdk-date';
  const requestHash = await sha256(await canonicalRequest('POST',path,'',headers,body));
  const key = await crypto.subtle.importKey('raw',encoder.encode(sk),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const signature = hex(await crypto.subtle.sign('HMAC',key,encoder.encode('SDK-HMAC-SHA256\n'+date+'\n'+requestHash)));
  headers.authorization = 'SDK-HMAC-SHA256 Access='+ak+', SignedHeaders='+signed+', Signature='+signature;
  return {url:'https://'+HOST+path,headers,body};
}
const response = (data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex, nofollow','Referrer-Policy':'no-referrer'}});
function sameHash(a,b) {
  if(!/^[a-f0-9]{64}$/.test(a)||!/^[a-f0-9]{64}$/.test(b)) return false;
  let diff=0; for(let i=0;i<64;i++) diff|=a.charCodeAt(i)^b.charCodeAt(i);
  return diff===0;
}
export async function handleProbe(req,env={},options={}) {
  const now=options.now??Date.now(), expiry=Date.parse(env.HU_PROBE_EXPIRES_AT||'');
  const url = new URL(req.url), token=req.headers.get('authorization')?.match(/^Bearer ([a-f0-9]{64})$/)?.[1];
  const denied=()=>response({error:'No encontrado'},404);
  if (url.hostname!==WORKER_HOST || url.pathname!==PROBE_PATH || url.search || req.method!=='POST' ||
      !Number.isFinite(expiry) || now>=expiry || expiry-now>2*60*60*1000 || !token ||
      !sameHash(await sha256(token),env.HU_PROBE_AUTH_SHA256||'')) return denied();
  // Some HTTP runtimes represent a zero-byte POST as a non-null stream.
  // Authenticate first; reject the first nonempty chunk, without buffering or forwarding it.
  if(req.body!==null) {
    const reader=req.body.getReader();
    try {
      let empty=false;
      for(let i=0;i<4;i++) {
        const {done,value}=await reader.read();
        if(done) { empty=true; break; }
        if(value?.byteLength) break;
      }
      if(!empty) { void reader.cancel().catch(()=>{}); return denied(); }
    } catch { return denied(); }
    finally { reader.releaseLock(); }
  }
  if(!env.HU_PROBE_PROJECT_ID || !env.HU_PROBE_AK || !env.HU_PROBE_SK) return response({ok:false,error:'missing_configuration'},503);
  try {
    const signed=await signProbe(env.HU_PROBE_PROJECT_ID,env.HU_PROBE_AK,env.HU_PROBE_SK,now);
    const upstream=await (options.fetchImpl??fetch)(signed.url,{method:'POST',headers:signed.headers,body:signed.body,redirect:'error',signal:AbortSignal.timeout(10000)});
    if(!upstream.ok) {
      let code; try { const e=await upstream.json(); if(typeof e.error_code==='string'&&/^[A-Za-z0-9_.-]{1,64}$/.test(e.error_code)) code=e.error_code; } catch {}
      return response({ok:false,error:'upstream_http',httpStatus:upstream.status,...(code?{code}:{})},502);
    }
    const funcError=upstream.headers.get('x-func-err-code');
    if((funcError && funcError!=='0') || upstream.headers.get('x-is-func-err')==='true') return response({ok:false,error:'function_error'},502);
    let parsed=await upstream.json();
    if(typeof parsed.result==='string') parsed=JSON.parse(parsed.result);
    if(parsed.statusCode!==200 || parsed.isBase64Encoded!==false || typeof parsed.body!=='string') return response({ok:false,error:'invalid_probe_response'},502);
    const body=JSON.parse(parsed.body);
    if(body.ok!==true || body.source!=='huaweicloud-functiongraph' || body.mode!=='probe') return response({ok:false,error:'unexpected_probe_response'},502);
    return response({ok:true,source:'huaweicloud-functiongraph',mode:'probe',httpStatus:upstream.status,functionStatus:parsed.statusCode});
  } catch { return response({ok:false,error:'probe_failed'},502); }
}
