"""Fail-closed readiness check for recording and publishing the FDE demo.

Run from the repository root:

    python -m scripts.showcase.preflight_showcase --stage record

The report contains only bounded status metadata. Credentials, cookies, raw
customer rows and model keys are never serialized.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# The test suite imports this file directly while its working directory is
# ``apps/api``. Make the repository namespace importable without depending on
# the caller's current directory.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.showcase.shared import (  # noqa: E402 - direct script import bootstraps repo root
    API_ROOT,
    REPO_ROOT,
    WEB_ROOT,
    credentials_from_environment,
)


REQUIRED_FLAGS = (
    "ui",
    "chat_api",
    "observability",
    "authorized_resource_routing",
    "document_rag_primary_v1",
    "execution_evidence_comparison",
    "analysis_shadow_v1",
    "analysis_shadow_review_v1",
)
REQUIRED_COUNTS = (
    "bad_cases",
    "experiment_runs",
    "execution_evidence_comparisons",
    "analysis_shadow_comparisons",
    "report_snapshots",
)
SUPPORTED_STAGES = frozenset({"record", "final"})


class CheckResult:
    def __init__(self, *, status: str, code: str, message: str) -> None:
        self.status = status
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"status": self.status, "code": self.code, "message": self.message}


class PreflightReport:
    def __init__(self, *, stage: str, checks: Sequence[CheckResult]) -> None:
        self.stage = stage
        self.checks = list(checks)
        self.ok = all(item.status != "fail" for item in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "showcase-preflight.v1",
            "stage": self.stage,
            "ok": self.ok,
            "checks": [item.to_dict() for item in self.checks],
        }


def _check(condition: bool, code: str, ok_message: str, fail_message: str) -> CheckResult:
    return CheckResult(
        status="pass" if condition else "fail",
        code=code,
        message=ok_message if condition else fail_message,
    )


def evaluate_snapshot(snapshot: Mapping[str, Any], *, stage: str) -> PreflightReport:
    """Evaluate an already-sanitized runtime snapshot.

    ``record`` permits absent post-production tooling so a raw browser video
    can still be captured. ``final`` fails closed until the final MP4 can be
    probed and reproduced.
    """

    if stage not in SUPPORTED_STAGES:
        raise ValueError(f"stage must be one of {sorted(SUPPORTED_STAGES)}")

    checks: list[CheckResult] = []
    api = snapshot.get("api") if isinstance(snapshot.get("api"), Mapping) else {}
    web = snapshot.get("web") if isinstance(snapshot.get("web"), Mapping) else {}
    identity = (
        snapshot.get("identity") if isinstance(snapshot.get("identity"), Mapping) else {}
    )
    flags = snapshot.get("flags") if isinstance(snapshot.get("flags"), Mapping) else {}
    counts = snapshot.get("counts") if isinstance(snapshot.get("counts"), Mapping) else {}
    release = snapshot.get("release") if isinstance(snapshot.get("release"), Mapping) else {}
    tools = snapshot.get("tools") if isinstance(snapshot.get("tools"), Mapping) else {}

    checks.append(
        _check(
            int(api.get("status") or 0) == 200,
            "API_UNAVAILABLE",
            "API 可访问",
            "API 未返回 HTTP 200",
        )
    )
    checks.append(
        _check(
            int(web.get("status") or 0) == 200,
            "WEB_UNAVAILABLE",
            "Web 可访问",
            "Web 未返回 HTTP 200",
        )
    )
    admin_ready = (
        identity.get("role") == "admin"
        and bool(identity.get("username"))
        and identity.get("must_change_password") is False
    )
    checks.append(
        _check(
            admin_ready,
            "ADMIN_REQUIRED",
            "演示管理员身份可用",
            "账号不是可直接登录的管理员，或仍要求修改密码",
        )
    )

    missing_flags = [name for name in REQUIRED_FLAGS if flags.get(name) is not True]
    checks.append(
        _check(
            not missing_flags,
            "REQUIRED_FLAG_DISABLED",
            "演示所需功能开关已启用",
            f"演示所需开关未启用：{', '.join(missing_flags) or 'unknown'}",
        )
    )

    indexes = snapshot.get("active_indexes")
    active_indexes = indexes if isinstance(indexes, list) else []
    usable_indexes = [
        item
        for item in active_indexes
        if isinstance(item, Mapping)
        and bool(item.get("index_id"))
        and int(item.get("chunk_count") or 0) > 0
    ]
    checks.append(
        _check(
            bool(usable_indexes),
            "ACTIVE_INDEX_REQUIRED",
            "至少一个有内容的 active index 可用",
            "没有可用于真实检索的 active index",
        )
    )

    missing_data = [name for name in REQUIRED_COUNTS if int(counts.get(name) or 0) <= 0]
    checks.append(
        _check(
            not missing_data,
            "SHOWCASE_DATA_INCOMPLETE",
            "质量闭环与报告展示数据完整",
            f"演示数据为空：{', '.join(missing_data) or 'unknown'}",
        )
    )

    active_commit = str(release.get("active_commit") or "").strip()
    head_commit = str(release.get("head_commit") or "").strip()
    provenance_matches = (
        bool(active_commit)
        and bool(head_commit)
        and active_commit == head_commit
        and release.get("dirty") is False
    )
    if provenance_matches:
        checks.append(
            CheckResult(
                status="pass",
                code="RELEASE_PROVENANCE_MISMATCH",
                message="active release 与当前干净提交一致",
            )
        )
    else:
        checks.append(
            CheckResult(
                status="warn" if stage == "record" else "fail",
                code="RELEASE_PROVENANCE_MISMATCH",
                message="active release 与当前提交/工作区不一致；成片发布前必须修正",
            )
        )

    checks.append(
        _check(
            tools.get("playwright") is True,
            "PLAYWRIGHT_UNAVAILABLE",
            "Playwright 依赖可用",
            "缺少受版本管理的 Playwright 依赖",
        )
    )
    checks.append(
        _check(
            tools.get("browser") is True,
            "BROWSER_UNAVAILABLE",
            "可控浏览器可用",
            "未找到 Playwright 浏览器或受支持的系统浏览器",
        )
    )

    for tool_name, code in (("ffmpeg", "FFMPEG_UNAVAILABLE"), ("ffprobe", "FFPROBE_UNAVAILABLE")):
        available = tools.get(tool_name) is True
        if available:
            checks.append(CheckResult(status="pass", code=code, message=f"{tool_name} 可用"))
        else:
            checks.append(
                CheckResult(
                    status="warn" if stage == "record" else "fail",
                    code=code,
                    message=f"缺少 {tool_name}；录屏可继续，但最终 MP4 不能验收",
                )
            )

    return PreflightReport(stage=stage, checks=checks)


def _http_json(
    opener: urllib.request.OpenerDirector,
    url: str,
    *,
    payload: Mapping[str, Any] | None = None,
    method: str | None = None,
    timeout_seconds: float = 8.0,
) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method or ("POST" if data else "GET"),
    )
    try:
        with opener.open(request, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8", errors="replace")
            return int(response.status), json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        return int(exc.code), None
    except (OSError, TimeoutError, ValueError):
        return 0, None


def _http_status(url: str, *, timeout_seconds: float = 8.0) -> int:
    request = urllib.request.Request(url, headers={"Accept": "text/html"}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (OSError, TimeoutError, ValueError):
        return 0


def _database_snapshot() -> tuple[list[dict[str, Any]], dict[str, int]]:
    sys.path.insert(0, str(API_ROOT))
    try:
        from sqlalchemy import create_engine, inspect, text

        from app.core.config import get_settings

        database_url = get_settings().database_url
        engine = create_engine(database_url, future=True)
        inspector = inspect(engine)
        table_names = set(inspector.get_table_names())
        counts: dict[str, int] = {}
        with engine.connect() as connection:
            for table_name in REQUIRED_COUNTS:
                if table_name not in table_names:
                    counts[table_name] = 0
                else:
                    counts[table_name] = int(
                        connection.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one()
                    )

            active_indexes: list[dict[str, Any]] = []
            if "index_versions" in table_names:
                columns = {item["name"] for item in inspector.get_columns("index_versions")}
                kb_column = "kb_id" if "kb_id" in columns else "knowledge_base_id"
                index_column = "index_id" if "index_id" in columns else "version_id"
                chunk_column = "chunk_count" if "chunk_count" in columns else None
                status_column = "status" if "status" in columns else None
                if {kb_column, index_column} <= columns and status_column:
                    chunk_projection = chunk_column or "0"
                    rows = connection.execute(
                        text(
                            f'SELECT "{kb_column}", "{index_column}", "{chunk_projection}" '
                            f'FROM "index_versions" WHERE "{status_column}" = :status'
                        ),
                        {"status": "active"},
                    ).all()
                    active_indexes = [
                        {"kb_id": row[0], "index_id": row[1], "chunk_count": int(row[2] or 0)}
                        for row in rows
                    ]
        engine.dispose()
        return active_indexes, counts
    except Exception:
        return [], {name: 0 for name in REQUIRED_COUNTS}
    finally:
        try:
            sys.path.remove(str(API_ROOT))
        except ValueError:
            pass


def _git_value(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *arguments],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except (OSError, subprocess.CalledProcessError):
        return ""
    return completed.stdout.strip()


def _active_release_commit() -> str:
    release_dir = REPO_ROOT / "data" / "releases"
    if not release_dir.exists():
        return ""
    manifests: list[tuple[float, Path]] = []
    for path in release_dir.glob("*.json"):
        try:
            manifests.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _mtime, path in sorted(manifests, reverse=True):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, Mapping):
            continue
        state = str(payload.get("status") or payload.get("state") or "").lower()
        if state and state not in {"active", "primary", "current"}:
            continue
        commit = payload.get("git_commit") or payload.get("commit") or payload.get("commit_sha")
        if commit:
            return str(commit).strip()
    return ""


def _tool_snapshot() -> dict[str, bool]:
    package_json = WEB_ROOT / "package.json"
    declared_playwright = False
    try:
        package = json.loads(package_json.read_text(encoding="utf-8"))
        dependencies: dict[str, Any] = {}
        dependencies.update(package.get("dependencies") or {})
        dependencies.update(package.get("devDependencies") or {})
        declared_playwright = "@playwright/test" in dependencies
    except (OSError, ValueError, TypeError):
        pass

    browser_candidates = (
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    )
    managed_ffmpeg_bin = REPO_ROOT / ".tools" / "ffmpeg" / "9.0" / "bin"
    return {
        "playwright": declared_playwright
        and (WEB_ROOT / "node_modules" / "@playwright" / "test").exists(),
        "browser": any(path.is_file() for path in browser_candidates),
        "ffmpeg": (managed_ffmpeg_bin / "ffmpeg.exe").is_file()
        or shutil.which("ffmpeg") is not None,
        "ffprobe": (managed_ffmpeg_bin / "ffprobe.exe").is_file()
        or shutil.which("ffprobe") is not None,
    }


def collect_snapshot(*, api_url: str, web_url: str) -> dict[str, Any]:
    username, password = credentials_from_environment()
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))

    api_status, health = _http_json(opener, f"{api_url.rstrip('/')}/healthz")
    login_status, login = _http_json(
        opener,
        f"{api_url.rstrip('/')}/api/auth/login",
        payload={"username": username, "password": password},
    )
    identity: dict[str, Any] = {"username": username}
    if login_status == 200 and isinstance(login, Mapping):
        user = login.get("user")
        if isinstance(user, Mapping):
            identity.update(
                {
                    "username": str(user.get("username") or username),
                    "role": user.get("role"),
                    "must_change_password": user.get("must_change_password"),
                }
            )

    ready_status, ready = _http_json(opener, f"{api_url.rstrip('/')}/readyz")
    flags: dict[str, Any] = {}
    if isinstance(ready, Mapping) and isinstance(ready.get("flags"), Mapping):
        flags = dict(ready["flags"])
    elif isinstance(health, Mapping) and isinstance(health.get("flags"), Mapping):
        flags = dict(health["flags"])

    # A readiness probe must not accumulate browser sessions in the identity
    # store. The cookie is memory-only and the server-side token is revoked
    # immediately after the authenticated checks complete.
    if login_status == 200:
        _http_json(opener, f"{api_url.rstrip('/')}/api/auth/logout", method="POST")

    active_indexes, counts = _database_snapshot()
    head_commit = _git_value("rev-parse", "HEAD")
    dirty = bool(_git_value("status", "--porcelain"))
    return {
        "api": {"status": api_status, "ready_status": ready_status},
        "web": {"status": _http_status(web_url)},
        "identity": identity,
        "flags": flags,
        "active_indexes": active_indexes,
        "counts": counts,
        "release": {
            "active_commit": _active_release_commit(),
            "head_commit": head_commit,
            "dirty": dirty,
        },
        "tools": _tool_snapshot(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the local FDE showcase runtime")
    parser.add_argument("--stage", choices=sorted(SUPPORTED_STAGES), default="record")
    parser.add_argument(
        "--api-url", default=os.environ.get("SHOWCASE_API_URL", "http://127.0.0.1:5100")
    )
    parser.add_argument(
        "--web-url", default=os.environ.get("SHOWCASE_BASE_URL", "http://127.0.0.1:5173")
    )
    args = parser.parse_args(argv)
    try:
        snapshot = collect_snapshot(api_url=args.api_url, web_url=args.web_url)
        report = evaluate_snapshot(snapshot, stage=args.stage)
    except RuntimeError as exc:
        report = PreflightReport(
            stage=args.stage,
            checks=[CheckResult(status="fail", code="CREDENTIALS_REQUIRED", message=str(exc))],
        )
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
