# Serverga o'rnatish — https://txtvazifa.uz

## Serverda eski task manager turgan bo'lsa (o'sha papkada yangilash)

```bash
cd /opt/txt_task_manager/task-manager

# 1) Eski tizimni to'xtating — git pull'dan OLDIN (eski compose fayli hali joyida)
docker compose -f docker-compose.prod.yml down

# 2) Yangi kod
git pull

# 3) Sozlamalar. Eski .env boshqa tizimniki — saqlab qo'yib, yangisini oling
cp .env .env.old
cp .env.prod.example .env
grep -E '^(WEB_PORT|WEB_TLS_PORT)=' .env.old     # eski portlar
nano .env                                         # WEB_PORT va WEB_TLS_PORT ni eskisidagidek qo'ying

# 4) Ko'tarish (birinchi build 3-5 daqiqa)
docker compose -f docker-compose.prod.yml up -d --build --remove-orphans
docker compose -f docker-compose.prod.yml ps
curl -s localhost:${WEB_PORT:-80}/healthz        # -> ok
curl -s localhost:${WEB_PORT:-80}/api/health     # -> {"ok":true,...}
```

- `certs/origin.pem` va `certs/origin.key` joyida qoladi (git'ga kirmaydi) — bo'lsa HTTPS o'zi yoqiladi.
- Domen qaysi portga qarab turgan bo'lsa (Cloudflare Origin Rule yoki tashqi nginx), `WEB_PORT` / `WEB_TLS_PORT` o'sha bo'lishi shart.
- Eski tizimning bazasi (`pgdata` volume) o'chirilmaydi, shunchaki ishlatilmay qoladi.

## Toza serverda

```bash
curl -fsSL https://get.docker.com | sh
git clone <REPO> /opt/txtvazifa && cd /opt/txtvazifa
cp .env.prod.example .env && nano .env
mkdir -p certs    # origin.pem + origin.key ni shu yerga qo'ying (HTTPS uchun)
docker compose -f docker-compose.prod.yml up -d --build
```

## Birinchi kirish

1. https://txtvazifa.uz → `.env` dagi `ADMIN_LOGIN` / `ADMIN_PASSWORD` bilan kiring.
2. Chap pastda ismingizni bosing → **Hisobim** → login va parolni almashtiring (standart qiymat repoda turibdi).
3. **Sozlamalar** → Claude API kaliti (va ovoz/xotira uchun OpenAI kaliti).
4. **Xodimlar** → rahbar, keyin bo'lim boshliqlari.

## Kundalik

```bash
docker compose -f docker-compose.prod.yml logs -f api          # loglar
git pull && docker compose -f docker-compose.prod.yml up -d --build   # yangilash

# zaxira nusxa: baza + xotira + fayllar bitta volume'da
docker run --rm -v "$(basename $PWD)_appdata":/data -v "$PWD":/out alpine tar czf /out/backup-$(date +%F).tgz -C /data .
```

Ma'lumot `appdata` volume'ida (`/data`): `app.db` (foydalanuvchi, vazifa, chat, xotira), `sources.db` (integratsiya jadvallari), `uploads/`.
`docker compose down -v` buni O'CHIRADI — `-v` ni ishlatmang.
