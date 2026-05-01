# Pre-Launch QA Agent — Design

**Date:** 2026-05-01
**Status:** Approved (brainstorm complete; ready for implementation plan)
**Author:** xburns (Linked UP Church IT/App Dev) with Claude
**Scope:** Design for an AI agent that performs pre-launch functional QA on newly-completed apps in the Linked UP Church portfolio.

---

## 1. Purpose and scope

### What this agent is

A standalone Python CLI tool that takes a newly-completed app's technical brief as input, plans a test pass, and exercises the running app to surface user-impacting bugs **before the app is announced to staff**. Built on the Claude Agent SDK.

### What it tests for

| Category | What it catches |
|---|---|
| **UI breakage** | Buttons that don't work, pages that crash, forms that fail to submit, broken navigation |
| **Data correctness** | Records saved with wrong values, miscalculated fields, lost data |
| **Permissions** | A user seeing what they shouldn't (or being blocked from what they should access) |
| **Server errors** | 5xx responses, integration failures (PCO API, Prisma, etc.), timeouts |

### What this agent is NOT

- ❌ **Regression testing.** A separate agent project, deferred. Tier 2 retrofit items (read-query auditing, orphan sweep, inspect endpoint) live there.
- ❌ **Performance / load testing.** Sub-agents may flag a Medium finding if a flow is unusably slow, but no formal benchmarking.
- ❌ **Visual regression testing.** No baseline image comparison; screenshots are evidence only.
- ❌ **Security testing / pen testing.** Verifies declared permission rules from the brief — does not probe for unstated vulnerabilities.
- ❌ **Cross-browser testing.** Chromium only via Playwright.
- ❌ **Accessibility audit.** Out of scope for v1.
- ❌ **Mobile / responsive testing.** Desktop browser only.
- ❌ **Deploy orchestration.** Agent does not deploy, clone, or provision databases. Operator handles that with whatever fits each app.
- ❌ **Continuous monitoring.** On-demand pre-launch validation, not synthetic monitoring.

### Operating assumption

The app under test has been deployed to its production URL but **has not yet been announced to staff** — there are no real users actively in it. This is the safety property that makes "test against prod" workable. Any agent run against an actively-used app is out of scope for this design.

---

## 2. High-level architecture

The agent is a Python CLI built on the Claude Agent SDK with three sequential phases. Each phase is its own Claude call (or set of sub-agents) so failures in one phase don't corrupt the others, and the operator has inspection points between them.

```
┌─────────────────────────────────────────────────────────────────┐
│  Inputs                                                          │
│  - technical-brief.md                                            │
│  - target URL (e.g., https://newapp.luc.org)                     │
│  - --focus "<scenario name or topic>"  (optional)                │
└─────────────────────────────────────────────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 1 — PLANNER (single Claude call)                          │
│  Reads brief → outputs:                                          │
│    • required test PCO accounts (personas + custom field values) │
│    • scenario list (high-level user flows to verify)             │
│  Saves to ./test-plan.yaml                                       │
│  Pauses: "create accounts, fill in pco_id values, re-run with    │
│  --execute"                                                      │
└─────────────────────────────────────────────────────────────────┘
            │
            ▼  (operator creates PCO accounts, re-runs)
┌─────────────────────────────────────────────────────────────────┐
│  Phase 2 — EXECUTORS (one sub-agent per scenario)                │
│  Auth health check: real OAuth login per persona                 │
│  For each scenario:                                              │
│    • spin up a Claude Agent SDK sub-agent                        │
│    • give it: scenario goal + brief excerpt + browser tools      │
│    • it drives Playwright until done, records findings           │
│  Cleanup endpoint called after all scenarios complete            │
└─────────────────────────────────────────────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 3 — REPORTER (single Claude call + template render)       │
│  Takes raw findings + scenario logs → produces:                  │
│    • severity-ranked structured triage (Claude)                  │
│    • self-contained HTML report (Jinja2 template)                │
│    • markdown sidecar + screenshot folder                        │
└─────────────────────────────────────────────────────────────────┘
```

### Component breakdown

