FROM nginx:1.27-alpine
RUN apk add --no-cache openssl
COPY default.conf /etc/nginx/conf.d/default.conf
COPY site-common.conf /etc/nginx/site-common.conf
COPY tls.conf /etc/nginx/tls.conf.tpl
COPY 40-enable-tls.sh /docker-entrypoint.d/40-enable-tls.sh
RUN chmod +x /docker-entrypoint.d/40-enable-tls.sh
EXPOSE 80 443
