"""MUSICBOT uchun Windows boshqaruv paneli.

Oddiy ishga tushirish:
    start.bat  (yoki ish stolidagi «Musicbot Boshqaruv» yorlig'i)

Faqat holatni ko'rish:
    .venv\\Scripts\\python.exe control_panel.py --status
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

import config

BASE_DIR = Path(__file__).resolve().parent
PID_FILE = config.PID_FILE
LOG_FILE = config.LOG_FILE
CONSOLE_LOG = BASE_DIR / "musicbot.console.log"
DB_FILE = config.DB_FILE
DOWNLOAD_DIR = config.DOWNLOAD_DIR
ENV_FILE = BASE_DIR / ".env"
ICON_FILE = BASE_DIR / "icon.ico"
VENV_PYTHON = BASE_DIR / ".venv" / "Scripts" / "python.exe"
VENV_PYTHONW = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"

BOT_USERNAME = "musicplayeruz_bot"
BOT_URL = f"https://t.me/{BOT_USERNAME}"
APP_TITLE = "MUSICBOT — Boshqaruv paneli"
MUTEX_NAME = "MusicbotControlPanelIlyos2026"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if os.name == "nt" else 0

STATE_LABELS = {
    "running": ("✅ Ishlayapti", "Running.Status.TLabel"),
    "starting": ("⏳ Ishga tushmoqda", "Starting.Status.TLabel"),
    "stopped": ("⏹ To'xtagan", "Stopped.Status.TLabel"),
    "unknown": ("❔ Noma'lum", "Neutral.Status.TLabel"),
}


@dataclass(frozen=True)
class BotStatus:
    state: str
    pid: int | None
    health_ok: bool
    health_text: str
    checked_at: float

    @property
    def active(self) -> bool:
        return self.state in {"running", "starting"}


@dataclass(frozen=True)
class CommandDef:
    label: str
    command: str


COMMANDS = (
    CommandDef("🏠 Boshlash", "/start"),
    CommandDef("🎛 Kategoriyalar", "/menu"),
    CommandDef("🎵 Musiqa rejimi", "/music"),
    CommandDef("🎬 Qisqa video", "/video"),
    CommandDef("🍿 Kino rejimi", "/movie"),
    CommandDef("📊 Statistika", "/stats"),
    CommandDef("📅 Kunlik hisobot", "/report"),
    CommandDef("📣 Broadcast", "/broadcast"),
    CommandDef("🆔 Telegram ID", "/id"),
    CommandDef("ℹ️ Yordam", "/help"),
)


def _read_port() -> int | None:
    raw = os.getenv("PORT", "").strip()
    if not raw.isdigit():
        return None
    port = int(raw)
    return port if 0 < port < 65536 else None


PORT = _read_port()
HEALTH_URL = f"http://127.0.0.1:{PORT}/health" if PORT else ""


def read_pid_file(path: str | Path = PID_FILE) -> int | None:
    """musicbot.pid faylidan musbat PID ni o'qiydi."""
    try:
        raw = Path(path).read_text(encoding="utf-8").strip()
        pid = int(raw)
    except (OSError, ValueError):
        return None
    return pid if pid > 0 else None


def clear_pid_if_matches(pid: int | None, path: str | Path | None = None) -> None:
    """PID fayli aynan shu jarayonga tegishli bo'lsa, uni o'chiradi."""
    target = PID_FILE if path is None else path
    if pid is None or read_pid_file(target) != pid:
        return
    try:
        Path(target).unlink(missing_ok=True)
    except OSError:
        pass


def is_process_alive(pid: int | None) -> bool:
    """PID bo'yicha jarayon tirikligini tekshiradi."""
    if pid is None or pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return False
        return exit_code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def process_image_name(pid: int | None) -> str:
    """PID ga tegishli jarayon nomini qaytaradi (Windows), topilmasa bo'sh satr."""
    if pid is None or pid <= 0 or os.name != "nt":
        return ""
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(
            handle, 0, buffer, ctypes.byref(size)
        ):
            return ""
        return Path(buffer.value).name.lower()
    finally:
        kernel32.CloseHandle(handle)


def is_python_process(pid: int | None) -> bool:
    """PID python jarayoniga tegishli ekanini tekshiradi.

    Jarayon nomini aniqlab bo'lmasa (masalan, ruxsat yo'q), eski holatni
    saqlab qolish uchun True qaytaradi.
    """
    image = process_image_name(pid)
    return not image or image.startswith("python")


def parse_netstat_listener(text: str, port: int | None = PORT) -> int | None:
    """netstat -ano chiqishidan portni tinglayotgan PID ni topadi."""
    if not port:
        return None
    suffix = f":{port}"
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if not parts[1].endswith(suffix):
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid > 0:
            return pid
    return None


def find_listener_pid(port: int | None = PORT) -> int | None:
    """Portni tinglayotgan jarayon PID ini aniqlaydi (Windows)."""
    if os.name != "nt" or not port:
        return None
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return parse_netstat_listener(result.stdout, port)


