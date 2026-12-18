from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramEntityTooLarge
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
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
    DOWNLOAD_DIR,
    LOG_FILE,
    MAX_DOWNLOAD_MB,
    MAX_MEDIA_SECONDS,
    MAX_MOVIE_MB,
    MAX_MUSIC_MB,
    MAX_UPLOAD_MB,
    MAX_VIDEO_MB,
    PID_FILE,
    REPORT_HOUR,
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
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if os.getenv("MUSICBOT_CONTROL") != "1":
        logger.addHandler(_console_handler)

dp = Dispatcher()
START_TS = time.time()
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

MB = 1024 * 1024
UPLOAD_LIMIT = max(1, MAX_UPLOAD_MB) * MB
TELEGRAM_DOWNLOAD_LIMIT = 20 * MB
MOVIE_GB = max(1, round(MAX_MOVIE_MB / 1024))
TEMP_DIR.mkdir(parents=True, exist_ok=True)

URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)

LOCKS = {
    "music": asyncio.Semaphore(3),
    "video": asyncio.Semaphore(2),
    "movie": asyncio.Semaphore(1),
}
USER_MODES: dict[int, str] = {}
BG_TASKS: set[asyncio.Task] = set()


def spawn_background(coro) -> asyncio.Task:
    """Fon vazifasini ushlab turadi (garbage collector o'ldirmasin)."""
    task = asyncio.create_task(coro)
    BG_TASKS.add(task)
    task.add_done_callback(BG_TASKS.discard)
    return task


def media_cache_key(kind: str, value: str) -> str:
    """Bir xil havola/qidiruvni tracking parametrlarsiz bir kalitga keltiradi."""
    raw = (value or "").strip()
    if raw.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw)
        tracking = {
            "si",
            "feature",
            "jplx",
            "igshid",
            "fbclid",
            "gclid",
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_term",
            "utm_content",
        }
        query = [
            (key, val)
            for key, val in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in tracking
        ]
        normalized = urlunsplit(
            (
                parts.scheme.lower(),
                parts.netloc.lower(),
                parts.path.rstrip("/") or "/",
                urlencode(query),
                "",
            )
        )
    else:
        normalized = " ".join(raw.lower().split())
    return f"{kind}:{normalized}"


async def send_cached_audio(message: Message, status: Message, entry: dict, key: str) -> bool:
    """Keshdagi file_id orqali musiqani bir zumda qaytaradi."""
    title = entry.get("title") or "Musiqa"
    try:
        sent = await message.answer_audio(
            audio=entry["file_id"],
            title=title[:64],
            performer=(entry.get("performer") or "")[:64],
            duration=entry.get("duration") or None,
            caption=(
                "⚡ <b>Tezkor javob</b> (avval yuborilgan fayl)\n"
                f"🎵 <b>{safe(title)}</b>"
            ),
        )
    except TelegramBadRequest:
        logger.info("Kesh file_id eskirgan, qayta yuklanadi: %s", key)
        storage.drop_cache(key)
        return False
    try:
        await status.delete()
    except TelegramBadRequest:
        pass
    return bool(sent)


async def send_cached_video(message: Message, status: Message, entry: dict, key: str) -> bool:
    """Keshdagi file_id orqali videoni bir zumda qaytaradi."""
    title = entry.get("title") or "Video"
    try:
        sent = await message.answer_video(
            video=entry["file_id"],
            caption=f"⚡ <b>Tezkor javob</b> (avval yuborilgan fayl)\n🎬 <b>{safe(title)}</b>",
            duration=entry.get("duration") or None,
            supports_streaming=True,
        )
    except TelegramBadRequest:
        logger.info("Kesh file_id eskirgan, qayta yuklanadi: %s", key)
        storage.drop_cache(key)
        return False
    try:
        await status.delete()
    except TelegramBadRequest:
        pass
    return bool(sent)

CATEGORY_INFO = {
    "music": {"icon": "🎵", "title": "Musiqa"},
    "video": {"icon": "🎬", "title": "Qisqa video"},
    "movie": {"icon": "🍿", "title": "Kino"},
}
STATUS_ICON = {"ok": "✅", "fail": "❌", "limit": "⚠️"}


def is_admin(user_id: int | None) -> bool:
    return bool(user_id and user_id in ADMIN_IDS)


def safe(text: str | None) -> str:
    return html.escape((text or "").strip())


def format_duration(seconds: float | int | None) -> str:
    total = max(0, int(seconds or 0))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


def human_size(num: int | float | None) -> str:
    value = float(num or 0)
    if value >= 1024**3:
        return f"{value / 1024**3:.2f} GB"
    if value >= 1024**2:
        return f"{value / 1024**2:.1f} MB"
    if value >= 1024:
        return f"{value / 1024:.0f} KB"
    return f"{value:.0f} B"


def clean_filename(title: str | None, suffix: str, fallback: str = "media") -> str:
    base = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "").strip()
    base = re.sub(r"\s+", " ", base)[:80].strip(" .")
    if not base:
        base = fallback
    if not suffix:
        suffix = ""
    return base + suffix


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{path.stem}-{int(time.time())}{path.suffix}")


def get_mode(user_id: int | None) -> str:
    return USER_MODES.get(user_id or 0, "music")


def record(
    user,
    category: str,
    query: str,
    status: str,
    size: int = 0,
) -> None:
    try:
        storage.add_history(
            user.id if user else 0,
            user.username if user else None,
            user.first_name if user else None,
            category,
            query,
            status,
            size,
        )
    except Exception:
        logger.exception("Tarixni saqlashda xato")


async def edit_status(status: Message, text: str, keyboard=None) -> None:
    try:
        await status.edit_text(
            text, reply_markup=keyboard, link_preview_options=NO_PREVIEW
        )
    except TelegramBadRequest:
        pass
    except Exception:
        logger.debug("Statusni tahrirlab bo'lmadi", exc_info=True)


def progress_callback(status: Message, label: str, interval: float = 5.0):
    state = {"last": 0.0}

    async def callback(downloaded, total, speed, eta) -> None:
        now = time.monotonic()
        if now - state["last"] < interval:
            return
        state["last"] = now
        parts = [label]
        if downloaded and total:
            parts.append(f"{downloaded * 100 / total:.0f}%")
        if speed:
            parts.append(f"{human_size(speed)}/s")
        if eta:
            parts.append(f"⏳ {format_duration(eta)} qoldi")
        await edit_status(status, "⬇️ " + " · ".join(parts))

    return callback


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


