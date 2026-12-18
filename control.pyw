"""Musicbot — Ilyos uchun chiroyli boshqaruv paneli (bitta tugma)."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

BASE = Path(__file__).resolve().parent
PID_FILE = BASE / "musicbot.pid"
LOG_FILE = BASE / "musicbot.log"
VENV_PYTHON = BASE / ".venv" / "Scripts" / "python.exe"
CREATE_NO_WINDOW = 0x08000000
MUTEX_NAME = "MusicbotControlIlyos2026"

BG_TOP = "#050a14"
BG_BOTTOM = "#0d1b33"
CARD = "#0a1424"
CARD_BORDER = "#1c2c48"
GOLD = "#d9b26a"
GOLD_LIGHT = "#f0d79f"
TEXT = "#eef3fb"
MUTED = "#93a5c0"
DIM = "#5f7494"
GREEN = "#38d39f"
RED = "#ff7b8a"
BTN_STOP_BG = "#3a1420"
BTN_STOP_BORDER = "#8a3342"


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _blend(first: str, second: str, ratio: float) -> str:
    a = tuple(int(first[i : i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(second[i : i + 2], 16) for i in (1, 3, 5))
    mixed = tuple(round(x + (y - x) * ratio) for x, y in zip(a, b))
    return "#" + "".join(f"{value:02x}" for value in mixed)


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, radius, **kwargs):
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    return canvas.create_polygon(
        points, smooth=True, splinesteps=28, **kwargs
    )


def _tasklist(pid: int) -> str:
    """tasklist chiqishini Windows OEM kodlashida xavfsiz o'qiydi."""
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return ""
    raw = result.stdout or b""
    try:
        return raw.decode("oem", errors="replace")
    except LookupError:
        return raw.decode("mbcs", errors="replace")


def is_bot_running(proc: subprocess.Popen | None) -> bool:
    if proc is not None and proc.poll() is None:
        return True
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    output = _tasklist(pid).lower()
    return str(pid) in output and "python" in output


def running_pid(proc: subprocess.Popen | None) -> int | None:
    if proc is not None and proc.poll() is None:
        return proc.pid
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return pid if str(pid) in _tasklist(pid) else None


