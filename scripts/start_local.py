"""macOS/Linux development launcher; uses only the Python standard library."""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parents[1]


def initialize_env(root: Path) -> None:
    target = root / ".env"
    if target.exists():
        return
    text = (root / ".env.example").read_text(encoding="utf-8")
    text = text.replace(
        "LOCAL_EMBEDDING_PATH=E:/TraeWorkStation/local_model/bge-small-zh-v1.5",
        "LOCAL_EMBEDDING_PATH=",
    ).replace(
        "DATABASE_URL=sqlite:///./data/app.db",
        f"DATABASE_URL=sqlite:///{(root / 'data/app.db').as_posix()}",
    ).replace(
        "RELEASE_MANIFEST_DIR=./data/releases",
        f"RELEASE_MANIFEST_DIR={(root / 'data/releases').as_posix()}",
    )
    with target.open("x", encoding="utf-8") as stream:
        target.chmod(0o600)
        stream.write(text)
    print(
        "已从安全模板创建 .env；功能开关仍为默认关闭，请自行配置模型和业务数据。",
        flush=True,
    )


def assert_free_ports() -> None:
    for port in (5100, 5173):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(
                    f"端口 {port} 已被占用，请先停止原服务；不会自动结束其他进程。"
                ) from exc


def wait_ready(
    process: subprocess.Popen, url: str, log: Path, timeout: float = 120
) -> None:
    # Local readiness must not go through a user's HTTP proxy.
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，请查看日志：{log}")
        try:
            with opener.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, OSError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"服务就绪等待超时，请查看日志：{log}")


def stop_processes(processes: list[subprocess.Popen]) -> None:
    # Each child owns a new session, so npm's Vite descendants are stopped too.
    for process in reversed(processes):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5
    for process in reversed(processes):
        try:
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def ensure_local_admin(python: Path, api: Path) -> None:
    result = subprocess.run(
        [
            str(python),
            "-c",
            "from app.api.auth import get_identity_service; "
            "from app.core.config import get_settings; "
            "raise SystemExit(0 if get_identity_service(get_settings()).store.list_users() else 10)",
        ],
        cwd=api,
    )
    if result.returncode == 0:
        return
    if result.returncode != 10:
        raise RuntimeError("本地账号检查失败；停止启动，不修改已有账号。")
    if not sys.stdin.isatty():
        raise RuntimeError(
            "本地还没有账号，请在终端运行启动器，按提示设置首个管理员密码。"
        )
    print(
        "首次启动：本地没有账号，请设置 admin 管理员密码（输入时不显示字符）。",
        flush=True,
    )
    subprocess.run(
        [str(python), "scripts/bootstrap_admin.py", "--username", "admin"],
        cwd=api,
        check=True,
    )


def run(*, no_browser: bool = False) -> None:
    if sys.version_info < (3, 11):
        raise RuntimeError("需要 Python 3.11 或更新版本。")
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        raise RuntimeError("未找到 Node.js/npm，请先安装 Node.js 18+ 并重新打开终端。")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    if int(version.lstrip("v").split(".")[0]) < 18:
        raise RuntimeError("需要 Node.js 18 或更新版本。")

    api = ROOT / "apps/api"
    web = ROOT / "apps/web"
    logs = ROOT / "logs/local-startup"
    logs.mkdir(parents=True, exist_ok=True)
    with (logs / "launcher.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "本项目的本地启动器已在运行，请回到原终端窗口。"
            ) from exc
        assert_free_ports()
        initialize_env(ROOT)
        python = api / ".venv/bin/python"
        if not python.exists():
            print("首次启动：创建 Python 虚拟环境……", flush=True)
            subprocess.run(
                [sys.executable, "-m", "venv", str(api / ".venv")], check=True
            )
        installed = subprocess.run(
            [
                str(python),
                "-c",
                "from importlib.metadata import version; version('enterprise-rag-v2-api')",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if installed.returncode:
            print("首次启动：安装后端依赖……", flush=True)
            subprocess.run(
                [str(python), "-m", "pip", "install", "-e", ".[dev]"],
                cwd=api,
                check=True,
            )
        if not (web / "node_modules/.bin/vite").exists():
            print("首次启动：安装前端依赖……", flush=True)
            subprocess.run([npm, "ci"], cwd=web, check=True)

        assert_free_ports()
        print("检查数据库版本；需要升级时由现有流程先备份并演练迁移……", flush=True)
        subprocess.run([str(python), "-m", "app.prepare_database"], cwd=api, check=True)
        ensure_local_admin(python, api)
        processes: list[subprocess.Popen] = []
        try:
            for command, cwd, env, endpoint, name in (
                (
                    [str(python), "-m", "app.main", "--no-reload"],
                    api,
                    {**os.environ, "API_HOST": "127.0.0.1", "API_PORT": "5100"},
                    "http://127.0.0.1:5100/readyz",
                    "api",
                ),
                (
                    [
                        npm,
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "5173",
                        "--strictPort",
                    ],
                    web,
                    {
                        **os.environ,
                        "VITE_DEV_NO_OPEN": "1",
                        "VITE_DEV_API_PROXY_TARGET": "http://127.0.0.1:5100",
                    },
                    "http://127.0.0.1:5173/login",
                    "web",
                ),
            ):
                log = logs / f"{name}.log"
                with log.open("w", encoding="utf-8") as output:
                    processes.append(
                        subprocess.Popen(
                            command,
                            cwd=cwd,
                            env=env,
                            stdout=output,
                            stderr=subprocess.STDOUT,
                            start_new_session=True,
                        )
                    )
                print(f"正在启动 {name}，日志：{log}", flush=True)
                wait_ready(processes[-1], endpoint, log)
            print(
                "启动成功：http://127.0.0.1:5173/login\n按 Ctrl+C 停止前后端。",
                flush=True,
            )
            if not no_browser:
                webbrowser.open("http://127.0.0.1:5173/login")
            while True:
                if any(process.poll() is not None for process in processes):
                    raise RuntimeError(f"服务意外退出，请查看日志目录：{logs}")
                time.sleep(0.5)
        finally:
            stop_processes(processes)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="准备并启动本地 FastAPI + Vue 开发环境。"
    )
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    try:
        run(no_browser=args.no_browser)
    except KeyboardInterrupt:
        print("\n已停止本地启动器。", flush=True)
        return 130
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
