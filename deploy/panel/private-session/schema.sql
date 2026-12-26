-- Candidate D1 schema; only hashed bearer secrets and opaque subjects.
-- No live data migration or deployment has been performed.
CREATE TABLE IF NOT EXISTS panel_links (
  token_hash TEXT PRIMARY KEY,
  subject_ref TEXT NOT NULL,
  link_expires_at INTEGER NOT NULL,
  session_hash TEXT UNIQUE,
  session_expires_at INTEGER,
  revoked_at INTEGER,
  CHECK (length(token_hash) = 64),
  CHECK (session_hash IS NULL OR length(session_hash) = 64),
  CHECK ((session_hash IS NULL) = (session_expires_at IS NULL))
);
CREATE INDEX IF NOT EXISTS panel_links_expiry ON panel_links(link_expires_at);