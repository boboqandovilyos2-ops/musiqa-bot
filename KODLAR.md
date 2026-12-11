# Musicbot — to'liq manba kodi

Bot: **@musicplayeruz_bot** · Kutubxona: **aiogram 3** · Musiqa aniqlash: **Shazam**

Bu faylda loyihadagi barcha kod va sozlash fayllari to'liq keltirilgan.

## Fayllar

- `bot.py`
- `health.py`
- `media.py`
- `storage.py`
- `config.py`
- `control.pyw`
- `requirements.txt`
- `render.yaml`
- `.replit`
- `replit.nix`
- `.env.example`
- `start.bat`
- `setup.bat`
- `README.md`
- `DEPLOY-RENDER.md`
- `DEPLOY.md`

---

## bot.py

```python
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import sys
import tempfile
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote_plus

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramEntityTooLarge
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

import health
import media
import storage
from config import (
    ADMIN_IDS,
    BOT_TOKEN,
    LOG_FILE,
    MAX_DOWNLOAD_MB,
    PID_FILE,
    TEMP_DIR,
)

logger = logging.getLogger("musicbot")
logger.setLevel(logging.INFO)
_formatter = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s")

_file_handler = RotatingFileHandler(
    LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
)
_file_handler.setFormatter(_formatter)
logger.addHandler(_file_handler)

_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setFormatter(_formatter)
if sys.stdout is not None:
    logger.addHandler(_console_handler)

dp = Dispatcher()
MEDIA_LOCK = asyncio.Semaphore(2)
START_TS = time.time()
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
TELEGRAM_DOWNLOAD_LIMIT = 20 * 1024 * 1024
UPLOAD_LIMIT = 45 * 1024 * 1024

WELCOME = (
    "<b>🎧 Musicbot</b>\n\n"
    "Men videodan, ovozli xabardan yoki ijtimoiy tarmoq havolasidan "
    "musiqani topib beraman.\n\n"
    "<b>Qanday ishlataman?</b>\n"
    "• 🎬 Video yuboring — ichidagi musiqa topiladi\n"
    "• 🎤 Ovozli xabar yuboring — musiqa aniqlanadi\n"
    "• 📎 Audio yoki video fayl yuboring\n"
    "• 🔗 Instagram, TikTok, YouTube, Facebook, X va boshqa "
    "havolalarni yuboring\n\n"
    "Topilgan qo'shiq: nomi, ijrochisi, muqovasi, 30 soniyalik parchasi "
    "va to'liq video ko'rinishida yuboriladi.\n\n"
    "Boshlash uchun shunchaki media yuboring 👇"
)

HELP = (
    "<b>ℹ️ Yordam</b>\n\n"
    "<b>1. Video / video xabar</b> — videodagi musiqani aniqlaydi.\n"
    "<b>2. Ovozli xabar</b> — ovozdagi qo'shiqni topadi.\n"
    "<b>3. Audio / video fayl</b> — fayldagi musiqani aniqlaydi.\n"
    "<b>4. Havola</b> — Instagram, TikTok, YouTube, Facebook, X, VK, "
    "SoundCloud va boshqa saytlardan media yuklab, musiqa topadi.\n\n"
    "<b>Natija:</b> qo'shiq nomi, ijrochi, muqova, Shazam/Spotify/Apple "
    "havolalari, 30 soniyalik parcha va imkoni bo'lsa to'liq video.\n\n"
    "<b>Cheklovlar:</b>\n"
    f"• Telegram'dan yuklash: {TELEGRAM_DOWNLOAD_LIMIT // (1024 * 1024)} MB gacha\n"
    f"• Natija videosi: {UPLOAD_LIMIT // (1024 * 1024)} MB gacha\n"
    "• Juda uzun yoki himoyalangan videolar aniqlanmasligi mumkin."
)

HELP_ADMIN = "\n\n<b>Admin:</b> /stats, /broadcast &lt;matn&gt;"


async def track_user(handler, event: Message, data):
    user = event.from_user
    if user:
        try:
            storage.upsert_user(user.id, user.username, user.first_name)
        except Exception:
            logger.exception("Foydalanuvchini saqlashda xato")
    return await handler(event, data)


dp.message.middleware(track_user)


def is_admin(user_id: int | None) -> bool:
    return bool(user_id and user_id in ADMIN_IDS)


def safe(text: str | None) -> str:
    return html.escape((text or "").strip())


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


def build_keyboard(track: dict, source_url: str | None = None) -> InlineKeyboardMarkup | None:
    title = (track.get("title") or "").strip()
    artist = (track.get("subtitle") or "").strip()
    query = quote_plus(f"{artist} {title}".strip())

    urls: list[tuple[str, str]] = []
    shazam_url = media.shazam_link(track)
    if shazam_url:
        urls.append(("🎤 Shazam", shazam_url))
    urls.append(("▶️ YouTube", f"https://www.youtube.com/results?search_query={query}"))
    urls.append(("🟢 Spotify", f"https://open.spotify.com/search/{query}"))
    urls.append(("🍎 Apple Music", f"https://music.apple.com/search?term={query}"))
    if source_url:
        urls.append(("🔗 Manba", source_url))

    if not urls:
        return None

    rows: list[list[InlineKeyboardButton]] = []
    for index in range(0, len(urls), 2):
        rows.append(
            [
                InlineKeyboardButton(text=label, url=url)
                for label, url in urls[index : index + 2]
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def track_caption(track: dict) -> str:
    title = safe(track.get("title")) or "Noma'lum qo'shiq"
    artist = safe(track.get("subtitle")) or "Noma'lum ijrochi"

    lines = [f"🎵 <b>{title}</b>", f"👤 {artist}"]

    album = track.get("album") or ""
    if album:
        lines.append(f"💽 {safe(album)}")
    genres = track.get("genres")
    if isinstance(genres, dict):
        genres = genres.get("primary")
    if genres:
        lines.append(f"🎼 {safe(str(genres).split('/')[0].strip())}")

    lines.append("")
    lines.append("✅ Musiqa aniqlandi")
    return "\n".join(lines)


async def download_preview(
    bot: Bot, url: str, target: Path
) -> Path | None:
    try:
        timeout = aiohttp.ClientTimeout(total=45)
        async with bot.session.get(url, timeout=timeout) as response:
            if response.status != 200:
                return None
            data = await response.read()
        if not data or len(data) > UPLOAD_LIMIT:
            return None
        target.write_bytes(data)
        return target
    except Exception:
        logger.warning("Parcha yuklanmadi", exc_info=True)
        return None


async def send_result(
    bot: Bot,
    message: Message,
    track: dict,
    temp_dir: Path,
    source_url: str | None = None,
) -> None:
    title = safe(track.get("title")) or "Noma'lum qo'shiq"
    artist = safe(track.get("subtitle")) or "Noma'lum ijrochi"
    cover = media.cover_url(track)
    keyboard = build_keyboard(track, source_url)
    caption = track_caption(track)

    sent = False
    if cover:
        try:
            await message.answer_photo(
                photo=cover,
                caption=caption,
                reply_markup=keyboard,
            )
            sent = True
        except TelegramBadRequest:
            logger.warning("Muqova yuborilmadi", exc_info=True)

    if not sent:
        await message.answer(caption, reply_markup=keyboard, link_preview_options=NO_PREVIEW)

    preview_url = media.preview_audio_url(track)
    if preview_url:
        preview_path = await download_preview(bot, preview_url, temp_dir / "preview.m4a")
        if preview_path:
            try:
                await message.answer_audio(
                    audio=FSInputFile(preview_path, filename="music-preview.m4a"),
                    title=(track.get("title") or "")[:64],
                    performer=(track.get("subtitle") or "")[:64],
                    caption="🎧 30 soniyalik parcha",
                )
            except TelegramEntityTooLarge:
                logger.warning("Parcha hajmi katta")
            except TelegramBadRequest:
                logger.warning("Parcha yuborilmadi", exc_info=True)

    status = await message.answer("🎬 To'liq versiya qidirilmoqda…")
    query = f"{track.get('subtitle') or ''} {track.get('title') or ''}".strip()
    video_dir = temp_dir / "video"
    video = await media.download_media(query, video_dir, timeout=240, search=True)

    if video and video.exists():
        size = video.stat().st_size
        if size <= UPLOAD_LIMIT:
            try:
                await message.answer_video(
                    video=FSInputFile(video, filename="music-video.mp4"),
                    caption=f"🎬 <b>{title}</b> — {artist}",
                    supports_streaming=True,
                )
            except TelegramEntityTooLarge:
                await status.edit_text(
                    "⚠️ To'liq video Telegram yuklash chegarasidan katta."
                )
                return
            except TelegramBadRequest:
                logger.warning("Video yuborilmadi", exc_info=True)
                await status.edit_text(
                    "⚠️ To'liq videoni yuborib bo'lmadi, lekin qo'shiq aniqlandi."
                )
                return
            await status.edit_text("✅ Tayyor! Yuqoridagi natijalarni ko'ring.")
            return

    await status.edit_text(
        "🔎 Qo'shiq aniqlandi, lekin to'liq videoni topib bo'lmadi.\n"
        "Yuqoridagi havolalar orqali tinglashingiz mumkin."
    )


async def analyze_media(
    bot: Bot,
    message: Message,
    source: Path,
    status: Message,
    temp_dir: Path,
    source_url: str | None = None,
) -> None:
    audio_path = temp_dir / "audio.wav"
    await status.edit_text("🎧 Ovoz ajratilmoqda…")

    if not await media.extract_audio(source, audio_path):
        await status.edit_text(
            "❌ Bu fayldan ovoz ajratib bo'lmadi. Boshqa video yuborib ko'ring."
        )
        return

    await status.edit_text("🔎 Musiqa aniqlanmoqda…")
    track = await media.recognize(audio_path)
    if not track:
        await status.edit_text(
            "😔 Musiqa aniqlanmadi.\n\n"
            "Video/ovozda qo'shiq aniq eshitilishiga ishonch hosil qiling "
            "yoki boshqa parcha yuboring."
        )
        return

    try:
        await status.delete()
    except TelegramBadRequest:
        pass

    await send_result(bot, message, track, temp_dir, source_url=source_url)


async def handle_telegram_file(
    bot: Bot,
    message: Message,
    file_obj,
    kind: str,
    source_url: str | None = None,
) -> None:
    file_size = getattr(file_obj, "file_size", None) or 0
    if file_size and file_size > TELEGRAM_DOWNLOAD_LIMIT:
        await message.reply(
            f"⚠️ Fayl juda katta ({file_size / (1024 * 1024):.1f} MB). "
            f"Telegram bot {TELEGRAM_DOWNLOAD_LIMIT // (1024 * 1024)} MB gacha "
            "faylni yuklab olish imkonini beradi."
        )
        return

    suffix = ".ogg" if kind == "voice" else ".mp4"
    if kind == "audio":
        suffix = ".mp3"
    elif kind == "video_note":
        suffix = ".mp4"

    lock = MEDIA_LOCK
    if lock.locked():
        await message.reply("⏳ Navbatda… oldingi so'rov tugashi bilan boshlayman.")

    async with lock:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="musicbot-", dir=str(TEMP_DIR)))
        try:
            status = await message.reply("📥 Media yuklanmoqda…")
            source = temp_dir / f"source{suffix}"
            try:
                await bot.download(file_obj, destination=source)
            except Exception:
                logger.exception("Telegram faylini yuklab bo'lmadi")
                await status.edit_text(
                    "❌ Faylni yuklab bo'lmadi. Qayta urinib ko'ring."
                )
                return

            if not source.exists() or source.stat().st_size == 0:
                await status.edit_text("❌ Bo'sh fayl yuborildi.")
                return

            await analyze_media(
                bot, message, source, status, temp_dir, source_url=source_url
            )
        finally:
            await media.close_quietly(temp_dir)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(WELCOME)


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = HELP
    if is_admin(message.from_user.id if message.from_user else None):
        text += HELP_ADMIN
    await message.answer(text)


@dp.message(Command("id"))
async def cmd_id(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    await message.answer(
        f"👤 <b>Ism:</b> {safe(user.full_name)}\n"
        f"🆔 <b>ID:</b> <code>{user.id}</code>\n"
        f"🔗 <b>Username:</b> @{safe(user.username) if user.username else 'yo‘q'}"
    )


@dp.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return
    uptime = format_duration(time.time() - START_TS)
    users = storage.count_users()
    await message.answer(
        "📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{users}</b>\n"
        f"⏱ Ish vaqti: <b>{uptime}</b>\n"
        f"📦 Video limiti: <b>{UPLOAD_LIMIT // (1024 * 1024)} MB</b>"
    )


@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return

    text = (message.text or "").partition(" ")[2].strip()
    if not text:
        await message.reply("Foydalanish: <code>/broadcast Xabar matni</code>")
        return

    sent = 0
    failed = 0
    for user_id in storage.all_user_ids():
        try:
            await message.bot.send_message(user_id, text)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await message.reply(
        f"✅ Yuborildi: <b>{sent}</b>\n❌ Yetib bormadi: <b>{failed}</b>"
    )


@dp.message(F.voice)
async def on_voice(message: Message) -> None:
    await handle_telegram_file(message.bot, message, message.voice, "voice")


@dp.message(F.video_note)
async def on_video_note(message: Message) -> None:
    await handle_telegram_file(message.bot, message, message.video_note, "video_note")


@dp.message(F.video)
async def on_video(message: Message) -> None:
    await handle_telegram_file(message.bot, message, message.video, "video")


@dp.message(F.audio)
async def on_audio(message: Message) -> None:
    await handle_telegram_file(message.bot, message, message.audio, "audio")


@dp.message(F.document)
async def on_document(message: Message) -> None:
    document = message.document
    mime = (document.mime_type or "").lower()
    if not (mime.startswith("audio/") or mime.startswith("video/")):
        await message.reply("📎 Faqat audio yoki video fayl yuboring.")
        return
    kind = "audio" if mime.startswith("audio/") else "video"
    await handle_telegram_file(message.bot, message, document, kind)


async def handle_link(message: Message) -> None:
    match = URL_RE.search(message.text or "")
    if not match:
        return
    url = match.group(0)

    lock = MEDIA_LOCK
    if lock.locked():
        await message.reply("⏳ Navbatda… oldingi so'rov tugashi bilan boshlayman.")

    async with lock:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="musicbot-", dir=str(TEMP_DIR)))
        try:
            status = await message.reply("📥 Havoladan media yuklanmoqda…")
            source = await media.download_media(url, temp_dir, timeout=240)
            if not source or not source.exists():
                await status.edit_text(
                    "❌ Havoladan media yuklab bo'lmadi.\n\n"
                    "Sabablari: havola noto'g'ri, video himoyalangan yoki "
                    "hajmi juda katta. Boshqa havola bilan urinib ko'ring."
                )
                return

            await analyze_media(
                message.bot, message, source, status, temp_dir, source_url=url
            )
        finally:
            await media.close_quietly(temp_dir)


@dp.message(F.text)
async def on_text(message: Message) -> None:
    text = message.text or ""
    if URL_RE.search(text):
        await handle_link(message)
        return

    await message.reply(
        "🎵 Menga video, ovozli xabar, audio fayl yoki ijtimoiy tarmoq "
        "havolasini yuboring — musiqani topib beraman."
    )


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi: musicbot/.env faylini tekshiring.")

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    storage.init()

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    health_runner = None
    keepalive_task: asyncio.Task | None = None

    try:
        me = await bot.get_me()
        await bot.delete_webhook(drop_pending_updates=True)
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Boshlash"),
                BotCommand(command="help", description="Yordam"),
                BotCommand(command="id", description="Mening ID'im"),
            ]
        )
        logger.info("Musicbot ishga tushdi: @%s (%s)", me.username, me.full_name)

        health_runner = await health.start_health_server()
        if os.getenv("RENDER_EXTERNAL_URL"):
            keepalive_task = asyncio.create_task(health.keep_alive())

        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        try:
            await dp.start_polling(bot)
        finally:
            PID_FILE.unlink(missing_ok=True)
    finally:
        if keepalive_task is not None:
            keepalive_task.cancel()
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass
        if health_runner is not None:
            await health_runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nMusicbot to'xtatildi.")
```

