"""Bounded application defense. Upstream TLS/body/concurrency limits are still required."""

import io
import time
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import logout
from django.core.cache import caches
from django.http import JsonResponse
from django.utils.cache import patch_vary_headers
from django.utils.crypto import salted_hmac
from django.utils.module_loading import import_string

from .config import configuration
from .sessions import session_is_current


class SafetyMiddleware:
    """Place after authentication. ASGI servers may already have spooled the body."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.config = configuration()

    def response(self, request, code, status, retry_after=None):
        factory = getattr(settings, "EHRFIRE_SECURITY_ERROR_FACTORY", "")
        body = (
            import_string(factory)(code)
            if factory
            else {"detail": "Request unavailable", "code": code}
        )
        response = JsonResponse(
            body,
            status=status,
            content_type=getattr(settings, "EHRFIRE_SECURITY_ERROR_MEDIA_TYPE", "application/json"),
        )
        if retry_after:
            response["Retry-After"] = str(retry_after)
        return self.finish(response)

    def finish(self, response):
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "no-referrer"
        if "X-Correlation-ID" not in response:
            response["X-Correlation-ID"] = str(uuid4())
        patch_vary_headers(response, ("Cookie", "Authorization"))
        return response

    def __call__(self, request):
        config = self.config
        target = request.META.get("PATH_INFO", "") + request.META.get("QUERY_STRING", "")
        if len(target.encode("utf-8")) > config.max_target_bytes:
            return self.response(request, "request_target_limit", 414)
        length = request.META.get("CONTENT_LENGTH", "")
        if length and (not length.isascii() or not length.isdecimal()):
            return self.response(request, "invalid_content_length", 400)
        if length and (len(length) > 10 or int(length) > config.max_body_bytes):
            return self.response(request, "request_body_limit", 413)
        if getattr(request, "user", None) is not None and request.user.is_authenticated:
            try:
                current = session_is_current(request)
            except Exception:
                return self.response(request, "session_control_unavailable", 503)
            if not current:
                logout(request)
                return self.response(request, "session_terminated", 401)
        # Use authenticated account or actual server peer, never asserted tenant,
        # workload claims, URLs or user-controlled X-Forwarded-For as rate keys.
        if config.rate_limit_enabled:
            user = getattr(request, "user", None)
            subject = (
                f"account:{user.pk}"
                if user is not None and user.is_authenticated
                else "peer:" + request.META.get("REMOTE_ADDR", "unknown")
            )
            bucket = int(time.time()) // config.window_seconds
            key = "security:v1:" + salted_hmac(config.service_id, f"{subject}:{bucket}").hexdigest()
            try:
                cache = caches[config.cache_alias]
                if cache.add(key, 1, timeout=config.window_seconds + 1):
                    count = 1
                else:
                    count = cache.incr(key)
                if type(count) is not int or count < 1:
                    raise ValueError
            except Exception:
                return self.response(request, "request_control_unavailable", 503)
            if count > config.requests_per_window:
                return self.response(request, "request_rate_limit", 429, config.window_seconds)
        try:
            # Read at most limit+1; retain a rewindable bounded body for DRF/FHIR
            # parsers. This does not replace ASGI/proxy streaming/socket defenses.
            raw = request.read(config.max_body_bytes + 1)
            if len(raw) > config.max_body_bytes:
                return self.response(request, "request_body_limit", 413)
            request._body = raw
            request._stream = io.BytesIO(raw)
        except OSError:
            return self.response(request, "request_body_unavailable", 400)
        return self.finish(self.get_response(request))
