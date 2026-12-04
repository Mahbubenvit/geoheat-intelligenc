# Web image: builds the React app and serves it with Caddy, which also proxies /api
# to the API container and obtains HTTPS certificates automatically (Let's Encrypt).
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /app/dist /srv
# The Caddyfile is mounted from deploy/Caddyfile (see docker-compose.prod.yml).
