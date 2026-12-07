# Synthetic real-model validation runner

Default preflight hard-blocks governed HTTP. The script creates disposable state
only under tests/.react-a6-real; it contains no credentials. Original publication
is opened read-only; referenced credentials stay encrypted. Output and request
budget safeguards live in budget.py. The recorded 2026-11-05 authorization window
is closed, so --execute cannot send requests under this historical approval.
Any future validation requires a new explicit authorization and reviewed bounds.

Run from repository root with the existing API interpreter and test dependencies:

```powershell
$env:PYTHONPATH='tests/agent_comprehensive_runtime/python-packages;apps/api'
apps/api/.venv/Scripts/python.exe docs/reports/react-system-audit-20261105/real-validation/runner.py
```

Scope and actual results are recorded in ../real-analysis-report.md. This runner
validates real attachment Strategy/Verifier/Delivery over controlled synthetic
Evidence; it does not validate KB publication, HTTP Chat or the GoalSelection loop.
Never archive or commit the private control.db created during preflight.
