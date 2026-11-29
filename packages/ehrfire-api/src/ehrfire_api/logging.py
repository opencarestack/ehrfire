"""Compatibility facade preserving engine identity with shared full-record sanitization."""

from ehrfire_security.logging import SafeHTTPFilter as BaseHTTPFilter


class SafeHTTPFilter(BaseHTTPFilter):
    def filter(self, record):
        super().filter(record)
        record.msg = "EHRFire HTTP response (%s)"
        record.request = None
        return True
