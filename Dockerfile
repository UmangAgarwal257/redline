# Redline's webhook server and worker in one container (`redline run`), for Render's free plan.
FROM python:3.12-slim

# git: the worker fetches each pull request with it
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv

# Don't run as root. The app user owns its folder from the start, so nothing is copied twice.
RUN useradd --create-home --uid 10001 redline && mkdir -p /app/agent && chown redline /app/agent
USER redline
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv-cache
WORKDIR /app/agent

# Dependencies first, so code changes don't reinstall them
COPY --chown=redline agent/pyproject.toml agent/uv.lock agent/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project && rm -rf /tmp/uv-cache
COPY --chown=redline agent/ ./
RUN uv sync --frozen --no-dev && rm -rf /tmp/uv-cache

# Don't keep copies of other people's code on disk
ENV PATH="/app/agent/.venv/bin:$PATH" PYTHONUNBUFFERED=1 REDLINE_CACHE=off

EXPOSE 8000
CMD ["redline", "run"]