def welcome_text(name: str) -> str:
    return (
        "<b>🎧 Musicbot</b> — @musicplayeruz_bot\n\n"
        f"Assalomu alaykum, <b>{safe(name) or 'do‘stim'}</b>! 👋\n\n"
        "Men <b>musiqa</b>, <b>qisqa video</b> va <b>kino</b> yuklab beraman.\n"
        "Menga <b>1000+ sayt</b> havolalari mos keladi: YouTube, Instagram, "
        "TikTok, Facebook, X, VK, SoundCloud va boshqalar.\n\n"
        "Kerakli kategoriyani tanlang 👇"
    )


def category_text(mode: str) -> str:
    if mode == "video":
        return (
            "🎬 <b>Qisqa video</b> rejimi tanlandi\n\n"
            "TikTok, Reels, Shorts, YouTube va boshqa havolalarni yuboring — "
            "1080p gacha tez yuklab, yuboraman.\n\n"
            f"📦 Limit: <b>{MAX_VIDEO_MB} MB</b> · ⏱ 20 daqiqagacha\n"
            "💡 Havolani yozib yuboring yoki pastdagi menyudan qayta tanlang."
        )
    if mode == "movie":
        return (
            "🍿 <b>Kino</b> rejimi tanlandi\n\n"
            "Kino havolasini yuboring — <b>{gb} GB</b> gacha yuklab olaman.\n\n"
            "⚠️ Telegram bot API 50 MB dan katta faylni yubora olmaydi. "
            "Kattaroq kinolar noutbukingizdagi <code>downloads</code> papkaga "
            "saqlanadi va to'g'ridan-to'g'ri havola beriladi."
        ).format(gb=MOVIE_GB)
    return (
        "🎵 <b>Musiqa</b> rejimi tanlandi\n\n"
        "• Qo'shiq nomini yozing — YouTube'dan topib, mp3 qilib beraman\n"
        "• Yoki havola yuboring: YouTube, Instagram, TikTok, SoundCloud...\n"
        "• Ovozli xabar yoki video yuborsangiz — ichidagi qo'shiqni aniqlayman\n\n"
        f"📦 Limit: <b>{MAX_MUSIC_MB} MB</b> · ⚡ Tez yuklash yoqilgan"
    )


def main_keyboard(admin: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🎵 Musiqa", callback_data="cat:music"),
            InlineKeyboardButton(text="🎬 Qisqa video", callback_data="cat:video"),
        ],
        [
            InlineKeyboardButton(
                text=f"🍿 Kino ({MOVIE_GB} GB gacha)", callback_data="cat:movie"
            )
        ],
    ]
    bottom = [InlineKeyboardButton(text="ℹ️ Yordam", callback_data="help")]
    if admin:
        bottom.append(InlineKeyboardButton(text="📊 Statistika", callback_data="stats:1"))
    rows.append(bottom)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Kategoriyalar", callback_data="menu")]
        ]
    )


def help_text(admin: bool) -> str:
    text = (
        "<b>ℹ️ Yordam</b>\n\n"
        "⚡ Har qanday xabar yoki havolaga bot avval «✅ Qabul qilindi» deb "
        "darhol javob beradi, so'ng natijani tayyorlab yuboradi.\n"
        "⚡ Kino uchun nom va imkon bo'lsa havola darhol beriladi, fayl fonda "
        "yuklanadi. Takroriy havolalar keshdan ~0.2 soniyada qaytadi.\n\n"
        "<b>Kategoriyalar:</b>\n"
        "🎵 <b>Musiqa</b> — nom yoki havola bo'yicha mp3 yuklaydi; "
        "ovoz/videodagi qo'shiqni aniqlaydi.\n"
        "🎬 <b>Qisqa video</b> — TikTok, Reels, Shorts, YouTube havolalaridan "
        "1080p gacha yuklaydi.\n"
        f"🍿 <b>Kino</b> — {MOVIE_GB} GB gacha yuklaydi; katta faylni "
        "noutbukka saqlaydi.\n\n"
        "<b>Buyruqlar:</b>\n"
        "/start — menyu\n"
        "/music — musiqa rejimi\n"
        "/video — qisqa video rejimi\n"
        "/movie — kino rejimi\n"
        "/id — mening ID'im\n"
    )
    if admin:
        text += (
            "\n<b>Admin:</b>\n"
            "/stats — statistika va qidiruv tarixi\n"
            "/report — bugungi hisobot\n"
            "/broadcast &lt;matn&gt; — hammaga xabar\n"
        )
    text += (
        "\n<b>Cheklovlar:</b>\n"
        "• Telegram'dan qabul qilish: 20 MB gacha\n"
        f"• Telegram'ga yuborish: {MAX_UPLOAD_MB} MB gacha\n"
        "• Juda katta kinolar kompyuterga saqlanadi."
    )
    return text


async def track_user(handler, event: Message, data):
    user = event.from_user
    if user:
        try:
            storage.upsert_user(user.id, user.username, user.first_name)
        except Exception:
            logger.exception("Foydalanuvchini saqlashda xato")
    return await handler(event, data)


dp.message.middleware(track_user)


# ---------------------------------------------------------------------------
# Kategoriya va menyu
# ---------------------------------------------------------------------------


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    USER_MODES.setdefault(user.id, "music")
    await message.answer(
        welcome_text(user.first_name),
        reply_markup=main_keyboard(is_admin(user.id)),
    )