## health.py

```python
"""Render va boshqa hostinglar uchun health-check server."""

from __future__ import annotations

import asyncio
import logging
import os

from aiohttp import ClientSession, ClientTimeout, web

logger = logging.getLogger("musicbot.health")


async def start_health_server() -> web.AppRunner | None:
    """PORT berilgan bo'lsa, HTTP health-check serverini ishga tushiradi."""
    port = (os.getenv("PORT") or "").strip()
    if not port.isdigit():
        return None

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "musicbot"})

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(port))
    await site.start()
    logger.info("Health server %s-portda ishga tushdi", port)
    return runner


async def keep_alive() -> None:
    """Render bepul web service uxlab qolmasligi uchun o'zini ping qiladi."""
    base = (os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if not base:
        return

    url = f"{base}/health"
    timeout = ClientTimeout(total=30)
    await asyncio.sleep(60)

    while True:
        try:
            async with ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    logger.info("Keep-alive: HTTP %s", response.status)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Keep-alive xatosi", exc_info=True)
        await asyncio.sleep(600)
```

## media.py

```python
"""Musiqa qidiruvchi bot uchun yordamchi media funksiyalari."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

import imageio_ffmpeg
from shazamio import Shazam

logger = logging.getLogger("musicbot.media")


def ensure_ffmpeg() -> Path:
    """imageio-ffmpeg ichidagi ffmpeg'ni bin/ffmpeg.exe ga nusxalaydi."""
    from config import BIN_DIR

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if target.exists() and target.stat().st_size > 0:
        return target

    source = Path(imageio_ffmpeg.get_ffmpeg_exe())
    tmp = target.with_suffix(".tmp")
    shutil.copy2(source, tmp)
    tmp.replace(target)
    try:
        target.chmod(0o755)
    except OSError:
        pass
    return target


FFMPEG = ensure_ffmpeg()
FFMPEG_DIR = FFMPEG.parent
os.environ["PATH"] = str(FFMPEG_DIR) + os.pathsep + os.environ.get("PATH", "")


async def run_process(
    cmd: list[str], timeout: int = 180, cwd: Path | None = None
) -> tuple[int, str]:
    creationflags = 0
    if sys.platform == "win32":
        import subprocess

        creationflags = subprocess.CREATE_NO_WINDOW

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=str(cwd) if cwd else None,
        creationflags=creationflags,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return -1, "timeout"

    text = (stdout or b"").decode("utf-8", errors="replace")
    return proc.returncode or 0, text


async def extract_audio(source: Path, target: Path, seconds: int = 60) -> bool:
    cmd = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "44100",
        "-t",
        str(seconds),
        str(target),
    ]
    code, output = await run_process(cmd, timeout=90)
    if code != 0 or not target.exists():
        logger.warning("Audio ajratib bo'lmadi: %s", output[-400:])
        return False
    return True


async def recognize(path: Path) -> dict | None:
    shazam = Shazam()
    try:
        result = await shazam.recognize(str(path))
    except Exception:
        logger.exception("Shazam xatosi")
        return None
    finally:
        close = getattr(shazam, "close", None)
        if close:
            try:
                await close()
            except Exception:
                pass

    track = (result or {}).get("track")
    if not track:
        return None
    return track


async def download_media(
    url: str, target_dir: Path, timeout: int = 240, search: bool = False
) -> Path | None:
    from config import MAX_DOWNLOAD_MB

    target_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(target_dir / "media.%(ext)s")

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-warnings",
        "--no-progress",
        "--newline",
        "--socket-timeout",
        "25",
        "--retries",
        "2",
        "--max-filesize",
        f"{MAX_DOWNLOAD_MB}M",
        "--merge-output-format",
        "mp4",
        "--ffmpeg-location",
        str(FFMPEG_DIR),
        "-f",
        "bv*[height<=480]+ba/b[height<=480]/b",
        "-S",
        "vcodec:h264,acodec:aac,res:480",
        "--match-filter",
        "duration < 1200",
        "-o",
        output_template,
    ]
    if search:
        cmd.append(f"ytsearch1:{url}")
    else:
        cmd.append(url)

    code, output = await run_process(cmd, timeout=timeout)
    if code != 0:
        logger.warning("yt-dlp xato (%s): %s", code, output[-500:])
        return None

    files = [
        item
        for item in target_dir.iterdir()
        if item.is_file() and item.suffix.lower() != ".part"
    ]
    if not files:
        return None

    media = max(files, key=lambda item: item.stat().st_size)
    return media


def preview_audio_url(track: dict) -> str | None:
    hub = track.get("hub") or {}
    for action in hub.get("actions") or []:
        if action.get("type") != "uri":
            continue
        uri = (action.get("uri") or "").strip()
        if uri.startswith("http") and (".m4a" in uri or ".mp3" in uri or "audio" in uri):
            return uri
    return None


def cover_url(track: dict) -> str | None:
    images = track.get("images") or {}
    for key in ("coverarthq", "coverart", "background"):
        value = images.get(key)
        if value:
            return value
    return None


def shazam_link(track: dict) -> str | None:
    return ((track.get("share") or {}).get("href")) or None


def split_artist(title: str, subtitle: str) -> tuple[str, str]:
    return (title or "").strip(), (subtitle or "").strip()


async def close_quietly(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            os.remove(path)
    except OSError:
        pass
```

