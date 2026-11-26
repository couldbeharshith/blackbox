FROM ghcr.io/astral-sh/uv:0.10.0 AS uv
FROM python:3.12.14-slim-bookworm AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=build_ca \
    if [ -r /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi \
    && uv sync --locked --no-dev

FROM python:3.12.14-slim-bookworm
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN groupadd --gid 10001 blackbox && useradd --uid 10001 --gid 10001 blackbox \
    && mkdir -p /app/data && chown blackbox:blackbox /app/data
COPY --from=dependencies --chown=10001:10001 /app/.venv /app/.venv
COPY --chown=10001:10001 blackbox ./blackbox
COPY --chown=10001:10001 services ./services
COPY --chown=10001:10001 backend ./backend
USER 10001:10001
ENTRYPOINT ["uvicorn"]