@dp.message(Command("menu"))
async def cmd_menu(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    await message.answer(
        welcome_text(user.first_name),
        reply_markup=main_keyboard(is_admin(user.id)),
    )


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    user = message.from_user
    await message.answer(
        help_text(is_admin(user.id if user else None)),
        reply_markup=main_keyboard(is_admin(user.id if user else None)),
    )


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


async def set_mode(message: Message, mode: str) -> None:
    user = message.from_user
    if user:
        USER_MODES[user.id] = mode
    info = CATEGORY_INFO[mode]
    await message.answer(
        category_text(mode), reply_markup=main_keyboard(is_admin(user.id if user else None))
    )
    logger.info("%s rejimini tanladi", info["title"])


@dp.message(Command("music"))
async def cmd_music(message: Message) -> None:
    await set_mode(message, "music")


@dp.message(Command("video"))
async def cmd_video(message: Message) -> None:
    await set_mode(message, "video")


@dp.message(Command("movie"))
async def cmd_movie(message: Message) -> None:
    await set_mode(message, "movie")


@dp.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    user = callback.from_user
    await callback.message.edit_text(
        welcome_text(user.first_name),
        reply_markup=main_keyboard(is_admin(user.id)),
    )
    await callback.answer()


@dp.callback_query(F.data == "help")
async def cb_help(callback: CallbackQuery) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await callback.message.edit_text(
        help_text(is_admin(callback.from_user.id)),
        reply_markup=back_keyboard(),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def cb_category(callback: CallbackQuery) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    mode = (callback.data or "").split(":", 1)[-1]
    if mode not in CATEGORY_INFO:
        await callback.answer("Noma'lum kategoriya", show_alert=True)
        return
    USER_MODES[callback.from_user.id] = mode
    await callback.message.edit_text(
        category_text(mode),
        reply_markup=back_keyboard(),
    )
    await callback.answer(f"{CATEGORY_INFO[mode]['icon']} {CATEGORY_INFO[mode]['title']} tanlandi")


# ---------------------------------------------------------------------------
# Statistika va hisobot
# ---------------------------------------------------------------------------


def render_stats(page: int = 1) -> tuple[str, InlineKeyboardMarkup]:
    today = datetime.now().date().isoformat()
    stats = storage.summary(today)
    total_history = storage.count_history()
    users = storage.count_users()
    rows, page, pages, history_total = storage.history_page(page, 10)

    lines = [
        "📊 <b>Statistika</b>",
        "",
        f"👥 Foydalanuvchilar: <b>{users}</b>",
        f"🔎 Jami so'rovlar: <b>{total_history}</b>",
        f"📅 Bugun: <b>{stats['total']}</b> · ✅ {stats['ok']} · ❌ {stats['fail']}",
        "🎵 {m} · 🎬 {v} · 🍿 {k}".format(
            m=stats["categories"].get("music", 0),
            v=stats["categories"].get("video", 0),
            k=stats["categories"].get("movie", 0),
        ),
        f"⏱ Ish vaqti: <b>{format_duration(time.time() - START_TS)}</b>",
        f"📦 Kino limiti: <b>{MOVIE_GB} GB</b> · Yuborish: "
        f"<b>{MAX_UPLOAD_MB} MB</b>",
        "",
        f"🕓 <b>Qidiruv tarixi</b> — {page}/{pages} sahifa "
        f"({history_total} ta yozuv)",
    ]

    if not rows:
        lines.append("Hozircha qidiruvlar yo'q.")
    for row in rows:
        created = (row.get("created_at") or "")
        time_part = created[11:16] if len(created) >= 16 else "--:--"
        icon = CATEGORY_INFO.get(row.get("category", ""), {}).get("icon", "•")
        state = STATUS_ICON.get(row.get("status", ""), "•")
        username = row.get("username")
        person = f"@{safe(username)}" if username else safe(row.get("first_name")) or "-"
        raw_query = str(row.get("query") or "")
        if len(raw_query) > 44:
            raw_query = raw_query[:43] + "…"
        query = safe(raw_query) or "-"
        size = row.get("file_size") or 0
        size_part = f" · {human_size(size)}" if size else ""
        lines.append(
            f"<code>{time_part}</code> {icon} {state} {person} — "
            f"<i>{query}</i>{size_part}"
        )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                *(
                    [InlineKeyboardButton(
                        text="⬅️ Oldingi", callback_data=f"stats:{page - 1}"
                    )]
                    if page > 1
                    else []
                ),
                InlineKeyboardButton(text=f"{page}/{pages}", callback_data="stats:noop"),
                *(
                    [InlineKeyboardButton(
                        text="Keyingi ➡️", callback_data=f"stats:{page + 1}"
                    )]
                    if page < pages
                    else []
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Yangilash", callback_data=f"stats:{page}"
                )
            ],
        ]
    )
    return "\n".join(lines), keyboard


@dp.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    user = message.from_user
    if not is_admin(user.id if user else None):
        await message.reply("⛔ Bu buyruq faqat admin uchun.")
        return
    text, keyboard = render_stats(1)
    await message.answer(text, reply_markup=keyboard, link_preview_options=NO_PREVIEW)


