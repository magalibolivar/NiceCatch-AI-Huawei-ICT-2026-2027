// Independent virtual-collar recipient registry. Never modifies the legacy escalator.
const DEVICE='nicecatch-sim-001', ID=/^[a-f0-9]{32}$/, REF=/^telegram-pilot-[a-f0-9]{64}$/, CHAT=/^[1-9][0-9]{0,15}$/;
const enc=new TextEncoder(),dec=new TextDecoder();
const hex=n=>Array.from(crypto.getRandomValues(new Uint8Array(n)),x=>x.toString(16).padStart(2,'0')).join('');
const exact=(b,keys)=>b&&typeof b==='object'&&!Array.isArray(b)&&Object.keys(b).length===keys.length&&keys.every(k=>Object.hasOwn(b,k));
const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b)));
const bytes=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0));
async function cryptoKey(key){
 const material=await crypto.subtle.digest('SHA-256',enc.encode('nicecatch:alert-recipient:v1:'+key));
 return crypto.subtle.importKey('raw',material,'AES-GCM',false,['encrypt','decrypt']);
}
const aad=(owner,id)=>enc.encode(DEVICE+':'+owner+':'+id);
async function encrypt(key,owner,id,chat){
 const iv=crypto.getRandomValues(new Uint8Array(12));
 return b64(iv)+'.'+b64(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad(owner,id)},await cryptoKey(key),enc.encode(chat)));
}
async function decrypt(key,owner,id,cipher){
 const [iv,data]=cipher.split('.');
 const chat=dec.decode(await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(iv),additionalData:aad(owner,id)},await cryptoKey(key),bytes(data)));
 if(!CHAT.test(chat))throw Error('invalid_recipient');
 return chat;
}
const membership="((c.member_id='owner' AND c.contact_ref=p.owner_ref) OR EXISTS(SELECT 1 FROM panel_guest_invites g WHERE g.id=c.member_id AND g.device_id=c.device_id AND g.owner_ref=c.owner_ref AND g.candidate_ref=c.contact_ref AND g.state='approved' AND g.scope IN ('alerts','both')))";
const active="alert_consents c JOIN telegram_pilot p ON p.device_id=c.device_id AND p.owner_ref=c.owner_ref";
async function ownerExists(db,ref){
 return REF.test(ref||'')&&!!await db.prepare('SELECT device_id FROM telegram_pilot WHERE device_id=? AND owner_ref=?').bind(DEVICE,ref).first();
}
export async function registerConsent(db,key,ref,chat,enable,t){
 if(!REF.test(ref)||!CHAT.test(chat))return false;
 if(!enable){await db.prepare('DELETE FROM alert_consents WHERE device_id=? AND contact_ref=?').bind(DEVICE,ref).run();return true;}
 const member=await db.prepare("SELECT p.owner_ref,CASE WHEN p.owner_ref=? THEN 'owner' ELSE g.id END AS member_id FROM telegram_pilot p LEFT JOIN panel_guest_invites g ON g.device_id=p.device_id AND g.owner_ref=p.owner_ref AND g.candidate_ref=? AND g.state='approved' AND g.scope IN ('alerts','both') WHERE p.device_id=? AND (p.owner_ref=? OR g.id IS NOT NULL)").bind(ref,ref,DEVICE,ref).first();
 if(!member)return false;
 const id=hex(16),cipher=await encrypt(key,member.owner_ref,id,chat);
 const row=await db.prepare("INSERT INTO alert_consents(id,device_id,owner_ref,member_id,contact_ref,cipher,consented_at) SELECT ?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=? AND p.owner_ref=? AND ((?='owner' AND p.owner_ref=?) OR EXISTS(SELECT 1 FROM panel_guest_invites g WHERE g.id=? AND g.device_id=p.device_id AND g.owner_ref=p.owner_ref AND g.candidate_ref=? AND g.state='approved' AND g.scope IN ('alerts','both')))) ON CONFLICT(device_id,owner_ref,member_id) DO NOTHING RETURNING id").bind(id,DEVICE,member.owner_ref,member.member_id,ref,cipher,t,DEVICE,member.owner_ref,member.member_id,ref,member.member_id,ref).first();
 if(row)return true;
 return !!await db.prepare('SELECT c.id FROM '+active+' WHERE c.device_id=? AND c.owner_ref=? AND c.contact_ref=? AND '+membership).bind(DEVICE,member.owner_ref,ref).first();
}
export async function listRecipients(db,ref){
 if(!await ownerExists(db,ref))return null;
 const consent=await db.prepare("SELECT c.id,CASE WHEN c.member_id='owner' THEN 'Mi Telegram (titular)' ELSE g.label END AS label FROM "+active+" LEFT JOIN panel_guest_invites g ON g.id=c.member_id WHERE c.device_id=? AND c.owner_ref=? AND "+membership+" ORDER BY c.consented_at,c.id").bind(DEVICE,ref).all();
 const route=await db.prepare('SELECT recipients FROM alert_routes WHERE device_id=? AND owner_ref=?').bind(DEVICE,ref).first();
 const available=consent.results,order=(route?JSON.parse(route.recipients):[]).filter(x=>available.some(c=>c.id===x));
 const deliveries=await db.prepare('SELECT scenario,state,created_at,finished_at FROM alert_deliveries WHERE device_id=? AND owner_ref=? ORDER BY created_at DESC LIMIT 8').bind(DEVICE,ref).all();
 return {virtual:true,available,order,deliveries:deliveries.results};
}
export async function setRecipients(db,ref,body,t){
 if(!REF.test(ref||''))return {status:403};
 if(!exact(body,['recipients'])||!Array.isArray(body.recipients)||body.recipients.length>5||!body.recipients.every(x=>typeof x==='string'&&ID.test(x))||new Set(body.recipients).size!==body.recipients.length)return {status:400};
 const raw=JSON.stringify(body.recipients);
 // Validate the entire ordered list in the same statement that saves it.
 const row=await db.prepare("INSERT INTO alert_routes(device_id,owner_ref,recipients,updated_at) SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM telegram_pilot WHERE device_id=? AND owner_ref=?) AND (SELECT COUNT(*) FROM "+active+" JOIN json_each(?) j ON j.value=c.id WHERE c.device_id=? AND c.owner_ref=? AND "+membership+")=? ON CONFLICT(device_id) DO UPDATE SET owner_ref=excluded.owner_ref,recipients=excluded.recipients,updated_at=excluded.updated_at RETURNING device_id").bind(DEVICE,ref,raw,t,DEVICE,ref,raw,DEVICE,ref,body.recipients.length).first();
 return row?{status:200,body:{ok:true}}:{status:409};
}
// Only the first currently eligible recipient gets the labeled virtual test.
// Atomic claim before delivery stops duplicate batches even across cloud instances.
const first="SELECT r.owner_ref,c.id FROM alert_routes r JOIN json_each(r.recipients) j JOIN alert_consents c ON c.id=j.value AND c.device_id=r.device_id AND c.owner_ref=r.owner_ref JOIN telegram_pilot p ON p.device_id=c.device_id AND p.owner_ref=c.owner_ref WHERE r.device_id=? AND r.updated_at<=? AND c.consented_at<=? AND "+membership+" ORDER BY CAST(j.key AS INTEGER) LIMIT 1";
export async function claimDelivery(db,key,batch,scenario,processed,t){
 if(!ID.test(batch||'')||!['caida','sos'].includes(scenario)||!Number.isSafeInteger(processed)||processed>t+5||processed<t-90)return {ok:false};
 const claim=await db.prepare("INSERT INTO alert_deliveries(batch_id,device_id,owner_ref,consent_id,scenario,state,created_at) SELECT ?,?,f.owner_ref,f.id,?,'claimed',? FROM ("+first+") f WHERE true ON CONFLICT(batch_id) DO NOTHING RETURNING owner_ref,consent_id").bind(batch,DEVICE,scenario,t,DEVICE,processed,processed).first();
 if(!claim)return {ok:false};
 const c=await db.prepare('SELECT c.cipher FROM '+active+' WHERE c.device_id=? AND c.owner_ref=? AND c.id=? AND '+membership+' AND c.id=(SELECT f.id FROM ('+first+') f)').bind(DEVICE,claim.owner_ref,claim.consent_id,DEVICE,processed,processed).first();
 if(!c)return {ok:false};
 const chat=await decrypt(key,claim.owner_ref,claim.consent_id,c.cipher);
 return {ok:true,chat_id:chat};
}
export async function finishDelivery(db,batch,sent,t){
 if(!ID.test(batch||'')||typeof sent!=='boolean')return false;
 const r=await db.prepare("UPDATE alert_deliveries SET state=?,finished_at=? WHERE batch_id=? AND device_id=? AND state='claimed' RETURNING batch_id").bind(sent?'sent':'failed',t,batch,DEVICE).first();
 return !!r;
}
