FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system --gid 10001 bari     && useradd --system --uid 10001 --gid bari --home-dir /nonexistent --shell /usr/sbin/nologin bari

COPY pyproject.toml alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY entrypoint.sh ./entrypoint.sh

RUN python -m pip install --no-cache-dir ".[api,postgres]" \
    && chmod 0555 /app/entrypoint.sh

USER 10001:10001

ENV BARI_PI_HOST=0.0.0.0
ENV BARI_PI_PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["bari-pi-api"]
