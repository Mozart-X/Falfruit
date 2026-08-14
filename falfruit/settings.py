"""
Falfruit – Production Django Settings
"""
import os
from pathlib import Path
import environ

# 1. PATH CONFIGURATION
BASE_DIR = Path(__file__).resolve().parent.parent

# 2. ENVIRONMENT LOADING
env = environ.Env(DEBUG=(bool, False))
# Explicitly read .env from root
environ.Env.read_env(os.path.join(BASE_DIR, ".env"))

# 3. CORE SECURITY
SECRET_KEY    = env("SECRET_KEY")
DEBUG         = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["127.0.0.1", "localhost"])

# Protect against accidental production spin-up with missing hosts
if not DEBUG and not ALLOWED_HOSTS:
    raise RuntimeError("ALLOWED_HOSTS is empty and DEBUG=False.")

# 4. APPLICATIONS
INSTALLED_APPS = [
    "core",                               # Custom app
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",      # Static files
    "django.contrib.staticfiles",
    "django_cleanup.apps.CleanupConfig", # Media auto-cleanup
]

# 5. MIDDLEWARE
MIDDLEWARE = [
    "core.middleware.CanonicalHostMiddleware",         # 301-redirect non-canonical hosts (SEO)
    "core.middleware.SelectiveGZipMiddleware",         # gzip everything except /media/
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "core.middleware.SeparateAdminSessionMiddleware",  # must be before SessionMiddleware
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.PublicCacheHeadersMiddleware",    # adds CDN-friendly Cache-Control (SEO)
]

# Canonical host — non-matching hosts get 301-redirected (e.g. www → non-www).
# Leave blank to disable. Set to your primary domain, e.g. "falfruit.com".
CANONICAL_HOST = env("CANONICAL_HOST", default="")

# 6. URLS & WSGI
ROOT_URLCONF     = "falfruit.urls"
WSGI_APPLICATION = "falfruit.wsgi.application"

# 7. TEMPLATES
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site_settings",
            ],
        },
    },
]

# 8. DATABASE
# Default to SQLite at BASE_DIR for ease, but env-driven in production
DATABASES = {
    "default": env.db(default=f"sqlite:///{BASE_DIR}/db.sqlite3")
}
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    DATABASES["default"].setdefault("OPTIONS", {})["timeout"] = 20
else:
    # Postgres/MySQL: reuse connections instead of reconnecting per request
    DATABASES["default"].setdefault("CONN_MAX_AGE", 60)

# 9. PASSWORDS
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# 10. LOCALIZATION
LANGUAGE_CODE = "en-us"
TIME_ZONE     = "Asia/Kathmandu"
USE_I18N      = True
USE_TZ        = True

# 11. STATIC & MEDIA
STATIC_URL  = "/static/"
STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")

if not DEBUG:
    STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

MEDIA_URL  = "/media/"
MEDIA_ROOT = os.path.join(BASE_DIR, "media")

# 12. CACHE
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.path.join(BASE_DIR, "cache"),
        "TIMEOUT": 3600,
        "OPTIONS": {"MAX_ENTRIES": 5000},
    }
}

# 13. SECURITY HEADERS (only active if set in .env)
SECURE_SSL_REDIRECT              = env.bool("SECURE_SSL_REDIRECT",              default=False)
SESSION_COOKIE_SECURE            = env.bool("SESSION_COOKIE_SECURE",            default=False)
CSRF_COOKIE_SECURE               = env.bool("CSRF_COOKIE_SECURE",               default=False)
SECURE_HSTS_SECONDS              = env.int( "SECURE_HSTS_SECONDS",              default=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS   = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS",   default=False)
SECURE_HSTS_PRELOAD              = env.bool("SECURE_HSTS_PRELOAD",              default=False)
SECURE_BROWSER_XSS_FILTER        = env.bool("SECURE_BROWSER_XSS_FILTER",        default=True)
SECURE_CONTENT_TYPE_NOSNIFF      = env.bool("SECURE_CONTENT_TYPE_NOSNIFF",      default=True)
SECURE_PROXY_SSL_HEADER          = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS                  = "DENY"
SECURE_REFERRER_POLICY           = "strict-origin-when-cross-origin"
CSRF_TRUSTED_ORIGINS             = env.list("CSRF_TRUSTED_ORIGINS",             default=[])

# 14. SITE URL
SITE_URL = env("SITE_URL", default="https://falfruit.com")

# 15. LOGIN/LOGOUT
LOGIN_URL           = "/login/"
LOGIN_REDIRECT_URL  = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 16. EMAIL — Gmail SMTP used for both order notifications (from admin) and
# error alerts (below). Reuse the same 16-char Gmail App Password already
# used by the order-notification path. Left blank in local dev.
EMAIL_BACKEND       = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST          = "smtp.gmail.com"
EMAIL_PORT          = 587
EMAIL_USE_TLS       = True
EMAIL_HOST_USER     = env("SMTP_EMAIL",    default="")
EMAIL_HOST_PASSWORD = env("SMTP_PASSWORD", default="")
# Gmail rejects mail whose From does not match the authenticated user, so the
# server / error emails come from the same address.
DEFAULT_FROM_EMAIL  = env("SMTP_EMAIL", default="root@falfruit.local")
SERVER_EMAIL        = env("SMTP_EMAIL", default="root@falfruit.local")

# Developer(s) who should get error alerts when the site 500s. Comma-separated.
ADMINS = [
    ("Falfruit dev", e.strip())
    for e in env("ADMIN_EMAILS", default="").split(",")
    if e.strip()
]

# 17. LOGGING
# With DEBUG=False Django is nearly silent by default — this makes app errors
# and warnings land in stdout/stderr where gunicorn/systemd journal them, and
# also emails any 5xx / uncaught exception to ADMINS when SMTP is configured.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "formatters": {
        "simple": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
        # Email ADMINS when a request handler raises or a view logs at ERROR+.
        # `include_html=True` attaches the full traceback + request debug page.
        # `require_debug_false` prevents emails in local dev (DEBUG=True).
        "mail_admins": {
            "level":       "ERROR",
            "filters":     ["require_debug_false"],
            "class":       "django.utils.log.AdminEmailHandler",
            "include_html": True,
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # 5xx summaries + tracebacks — journal them, and email admins on ERROR.
        "django.request": {
            "handlers": ["console", "mail_admins"],
            "level":    "WARNING",
            "propagate": False,
        },
        # Suppress dev-server request lines from doubling up in prod logs
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
