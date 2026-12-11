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
