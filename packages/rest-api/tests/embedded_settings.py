"""Settings of a synthetic host that installs EHRFire as a library."""

SECRET_KEY = "synthetic-test-only"  # noqa: S105
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "rest_framework",
    "ehrfire_core.tenancy",
    "ehrfire_core.fhir_store",
]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
ROOT_URLCONF = "embedded_urls"
SESSION_COOKIE_NAME = "host_session"
ALLOWED_HOSTS = ["testserver"]
REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"]}
