# English Game bot — Telegram Mini App

Telegram ichida ishlaydigan ko‘p-ustozli AI ta’lim platformasi.

## Arxitektura
- Telegram Bot: Mini App'ni ochish, xabarnomalar va taklifnomalar.
- Telegram Mini App: mobilga mos oq dizaynli foydalanuvchi interfeysi.
- Flask API: Telegram initData tekshiruvi, rollar, sinflar, testlar va natijalar.
- SQLite (MVP): dastlabki prototip ma'lumotlari. Ishlab chiqarish bosqichida PostgreSQL/Supabase tavsiya qilinadi.
- Gemini API: test savollarini JSON ko‘rinishida yaratish.

## Rollar
- Teacher: profil, sinf, taklifnoma, ommaviy/maxfiy test yaratish.
- Student: faqat ustoz taklifnomasi bilan ro‘yxatdan o‘tish, test ishlash va natijalarni ko‘rish.

## Render environment variables
- BOT_TOKEN
- WEBHOOK_SECRET
- GEMINI_API_KEY
- WEBAPP_URL (Mini App manzili)
- DB_PATH (optional)

Never commit API keys or Telegram tokens.

## Telegram setup
1. BotFather orqali bot uchun Menu Button/Web App URL'ni Render URL'iga sozlang.
2. Telegram webhook URL: `https://YOUR-APP.onrender.com/hook`
3. Telegram Mini App faqat Telegram ichida haqiqiy initData bilan API'ga kira oladi.

## Security
Backend Telegram WebApp initData imzosini tekshiradi. Frontend yuborgan role yoki user ID'ga ishonilmaydi. Student invite code serverda tekshiriladi. Gemini API kaliti faqat server environment'da turadi.

## Current status
Initial Mini App UI and API foundation. Production launch still requires Telegram webhook/bot menu configuration, Gemini key, persistent database, and end-to-end tests.
