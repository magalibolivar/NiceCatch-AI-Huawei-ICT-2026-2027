import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,unlinkSync,rmdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {isMainThread,parentPort,workerData,Worker} from 'node:worker_threads';
import {issue,redeem,sessionSubject,revoke} from './sessions.mjs';
const testTime=1800000000;
function database(path){
  const local=new DatabaseSync(path);
  local.exec('PRAGMA busy_timeout=5000');
  return {local,prepare(sql){
    return {bind(...args){
      const stmt=local.prepare(sql);
      return {async run(){return stmt.run(...args)},async first(){return stmt.get(...args)??null}};
    }};
  }};
}
if(!isMainThread){
  const db=database(workerData.path);
  try{parentPort.postMessage(await redeem(db,workerData.link,testTime));}
  finally{db.local.close();}
}else{
  const dir=mkdtempSync(join(tmpdir(),'nicecatch-session-test-'));
  const path=join(dir,'sessions.sqlite');
  const db=database(path);
  try{
    db.local.exec(readFileSync(new URL('schema.sql',import.meta.url),'utf8'));
    const a=await issue(db,'synthetic-owner',testTime);
    const concurrent=()=>new Promise((resolve,reject)=>{
      const w=new Worker(new URL(import.meta.url),{workerData:{path,link:a.link}});
      w.once('message',resolve);w.once('error',reject);
      w.once('exit',code=>{if(code!==0)reject(new Error('worker failed'))});
    });
    const results=await Promise.all([concurrent(),concurrent(),concurrent()]);
    assert.equal(results.filter(Boolean).length,1,'one concurrent claim only');
    const winner=results.find(Boolean);
    assert.equal(await sessionSubject(db,winner.session,testTime),'synthetic-owner');
    assert.equal(await redeem(db,a.link,testTime),null);
    assert.equal(await sessionSubject(db,winner.session,winner.expiresAt),null);
    await revoke(db,winner.session,testTime+1);
    assert.equal(await sessionSubject(db,winner.session,testTime+1),null);
    const b=await issue(db,'synthetic-contact',testTime);
    assert.equal(await redeem(db,b.link,b.expiresAt),null);
    assert.equal(await redeem(db,'invalid',testTime),null);
    const dump=JSON.stringify(db.local.prepare('SELECT * FROM panel_links').all());
    assert(!dump.includes(a.link)&&!dump.includes(winner.session)&&!dump.includes(b.link),'no raw tokens stored');
    console.log('Session candidate: atomic redemption across three SQLite connections, expiry, revocation and hashed storage OK');
  }finally{
    db.local.close();
    unlinkSync(path); rmdirSync(dir);
  }
}