"""Composition-selected validation, cached only inside the authorized transaction."""

import copy
from datetime import UTC, datetime

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from ehrfire_fhir_r5.catalog import REPOSITORY_TYPES
from ehrfire_fhir_r5.profiles import DEFAULT_REGISTRY, ProfileRegistry
from ehrfire_fhir_r5.registry import InvalidFHIRResource, content_hash, validate_with_evidence

from ehrfire_core.authorization.scope import current_scope


def selection():
    registry = getattr(settings, "EHRFIRE_PROFILE_REGISTRY", DEFAULT_REGISTRY)
    required = getattr(settings, "EHRFIRE_REQUIRED_PROFILES", {})
    if (
        type(registry) is not ProfileRegistry
        or type(required) is not dict
        or not set(required) <= set(REPOSITORY_TYPES)
        or any(
            type(keys) is not tuple or any(type(key) is not str or "|" not in key for key in keys)
            for keys in required.values()
        )
    ):
        raise ImproperlyConfigured("Invalid EHRFire validation selection")
    provider = getattr(settings, "EHRFIRE_TERMINOLOGY_PROVIDER", None)
    return registry, required, provider


def ensure_reports_current(reports):
    try:
        for report in reports:
            for receipt in report["terminology_receipts"]:
                expiry = datetime.fromisoformat(receipt["expires_at"])
                if expiry.tzinfo is None or expiry <= datetime.now(UTC):
                    raise ValueError
    except TypeError, KeyError, ValueError:
        raise InvalidFHIRResource("Required validation evidence is unavailable or stale") from None


def validate_resource(payload, *, expected_type=None, expected_id=None):
    scope = current_scope()
    # Cached evidence never bypasses path identity checking or a new transaction.
    if (expected_type is not None and payload.get("resourceType") != expected_type) or (
        expected_id is not None and payload.get("id") != expected_id
    ):
        raise InvalidFHIRResource("Resource identity does not match the request path")
    key = content_hash(payload)
    if key not in scope.validation_reports:
        registry, required, provider = selection()
        validated, report = validate_with_evidence(
            payload,
            expected_type=expected_type,
            expected_id=expected_id,
            registry=registry,
            required=required.get(payload.get("resourceType"), ()),
            required_by_type=required,
            provider=provider,
        )
        scope.validation_reports[key] = report
        return validated
    ensure_reports_current((scope.validation_reports[key],))
    return copy.deepcopy(dict(payload))


def validation_evidence(payload):
    validate_resource(payload)
    return copy.deepcopy(current_scope().validation_reports[content_hash(payload)])
