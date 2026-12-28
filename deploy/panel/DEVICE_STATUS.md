# Estado confirmado del collar virtual

The owner panel displays only the most recent status sent through the already authorized device ingress and confirmed stored by Huawei FunctionGraph. The Worker writes an additive D1 receipt only after the validated upstream response (stored true, correct device and event). It does not read OBS, backfill older history, poll Huawei, infer online/offline, or trigger any alerts.

- Device restricted to nicecatch-sim-001; state is the reported active boolean, not a health or live connectivity claim.
- Timestamps are Worker receipt and Huawei response acknowledgment; state is from the simulator, never a real wearable.
- If no post-deployment receipt exists, the owner sees an empty state. If D1 fails after successful Huawei ingestion, return stored:true, panel_synced:false rather than implying the Huawei write failed. A receipt from an older request cannot overwrite a newer one.
- GET /panel/api/collar/estado returns only the fixed device, current authenticated owner, and latest receipt. No query-selectable device. Recheck ownership in the same query that reads telemetry. Other identities, demo users and anonymous requests cannot read it.
- Run the additive D1 migration private-session/device-status.sql before merging the Worker. For rollback use the previous Worker version; the isolated receipt table can remain unused. Do not modify Huawei, Telegram, or existing user/session records.
- No new subscriptions, services, schedules or recurring requests. Refresh is manual. For end-to-end validation, send one ordinary status from the PC and refresh the existing owner panel. Do not send SOS, activity, or link-up/down events in this phase.
