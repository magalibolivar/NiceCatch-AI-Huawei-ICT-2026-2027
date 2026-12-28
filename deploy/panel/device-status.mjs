export const DEVICE_STATUS_PATH='/panel/api/collar/estado';
const DEVICE='nicecatch-sim-001';
const SUBJECT=/^telegram-pilot-[a-f0-9]{64}$/;
export async function storeConfirmedStatus(db,active,sentMs,confirmedMs){
  if(typeof active!=='boolean'||!Number.isSafeInteger(sentMs)||!Number.isSafeInteger(confirmedMs)||sentMs<=0||confirmedMs<sentMs)throw Error('invalid receipt');
  await db.prepare('INSERT INTO device_status_receipt(device_id,active,sent_ms,confirmed_ms) VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET active=excluded.active,sent_ms=excluded.sent_ms,confirmed_ms=excluded.confirmed_ms WHERE excluded.sent_ms>device_status_receipt.sent_ms')
    .bind(DEVICE,active?1:0,sentMs,confirmedMs).run();
}
export async function readConfirmedStatus(db,subject,now=Date.now()){
  if(typeof subject!=='string'||!SUBJECT.test(subject))return null;
  // Check the current owner again inside the query that accesses telemetry.
  const row=await db.prepare('SELECT p.device_id,r.active,r.sent_ms,r.confirmed_ms FROM telegram_pilot p LEFT JOIN device_status_receipt r ON r.device_id=p.device_id WHERE p.device_id=? AND p.owner_ref=?')
    .bind(DEVICE,subject).first();
  if(!row)return null;
  const data={device_id:DEVICE,virtual:true,source:'huawei_functiongraph_ack',live_connection_verified:false,status:null};
  if(row.confirmed_ms===null)return data;
  if(![0,1].includes(row.active)||!Number.isSafeInteger(row.sent_ms)||!Number.isSafeInteger(row.confirmed_ms)||row.confirmed_ms<row.sent_ms)throw Error('invalid receipt');
  data.status={active:row.active===1,received_at:new Date(row.sent_ms).toISOString(),huawei_confirmed_at:new Date(row.confirmed_ms).toISOString(),age_seconds:Math.max(0,Math.floor((now-row.confirmed_ms)/1000))};
  return data;
}
