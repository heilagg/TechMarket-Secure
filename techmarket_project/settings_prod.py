"""Production runtime settings.

Imports the project's normal settings and overrides only what must differ at runtime,
so it never conflicts with changes the team makes to settings.py.
Use: DJANGO_SETTINGS_MODULE=techmarket_project.settings_prod

Everything environment-specific comes from environment variables. The app refuses to
start without a real SECRET_KEY and an explicit list of allowed hosts.
"""
import os
import tempfile

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F401,F403
from .settings import BASE_DIR, MIDDLEWARE as _BASE_MIDDLEWARE  # noqa: F401


def _bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def _list(name):
    return [x.strip() for x in os.environ.get(name, '').split(',') if x.strip()]


# --- Secrets and core ---------------------------------------------------------
# Production settings never enable Django's debug pages.
DEBUG = False

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if len(SECRET_KEY) < 32 or SECRET_KEY.startswith('django-insecure'):
    raise ImproperlyConfigured('DJANGO_SECRET_KEY must be set (32+ characters, not a django-insecure key)')

ALLOWED_HOSTS = _list('DJANGO_ALLOWED_HOSTS')
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured('DJANGO_ALLOWED_HOSTS must list the allowed host names')
CSRF_TRUSTED_ORIGINS = _list('DJANGO_CSRF_TRUSTED_ORIGINS')

# --- Database path (lets the container keep everything else read-only) ---------
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ.get('DJANGO_DB_PATH', str(BASE_DIR / 'db.sqlite3')),
    }
}

# --- Static files and middleware ----------------------------------------------
STATIC_ROOT = BASE_DIR / 'staticfiles'
WHITENOISE_ALLOW_ALL_ORIGINS = False

_mw = [m for m in _BASE_MIDDLEWARE if m != 'whitenoise.middleware.WhiteNoiseMiddleware']
_security_at = _mw.index('django.middleware.security.SecurityMiddleware')
_mw.insert(_security_at + 1, 'whitenoise.middleware.WhiteNoiseMiddleware')
_mw.insert(0, 'techmarket_project.middleware.AuditMiddleware')
MIDDLEWARE = _mw

# --- HTTPS, cookies, headers ---------------------------------------------------
# DJANGO_HTTPS=true when TLS is terminated in front of the app (always in production).
DJANGO_HTTPS = _bool('DJANGO_HTTPS', True)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if DJANGO_HTTPS else None
SECURE_SSL_REDIRECT = DJANGO_HTTPS
SESSION_COOKIE_SECURE = DJANGO_HTTPS
CSRF_COOKIE_SECURE = DJANGO_HTTPS
SECURE_HSTS_SECONDS = 31536000 if DJANGO_HTTPS else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = DJANGO_HTTPS
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

# --- CORS: explicit allowlist only ----------------------------------------------
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = _list('DJANGO_CORS_ALLOWED_ORIGINS') or _list('CORS_ALLOWED_ORIGINS')
CORS_ALLOW_CREDENTIALS = True

# --- Rate limiting (kept in a cache shared by all gunicorn workers) --------------
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': os.environ.get('DJANGO_CACHE_DIR', os.path.join(tempfile.gettempdir(), 'django_cache')),
    }
}
_rf = dict(globals().get('REST_FRAMEWORK', {}))
_rf['DEFAULT_THROTTLE_CLASSES'] = [
    'rest_framework.throttling.AnonRateThrottle',
    'rest_framework.throttling.UserRateThrottle',
]
_rf['DEFAULT_THROTTLE_RATES'] = {
    'anon': os.environ.get('DJANGO_THROTTLE_ANON', '30/min'),
    'user': os.environ.get('DJANGO_THROTTLE_USER', '300/min'),
    'login': os.environ.get('DJANGO_THROTTLE_LOGIN', '5/min'),  # used by the login view throttle
}
REST_FRAMEWORK = _rf

# --- Structured logging to stdout (collected by the container runtime) -----------
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'json': {'()': 'techmarket_project.jsonlog.JsonFormatter'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'json'}},
    'root': {'handlers': ['console'], 'level': 'INFO'},
    'loggers': {
        'audit': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'django.request': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.security': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
    },
}

CSRF_COOKIE_HTTPONLY = True