class MusicbotPanel(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.proc: subprocess.Popen | None = None
        self.log_handle = None
        self.last_log_text = ""
        self._busy = False
        self._running_ui: bool | None = None

        self.title("Musicbot — Ilyos")
        self.geometry("780x706")
        self.resizable(False, False)
        self.configure(bg=BG_TOP)
        try:
            self.iconbitmap(str(BASE / "icon.ico"))
        except tk.TclError:
            pass

        self.canvas = tk.Canvas(
            self, width=780, height=706, highlightthickness=0, bg=BG_TOP
        )
        self.canvas.pack(fill="both", expand=True)

        self._draw()
        self._refresh()
        self._tail_log()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(50, self._show_window)

    def _show_window(self) -> None:
        """Oyna yashirin holatda ishga tushsa ham uni ko'rinadigan qiladi."""
        try:
            self.deiconify()
            self.lift()
        except tk.TclError:
            pass

    # -- chizish ---------------------------------------------------------
    def _draw(self) -> None:
        c = self.canvas
        width, height = 780, 706
        for y in range(0, height, 2):
            color = _blend(BG_TOP, BG_BOTTOM, y / height)
            c.create_line(0, y, width, y, fill=color)

        # nozik yorug'lik
        c.create_oval(-120, -180, 420, 220, fill="#0f1f3a", outline="")

        # sarlavha
        c.create_text(
            36, 34,
            text="♫  MUSICBOT",
            anchor="w",
            fill=GOLD,
            font=("Segoe UI Semibold", 13),
        )
        c.create_text(
            182, 35,
            text="CONTROL",
            anchor="w",
            fill=DIM,
            font=("Segoe UI", 9),
        )

        # holat pill
        round_rect(
            c, 592, 21, 748, 51, 15,
            fill=CARD, outline=CARD_BORDER, width=1,
        )
        self.status_dot = c.create_text(
            614, 36, text="●", fill=RED, font=("Segoe UI", 12)
        )
        self.status_pill = c.create_text(
            632, 36,
            text="To'xtatilgan",
            anchor="w",
            fill=MUTED,
            font=("Segoe UI", 9),
        )

        # avatar
        c.create_oval(
            48, 92, 144, 188,
            outline="#2a3b5c", width=2, fill="#101f38",
        )
        c.create_oval(
            54, 98, 138, 182,
            outline=GOLD, width=2, fill="#12233e",
        )
        c.create_text(
            96, 140,
            text="I",
            fill=GOLD_LIGHT,
            font=("Georgia", 34, "bold"),
        )

        # salomlashish
        c.create_text(
            168, 116,
            text="Assalomu alaykum, Ilyos!",
            anchor="w",
            fill=TEXT,
            font=("Segoe UI Semibold", 23),
        )
        c.create_text(
            168, 154,
            text="Telegram botni boshlang — hamma sizni kutmoqda.",
            anchor="w",
            fill=MUTED,
            font=("Segoe UI", 11),
        )
        c.create_text(
            168, 180,
            text="Musiqa  ·  Qisqa video  ·  Kino (7 GB gacha)",
            anchor="w",
            fill=GOLD,
            font=("Segoe UI", 9),
        )

        # chiplar
        chips = [
            (38, 214, 244, 248, "@musicplayeruz_bot"),
            (256, 214, 396, 248, "🎵   🎬   🍿"),
            (408, 214, 560, 248, "⚡  Tez yuklash"),
        ]
        for x1, y1, x2, y2, label in chips:
            round_rect(
                c, x1, y1, x2, y2, 17,
                fill="#0b1628", outline=CARD_BORDER, width=1,
            )
            c.create_text(
                (x1 + x2) / 2, (y1 + y2) / 2,
                text=label,
                fill=MUTED if label.startswith("@") else TEXT,
                font=("Segoe UI", 9),
            )

        # bitta katta tugma
        self.button_bg = round_rect(
            c, 240, 286, 540, 352, 33,
            fill=GOLD, outline=GOLD_LIGHT, width=1, tags=("toggle",),
        )
        self.button_text = c.create_text(
            390, 319,
            text="▶   Boshlash",
            fill="#0b1324",
            font=("Segoe UI Semibold", 16),
            tags=("toggle",),
        )
        c.tag_bind("toggle", "<Button-1>", lambda _event: self.toggle())
        c.tag_bind(
            "toggle", "<Enter>",
            lambda _event: c.configure(cursor="hand2"),
        )
        c.tag_bind(
            "toggle", "<Leave>",
            lambda _event: c.configure(cursor=""),
        )

        self.sub_status = c.create_text(
            390, 374,
            text="●  Bot to'xtatilgan · boshlash uchun tugmani bosing",
            fill=DIM,
            font=("Segoe UI", 9),
        )

        # jurnal kartasi
        round_rect(
            c, 32, 400, 748, 646, 18,
            fill=CARD, outline=CARD_BORDER, width=1,
        )
        c.create_text(
            50, 418,
            text="JURNAL",
            anchor="w",
            fill=DIM,
            font=("Segoe UI Semibold", 9),
        )
        c.create_text(
            730, 418,
            text=str(LOG_FILE),
            anchor="e",
            fill="#3f5474",
            font=("Segoe UI", 7),
        )

        self.log_view = tk.Text(
            c,
            width=1,
            height=1,
            bg="#060d18",
            fg="#8fa5c2",
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            wrap="word",
            font=("Consolas", 9),
            padx=12,
            pady=10,
            state="disabled",
        )
        c.create_window(
            48, 432,
            window=self.log_view,
            width=668,
            height=196,
            anchor="nw",
        )

        c.create_text(
            390, 668,
            text="Ilyos  ·  @musicplayeruz_bot  ·  tez va chiroyli",
            fill=DIM,
            font=("Segoe UI", 8),
        )

    # -- log -------------------------------------------------------------
    def _append_log_line(self, text: str) -> None:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError:
            pass

    @staticmethod
    def _clean_log(text: str) -> str:
        """Faqat foydali qatorlarni qoldiradi (eski conflict/traceback shovqinisiz)."""
        keep: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("---"):
                keep.append(stripped)
                continue
            if (
                len(stripped) >= 19
                and stripped[4] == "-"
                and stripped[7] == "-"
                and stripped[10] == " "
                and stripped[13] == ":"
            ):
                keep.append(stripped)
        return "\n".join(keep[-120:])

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

        text = self._clean_log(text)
        if text != self.last_log_text:
            self.last_log_text = text
            self.log_view.configure(state="normal")
            self.log_view.delete("1.0", "end")
            self.log_view.insert("end", text or "Jurnal hozircha bo'sh…")
            self.log_view.see("end")
            self.log_view.configure(state="disabled")

        self.after(1500, self._tail_log)

    # -- holat -----------------------------------------------------------
    def _python(self) -> Path:
        python = VENV_PYTHON if VENV_PYTHON.exists() else Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            replacement = python.with_name("python.exe")
            if replacement.exists():
                python = replacement
        return python

    def toggle(self) -> None:
        if self._busy:
            return
        if is_bot_running(self.proc):
            self.stop_bot()
        else:
            self.start_bot()

    def start_bot(self) -> None:
        if not (BASE / "bot.py").exists():
            messagebox.showerror("Xato", "bot.py topilmadi.")
            return

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.log_handle = open(LOG_FILE, "a", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Xato", f"Jurnal faylini ochib bo'lmadi:\n{exc}")
            return

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["MUSICBOT_CONTROL"] = "1"

        try:
            self.proc = subprocess.Popen(
                [str(self._python()), str(BASE / "bot.py")],
                cwd=str(BASE),
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            messagebox.showerror("Xato", f"Botni ishga tushirib bo'lmadi:\n{exc}")
            return

        self._append_log_line("--- Bot ishga tushirilmoqda (Ilyos) ---")
        self._busy = True
        self.after(1800, self._start_done)

    def _start_done(self) -> None:
        self._busy = False
        self._refresh_once()

    def stop_bot(self) -> None:
        pid = running_pid(self.proc)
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
        self._refresh_once()

    def _refresh(self) -> None:
        self._refresh_once()
        self.after(1200, self._refresh)

    def _refresh_once(self) -> None:
        running = is_bot_running(self.proc)
        pid = running_pid(self.proc) if running else None
        if running == self._running_ui:
            return
        self._running_ui = running

        c = self.canvas
        if running:
            c.itemconfigure(self.status_dot, fill=GREEN)
            c.itemconfigure(self.status_pill, text="Ishlamoqda", fill=GREEN)
            c.itemconfigure(
                self.button_bg, fill=BTN_STOP_BG, outline=BTN_STOP_BORDER
            )
            c.itemconfigure(self.button_text, text="■   To'xtatish", fill=RED)
            detail = "●  Bot ishlamoqda"
            if pid:
                detail += f"  ·  PID {pid}"
            c.itemconfigure(self.sub_status, text=detail, fill=GREEN)
        else:
            c.itemconfigure(self.status_dot, fill=RED)
            c.itemconfigure(self.status_pill, text="To'xtatilgan", fill=MUTED)
            c.itemconfigure(self.button_bg, fill=GOLD, outline=GOLD_LIGHT)
            c.itemconfigure(
                self.button_text, text="▶   Boshlash", fill="#0b1324"
            )
            c.itemconfigure(
                self.sub_status,
                text="●  Bot to'xtatilgan · boshlash uchun tugmani bosing",
                fill=DIM,
            )

    # -- yopish ----------------------------------------------------------
    def on_close(self) -> None:
        if is_bot_running(self.proc):
            stop = messagebox.askyesno(
                "Musicbot",
                "Bot ishlayapti.\n\n"
                "Botni to'xtatib, oynani yopasizmi?\n\n"
                "«Yo'q» — bot ishlashda davom etadi.",
            )
            if stop:
                self.stop_bot()
        self.destroy()


def main() -> None:
    enable_dpi_awareness()
    ctypes.set_last_error(0)
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not mutex:
        messagebox.showerror("Musicbot", "Boshqaruv panelini ishga tushirib bo'lmadi.")
        return
    if ctypes.get_last_error() == 183:
        ctypes.windll.kernel32.CloseHandle(mutex)
        messagebox.showinfo("Musicbot", "Boshqaruv paneli allaqachon ochiq.")
        return
    app = MusicbotPanel()
    app.mainloop()
    try:
        ctypes.windll.kernel32.CloseHandle(mutex)
    except Exception:
        pass


if __name__ == "__main__":
    main()
