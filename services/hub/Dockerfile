# Build from the repo root: docker build -f services/hub/Dockerfile .
FROM node:22-alpine AS ui
WORKDIR /src/services/ui
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci
COPY services/ui ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY services/hub/pyproject.toml services/hub/uv.lock ./
RUN uv sync --frozen --no-dev
COPY services/hub ./
COPY --from=ui /src/services/hub/static ./static
ENV HUB_DATA_DIR=/data
VOLUME /data
EXPOSE 8790
CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8790", "--timeout-graceful-shutdown", "2"]
