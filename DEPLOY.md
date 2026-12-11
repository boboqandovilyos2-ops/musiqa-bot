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