@dp.callback_query(F.data.startswith("stats:"))
async def cb_stats(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("⛔ Faqat admin uchun", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    raw = (callback.data or "").split(":", 1)[-1]
    if raw == "noop":
        await callback.answer()
        return
    try:
        page = int(raw)
    except ValueError:
        page = 1
    text, keyboard = render_stats(page)
    try:
        await callback.message.edit_text(
            text, reply_markup=keyboard, link_preview_options=NO_PREVIEW
        )
    except TelegramBadRequest:
        pass
    await callback.answer()


def render_daily_report(data: dict) -> str:
    day = data.get("day") or datetime.now().date().isoformat()
    try:
        pretty = datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        pretty = day
    categories = data.get("categories") or {}
    lines = [
        f"📊 <b>Kunlik hisobot</b> · {pretty}",
        "",
        f"👥 Foydalanuvchilar: <b>{storage.count_users()}</b> "
        f"(yangi: {data.get('new_users', 0)})",
        f"🔎 So'rovlar: <b>{data.get('total', 0)}</b> · "
        f"✅ {data.get('ok', 0)} · ❌ {data.get('fail', 0)}",
        f"🎵 Musiqa: {categories.get('music', 0)} · "
        f"🎬 Video: {categories.get('video', 0)} · "
        f"🍿 Kino: {categories.get('movie', 0)}",
    ]

    queries = data.get("top_queries") or []
    if queries:
        lines += ["", "🔝 <b>Eng ko'p qidirilgan</b>"]
        for index, row in enumerate(queries, 1):
            raw_query = str(row.get("query") or "")
            if len(raw_query) > 50:
                raw_query = raw_query[:49] + "…"
            query = safe(raw_query)
            lines.append(f"{index}. <i>{query}</i> — {row.get('c', 0)} marta")

    users = data.get("top_users") or []
    if users:
        lines += ["", "🏆 <b>Faol foydalanuvchilar</b>"]
        for index, row in enumerate(users, 1):
            username = row.get("username")
            name = f"@{safe(username)}" if username else safe(row.get("first_name")) or "-"
            lines.append(f"{index}. {name} — {row.get('c', 0)} so'rov")

    if not data.get("total"):
        lines += ["", "Bugun hali so'rovlar bo'lmadi. 🌙"]
    return "\n".join(lines)


async def send_daily_report(bot: Bot, force: bool = False) -> int:
    today = datetime.now().date().isoformat()
    if not force and storage.is_report_sent(today):
        return 0
    data = storage.daily_report(today)
    text = render_daily_report(data)
    sent = 0
    for admin in sorted(ADMIN_IDS):
        try:
            await bot.send_message(admin, text, link_preview_options=NO_PREVIEW)
            sent += 1
        except Exception:
            logger.exception("Kunlik hisobot yuborilmadi: %s", admin)
    if sent and not force:
        storage.mark_report_sent(today)
    return sent


async def daily_report_loop(bot: Bot) -> None:
    await asyncio.sleep(20)
    while True:
        try:
            now = datetime.now()
            if now.hour >= REPORT_HOUR and ADMIN_IDS:
                await send_daily_report(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Kunlik hisobot tsiklida xato")
        await asyncio.sleep(300)


@dp.message(Command("report"))
async def cmd_report(message: Message) -> None:
    user = message.from_user
    if not is_admin(user.id if user else None):
        await message.reply("⛔ Bu buyruq faqat admin uchun.")
        return
    if not isinstance(message.bot, Bot):
        return
    sent = await send_daily_report(message.bot, force=True)
    await message.reply(f"✅ Hisobot yuborildi: {sent} ta admin.")


@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message) -> None:
    user = message.from_user
    if not is_admin(user.id if user else None):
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


# ---------------------------------------------------------------------------
# Shazam orqali aniqlash
# ---------------------------------------------------------------------------


async def download_preview(bot: Bot, url: str, target: Path) -> Path | None:
    try:
        timeout = aiohttp.ClientTimeout(total=45)
        session = await bot.session.create_session()
        async with session.get(url, timeout=timeout) as response:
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

    status = await message.answer("✅ Qabul qilindi! 🎬 To'liq versiya qidirilmoqda…")
    query = f"{track.get('subtitle') or ''} {track.get('title') or ''}".strip()
    video_dir = temp_dir / "video"
    video_result = await media.download_media(
        query, video_dir, mode="video", search=True, timeout=300
    )

    if video_result and video_result.path.exists():
        size = video_result.path.stat().st_size
        if size <= UPLOAD_LIMIT:
            try:
                await message.answer_video(
                    video=FSInputFile(
                        video_result.path,
                        filename=clean_filename(title, ".mp4", "music-video"),
                    ),
                    caption=f"🎬 <b>{title}</b> — {artist}",
                    duration=video_result.duration or None,
                    supports_streaming=True,
                )
            except TelegramEntityTooLarge:
                await edit_status(
                    status,
                    "⚠️ To'liq video Telegram yuklash chegarasidan katta.",
                )
                return
            except TelegramBadRequest:
                logger.warning("Video yuborilmadi", exc_info=True)
                await edit_status(
                    status,
                    "⚠️ To'liq videoni yuborib bo'lmadi, lekin qo'shiq aniqlandi.",
                )
                return
            await edit_status(status, "✅ Tayyor! Yuqoridagi natijalarni ko'ring.")
            return

    await edit_status(
        status,
        "🔎 Qo'shiq aniqlandi, lekin to'liq videoni topib bo'lmadi.\n"
        "Yuqoridagi havolalar orqali tinglashingiz mumkin.",
    )


async def analyze_media(
    bot: Bot,
    message: Message,
    source: Path,
    status: Message,
    temp_dir: Path,
    source_url: str | None = None,
) -> bool:
    audio_path = temp_dir / "audio.wav"
    await edit_status(status, "🎧 Ovoz ajratilmoqda…")

    if not await media.extract_audio(source, audio_path):
        await edit_status(
            status,
            "❌ Bu fayldan ovoz ajratib bo'lmadi. Boshqa video yuborib ko'ring.",
        )
        return False

    await edit_status(status, "🔎 Musiqa aniqlanmoqda…")
    track = await media.recognize(audio_path)
    if not track:
        await edit_status(
            status,
            "😔 Musiqa aniqlanmadi.\n\n"
            "Video/ovozda qo'shiq aniq eshitilishiga ishonch hosil qiling "
            "yoki boshqa parcha yuboring.",
        )
        return False

    try:
        await status.delete()
    except TelegramBadRequest:
        pass

    await send_result(bot, message, track, temp_dir, source_url=source_url)
    return True


async def handle_telegram_file(
    bot: Bot,
    message: Message,
    file_obj,
    kind: str,
    source_url: str | None = None,
) -> None:
    user = message.from_user
    file_size = getattr(file_obj, "file_size", None) or 0
    if file_size and file_size > TELEGRAM_DOWNLOAD_LIMIT:
        await message.reply(
            f"⚠️ Fayl juda katta ({human_size(file_size)}). "
            f"Telegram bot {TELEGRAM_DOWNLOAD_LIMIT // MB} MB gacha "
            "faylni yuklab olish imkonini beradi."
        )
        record(user, "music", "telegram fayl", "limit", file_size)
        return

    suffix = ".ogg" if kind == "voice" else ".mp4"
    if kind == "audio":
        suffix = ".mp3"
    elif kind == "video_note":
        suffix = ".mp4"

    temp_dir = Path(tempfile.mkdtemp(prefix="musicbot-", dir=str(TEMP_DIR)))
    state = {"status": "fail", "size": int(file_size or 0)}
    try:
        status = await message.reply("✅ Qabul qilindi! 📥 Media yuklanmoqda…")
        source = temp_dir / f"source{suffix}"
        try:
            await bot.download(file_obj, destination=source)
        except Exception:
            logger.exception("Telegram faylini yuklab bo'lmadi")
            await edit_status(
                status, "❌ Faylni yuklab bo'lmadi. Qayta urinib ko'ring."
            )
            return

        if not source.exists() or source.stat().st_size == 0:
            await edit_status(status, "❌ Bo'sh fayl yuborildi.")
            return

        state["size"] = source.stat().st_size
        found = await analyze_media(
            bot, message, source, status, temp_dir, source_url=source_url
        )
        state["status"] = "ok" if found else "fail"
    finally:
        record(user, "music", "telegram media", state["status"], state["size"])
        await media.close_quietly(temp_dir)


# ---------------------------------------------------------------------------
# Havolalar va kategoriyalar bo'yicha yuklash
# ---------------------------------------------------------------------------


async def fetch_thumbnail(bot: Bot, url: str | None, target: Path) -> Path | None:
    """Muqova rasmini yuklab, Telegram talabidagi JPEG faylga aylantiradi."""
    if not url or not url.startswith("http"):
        return None
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        session = await bot.session.create_session()
        async with session.get(url, timeout=timeout) as response:
            if response.status != 200:
                return None
            data = await response.read()
        if not data or len(data) > 4_000_000:
            return None
        target.write_bytes(data)
        return await media.prepare_cover(
            target, target.with_name(target.stem + "_ready.jpg")
        )
    except Exception:
        logger.warning("Muqova yuklanmadi", exc_info=True)
        return None


async def music_from_query(
    message: Message, query: str, *, search: bool, label: str
) -> None:
    user = message.from_user
    temp_dir = Path(tempfile.mkdtemp(prefix="music-", dir=str(TEMP_DIR)))
    state = {"status": "fail", "size": 0}
    lock = LOCKS["music"]
    # "Qabul qilindi" darhol — navbat kutmasdan 1 soniya ichida yuboriladi.
    status = await message.reply(label)

    try:
        key = media_cache_key("music", query)
        cached = storage.get_cache(key)
        if cached and await send_cached_audio(message, status, cached, key):
            state["status"] = "ok"
            state["size"] = int(cached.get("file_size") or 0)
            return

        queued = lock.locked()
        if queued:
            await edit_status(
                status,
                f"{label}\n⏳ Navbatga qo'shildim — oldingi yuklash tugashi bilan boshlayman.",
            )
        async with lock:
            if queued:
                await edit_status(status, label)
            result = await media.download_media(
                query,
                temp_dir,
                mode="music",
                search=search,
                on_progress=progress_callback(status, "🎵 Yuklanmoqda"),
            )
            if not result or not result.path.exists():
                await edit_status(
                    status,
                    "❌ Musiqa yuklab bo'lmadi.\n\n"
                    "Havola to'g'riligini tekshiring yoki boshqa sayt/havola bilan "
                    "urinib ko'ring.",
                )
                return

            path = result.path
            size = path.stat().st_size
            state["size"] = size
            if size > UPLOAD_LIMIT:
                await edit_status(status, "🗜 Musiqa siqilmoqda…")
                compressed = await media.compress_audio(
                    path, temp_dir / "small.mp3", UPLOAD_LIMIT
                )
                if not compressed:
                    await edit_status(
                        status,
                        f"⚠️ Fayl {human_size(size)} — Telegram chegarasi "
                        f"{human_size(UPLOAD_LIMIT)}. Uni siqib bo'lmadi.",
                    )
                    state["status"] = "limit"
                    return
                path = compressed

            await edit_status(status, "📤 Yuborilmoqda…")
            title = result.title or Path(query).stem or "Musiqa"
            caption = f"🎵 <b>{safe(title)}</b>"
            if result.uploader:
                caption += f"\n👤 {safe(result.uploader)}"
            if result.duration:
                caption += f"\n⏱ {format_duration(result.duration)}"
            keyboard = None
            if result.webpage_url.startswith("http"):
                caption += f'\n🔗 <a href="{html.escape(result.webpage_url, quote=True)}">Manba</a>'
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="🔗 Manba", url=result.webpage_url
                            )
                        ]
                    ]
                )

            filename = clean_filename(title, path.suffix, "music")
            audio_file = FSInputFile(path, filename=filename)
            thumbnail = await fetch_thumbnail(
                message.bot, result.thumbnail, temp_dir / "cover.jpg"
            )
            thumbnail_file = FSInputFile(thumbnail) if thumbnail else None
            try:
                sent = await message.answer_audio(
                    audio=audio_file,
                    title=(result.title or "Musiqa")[:64],
                    performer=(result.uploader or "")[:64],
                    duration=result.duration or None,
                    caption=caption,
                    reply_markup=keyboard,
                    thumbnail=thumbnail_file,
                )
            except TelegramBadRequest:
                logger.warning("Audio muqova bilan yuborilmadi, muqovasiz qayta urinish")
                sent = await message.answer_audio(
                    audio=FSInputFile(path, filename=filename),
                    title=(result.title or "Musiqa")[:64],
                    performer=(result.uploader or "")[:64],
                    duration=result.duration or None,
                    caption=caption,
                    reply_markup=keyboard,
                )

            if sent and sent.audio:
                storage.put_cache(
                    key,
                    "music",
                    sent.audio.file_id,
                    title=result.title or "Musiqa",
                    performer=result.uploader or "",
                    duration=result.duration or 0,
                    file_size=size,
                )

            state["status"] = "ok"
            try:
                await status.delete()
            except TelegramBadRequest:
                pass
    finally:
        record(user, "music", query, state["status"], state["size"])
        await media.close_quietly(temp_dir)