## storage.py

```python
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from config import DB_FILE


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT NOT NULL
            )
            """
        )


def upsert_user(user_id: int, username: str | None, first_name: str | None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, joined_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name
            """,
            (user_id, username, first_name, now),
        )


def count_users() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
    return int(row["c"]) if row else 0


def all_user_ids() -> list[int]:
    with _connect() as conn:
        rows = conn.execute("SELECT user_id FROM users").fetchall()
    return [int(row["user_id"]) for row in rows]
```

## config.py

```python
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

TEMP_DIR = BASE_DIR / ".tmp"
LOG_FILE = BASE_DIR / "musicbot.log"
PID_FILE = BASE_DIR / "musicbot.pid"
DB_FILE = BASE_DIR / "musicbot.db"
BIN_DIR = BASE_DIR / "bin"
```

## control.pyw

```python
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
```

## requirements.txt

```text
aiogram>=3.20
aiohttp>=3.9
shazamio>=0.9
yt-dlp>=2025.1
imageio-ffmpeg>=0.5
python-dotenv>=1.0
```

## render.yaml

```yaml
services:
  - type: web
    name: musiqa-bot
    runtime: python
    plan: free
    region: frankfurt
    buildCommand: pip install -r requirements.txt
    startCommand: python bot.py
    healthCheckPath: /health
    autoDeployTrigger: commit
    envVars:
      - key: BOT_TOKEN
        sync: false
      - key: ADMIN_IDS
        sync: false
      - key: PYTHON_VERSION
        value: "3.11.9"
      - key: MAX_DOWNLOAD_MB
        value: "45"
      - key: MAX_MEDIA_SECONDS
        value: "600"
```