| Component | Responsibility |
|---|---|
| `agent_cli` | Entry point. Argparse, orchestrates phases, handles `--plan` / `--execute` / `--focus` / `--headed` / `--overwrite` flags. |
| `planner.py` | Phase 1. One Claude call with the brief; returns a structured plan via Pydantic-typed tool use; serialized to YAML. |
| `executor.py` | Phase 2. Auth health check; spawns one Claude Agent SDK sub-agent per scenario; manages cleanup. Sequential execution. |
| `browser_tools.py` | Tools exposed to executor sub-agents (`navigate`, `click`, `fill`, `observe_page`, `screenshot`, etc.). Backed by Playwright. |
| `pco_auth.py` | One-time real PCO OAuth login per persona; saves browser storage state; provides the `X-Test-User-Id` header for subsequent requests. |
| `test_mode_client.py` | HTTP client wrapper that always sends `X-Test-Mode`, `X-Test-Run-Id`, `X-Test-User-Id`, and the HMAC signature/timestamp headers. |
| `reporter.py` | Phase 3. One Claude call for triage; deterministic Jinja2 render to HTML; markdown sidecar + screenshot folder. |
| `models.py` | Pydantic models: `TestPlan`, `Persona`, `Scenario`, `Finding`, `RunResult`. |

### Why each phase is its own Claude call

- Phase 1 is a one-shot reasoning task — perfect for a single call.
- Phase 2 is many short-lived sub-agents, each scoped to one scenario. Bounded scope = bounded cost = predictable behavior.
- Phase 3 is summarization — also a single call.
- A monolithic agent doing all three would be expensive, harder to debug, and would lose the user-review-the-plan checkpoint between Phase 1 and Phase 2.

---

## 3. Per-app test-mode contract

Apps in the LUC portfolio do not share an auth library, so each app implements this contract independently. The agent assumes every app under test honors it exactly.

### 3.1 Headers the agent sends on every request

| Header | Value | Effect |
|---|---|---|
| `X-Test-Mode` | `1` | Activates test mode for this request only |
| `X-Test-User-Id` | `<pco_person_id>` | Identity override — app treats request as from this PCO user |
| `X-Test-Run-Id` | `<uuid>` | Identifies the test run; written into `test_run_id` column on every record created |
| `X-Test-Mode-Timestamp` | `<unix_ts>` | Used in HMAC signature for replay protection |
| `X-Test-Mode-Signature` | `HMAC-SHA256(...)` | See section 3.2 |

Test mode is **per-request**, not a global app flag. There is no scenario where test mode is "left on globally."

### 3.2 HMAC authentication of test-mode headers

Each app stores a secret `TEST_MODE_HMAC_SECRET` (different per app) in its env vars. The agent stores the same secret in its config.

The agent computes:

```
signature = HMAC-SHA256(
  key   = TEST_MODE_HMAC_SECRET,
  data  = test_mode + "|" + user_id + "|" + run_id + "|" + timestamp
)
```

The app verifies the signature. If verification fails:
- Silently drop the test-mode headers and treat the request as a normal request (no error response — gives an attacker no signal that test mode exists).

The app also rejects (silently drops) any request with a `X-Test-Mode-Timestamp` more than ~60 seconds old (replay protection).

### 3.3 What test mode does inside the app

When all five test-mode headers are present and the HMAC verifies, the app must:

1. **Skip identity from session/OAuth** and use the PCO ID from `X-Test-User-Id`. Hydrate the user object from PCO normally so all role/permission logic runs unchanged.
2. **Suppress all external side effects:**
   - No SMTP / SendGrid / etc. emails
   - No Slack / Teams / push notifications
   - No SMS
   - No webhook calls to third parties
3. **Skip all PCO writes.** Reads are fine. Any code that would `PATCH` or `POST` to PCO becomes a logged no-op.
4. **Tag every record created** in this request with `is_test = true` and `test_run_id = <uuid>`.

### 3.4 Cleanup endpoint

```
POST /admin/test/cleanup
Headers: X-Test-Mode: 1, X-Test-Run-Id: <uuid>, plus HMAC headers
Body:    {} (empty)
```

Deletes every record where `test_run_id` matches the run, in correct FK order. Returns:

```json
{ "deleted": { "benevolence_requests": 3, "audit_logs": 12, ... } }
```

The agent calls this at the end of every run, even if scenarios failed mid-way, and on Ctrl+C / SIGTERM via signal handler.

