-- A single last confirmed receipt, not a new telemetry source, not a history.
CREATE TABLE IF NOT EXISTS device_status_receipt (
 device_id TEXT PRIMARY KEY CHECK(device_id='nicecatch-sim-001'),
 active INTEGER NOT NULL CHECK(active IN (0,1)),
 sent_ms INTEGER NOT NULL CHECK(sent_ms>0),
 confirmed_ms INTEGER NOT NULL CHECK(confirmed_ms>=sent_ms)
);
