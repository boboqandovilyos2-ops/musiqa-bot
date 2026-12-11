from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import tkinter as tk
from tkinter import messagebox
from tkinter.scrolledtext import ScrolledText

BASE = Path(__file__).resolve().parent
PID_FILE = BASE / "musicbot.pid"
LOG_FILE = BASE / "musicbot.log"
PYTHON = Path(sys.executable)
CREATE_NO_WINDOW = 0x08000000

BG = "#0b1324"
PANEL = "#121d33"
GOLD = "#d9b26a"
GOLD_DARK = "#0b1324"
TEXT = "#e7edf7"
MUTED = "#8fa3c0"
GREEN = "#34d399"
RED = "#f87171"


def is_bot_running(proc: subprocess.Popen | None) -> bool:
    if proc is not None and proc.poll() is None:
        return True
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return False
    output = (result.stdout or "").lower()
    return str(pid) in output and "python" in output


class MusicbotControl(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.proc: subprocess.Popen | None = None
        self.log_handle = None
        self.last_log_text = ""

        self.title("Musicbot — boshqaruv")
        self.geometry("760x580")
        self.minsize(660, 500)
        self.configure(bg=BG)
        try:
            self.iconbitmap(str(BASE / "icon.ico"))
        except tk.TclError:
            pass

        self._build()
        self._refresh()
        self._tail_log()

    def _build(self) -> None:
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=26, pady=(22, 10))

        tk.Label(
            header,
            text="🎧  Musicbot",
            font=("Segoe UI", 24, "bold"),
            bg=BG,
            fg=TEXT,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="@musicplayeruz_bot · musiqa aniqlovchi bot",
            font=("Segoe UI", 10),
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", pady=(4, 0))

        status_card = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground="#22314d")
        status_card.pack(fill="x", padx=26, pady=(10, 12))

        status_inner = tk.Frame(status_card, bg=PANEL)
        status_inner.pack(fill="x", padx=18, pady=16)

        self.dot = tk.Label(
            status_inner,
            text="●",
            font=("Segoe UI", 16),
            bg=PANEL,
            fg=RED,
        )
        self.dot.pack(side="left", padx=(0, 8))

        self.status_label = tk.Label(
            status_inner,
            text="To'xtatilgan",
            font=("Segoe UI", 13, "bold"),
            bg=PANEL,
            fg=TEXT,
        )
        self.status_label.pack(side="left")

        self.hint_label = tk.Label(
            status_inner,
            text="Botni ishga tushirish uchun «Ishga tushirish» tugmasini bosing",
            font=("Segoe UI", 9),
            bg=PANEL,
            fg=MUTED,
        )
        self.hint_label.pack(side="right")

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill="x", padx=26, pady=(0, 14))

        self.start_button = tk.Button(
            buttons,
            text="▶  Ishga tushirish",
            font=("Segoe UI", 12, "bold"),
            bg=GOLD,
            fg=GOLD_DARK,
            activebackground="#e7c583",
            activeforeground=GOLD_DARK,
            relief="flat",
            bd=0,
            padx=22,
            pady=11,
            cursor="hand2",
            command=self.start_bot,
        )
        self.start_button.pack(side="left")

        self.stop_button = tk.Button(
            buttons,
            text="■  To'xtatish",
            font=("Segoe UI", 12, "bold"),
            bg=PANEL,
            fg=RED,
            activebackground="#1b2a46",
            activeforeground=RED,
            relief="flat",
            bd=0,
            padx=22,
            pady=11,
            cursor="hand2",
            command=self.stop_bot,
        )
        self.stop_button.pack(side="left", padx=(10, 0))

        tk.Label(
            buttons,
            text="Telegram: @musicplayeruz_bot",
            font=("Segoe UI", 9),
            bg=BG,
            fg=MUTED,
        ).pack(side="right")

        log_card = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground="#22314d")
        log_card.pack(fill="both", expand=True, padx=26, pady=(0, 22))

        log_header = tk.Frame(log_card, bg=PANEL)
        log_header.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(
            log_header,
            text="Jurnal",
            font=("Segoe UI", 10, "bold"),
            bg=PANEL,
            fg=MUTED,
        ).pack(side="left")
        tk.Label(
            log_header,
            text=str(LOG_FILE),
            font=("Segoe UI", 8),
            bg=PANEL,
            fg="#5b6f8f",
        ).pack(side="right")

        self.log_view = ScrolledText(
            log_card,
            bg="#0a0f1c",
            fg="#b9c8dd",
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            font=("Consolas", 9),
            wrap="word",
            state="disabled",
        )
        self.log_view.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def start_bot(self) -> None:
        if is_bot_running(self.proc):
            messagebox.showinfo("Musicbot", "Bot allaqachon ishlayapti.")
            return

        if not (BASE / "bot.py").exists():
            messagebox.showerror("Xato", "bot.py topilmadi.")
            return

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.log_handle = open(LOG_FILE, "a", encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"

        python = str(PYTHON)
        if python.lower().endswith("pythonw.exe"):
            python = str(Path(python).with_name("python.exe"))

        try:
            self.proc = subprocess.Popen(
                [python, str(BASE / "bot.py")],
                cwd=str(BASE),
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            messagebox.showerror("Xato", f"Botni ishga tushirib bo'lmadi:\n{exc}")
            return

        self._append_log_line("--- Bot ishga tushirilmoqda ---")
        self._refresh()

    def stop_bot(self) -> None:
        pid = None
        if self.proc is not None and self.proc.poll() is None:
            pid = self.proc.pid

        if pid is None and PID_FILE.exists():
            try:
                pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pid = None

        if pid is not None:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
            )

        self.proc = None
        if self.log_handle is not None:
            try:
                self.log_handle.close()
            except OSError:
                pass
            self.log_handle = None

        PID_FILE.unlink(missing_ok=True)
        self._append_log_line("--- Bot to'xtatildi ---")
        self._refresh()

    def _append_log_line(self, text: str) -> None:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError:
            pass

    def _refresh(self) -> None:
        running = is_bot_running(self.proc)
        if running:
            self.dot.configure(fg=GREEN)
            self.status_label.configure(text="Ishlamoqda", fg=TEXT)
            self.hint_label.configure(text="Bot Telegram'da javob bermoqda")
            self.start_button.configure(state="disabled", bg="#2a3550", cursor="arrow")
            self.stop_button.configure(state="normal")
            self.stop_button.configure(fg=RED)
        else:
            self.dot.configure(fg=RED)
            self.status_label.configure(text="To'xtatilgan", fg=TEXT)
            self.hint_label.configure(text="Botni ishga tushirish uchun tugmani bosing")
            self.start_button.configure(state="normal", bg=GOLD, cursor="hand2")
            self.stop_button.configure(state="normal", fg=RED)

        self.after(1500, self._refresh)

    def _tail_log(self) -> None:
        text = ""
        try:
            if LOG_FILE.exists():
                with open(LOG_FILE, "rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    handle.seek(max(0, size - 60_000))
                    text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            text = ""

        if text != self.last_log_text:
            self.last_log_text = text
            self.log_view.configure(state="normal")
            self.log_view.delete("1.0", "end")
            self.log_view.insert("end", text or "Jurnal hozircha bo'sh…")
            self.log_view.see("end")
            self.log_view.configure(state="disabled")

        self.after(1200, self._tail_log)

    def on_close(self) -> None:
        if is_bot_running(self.proc):
            if not messagebox.askyesno(
                "Musicbot",
                "Bot ishlayapti.\n\nTo'xtatib, oynani yopasizmi?",
            ):
                return
            self.stop_bot()
        self.destroy()


if __name__ == "__main__":
    app = MusicbotControl()
    app.mainloop()