async def video_from_link(message: Message, url: str) -> None:
    user = message.from_user
    temp_dir = Path(tempfile.mkdtemp(prefix="video-", dir=str(TEMP_DIR)))
    state = {"status": "fail", "size": 0}
    lock = LOCKS["video"]
    # "Qabul qilindi" darhol — navbat kutmasdan 1 soniya ichida yuboriladi.
    status = await message.reply("✅ Qabul qilindi! 🎬 Video yuklanmoqda…")

    try:
        key = media_cache_key("video", url)
        cached = storage.get_cache(key)
        if cached and await send_cached_video(message, status, cached, key):
            state["status"] = "ok"
            state["size"] = int(cached.get("file_size") or 0)
            return

        queued = lock.locked()
        if queued:
            await edit_status(
                status,
                "✅ Qabul qilindi!\n⏳ Navbatga qo'shildim — tez orada boshlayman.",
            )
        async with lock:
            if queued:
                await edit_status(status, "✅ Qabul qilindi! 🎬 Video yuklanmoqda…")
            result = await media.download_media(
                url,
                temp_dir,
                mode="video",
                on_progress=progress_callback(status, "🎬 Yuklanmoqda"),
            )
            if not result or not result.path.exists():
                await edit_status(
                    status,
                    "❌ Videoni yuklab bo'lmadi.\n\n"
                    "Havola ochiq (private emas) ekaniga ishonch hosil qiling.",
                )
                return

            path = result.path
            size = path.stat().st_size
            state["size"] = size
            if size > UPLOAD_LIMIT:
                await edit_status(
                    status,
                    f"🗜 Video siqilmoqda… ({human_size(size)} → "
                    f"{human_size(UPLOAD_LIMIT)})",
                )
                compressed = await media.compress_video(
                    path, temp_dir / "small.mp4", UPLOAD_LIMIT, result.duration
                )
                if not compressed:
                    await edit_status(
                        status,
                        f"⚠️ Video {human_size(size)} — Telegram chegarasi "
                        f"{human_size(UPLOAD_LIMIT)}. Siqib bo'lmadi, "
                        "qisqaroq video yuboring.",
                    )
                    state["status"] = "limit"
                    return
                path = compressed

            await edit_status(status, "📤 Yuborilmoqda…")
            thumbnail = await media.make_thumbnail(path, temp_dir / "thumb.jpg")
            caption = f"🎬 <b>{safe(result.title) or 'Qisqa video'}</b>"
            if result.uploader:
                caption += f"\n👤 {safe(result.uploader)}"
            if result.duration:
                caption += f"\n⏱ {format_duration(result.duration)}"
            caption += f"\n📦 {human_size(path.stat().st_size)}"

            sent = await message.answer_video(
                video=FSInputFile(
                    path,
                    filename=clean_filename(result.title, ".mp4", "video"),
                ),
                caption=caption,
                duration=result.duration or None,
                supports_streaming=True,
                thumbnail=FSInputFile(thumbnail) if thumbnail else None,
            )
            if sent and sent.video:
                storage.put_cache(
                    key,
                    "video",
                    sent.video.file_id,
                    title=result.title or "Video",
                    duration=result.duration or 0,
                    file_size=size,
                )
            state["status"] = "ok"
            try:
                await status.delete()
            except TelegramBadRequest:
                pass
    finally:
        record(user, "video", url, state["status"], state["size"])
        await media.close_quietly(temp_dir)


