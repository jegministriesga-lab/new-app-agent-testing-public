# Per-app retrofit checklist (Tier 1)

Implement these in every app the agent will test. Reference implementation
lives in `tests/fixtures/fixture_app/`. See section 3 of the
[design spec](superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md)
for full rationale.

Estimated effort per app: **half a day to a day**.

> **Tip:** After you finish the retrofit, register the app in the UI (`new-app-agent ui` → Add App). The UI handles secret storage, persona credential management, and per-app auth provider selection — no CLI flags or env vars needed.

1. ☐ **Schema:** add `is_test BOOLEAN DEFAULT FALSE` and
   `test_run_id UUID NULL` to every table the app writes user data to.
2. ☐ **Auth middleware:** verify the `X-Test-Mode-Signature` HMAC over
   `test_mode|user_id|run_id|timestamp`, reject if invalid or timestamp
   older than 60s. Silently drop the test-mode headers on failure (no
   error response — gives an attacker no signal).
3. ☐ **Identity override:** when test-mode verifies, hydrate the user
   from `X-Test-User-Id` instead of the session.
4. ☐ **Notification suppression:** centralize all outbound dispatch
   (email/Slack/SMS/webhook) into a single helper; skip dispatch when
   test mode is active.
5. ☐ **PCO write suppression:** centralize all PCO write calls; no-op
   when test mode is active.
6. ☐ **ORM `create` hook:** when test mode is active in the request
   context, set `is_test=true` and `test_run_id=<run_id>` on every new
   record automatically.
7. ☐ **Cleanup endpoint:** `POST /admin/test/cleanup` deletes everything
   matching the request's `test_run_id`. Returns
   `{ deleted: { table_name: count, ... } }`.
8. ☐ **Status endpoint:** `GET /admin/test/status` returns
   `{ live_test_records: <count> }` for any in-progress run.
9. ☐ **Audit logging:** every test-mode request is logged with run_id,
   user_id, source IP, request path.

## Tier-2 (deferred — required for the regression agent)

These items are NOT required for pre-launch testing but should be added
when the app graduates to being tested by the regression agent:

- Audit every read query for a `WHERE is_test = false` filter.
- Scheduled fallback cleanup job (sweeps orphaned `is_test=true` records >24h old).
- One-test-run-at-a-time concurrency lock.
- `GET /admin/test/inspect` endpoint exposing raw record JSON for an in-progress run.
- Filter PCO test accounts out of any "all staff" listings in app UIs.