### 3.5 Status endpoint (sanity check)

```
GET /admin/test/status
Headers: X-Test-Mode: 1, plus HMAC headers
```

Returns:

```json
{ "live_test_records": 0 }
```

The agent calls this **before** Phase 2. If the count is non-zero, the agent aborts with a warning that a previous run's cleanup likely failed and asks the operator to investigate.

### 3.6 Audit logging

Every test-mode request the app handles is logged with: run ID, persona PCO ID, timestamp, source IP, request path. So if anything ever does leak into production (e.g., a forgotten notification gate), the operator can trace it.

### 3.7 Per-app retrofit checklist (Tier 1 — required for this agent)

Each app needs the following before this agent can test it. Estimated effort: **half a day to a day per app**.

1. ☐ Schema change: add `is_test BOOLEAN DEFAULT FALSE` and `test_run_id UUID NULL` to every table the app writes user data to. Small migration.
2. ☐ Auth middleware: add the test-mode header check (with HMAC verification) before normal session/OAuth resolution.
3. ☐ Identity override: when test mode is active, hydrate the user from `X-Test-User-Id` instead of the session.
4. ☐ Notification layer: gate every outbound notification call on a `if test_mode: return` check. (Centralizing notification dispatch into a single helper is strongly recommended; refactor scattered call sites.)
5. ☐ PCO write layer: same pattern — gate every PCO write on a test-mode check. Centralize if not already.
6. ☐ ORM hook (Prisma middleware or equivalent): on every `create`, if test mode is active in the current request context, set `is_test=true` and `test_run_id`.
7. ☐ Cleanup endpoint: implement `POST /admin/test/cleanup`.
8. ☐ Status endpoint: implement `GET /admin/test/status`.
9. ☐ Audit logging of all test-mode requests.

### 3.8 Tier 2 retrofit (deferred to regression-agent project)

These items become required when the agent runs against an actively-used production app. Not required for pre-launch testing, but called out so the schema changes (item 1 above) are forward-compatible:

- Audit every read query for a `WHERE is_test = false` filter.
- Scheduled fallback cleanup job that deletes orphaned `is_test=true` records older than ~24 hours.
- Concurrency lock (one test run at a time per app).
- `GET /admin/test/inspect` endpoint that returns raw record JSON for an in-progress run (more thorough data verification).
- PCO test accounts excluded from any "all staff" listing in app UIs.

---

## 4. Phase 1 — Planner

### Purpose

A single Claude call that reads the technical brief and produces a reviewable test plan, which the operator edits before Phase 2 runs.

### Behavior

1. Parses the brief for user-facing functionality.
2. Identifies the distinct **personas** the app supports, driven by PCO custom field values mentioned in the brief.
3. Generates a **scenario list** mixing happy-path and **negative** scenarios (e.g., "applicant tries to view admin URL → expect 403").
4. Tags each scenario with the categories it tests (UI / data / permissions / server).
5. Writes the result to `./test-plan.yaml` next to the brief.
6. Exits with an instruction to create the listed PCO accounts, fill in `pco_id` values, then re-run with `--execute`.

### Output format

YAML, not JSON. The executor parses it programmatically, but the operator reads and edits it by hand. Sample structure:

```yaml
version: 1
app: "Benevolence Assistance Program"
brief_path: "./bap-technical-brief.md"
target_url: "https://bap.luc.org"
generated_at: "2026-05-01T14:00:00Z"

personas:
  - id: applicant
    description: "Staff member submitting a benevolence request"
    pco_id: ""  # operator fills in after creating the PCO account
    custom_fields:
      bap_role: "applicant"

  - id: reviewer
    description: "Care ministry team member reviewing requests"
    pco_id: ""
    custom_fields:
      bap_role: "reviewer"
      department: "Care Ministry"

  - id: admin
    description: "Pastor approving requests"
    pco_id: ""
    custom_fields:
      bap_role: "admin"

scenarios:
  - id: s01_submit_request
    title: "Applicant submits a complete benevolence request"
    persona: applicant
    test_for: [data_correctness, server_errors]
    expected_outcome: |
      Request is created with all submitted fields persisted correctly,
      status=pending, visible in reviewer's queue.

  - id: s02_reviewer_sees_queue
    title: "Reviewer sees pending requests"
    persona: reviewer
    test_for: [permissions, ui_breakage]
    expected_outcome: |
      Reviewer's dashboard shows the pending request from s01;
      detail view renders without errors.

  - id: s10_applicant_blocked_from_admin
    title: "Applicant cannot access admin approval page"
    persona: applicant
    test_for: [permissions]
    expected_outcome: |
      Direct navigation to /admin returns 403 or redirects to a "no access" page.
      No admin functionality leaked through UI.

# Optional concerns block (only if the planner couldn't infer something):
# concerns:
#   - "Brief does not specify whether reviewers can edit submitted requests."
```

