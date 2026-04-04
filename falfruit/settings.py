"""
Falfruit – Django Settings
All editable site content is managed via Django Admin.
"""
import os
from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(DEBUG=(bool, False))
environ.Env.read_env(BASE_DIR / ".env")

# ── CORE ─────────────────────────────────────────────────────────────────────
SECRET_KEY    = env("SECRET_KEY")                          # Required — no fallback
DEBUG         = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])

# Fail loudly on startup rather than silently rejecting every request
if not DEBUG and not ALLOWED_HOSTS:
    raise RuntimeError(
        "ALLOWED_HOSTS is empty and DEBUG=False. "
        "Set ALLOWED_HOSTS=yourdomain.com in your .env file."
    )

# ── APPS ─────────────────────────────────────────────────────────────────────
INSTALLED_APPS = [
    "core",                               # must be before django.contrib.admin to override admin static
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django_cleanup.apps.CleanupConfig", # automatic media cleanup
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# ── SECURITY ─────────────────────────────────────────────────────────────────
# All security flags are env-driven so they can be toggled per environment
# without changing code. Set them to True in production .env only.
SECURE_SSL_REDIRECT            = env.bool("SECURE_SSL_REDIRECT",            default=False)
SECURE_HSTS_SECONDS            = env.int( "SECURE_HSTS_SECONDS",             default=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS",  default=False)
SECURE_HSTS_PRELOAD            = env.bool("SECURE_HSTS_PRELOAD",             default=False)
SECURE_BROWSER_XSS_FILTER      = env.bool("SECURE_BROWSER_XSS_FILTER",      default=False)
SECURE_CONTENT_TYPE_NOSNIFF    = env.bool("SECURE_CONTENT_TYPE_NOSNIFF",     default=False)
SESSION_COOKIE_SECURE          = env.bool("SESSION_COOKIE_SECURE",           default=False)
CSRF_COOKIE_SECURE             = env.bool("CSRF_COOKIE_SECURE",              default=False)
SECURE_PROXY_SSL_HEADER        = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS                = "DENY"
REFERRER_POLICY                = "strict-origin-when-cross-origin"

ROOT_URLCONF = "falfruit.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site_settings",  # inject global settings
            ],
        },
    },
]

WSGI_APPLICATION = "falfruit.wsgi.application"

# ── DATABASE ─────────────────────────────────────────────────────────────────
DATABASES = {
    "default": env.db(default=f"sqlite:///{BASE_DIR}/db.sqlite3")
}

# ── AUTH ─────────────────────────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ── I18N ─────────────────────────────────────────────────────────────────────
LANGUAGE_CODE = "en-us"
TIME_ZONE     = "Asia/Kathmandu"
USE_I18N      = True
USE_TZ        = True

# ── STATIC & MEDIA ───────────────────────────────────────────────────────────
STATIC_URL  = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# core/static/ is discovered automatically via AppDirectoriesFinder because
# 'core' is in INSTALLED_APPS. STATICFILES_DIRS is intentionally omitted to
# avoid duplicate-file warnings from collectstatic.

if not DEBUG:
    STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

MEDIA_URL  = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── CACHE ─────────────────────────────────────────────────────────────────────
# File-based cache is shared across all Gunicorn workers — required for rate
# limiting to work correctly. LocMemCache (Django default) is per-process so
# rate limits would be 1/workers of the intended threshold.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": BASE_DIR / "cache",
        "TIMEOUT": 3600,
        "OPTIONS": {"MAX_ENTRIES": 5000},
    }
}

# ── AUTH REDIRECTS ────────────────────────────────────────────────────────────
LOGIN_URL          = "/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

# ── DATABASE CONNECTION POOLING ───────────────────────────────────────────────
# Keeps DB connections alive between requests — big win when switching to Postgres
CONN_MAX_AGE = 60  # seconds

# ── LOGGING ───────────────────────────────────────────────────────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": BASE_DIR / "logs" / "falfruit.log",
            "maxBytes": 5 * 1024 * 1024,   # 5 MB
            "backupCount": 3,
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console", "file"],
        "level": "WARNING",
    },
    "loggers": {
        "core": {
            "handlers": ["console", "file"],
            "level": "INFO",
            "propagate": False,
        },
        "django.security": {
            "handlers": ["console", "file"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}
