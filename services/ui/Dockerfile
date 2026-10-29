# Standalone static UI (the hub image already bundles it). Proxies /api and /media to HUB_UPSTREAM.
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npx vite build --outDir /dist

FROM caddy:2-alpine
COPY --from=build /dist /srv
ENV HUB_UPSTREAM=hub:8790
EXPOSE 8080
CMD ["sh", "-c", "printf ':8080 {\\n  handle /api/* {\\n    reverse_proxy {$HUB_UPSTREAM} {\\n      flush_interval -1\\n    }\\n  }\\n  handle /media/* {\\n    reverse_proxy {$HUB_UPSTREAM}\\n  }\\n  handle {\\n    root * /srv\\n    file_server\\n  }\\n}\\n' > /etc/caddy/Caddyfile && caddy run --config /etc/caddy/Caddyfile"]
