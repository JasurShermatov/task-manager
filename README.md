# TXT Vazifa — AI task manager

Rahbar chatda topshiriq beradi → AI uni bo'lim boshlig'iga vazifa qilib yuboradi → bo'lim boshlig'i javob beradi →
AI javob to'liqligini tekshiradi → rahbar oynasida **qizil** (javob bermadi) / **sariq** (to'liq emas) / **yashil** (bajarildi).
Har kimda o'z AI chati bor: ulangan ma'lumotlar (Google Sheets, API, fayllar), vazifalar, xotira va internet asosida javob beradi.

## Tuzilma

| Papka | Nima |
|---|---|
| `backend/` | FastAPI · SQLite (WAL) · Claude API (tool use) · xotira (vektor + to'liq matn qidiruv) |
| `frontend/` | Next.js (App Router, JS) — bitta sahifali interfeys |
| `deploy/nginx/` | Production proxy: `/api` → backend, qolgani → Next.js, HTTPS (`certs/`) |

Rollar: **admin** (xodimlar, kalitlar, sozlamalar) · **boss** (nazorat, chat, hamma bo'lim ma'lumoti) · **head** (bo'lim boshlig'i: vazifalar, o'z AI chati, o'z bo'limi integratsiyalari).

## Mahalliy ishga tushirish

```bash
cp .env.example .env

# backend  -> http://localhost:8000
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && python run.py

# frontend -> http://localhost:3000   (boshqa terminalda)
cd frontend && npm install && npm run dev
```

Yoki Docker bilan: `docker compose up -d --build` → http://localhost:3000

Kirish: `.env` dagi `ADMIN_LOGIN` / `ADMIN_PASSWORD`. Kirgach chap pastdagi ismingizni bosib («Hisobim») login va parolni almashtiring.
Keyin: **Xodimlar** → rahbar va bo'lim boshliqlarini qo'shing → **Sozlamalar** → Claude API kalitini kiriting.

Sinov (AI'siz, soxta model bilan): `cd backend && python tests/test_flow.py`
Demo ma'lumot (rahbar + 10 bo'lim, namunaviy vazifalar; parollar `1234`): `cd backend && python -m app.seed_demo`

## Qanday ishlaydi

- **Vazifa ajratish.** Rahbar xabari Claude'ga boradi; bo'lim boshlig'iga ism/bo'lim bilan murojaat bo'lsa `create_task` chaqiriladi. Ismsiz savolga AI o'zi javob beradi.
- **Muddat.** Faqat ish vaqtida sanaladi (Sozlamalar: 09:00–18:00, Du–Sh). Qisqa savol — 6 ish soati, kattaroq ish — kun oxirigacha, rahbar aytgan bo'lsa — o'sha.
- **Nazorat.** Muddat o'tsa vazifa «javob bermadi» bo'ladi va rahbar chatiga xabar tushadi (har 30 soniyada tekshiriladi, takror xabar bermaydi). Bu oddiy taymer — AI emas.
- **Javob tekshiruvi.** Xodim javobini Claude vazifa matniga solishtiradi: to'liq / to'liq emas + izoh. Yakuniy so'z rahbarda (qabul qilish / qaytarish).
- **Chatdan topshirish.** Bo'lim boshlig'i javobini (fayl/rasm bilan) o'z AI chatiga yoki guruhga yozsa, AI uni tegishli ochiq vazifaga topshiriq qilib qabul qiladi, tekshiradi va natijani rahbarga yetkazadi. «Vazifalarim» dagi kartochka orqali ham topshirsa bo'ladi.
- **Guruhlar.** Rahbar guruh yaratadi, nom beradi va «A'zolar» orqali bo'lim boshliqlarini qo'shadi (bir nechta guruh bo'lishi mumkin). Bo'lim boshliqlari faqat guruh ichida o'zaro yozisha oladi (shaxsiy yozishma yo'q). Rahbar guruhda ism bilan murojaat qilsa — vazifa bo'lib ketadi. Administrator guruhlarda va boshqalarning ro'yxatlarida ko'rinmaydi.
- **Kunlik hisobot.** Har kuni 22:00 da (Sozlamalar'da o'zgaradi) rahbar chatiga tushadi: bugun nechta vazifa berildi, nechta javob keldi, kim bajarmadi — bo'limlar kesimida. Raqamlar kod bilan hisoblanadi, AI faqat xulosa yozadi. «Kunlik hisobot» tugmasi bilan istalgan payt olinadi.
- **Ma'lumot.** Har manba `sources.db` ga jadval bo'lib tushadi; AI raqamlarni faqat-o'qish SQL bilan hisoblaydi. Bo'lim boshlig'i faqat o'z bo'limi jadvallarini ko'radi — bu SQLite authorizer bilan majburlanadi, promptga ishonilmaydi.
- **Xotira.** (1) suhbat tarixi, (2) AI o'zi yozib qo'yadigan faktlar, (3) hamma narsa — hujjat bo'laklari, suhbatlar, vazifalar va javoblar — bitta indeksda; har savolda vektor + to'liq matn qidiruvi (RRF) bilan tegishli bo'laklar topilib modelga beriladi. Embedding: OpenAI (kalit bo'lsa) / Ollama / kalitsiz zaxira. Admin → **Xotira** bo'limida nazorat: nima indekslangan, AI nimani eslab qolgan, qidiruvni sinash.
- **Miya provayderi.** Admin → Sozlamalar'da tanlanadi: OpenAI (`gpt-6.3-astra`) yoki Claude. OpenAI tanlansa bitta kalit hammasiga yetadi: miya, ovoz→matn va xotira embedding'i. Internet qidiruv hozircha faqat Claude bilan ishlaydi.
- **ERP ulanishi.** Integratsiyalar → Manba ulash → ERP: manzil + faqat-o'qish foydalanuvchisining login/paroli. Tizim ERP'ning `openapi.json` tavsifini o'qiydi, o'zi login qiladi (token eskirsa qayta kiradi), tanlangan ro'yxatlarni sahifalab to'liq tortadi; muntazam (Sozlamalar: daqiqalarda) va AI savol berayotgan paytda yangilaydi. Parol bazada shifrlangan (`data/secret.key` yoki `SECRET_KEY`). Faqat GET — ERP'da hech narsa o'zgarmaydi.

## Cheklovlar (hozircha yo'q)

Telegram bildirishnoma · Uysot uchun maxsus konnektor (API manzili bo'lsa «API» turi orqali ulanadi) · takrorlanuvchi vazifalar ·
API turidagi manba tokenini shifrlash (ERP paroli shifrlangan) · Google Sheets faqat «havolasi bor har kim ko'ra oladi» rejimida.
