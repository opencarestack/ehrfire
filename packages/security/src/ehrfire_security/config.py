import re
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class Configuration:
    service_id: str
    max_body_bytes: int = 1_048_576
    max_target_bytes: int = 4096
    requests_per_window: int = 300
    window_seconds: int = 60
    session_max_age_seconds: int = 900
    cache_alias: str = "default"
    rate_limit_enabled: bool = True


def configuration():
    try:
        config = Configuration(**settings.EHRFIRE_SECURITY)
        if settings.APP_ENV not in {"development", "test", "ci", "staging", "production"}:
            raise ValueError
        if not re.fullmatch(r"[a-z][a-z0-9-]{2,39}", config.service_id):
            raise ValueError
        for key, minimum, maximum in (
            ("max_body_bytes", 1024, 16_777_216),
            ("max_target_bytes", 256, 8192),
            ("requests_per_window", 1, 100_000),
            ("window_seconds", 1, 3600),
            ("session_max_age_seconds", 60, 86_400),
        ):
            value = getattr(config, key)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError
        if type(config.rate_limit_enabled) is not bool or config.cache_alias not in settings.CACHES:
            raise ValueError
        if settings.APP_ENV in {"staging", "production"} and not config.rate_limit_enabled:
            raise ValueError
        return config
    except TypeError, ValueError, AttributeError:
        raise ImproperlyConfigured("Invalid service security configuration") from None
