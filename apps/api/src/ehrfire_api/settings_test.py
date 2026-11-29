import os

from .settings import *  # noqa: F403
from .settings import EHRFIRE_SECURITY as BASE_SECURITY
from .settings import database_from_url

DATABASES = {
    "default": database_from_url(
        os.getenv(
            "EHRFIRE_TEST_DATABASE_URL",
            "sqlite:///:memory:",
        )
    )
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]

# Rate algorithms are tested separately; fixture requests share process/IP keys.
EHRFIRE_SECURITY = {**BASE_SECURITY, "rate_limit_enabled": False}
