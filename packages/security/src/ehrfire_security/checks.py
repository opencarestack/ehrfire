"""Configuration failures, not identity verification or release approval."""

import ssl
from urllib.parse import urlsplit

from django.conf import settings
from django.core.checks import Error, Tags, register

from .config import configuration


@register(Tags.security, deploy=True)
def deployment_checks(app_configs, **kwargs):
    config = configuration()
    if settings.APP_ENV not in {"staging", "production"}:
        return []
    errors = []

    def require(condition, number, message):
        if not condition:
            errors.append(Error(message, id=f"ehrfire_security.E{number:03}"))

    require(not settings.DEBUG, 1, "Disable debug before deployment")
    require(
        settings.SECURE_SSL_REDIRECT
        and settings.SESSION_COOKIE_SECURE
        and settings.CSRF_COOKIE_SECURE,
        2,
        "HTTPS and secure session/CSRF cookies are required",
    )
    require(
        settings.SESSION_COOKIE_DOMAIN is None and settings.CSRF_COOKIE_DOMAIN is None,
        3,
        "Service cookies must remain host-only",
    )
    require(
        len(settings.SECRET_KEY) >= 50 and not settings.SECRET_KEY_FALLBACKS,
        4,
        "Inject a strong service-specific key; rotation fallback needs a reviewed policy",
    )
    database = settings.DATABASES["default"]
    require(
        database["ENGINE"] == "django.db.backends.postgresql"
        and database.get("OPTIONS", {}).get("sslmode") == "verify-full",
        5,
        "Deployment database connections require PostgreSQL with verified TLS",
    )
    cache = settings.CACHES[config.cache_alias]
    location = cache.get("LOCATION", "")
    try:
        parsed = urlsplit(location if isinstance(location, str) else "")
        secure_url = parsed.scheme == "rediss" and bool(parsed.hostname) and not parsed.query
    except ValueError:
        secure_url = False
    options = cache.get("OPTIONS", {})
    require(
        cache["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
        and secure_url
        and options.get("ssl_cert_reqs") in {ssl.CERT_REQUIRED, "required"}
        and options.get("ssl_check_hostname") is True,
        6,
        "Distributed counters require certificate/hostname-verified private Redis TLS",
    )
    require(
        all(origin.startswith("https://") for origin in settings.CSRF_TRUSTED_ORIGINS),
        7,
        "Deployment CSRF origins require HTTPS",
    )
    require(
        bool(settings.ALLOWED_HOSTS) and "*" not in settings.ALLOWED_HOSTS,
        8,
        "Deployment hosts must be explicit",
    )
    require(
        settings.SESSION_SERIALIZER == "django.contrib.sessions.serializers.JSONSerializer",
        9,
        "Session serialization must remain JSON",
    )
    # The reusable package cannot select an identity provider or private policy.
    # Trusted composition code supplies its own deployment checks. Their output
    # is configuration evidence only, never a runtime permission/release token.
    verifiers = getattr(settings, "EHRFIRE_SECURITY_DEPLOYMENT_CHECKS", ())
    require(
        isinstance(verifiers, tuple) and bool(verifiers),
        10,
        "Composition identity/workload deployment checks are not configured",
    )
    if isinstance(verifiers, tuple):
        for verify in verifiers:
            try:
                result = verify()
                if not isinstance(result, list) or any(
                    not isinstance(item, Error) for item in result
                ):
                    raise ValueError
                errors.extend(result)
            except Exception:
                require(False, 11, "Composition deployment checks failed safely")
    return errors
