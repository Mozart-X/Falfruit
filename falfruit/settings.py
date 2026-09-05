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
CSRF_FAILURE_VIEW                = "core.views.csrf_failure_view"

# 14. SITE URL
# Absolute origin used for links that LEAVE the app: the "View in admin" link
# in order-notification emails, canonical tags, OG urls. A stale hardcoded
# default here silently pointed every order email at the wrong domain, and the
# pages themselves kept working so nobody noticed. Derive it from the host the
# site actually answers on unless .env says otherwise.
def _default_site_url():
    for host in ALLOWED_HOSTS:
        h = (host or "").strip().lstrip("*.")
        if h and h not in ("localhost", "127.0.0.1", "0.0.0.0", "testserver"):
            return f"https://{h}"
    return "http://127.0.0.1:8000"

SITE_URL = env("SITE_URL", default=_default_site_url())

# Owner accounts: hidden from the admin user lists and impossible to edit,
# demote, or delete from the admin UI — including by another superuser.
# Ownership is DB-driven (UserProfile.is_god) — tick/untick in the admin. This
# env list is only a permanent floor for accounts that must stay owners even if
# the DB flag is cleared; it defaults to EMPTY so no username is silently made a
# locked owner. Set it in .env only if you want a name that can never be
# un-godded from the UI, e.g. PROTECTED_SUPERUSERS=god
PROTECTED_SUPERUSERS = env.list("PROTECTED_SUPERUSERS", default=[])

# 15. LOGIN/LOGOUT
LOGIN_URL           = "/login/"
LOGIN_REDIRECT_URL  = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 16. LOGGING
# With DEBUG=False Django is nearly silent by default — this makes app errors
# and warnings land in stdout/stderr where gunicorn/systemd journal them.
#
# Errors (ERROR+) are also captured by core.error_capture.DBErrorHandler which
# stores them in the ErrorLog table (visible in admin -> ENGAGE -> Error Logs)
# and emails the recipients configured in Site Settings. Config lives in the
# database, not here — so credentials never touch .env or git.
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
        "db_error": {
            "level":   "ERROR",
            "filters": ["require_debug_false"],
            "class":   "core.error_capture.DBErrorHandler",
        },
    },
    # Root: everything at INFO+ goes to console; ERROR+ also lands in the DB.
    "root": {"handlers": ["console", "db_error"], "level": "INFO"},
    "loggers": {
        "django.request": {"level": "WARNING", "propagate": True},
        "django.server":  {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
