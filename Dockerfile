FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    VIDDROP_DATA_DIR=/tmp/viddrop_data \
    DENO_INSTALL=/usr/local \
    PATH="/opt/venv/bin:/usr/local/bin:$PATH"

# System deps: ffmpeg for merging/iOS MP4 + Deno JS runtime for YouTube 2026 EJS
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg \
      curl \
      unzip \
      ca-certificates \
    && curl -fsSL https://deno.land/install.sh | sh \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Non-root UID 1000 (required by Hugging Face Spaces & good security everywhere)
RUN useradd -m -u 1000 appuser \
    && mkdir -p /app /opt/venv /tmp/viddrop_data \
    && chown -R appuser:appuser /app /opt/venv /tmp/viddrop_data

USER appuser
WORKDIR /app

# Create user-writable virtualenv so runtime yt-dlp auto-updates work without root
RUN python -m venv /opt/venv \
    && pip install --no-cache-dir --upgrade pip

COPY --chown=appuser:appuser requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=appuser:appuser app /app/app
COPY --chown=appuser:appuser static /app/static

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT:-7860}/api/health" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
