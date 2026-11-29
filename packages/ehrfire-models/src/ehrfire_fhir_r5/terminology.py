"""Replaceable, exact-version terminology boundary. No licensed code content.

No provider is configured. These contracts do not make offline/local diagnostics
an approved terminology source. Service integration/terms are deployment gates.
"""

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Protocol


class TerminologyUnavailable(ValueError):
    def __init__(self):
        super().__init__("Required terminology validation is unavailable")


def exact_version(value):
    """Reject floating selectors; version identity itself remains publisher-owned."""
    return (
        type(value) is str
        and bool(value)
        and value.strip() == value
        and value.lower() != "latest"
        and not any(char in value for char in "*|<>=^~ ,")
    )


@dataclass(frozen=True)
class TerminologyPin:
    package: str
    version: str
    sha256: str
    license_review_id: str

    def __post_init__(self):
        if (
            type(self.package) is not str
            or not self.package
            or not exact_version(self.version)
            or type(self.sha256) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", self.sha256)
            or type(self.license_review_id) is not str
            or not self.license_review_id
        ):
            raise ValueError("Terminology requires exact provenance and license review")


@dataclass(frozen=True)
class Coding:
    system: str
    version: str
    code: str
    # Display/text are deliberately not rewritten or sent to the validator.


@dataclass(frozen=True)
class ValidationRequest:
    coding: Coding
    value_set: str
    value_set_version: str
    pin: TerminologyPin

    @property
    def fingerprint(self):
        return sha256(
            json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


@dataclass(frozen=True)
class ValidationResult:
    request_fingerprint: str
    valid: bool
    validator_version: str
    expires_at: datetime
    schema_version: str = "1.0.0"


class TerminologyProvider(Protocol):
    def validate(self, request: ValidationRequest) -> ValidationResult: ...


def validate_binding(
    request: ValidationRequest, provider: TerminologyProvider | None
) -> ValidationResult:
    """Unavailable, mismatched, stale, malformed or negative results deny writes."""
    try:
        if (
            type(request) is not ValidationRequest
            or type(request.coding) is not Coding
            or type(request.pin) is not TerminologyPin
            or any(
                not isinstance(x, str) or not x
                for x in (
                    request.coding.system,
                    request.coding.version,
                    request.coding.code,
                    request.value_set,
                    request.value_set_version,
                )
            )
            or not exact_version(request.coding.version)
            or not exact_version(request.value_set_version)
            or provider is None
        ):
            raise ValueError
        result = provider.validate(request)
        now = datetime.now(UTC)
        if (
            type(result) is not ValidationResult
            or result.schema_version != "1.0.0"
            or result.valid is not True
            or result.request_fingerprint != request.fingerprint
            or not exact_version(result.validator_version)
            or not isinstance(result.expires_at, datetime)
            or result.expires_at.tzinfo is None
            or not now < result.expires_at <= now + timedelta(minutes=5)
        ):
            raise ValueError
        return result
    except Exception:
        raise TerminologyUnavailable() from None
