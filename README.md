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
