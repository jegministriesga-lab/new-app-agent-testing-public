# new-app-agent

Pre-launch functional QA agent for Linked UP Church apps. Reads a technical brief,
plans a test pass, runs the app through Playwright with Claude-driven scenarios,
and produces a self-contained HTML report.

See [design spec](docs/superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md)
for full architecture.

## Setup

```bash
uv sync
uv run playwright install chromium
```

Set environment variables:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
export TEST_MODE_HMAC_SECRET=<shared with target app>
```

For real PCO OAuth (skip when running against the fixture app), per persona:

```bash
export PCO_EMAIL_APPLICANT=test-applicant@church.org
export PCO_PASSWORD_APPLICANT=...
# and so on per persona id
```

## Workflow

### 1. Retrofit the target app

Implement the [Tier-1 retrofit checklist](docs/retrofit-checklist.md) in the
target app. Estimated half-day to a day per app. The fixture app under
`tests/fixtures/fixture_app/` is a reference implementation.

### 2. Plan

```bash
uv run new-app-agent plan \
  --brief ./bap-brief.md \
  --url https://bap.luc.org \
  --out ./bap-plan.yaml
```

Review the YAML plan. Edit/add/remove scenarios as needed. Then create the
PCO test accounts listed in `personas:` and fill in their `pco_id` values.

### 3. Execute

```bash
uv run new-app-agent execute \
  --plan ./bap-plan.yaml \
  --brief ./bap-brief.md
```

A few flags worth knowing:

- `--headed` — show the browser instead of running headless. Useful for debugging.
- `--out-prefix` — override the output filename (default `findings-<app>-<ts>`).
- `--fixture` — for tests against the fixture app, treat `pco_id` as a `login_as`
  value rather than driving real PCO OAuth.

Outputs are written to `./findings-<app>-<timestamp>.{html,md}` and a sibling
`-screenshots/` folder.

## Web UI (recommended)

Instead of the CLI, you can use the local web UI:

```bash
uv run new-app-agent ui
```

This starts a localhost server (default port 8765) and opens your browser. From the UI:

1. **Settings → Anthropic API key.** Set once. Stored in your OS keychain.
2. **+ Add App.** Enter name, URL, brief path, auth provider (PCO / Supabase / None).
3. **Set HMAC secret.** Paste the value from your app's Secret Manager.
4. **For PCO/Supabase apps:** add personas, then save per-persona email/password.
5. **Click "Plan a Test"** — review the generated YAML inline as a form.
6. **"Save and Execute"** — watch the live timeline. View report when done.

The UI persists app config in `~/.new-app-agent/apps.json` and run artifacts in `~/.new-app-agent/runs/<app>/<run_id>/`. Secrets live in the OS keychain, never in plaintext on disk.

### Migration from CLI workflow

If you were using `new-app-agent execute --skip-auth-check`, the flag is gone. Set the app's auth provider to `none` instead:

- Add the app via the UI with `Auth provider: None`, OR
- Edit `~/.new-app-agent/apps.json` to set `"auth_provider": "none"`.

The override-only execution path no longer requires a code patch.

## Failure modes

| What you'll see | What it means |
|---|---|
| `Brief does not specify permissions...` | Add a Permissions section to the brief. |
| `Aborting: N orphaned test records...` | A previous run's cleanup didn't complete. Investigate / sweep manually. |
| `cleanup failed: ...` | The cleanup endpoint returned an error. Check app logs. |
| Auth health: persona=✗ | OAuth login broke for that persona. Verify credentials, then re-run. |

## Project layout

- `src/new_app_agent/` — agent source
- `tests/fixtures/fixture_app/` — reference implementation of the test-mode contract
- `tests/unit/` — fast unit tests
- `tests/integration/` — slower tests using Playwright + a running fixture app
- `docs/superpowers/specs/` — design specs
- `docs/superpowers/plans/` — implementation plans
- `docs/retrofit-checklist.md` — per-app retrofit instructions

## Running the test suite

```bash
uv run pytest -v
```