def movie_fast_text(probe: media.ProbeResult) -> str:
    title = safe(probe.title) or "Kino"
    has_link = probe.direct_url.startswith("http") and len(probe.direct_url) <= 2000
    lines = [f"🍿 <b>{title}</b>"]
    meta: list[str] = []
    if probe.duration:
        meta.append(f"⏱ {format_duration(probe.duration)}")
    if probe.filesize:
        meta.append(f"📦 {human_size(probe.filesize)}")
    if meta:
        lines.append(" · ".join(meta))
    if probe.uploader:
        lines.append(f"👤 {safe(probe.uploader)}")
    lines += [
        "",
        "⚡ <b>Havola darhol tayyor.</b>" if has_link else "⚡ <b>Ma'lumot darhol tayyor.</b>",
        "📥 Fayl fonda yuklanmoqda — tayyor bo'lganda alohida xabar yuboraman.",
    ]
    if has_link:
        lines.append("ℹ️ Havola bir necha soat amal qiladi.")
    else:
        lines.append("ℹ️ Manba sahifa tugmasi orqali ochishingiz mumkin.")
    return "\n".join(lines)


def movie_fast_keyboard(probe: media.ProbeResult) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    url = (probe.direct_url or "").strip()
    if url.startswith("http") and len(url) <= 2000:
        rows.append([InlineKeyboardButton(text="⬇️ Yuklab olish", url=url)])
    if probe.webpage_url.startswith("http"):
        rows.append(
            [InlineKeyboardButton(text="🔗 Manba sahifa", url=probe.webpage_url)]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def background_movie_download(
    bot: Bot,
    chat_id: int,
    url: str,
    probe: media.ProbeResult,
    status: Message,
) -> None:
    """Havola yuborilgandan keyin faylni fonda yuklab, tayyor bo'lsa xabar beradi."""
    temp_dir = Path(tempfile.mkdtemp(prefix="movie-bg-", dir=str(TEMP_DIR)))
    title = probe.title or "Kino"
    try:
        free = shutil.disk_usage(TEMP_DIR).free
        need = (MAX_MOVIE_MB + 1024) * MB
        if free < need:
            await edit_status(
                status,
                f"⚡ Havola tayyor, lekin diskda joy kam (bo'sh {human_size(free)}). "
                "Faylni saqlab bo'lmadi.",
            )
            return
        lock = LOCKS["movie"]
        if lock.locked():
            await edit_status(
                status,
                "⏳ Havola tayyor. Fayl navbatda — oldingi yuklash tugagach boshlayman.",
            )
        async with lock:
            await edit_status(
                status,
                "📥 Fonda yuklanmoqda… Havola yuqorida allaqachon ishlaydi.",
            )
            result = await media.download_media(
                url,
                temp_dir,
                mode="movie",
                on_progress=progress_callback(status, "📥 Fonda yuklanmoqda", 15.0),
            )
            if not result or not result.path.exists():
                await edit_status(
                    status,
                    "⚠️ Faylni fonda yuklab bo'lmadi. "
                    "Yuqoridagi havoladan foydalanishingiz mumkin.",
                )
                return

            path = result.path
            size = path.stat().st_size
            if size <= UPLOAD_LIMIT:
                try:
                    thumbnail = await media.make_thumbnail(
                        path, temp_dir / "thumb.jpg"
                    )
                    sent = await bot.send_video(
                        chat_id,
                        FSInputFile(
                            path,
                            filename=clean_filename(title, ".mp4", "movie"),
                        ),
                        caption=(
                            f"✅ <b>{safe(title)}</b> fonda yuklandi.\n"
                            f"📦 {human_size(size)}"
                        ),
                        duration=result.duration or None,
                        supports_streaming=True,
                        thumbnail=FSInputFile(thumbnail) if thumbnail else None,
                    )
                    if sent and sent.video:
                        storage.put_cache(
                            media_cache_key("movie", url),
                            "video",
                            sent.video.file_id,
                            title=title,
                            duration=result.duration or 0,
                            file_size=size,
                        )
                    await edit_status(status, "✅ Tayyor! Video yuqorida yuborildi.")
                    return
                except (TelegramEntityTooLarge, TelegramBadRequest):
                    logger.warning(
                        "Fonda yuklangan kinoni yuborib bo'lmadi", exc_info=True
                    )

            DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
            destination = unique_path(
                DOWNLOAD_DIR / clean_filename(title, path.suffix, "kino")
            )
            await asyncio.to_thread(shutil.move, str(path), str(destination))
            size = destination.stat().st_size

            caption = f"✅ <b>{safe(title)}</b> fonda yuklandi.\n📦 {human_size(size)}"
            if result.duration:
                caption += f" · ⏱ {format_duration(result.duration)}"
            caption += (
                "\n\n💾 Noutbukingizga saqlandi:\n"
                f"<code>{html.escape(str(destination))}</code>"
            )
            keyboard = None
            if probe.direct_url.startswith("http") and len(probe.direct_url) <= 2000:
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="⬇️ To'g'ridan-to'g'ri havola",
                                url=probe.direct_url,
                            )
                        ]
                    ]
                )
            await bot.send_message(
                chat_id,
                caption,
                reply_markup=keyboard,
                link_preview_options=NO_PREVIEW,
            )
            await edit_status(status, "✅ Fonda yuklandi va noutbukka saqlandi.")
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Fonda kino yuklashda xato")
        await edit_status(
            status, "⚠️ Fonda yuklashda xato. Yuqoridagi havola ishlaydi."
        )
    finally:
        await media.close_quietly(temp_dir)


