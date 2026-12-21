#!/bin/sh
# nginx:alpine ishga tushishda /docker-entrypoint.d/ dagi skriptlarni o'zi bajaradi.
# HTTPS doim yoqiladi:
#   - certs/origin.pem + certs/origin.key bo'lsa — o'shalar ishlatiladi;
#   - bo'lmasa — sertifikat o'zi yaratiladi (self-signed). Cloudflare «Full» rejimida buni qabul qiladi.
set -e
CRT=/etc/nginx/certs/origin.pem
KEY=/etc/nginx/certs/origin.key
if [ ! -s "$CRT" ] || [ ! -s "$KEY" ]; then
  mkdir -p /etc/nginx/autocert
  CRT=/etc/nginx/autocert/origin.pem
  KEY=/etc/nginx/autocert/origin.key
  if [ ! -s "$CRT" ]; then
    openssl req -x509 -nodes -newkey rsa:2048 -days 3650 -subj "/CN=txtvazifa.uz" \
      -addext "subjectAltName=DNS:txtvazifa.uz,DNS:www.txtvazifa.uz" -keyout "$KEY" -out "$CRT" 2>/dev/null
  fi
  echo "TLS: sertifikat avtomatik yaratildi (self-signed)"
else
  echo "TLS: certs/origin.pem ishlatilmoqda"
fi
sed -e "s#/etc/nginx/certs/origin.pem#$CRT#" -e "s#/etc/nginx/certs/origin.key#$KEY#" /etc/nginx/tls.conf.tpl > /etc/nginx/conf.d/tls.conf
