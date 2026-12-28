-- Isolated panel viewing grants. Never controls Telegram alert recipients.
CREATE TABLE IF NOT EXISTS panel_guest_invites (
 id TEXT PRIMARY KEY CHECK(length(id)=32),
 device_id TEXT NOT NULL CHECK(device_id='nicecatch-sim-001'),
 owner_ref TEXT NOT NULL,
 label TEXT NOT NULL CHECK(length(label) BETWEEN 1 AND 40),
 scope TEXT NOT NULL CHECK(scope IN ('activity','alerts','both')),
 invite_hash TEXT UNIQUE CHECK(invite_hash IS NULL OR length(invite_hash)=64),
 created_at INTEGER NOT NULL,
 expires_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','accepted','approved','revoked')),
 candidate_ref TEXT,
 verification TEXT,
 guest_subject TEXT UNIQUE,
 last_link_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS panel_guest_active_candidate ON panel_guest_invites(device_id,candidate_ref) WHERE state='approved';
CREATE INDEX IF NOT EXISTS panel_guest_owner ON panel_guest_invites(device_id,owner_ref,created_at);