### Design choices

- **Structured output via tool use.** Claude is given a Pydantic-defined output schema; we don't parse free-form YAML out of a chat completion.
- **`--focus "<scenario name or topic>"`.** When provided, the planner generates only scenarios matching that focus area. Useful when iterating on a fix and re-verifying one flow.
- **`pco_id: ""` placeholders.** The agent literally cannot run Phase 2 until these are filled in. This is how "agent never writes to PCO" stays airtight.
- **Brief size assumption.** Briefs in the LUC portfolio are presumed to fit comfortably under model context limits. No chunking/RAG strategy in v1; revisit if a brief ever exceeds practical limits.
- **Re-running `--plan`.** If `test-plan.yaml` already exists, the agent prompts before overwriting; pass `--overwrite` to regenerate from scratch. Operator edits to an existing plan are preserved by default.

### Phase 1 failure modes

| Failure | Handling |
|---|---|
| Brief file missing or unreadable | Hard error, agent exits with clear message. |
| Brief lacks a permissions section | Hard error. Forces explicit access rules in every brief. |
| Claude refuses to plan or returns malformed structured output | Retry once with a clarification prompt; if still bad, error out and dump the raw response. |
| Brief is ambiguous about specific behavior | Plan is generated with a `concerns:` block listing what couldn't be inferred — non-fatal, surfaces in the plan for operator review. |
| `--focus` matches no scenarios | Warning + exit; suggests running without `--focus` to see what's available. |

---

## 5. Phase 2 — Executor

### Purpose

For each scenario in `test-plan.yaml`, run a Claude Agent SDK sub-agent that drives the browser through the scenario adaptively and records findings.

### Per-scenario sub-agent loop

```
1. Spawn a Claude Agent SDK sub-agent
2. System prompt = QA tester role + tool descriptions + severity definitions
3. User prompt = scenario goal + brief excerpt + persona context + target URL
4. Sub-agent runs adaptively, calling tools, until it calls end_scenario(status)
5. Findings + scenario log returned to the orchestrator
6. Hard timeout: 5 min per scenario (configurable)
```

The sub-agent's job is bounded: verify this one scenario, report what it finds, terminate. It does not manage cleanup, pick the next scenario, or write the report.

### Tools available to each sub-agent

```python
# Browser
browser_navigate(url)
browser_observe()  # returns {url, title, interactive_elements: [{id, role, text, ...}],
                   #          recent_console_errors, recent_network_4xx_5xx}
browser_click(element_id)
browser_fill(element_id, value)
browser_screenshot()
browser_wait_for(text_or_selector)

# Findings & control
record_finding(severity, category, title, description, evidence)
end_scenario(status: pass | fail | inconclusive, summary)
```

**Observation pattern: structured snapshot, ID-based actions.** `browser_observe()` returns a numbered list of interactive elements; the sub-agent calls `browser_click(7)` rather than `browser_click("the Submit button")`. This removes the "did Claude pick the right selector" failure mode and makes scenario logs easy to debug.

### Browser layer

Playwright (Python bindings) under the tool layer.

- **Auto-waiting** for elements reduces flakiness without retry logic.
- **Network interception** adds the `X-Test-Mode`, `X-Test-User-Id`, `X-Test-Run-Id`, `X-Test-Mode-Timestamp`, and `X-Test-Mode-Signature` headers to every request automatically. The sub-agent does not have to think about it.
- **Console + network listeners** capture errors continuously; surfaced via `browser_observe()`.
- **Screenshots and traces** built in.

Headless by default; `--headed` flag for live observation when debugging.

### Persona switching (the hybrid auth strategy)

Before any scenarios run, the executor performs an **auth health check** for each persona:

