import html from './dist/panel-html.mjs';
import { demoData } from './fixtures.mjs';
import { PROBE_PATH, handleProbe } from './huawei-probe.mjs';

// Public panel remains a synthetic read-only demo. Only the separately authorized diagnostic can call Huawei.
// The real panel's login and authorization stay in Huawei and are not simulated.
const baseHeaders = {
  'Cache-Control':'no-store',
  'X-Content-Type-Options':'nosniff',
  'X-Frame-Options':'DENY',
  'Referrer-Policy':'no-referrer',
  'X-Robots-Tag':'noindex, nofollow',
};
function json(data, status=200, head=false) {
  return new Response(head?null:JSON.stringify(data),{status,headers:{...baseHeaders,'Content-Type':'application/json; charset=utf-8'}});
}
export default {
  fetch(request, env = {}) {
    const url = new URL(request.url), path = url.pathname, head = request.method === 'HEAD';
    if (path === PROBE_PATH) return handleProbe(request,env);
    if (!head && request.method !== 'GET') return json({error:'Demo de solo lectura'},405);
    if (path === '/' || path === '/panel') return new Response(null,{status:302,headers:{...baseHeaders,Location:'/panel/'}});
    if (path === '/panel/') return new Response(head?null:html,{headers:{
      ...baseHeaders,'Content-Type':'text/html; charset=utf-8',
      'Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    }});
    if (path.startsWith('/panel/api/')) {
      const data = demoData(path.slice('/panel/api/'.length),url.searchParams.get('periodo'));
      return data===null?json({error:'No disponible en demo'},404,head):json(data,200,head);
    }
    return json({error:'No encontrado'},404,head);
  },
};