## .replit

```toml
entrypoint = "bot.py"
modules = ["python-3.11"]
hidden = [".env", ".tmp", "bin", "*.db", "*.log", "*.pid", "*.zip", "__pycache__"]

[gitHubImport]
requiredFiles = [".replit", "replit.nix"]

[deployment]
deploymentTarget = "vm"
build = "python -m pip install -r requirements.txt"
run = ["python", "bot.py"]
ignorePorts = true
```

## replit.nix

```nix
{ pkgs }: {
  deps = [
    pkgs.ffmpeg
  ];
}
```

## .env.example

```ini
# @BotFather dan olingan token (majburiy)
BOT_TOKEN=

# Admin Telegram ID(lar), vergul bilan ajratiladi (ixtiyoriy)
ADMIN_IDS=

# Yuklab olish chegarasi (MB)
MAX_DOWNLOAD_MB=45

# Media davomiyligi chegarasi (soniya)
MAX_MEDIA_SECONDS=600
```

## start.bat

```bat
@echo off
chcp 65001 >nul
cd /d "%~dp0"

where pythonw >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi.
  pause
  exit /b 1
)

start "" pythonw "%~dp0control.pyw"
```

## setup.bat

```bat
@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   Musicbot - kutubxonalarni o'rnatish
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi. https://python.org dan o'rnating.
  pause
  exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo XATO: kutubxonalarni o'rnatib bo'lmadi.
  pause
  exit /b 1
)

echo.
echo Tayyor! Endi start.bat faylini ishga tushiring.
pause
```

