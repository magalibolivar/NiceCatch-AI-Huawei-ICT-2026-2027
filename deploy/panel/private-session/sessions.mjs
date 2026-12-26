// Candidate transactional store, not routed or deployed. All time values are epoch seconds.
// Caller must authorize subject_ref before issuing a link; never expose issue() to a browser.
const TOKEN=/^[A-Za-z0-9_-]{43}$/;
const SUBJECT=/^[A-Za-z0-9_-]{1,128}$/;
const LINK_TTL=900, SESSION_TTL=604800;
const enc=new TextEncoder();
const now=()=>Math.floor(Date.now()/1000);
const token=()=>btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
  .replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/g,'');
const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(value))),
  n=>n.toString(16).padStart(2,'0')).join('');
const validTime=t=>Number.isSafeInteger(t)&&t>0;
export async function issue(db,subject,t=now()){
  if(typeof subject!=='string'||!SUBJECT.test(subject)||!validTime(t)) throw new Error('invalid subject');
  const link=token();
  await db.prepare('INSERT INTO panel_links(token_hash,subject_ref,link_expires_at) VALUES(?,?,?)')
    .bind(await hash(link),subject,t+LINK_TTL).run();
  return {link,expiresAt:t+LINK_TTL};
}
export async function redeem(db,link,t=now()){
  if(typeof link!=='string'||!TOKEN.test(link)||!validTime(t)) return null;
  const session=token(), sessionHash=await hash(session);
  // One guarded UPDATE performs the token claim and creates the session atomically.
  // Exactly one concurrent redemption can transition the row from NULL.
  const row=await db.prepare('UPDATE panel_links SET session_hash=?,session_expires_at=? WHERE token_hash=? AND session_hash IS NULL AND revoked_at IS NULL AND link_expires_at>? RETURNING subject_ref')
    .bind(sessionHash,t+SESSION_TTL,await hash(link),t).first();
  return row?{session,subject:row.subject_ref,expiresAt:t+SESSION_TTL}:null;
}
export async function sessionSubject(db,session,t=now()){
  if(typeof session!=='string'||!TOKEN.test(session)||!validTime(t)) return null;
  const row=await db.prepare('SELECT subject_ref FROM panel_links WHERE session_hash=? AND revoked_at IS NULL AND session_expires_at>?')
    .bind(await hash(session),t).first();
  return row?.subject_ref??null;
}
export async function revoke(db,session,t=now()){
  if(typeof session!=='string'||!TOKEN.test(session)||!validTime(t)) return;
  await db.prepare('UPDATE panel_links SET revoked_at=? WHERE session_hash=? AND revoked_at IS NULL')
    .bind(t,await hash(session)).run();
}