async def movie_from_link(message: Message, url: str) -> None:
    user = message.from_user
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    need = (MAX_MOVIE_MB + 1024) * MB

    temp_dir = Path(tempfile.mkdtemp(prefix="movie-", dir=str(TEMP_DIR)))
    state = {"status": "fail", "size": 0}
    lock = LOCKS["movie"]
    # "Qabul qilindi" darhol — navbat kutmasdan 1 soniya ichida yuboriladi.
    status = await message.reply(
        "✅ Qabul qilindi! 🍿 Kino tekshirilmoqda…"
    )

    try:
        key = media_cache_key("movie", url)
        cached = storage.get_cache(key)
        if cached and await send_cached_video(message, status, cached, key):
            state["status"] = "ok"
            state["size"] = int(cached.get("file_size") or 0)
            return

        # Tezkor probe: to'liq yuklamasdan nomi va to'g'ridan-to'g'ri havolani oladi.
        free = shutil.disk_usage(TEMP_DIR).free
        probe = await media.probe_direct(url, timeout=30)
        if probe:
            if probe.filesize > MAX_MOVIE_MB * MB:
                await message.answer(
                    f"⚠️ Bu fayl {human_size(probe.filesize)} — "
                    f"{MOVIE_GB} GB limitdan katta.\n"
                    "Kichikroq versiyasini yuboring."
                )
                state["status"] = "limit"
                state["size"] = probe.filesize
                return
            if (
                probe.direct_url.startswith("http")
                or probe.filesize > UPLOAD_LIMIT
                or (probe.filesize <= 0 and probe.duration >= 900)
            ):
                await message.answer(
                    movie_fast_text(probe),
                    reply_markup=movie_fast_keyboard(probe),
                    link_preview_options=NO_PREVIEW,
                )
                state["status"] = "ok"
                state["size"] = probe.filesize
                if free >= need:
                    await edit_status(
                        status,
                        "⚡ Havola tayyor. Fayl fonda yuklanmoqda…"
                        if probe.direct_url.startswith("http")
                        else "⚡ Ma'lumot tayyor. Fayl fonda yuklanmoqda…",
                    )
                    spawn_background(
                        background_movie_download(
                            message.bot, message.chat.id, url, probe, status
                        )
                    )
                else:
                    await edit_status(
                        status,
                        "⚡ Havola tayyor.\n"
                        if probe.direct_url.startswith("http")
                        else "⚡ Ma'lumot tayyor.\n"
                        f"💾 Diskda joy kam (bo'sh {human_size(free)}) — "
                        "faylni fonda yuklamadim.",
                    )
                return

        if free < need:
            await edit_status(
                status,
                f"💾 Diskda yetarli joy yo'q: bo'sh {human_size(free)}, "
                f"kerak kamida {human_size(need)}.\n"
                "Joy bo'shatib, qayta urinib ko'ring.",
            )
            return

        queued = lock.locked()
        if queued:
            await edit_status(
                status,
                "✅ Qabul qilindi!\n"
                "⏳ Hozir boshqa kino yuklanmoqda. Navbatga qo'shildim — "
                "u tugashi bilan boshlayman.",
            )
        async with lock:
            if queued:
                await edit_status(
                    status,
                    f"✅ Qabul qilindi! 🍿 Kino yuklanmoqda… (limit {MOVIE_GB} GB)\n"
                    "Bu biroz vaqt olishi mumkin.",
                )
            result = await media.download_media(
                url,
                temp_dir,
                mode="movie",
                on_progress=progress_callback(status, "🍿 Yuklanmoqda", 6.0),
            )
            if not result or not result.path.exists():
                await edit_status(
                    status,
                    "❌ Kinoni yuklab bo'lmadi.\n\n"
                    "Havola ochiq ekaniga va fayl 7 GB dan kichikligiga "
                    "ishonch hosil qiling.",
                )
                return

            path = result.path
            size = path.stat().st_size
            state["size"] = size
            title = result.title or (probe.title if probe else "") or "Kino"

            if size <= UPLOAD_LIMIT:
                await edit_status(status, "📤 Yuborilmoqda…")
                thumbnail = await media.make_thumbnail(path, temp_dir / "thumb.jpg")
                sent = await message.answer_video(
                    video=FSInputFile(
                        path, filename=clean_filename(title, ".mp4", "movie")
                    ),
                    caption=f"🍿 <b>{safe(title)}</b>\n📦 {human_size(size)}",
                    duration=result.duration or None,
                    supports_streaming=True,
                    thumbnail=FSInputFile(thumbnail) if thumbnail else None,
                )
                if sent and sent.video:
                    storage.put_cache(
                        key,
                        "video",
                        sent.video.file_id,
                        title=title,
                        duration=result.duration or 0,
                        file_size=size,
                    )
                state["status"] = "ok"
                try:
                    await status.delete()
                except TelegramBadRequest:
                    pass
                return

            DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
            destination = unique_path(
                DOWNLOAD_DIR / clean_filename(title, path.suffix, "kino")
            )
            await asyncio.to_thread(shutil.move, str(path), str(destination))
            state["size"] = destination.stat().st_size

            await edit_status(status, "🔗 Havola tayyorlanmoqda…")
            direct = (
                probe.direct_url
                if probe and probe.direct_url.startswith("http")
                else await media.get_direct_url(url)
            )

            caption = (
                f"🍿 <b>{safe(title)}</b>\n"
                f"📦 {human_size(state['size'])}"
            )
            if result.duration:
                caption += f" · ⏱ {format_duration(result.duration)}"
            if result.uploader:
                caption += f"\n👤 {safe(result.uploader)}"
            caption += (
                "\n\n💾 Kino noutbukingizga saqlandi:\n"
                f"<code>{html.escape(str(destination))}</code>\n\n"
                "⚠️ Telegram bot API 50 MB dan katta faylni yubora olmaydi. "
                "Shu sababli fayl to'liq yuklandi va kompyuteringizda saqlandi."
            )
            keyboard = None
            if direct:
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="⬇️ To'g'ridan-to'g'ri havola", url=direct
                            )
                        ]
                    ]
                )
                caption += (
                    "\n\n🔗 Yuqoridagi tugma — vaqtinchalik yuklab olish havolasi "
                    "(bir necha soatda tugashi mumkin)."
                )

            await message.answer(
                caption, reply_markup=keyboard, link_preview_options=NO_PREVIEW
            )
            state["status"] = "ok"
            try:
                await status.delete()
            except TelegramBadRequest:
                pass
    finally:
        record(user, "movie", url, state["status"], state["size"])
        await media.close_quietly(temp_dir)