```
For each persona with non-empty pco_id in test-plan.yaml:
  1. Open a fresh browser context
  2. Drive the real PCO OAuth flow (using credentials provided via env var
     or interactive prompt — these are real PCO logins for the test accounts
     the operator created)
  3. Verify the app loads its post-login state successfully
  4. If it fails: record a Critical finding ("OAuth flow broken for persona X"),
     skip all scenarios for that persona, continue with others
  5. If it succeeds: save the cookie jar / storage state per persona
```

For all subsequent scenarios, the sub-agent gets a fresh browser context with the persona's saved session, and Playwright's request interception adds `X-Test-User-Id: <pco_id>` to every request. Real OAuth is exercised once per run (catching real auth bugs); the override handles the bulk of testing efficiently.

For negative permission scenarios (e.g., "applicant blocked from /admin"), the agent navigates the URL directly and checks the response — the override header still applies.

### Data verification (catching B — data correctness)

For v1: **read back through the UI.** If a scenario submits a form, the sub-agent navigates to the detail page and uses `browser_observe()` to verify values are persisted as expected.

The more thorough `GET /admin/test/inspect` approach (raw record JSON) is **deferred to Tier 2** and the regression agent. UI verification is sufficient for pre-launch and keeps Tier 1 retrofit lighter.

### Execution mode

**Sequential, not parallel.**

- Some scenarios depend on prior ones (s02 verifies the record s01 created).
- Single test-run-id keeps cleanup simple.
- Easier to debug — read the log top to bottom.
- Pre-launch testing is not time-critical.

Parallelism is a v2 concern if a single run starts taking too long.

### Severity scale

| Severity | Meaning |
|---|---|
| **Critical** | Blocks usage entirely. Login broken, primary feature unavailable, data loss, permission boundary breached, sensitive data exposed. |
| **High** | Major feature broken or wrong behavior. App usable but a key flow doesn't work. |
| **Medium** | Minor feature broken, unexpected behavior, or noticeable UX defect. |
| **Low** | Cosmetic, polish, or accessibility issues that don't impact function. |

The sub-agent assigns severity when calling `record_finding()`. The Reporter may upgrade or downgrade in Phase 3 with cross-scenario context.

### After all scenarios complete

```
1. Call POST /admin/test/cleanup with the run_id
2. Call GET /admin/test/status — verify 0 live test records remain
3. If cleanup failed or status is non-zero:
   record a CRITICAL finding ("cleanup did not complete — manual sweep required")
   and surface it prominently in the report
4. Pass all findings + scenario logs to Phase 3 (Reporter)
```

Cleanup runs even on Ctrl+C / SIGTERM via signal handler.

### Phase 2 failure modes

| Failure | Handling |
|---|---|
| Persona OAuth fails (auth health check) | Critical finding; that persona's scenarios skipped; other personas continue. |
| HMAC verification rejected by app | Hard error; points to misconfigured `TEST_MODE_HMAC_SECRET`. |
| Pre-run sanity check finds orphaned `is_test=true` records | Warning + abort; instructs manual cleanup before retry. |
| App returns 5xx on a request | Sub-agent records a server_errors finding, continues if possible, ends scenario as `fail` if not. |
| Scenario sub-agent hits the 5-min timeout | Scenario marked `inconclusive`, partial findings preserved, run continues. |
| Sub-agent calls a tool with bad arguments | Tool returns a structured error; sub-agent self-corrects. After 3 consecutive tool errors, the scenario is aborted as `inconclusive`. |
| Browser crashes / Playwright hangs | Per-scenario context teardown; that scenario marked `inconclusive`; run continues. |
| Network/PCO outage during persona OAuth | Distinguished from "auth broken" — abort run with "couldn't reach PCO" message rather than recording a misleading finding. |
| Ctrl+C / SIGTERM mid-run | Signal handler runs cleanup before exit; partial report still generated. |

---

## 6. Phase 3 — Reporter

### Purpose

Take raw findings + scenario logs and produce a self-contained HTML report (plus markdown sidecar) for human consumption.

### Behavior