## README.md

```markdown
# 🎧 Musicbot — musiqa aniqlovchi Telegram bot

[![Render'ga joylash](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/boboqandovilyos2-ops/musiqa-bot)
[![Replit'da ochish](https://replit.com/badge/github/boboqandovilyos2-ops/musiqa-bot)](https://replit.com/github/boboqandovilyos2-ops/musiqa-bot)

Bot: **@musicplayeruz_bot**
Admin: `1812022847`

## Nima qiladi?

- 🎬 **Video** yuborsangiz — ichidagi musiqa aniqlanadi
- 🎤 **Ovozli xabar** — ovozdagi qo'shiq topiladi
- 📎 **Audio / video fayl** — fayldagi musiqa aniqlanadi
- 🔗 **Havola** — Instagram, TikTok, YouTube, Facebook, X, VK,
  SoundCloud va boshqa saytlardan media yuklab, musiqa topiladi

Natijada bot yuboradi:

1. Qo'shiq nomi, ijrochisi, muqovasi
2. Shazam / YouTube / Spotify / Apple Music havolalari
3. 30 soniyalik audio parcha
4. Imkoni bo'lsa — to'liq video (480p, H.264)

## Ishga tushirish

Birinchi marta `setup.bat` ni ishga tushiring — kerakli kutubxonalarni
o'rnatadi. So'ng `.env.example` dan nusxa olib `.env` deb nomlang va
`BOT_TOKEN` ni yozing.

Shundan keyin ish stolidagi **Musicbot** yorlig'ini ikki marta bosing
(yoki `start.bat`). Ochilgan oynada:

- **▶ Ishga tushirish** — botni yoqadi
- **■ To'xtatish** — botni o'chiradi
- Pastda bot jurnali ko'rinadi

## Sozlamalar

`.env` fayli:

```
BOT_TOKEN=...
ADMIN_IDS=1812022847
MAX_DOWNLOAD_MB=45
MAX_MEDIA_SECONDS=600
```

## Cheklovlar

- Telegram botlar 20 MB gacha faylni yuklab oladi (kirish).
- Natija videosi 45 MB gacha (Telegram'da yuklash limiti 50 MB).
- Instagram ba'zi videolar uchun login talab qilishi mumkin.
- YouTube va boshqa saytlar o'zgarsa, `yt-dlp` ni yangilang:

```
python -m pip install -U yt-dlp
```

- Musiqa aniqlash **Shazam** orqali (shazamio kutubxonasi).
- To'liq video **yt-dlp** orqali topiladi; ba'zi qo'shiqlar uchun
  rasmiy video topilmasligi mumkin.

## Admin buyruqlari

- `/stats` — foydalanuvchilar soni va ish vaqti
- `/broadcast <matn>` — barcha foydalanuvchilarga xabar

## GitHub, Render va Replit

- GitHub: **https://github.com/boboqandovilyos2-ops/musiqa-bot**
- Render (tavsiya): **New → Blueprint** → repo tanlang → `BOT_TOKEN`,
  `ADMIN_IDS` kiriting → **Apply**
- Replit: **Create App → Import from GitHub** → repo tanlang →
  Secrets: `BOT_TOKEN`, `ADMIN_IDS` → **Reserved VM**

Batafsil: [`DEPLOY-RENDER.md`](DEPLOY-RENDER.md) va [`DEPLOY.md`](DEPLOY.md)

## Fayllar

- `bot.py` — bot logikasi
- `media.py` — ffmpeg, Shazam, yt-dlp yordamchilari
- `storage.py` — SQLite (foydalanuvchilar)
- `control.pyw` — ish stolidagi boshqaruv oynasi
- `icon.ico` — ilova ikonkasi
- `bin/ffmpeg.exe` — video/audio ishlov berish
```

