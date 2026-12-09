from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

from . import RELEASE_VERSION

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_DATABASE = BASE_DIR / "emrfire-development.sqlite3"
if BASE_DIR.name == "ehrfire-api" and BASE_DIR.parent.name == "packages":
    BASE_DIR = BASE_DIR.parents[1]
    DEFAULT_SQLITE_DATABASE = BASE_DIR / DEFAULT_SQLITE_DATABASE.name
    legacy_database = BASE_DIR / "apps" / "api" / DEFAULT_SQLITE_DATABASE.name
    if legacy_database.is_file() and not DEFAULT_SQLITE_DATABASE.exists():
        DEFAULT_SQLITE_DATABASE = legacy_database
APP_ENV = os.getenv("EHRFIRE_ENV", "development")
EHRFIRE_BRAND_NAME = os.getenv("EHRFIRE_BRAND_NAME", "EHRFire").strip() or "EHRFire"
EHRFIRE_RELEASE_VERSION = RELEASE_VERSION
EHRFIRE_R5_INCLUDE_MODELS = os.getenv("EHRFIRE_R5_INCLUDE_MODELS")
EHRFIRE_R5_EXCLUDE_MODELS = os.getenv("EHRFIRE_R5_EXCLUDE_MODELS")
DEBUG = os.getenv("DJANGO_DEBUG", str(APP_ENV == "development")).lower() in {
    "1",
    "true",
    "yes",
}
INSECURE_DEVELOPMENT_SECRET = "emrfire-development-only-not-for-shared-use"  # noqa: S105
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", INSECURE_DEVELOPMENT_SECRET)
if APP_ENV in {"staging", "production"} and SECRET_KEY == INSECURE_DEVELOPMENT_SECRET:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must come from the deployment secret store")

ALLOWED_HOSTS = [
    value.strip()
    for value in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if value.strip()
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "ehrfire_security",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "ehrfire_core.tenancy",
    "ehrfire_core.fhir_store",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "ehrfire_security.middleware.SafetyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "ehrfire_api.urls"
WSGI_APPLICATION = "ehrfire_api.wsgi.application"
ASGI_APPLICATION = "ehrfire_api.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]


def database_from_url(value: str) -> dict[str, object]:
    parsed = urlparse(value)
    if parsed.scheme == "sqlite":
        path = unquote(parsed.path)
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:" if path in {"", "/:memory:"} else path,
        }
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured("EHRFIRE_DATABASE_URL must use postgresql:// or sqlite://")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": parsed.port or 5432,
        "CONN_MAX_AGE": 60,
        "OPTIONS": {"sslmode": os.getenv("POSTGRES_SSLMODE", "prefer")},
    }


DATABASES = {
    "default": database_from_url(
        os.getenv(
            "EHRFIRE_DATABASE_URL",
            f"sqlite://{DEFAULT_SQLITE_DATABASE}",
        )
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = APP_ENV in {"staging", "production"}
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = "Strict"
SECURE_SSL_REDIRECT = APP_ENV in {"staging", "production"}
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31_536_000 if APP_ENV == "production" else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = APP_ENV == "production"
SECURE_HSTS_PRELOAD = APP_ENV == "production"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
}

# Clinical access remains denied without an explicit deployment backend.
EHRFIRE_AUTHORIZATION_BACKEND = os.getenv("EHRFIRE_AUTHORIZATION_BACKEND", "")
# Private compositions may override only after input/transport acceptance. These
# are intentionally not environment toggles or production activation approvals.
EHRFIRE_EVENT_TRANSPORT = ""
EHRFIRE_OUTBOX_RETRY_POLICY = ""  # Trusted composition must explicitly select a version.
# Source-only experimental protocols. No environment toggle or shipped authenticator.
EHRFIRE_BUNDLES_ENABLED = False
EHRFIRE_WORKLOAD_AUTHENTICATOR = ""
# Optional extension: synthetic evaluation only; no environment activation toggle.
EHRFIRE_ACCESS_SYNTHETIC_ENABLED = False
EHRFIRE_ACCESS_POLICY_PACKS = {}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"safe_http": {"()": "ehrfire_api.logging.SafeHTTPFilter"}},
    "handlers": {"safe_http": {"class": "logging.StreamHandler", "filters": ["safe_http"]}},
    "loggers": {
        name: {"handlers": ["safe_http"], "level": "WARNING", "propagate": False}
        for name in ("django.request", "django.server", "django.security")
    },
}
# Versioned profile/terminology requirements belong to reviewed Python composition,
# never request parameters or environment activation toggles. The core defaults
# to the R5 package's structural-only registry when no registry is supplied here.
EHRFIRE_REQUIRED_PROFILES = {}
EHRFIRE_TERMINOLOGY_PROVIDER = None
CSRF_TRUSTED_ORIGINS = [
    value.strip()
    for value in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:3000").split(",")
    if value.strip()
]
SESSION_COOKIE_NAME = "ehrfire_sessionid"
CSRF_COOKIE_NAME = "ehrfire_csrftoken"

# Infrastructure controls only, not clinical/workload authorization.
EHRFIRE_SECURITY = {"service_id": "ehrfire"}
SESSION_SAVE_EVERY_REQUEST = False
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = 900
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EHRFIRE_SECURITY_ERROR_FACTORY = "ehrfire_api.http_errors.security_error"

EHRFIRE_SECURITY_ERROR_MEDIA_TYPE = "application/fhir+json"
