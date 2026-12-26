# NiceCatch panel - synthetic access pilot

The existing nicecatch-panel Worker serves /panel/ with an authentication gate.
The pilot uses a single synthetic identity and a dedicated D1 test database.
Until the Telegram issuer and Huawei data adapter are approved, no real data or
Telegram calls are available. Only synthetic data is shown to authenticated users.
The read-only public example remains available at /panel/demo/.

The Worker stores only the HMAC signing key as an encrypted secret
(PANEL_LOGIN_SIGNING_KEY), and D1 stores only token/session hashes with an opaque
synthetic subject, expiry and revocation. Links are one-use and issued out of band.
Never commit or log keys, links, sessions or cookies. Untrusted malformed or forged
links/cookies are rejected before D1, and writes require exact same origin.
Only the existing trusted domains are handled. No public issuance route.

GitHub Actions builds, tests and deploys the existing Worker on merges to main.
The D1 binding points at the isolated test database; keep_vars preserves encrypted
secrets. No changes to the landing, Huawei function, OBS or DNS are made here.

Local verification:

    node deploy/panel/build.mjs
    node deploy/panel/test.mjs
    node deploy/panel/huawei-probe.test.mjs
    node deploy/panel/private-session/sessions.test.mjs
    npm exec --yes --package=wrangler@4.173.1 -- wrangler deploy --config deploy/panel/wrangler.jsonc --dry-run

The last session test requires Node with built-in SQLite. It uses three independent
local connections and synthetic values to verify atomic one-use redemption.