## DEPLOY-RENDER.md

```markdown
# Render'ga joylashtirish

Repo: **https://github.com/boboqandovilyos2-ops/musiqa-bot**

Loyihada `render.yaml` tayyor. Render uni **Blueprint** sifatida o'qib,
web service yaratadi.

## 1. Bir bosishda

Quyidagi havolani oching va GitHub bilan kiring:

**https://render.com/deploy?repo=https://github.com/boboqandovilyos2-ops/musiqa-bot**

Render `musiqa-bot` nomli web service yaratishni taklif qiladi.
`BOT_TOKEN` va `ADMIN_IDS` qiymatlarini kiriting va **Apply** bosing.

## 2. Qo'lda

1. [dashboard.render.com](https://dashboard.render.com) → **New** →
   **Blueprint**.
2. GitHub'ga ulangan repo: `boboqandovilyos2-ops/musiqa-bot`.
3. Blueprint nomi: `musiqa-bot`.
4. **Apply**.
5. Sozlamalarda:
   - `BOT_TOKEN` — @BotFather bergan token
   - `ADMIN_IDS` — admin Telegram ID (masalan `1812022847`)
6. **Deploy** tugmasini bosing.

## Sozlamalar

`render.yaml` ichida:

| Sozlama | Qiymat |
|---|---|
| `type` | `web` |
| `plan` | `free` |
| `region` | `frankfurt` |
| `buildCommand` | `pip install -r requirements.txt` |
| `startCommand` | `python bot.py` |
| `healthCheckPath` | `/health` |

`health.py` `$PORT` da kichik HTTP server ochadi. Render shu orqali
xizmat tirikligini tekshiradi.

## Bepul tarif haqida

Render bepul web service 15 daqiqa kiruvchi so'rov bo'lmasa uxlab qoladi.
Botning o'zi har 10 daqiqada `RENDER_EXTERNAL_URL/health` ga ping yuboradi
(`health.keep_alive`), shu bilan uyg'oq turadi.

Cheklovlar:

- **512 MB RAM** — katta videolarni qayta ishlashda yetmasligi mumkin.
- **Disk vaqtinchalik** — `musicbot.db` qayta deployda yangilanadi,
  foydalanuvchilar statistikasi nolga tushishi mumkin.
- Bepul xizmat sekinroq ishga tushadi (cold start).

## 24/7 kafolatlangan variant (pullik)

Agar bepul rejim barqaror bo'lmasa, **Background Worker** ga o'ting:

```yaml
services:
  - type: worker
    name: musiqa-bot-worker
    runtime: python
    plan: 0.5c-512mb   # $7/oy
    region: frankfurt
    buildCommand: pip install -r requirements.txt
    startCommand: python bot.py
    envVars:
      - key: BOT_TOKEN
        sync: false
      - key: ADMIN_IDS
        sync: false
