# new-app-agent Frontend UI — Design

**Date:** 2026-05-02
**Status:** Approved (brainstorm complete; ready for implementation plan)
**Author:** xburns (Linked UP Church IT/App Dev) with Claude
**Scope:** A local web UI for the new-app-agent that replaces the CLI workflow with a browser-based dashboard, eliminates the per-app patches needed for non-PCO auth providers, and persists app/secret/run state across sessions.

---

## 1. Purpose and scope

### What this is

A new CLI subcommand `new-app-agent ui` that boots a local FastAPI server (bound to `127.0.0.1`) and opens a browser pointed at it. The browser app provides:

- A registry of apps under test (URL, brief path, auth provider, persona seeds).
- Encrypted local storage for HMAC secrets and per-persona credentials.
- Buttons (not flags) for *Plan a Test* and *Execute Saved Plan*.
- An inline editor for the planner-generated YAML — fill in test user IDs as form fields rather than editing YAML by hand.
- A live progress timeline during scenario execution, driven by Server-Sent Events.
- Per-app run history with severity counts; click any run to view its HTML report inline.
- A pluggable auth provider model — PCO, Supabase, and "skip auth check" ship in v1; adding Auth0/Okta later is one new class.

### What this replaces

The current CLI workflow:

1. Manually setting `ANTHROPIC_API_KEY` and `TEST_MODE_HMAC_SECRET` env vars per terminal session.
2. Running `new-app-agent plan` with carefully composed flags.
3. Hand-editing `test-plan.yaml` to fill in `pco_id` values.
4. Patching the agent's source for non-PCO apps (e.g., the `--skip-auth-check` flag added for AP Portal).
5. Running `new-app-agent execute` and waiting for a black-box run to finish.
6. Hunting for the timestamped HTML report on disk.

### What this is NOT

- ❌ A multi-user or hosted version. Single-operator, localhost-only.
- ❌ A replacement for the existing CLI. The CLI keeps working alongside the UI.
- ❌ A regression-agent UI. Pre-launch testing only; the regression agent (when it exists) plugs into the same UI later.
- ❌ A custom desktop shell. Web UI in the system browser. Tauri wrap is a v2 option.
- ❌ Diff view between runs / scheduled runs / notifications when runs finish — all explicitly deferred.
- ❌ A plugin SDK for arbitrary auth providers. Adding a new provider requires a code change.

### Operating assumption

The operator's machine is theirs. No multi-tenant security model. The UI binds to localhost, secrets live in OS keychain, and the threat model is "another local process on this machine should not see my keys" — which keyring already handles.

---

## 2. High-level architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  System browser at http://localhost:8765                          │
│  Single-page app: Apps · Run History · Settings                   │
└──────────────────────────────────────────────────────────────────┘
                            │
                            ▼ HTTP / SSE
