import os
from urllib.parse import unquote, urlsplit

SECRET_KEY = "synthetic-only-test-key-not-for-any-shared-deployment"
APP_ENV = "test"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "ehrfire_security",
]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EHRFIRE_SECURITY = {"service_id": "synthetic-service", "requests_per_window": 3}
MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "ehrfire_security.middleware.SafetyMiddleware",
]
ROOT_URLCONF = "security_test_urls"
ALLOWED_HOSTS = ["testserver"]
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Optional dedicated disposable CI database; never the normal service URL.
if os.getenv("EHRFIRE_SECURITY_TEST_DATABASE_URL"):
    url = urlsplit(os.environ["EHRFIRE_SECURITY_TEST_DATABASE_URL"])
    if url.scheme != "postgresql":
        raise ValueError("Security test database must use PostgreSQL")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(url.path.lstrip("/")),
            "HOST": url.hostname,
            "PORT": url.port or 5432,
            "USER": unquote(url.username or ""),
            "PASSWORD": unquote(url.password or ""),
        }
    }
