# Dashboard demo: the built web app and `tb dashboard serve` over the committed results/.
# Needs no Ollama, OpenSearch or datasets. Images pinned by tag and index digest
# (docs/notes/container_hardening.md, docs/notes/dashboard.md). Runs as uid 1000.
ARG NODE_IMAGE=node:24.11.0-trixie-slim@sha256:a7dc5312b263c86d88b02f0665f0f4516292e3490601d3def196f6d4b8aa3f06
ARG UV_IMAGE=astral/uv:0.13.8-python3.12-trixie-slim@sha256:ee8a8854267a3bd09ac0364420803fb74a069068b5fb279a2cf1df664f7273db

FROM ${NODE_IMAGE} AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM ${UV_IMAGE}
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_FROZEN=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 --shell /usr/sbin/nologin demo
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-cache
COPY config ./config
COPY results ./results
COPY --from=web /web/dist ./web/dist
USER demo
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=12 CMD ["/opt/venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["/opt/venv/bin/python", "-m", "triagebench", "dashboard", "serve", "--results", "results", "--static", "web/dist", "--container"]
