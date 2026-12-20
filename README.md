# 🎧 Musicbot — musiqa aniqlovchi Telegram bot

[![Render'ga joylash](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/boboqandovilyos2-ops/musiqa-bot)
[![Replit'da ochish](https://replit.com/badge/github/boboqandovilyos2-ops/musiqa-bot)](https://replit.com/github/boboqandovilyos2-ops/musiqa-bot)

Bot: **@musicplayeruz_bot**
Admin: `1812022847`

## Kategoriyalar

- 🎵 **Musiqa** — qo'shiq nomi yoki havoladan mp3 yuklaydi; ovozli xabar
  va videodagi qo'shiqni Shazam orqali aniqlaydi.
- 🎬 **Qisqa video** — TikTok, Reels, Shorts, YouTube va boshqa
  saytlardan 1080p gacha yuklaydi.
- 🍿 **Kino** — havoladan **7 GB** gacha yuklaydi. Bot avval kino nomi va
  imkon bo'lsa yuklab olish havolasini beradi, faylni esa fonda yuklaydi.
  Telegram 50 MB dan katta faylni yubora olmagani uchun kattaroq kinolar
  `downloads/` papkaga saqlanadi.

## Nima qiladi?

- ⚡ **Tez javob** — bot har qanday xabar yoki havolaga 1 soniya ichida
  «✅ Qabul qilindi» deb javob beradi, so'ng natijani tayyorlab yuboradi
- ⚡ **Kesh** — avval yuborilgan havola yoki qo'shiq qayta so'ralsa,
  Telegram `file_id` orqali **~0.2 soniyada** qaytariladi (qayta yuklanmaydi)
- 🍿 **Kino uchun tezkor havola** — metadata 3–6 soniyada olinadi; tayyor
  birlashgan havola bo'lsa darhol beriladi, fayl fonda yuklanadi. YouTube'da
  video va audio alohida oqimlarda bo'lgani uchun u yerda havola o'rniga
  manba sahifa beriladi va fayl tayyor bo'lganda yuboriladi.
- 🎬 **Video** yuborsangiz — ichidagi musiqa aniqlanadi
- 🎤 **Ovozli xabar** — ovozdagi qo'shiq topiladi
- 📎 **Audio / video fayl** — fayldagi musiqa aniqlanadi
- 🔗 **Havola** — Instagram, TikTok, YouTube, Facebook, X, VK,
  SoundCloud va boshqa saytlardan media yuklab, musiqa topiladi

Natijada bot yuboradi:

1. Qo'shiq nomi, ijrochisi, muqovasi
2. Shazam / YouTube / Spotify / Apple Music havolalari
3. 30 soniyalik audio parcha
4. Imkoni bo'lsa — to'liq video (1080p gacha)

## Tezlik

- «✅ Qabul qilindi» — odatda **0.2–0.5 soniya** ichida.
- Avval yuborilgan havola yoki qo'shiq — keshdan **~0.2 soniya**.
- Kino nomi va imkon bo'lsa havola — **3–6 soniya**; fayl fonda yuklanadi.
- Birinchi marta musiqa/video yuklash havola va internet tezligiga bog'liq.

## Ishga tushirish

Birinchi marta `setup.bat` ni ishga tushiring — u `.venv` virtual muhitini
yaratib, kerakli kutubxonalarni o'rnatadi. So'ng `.env.example` dan nusxa
olib `.env` deb nomlang va `BOT_TOKEN` ni yozing.

Shundan keyin ish stolidagi **Musicbot Boshqaruv** yorlig'ini ikki marta
bosing (yoki `panel.vbs`, `panel.bat`, `start.bat`). Panel oynasida:

- **Holat va boshqaruv:** ▶ Ishga tushirish, ⏹ To'xtatish, 🔄 Qayta ishga
  tushirish, 🩺 Tekshirish; PID va Health holati ko'rsatiladi
- **Tezkor amallar:** Telegramni ochish, Musiqa rejimi, Yuklamalar papkasi,
  ish stoliga yorliq qo'shish
- **Buyruqlar:** `/start`, `/menu`, `/music`, `/video`, `/movie`, `/stats`,
  `/report`, `/broadcast`, `/id`, `/help` — tugma buyruqni nusxalaydi va
  Telegramni ochadi (Telegram Bot API foydalanuvchi nomidan buyruq yubora olmaydi)
- **Xabar:** qo'shiq nomi yoki havolani nusxalab Telegramni ochish; admin uchun
  `/broadcast matn` tayyorlash
- **Jurnal:** oxirgi 100 qator, jurnal va konsol xatolarini ochish
- **Sozlamalar:** bot, token holati (qiymati ko'rsatilmaydi), adminlar, limitlar,
  yuklamalar papkasi, baza hajmi; `.env` va papkani ochish

Panel oynasini yopish botni to'xtatmaydi — bot fonda ishlashda davom etadi.
Faqat holatni ko'rish uchun: `.venv\Scripts\python.exe control_panel.py --status`.
Yorliqni qayta yaratish: `.venv\Scripts\python.exe control_panel.py --shortcut`.

## Sozlamalar

`.env` fayli:

```
BOT_TOKEN=...
ADMIN_IDS=1812022847
MAX_DOWNLOAD_MB=45
MAX_MEDIA_SECONDS=600
MAX_UPLOAD_MB=45
MAX_MUSIC_MB=300
MAX_VIDEO_MB=800
MAX_MOVIE_MB=7168
REPORT_HOUR=21
DOWNLOAD_DIR=downloads
```

## Cheklovlar

- Telegram botlar 20 MB gacha faylni yuklab oladi (kirish).
- Telegram'ga yuborish amalda **50 MB** gacha (bot API chegarasi);
  loyihada xavfsizlik uchun `MAX_UPLOAD_MB=45`.
- **Kino rejimi 7 GB gacha** yuklaydi. 45 MB dan katta faylni Telegram'ga
  yuborib bo'lmagani uchun u `downloads/` papkaga saqlanadi va vaqtinchalik
  to'g'ridan-to'g'ri havola beriladi.
- Instagram ba'zi videolar uchun login talab qilishi mumkin.
- YouTube va boshqa saytlar o'zgarsa, `yt-dlp` ni yangilang:

```
.venv\Scripts\python.exe -m pip install -U yt-dlp
```

- Musiqa aniqlash **Shazam** orqali (shazamio kutubxonasi).
- To'liq video **yt-dlp** orqali topiladi; ba'zi qo'shiqlar uchun
  rasmiy video topilmasligi mumkin.

## Admin buyruqlari

- `/stats` — statistika va **barcha qidiruv tarixi** (sahifalab)
- `/report` — bugungi kunlik hisobotni darhol yuborish
- `/broadcast <matn>` — barcha foydalanuvchilarga xabar

Kunlik hisobot har kuni `REPORT_HOUR` (standart **21:00**) da adminlarga
avtomatik yuboriladi: so'rovlar, kategoriyalar, top qidiruvlar va faol
foydalanuvchilar.

## GitHub, Render va Replit

- GitHub: **https://github.com/boboqandovilyos2-ops/musiqa-bot**
- Render (tavsiya): **New → Blueprint** → repo tanlang → `BOT_TOKEN`,
  `ADMIN_IDS` kiriting → **Apply**
- Replit: **Create App → Import from GitHub** → repo tanlang →
  Secrets: `BOT_TOKEN`, `ADMIN_IDS` → **Reserved VM**

Batafsil: [`DEPLOY-RENDER.md`](DEPLOY-RENDER.md) va [`DEPLOY.md`](DEPLOY.md)

## Fayllar

- `bot.py` — bot logikasi va kategoriyalar
- `media.py` — ffmpeg, Shazam, yt-dlp yuklash/siqish yordamchilari
- `storage.py` — SQLite (foydalanuvchilar, qidiruv tarixi, hisobotlar)
- `control_panel.py` — Windows boshqaruv paneli (holat, start/stop, buyruqlar, jurnal)
- `test_control_panel.py` — panel uchun avtomatik testlar
- `panel.vbs`, `panel.bat`, `start.bat` — panelni ochish
- `control.pyw` — eski yorliqlar uchun moslik (yangi panelni ochadi)
- `icon.ico` — ilova ikonkasi
- `bin/ffmpeg.exe` — video/audio ishlov berish
