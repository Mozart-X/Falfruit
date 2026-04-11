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
    "jazzmin",                             # Modern admin theme — must be before django.contrib.admin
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
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "core.middleware.SeparateAdminSessionMiddleware",  # must be before SessionMiddleware
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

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
REFERRER_POLICY                  = "strict-origin-when-cross-origin"
CSRF_TRUSTED_ORIGINS             = env.list("CSRF_TRUSTED_ORIGINS",             default=[])

# 14. LOGIN/LOGOUT
LOGIN_URL           = "/login/"
LOGIN_REDIRECT_URL  = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── JAZZMIN — Modern admin theme ──────────────────────────────────────────────
JAZZMIN_SETTINGS = {
    "site_title":        "Falfruit",
    "site_header":       "Falfruit",
    "site_brand":        "🍎 Falfruit",
    "welcome_sign":      "Welcome to Falfruit Management",
    "copyright":         "Falfruit",
    "site_logo":         None,
    "site_logo_classes": "img-circle",
    "site_icon":         None,
    "search_model":      ["core.Product", "core.Order"],

    # Sidebar navigation — icons from Font Awesome 5
    "topmenu_links": [
        {"name": "Store", "url": "/"},
        {"model": "core.Order"},
    ],
    "usermenu_links": [],

    "show_sidebar":          True,
    "navigation_expanded":   True,
    "hide_apps":             [],
    "hide_models":           [],

    "icons": {
        "auth":                        "fas fa-users-cog",
        "auth.user":                   "fas fa-user",
        "auth.group":                  "fas fa-users",
        "core.sitesettings":           "fas fa-sliders-h",
        "core.herophoto":              "fas fa-image",
        "core.herovideo":              "fas fa-film",
        "core.product":                "fas fa-box-open",
        "core.category":               "fas fa-tag",
        "core.pricingextra":           "fas fa-plus-circle",
        "core.order":                  "fas fa-receipt",
        "core.promocode":              "fas fa-ticket-alt",
        "core.branch":                 "fas fa-store",
        "core.howstep":                "fas fa-list-ol",
        "core.testimonial":            "fas fa-star",
        "core.feedbacksubmission":     "fas fa-comment-dots",
        "core.aboutpage":              "fas fa-info-circle",
        "core.deliveryinfo":           "fas fa-truck",
        "core.policypage":             "fas fa-file-alt",
        "core.footerlink":             "fas fa-link",
        "core.faqitem":                "fas fa-question-circle",
        "core.passwordresetrequest":   "fas fa-key",
        "core.vacancypage":            "fas fa-briefcase",
        "core.vacancylisting":         "fas fa-briefcase",
        "core.contactmessage":         "fas fa-envelope",
        "core.userprofile":            "fas fa-id-card",
        "core.wishlistitem":           "fas fa-heart",
        "core.deliveryzone":           "fas fa-map-marker-alt",
    },

    "default_icon_parents": "fas fa-folder",
    "default_icon_children": "fas fa-circle",

    "related_modal_active":     True,
    "custom_css":               None,
    "custom_js":                None,
    "use_google_fonts_cdn":     True,
    "show_ui_builder":          False,
    "changeform_format":        "horizontal_tabs",
    "changeform_format_overrides": {
        "auth.user":  "collapsible",
        "auth.group": "vertical_tabs",
    },
    "language_chooser": False,
}

JAZZMIN_UI_TWEAKS = {
    "navbar_small_text":      False,
    "footer_small_text":      False,
    "body_small_text":        True,
    "brand_small_text":       False,
    "brand_colour":           "navbar-success",
    "accent":                 "accent-success",
    "navbar":                 "navbar-dark",
    "no_navbar_border":       True,
    "navbar_fixed":           True,
    "layout_boxed":           False,
    "footer_fixed":           False,
    "sidebar_fixed":          True,
    "sidebar":                "sidebar-dark-success",
    "sidebar_nav_small_text": False,
    "sidebar_disable_expand": False,
    "sidebar_nav_child_indent": True,
    "sidebar_nav_compact_style": True,
    "sidebar_nav_legacy_style": False,
    "sidebar_nav_flat_style":   True,
    "theme":                    "flatly",
    "dark_mode_theme":          None,
    "button_classes": {
        "primary":   "btn-primary",
        "secondary": "btn-secondary",
        "info":      "btn-info",
        "warning":   "btn-warning",
        "danger":    "btn-danger",
        "success":   "btn-success",
    },
}
