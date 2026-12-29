-- Opt-in recipients are distinct from read-only panel permissions.
CREATE TABLE IF NOT EXISTS alert_consents (
 id TEXT PRIMARY KEY CHECK(length(id)=32),
 device_id TEXT NOT NULL CHECK(device_id='nicecatch-sim-001'),
 owner_ref TEXT NOT NULL,
 member_id TEXT NOT NULL,
 contact_ref TEXT NOT NULL,
 cipher TEXT NOT NULL,
 consented_at INTEGER NOT NULL,
 UNIQUE(device_id,owner_ref,member_id)
);
CREATE TABLE IF NOT EXISTS alert_routes (
 device_id TEXT PRIMARY KEY CHECK(device_id='nicecatch-sim-001'),
 owner_ref TEXT NOT NULL,
 recipients TEXT NOT NULL CHECK(json_valid(recipients)),
 updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_deliveries (
 batch_id TEXT PRIMARY KEY CHECK(length(batch_id)=32),
 device_id TEXT NOT NULL CHECK(device_id='nicecatch-sim-001'),
 owner_ref TEXT NOT NULL,
 consent_id TEXT NOT NULL,
 scenario TEXT NOT NULL CHECK(scenario IN ('caida','sos')),
 state TEXT NOT NULL CHECK(state IN ('claimed','sent','failed')),
 created_at INTEGER NOT NULL,
 finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS alert_deliveries_recent ON alert_deliveries(device_id,owner_ref,created_at);
CREATE TRIGGER IF NOT EXISTS alert_consent_scope_revoked
AFTER UPDATE OF scope,state ON panel_guest_invites
WHEN NEW.state<>'approved' OR NEW.scope NOT IN ('alerts','both')
BEGIN
 DELETE FROM alert_consents WHERE device_id=NEW.device_id AND owner_ref=NEW.owner_ref AND member_id=NEW.id;
END;
