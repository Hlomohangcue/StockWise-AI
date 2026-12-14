FROM node:22-alpine AS build

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM nginx:stable-alpine

COPY --from=build /app/dist/ /usr/share/nginx/html/

RUN printf '%s\n' \
    'server {' \
    '    listen 80;' \
    '    server_name _;' \
    '    root /usr/share/nginx/html;' \
    '    index index.html;' \
    '    resolver 127.0.0.11 valid=30s ipv6=off;' \
    '    set $stockwise_api api:8000;' \
    '' \
    '    location /api/ {' \
    '        proxy_pass http://$stockwise_api;' \
    '        proxy_http_version 1.1;' \
    '        proxy_set_header Host $host;' \
    '        proxy_set_header Origin $http_origin;' \
    '        proxy_set_header Cookie $http_cookie;' \
    '        proxy_set_header X-Forwarded-Proto https;' \
    '        proxy_set_header X-Forwarded-For $http_cf_connecting_ip;' \
    '        proxy_set_header X-Real-IP $http_cf_connecting_ip;' \
    '    }' \
    '' \
    '    location = /health {' \
    '        proxy_pass http://$stockwise_api/health;' \
    '        proxy_set_header Host $host;' \
    '        proxy_set_header X-Forwarded-Proto https;' \
    '        proxy_set_header X-Forwarded-For $http_cf_connecting_ip;' \
    '        proxy_set_header X-Real-IP $http_cf_connecting_ip;' \
    '    }' \
    '' \
    '    location / {' \
    '        try_files $uri $uri/ /index.html;' \
    '    }' \
    '}' \
    > /etc/nginx/conf.d/default.conf
