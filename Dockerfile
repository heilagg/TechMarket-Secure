# ---- build stage ----
FROM python:3.12-slim AS build
WORKDIR /src
COPY requirements.txt requirements-prod.txt ./
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt -r requirements-prod.txt

# ---- runtime stage ----
FROM python:3.12-slim

RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    DJANGO_SETTINGS_MODULE=techmarket_project.settings_prod

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
 && mkdir /data && chown app:app /data

WORKDIR /app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/* && rm -rf /wheels
COPY --chown=root:root . /app

RUN DJANGO_SECRET_KEY=build-time-only-key-not-used-at-runtime-0000 DJANGO_ALLOWED_HOSTS=build \
    python manage.py collectstatic --noinput

USER 10001
EXPOSE 8000
CMD ["gunicorn", "techmarket_project.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--worker-tmp-dir", "/dev/shm", "--error-logfile", "-"]
