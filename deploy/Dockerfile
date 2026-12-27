# syntax=docker/dockerfile:1
#
# Olisar server image — the same unified backend (API + Discord bot + dashboard) the
# desktop app runs, packaged to run headless 24/7 on a small Linux VM (e.g. an Oracle
# Cloud Free Tier ARM instance). Public access is via the bundled Tailscale Funnel
# sidecar (set TAILSCALE_AUTH). Build context is the repo root:
#   docker build -f deploy/Dockerfile -t olisar .
#
# A server moving to a new release pulls the layers it doesn't have, so what rarely changes
# (the Python packages, the Funnel helper) is built to come out byte for byte the same from
# one release to the next: nothing in those layers names the release or the time it was built.
# `COPY --link` keeps them the same when the base image under them moves, too.

# The base of every Python stage. They have to match: one compiles the standard library another
# runs, and Python doesn't check those .pyc files against their source.
ARG PYTHON_IMAGE=python:3.13-slim

# 1) Build the dashboard (served same-origin by FastAPI at "/").
FROM node:20-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
# The code editor and its TypeScript worker are most of the bundle and rarely change. They go
# in a layer of their own; their names carry a hash of their content, so a zeroed time is safe
# (the console's index.html keeps its own, which its ETag is made from).
RUN npm run build \
    && mkdir -p /editor/app/web/dist/assets \
    && find dist/assets \( -name 'ts.worker-*' -o -name 'editor.worker-*' -o -name 'monaco-setup-*' \) -exec mv -t /editor/app/web/dist/assets {} + \
    && find /editor -exec touch -h -d @0 {} +

# 2) Build the Tailscale Funnel sidecar (reuse the existing tsnet Go source).
FROM golang:1.26 AS funnel
WORKDIR /src
COPY desktop/funnel-sidecar/ ./
RUN CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags="-s -w" -o /out/app/olisar-funnel . \
    && find /out -exec touch -h -d @0 {} +

# 3) Resolve Python dependencies into a venv (build-essential is for the quickjs C ext;
#    sqlite-vec / cryptography / lxml ship prebuilt aarch64 wheels).
#    First, the lock without this project's own version in it: a release bumps that and
#    nothing else, and it used to rebuild (and make every server pull) every package.
FROM ${PYTHON_IMAGE} AS lock
WORKDIR /lock
COPY pyproject.toml uv.lock ./
RUN sed -i '0,/^version = .*/s//version = "0"/' pyproject.toml \
    && sed -i '/^name = "discord-olisar"$/{n;s/.*/version = "0"/}' uv.lock

FROM ${PYTHON_IMAGE} AS deps
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY --from=lock /lock/ ./
# Byte-compiled here because the container can't: it runs as a user that can't write to the
# venv, so every start used to compile all of it again, about half of a start's time on one
# core. `unchecked-hash` trusts the .pyc files without comparing times, which are zeroed below.
# quickjs is the one package built from source; the flags keep its build repeatable.
ENV CFLAGS="-g0 -ffile-prefix-map=/root/.cache/uv=/uv" LDFLAGS="-Wl,--build-id=none -s"
RUN uv sync --frozen --all-extras --no-install-project \
    && sed -i '/^uv = /d;/^version_info = /d' .venv/pyvenv.cfg \
    && python -m compileall -q -j 0 --invalidation-mode unchecked-hash .venv/lib \
    && mkdir -p /venv/app && mv .venv /venv/app/ \
    && find /venv -exec touch -h -d @0 {} +
# The standard library too, which the base image ships uncompiled.
RUN cd /usr/local/lib/python3.13 \
    && python -m compileall -q -j 0 --invalidation-mode unchecked-hash -x 'test|idlelib|tkinter|turtledemo|ensurepip|site-packages' . \
    && lib=/stdlib/usr/local/lib/python3.13 && mkdir -p $lib \
    && find . -name __pycache__ -not -path './site-packages/*' -exec cp -r --parents -t $lib {} + \
    && find /stdlib -exec touch -h -d @0 {} +

# 4) Runtime image.
FROM ${PYTHON_IMAGE}
RUN useradd -m -u 10001 olisar
WORKDIR /app
COPY --link --from=deps /venv/ /
COPY --link --from=deps /stdlib/ /
COPY --link --from=funnel /out/ /
COPY --link --from=web /editor/ /
# Source for `python -m olisar.runtime` (run from source — not PyInstaller-frozen here).
COPY olisar/ ./olisar/
COPY api/ ./api/
COPY bot/ ./bot/
COPY scripts/ ./scripts/
COPY pyproject.toml ./
COPY --from=web /web/dist ./web/dist
RUN python -m compileall -q -j 0 --invalidation-mode unchecked-hash olisar api bot scripts
ENV PATH="/app/.venv/bin:$PATH" \
    OLISAR_FUNNEL=/app/olisar-funnel \
    OLISAR_DATA_DIR=/var/lib/olisar \
    OLISAR_HOST=0.0.0.0 \
    OLISAR_PORT=8000 \
    OLISAR_HEADLESS=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1
RUN mkdir -p /var/lib/olisar && chown olisar:olisar /var/lib/olisar
USER olisar
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=3).status==200 else 1)"
CMD ["python", "-m", "olisar.runtime", "--host", "0.0.0.0", "--port", "8000"]
