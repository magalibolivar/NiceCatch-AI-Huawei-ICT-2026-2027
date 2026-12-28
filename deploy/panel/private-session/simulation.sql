CREATE TABLE IF NOT EXISTS simulation_receipts (
 batch_id TEXT PRIMARY KEY CHECK(length(batch_id)=32),
 device_id TEXT NOT NULL CHECK(device_id='nicecatch-sim-001'),
 payload_hash TEXT NOT NULL CHECK(length(payload_hash)=64),
 received_ms INTEGER NOT NULL,
 receipt TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS simulation_receipts_latest ON simulation_receipts(device_id,received_ms DESC);
CREATE TABLE IF NOT EXISTS simulation_rate (
 device_id TEXT PRIMARY KEY CHECK(device_id='nicecatch-sim-001'),
 last_ms INTEGER NOT NULL,
 day INTEGER NOT NULL,
 count INTEGER NOT NULL CHECK(count BETWEEN 1 AND 120)
);
