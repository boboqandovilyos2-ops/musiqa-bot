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
