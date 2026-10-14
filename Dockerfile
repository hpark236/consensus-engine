# Hosted engine (Railway): the engine server plus the built web UI on one origin.
# Secrets (OPENROUTER_API_KEY, ENGINE_PASSWORD) come from the host's environment, never the image.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY config ./config
COPY questions ./questions
COPY --from=web /web/dist ./web/dist
# Mount a persistent volume at /data: forecasts, trades and bankrolls live there.
ENV ENGINE_DB=/data/consensus.sqlite PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "consensus-engine serve --host 0.0.0.0 --port ${PORT:-8000}"]
