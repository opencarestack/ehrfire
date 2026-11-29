"""Sanitize the complete HTTP LogRecord, not just its formatted message."""

import logging
from uuid import UUID

STANDARD = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)


class SafeHTTPFilter(logging.Filter):
    def filter(self, record):
        status = getattr(record, "status_code", 0)
        status = status if type(status) is int and 100 <= status <= 599 else 0
        try:
            correlation = str(UUID(str(getattr(record, "correlation_id", ""))))
        except ValueError:
            correlation = "-"
        for key in set(record.__dict__) - STANDARD:
            del record.__dict__[key]
        record.name = "service.http"
        record.msg = "HTTP response status=%s"
        record.args = (status,)
        record.exc_info = record.exc_text = record.stack_info = None
        record.correlation_id = correlation
        return True
