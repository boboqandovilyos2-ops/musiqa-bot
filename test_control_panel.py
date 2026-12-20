"""control_panel.py uchun avtomatik testlar.

Testlar haqiqiy botni ishga tushirmaydi, Telegramga so'rov yubormaydi,
musicbot.db va .env fayllariga tegmaydi.
"""

from __future__ import annotations

import contextlib
import gc
import hashlib
import http.server
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import control_panel as panel


class _HealthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(getattr(self.server, "status_code", 200))
        self.end_headers()
        self.wfile.write(getattr(self.server, "body", b'{"ok": true}'))

    def log_message(self, format, *args):  # noqa: A002
        return


@contextlib.contextmanager
def health_server(body: bytes = b'{"ok": true}', status: int = 200):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _HealthHandler)
    server.body = body
    server.status_code = status
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield f"http://127.0.0.1:{port}/health"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ControlPanelTests(unittest.TestCase):
    # ---------- PID va jarayonlar ----------

    def test_read_pid_file(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            path = Path(tmp) / "musicbot.pid"
            path.write_text(" 62216\n", encoding="utf-8")
            self.assertEqual(panel.read_pid_file(path), 62216)
            path.write_text("noto'g'ri", encoding="utf-8")
            self.assertIsNone(panel.read_pid_file(path))
            path.write_text("0", encoding="utf-8")
            self.assertIsNone(panel.read_pid_file(path))
            path.write_text("-5", encoding="utf-8")
            self.assertIsNone(panel.read_pid_file(path))
            self.assertIsNone(panel.read_pid_file(Path(tmp) / "yo'q.pid"))

    def test_clear_pid_if_matches(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            path = Path(tmp) / "musicbot.pid"
            path.write_text("111", encoding="utf-8")
            panel.clear_pid_if_matches(222, path)
            self.assertTrue(path.exists())
            panel.clear_pid_if_matches(111, path)
            self.assertFalse(path.exists())
            panel.clear_pid_if_matches(None, path)
            self.assertFalse(path.exists())

    def test_is_process_alive(self):
        self.assertTrue(panel.is_process_alive(os.getpid()))
        self.assertFalse(panel.is_process_alive(99999999))
        self.assertFalse(panel.is_process_alive(None))
        self.assertFalse(panel.is_process_alive(0))
        self.assertFalse(panel.is_process_alive(-1))

    def test_process_image_name(self):
        if os.name != "nt":
            self.skipTest("Windows uchun")
        self.assertIn(
            panel.process_image_name(os.getpid()), {"python.exe", "pythonw.exe"}
        )
        self.assertEqual(panel.process_image_name(99999999), "")
        self.assertEqual(panel.process_image_name(None), "")

    def test_is_python_process(self):
        with mock.patch.object(panel, "process_image_name", return_value="python.exe"):
            self.assertTrue(panel.is_python_process(123))
        with mock.patch.object(
            panel, "process_image_name", return_value="pythonw.exe"
        ):
            self.assertTrue(panel.is_python_process(123))
        with mock.patch.object(panel, "process_image_name", return_value="notepad.exe"):
            self.assertFalse(panel.is_python_process(123))
        with mock.patch.object(panel, "process_image_name", return_value=""):
            self.assertTrue(panel.is_python_process(123))

    # ---------- netstat va health ----------

    def test_parse_netstat_listener(self):
        output = (
            "  TCP    0.0.0.0:8080           0.0.0.0:0              LISTENING       62216\r\n"
            "  TCP    127.0.0.1:5000         0.0.0.0:0              LISTENING       111\r\n"
            "  UDP    0.0.0.0:8080           *:*                                    222\r\n"
            "  TCP    [::]:8080              [::]:0                 LISTENING       333\r\n"
            "  TCP    0.0.0.0:18080          0.0.0.0:0              LISTENING       999\r\n"
        )
        self.assertEqual(panel.parse_netstat_listener(output, 8080), 62216)
        self.assertEqual(panel.parse_netstat_listener(output, 5000), 111)
        self.assertIsNone(panel.parse_netstat_listener(output, 7070))
        self.assertIsNone(panel.parse_netstat_listener(output, None))
        self.assertIsNone(panel.parse_netstat_listener("", 8080))
        # 18080 porti 8080 deb hisoblanmasligi kerak
        self.assertIsNone(
            panel.parse_netstat_listener(
                "  TCP    0.0.0.0:18080   0.0.0.0:0   LISTENING   999\r\n", 8080
            )
        )

    def test_check_health_json_ok(self):
        with health_server(b'{"ok": true, "service": "musicbot"}') as url:
            ok, text = panel.check_health(url, timeout=3)
        self.assertTrue(ok)
        self.assertEqual(text, "200 ok")

    def test_check_health_json_false(self):
        with health_server(b'{"ok": false}') as url:
            ok, text = panel.check_health(url, timeout=3)
        self.assertFalse(ok)
        self.assertEqual(text, "200 xato")

    def test_check_health_plain_ok(self):
        with health_server(b"ok") as url:
            ok, text = panel.check_health(url, timeout=3)
        self.assertTrue(ok)
        self.assertEqual(text, "200 ok")

    def test_check_health_http_error(self):
        with health_server(b"xato", status=500) as url:
            ok, text = panel.check_health(url, timeout=3)
        self.assertFalse(ok)
        self.assertEqual(text, "HTTP 500")

    def test_check_health_no_url_and_unreachable(self):
        ok, text = panel.check_health("", timeout=1)
        self.assertFalse(ok)
        self.assertEqual(text, "PORT sozlanmagan")

        url = f"http://127.0.0.1:{_free_port()}/health"
        ok, text = panel.check_health(url, timeout=1)
        self.assertFalse(ok)
        self.assertEqual(text, "javob yo'q")

    # ---------- collect_status ----------

    def test_collect_status_stopped_no_health(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            status = panel.collect_status(
                Path(tmp) / "yo'q.pid",
                None,
                "",
                alive_fn=lambda pid: False,
                listener_fn=lambda port: None,
            )
        self.assertEqual(status.state, "stopped")
        self.assertIsNone(status.pid)
        self.assertFalse(status.active)
        self.assertFalse(status.health_ok)
        self.assertEqual(status.health_text, "PORT sozlanmagan")

    def test_collect_status_running_pid_health_ok(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            pid_file = Path(tmp) / "musicbot.pid"
            pid_file.write_text("1234", encoding="utf-8")
            status = panel.collect_status(
                pid_file,
                8080,
                "http://127.0.0.1:8080/health",
                health_fn=lambda url: (True, "200 ok"),
                alive_fn=lambda pid: True,
                python_fn=lambda pid: True,
                listener_fn=lambda port: None,
            )
        self.assertEqual(status.state, "running")
        self.assertEqual(status.pid, 1234)
        self.assertTrue(status.active)
        self.assertTrue(status.health_ok)
        self.assertEqual(status.health_text, "200 ok")

    def test_collect_status_starting_health_down(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            pid_file = Path(tmp) / "musicbot.pid"
            pid_file.write_text("1234", encoding="utf-8")
            status = panel.collect_status(
                pid_file,
                8080,
                "http://127.0.0.1:8080/health",
                health_fn=lambda url: (False, "javob yo'q"),
                alive_fn=lambda pid: True,
                python_fn=lambda pid: True,
                listener_fn=lambda port: None,
            )
        self.assertEqual(status.state, "starting")
        self.assertEqual(status.pid, 1234)
        self.assertTrue(status.active)
        self.assertFalse(status.health_ok)

    def test_collect_status_running_without_health_url(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            pid_file = Path(tmp) / "musicbot.pid"
            pid_file.write_text("4321", encoding="utf-8")
            status = panel.collect_status(
                pid_file,
                None,
                "",
                alive_fn=lambda pid: True,
                python_fn=lambda pid: True,
                listener_fn=lambda port: None,
            )
        self.assertEqual(status.state, "running")
        self.assertEqual(status.pid, 4321)
        self.assertEqual(status.health_text, "PORT sozlanmagan")

    def test_collect_status_listener_only(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            status = panel.collect_status(
                Path(tmp) / "yo'q.pid",
                8080,
                "http://127.0.0.1:8080/health",
                health_fn=lambda url: (True, "200 ok"),
                alive_fn=lambda pid: False,
                python_fn=lambda pid: True,
                listener_fn=lambda port: 7777,
            )
        self.assertEqual(status.state, "running")
        self.assertEqual(status.pid, 7777)

        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            status = panel.collect_status(
                Path(tmp) / "yo'q.pid",
                8080,
                "http://127.0.0.1:8080/health",
                health_fn=lambda url: (False, "javob yo'q"),
                alive_fn=lambda pid: False,
                python_fn=lambda pid: True,
                listener_fn=lambda port: 7777,
            )
        self.assertEqual(status.state, "starting")
        self.assertEqual(status.pid, 7777)

    def test_collect_status_ignores_recycled_pid(self):
        def _health_must_not_run(url):
            raise AssertionError("health tekshirilmasligi kerak edi")

        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            pid_file = Path(tmp) / "musicbot.pid"
            pid_file.write_text("1234", encoding="utf-8")
            status = panel.collect_status(
                pid_file,
                8080,
                "http://127.0.0.1:8080/health",
                health_fn=_health_must_not_run,
                alive_fn=lambda pid: True,
                python_fn=lambda pid: False,
                listener_fn=lambda port: None,
            )
        self.assertEqual(status.state, "stopped")
        self.assertIsNone(status.pid)

    # ---------- matn va yordamchilar ----------

    def test_status_text_hides_token(self):
        status = panel.BotStatus(
            state="running",
            pid=123,
            health_ok=True,
            health_text="200 ok",
            checked_at=time.time(),
        )
        text = panel.status_text(status)
        self.assertIn("Ishlayapti", text)
        self.assertIn("PID       : 123", text)
        self.assertIn("200 ok", text)
        self.assertIn("@musicplayeruz_bot", text)
        if config.BOT_TOKEN:
            self.assertNotIn(config.BOT_TOKEN, text)

    def test_commands_complete(self):
        commands = [item.command for item in panel.COMMANDS]
        self.assertEqual(len(commands), len(set(commands)))
        self.assertTrue(all(command.startswith("/") for command in commands))
        self.assertTrue(
            {
                "/start",
                "/menu",
                "/music",
                "/video",
                "/movie",
                "/stats",
                "/report",
                "/broadcast",
                "/id",
                "/help",
            }.issubset(commands)
        )
        self.assertTrue(all(item.label.strip() for item in panel.COMMANDS))

    def test_command_copy_text(self):
        self.assertEqual(panel.command_copy_text("/broadcast"), "/broadcast ")
        self.assertEqual(panel.command_copy_text("/music"), "/music")
        self.assertEqual(panel.command_copy_text("/start"), "/start")

    def test_compose_broadcast(self):
        self.assertEqual(
            panel.compose_broadcast("  Salom   do'stlar\n"), "/broadcast Salom do'stlar"
        )
        self.assertEqual(panel.compose_broadcast(""), "")
        self.assertEqual(panel.compose_broadcast("   \n\t "), "")

    def test_tail_text(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            path = Path(tmp) / "test.log"
            path.write_text(
                "\n".join(f"qator-{i}" for i in range(1, 201)) + "\n", encoding="utf-8"
            )
            self.assertEqual(len(panel.tail_text(path).splitlines()), 100)
            self.assertEqual(panel.tail_text(path).splitlines()[-1], "qator-200")
            self.assertEqual(
                panel.tail_text(path, max_lines=5).splitlines(),
                ["qator-196", "qator-197", "qator-198", "qator-199", "qator-200"],
            )
            self.assertEqual(panel.tail_text(Path(tmp) / "yo'q.log"), "")

            path.write_bytes(b"aaaa\nbbbb\ncccc\n")
            tail = panel.tail_text(path, max_lines=10, max_bytes=12)
            self.assertNotIn("aaaa", tail)
            self.assertIn("bbbb", tail)
            self.assertIn("cccc", tail)

    def test_startup_failure_hint_unauthorized(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            log_file = Path(tmp) / "musicbot.log"
            console_file = Path(tmp) / "musicbot.console.log"
            console_file.write_text(
                "aiogram.exceptions.TelegramUnauthorizedError: "
                "Telegram server says - Unauthorized\n",
                encoding="utf-8",
            )
            hint = panel.startup_failure_hint(
                1, log_file=log_file, console_file=console_file
            )
        self.assertIn("Unauthorized", hint)
        self.assertIn("BOT_TOKEN", hint)
        self.assertIn("BotFather", hint)

    def test_startup_failure_hint_module_missing(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            log_file = Path(tmp) / "musicbot.log"
            console_file = Path(tmp) / "musicbot.console.log"
            console_file.write_text(
                "ModuleNotFoundError: No module named 'aiogram'\n", encoding="utf-8"
            )
            hint = panel.startup_failure_hint(
                1, log_file=log_file, console_file=console_file
            )
        self.assertIn("setup.bat", hint)

    def test_startup_failure_hint_generic(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            hint = panel.startup_failure_hint(
                3,
                log_file=Path(tmp) / "yo'q.log",
                console_file=Path(tmp) / "yo'q.console.log",
            )
        self.assertIn("kod 3", hint)
        self.assertIn("Jurnalni tekshiring", hint)

    def test_mutex_blocks_second_instance(self):
        if os.name != "nt":
            self.skipTest("Windows uchun")
        mutex_name = f"MusicbotControlPanelTest{os.getpid()}"
        with mock.patch.object(panel, "MUTEX_NAME", mutex_name):
            first = panel._acquire_mutex()
            self.assertTrue(first)
            try:
                second = panel._acquire_mutex()
                self.assertIsNone(second)
            finally:
                panel._release_mutex(first)

    def test_panel_python_paths(self):
        self.assertTrue(panel.python_executable(gui=False).exists())
        self.assertTrue(panel.python_executable(gui=True).exists())
        self.assertTrue(panel.panel_python(gui=False).exists())
        self.assertTrue(panel.panel_python(gui=True).exists())

    def test_launch_bot_command_and_pid(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            temp_pid = Path(tmp) / "musicbot.pid"
            temp_console = Path(tmp) / "musicbot.console.log"
            fake_process = SimpleNamespace(pid=55555, poll=lambda: None)
            with (
                mock.patch.object(panel, "PID_FILE", temp_pid),
                mock.patch.object(panel, "CONSOLE_LOG", temp_console),
                mock.patch.object(
                    panel.subprocess, "Popen", return_value=fake_process
                ) as popen,
            ):
                process = panel.launch_bot()
            self.assertIs(process, fake_process)
            self.assertEqual(temp_pid.read_text(encoding="utf-8"), "55555")
            self.assertTrue(temp_console.exists())
            args, kwargs = popen.call_args
            command = args[0]
            self.assertTrue(str(command[0]).lower().endswith("python.exe"))
            self.assertEqual(Path(command[1]).name, "bot.py")
            self.assertEqual(kwargs["env"]["MUSICBOT_CONTROL"], "1")
            self.assertEqual(kwargs["cwd"], str(panel.BASE_DIR))

    def test_stop_bot_no_process(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            temp_pid = Path(tmp) / "musicbot.pid"
            temp_pid.write_text("1234", encoding="utf-8")
            with (
                mock.patch.object(panel, "PID_FILE", temp_pid),
                mock.patch.object(panel, "find_listener_pid", return_value=None),
                mock.patch.object(panel, "is_process_alive", return_value=False),
            ):
                ok, message = panel.stop_bot(1234)
            self.assertTrue(ok)
            self.assertIn("allaqachon to'xtagan", message)
            self.assertFalse(temp_pid.exists())

    def test_stop_bot_rejects_non_python_pid(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            temp_pid = Path(tmp) / "musicbot.pid"
            temp_pid.write_text("1234", encoding="utf-8")
            with (
                mock.patch.object(panel, "PID_FILE", temp_pid),
                mock.patch.object(panel, "find_listener_pid", return_value=None),
                mock.patch.object(panel, "is_process_alive", return_value=True),
                mock.patch.object(panel, "is_python_process", return_value=False),
                mock.patch.object(panel.subprocess, "run") as run,
            ):
                ok, message = panel.stop_bot(1234)
            self.assertTrue(ok)
            self.assertIn("allaqachon to'xtagan", message)
            run.assert_not_called()
            self.assertFalse(temp_pid.exists())

    def test_stop_bot_kills_python_process(self):
        with tempfile.TemporaryDirectory(prefix="musicbot_panel_") as tmp:
            temp_pid = Path(tmp) / "musicbot.pid"
            temp_pid.write_text("1234", encoding="utf-8")
            with (
                mock.patch.object(panel, "PID_FILE", temp_pid),
                mock.patch.object(panel, "find_listener_pid", return_value=None),
                mock.patch.object(panel, "is_process_alive", return_value=True),
                mock.patch.object(panel, "is_python_process", return_value=True),
                mock.patch.object(
                    panel.subprocess, "run", return_value=SimpleNamespace(returncode=0)
                ) as run,
            ):
                ok, message = panel.stop_bot(1234)
            self.assertTrue(ok)
            self.assertIn("PID 1234", message)
            self.assertFalse(temp_pid.exists())
            command = run.call_args[0][0]
            self.assertEqual(command[:3], ["taskkill", "/PID", "1234"])
            self.assertIn("/T", command)
            self.assertIn("/F", command)

    def test_source_files_have_no_token(self):
        names = [
            "control_panel.py",
            "test_control_panel.py",
            "control.pyw",
            "panel.vbs",
            "panel.bat",
            "start.bat",
            "README.md",
        ]
        token = config.BOT_TOKEN.encode("utf-8")
        for name in names:
            data = (panel.BASE_DIR / name).read_bytes()
            if token:
                self.assertNotIn(token, data, f"token {name} faylida topildi")

    def test_cli_status(self):
        result = subprocess.run(
            [sys.executable, str(panel.BASE_DIR / "control_panel.py"), "--status"],
            cwd=str(panel.BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Holat", result.stdout)
        self.assertIn("@musicplayeruz_bot", result.stdout)
        if config.BOT_TOKEN:
            self.assertNotIn(config.BOT_TOKEN, result.stdout)


def _file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def main() -> int:
    db_before = _file_hash(panel.DB_FILE)
    env_before = _file_hash(panel.ENV_FILE)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ControlPanelTests)
    tests = list(suite)
    passed = 0
    failed = 0
    for test in tests:
        result = unittest.TestResult()
        test.run(result)
        name = test._testMethodName  # noqa: SLF001
        if result.wasSuccessful():
            passed += 1
            print(f"[PASS] {name}")
        else:
            failed += 1
            print(f"[FAIL] {name}")
            for _test, trace in result.failures + result.errors:
                print(trace)
        gc.collect()

    db_after = _file_hash(panel.DB_FILE)
    env_after = _file_hash(panel.ENV_FILE)
    db_same = db_before == db_after
    env_same = env_before == env_after
    if db_before is not None:
        db_status = "HA" if db_same else "YO'Q"
        print(f"Haqiqiy musicbot.db o'zgartirilmadi: {db_status}")
    if env_before is not None:
        env_status = "HA" if env_same else "YO'Q"
        print(f"Haqiqiy .env o'zgartirilmadi: {env_status}")
    if not db_same or not env_same:
        failed += 1

    print(f"Natija: {passed}/{len(tests)} test o'tdi, {failed} muvaffaqiyatsiz")
    if failed == 0:
        print("Barcha testlar muvaffaqiyatli o'tdi.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
