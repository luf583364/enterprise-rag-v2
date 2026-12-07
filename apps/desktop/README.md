# DHE development desktop client

This module is an Electron shell for local development. It displays the
launcher status page while the existing `start-dev.ps1` prepares FastAPI and
Vite, then loads the Vue application from `http://127.0.0.1:5173/login` in a
standalone desktop window.

It is not a production installer: FastAPI is not packaged as an executable,
the database is not embedded, and the browser development workflow remains
available.

## Prerequisites

- Windows PowerShell 5.1 or later.
- Node.js and npm on `PATH`.
- The backend Python virtual environment at `apps/api/.venv` with pip.
- Installed web dependencies under `apps/web/node_modules`.
- Installed desktop dependencies under `apps/desktop/node_modules`.

Every desktop startup (including Retry) checks the installed backend packages
against the current `apps/api/pyproject.toml` runtime requirements. Missing or
out-of-range packages are installed before database preparation. Satisfied
versions and optional extras are preserved. The launcher checks installed
dependency compatibility and exercises the enabled chat runtime's SQLite
checkpoint reader in memory before reporting
success. Failure stops startup and the launcher log contains the reason.
An owned development API is restarted when its packages change. A maintenance
runtime that needs dependency changes must be updated through maintenance.

Run this once when the
desktop dependencies are missing:

```powershell
cd apps\desktop
npm install
```


## Start

From the repository root:

```powershell
.\start-desktop-dev.ps1
```

The wrapper verifies Node.js, npm, and the local Electron executable before it
runs `npm run dev` in this directory. Electron delegates API, database-migration,
Vite, port-reuse, and health-check behavior to the existing root
`start-dev.ps1` launcher mode.

For validation screenshots:

```powershell
.\start-desktop-dev.ps1 `
  -ScreenshotDirectory .\artifacts\desktop-screenshots `
  -ReadyDelayMilliseconds 1200
```

The screenshot directory receives `launcher-ready.png` and
`desktop-main-window.png`. The delay accepts `0` through `10000` milliseconds;
omit it to use the desktop default. These settings affect only the current
launcher process.

The checked-in acceptance evidence was captured from the real Electron window
on Windows, not from a source HTML page:

- [Launcher ready](../../docs/assets/desktop-dev/launcher-ready.png)
- [Desktop main window](../../docs/assets/desktop-dev/desktop-main-window.png)

Developer tools are available only in development mode through the application
menu or `Ctrl+Shift+I`. Each desktop launch creates a durable local session at
`logs\desktop-runtime\<timestamp>-<process-id>\`:

- `launcher.log` records desktop startup, launcher events, and errors. The same
  records are also printed in the startup terminal with a `[DHE]` prefix.
- `api.stdout.log` / `api.stderr.log` and `web.stdout.log` / `web.stderr.log`
  retain the output and errors from services that this launch starts.
- `session.json` identifies the session and the related action-audit directory.

Business actions and request-level failures remain append-only in
`logs\query_log\queries.jsonl`, `audit.jsonl`, and `spans.jsonl`. Use the
request ID to correlate those records with the service and launcher logs.

## Runtime and shutdown behavior

- Each desktop launch restarts an API process only when it is verified as
  repository-owned, so the current backend worktree is loaded. An unidentified
  listener on port `5100` is never stopped or reused.
- Existing Web listeners on port `5173` are reused.
- Closing Electron does not batch-kill Python, Node.js, or PowerShell processes.
- Under the current development-stability policy, services started by the
  launcher also remain available for browser development after Electron exits.
- Stop a service manually only when you can identify the exact process you own.

The desktop window keeps Electron security defaults configured by the module:
context isolation is enabled, Node.js integration is disabled, sandboxing and
web security are enabled, permissions are denied by default, navigation is
restricted to the local Vue origin, and external links open in the system
browser.

## Optional manual shortcut

To create a shortcut yourself, point it to `powershell.exe` with these
arguments (replace the repository path if needed):

```text
-NoProfile -ExecutionPolicy Bypass -File "E:\TraeWorkStation\enterprise-rag-v2\start-desktop-dev.ps1"
```

Set the shortcut working directory to the repository root. No shortcut is
created automatically.
