import assert from 'node:assert/strict';
import {canonicalURI,canonicalRequest,sha256,signProbe,handleProbe,PROBE_PATH} from './huawei-probe.mjs';
const vector=await canonicalRequest('GET','/v1/77b6a44cba5143ab91d13ab9a8ff44fd/vpcs','limit=2&marker=13551d6b-755d-4757-b956-536f674975c0',{'Content-Type':'application/json','Host':'service.region.example.com','X-Sdk-Date':'20191115T033655Z'},'');
assert.equal(await sha256(vector),'b25362e603ee30f4f25e7858e8a7160fd36e803bb2dfe206278659d71a9bcd7a');
assert.equal(canonicalURI('/urn:fss:example'),'/urn%3Afss%3Aexample/');
assert.equal(canonicalURI('/urn%3Afss%3Aexample'),'/urn%3Afss%3Aexample/');
const now=Date.UTC(2026,11,26,19,0),token='a'.repeat(64);
const env={HU_PROBE_PROJECT_ID:'0123456789abcdef0123456789abcdef',HU_PROBE_AK:'test-ak',HU_PROBE_SK:'test-secret',HU_PROBE_AUTH_SHA256:await sha256(token),HU_PROBE_EXPIRES_AT:new Date(now+60_000).toISOString()};
const endpoint='https://nicecatch-panel.montiel-matias.workers.dev'+PROBE_PATH;
let calls=0;
const fetchImpl=async (url,opts)=>{
  calls++; assert.match(url,/^https:\/\/functiongraph\.sa-brazil-1\.myhuaweicloud\.com\/v2\/[a-f0-9]{32}\/fgs\/functions\/urn%3Afss%3Asa-brazil-1%3A.*nicecatch-panel-probe%3Alatest\/invocations$/);
  assert.equal(opts.method,'POST'); assert.equal(opts.redirect,'error');
  assert.deepEqual(JSON.parse(opts.body),{httpMethod:'GET',path:'/panel/api/health'});
  assert.match(opts.headers.authorization,/^SDK-HMAC-SHA256 Access=test-ak, SignedHeaders=content-type;host;x-sdk-date, Signature=[a-f0-9]{64}$/);
  return Response.json({statusCode:200,isBase64Encoded:false,body:JSON.stringify({ok:true,source:'huaweicloud-functiongraph',mode:'probe'})});
};
const request=(url=endpoint,auth=token,method='POST')=>new Request(url,{method,headers:auth?{authorization:'Bearer '+auth}:{}});
for(const req of [request(endpoint,''),request(endpoint,'b'.repeat(64)),request(endpoint,token,'GET'),request(endpoint+'?x=1'),request('https://nicecatch.com.ar'+PROBE_PATH),new Request(endpoint,{method:'POST',headers:{authorization:'Bearer '+token},body:'{}'})]){
  assert.equal((await handleProbe(req,env,{now,fetchImpl})).status,404);
}
assert.equal((await handleProbe(request(),env,{now:now+60_000,fetchImpl})).status,404);
assert.equal(calls,0);
assert.equal((await handleProbe(request(),{...env,HU_PROBE_SK:undefined},{now,fetchImpl})).status,503); assert.equal(calls,0);
let r=await handleProbe(request(),env,{now,fetchImpl}); assert.equal(r.status,200);
assert.deepEqual(await r.json(),{ok:true,source:'huaweicloud-functiongraph',mode:'probe',httpStatus:200,functionStatus:200});
assert.equal(calls,1);
r=await handleProbe(request(),env,{now,fetchImpl:async()=>Response.json({error_code:'APIG.0301',error_msg:'secret should never appear'},{status:403})});
assert.equal(r.status,502); assert.deepEqual(await r.json(),{ok:false,error:'upstream_http',httpStatus:403,code:'APIG.0301'});
r=await handleProbe(request(),env,{now,fetchImpl:async()=>Response.json({statusCode:401,isBase64Encoded:false,body:'{}'})});
assert.equal(r.status,502);
r=await handleProbe(request(),env,{now,fetchImpl:async()=>Response.json({statusCode:200,isBase64Encoded:false,body:'{"ok":true}'})});
assert.equal(r.status,502);
console.log('Huawei probe: official canonical-request hash, scoped signed request, protected diagnostics, failure sanitization OK');
