"""Authenticated thin HTTP CLI for governed KB Release operations."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.core.config import deployment_api_key_configured, get_settings
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError


_PREFIX = "/api/admin/knowledge-base-operations"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_DNS_NAME_RE = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
)
_ENVIRONMENT_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_COOKIE_NAME_RE = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]{1,128}")
_COOKIE_VALUE_RE = re.compile(r"[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]{1,4096}")


@dataclass(frozen=True, slots=True)
class _Command:
    method: str
    path: str
    payload: dict[str, object] | None = None
    requires_session: bool = False


class _RejectRedirects(HTTPRedirectHandler):
    """Keep the operator credential on the one approved loopback origin."""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--base-url", default="http://127.0.0.1:5100")
    parser.add_argument(
        "--session-token-env",
        help="environment variable name containing the server-issued session token",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    history = commands.add_parser("history")
    history.add_argument("--kb-id", required=True)
    validate = commands.add_parser("validate")
    validate.add_argument("--kb-id", required=True)
    validate.add_argument("--release-id", required=True)
    for name in ("activate", "rollback"):
        switch = commands.add_parser(name)
        switch.add_argument("--kb-id", required=True)
        switch.add_argument("--release-id", required=True)
        switch.add_argument("--expected-active-release-id")
        switch.add_argument("--expected-row-version", required=True, type=int)
        switch.add_argument("--reason", required=True)

    profile_draft = commands.add_parser("profile-draft")
    profile_draft.add_argument("--kb-id", required=True)
    profile_draft.add_argument("--name", required=True)
    profile_draft.add_argument("--description", required=True)
    profile_draft.add_argument("--routing-term", action="append", default=[])
    profile_draft.add_argument("--business-domain", action="append", default=[])
    profile_draft.add_argument("--entity-type", action="append", default=[])
    _add_expected_head_arguments(profile_draft)

    publish_profile = commands.add_parser("publish-profile")
    publish_profile.add_argument("--kb-id", required=True)
    publish_profile.add_argument("--profile-draft-id", required=True)
    publish_profile.add_argument("--expected-profile-draft-hash", required=True)
    publish_profile.add_argument("--human-confirmed", action="store_true", required=True)
    _add_expected_head_arguments(publish_profile)

    candidate_indexes = commands.add_parser("build-candidate-indexes")
    candidate_indexes.add_argument("--kb-id", required=True)
    candidate_indexes.add_argument("--content-version-id", required=True)
    candidate_indexes.add_argument("--expected-content-manifest-hash", required=True)
    _add_expected_head_arguments(candidate_indexes)

    profile_index = commands.add_parser("build-profile-index")
    profile_index.add_argument(
        "--member",
        action="append",
        nargs=2,
        required=True,
        metavar=("KB_ID", "PROFILE_VERSION_ID"),
    )

    release = commands.add_parser("build-release")
    release.add_argument("--kb-id", required=True)
    release.add_argument("--content-version-id", required=True)
    release.add_argument("--document-index-version-id", required=True)
    release.add_argument("--table-fact-index-version-id", required=True)
    release.add_argument("--profile-version-id", required=True)
    release.add_argument("--profile-index-version-id", required=True)
    _add_expected_head_arguments(release)
    return parser


def _command(args: argparse.Namespace) -> _Command:
    if args.command == "build-profile-index":
        members = sorted((kb_id, profile_version_id) for kb_id, profile_version_id in args.member)
        if any(not kb_id or not profile_version_id for kb_id, profile_version_id in members):
            raise ValueError("profile index members must use non-empty logical IDs")
        if len(members) != len(set(members)):
            raise ValueError("profile index members must be unique")
        return _Command(
            "POST",
            f"{_PREFIX}/profile-indexes/build",
            {
                "members": [
                    {"kb_id": kb_id, "profile_version_id": profile_version_id}
                    for kb_id, profile_version_id in members
                ]
            },
            requires_session=True,
        )

    kb_id = quote(args.kb_id, safe="")
    if args.command == "history":
        return _Command("GET", f"{_PREFIX}/kb/{kb_id}/releases")
    if args.command == "validate":
        release_id = quote(args.release_id, safe="")
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/releases/{release_id}/validate",
            {},
        )
    if args.command in {"activate", "rollback"}:
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/{args.command}",
            {
                "release_id": args.release_id,
                "expected_active_release_id": args.expected_active_release_id,
                "expected_row_version": args.expected_row_version,
                "reason": args.reason,
            },
            requires_session=True,
        )
    if args.command == "profile-draft":
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/profile-drafts",
            {
                "name": args.name,
                "description": args.description,
                "routing_terms": args.routing_term,
                "business_domains": args.business_domain,
                "entity_types": args.entity_type,
                "expected_active_release_id": _expected_active_release_id(args),
                "expected_row_version": args.expected_row_version,
            },
            requires_session=True,
        )
    if args.command == "publish-profile":
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/profile-versions/publish",
            {
                "profile_draft_id": args.profile_draft_id,
                "expected_profile_draft_hash": args.expected_profile_draft_hash,
                "human_confirmed": args.human_confirmed,
                "expected_active_release_id": _expected_active_release_id(args),
                "expected_row_version": args.expected_row_version,
            },
            requires_session=True,
        )
    if args.command == "build-candidate-indexes":
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/candidate-indexes/build",
            {
                "content_version_id": args.content_version_id,
                "expected_content_manifest_hash": args.expected_content_manifest_hash,
                "expected_active_release_id": _expected_active_release_id(args),
                "expected_row_version": args.expected_row_version,
            },
            requires_session=True,
        )
    if args.command == "build-release":
        return _Command(
            "POST",
            f"{_PREFIX}/kb/{kb_id}/releases/build",
            {
                "content_version_id": args.content_version_id,
                "document_index_version_id": args.document_index_version_id,
                "table_fact_index_version_id": args.table_fact_index_version_id,
                "profile_version_id": args.profile_version_id,
                "profile_index_version_id": args.profile_index_version_id,
                "expected_active_release_id": _expected_active_release_id(args),
                "expected_row_version": args.expected_row_version,
            },
            requires_session=True,
        )
    raise ValueError("unsupported command")


def _add_expected_head_arguments(command: argparse.ArgumentParser) -> None:
    expected = command.add_mutually_exclusive_group(required=True)
    expected.add_argument("--expected-active-release-id")
    expected.add_argument("--expect-no-active-release", action="store_true")
    command.add_argument("--expected-row-version", required=True, type=int)


def _expected_active_release_id(args: argparse.Namespace) -> str | None:
    if args.expect_no_active_release:
        return None
    value = args.expected_active_release_id
    if not isinstance(value, str) or not value:
        raise ValueError("expected active release intent is required")
    return value


def _request(
    *,
    base_url: str,
    api_key: str | None,
    command: _Command,
    session_cookie: tuple[str, str] | None = None,
) -> object:
    origin = _validated_base_origin(base_url=base_url)
    if not command.path.startswith("/") or command.path.startswith("//"):
        raise ValueError("command path must be origin-relative")
    headers = _authentication_headers(
        api_key=api_key,
        session_cookie=session_cookie,
        requires_session=command.requires_session,
    )
    headers["Content-Type"] = "application/json"
    encoded = (
        json.dumps(command.payload, ensure_ascii=False).encode("utf-8")
        if command.payload is not None
        else None
    )
    request = Request(
        f"{origin}{command.path}",
        data=encoded,
        method=command.method,
        headers=headers,
    )
    opener = build_opener(ProxyHandler({}), _RejectRedirects())
    with opener.open(request, timeout=15) as response:
        raw = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ValueError("response too large")
    return json.loads(raw)


def _authentication_headers(
    *,
    api_key: str | None,
    session_cookie: tuple[str, str] | None,
    requires_session: bool,
) -> dict[str, str]:
    if session_cookie is not None:
        if api_key is not None:
            raise ValueError("exactly one authentication mechanism is allowed")
        cookie_name, token = session_cookie
        if _COOKIE_NAME_RE.fullmatch(cookie_name) is None:
            raise ValueError("invalid session cookie name")
        if _COOKIE_VALUE_RE.fullmatch(token) is None:
            raise ValueError("invalid session token")
        return {"Cookie": f"{cookie_name}={token}"}
    if requires_session:
        raise ValueError("server-issued session is required")
    if api_key is None or not deployment_api_key_configured(api_key):
        raise ValueError("deployment API key is unavailable")
    return {"X-API-Key": api_key}


def _resolve_authentication(
    *,
    session_token_env: str | None,
    command: _Command,
    settings: object,
) -> tuple[str | None, tuple[str, str] | None]:
    if session_token_env is not None:
        if _ENVIRONMENT_NAME_RE.fullmatch(session_token_env) is None:
            raise ValueError("invalid session environment variable name")
        token = os.environ.get(session_token_env)
        if token is None:
            raise ValueError("session environment variable is unavailable")
        cookie_name = getattr(settings, "auth_cookie_name", None)
        if not isinstance(cookie_name, str):
            raise ValueError("session cookie configuration is unavailable")
        _authentication_headers(
            api_key=None,
            session_cookie=(cookie_name, token),
            requires_session=command.requires_session,
        )
        return None, (cookie_name, token)
    if command.requires_session:
        raise ValueError("server-issued session is required")
    api_key = getattr(settings, "api_key", None)
    if not isinstance(api_key, str) or not deployment_api_key_configured(api_key):
        raise ValueError("deployment API key is unavailable")
    return api_key, None


def _validated_base_origin(
    *,
    base_url: str,
) -> str:
    origin, _scheme, is_loopback = _parse_origin(base_url)
    if not is_loopback:
        raise ValueError("base URL must use a loopback host")
    return origin


def _parse_origin(value: str) -> tuple[str, str, bool]:
    if not value or value != value.strip():
        raise ValueError("origin must not contain surrounding whitespace")
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except (UnicodeError, ValueError) as exc:
        raise ValueError("invalid origin") from exc
    if scheme not in {"http", "https"} or hostname is None:
        raise ValueError("origin must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("origin must not contain userinfo")
    if parsed.path or parsed.query or parsed.fragment:
        raise ValueError("origin must not contain path, query, or fragment")
    try:
        hostname.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("origin hostname must be ASCII") from exc

    normalized_host = hostname.lower()
    try:
        address = ipaddress.ip_address(normalized_host)
    except ValueError:
        if _DNS_NAME_RE.fullmatch(normalized_host) is None:
            raise ValueError("invalid origin hostname")
        is_loopback = normalized_host == "localhost"
        rendered_host = normalized_host
    else:
        is_loopback = address.is_loopback
        rendered_host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    rendered_port = f":{port}" if port is not None else ""
    return f"{scheme}://{rendered_host}{rendered_port}", scheme, is_loopback


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    settings = get_settings()
    try:
        command = _command(args)
        api_key, session_cookie = _resolve_authentication(
            session_token_env=args.session_token_env,
            command=command,
            settings=settings,
        )
        result = _request(
            base_url=args.base_url,
            api_key=api_key,
            session_cookie=session_cookie,
            command=command,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except HTTPError as exc:
        code = _safe_remote_code(exc)
        print(json.dumps({"error": code}, sort_keys=True), file=sys.stderr)
        return 2
    except (URLError, OSError, UnicodeError, ValueError):
        print(json.dumps({"error": "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"}), file=sys.stderr)
        return 2


def _safe_remote_code(exc: HTTPError) -> str:
    try:
        raw = exc.read(_MAX_RESPONSE_BYTES + 1)
        payload: Any = json.loads(raw)
        code = payload.get("detail", {}).get("code")
        if isinstance(code, str):
            return KnowledgeBaseOperationsError(code).code
    except (OSError, UnicodeError, ValueError, AttributeError):
        pass
    return "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"


if __name__ == "__main__":
    raise SystemExit(main())
