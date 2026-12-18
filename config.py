from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env", override=False)
except ImportError:  # pragma: no cover
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(part.strip())
    for part in os.getenv("ADMIN_IDS", "").replace(";", ",").split(",")
    if part.strip().lstrip("-").isdigit()
}

MAX_DOWNLOAD_MB = _int("MAX_DOWNLOAD_MB", 45)
MAX_MEDIA_SECONDS = _int("MAX_MEDIA_SECONDS", 600)

# Kategoriyalar bo'yicha yuklab olish chegaralari (MB)
MAX_MUSIC_MB = _int("MAX_MUSIC_MB", 300)
MAX_VIDEO_MB = _int("MAX_VIDEO_MB", 800)
MAX_MOVIE_MB = _int("MAX_MOVIE_MB", 7168)

# Telegram'ga yuborish chegarasi (standart Bot API uchun 50 MB)
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 45)

# Kunlik hisobot soati (mahalliy vaqt, 0-23)
REPORT_HOUR = _int("REPORT_HOUR", 21)

_downloads = os.getenv("DOWNLOAD_DIR", "").strip()
if _downloads and not Path(_downloads).is_absolute():
    DOWNLOAD_DIR = BASE_DIR / _downloads
elif _downloads:
    DOWNLOAD_DIR = Path(_downloads)
else:
    DOWNLOAD_DIR = BASE_DIR / "downloads"

TEMP_DIR = BASE_DIR / ".tmp"
LOG_FILE = BASE_DIR / "musicbot.log"
PID_FILE = BASE_DIR / "musicbot.pid"
DB_FILE = BASE_DIR / "musicbot.db"
BIN_DIR = BASE_DIR / "bin"