async def handle_link(message: Message, url: str) -> None:
    mode = get_mode(message.from_user.id if message.from_user else None)
    if mode == "video":
        await video_from_link(message, url)
    elif mode == "movie":
        await movie_from_link(message, url)
    else:
        await music_from_query(
            message, url, search=False, label="✅ Qabul qilindi! 🎵 Musiqa yuklanmoqda…"
        )


# ---------------------------------------------------------------------------
# Telegram media handlerlari
# ---------------------------------------------------------------------------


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


@dp.message(F.text)
async def on_text(message: Message) -> None:
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return
    user_id = message.from_user.id if message.from_user else None
    mode = get_mode(user_id)
    match = URL_RE.search(text)

    if match:
        await handle_link(message, match.group(0))
        return

    if mode == "music":
        await music_from_query(
            message,
            text,
            search=True,
            label="✅ Qabul qilindi! 🔎 Qo'shiq qidirilmoqda…",
        )
        return

    if mode == "video":
        await message.reply(
            "✅ Qabul qilindi!\n\n"
            "🎬 Qisqa video uchun havola yuboring.\n"
            "Masalan: TikTok, Instagram Reels, YouTube Shorts havolasi."
        )
    else:
        await message.reply(
            "✅ Qabul qilindi!\n\n"
            "🍿 Kino uchun havola yuboring.\n"
            "Fayl 7 GB gacha yuklanadi, kattasi noutbukka saqlanadi."
        )


@dp.message(F.photo | F.sticker | F.animation | F.contact | F.location)
async def on_other_content(message: Message) -> None:
    """Rasm/stiker kabi kontentga ham 1 soniyada javob beradi."""
    await message.reply(
        "✅ Qabul qilindi!\n\n"
        "🎵 Qo'shiq nomini yozing yoki havola yuboring — musiqa topaman.\n"
        "🎬 Qisqa video uchun TikTok/Reels/Shorts havolasini yuboring.\n"
        "🍿 Kino uchun havola yuboring — 7 GB gacha yuklayman.\n"
        "🎤 Ovozli xabar yoki video yuborsangiz — ichidagi qo'shiqni aniqlayman."
    )


@dp.message()
async def on_anything_else(message: Message) -> None:
    """Qolgan barcha xabarlarga ham darhol javob beradi."""
    await message.reply(
        "✅ Qabul qilindi!\n\n"
        "Menga havola, qo'shiq nomi, ovozli xabar yoki video yuboring — "
        "natijani tayyorlab beraman."
    )


# ---------------------------------------------------------------------------
# Ishga tushirish
# ---------------------------------------------------------------------------


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi: musicbot/.env faylini tekshiring.")

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    storage.init()

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    health_runner = None
    keepalive_task: asyncio.Task | None = None
    report_task: asyncio.Task | None = None

    try:
        me = await bot.get_me()
        await bot.delete_webhook(drop_pending_updates=True)
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Boshlash"),
                BotCommand(command="menu", description="Kategoriyalar menyusi"),
                BotCommand(command="music", description="🎵 Musiqa rejimi"),
                BotCommand(command="video", description="🎬 Qisqa video rejimi"),
                BotCommand(command="movie", description="🍿 Kino rejimi"),
                BotCommand(command="stats", description="📊 Statistika"),
                BotCommand(command="help", description="Yordam"),
                BotCommand(command="id", description="Mening ID'im"),
            ]
        )
        logger.info(
            "Musicbot ishga tushdi: @%s (%s) · kino limiti %s GB",
            me.username,
            me.full_name,
            MOVIE_GB,
        )

        health_runner = await health.start_health_server()
        if os.getenv("RENDER_EXTERNAL_URL"):
            keepalive_task = asyncio.create_task(health.keep_alive())

        report_task = asyncio.create_task(daily_report_loop(bot))

        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        try:
            await dp.start_polling(bot)
        finally:
            PID_FILE.unlink(missing_ok=True)
    finally:
        if report_task is not None:
            report_task.cancel()
            try:
                await report_task
            except asyncio.CancelledError:
                pass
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
