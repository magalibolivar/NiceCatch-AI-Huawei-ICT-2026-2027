import {sha256} from './huawei-probe.mjs';
const DEVICE='nicecatch-sim-001',OWNER=/^telegram-pilot-[a-f0-9]{64}$/,GUEST=/^telegram-guest-[a-f0-9]{64}$/,ID=/^[a-f0-9]{32}$/,CODE=/^nci1_[A-Za-z0-9_-]{22}$/;
const scopes=new Set(['activity','alerts','both']);
const hex=n=>Array.from(crypto.getRandomValues(new Uint8Array(n)),x=>x.toString(16).padStart(2,'0')).join('');
const code=()=> 'nci1_'+btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
export const isGuest=s=>typeof s==='string'&&GUEST.test(s);
const owner=s=>typeof s==='string'&&OWNER.test(s);
export async function guestGrant(db,subject){
 if(!isGuest(subject))return null;
 return await db.prepare("SELECT g.scope,g.label FROM panel_guest_invites g JOIN telegram_pilot p ON p.device_id=g.device_id AND p.owner_ref=g.owner_ref WHERE g.device_id=? AND g.guest_subject=? AND g.state='approved'").bind(DEVICE,subject).first();
}
export async function guestLogin(db,ref,t){
 if(!owner(ref))return null;
 const current=await db.prepare("SELECT g.guest_subject FROM panel_guest_invites g JOIN telegram_pilot p ON p.device_id=g.device_id AND p.owner_ref=g.owner_ref WHERE g.device_id=? AND g.candidate_ref=? AND g.state='approved'").bind(DEVICE,ref).first();
 if(!current)return null;
 const row=await db.prepare("UPDATE panel_guest_invites SET last_link_at=? WHERE guest_subject=? AND candidate_ref=? AND state='approved' AND (last_link_at IS NULL OR last_link_at<=?) AND EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=panel_guest_invites.device_id AND p.owner_ref=panel_guest_invites.owner_ref) RETURNING guest_subject").bind(t,current.guest_subject,ref,t-15).first();
 return row?{subject:row.guest_subject}:{wait:true};
}
export async function acceptInvite(db,ref,raw,t){
 if(!owner(ref)||typeof raw!=='string'||!CODE.test(raw))return null;
 const verification=hex(4).toUpperCase();
 const row=await db.prepare("UPDATE panel_guest_invites SET state='accepted',candidate_ref=?,verification=?,invite_hash=NULL WHERE device_id=? AND state='pending' AND invite_hash=? AND expires_at>? AND owner_ref<>? AND EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=panel_guest_invites.device_id AND p.owner_ref=panel_guest_invites.owner_ref) AND NOT EXISTS(SELECT 1 FROM panel_guest_invites g WHERE g.device_id=panel_guest_invites.device_id AND g.state='approved' AND g.candidate_ref=?) RETURNING verification").bind(ref,verification,DEVICE,await sha256(raw),t,ref,ref).first();
 return row;
}
function validLabel(x){return typeof x==='string'&&x.trim().length>=1&&x.trim().length<=40&&!/[\u0000-\u001f\u007f]/.test(x)}
const exact=(b,keys)=>b&&typeof b==='object'&&!Array.isArray(b)&&Object.keys(b).length===keys.length&&keys.every(k=>Object.hasOwn(b,k));
export async function listInvites(db,ref,t){
 if(!owner(ref))return null;
 const p=await db.prepare('SELECT device_id FROM telegram_pilot WHERE device_id=? AND owner_ref=?').bind(DEVICE,ref).first();
 if(!p)return null;
 const rows=await db.prepare("SELECT g.id,g.label,g.scope,g.state,g.created_at,g.expires_at FROM panel_guest_invites g JOIN telegram_pilot p ON p.device_id=g.device_id AND p.owner_ref=g.owner_ref WHERE g.device_id=? AND g.owner_ref=? AND (g.state='approved' OR (g.state IN ('pending','accepted') AND g.expires_at>?)) ORDER BY g.created_at DESC LIMIT 30").bind(DEVICE,ref,t).all();
 return {invites:rows.results};
}
export async function changeInvite(db,ref,b,t){
 if(!owner(ref))return {status:403};
 if(exact(b,['action','label','scope'])&&b.action==='create'&&validLabel(b.label)&&scopes.has(b.scope)){
  const raw=code(),id=hex(16);
  const row=await db.prepare("INSERT INTO panel_guest_invites(id,device_id,owner_ref,label,scope,invite_hash,created_at,expires_at,state) SELECT ?,?,?,?,?,?,?,?,'pending' WHERE EXISTS(SELECT 1 FROM telegram_pilot WHERE device_id=? AND owner_ref=?) AND NOT EXISTS(SELECT 1 FROM panel_guest_invites WHERE device_id=? AND owner_ref=? AND created_at>?) AND (SELECT COUNT(*) FROM panel_guest_invites WHERE device_id=? AND owner_ref=? AND (state='approved' OR (state IN ('pending','accepted') AND expires_at>?)))<20 RETURNING id").bind(id,DEVICE,ref,b.label.trim(),b.scope,await sha256(raw),t,t+900,DEVICE,ref,DEVICE,ref,t-15,DEVICE,ref,t).first();
  return row?{status:200,body:{ok:true,code:raw,expires_in:900}}:{status:409};
 }
 if(exact(b,['action','id','verification'])&&b.action==='approve'&&ID.test(b.id)&&typeof b.verification==='string'&&/^[A-F0-9]{8}$/.test(b.verification)){
  const subject='telegram-guest-'+hex(32);
  const row=await db.prepare("UPDATE panel_guest_invites SET state='approved',guest_subject=?,verification=NULL WHERE id=? AND device_id=? AND owner_ref=? AND state='accepted' AND verification=? AND expires_at>? AND EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=panel_guest_invites.device_id AND p.owner_ref=panel_guest_invites.owner_ref) AND NOT EXISTS(SELECT 1 FROM panel_guest_invites g WHERE g.device_id=panel_guest_invites.device_id AND g.state='approved' AND g.candidate_ref=panel_guest_invites.candidate_ref) RETURNING id").bind(subject,b.id,DEVICE,ref,b.verification,t).first();
  return row?{status:200,body:{ok:true}}:{status:409};
 }
 if(exact(b,['action','id','scope'])&&b.action==='scope'&&ID.test(b.id)&&scopes.has(b.scope)){
  const row=await db.prepare("UPDATE panel_guest_invites SET scope=? WHERE id=? AND device_id=? AND owner_ref=? AND state='approved' AND EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=panel_guest_invites.device_id AND p.owner_ref=panel_guest_invites.owner_ref) RETURNING id").bind(b.scope,b.id,DEVICE,ref).first();
  return row?{status:200,body:{ok:true}}:{status:409};
 }
 if(exact(b,['action','id'])&&b.action==='revoke'&&ID.test(b.id)){
  const row=await db.prepare("UPDATE panel_guest_invites SET state='revoked',invite_hash=NULL,verification=NULL WHERE id=? AND device_id=? AND owner_ref=? AND state IN ('pending','accepted','approved') AND EXISTS(SELECT 1 FROM telegram_pilot p WHERE p.device_id=panel_guest_invites.device_id AND p.owner_ref=panel_guest_invites.owner_ref) RETURNING id").bind(b.id,DEVICE,ref).first();
  return row?{status:200,body:{ok:true}}:{status:409};
 }
 return {status:400};
}
// The current grant is joined into the query that reads data. Each row has an explicit
// projection; an activity-only guest never receives alert/decision/connection fields.
export async function readGuestPanel(db,subject){
 if(!isGuest(subject))return null;
 const rows=await db.prepare("SELECT g.scope,g.label,r.received_ms,CASE WHEN g.scope IN ('activity','both') AND json_extract(r.receipt,'$.scenario') IN ('caminar','reposo','noche') THEN json_extract(r.receipt,'$.scenario') END AS activity_kind,CASE WHEN g.scope IN ('activity','both') AND json_extract(r.receipt,'$.scenario') IN ('caminar','reposo','noche') THEN json_extract(r.receipt,'$.metrics') END AS metrics,CASE WHEN g.scope IN ('alerts','both') AND json_extract(r.receipt,'$.simulated_incidents')>0 THEN json_extract(r.receipt,'$.scenario') END AS alert_kind,CASE WHEN g.scope IN ('alerts','both') AND json_extract(r.receipt,'$.simulated_incidents')>0 THEN json_extract(r.receipt,'$.decision') END AS decision,CASE WHEN g.scope IN ('alerts','both') AND json_extract(r.receipt,'$.simulated_incidents')>0 THEN json_extract(r.receipt,'$.simulated_incidents') END AS incidents FROM panel_guest_invites g JOIN telegram_pilot p ON p.device_id=g.device_id AND p.owner_ref=g.owner_ref LEFT JOIN simulation_receipts r ON r.device_id=g.device_id AND ((g.scope IN ('activity','both') AND json_extract(r.receipt,'$.scenario') IN ('caminar','reposo','noche')) OR (g.scope IN ('alerts','both') AND json_extract(r.receipt,'$.simulated_incidents')>0)) WHERE g.device_id=? AND g.guest_subject=? AND g.state='approved' ORDER BY r.received_ms DESC LIMIT 20").bind(DEVICE,subject).all();
 if(!rows.results.length)return null;
 const {scope,label}=rows.results[0],out={virtual:true,role:'invitado',scope,label};
 if(scope!=='alerts')out.activity=rows.results.filter(x=>x.activity_kind&&x.metrics).map(x=>({scenario:x.activity_kind,received_at:new Date(x.received_ms).toISOString(),metrics:JSON.parse(x.metrics)}));
 if(scope!=='activity')out.alerts=rows.results.filter(x=>x.alert_kind&&x.incidents).map(x=>({scenario:x.alert_kind,received_at:new Date(x.received_ms).toISOString(),simulated_incidents:x.incidents,decision:x.decision?JSON.parse(x.decision):null}));
 return out;
}