def check_health(url: str = HEALTH_URL, timeout: float = 2.0) -> tuple[bool, str]:
    """Health-check serveriga so'rov yuboradi (PORT sozlangan bo'lsa)."""
    if not url:
        return False, "PORT sozlanmagan"
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "musicbot-control-panel"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(300).decode("utf-8", "replace").strip()
            ok = False
            try:
                data = json.loads(body)
                ok = isinstance(data, dict) and data.get("ok") is True
            except ValueError:
                ok = body.lower().startswith("ok")
            if ok:
                return True, f"{response.status} ok"
            return False, f"{response.status} xato"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, "javob yo'q"


def collect_status(
    pid_file: str | Path = PID_FILE,
    port: int | None = PORT,
    health_url: str = HEALTH_URL,
    *,
    health_fn=check_health,
    alive_fn=is_process_alive,
    listener_fn=find_listener_pid,
    python_fn=is_python_process,
) -> BotStatus:
    """Panel uchun bot holatini yig'adi."""
    pid = read_pid_file(pid_file)
    # PID boshqa jarayonga qayta ishlatilgan bo'lsa, uni bot deb hisoblamaymiz.
    pid_alive = bool(pid and alive_fn(pid) and python_fn(pid))
    listener_pid = listener_fn(port) if port else None

    if health_url and (pid_alive or listener_pid):
        health_ok, health_text = health_fn(health_url)
    elif health_url:
        health_ok, health_text = False, "javob yo'q"
    else:
        health_ok, health_text = False, "PORT sozlanmagan"

    if pid_alive:
        effective_pid = pid
    elif listener_pid:
        effective_pid = listener_pid
    else:
        effective_pid = None

    if health_url:
        if health_ok:
            state = "running"
        elif pid_alive or listener_pid:
            state = "starting"
        else:
            state = "stopped"
    else:
        state = "running" if (pid_alive or listener_pid) else "stopped"

    return BotStatus(
        state=state,
        pid=effective_pid,
        health_ok=health_ok,
        health_text=health_text,
        checked_at=time.time(),
    )


def python_executable(*, gui: bool = False) -> Path:
    """python.exe yoki pythonw.exe yo'lini tanlaydi."""
    executable = Path(sys.executable)
    name = "pythonw.exe" if gui else "python.exe"
    candidate = executable.with_name(name)
    return candidate if candidate.exists() else executable


def panel_python(*, gui: bool = False) -> Path:
    """Panel/bot uchun .venv pythonini, bo'lmasa tizim pythonini qaytaradi."""
    if gui and VENV_PYTHONW.exists():
        return VENV_PYTHONW
    if not gui and VENV_PYTHON.exists():
        return VENV_PYTHON
    return python_executable(gui=gui)


def command_copy_text(command: str) -> str:
    """Buyruq tugmasi clipboard ga nima yozishini qaytaradi."""
    return "/broadcast " if command == "/broadcast" else command


def compose_broadcast(text: str) -> str:
    """Broadcast uchun /broadcast buyrug'ini tayyorlaydi."""
    cleaned = " ".join(text.split())
    return f"/broadcast {cleaned}" if cleaned else ""


def startup_failure_hint(
    exit_code: int | None,
    *,
    log_file: str | Path = LOG_FILE,
    console_file: str | Path = CONSOLE_LOG,
) -> str:
    """Bot darhol to'xtaganda jurnallarga qarab tushunarli sabab qaytaradi."""
    console_text = tail_text(console_file, max_lines=80).lower()
    main_text = tail_text(log_file, max_lines=40).lower()

    if "modulenotfounderror" in console_text or "no module named" in console_text:
        return (
            "Bot darhol to'xtadi: kutubxonalar yetishmaydi. "
            "setup.bat ni ishga tushirib, qayta urinib ko'ring."
        )
    if "bot_token topilmadi" in console_text or "bot_token topilmadi" in main_text:
        return "Bot darhol to'xtadi: BOT_TOKEN topilmadi. .env faylini tekshiring."
    if "unauthorized" in console_text or "unauthorized" in main_text:
        return (
            "Bot darhol to'xtadi: Telegram tokenini rad etdi (Unauthorized). "
            ".env faylidagi BOT_TOKEN ni BotFather orqali yangilang."
        )
    return f"Bot darhol to'xtadi (kod {exit_code}). Jurnalni tekshiring."


def launch_bot() -> subprocess.Popen:
    """Botni konsol oynasisiz ishga tushiradi.

    Bot o'z loglarini musicbot.log ga yozadi; stdout/stderr esa alohida
    musicbot.console.log ga yoziladi (har ishga tushirishda yangilanadi).
    """
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["MUSICBOT_CONTROL"] = "1"
    command = [str(panel_python(gui=False)), str(BASE_DIR / "bot.py")]

    with open(CONSOLE_LOG, "wb") as log_handle:
        process = subprocess.Popen(
            command,
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        )
    # bot.py token tekshiruvidan keyin PID yozadi; panel darhol yozib qo'yadi,
    # shunda "ishga tushmoqda" holati to'g'ri ko'rinadi va ikkinchi nusxa
    # tasodifan ishga tushirilmaydi.
    try:
        PID_FILE.write_text(str(process.pid), encoding="utf-8")
    except OSError:
        pass
    return process