```
Inputs:
  - All findings from all scenarios (from Phase 2)
  - Scenario execution logs (steps taken, observations, screenshots)
  - Run metadata (app, brief path, target URL, persona OAuth results,
    cleanup status)
  - test-plan.yaml (for context)

Step 1 (Claude call): Triage and narrate
  - Re-rank severities with cross-scenario context (consolidate duplicates,
    upgrade if a Medium actually blocks a Critical scenario, etc.)
  - Generate an executive summary paragraph
  - Generate a per-finding narrative (user impact, suggested fix area)
  - Output: structured JSON via Pydantic — NOT free-form HTML

Step 2 (deterministic): Render
  - Pass structured triage output through a Jinja2 template
  - Embed screenshots as base64 in HTML
  - Inline all CSS and JS (self-contained file)
  - Write findings-<app>-<timestamp>.html
  - Write findings-<app>-<timestamp>.md (raw markdown, with screenshots
    in a sibling -screenshots/ folder)
```

**Why Claude does not write the HTML directly:** Claude is good at reasoning about findings and bad at producing reliably-structured HTML at length. Splitting "Claude writes structured data → template renders HTML" gives consistency, predictable layout, and reusability for the future regression report.

### Report structure

The HTML report opens to a top-level dashboard:

```
┌─────────────────────────────────────────────────────────────────┐
│ Benevolence Assistance Program — Pre-Launch QA Report            │
│ Run: 2026-05-01 14:23 — Duration: 4m 32s — Target: prod URL      │
├─────────────────────────────────────────────────────────────────┤
│ Status: ⚠ 2 Critical, 1 High, 4 Medium, 2 Low                   │
│ Cleanup: ✓ Complete (0 records remaining)                        │
│ Auth Health: ✓ All 3 personas authenticated successfully         │
├─────────────────────────────────────────────────────────────────┤
│ Executive Summary                                                │
│ [2-3 paragraphs Claude wrote summarizing what was tested,        │
│  what worked, and what's blocking launch]                        │
├─────────────────────────────────────────────────────────────────┤
│ Filters: [All] [Critical] [High] [Medium] [Low]                  │
│          [UI] [Data] [Permissions] [Server]                      │
│          [Applicant] [Reviewer] [Admin]                          │
│          Search findings...                                      │
│          [Export to PDF]                                         │
├─────────────────────────────────────────────────────────────────┤
│ Findings (sorted by severity)                                    │
│                                                                  │
│ ▼ CRITICAL — Reviewer can submit on applicant's behalf          │
│   Category: Permissions | Persona: Reviewer | Scenario: s07     │
│   [What happened, expected vs. actual, screenshot, repro steps] │
│   [▶ Show scenario log]                                         │
│                                                                  │
│ ▶ CRITICAL — Form submit returns 500 with valid input           │
│ ▶ HIGH — Approval email subject contains "[TEST]" prefix        │
│ ▶ MEDIUM — Status badge shows "pending" after approval          │
│ ▶ ...                                                            │
└─────────────────────────────────────────────────────────────────┘
```

### Interactive features (vanilla JS, no framework)

- **Filter chips** for severity, category, and persona — click to narrow the list.
- **Search box** matches against finding titles, descriptions, and scenario IDs.
- **Expand/collapse** each finding to show full detail and the scenario log.
- **Embedded screenshots** (base64) at the moment of failure.
- **Repro steps** as a numbered list (extracted from the scenario log).
- **Copy-finding button** that copies a markdown-formatted version of the finding to clipboard.
- **Export to PDF button** that calls `window.print()` with a print-friendly stylesheet that auto-expands collapsed sections, hides the filter chips/search/buttons, and lets the operator save a fully-contained PDF via the browser's print dialog.

### Self-contained file

Single HTML file with everything inline:

- CSS in a `<style>` block
- JS in a `<script>` block
- Screenshots base64-embedded in `<img>` tags
- `@media print` block tailored for clean PDF output

Operator double-clicks the file, it opens in any modern browser. No local server, no internet required. Typical run produces a few-MB file.

### Markdown sidecar

Same content as HTML but plain markdown (no interactivity, no embedded images). Screenshots saved as separate `.png` files in `findings-<app>-<timestamp>-screenshots/`, referenced by relative path. Useful for pasting individual findings into chat, email, or an issue tracker.

### Naming and location

```
./findings-bap-2026-05-01-1423.html
./findings-bap-2026-05-01-1423.md
./findings-bap-2026-05-01-1423-screenshots/
    s07-permission-bug.png
    s11-500-error.png
    ...
```

