"""Django settings. Every deployment-specific value comes from the environment."""

import os
from datetime import timedelta
from pathlib import Path

import django_stubs_ext
from django.core.exceptions import ImproperlyConfigured

django_stubs_ext.monkeypatch()  # lets typed classes such as ListView[Team] work at runtime

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.environ.get("DEBUG") == "1"
ALLOWED_HOSTS = os.environ["ALLOWED_HOSTS"].split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "accounts",
    "audit",
    "agents",
    "approvals",
    "intake",
    "limits",
    "runtime",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "config.language.language_preference",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",  # answers 429 when a login is locked
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "HOST": os.environ["POSTGRES_HOST"],
        "PORT": os.environ["POSTGRES_PORT"],
    }
}
# `migrate` grants this role the right to read and write rows. Web and workers log in as it.
POSTGRES_APP_USER = os.environ["POSTGRES_APP_USER"]

CELERY_BROKER_URL = CELERY_RESULT_BACKEND = os.environ["REDIS_URL"]
# The cache has a Redis database of its own: cache.clear() empties a whole database, and it
# must never empty the task queue.
if os.environ["REDIS_CACHE_URL"] == os.environ["REDIS_URL"]:
    raise ImproperlyConfigured("REDIS_CACHE_URL must not be the task queue's database.")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": os.environ["REDIS_CACHE_URL"],
    }
}

SHOPIFY_APP_SECRET = os.environ["SHOPIFY_APP_SECRET"]  # signs every webhook
SHOPIFY_API_VERSION = os.environ["SHOPIFY_API_VERSION"]  # the pinned version, like 2026-01
# The email alert for a delivery with another version. Sending is off unless this is 1.
# No mail server is configured: leave it off until the EMAIL_* settings exist.
SHOPIFY_VERSION_ALERT_SENDING = os.environ.get("SHOPIFY_VERSION_ALERT_SENDING") == "1"
SHOPIFY_VERSION_ALERT_RECIPIENTS = [
    address
    for address in os.environ.get("SHOPIFY_VERSION_ALERT_RECIPIENTS", "").split(",")
    if address
]
SHOPIFY_VERSION_ALERT_DAILY_CAP = 10  # alerts in one day, all versions together

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "team-list"
LOGOUT_REDIRECT_URL = "login"

# Login rate limits (django-axes). Rule 1: five failed logins for one username from one
# address lock that pair for 15 minutes. A refused attempt does not extend the lock.
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # refuses a locked login before the password check
    "django.contrib.auth.backends.ModelBackend",
]
AXES_HANDLER = "accounts.login_limits.LoginLimitHandler"
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
AXES_RESET_ON_SUCCESS = True
AXES_ENABLE_ACCESS_FAILURE_LOG = True  # the failed logins that rule 2 counts
AXES_DISABLE_ACCESS_LOG = True  # logins and logouts are in the audit log
AXES_ENABLE_ADMIN = False
AXES_CLIENT_IP_CALLABLE = "accounts.login_limits.client_address"
# Rule 2: this many failed logins for one username in this time lock it from any address.
LOGIN_USERNAME_FAILURE_LIMIT = 20
LOGIN_USERNAME_WINDOW = timedelta(hours=1)
# The number of reverse proxies in front of the app. The client address is read with it.
TRUSTED_PROXIES = int(os.environ["TRUSTED_PROXIES"])

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("zh-hans", "Simplified Chinese")]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_AGE = 365 * 24 * 60 * 60
LANGUAGE_COOKIE_SAMESITE = "Lax"
LANGUAGE_COOKIE_HTTPONLY = True
TIME_ZONE = "UTC"
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
