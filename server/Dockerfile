# Build context is the repo root (see docker-compose.yml).
# Web build stage: only its output (web/dist) reaches the final image.
# Node comes from Alpine's own repository (patched with the OS) instead of the node image,
# whose bundled npm ships outdated dependencies such as `tar`.
FROM alpine:3 AS web
RUN apk upgrade --no-cache && apk add --no-cache nodejs npm
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web .
RUN npm run build

FROM python:3.12-alpine
# Pick up Alpine security fixes published after the base image was built.
RUN apk upgrade --no-cache \
    && adduser -S -H -u 10001 tap
WORKDIR /srv
COPY server/ .
RUN pip install --no-cache-dir .
COPY --from=web /web/dist /srv/web
ENV TAP_WEB_DIR=/srv/web
USER tap
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