Saved next to the brief (or wherever the agent was run from). Timestamped so successive runs accumulate — useful when iterating on fixes and comparing before/after.

### Reporter design choices

- **Cross-scenario consolidation.** If multiple scenarios hit the same 500 error, the Reporter consolidates them into one finding with multiple repro paths.
- **Severity adjustment with full context.** A sub-agent might mark something Medium because it didn't realize how broadly it was breaking; the Reporter sees all scenarios.
- **Deterministic template.** Layout doesn't change run to run.
- **Severity totals match the dashboard.** If the Claude triage step produces inconsistent counts, the renderer recomputes from the data — Claude's narrative never overrides actual counts.

### Phase 3 failure modes

| Failure | Handling |
|---|---|
| Claude produces malformed structured triage | Retry once; if still bad, fall back to a "minimal report" listing raw findings without narrative — better than no report. |
| Cleanup endpoint failed in Phase 2 | Critical banner at the top of the report telling operator to manually clean. Findings still rendered. |
| Zero findings (clean run) | Report still generated, with an "All scenarios passed" banner — useful as evidence and for archiving. |

---

## 7. Edge cases worth flagging

### Flaky / non-deterministic findings

Adaptive sub-agents are inherently somewhat non-deterministic. A finding from one run may not reproduce in another. Mitigations:

- Detailed scenario logs (the operator can see what the sub-agent did)
- Screenshots at the moment of finding
- Numbered repro steps in the report

"I can't reproduce this" will happen sometimes. This is the cost of an adaptive testing approach; deterministic tests have the opposite problem (false negatives — they pass while real bugs slip through).

### Agent's own bugs vs. app's bugs

When the agent reports a finding, is the app actually broken or did Claude misread the page? The scenario log + screenshot is the disambiguation tool. Over time, operator trust calibrates — early runs will involve manual verification; later runs lean more on agent judgment. **Some false positives are expected and acceptable** for a v1 system.

---

## 8. Operator workflow (end-to-end)

A typical pre-launch test pass:

```
1. Finish building the new app.
2. Implement Tier 1 retrofit checklist on the new app (one-time per app,
   half a day to a day).
3. Deploy app to production URL.
4. Run: agent --plan --brief ./bap-brief.md --url https://bap.luc.org
   → produces test-plan.yaml
5. Review test-plan.yaml; edit scenarios if needed; create the listed PCO
   test accounts; fill in pco_id values.
6. Run: agent --execute
   → executes all scenarios, calls cleanup, writes findings-*.html and
     findings-*.md
7. Open findings-*.html in a browser. Triage findings. Fix bugs.
8. Re-run from step 4 (or step 6 with --focus to re-verify a specific area)
   until the report is clean.
9. Announce the app to staff.
```

---

## 9. Open implementation questions for the plan phase

These are decisions to be made during implementation planning, not now:

- Python version (3.11 or 3.12 likely).
- Exact Claude Agent SDK version and import surface (verify against current SDK docs at implementation time).
- Persistence of HMAC secrets and PCO test-account credentials on the operator's machine (env vars, `.env`, OS keychain).
- Exact Pydantic models for `TestPlan`, `Persona`, `Scenario`, `Finding`, `RunResult`.
- Logging strategy and verbosity flags.
- Test strategy for the agent itself (unit tests against a mocked test app, integration tests against a real fixture app).
- Exact CLI flag taxonomy beyond what's specified here.

---

## 10. Future work (explicitly out of scope for v1)

- **Regression agent.** Separate design pass; reuses Tier 1 contract; adds Tier 2 retrofit items; runs against actively-used prod.
- **Parallel scenario execution.** v2 if pre-launch runs become too slow.
- **`GET /admin/test/inspect` data verification path.** Tier 2 retrofit; Reporter and Executor would learn to use it when present.
- **Cross-browser testing (Firefox, WebKit).** Trivially adds via Playwright if needed.
- **Accessibility audit integration.** Plug in axe-core via Playwright if desired later.
- **CI integration.** Run the agent on every PR or every merge to main. Requires non-interactive credential handling for PCO OAuth.
- **Visual regression.** Baseline screenshot diffing; very different design.
