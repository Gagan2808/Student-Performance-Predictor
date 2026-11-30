# Production image for the Student Platform (web app + API + trained model).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production

WORKDIR /app

# pg_dump lets admins create manual PostgreSQL backups from the admin panel.
# (Build with --build-arg INSTALL_PG_CLIENT=0 to skip it.)
ARG INSTALL_PG_CLIENT=1
RUN if [ "$INSTALL_PG_CLIENT" = "1" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends postgresql-client \
      && rm -rf /var/lib/apt/lists/*; \
    fi

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Install the package and bake the trained model into the image (no training at start-up).
RUN pip install --no-deps -e . \
 && python train.py \
 && useradd --create-home --uid 10001 app \
 && mkdir -p logs backups \
 && chown -R app:app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health',timeout=4)"

# --proxy-headers: trust X-Forwarded-* from the hosting platform's HTTPS proxy (real client IPs, https URLs).
CMD ["sh", "-c", "exec uvicorn student_platform.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --workers ${WEB_CONCURRENCY:-1}"]