def stop_bot(pid: int | None = None) -> tuple[bool, str]:
    """Botni PID bo'yicha to'xtatadi va musicbot.pid ni tozalaydi."""
    target: int | None = None
    if pid and is_process_alive(pid) and is_python_process(pid):
        target = pid
    else:
        listener = find_listener_pid(PORT)
        if listener and is_python_process(listener):
            target = listener
    if not target:
        PID_FILE.unlink(missing_ok=True)
        return True, "Bot allaqachon to'xtagan."

    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(target), "/T", "/F"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"To'xtatish xatosi: {exc}"
    finally:
        PID_FILE.unlink(missing_ok=True)

    if result.returncode == 0 or not is_process_alive(target):
        return True, f"Bot to'xtatildi (PID {target})."
    return False, f"PID {target} ni to'xtatib bo'lmadi. Ruxsatni tekshiring."


def tail_text(
    path: str | Path, max_lines: int = 100, max_bytes: int = 128 * 1024
) -> str:
    """Katta log faylning oxirgi qismini o'qiydi."""
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
        with file_path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
            data = handle.read()
    except OSError:
        return ""

    lines = data.decode("utf-8", "replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]
    return "\n".join(lines[-max_lines:])


def _ps_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def create_desktop_shortcut() -> tuple[bool, str]:
    """Ish stolida «Musicbot Boshqaruv» yorlig'ini yaratadi."""
    if os.name != "nt":
        return False, "Bu amal faqat Windows uchun."

    target = panel_python(gui=True)
    launcher = BASE_DIR / "control_panel.py"
    icon = ICON_FILE if ICON_FILE.exists() else target
    window_style = 7 if target.name.lower() == "python.exe" else 1
    script = f"""
$desktop = [Environment]::GetFolderPath('Desktop')
$link = Join-Path $desktop 'Musicbot Boshqaruv.lnk'
$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut($link)
$shortcut.TargetPath = {_ps_quote(target)}
$shortcut.Arguments = {_ps_quote(f'"{launcher}"')}
$shortcut.WorkingDirectory = {_ps_quote(BASE_DIR)}
$shortcut.IconLocation = {_ps_quote(f'{icon},0')}
$shortcut.WindowStyle = {window_style}
$shortcut.Description = 'Musicbot boshqaruv paneli'
$shortcut.Save()
Write-Output $link
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=20,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Yorliq yaratish xatosi: {exc}"

    link_path = ""
    if result.stdout.strip():
        link_path = result.stdout.strip().splitlines()[-1].strip().lstrip("\ufeff")
    if result.returncode == 0 and link_path and Path(link_path).exists():
        return True, f"Ish stoliga yorliq qo'shildi:\n{link_path}"
    return False, "Yorliq yaratib bo'lmadi. PowerShell mavjudligini tekshiring."


def status_text(status: BotStatus | None = None) -> str:
    status = status or collect_status()
    state = {
        "running": "Ishlayapti",
        "starting": "Ishga tushmoqda",
        "stopped": "To'xtagan",
        "unknown": "Noma'lum",
    }.get(status.state, status.state)
    return "\n".join(
        [
            f"Holat     : {state}",
            f"PID       : {status.pid or '—'}",
            f"Health    : {status.health_text}",
            f"Bot       : @{BOT_USERNAME}",
            f"Tekshirildi: {time.strftime('%H:%M:%S', time.localtime(status.checked_at))}",
        ]
    )


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _acquire_mutex() -> int | None:
    """Ikkinchi panel nusxasi ochilishining oldini oladi."""
    if os.name != "nt":
        return 1
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    )
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def _release_mutex(handle: int | None) -> None:
    if os.name != "nt" or not handle:
        return
    from ctypes import wintypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle(handle)
    except Exception:
        pass


class ControlPanel:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.minsize(780, 560)
        self.root.configure(bg="#eef2f7")
        try:
            self.root.iconbitmap(str(ICON_FILE))
        except tk.TclError:
            pass
        self._center_window(860, 640)

        self._closing = False
        self._busy = False
        self._status_busy = False
        self._status_pending = False
        self._status_after: str | None = None
        self._bot_process: subprocess.Popen | None = None
        self.status: BotStatus | None = None

        self._configure_style()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._refresh_logs()
        self._refresh_status()

    # ---------- ko'rinish ----------

    def _center_window(self, width: int, height: int) -> None:
        """Oynani ish maydoni (taskbar ustidagi) markaziga joylashtiradi."""
        if os.name == "nt":
            try:
                from ctypes import wintypes

                work = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(work), 0
                ):
                    work_w = work.right - work.left
                    work_h = work.bottom - work.top
                    height = min(height, max(560, work_h - 80))
                    outer_w, outer_h = width + 16, height + 40
                    x = work.left + max(0, (work_w - outer_w) // 2)
                    y = work.top + max(0, (work_h - outer_h) // 2)
                    self.root.geometry(f"{width}x{height}+{x}+{y}")
                    return
            except Exception:
                pass
        self.root.geometry(f"{width}x{height}")

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TButton", font=("Segoe UI", 9), padding=(9, 6))
        style.configure("Accent.TButton", font=("Segoe UI Semibold", 9), padding=(11, 7))
        style.configure("TNotebook.Tab", font=("Segoe UI", 9), padding=(12, 6))
        style.configure("Muted.TLabel", font=("Segoe UI", 9), foreground="#64748b")
        style.configure("Detail.TLabel", font=("Segoe UI", 9), foreground="#475569")
        style.configure(
            "Running.Status.TLabel",
            font=("Segoe UI Semibold", 20),
            foreground="#15803d",
        )
        style.configure(
            "Starting.Status.TLabel",
            font=("Segoe UI Semibold", 20),
            foreground="#b45309",
        )
        style.configure(
            "Stopped.Status.TLabel",
            font=("Segoe UI Semibold", 20),
            foreground="#b91c1c",
        )
        style.configure(
            "Neutral.Status.TLabel",
            font=("Segoe UI Semibold", 20),
            foreground="#475569",
        )

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = tk.Frame(self.root, bg="#0b1324", padx=20, pady=10)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        tk.Label(
            header,
            text="♫  MUSICBOT",
            bg="#0b1324",
            fg="#f0d79f",
            font=("Segoe UI Semibold", 20),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            header,
            text=f"Windows boshqaruv paneli  •  @{BOT_USERNAME}",
            bg="#0b1324",
            fg="#cbd5e1",
            font=("Segoe UI", 9),
            anchor="w",
        ).grid(row=1, column=0, sticky="w")
        tk.Label(
            header,
            text="LOKAL",
            bg="#1c2c48",
            fg="#d9b26a",
            padx=10,
            pady=4,
            font=("Segoe UI Semibold", 8),
        ).grid(row=0, column=1, rowspan=2, sticky="e")

        body = ttk.Frame(self.root, padding=12)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)

        self._build_status_card(body)
        self._build_quick_actions(body)
        self._build_notebook(body)

        self.message_var = tk.StringVar(value="Tayyor. Bot holati avtomatik tekshiriladi.")
        statusbar = tk.Label(
            self.root,
            textvariable=self.message_var,
            anchor="w",
            bg="#e2e8f0",
            fg="#334155",
            padx=12,
            pady=6,
            font=("Segoe UI", 9),
        )
        statusbar.grid(row=2, column=0, sticky="ew")

    def _build_status_card(self, parent: ttk.Frame) -> None:
        card = ttk.LabelFrame(parent, text="Bot holati", padding=10)
        card.grid(row=0, column=0, sticky="ew")
        card.columnconfigure(0, weight=1)

        self.state_label = ttk.Label(
            card, text="⏳ Tekshirilmoqda...", style="Neutral.Status.TLabel"
        )
        self.state_label.grid(row=0, column=0, sticky="w")
        self.checked_label = ttk.Label(card, text="", style="Muted.TLabel")
        self.checked_label.grid(row=0, column=1, sticky="e")
        self.detail_label = ttk.Label(
            card,
            text="PID: —   •   Health: tekshirilmoqda",
            style="Detail.TLabel",
        )
        self.detail_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 8))

        actions = ttk.Frame(card)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew")
        for column in range(4):
            actions.columnconfigure(column, weight=1)

        self.start_btn = ttk.Button(
            actions,
            text="▶ Ishga tushirish",
            style="Accent.TButton",
            command=self._on_start,
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.stop_btn = ttk.Button(
            actions, text="⏹ To'xtatish", command=self._on_stop
        )
        self.stop_btn.grid(row=0, column=1, sticky="ew", padx=4)
        self.restart_btn = ttk.Button(
            actions, text="🔄 Qayta ishga tushirish", command=self._on_restart
        )
        self.restart_btn.grid(row=0, column=2, sticky="ew", padx=4)
        self.check_btn = ttk.Button(
            actions, text="🩺 Tekshirish", command=self._on_check
        )
        self.check_btn.grid(row=0, column=3, sticky="ew", padx=(4, 0))

    def _build_quick_actions(self, parent: ttk.Frame) -> None:
        card = ttk.LabelFrame(parent, text="Tezkor amallar", padding=10)
        card.grid(row=1, column=0, sticky="ew", pady=8)
        for column in range(4):
            card.columnconfigure(column, weight=1)

        ttk.Button(
            card, text="✈️ Telegramni ochish", command=self._open_telegram
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(
            card,
            text="🎵 Musiqa rejimi",
            command=lambda: self._copy_command("/music"),
        ).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(
            card, text="📂 Yuklamalar papkasi", command=self._open_downloads
        ).grid(row=0, column=2, sticky="ew", padx=4)
        ttk.Button(
            card, text="🖥 Ish stoliga yorliq", command=self._create_shortcut
        ).grid(row=0, column=3, sticky="ew", padx=(4, 0))

        self.quick_hint = ttk.Label(
            card,
            text=f"Bot: @{BOT_USERNAME}  •  Yuklamalar: {DOWNLOAD_DIR}",
            style="Muted.TLabel",
            wraplength=790,
            justify="left",
        )
        self.quick_hint.grid(row=1, column=0, columnspan=4, sticky="w", pady=(7, 0))

    def _build_notebook(self, parent: ttk.Frame) -> None:
        self.notebook = ttk.Notebook(parent)
        self.notebook.grid(row=2, column=0, sticky="nsew")
        self._build_commands_tab()
        self._build_message_tab()
        self._build_logs_tab()
        self._build_settings_tab()
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _build_commands_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Buyruqlar")
        columns = 3
        for column in range(columns):
            tab.columnconfigure(column, weight=1)

        ttk.Label(
            tab,
            text=(
                "Tugmani bosing: buyruq nusxalanadi va Telegram ochiladi. "
                "So'ng chatga qo'yib yuboring."
            ),
            style="Muted.TLabel",
            wraplength=800,
            justify="left",
        ).grid(row=0, column=0, columnspan=columns, sticky="w", pady=(0, 5))

        for index, item in enumerate(COMMANDS):
            button = ttk.Button(
                tab,
                text=f"{item.label}   {item.command}",
                command=lambda command=item.command: self._copy_command(command),
            )
            button.grid(
                row=1 + index // columns,
                column=index % columns,
                sticky="nsew",
                padx=3,
                pady=3,
                ipady=1,
            )

        self.command_hint = ttk.Label(
            tab, text="", style="Muted.TLabel", wraplength=800, justify="left"
        )
        self.command_hint.grid(
            row=1 + (len(COMMANDS) + columns - 1) // columns,
            column=0,
            columnspan=columns,
            sticky="w",
            pady=(6, 0),
        )

    def _build_message_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Xabar")
        tab.columnconfigure(0, weight=1)

        song_frame = ttk.LabelFrame(
            tab, text="🎵 Qo'shiq nomi yoki havola", padding=10
        )
        song_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        song_frame.columnconfigure(0, weight=1)
        self.song_var = tk.StringVar()
        self.song_entry = ttk.Entry(
            song_frame, textvariable=self.song_var, font=("Segoe UI", 10)
        )
        self.song_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.song_entry.bind("<Return>", lambda _event: self._send_song_query())
        ttk.Button(
            song_frame,
            text="Nusxalab, Telegramni ochish",
            command=self._send_song_query,
        ).grid(row=0, column=1)
        ttk.Label(
            song_frame,
            text=(
                "Qo'shiq nomi yoki havolani kiriting — matn nusxalanadi va "
                "Telegram ochiladi. Chatga qo'yib yuboring."
            ),
            style="Muted.TLabel",
            wraplength=780,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        broadcast_frame = ttk.LabelFrame(
            tab, text="📣 Broadcast — faqat admin", padding=10
        )
        broadcast_frame.grid(row=1, column=0, sticky="ew")
        broadcast_frame.columnconfigure(0, weight=1)
        self.broadcast_var = tk.StringVar()
        self.broadcast_entry = ttk.Entry(
            broadcast_frame, textvariable=self.broadcast_var, font=("Segoe UI", 10)
        )
        self.broadcast_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.broadcast_entry.bind("<Return>", lambda _event: self._send_broadcast())
        ttk.Button(
            broadcast_frame,
            text="Broadcast tayyorlash",
            command=self._send_broadcast,
        ).grid(row=0, column=1)
        ttk.Label(
            broadcast_frame,
            text=(
                "Matnni kiriting — /broadcast buyrug'i nusxalanadi va Telegram "
                "ochiladi. Yuborishdan oldin matnni tekshiring."
            ),
            style="Muted.TLabel",
            wraplength=780,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        ttk.Label(
            tab,
            text=(
                "Telegram Bot API foydalanuvchi nomidan xabar yubora olmaydi, "
                "shuning uchun panel matnni nusxalab, Telegramni ochadi."
            ),
            style="Muted.TLabel",
            wraplength=800,
            justify="left",
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))

    def _build_logs_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Jurnal")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        ttk.Button(bar, text="🔄 Yangilash", command=self._refresh_logs).grid(
            row=0, column=0, padx=(0, 5)
        )
        ttk.Button(bar, text="📂 Jurnal faylini ochish", command=self._open_log).grid(
            row=0, column=1, padx=5
        )
        ttk.Button(
            bar,
            text="🧾 Konsol xatolari",
            command=self._open_console_log,
        ).grid(row=0, column=2, padx=5)
        ttk.Label(
            bar,
            text="Oxirgi 100 qator ko'rsatiladi.",
            style="Muted.TLabel",
        ).grid(row=0, column=3, padx=(10, 0))

        text_frame = ttk.Frame(tab)
        text_frame.grid(row=1, column=0, sticky="nsew")
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            text_frame,
            height=13,
            wrap="word",
            font=("Consolas", 9),
            bg="#0b1324",
            fg="#dbe4f3",
            insertbackground="#dbe4f3",
            relief="flat",
            padx=8,
            pady=8,
            state="disabled",
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)

    def _build_settings_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Sozlamalar")
        for column, weight in ((0, 0), (1, 1), (2, 0), (3, 1)):
            tab.columnconfigure(column, weight=weight)
        for row in range(5):
            tab.rowconfigure(row, weight=1)

        try:
            db_size = f"{DB_FILE.stat().st_size / 1024:.0f} KB"
        except OSError:
            db_size = "topilmadi"

        movie_gb = max(1, round(config.MAX_MOVIE_MB / 1024))
        rows = [
            ("Bot", f"@{BOT_USERNAME}"),
            ("Token", "o'rnatilgan" if config.BOT_TOKEN else "YO'Q — .env ni tekshiring"),
            ("Adminlar", f"{len(config.ADMIN_IDS)} ta"),
            ("Kunlik hisobot", f"har kuni soat {config.REPORT_HOUR}:00"),
            ("Yuklamalar papkasi", str(DOWNLOAD_DIR)),
            ("Kino limiti", f"{movie_gb} GB gacha"),
            ("Musiqa limiti", f"{config.MAX_MUSIC_MB} MB"),
            ("Qisqa video limiti", f"{config.MAX_VIDEO_MB} MB"),
            ("Yuborish limiti", f"{config.MAX_UPLOAD_MB} MB"),
            ("Ma'lumotlar bazasi", db_size),
        ]
        for index, (label, value) in enumerate(rows):
            side = index // 5
            row = index % 5
            label_col = side * 2
            value_col = label_col + 1
            ttk.Label(
                tab, text=label, font=("Segoe UI Semibold", 9)
            ).grid(
                row=row,
                column=label_col,
                sticky="nw",
                padx=(0, 10) if side == 0 else (18, 10),
                pady=3,
            )
            ttk.Label(
                tab,
                text=value,
                style="Detail.TLabel",
                wraplength=260,
                justify="left",
            ).grid(row=row, column=value_col, sticky="nw", pady=3)

        buttons = ttk.Frame(tab)
        buttons.grid(row=5, column=0, columnspan=4, sticky="w", pady=(10, 4))
        ttk.Button(
            buttons, text="📝 .env faylini ochish", command=self._open_env
        ).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(
            buttons, text="📂 Papkani ochish", command=self._open_folder
        ).grid(row=0, column=1, padx=6)
        ttk.Button(
            buttons, text="🖥 Ish stoliga yorliq", command=self._create_shortcut
        ).grid(row=0, column=2, padx=6)

        ttk.Label(
            tab,
            text=(
                "Maxfiy ma'lumotlar panelda ko'rsatilmaydi. .env ichida bot tokeni bor — "
                "uni boshqalarga ko'rsatmang."
            ),
            style="Muted.TLabel",
            wraplength=800,
            justify="left",
        ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))

    # ---------- holat ----------

    def _refresh_status(self, show_checking: bool = False) -> None:
        if self._closing:
            return
        self._cancel_status_timer()
        if self._status_busy:
            self._status_pending = True
            return
        self._status_busy = True
        if show_checking or self.status is None:
            self.state_label.configure(
                text="⏳ Tekshirilmoqda...", style="Neutral.Status.TLabel"
            )
        threading.Thread(target=self._status_worker, daemon=True).start()

    def _status_worker(self) -> None:
        try:
            status = collect_status()
        except Exception:
            status = BotStatus(
                state="unknown",
                pid=read_pid_file(),
                health_ok=False,
                health_text="tekshirish xatosi",
                checked_at=time.time(),
            )
        self._ui(self._apply_status, status)

    def _apply_status(self, status: BotStatus) -> None:
        if self._closing:
            return
        self._status_busy = False
        self.status = status
        label, style = STATE_LABELS.get(status.state, STATE_LABELS["unknown"])
        self.state_label.configure(text=label, style=style)

        pid_text = str(status.pid) if status.pid else "—"
        self.detail_label.configure(
            text=f"PID: {pid_text}   •   Health: {status.health_text}   •   Bot: @{BOT_USERNAME}"
        )
        self.checked_label.configure(
            text="Oxirgi tekshiruv: "
            + time.strftime("%H:%M:%S", time.localtime(status.checked_at))
        )

        if not self._busy:
            self.start_btn.configure(state="disabled" if status.active else "normal")
            self.stop_btn.configure(state="normal" if status.active else "disabled")
            self.restart_btn.configure(state="normal" if status.active else "disabled")

        if self._current_tab() == "Jurnal":
            self._refresh_logs()
        if self._status_pending:
            self._status_pending = False
            self._refresh_status(show_checking=True)
        else:
            self._schedule_status(5000)

    def _schedule_status(self, delay_ms: int) -> None:
        if self._closing:
            return
        self._cancel_status_timer()
        self._status_after = self.root.after(delay_ms, self._refresh_status)

    def _cancel_status_timer(self) -> None:
        if self._status_after is not None:
            try:
                self.root.after_cancel(self._status_after)
            except tk.TclError:
                pass
            self._status_after = None

    def _ui(self, function, *args) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, lambda: function(*args))
        except tk.TclError:
            pass

    def _set_message(self, text: str) -> None:
        self.message_var.set(text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for button in (
            self.start_btn,
            self.stop_btn,
            self.restart_btn,
            self.check_btn,
        ):
            button.configure(state=state)

    def _current_tab(self) -> str:
        try:
            return self.notebook.tab(self.notebook.select(), "text")
        except tk.TclError:
            return ""

    # ---------- amallar ----------

    def _on_start(self) -> None:
        if self._busy:
            return
        if self.status and self.status.active:
            messagebox.showinfo(
                "Bot ishlayapti",
                f"Bot allaqachon ishlayapti (PID {self.status.pid or '—'}).",
            )
            return
        self._set_busy(True)
        self._set_message("Bot ishga tushirilmoqda...")
        threading.Thread(target=self._start_worker, daemon=True).start()

    def _start_worker(self) -> None:
        try:
            current = collect_status()
            if current.active:
                self._ui(self._start_done, True, "Bot allaqachon ishlayapti.")
                return
            process = launch_bot()
            self._bot_process = process
            time.sleep(2.0)
            if process.poll() is not None:
                clear_pid_if_matches(process.pid)
                self._ui(
                    self._start_done,
                    False,
                    startup_failure_hint(process.returncode),
                )
            else:
                self._ui(
                    self._start_done,
                    True,
                    "Bot ishga tushdi. Holat yangilanmoqda...",
                )
        except Exception as exc:
            self._ui(self._start_done, False, f"Ishga tushirish xatosi: {exc}")

    def _start_done(self, ok: bool, message: str) -> None:
        self._set_busy(False)
        self._set_message(message)
        if not ok:
            messagebox.showerror("Ishga tushirish", message)
        self._refresh_status(show_checking=True)

    def _on_stop(self) -> None:
        if self._busy:
            return
        if not messagebox.askyesno(
            "Botni to'xtatish", "Botni to'xtatishni tasdiqlaysizmi?"
        ):
            return
        self._set_busy(True)
        self._set_message("Bot to'xtatilmoqda...")
        threading.Thread(target=self._stop_worker, daemon=True).start()

    def _stop_worker(self) -> None:
        try:
            current = collect_status()
            ok, message = stop_bot(current.pid)
        except Exception as exc:
            ok, message = False, f"To'xtatish xatosi: {exc}"
        self._ui(self._stop_done, ok, message)

    def _stop_done(self, ok: bool, message: str) -> None:
        self._set_busy(False)
        self._set_message(message)
        if not ok:
            messagebox.showerror("To'xtatish", message)
        self._refresh_status(show_checking=True)

    def _on_restart(self) -> None:
        if self._busy:
            return
        if not messagebox.askyesno(
            "Qayta ishga tushirish", "Botni qayta ishga tushirishni tasdiqlaysizmi?"
        ):
            return
        self._set_busy(True)
        self._set_message("Bot qayta ishga tushirilmoqda...")
        threading.Thread(target=self._restart_worker, daemon=True).start()

    def _restart_worker(self) -> None:
        try:
            current = collect_status()
            if current.active:
                ok, message = stop_bot(current.pid)
                if not ok:
                    self._ui(self._restart_done, False, message)
                    return
                time.sleep(1.0)
            process = launch_bot()
            self._bot_process = process
            time.sleep(2.0)
            if process.poll() is not None:
                clear_pid_if_matches(process.pid)
                self._ui(
                    self._restart_done,
                    False,
                    startup_failure_hint(process.returncode).replace(
                        "Bot darhol to'xtadi", "Bot qayta ishga tushmadi"
                    ),
                )
                return
            self._ui(self._restart_done, True, "Bot qayta ishga tushirildi.")
        except Exception as exc:
            self._ui(self._restart_done, False, f"Qayta ishga tushirish xatosi: {exc}")

    def _restart_done(self, ok: bool, message: str) -> None:
        self._set_busy(False)
        self._set_message(message)
        if not ok:
            messagebox.showerror("Qayta ishga tushirish", message)
        self._refresh_status(show_checking=True)

    def _on_check(self) -> None:
        self._set_message("Holat tekshirilmoqda...")
        self._refresh_status(show_checking=True)

    def _open_telegram(self) -> None:
        webbrowser.open(BOT_URL)
        self._set_message(f"Telegram ochildi: @{BOT_USERNAME}")

    def _open_downloads(self) -> None:
        try:
            DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Xato", f"Papka yaratib bo'lmadi: {exc}")
            return
        self._open_path(DOWNLOAD_DIR)

    def _open_log(self) -> None:
        target = LOG_FILE if LOG_FILE.exists() else BASE_DIR
        self._open_path(target)

    def _open_console_log(self) -> None:
        if not CONSOLE_LOG.exists():
            messagebox.showinfo(
                "Konsol xatolari",
                "Konsol jurnali hali yaratilmagan. Bot panel orqali hali ishga tushirilmagan.",
            )
            return
        self._open_path(CONSOLE_LOG)

    def _open_env(self) -> None:
        if not ENV_FILE.exists():
            messagebox.showerror("Xato", ".env fayli topilmadi.")
            return
        if not messagebox.askyesno(
            "Maxfiy fayl",
            "Ichida bot tokeni bor. Faqat o'zingiz ko'ring. Ochilsinmi?",
        ):
            return
        self._open_path(ENV_FILE)

    def _open_folder(self) -> None:
        self._open_path(BASE_DIR)

    def _open_path(self, path: Path) -> None:
        if os.name == "nt":
            try:
                os.startfile(str(path))  # type: ignore[attr-defined]
            except OSError as exc:
                messagebox.showerror("Xato", f"Faylni ochib bo'lmadi: {exc}")
        else:
            webbrowser.open(Path(path).as_uri())

    def _copy_text(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()

    def _copy_command(self, command: str) -> None:
        copied = command_copy_text(command)
        self._copy_text(copied)
        webbrowser.open(BOT_URL)
        if command == "/broadcast":
            message = "Broadcast buyrug'i nusxalandi. Telegramda matnni qo'shib yuboring."
        else:
            message = f"{command} nusxalandi. Telegram ochildi — chatga qo'yib yuboring."
        self._set_message(message)
        self.command_hint.configure(text=f"✅ {message}")

    def _send_song_query(self) -> None:
        text = self.song_var.get().strip()
        if not text:
            messagebox.showinfo(
                "Qo'shiq qidirish",
                "Qo'shiq nomi yoki havolani kiriting.",
            )
            self.song_entry.focus_set()
            return
        self._copy_text(text)
        webbrowser.open(BOT_URL)
        self._set_message(
            "Qo'shiq nomi nusxalandi. Telegram ochildi — chatga qo'yib yuboring."
        )

    def _send_broadcast(self) -> None:
        command = compose_broadcast(self.broadcast_var.get())
        if not command:
            messagebox.showinfo(
                "Broadcast",
                "Broadcast matnini kiriting.",
            )
            self.broadcast_entry.focus_set()
            return
        self._copy_text(command)
        webbrowser.open(BOT_URL)
        self._set_message(
            "Broadcast buyrug'i nusxalandi. Telegram ochildi — tekshirib yuboring."
        )

    def _create_shortcut(self) -> None:
        self._set_message("Ish stoliga yorliq yaratilmoqda...")
        threading.Thread(target=self._shortcut_worker, daemon=True).start()

    def _shortcut_worker(self) -> None:
        ok, message = create_desktop_shortcut()
        self._ui(self._shortcut_done, ok, message)

    def _shortcut_done(self, ok: bool, message: str) -> None:
        self._set_message(message.replace("\n", " "))
        if ok:
            messagebox.showinfo("Yorliq", message)
        else:
            messagebox.showerror("Yorliq", message)

    # ---------- jurnal ----------

    def _refresh_logs(self) -> None:
        text = tail_text(LOG_FILE, max_lines=100) or "Jurnal hozircha bo'sh."
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.insert("1.0", text)
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except tk.TclError:
            pass

    def _on_tab_changed(self, _event=None) -> None:
        if self._current_tab() == "Jurnal":
            self._refresh_logs()

    # ---------- yopish ----------

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        self._closing = True
        self._cancel_status_timer()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main(argv: list[str] | None = None) -> int:
    args = set(sys.argv[1:] if argv is None else argv)

    if "--status" in args:
        print(status_text())
        return 0

    if "--shortcut" in args:
        ok, message = create_desktop_shortcut()
        print(message)
        return 0 if ok else 1

    if "--smoke" in args:
        _enable_dpi_awareness()
        panel = ControlPanel()
        panel.root.withdraw()
        panel.root.after(500, panel.close)
        panel.root.mainloop()
        print("GUI smoke: OK")
        return 0

    _enable_dpi_awareness()
    mutex = _acquire_mutex()
    if mutex is None:
        messagebox.showinfo("Musicbot", "Boshqaruv paneli allaqachon ochiq.")
        return 0
    try:
        ControlPanel().run()
    finally:
        _release_mutex(mutex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
