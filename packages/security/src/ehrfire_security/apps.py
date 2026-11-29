from django.apps import AppConfig


class SecurityConfig(AppConfig):
    name = "ehrfire_security"

    def ready(self):
        from . import checks, sessions  # noqa: F401
