# The node normally runs directly on the laptop (launchd), because it drives the local tmux
# session. This image is for CI and packaging; to use it, mount the tmux socket and the
# transcript folder, e.g. -v /tmp/tmux-501:/tmp/tmux-501 -v ~/.claude/projects:/projects:ro
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends tmux ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev
EXPOSE 8791
CMD ["uv", "run", "--no-dev", "agent-hub-node"]
