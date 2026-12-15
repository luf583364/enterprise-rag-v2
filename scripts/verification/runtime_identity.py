"""Verify an API startup identity file against its running loopback listener."""

from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))
from app.core.build_info import process_start  # noqa: E402


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class EntryAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.paths: set[str] = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and values.get("type") == "module" and values.get("src"):
            self.paths.add(values["src"])
        if tag == "link" and values.get("rel") == "modulepreload" and values.get("href"):
            self.paths.add(values["href"])


def _listener_matches(pid: int, port: int) -> bool:
    if sys.platform == "win32":
        rows = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], timeout=15).splitlines()
        listeners = set()
        for line in rows:
            fields = line.split()
            # TCP listeners have a zero foreign port. This does not depend on
            # the OS display language of the state column.
            if (
                len(fields) == 5 and fields[0] == b"TCP"
                and fields[1] in {f"127.0.0.1:{port}".encode(), f"0.0.0.0:{port}".encode()}
                and fields[2] == b"0.0.0.0:0"
            ):
                listeners.add(int(fields[4]))
        return listeners == {pid}
    if sys.platform.startswith("linux"):
        addresses = {f"0100007F:{port:04X}", f"00000000:{port:04X}"}
        inodes = {
            fields[9] for line in Path("/proc/net/tcp").read_text().splitlines()[1:]
            if (fields := line.split())[1] in addresses and fields[3] == "0A"
        }
        if len(inodes) != 1:
            return False
        socket = f"socket:[{next(iter(inodes))}]"
        for fd in Path(f"/proc/{pid}/fd").iterdir():
            try:
                if fd.readlink().as_posix() == socket:
                    return True
            except FileNotFoundError:
                continue
        return False
    raise OSError("Listener verification is unavailable on this platform")


def _read_http(opener, url: str):
    with opener.open(url, timeout=5) as response:
        body = response.read(32 * 1024 * 1024 + 1)
        if len(body) > 32 * 1024 * 1024:
            raise ValueError("Response exceeds local evidence size limit")
        return body, {
            "url": url,
            "status": response.status,
            "headers": {
                key.lower(): value for key, value in response.headers.items()
                if key.lower() in {"date", "content-type", "server", "etag", "last-modified"}
            },
            "sha256": hashlib.sha256(body).hexdigest(),
        }


def _web_assets(opener, origin: str) -> dict:
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
        or parsed.username or parsed.password or parsed.port is None
        or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
    ):
        raise ValueError("--web-origin must be an HTTP IPv4 loopback origin with a port")
    entry, record = _read_http(opener, origin.rstrip("/") + "/")
    parser = EntryAssets()
    parser.feed(entry.decode("utf-8"))
    assets = [record]
    for path in sorted(parser.paths):
        url = urljoin(origin.rstrip("/") + "/", path)
        if urlsplit(url).netloc == parsed.netloc and urlsplit(url).scheme == parsed.scheme:
            _, asset = _read_http(opener, url)
            assets.append(asset)
    return {
        "served_entry_assets": assets,
        "asset_scope": "HTTP entry page and same-origin module tags; renderer loading is not proven",
        "build_time": None,
        "vite_dev_entry": any("/@vite/" in asset["url"] for asset in assets),
    }


def capture(identity_path: Path, web_origin: str | None = None) -> dict:
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    if identity.get("schema_version") != "api-startup-identity.v1":
        raise ValueError("Unknown startup identity format")
    process = identity["process"]
    pid = process["pid"]
    port = identity["api_port"]
    if type(pid) is not int or pid <= 0 or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid recorded PID or port")

    def verify_listener():
        if (
            process_start(pid)[0] != process["creation_token"]
            or not _listener_matches(pid, port)
        ):
            raise ValueError("The recorded process does not own the current loopback listener")

    verify_listener()
    opener = build_opener(ProxyHandler({}), NoRedirect())
    health, response = _read_http(opener, f"http://127.0.0.1:{port}/health")
    if json.loads(health) != {"status": "ok", "version": identity["api_version"]}:
        raise ValueError("Public health response does not match the recorded worker version")
    identity["health"] = response | {"body_text": health.decode("utf-8")}
    if web_origin is not None:
        identity["frontend"] = _web_assets(opener, web_origin)
    verify_listener()
    identity["listener_binding_proven"] = True
    return identity


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity-file", required=True, type=Path)
    parser.add_argument("--web-origin")
    args = parser.parse_args()
    try:
        print(json.dumps(capture(args.identity_file, args.web_origin), indent=2))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Unable to verify runtime identity: {type(error).__name__}\n")