┌──────────────────────────────────────────────────────────────────┐
│  FastAPI server (127.0.0.1 only)                                  │
│  - REST: /api/apps, /api/runs, /api/plans, /api/settings          │
│  - SSE:  /api/runs/<id>/stream                                    │
│  - Static: /api/runs/<id>/report.html and screenshots             │
└──────────────────────────────────────────────────────────────────┘
                            │
            ┌───────────────┼─────────────────┐
            ▼               ▼                 ▼
      ┌──────────┐    ┌────────────┐   ┌──────────────┐
      │ apps.json│    │  keyring   │   │ runs/<app>/  │
      │ (registry│    │  (secrets) │   │  artifacts   │
      └──────────┘    └────────────┘   └──────────────┘
                            │
                            ▼ in-process
                  ┌─────────────────────┐
                  │ existing agent      │
                  │ planner/executor/   │
                  │ reporter modules    │
                  └─────────────────────┘
```

### Component breakdown

| Component | Responsibility |
|---|---|
| `ui/server.py` | FastAPI app. Binds to 127.0.0.1. Routes registered for REST, SSE, and static report serving. |
| `ui/registry.py` | CRUD against `~/.new-app-agent/apps.json`. Pydantic-validated. |
| `ui/secrets.py` | Wraps `keyring`: set/get/delete per-app HMAC secret, per-persona PCO creds, global Anthropic key. |
| `ui/run_manager.py` | Manages in-flight runs: spawns plan/execute as asyncio tasks, broadcasts progress via per-run SSE channels, persists artifacts to `runs/<app>/<run_id>/`. |
| `ui/auth_providers.py` | Pluggable auth providers: `PCOAuthProvider`, `SupabaseAuthProvider`, `NoAuthCheckProvider`. Each implements a common `health_check` interface. |
| `ui/static/` | Single-page app (HTML + Alpine.js + plain CSS). No build step. Bundled into the wheel via `importlib.resources`. |
| `ui/cli.py` | Click subcommand `new-app-agent ui` — picks a port, opens browser, runs the server. |

### Why in-process, not subprocess

The agent's planner/executor/reporter are already importable Python modules. Calling them in async tasks gives us first-class progress events for free. Subprocess + parsing stdout would be flakier and force string-based interfaces between server and agent.

### Why localhost-bound

Secrets + reports live on this server. Network exposure adds risk for zero gain. Hard-bind to `127.0.0.1`.

---

## 3. Storage layout

```
~/.new-app-agent/
├── apps.json                       # registry (no secret material)
├── runs/
│   ├── ap-portal/
│   │   ├── 2026-05-02-1430-<uuid>/
│   │   │   ├── plan.yaml
│   │   │   ├── findings.html
│   │   │   ├── findings.md
│   │   │   ├── screenshots/
│   │   │   └── run.json           # metadata: started_at, status, severity counts
│   │   └── 2026-05-02-0915-<uuid>/...
│   └── bap/
│       └── ...
└── briefs/                         # optional cached briefs (not auto-populated)
```

### `apps.json` shape

```json
{
  "version": 1,
  "apps": [
    {
      "id": "ap-portal",
      "name": "AP Portal",
      "url": "https://ap.linkedup.com",
      "brief_path": "C:\\App Development\\AP Portal\\TECHNICAL_BRIEF.md",
      "auth_provider": "supabase",
      "auth_config": { "supabase_url": "https://xyz.supabase.co" },
      "personas_seed": [
        { "id": "applicant", "user_id": "<uuid>" },
        { "id": "reviewer",  "user_id": "<uuid>" },
        { "id": "admin",     "user_id": "<uuid>" }
      ],
      "created_at": "2026-05-02T14:00:00Z"
    }
  ]
}
```

`personas_seed` is optional. When present, the planner's output is post-processed to pre-fill `pco_id` for each persona, so the operator does not re-enter UUIDs every run. Empty for new apps; populated as trust builds with each app.

### Secrets — keyring only

Stored under service `new-app-agent`:

| Account | Value |
|---|---|
| `<app_id>:hmac` | the app's `TEST_MODE_HMAC_SECRET` |
| `<app_id>:pco_email:<persona_id>` | persona email (PCO apps) |
| `<app_id>:pco_password:<persona_id>` | persona password (PCO apps) |
| `<app_id>:supabase_email:<persona_id>` | persona email (Supabase apps) |
| `<app_id>:supabase_password:<persona_id>` | persona password (Supabase apps) |
| `_anthropic_api_key` | global Anthropic key (set once) |

If `keyring` is unavailable, the UI shows an explicit error and refuses to store/read secrets. No silent fallback to plaintext.

### `run.json` shape

```json
{
  "run_id": "...",
  "app_id": "ap-portal",
  "started_at": "...",
  "finished_at": "...",
  "status": "completed | failed | cancelled",
  "severity_counts": { "critical": 2, "high": 1, "medium": 4, "low": 0 },
  "scenario_count": 8,
  "duration_seconds": 272.0,
  "report_html_path": "findings.html",
  "report_md_path": "findings.md"
}
```

The dashboard reads `run.json` files (cheap) for the history list. Reports are loaded on demand.

---

## 4. Backend API

All routes are JSON unless noted. All routes localhost-only.

```
GET    /api/apps                          → list registered apps
POST   /api/apps                          → create app
GET    /api/apps/{id}                     → app detail (incl. last 20 runs summary)
PUT    /api/apps/{id}                     → update fields
DELETE /api/apps/{id}                     → remove app + delete its keyring entries

POST   /api/apps/{id}/secrets/hmac        → set HMAC secret (body: {value})
DELETE /api/apps/{id}/secrets/hmac        → clear it
POST   /api/apps/{id}/secrets/persona     → set per-persona credentials
                                            (body: {persona_id, email, password})

POST   /api/apps/{id}/plan                → start Phase 1; returns {run_id, plan_yaml}
PUT    /api/apps/{id}/plan/{run_id}       → save edited plan back

POST   /api/apps/{id}/execute             → start Phase 2+3 against a saved plan;
                                            returns {run_id}
POST   /api/runs/{run_id}/cancel          → user-initiated cancel; runs cleanup
                                            and writes partial report

GET    /api/runs                          → flat list (filterable by app_id, status, date)
GET    /api/runs/{run_id}                 → run.json + plan + findings summary
GET    /api/runs/{run_id}/report.html     → serves HTML report (text/html)
GET    /api/runs/{run_id}/report.md       → markdown sidecar
GET    /api/runs/{run_id}/screenshots/{filename}   → individual screenshot

GET    /api/runs/{run_id}/stream          → Server-Sent Events: live progress

GET    /api/settings                      → globals (anthropic_api_key set?, models)
PUT    /api/settings                      → set globals

GET    /api/health                        → keyring works? apps.json readable?
                                            agent imports ok?
```

### SSE event types

`/api/runs/{run_id}/stream` emits:

```
event: phase           data: {"phase": "auth_health_check", ...}
event: scenario_start  data: {"scenario_id": "s03", "title": "..."}
event: tool_call       data: {"scenario_id": "s03", "tool": "browser_click", ...}
event: scenario_end    data: {"scenario_id": "s03", "status": "pass", "summary": "..."}
event: cleanup         data: {"deleted": {"invoices": 2, ...}}
event: done            data: {"status": "completed", "severity_counts": {...}}
event: error           data: {"message": "..."}
```

The frontend renders these as a live timeline.

### Cancellation contract

`POST /api/runs/{run_id}/cancel` sets a flag the executor checks between scenarios. On next check the loop stops, `cleanup_run` fires unconditionally (same try/finally guarantee as the CLI's Ctrl+C path), a partial report is written with status=`cancelled`, and `event: done` fires over SSE. Cleanup running on cancel is non-negotiable.

---

## 5. Auth provider plugin model

Three providers ship in v1. They replace the current hardcoded if/else inside `executor.auth_health_check`.

```python
class AuthProvider(Protocol):
    name: str  # "pco" | "supabase" | "none"
    def required_secret_keys(self, persona_id: str) -> list[str]: ...
    def required_app_config_keys(self) -> list[str]: ...
    def health_check(
        self, *, app_url: str, app_config: dict, secrets: dict, persona_id: str
    ) -> PersonaSession: ...
```

### `PCOAuthProvider`

- Required app config: none.
- Required secrets per persona: `pco_email`, `pco_password`.
- `health_check`: existing `real_pco_oauth_login` flow (Playwright drives the PCO OAuth dance).

### `SupabaseAuthProvider`

- Required app config: `supabase_url`.
- Required secrets per persona: `supabase_email`, `supabase_password`.
- `health_check`: navigates to the app's login URL, fills the Supabase Auth email/password form, waits for redirect back to the app domain, captures storage state. The exact selectors are app-agnostic for the standard Supabase Auth UI; if a target app uses a custom login form, the provider falls through and emits a clear error suggesting `none`.

### `NoAuthCheckProvider`

- Required app config: none.
- Required secrets per persona: none.
- `health_check`: returns an empty `PersonaSession`. Test-mode header override carries identity. Real auth bugs go uncaught — explicit trade-off, surfaced in the UI.

### Refactor of `executor.auth_health_check`

Today it does:

```python
if cred.login_as is not None:
    sess = fixture_login(...)
elif cred.pco_email and cred.pco_password:
    sess = real_pco_oauth_login(...)
else:
    raise AuthError(...)
```

After refactor:

```python
provider = AUTH_PROVIDERS[app.auth_provider]
sess = provider.health_check(
    app_url=plan.target_url,
    app_config=app.auth_config,
    secrets=secrets_for(app.id, p.id),
    persona_id=p.id,
)
```

`fixture_login` becomes a fourth provider (`fixture`) used by the agent's own integration tests. The `--skip-auth-check` flag added for AP Portal is removed; AP Portal's `apps.json` entry uses `auth_provider: "supabase"` instead.

---

## 6. Frontend

Vanilla HTML + Alpine.js for reactivity + plain CSS. No build, no framework, no node_modules. Single-page app with five views.

### View 1 — Apps dashboard

Tile per app: name, URL, last run timestamp, severity badge from last run. Empty state for first run prompts setting Anthropic API key and adding the first app.

### View 2 — App detail

Two action buttons (*Plan a Test*, *Execute Saved Plan*). Field summary (URL, auth, brief, HMAC set?). Run history table — last 20 runs with severity counts and a *view* link.

### View 3 — Plan editor (modal/route after Phase 1 completes)

Personas as form rows: id, description, user-ID input. Scenarios as draggable cards: drag to reorder, ✕ to remove, click to edit title/expected_outcome. Concerns block from the planner shown read-only. Save options: *Save plan only* / *Save and Execute*.

### View 4 — Live execution

Timeline of scenarios with status badges (waiting / running / pass / fail / inconclusive). Current step shown below: `Now: browser_click(element_id=7)`. *Cancel run* button. On `done`, view collapses to summary with *View Report* (opens HTML in new tab) and *Download PDF* buttons.

### View 5 — Settings

Anthropic API key (set/clear, never displayed). Model overrides (planner, executor, reporter — defaults shown, editable). Diagnostic block (`/api/health` results: keyring? apps.json? agent imports?).

### Tech notes

- No bundler; static files shipped via `importlib.resources` from inside the wheel.
- SSE consumed via the browser's built-in `EventSource`.
- Total static asset size target: under 50 KB (Alpine.js minified is ~15 KB).
- No external network calls from the frontend except to localhost.

---

## 7. Startup, errors, and edge cases

### Starting the UI

```
new-app-agent ui                  # default: 127.0.0.1:8765, opens browser
new-app-agent ui --port 9000      # pin port
new-app-agent ui --no-open        # don't auto-open browser
```

If port 8765 is taken, the next free port up to 8775 is used and printed to stdout.

For "double-click to launch" UX, ship `start-ui.bat` (Windows) and `start-ui.command` (macOS) shell wrappers that run `uv run new-app-agent ui`. Pin to taskbar / Dock.

### First-run experience

If `~/.new-app-agent/apps.json` doesn't exist, the dashboard shows a one-card empty state with two prompts: "Set your Anthropic API key" and "Add your first app." No magic discovery.

### Error handling

| Failure | UI surface |
|---|---|
| `keyring` unavailable on host | Top banner: "Secure storage unavailable. Install python-keyring backend." Secret-setting UI disabled. |
| Anthropic API key missing or invalid | Plan/Execute buttons disabled, tooltip explains why. |
| HMAC secret missing for an app | App detail shows ⚠ next to the field; Execute disabled. |
| Brief file path doesn't exist | App detail shows ⚠ on the Brief field; Plan still works after fix. |
| Pre-run sanity check finds orphans | Modal: "N orphaned test records on the target. Sweep manually before this run." Buttons: *Run anyway* / *Cancel*. |
| Auth health check fails for one persona | Run continues; failed persona's scenarios marked Inconclusive. |
| Cleanup endpoint fails after a run | Critical banner at top of report. Run still saved. Dashboard tile shows ⚠. |
| User closes browser tab mid-run | Run continues server-side. SSE reconnects on reopen. |
| User Ctrl+Cs the `ui` server mid-run | Signal handler runs cleanup for any in-flight runs, then exits. |
| Two browser tabs trigger Execute simultaneously | Backend rejects second with HTTP 409 + "another run in progress for this app." |

### Concurrency

One run at a time per app. In-flight runs tracked in memory (`run_manager.active_runs: dict[app_id, run_id]`). Multiple apps may run concurrently in v1 but it is not optimized for; tests cover the single-app case.

### Security

- 127.0.0.1 only, no external bind.
- No auth on the local UI. Threat model: the box is yours. If something else local is calling localhost on port 8765 with malicious intent, you have larger concerns.
- HMAC secrets, persona credentials, Anthropic key: keyring only. Never written to `apps.json`. Never logged.
- HTML report served from disk via FastAPI; the run_id segment is validated against a UUID regex; absolute path is rooted at `~/.new-app-agent/runs/`. Path-traversal protected.

---

## 8. Operator workflow (end-to-end)

A typical run after the UI is set up:

```
1. Start the UI (CLI command or pinned shortcut).
2. Click an app tile → app detail.
3. Click "Plan a Test" → wait ~10s for Phase 1 to complete.
4. Review/edit the plan in the form. Save plan.
   (If personas_seed was filled in earlier, user IDs are already populated.)
5. Click "Save and Execute" — switches to live timeline view.
6. Watch scenarios execute. Optionally cancel.
7. When done, click "View Report" — HTML opens in new tab.
8. Triage findings. Fix bugs. Repeat from step 3.
```

A new app's onboarding:

```
1. Click "Add App" on the dashboard.
2. Enter name, URL, brief path, pick auth provider, fill any provider config.
3. Set the HMAC secret (paste from Secret Manager / .env / wherever).
4. Set per-persona credentials if PCO/Supabase. Add personas_seed user IDs.
5. Save. App tile appears on dashboard.
```

---

## 9. Future work (deferred)

- **Tauri wrap.** The same web UI packaged as a true desktop app — system tray icon, native notifications.
- **VSCode extension.** A thin launcher that opens the running UI; pulls `TECHNICAL_BRIEF.md` from the active workspace.
- **Custom auth provider plugin SDK** — let operators add provider classes without modifying agent source.
- **Diff between runs.** Compare findings of two runs side-by-side.
- **Scheduled runs.** `cron`-style recurring runs with email/Slack on critical findings.
- **Multi-user/hosted variant.** Shared instance with auth — major redesign, not v2 territory.
- **Regression-agent integration.** When that agent exists, plug into the same UI surface.
- **Run notification beyond browser tab.** Desktop notification, Slack, email — explicitly out of v1.

---

## 10. Open implementation questions for the plan phase

These are decisions to be made during implementation planning, not now:

- Exact FastAPI router organization (one file vs. per-resource).
- Pydantic models for the API layer — likely separate from the agent's existing models.
- Async strategy for run_manager: per-run task vs. ProcessPoolExecutor. The agent's planner/executor are sync today; bridging via `asyncio.to_thread` is the simplest path.
- Alpine.js version pin (latest stable as of implementation).
- Test strategy: pytest + httpx.AsyncClient for the FastAPI surface; Playwright for the SPA itself (smoke only, not full E2E).
- The `start-ui.bat` / `start-ui.command` content and where they live in the repo.
