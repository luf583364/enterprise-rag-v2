"""Run with: python3.12 -m unittest discover -s scripts/maintenance -p test_start_local.py"""

import importlib.util
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

SPEC = importlib.util.spec_from_file_location(
    "start_local", Path(__file__).resolve().parents[1] / "start_local.py"
)
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LocalLauncherTests(unittest.TestCase):
    def test_fresh_env_uses_local_database_and_preserves_safe_flags(self):
        with tempfile.TemporaryDirectory(prefix="local launcher ") as directory:
            root = Path(directory)
            (root / ".env.example").write_text(
                "LOCAL_EMBEDDING_PATH=E:/TraeWorkStation/local_model/bge-small-zh-v1.5\n"
                "DATABASE_URL=sqlite:///./data/app.db\n"
                "RELEASE_MANIFEST_DIR=./data/releases\nFF_V2_CHAT_API=false\n",
                encoding="utf-8",
            )
            launcher.initialize_env(root)
            env = root / ".env"
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                env.read_text(encoding="utf-8"),
                f"LOCAL_EMBEDDING_PATH=\nDATABASE_URL=sqlite:///{root}/data/app.db\n"
                f"RELEASE_MANIFEST_DIR={root}/data/releases\n"
                "FF_V2_CHAT_API=false\n",
            )

    def test_existing_env_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = root / ".env"
            env.write_text("existing local config", encoding="utf-8")
            launcher.initialize_env(root)
            self.assertEqual(env.read_text(), "existing local config")

    def test_busy_port_is_rejected_without_killing_any_process(self):
        with patch.object(launcher.socket, "socket") as socket_factory:
            socket_factory.return_value.__enter__.return_value.bind.side_effect = (
                OSError
            )
            with patch.object(launcher.os, "killpg") as kill:
                with self.assertRaisesRegex(RuntimeError, "5100"):
                    launcher.assert_free_ports()
                kill.assert_not_called()

    def test_existing_accounts_skip_bootstrap(self):
        with patch.object(
            launcher.subprocess, "run", return_value=Mock(returncode=0)
        ) as run:
            launcher.ensure_local_admin(Path("python"), Path("api"))
            self.assertEqual(run.call_count, 1)

    def test_empty_database_uses_existing_interactive_bootstrap(self):
        with (
            patch.object(
                launcher.subprocess,
                "run",
                side_effect=[Mock(returncode=10), Mock(returncode=0)],
            ) as run,
            patch.object(launcher.sys.stdin, "isatty", return_value=True),
        ):
            launcher.ensure_local_admin(Path("python"), Path("api"))
            self.assertEqual(
                run.call_args.args[0],
                ["python", "scripts/bootstrap_admin.py", "--username", "admin"],
            )
            self.assertTrue(run.call_args.kwargs["check"])

    def test_account_check_failure_and_noninteractive_empty_database_stop_startup(self):
        with patch.object(
            launcher.subprocess, "run", return_value=Mock(returncode=1)
        ) as run:
            with self.assertRaisesRegex(RuntimeError, "账号检查失败"):
                launcher.ensure_local_admin(Path("python"), Path("api"))
            self.assertEqual(run.call_count, 1)
        with (
            patch.object(
                launcher.subprocess, "run", return_value=Mock(returncode=10)
            ) as run,
            patch.object(launcher.sys.stdin, "isatty", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "终端运行"):
                launcher.ensure_local_admin(Path("python"), Path("api"))
            self.assertEqual(run.call_count, 1)

    def test_readiness_retries_503_without_using_proxy(self):
        process = Mock()
        process.poll.return_value = None
        response = Mock()
        response.__enter__ = Mock(return_value=Mock(status=200))
        response.__exit__ = Mock(return_value=False)
        with patch.object(launcher, "build_opener") as build:
            build.return_value.open.side_effect = [URLError("503"), response]
            with patch.object(launcher.time, "sleep"):
                launcher.wait_ready(
                    process, "http://127.0.0.1:5100/readyz", Path("api.log")
                )
            self.assertEqual(build.return_value.open.call_count, 2)
            self.assertEqual(build.call_args.args[0].proxies, {})

    def test_dead_process_and_timeout_are_explicit(self):
        process = Mock()
        process.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "提前退出"):
            launcher.wait_ready(
                process, "http://127.0.0.1:5100/readyz", Path("api.log")
            )
        process.poll.return_value = None
        with self.assertRaisesRegex(RuntimeError, "超时"):
            launcher.wait_ready(
                process, "http://127.0.0.1:5100/readyz", Path("api.log"), timeout=0
            )

    def test_cleanup_targets_only_owned_groups_even_when_parent_has_exited(self):
        process = Mock(pid=12345)
        process.wait.side_effect = [subprocess.TimeoutExpired("child", 5), 0]
        with patch.object(launcher.os, "killpg") as kill:
            launcher.stop_processes([process])
            self.assertEqual(kill.call_args_list[0].args, (12345, signal.SIGTERM))
            self.assertEqual(kill.call_args_list[1].args, (12345, signal.SIGKILL))
        with patch.object(launcher.os, "killpg", side_effect=ProcessLookupError):
            launcher.stop_processes([Mock(pid=12345)])

    def test_start_failure_cleans_up_started_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = root / "apps/api/.venv/bin/python"
            python.parent.mkdir(parents=True)
            python.touch()
            vite = root / "apps/web/node_modules/.bin/vite"
            vite.parent.mkdir(parents=True)
            vite.touch()
            process = Mock()
            with (
                patch.object(launcher, "ROOT", root),
                patch.object(launcher, "initialize_env"),
                patch.object(launcher, "assert_free_ports"),
                patch.object(launcher.shutil, "which", return_value="node-or-npm"),
                patch.object(
                    launcher.subprocess, "check_output", return_value="v24.0.0"
                ),
                patch.object(
                    launcher.subprocess, "run", return_value=Mock(returncode=0)
                ),
                patch.object(launcher.subprocess, "Popen", return_value=process),
                patch.object(
                    launcher, "wait_ready", side_effect=RuntimeError("failed startup")
                ),
                patch.object(launcher, "stop_processes") as stop,
                patch.object(launcher.webbrowser, "open") as browser,
            ):
                with self.assertRaisesRegex(RuntimeError, "failed startup"):
                    launcher.run()
                stop.assert_called_once_with([process])
                browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
