# Build context is the repo root (see docker-compose.yml).
FROM node:20-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web .
RUN npm run build

FROM python:3.12-slim
WORKDIR /srv
COPY server/ .
RUN pip install --no-cache-dir .
COPY --from=web /web/dist /srv/web
ENV TAP_WEB_DIR=/srv/web
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