```

Worker uchun `healthCheckPath` va `PORT` kerak emas; `health.py` PORT
bo'lmasa hech narsa qilmaydi.

## Muhim

- Render'da bot ishga tushganda **kompyuterdagi bot to'xtatilgan** bo'lishi
  shart. Aks holda Telegram `Conflict: terminated by other getUpdates`
  xatosini beradi.
- Token va baza repoga tushmaydi: `.gitignore` da `.env`, `*.db`,
  `*.log` bor.
- Deploy loglarini Render dashboard → **Logs** bo'limida ko'rish mumkin.
```

## DEPLOY.md

```markdown
# GitHub va Replit'ga joylashtirish

## GitHub

Repo: **https://github.com/boboqandovilyos2-ops/musiqa-bot**

Kod `main` branchda saqlanadi. Maxfiy fayllar (`.env`, `musicbot.db`,
loglar, `bin/ffmpeg.exe`) repoga qo'shilmaydi — ular `.gitignore` da.

## Replit'ga import qilish

1. [replit.com](https://replit.com) → **Create App** → **Import from GitHub**.
2. `boboqandovilyos2-ops/musiqa-bot` repozitoriysini tanlang.
3. Replit avtomatik `.replit` va `replit.nix` ni o'qiydi.
4. **Tools → Secrets** bo'limiga qo'shing:
   - `BOT_TOKEN` — @BotFather bergan token
   - `ADMIN_IDS` — admin Telegram ID (masalan `1812022847`)
5. **Run** tugmasini bosing — bot long polling rejimida ishlaydi.

> `.env` fayl Replit'ga yuklanmaydi. Replit'da sozlamalar **Secrets**
> orqali beriladi; `config.py` ularni muhit o'zgaruvchilaridan o'qiydi.

## Deploy (24/7 ishlash)

Telegram bot uzluksiz ulanish (long polling) ishlatgani uchun:

1. **Publish** → **Adjust settings**.
2. **Deployment type**: **Reserved VM** (botlar va background ish uchun).
3. Rejim: **Background worker** / port talab qilinmaydi
   (`.replit` da `ignorePorts = true`).
4. **Publish** tugmasini bosing.

Muhim:

- **Autoscale** bot uchun mos emas — u bo'sh vaqtda to'xtab qoladi.
- **Reserved VM** — doimiy ishlaydigan server, oylik to'lov talab qiladi.
- Build buyrug'i `.replit` da:
  `python -m pip install -r requirements.txt`.
- ffmpeg `imageio-ffmpeg` orqali avtomatik olinadi; qo'shimcha ravishda
  `replit.nix` da `pkgs.ffmpeg` ham bor.
- `musicbot.db` SQLite fayli deployment qayta joylashtirilganda yangilanishi
  mumkin. Foydalanuvchilar bazasi doimiy bo'lishi shart bo'lsa, tashqi
  ma'lumotlar bazasiga (PostgreSQL) o'tish kerak.

## Yangilanish

Kod o'zgarganda:

```bash
git add .
git commit -m "Yangilanish"
git push
```

Replit'da **Git** panelidan `Pull` qiling yoki Replni qayta import qiling,
so'ng qayta **Publish** qiling.
```
