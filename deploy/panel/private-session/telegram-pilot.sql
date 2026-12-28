-- Isolated one-device Telegram identity pilot. No alert contacts or Telegram IDs stored.
CREATE TABLE IF NOT EXISTS telegram_pilot (
 device_id TEXT PRIMARY KEY CHECK(device_id='nicecatch-sim-001'),
 claim_hash TEXT CHECK(claim_hash IS NULL OR length(claim_hash)=64),
 claim_expires_at INTEGER,
 claim_issued_at INTEGER NOT NULL,
 owner_ref TEXT UNIQUE,
 claimed_at INTEGER,
 last_link_at INTEGER
);
