"""Pinned resource-model registry and lossless JSON validation."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from fhir.resources import get_fhir_model_class
from pydantic import BaseModel, ValidationError

from .catalog import REPOSITORY_TYPES, REST_TYPES, VALIDATION_TYPES
from .discovery import registered_schemas
from .profiles import DEFAULT_REGISTRY, ProfileRegistry, ProfileRejected

FHIR_VERSION = "5.0.0"
FHIR_CORE_PACKAGE = "hl7.fhir.r5.core#5.0.0"

RESOURCE_MODELS: dict[str, type[BaseModel]] = {
    kind: get_fhir_model_class(kind) for kind in REPOSITORY_TYPES
}
CANDIDATE_MODELS: dict[str, type[BaseModel]] = {
    kind: get_fhir_model_class(kind) for kind in VALIDATION_TYPES
}


def rest_resource_models() -> dict[str, type[BaseModel]]:
    """Select registered schemas the record store currently serves through REST."""
    available = registered_schemas()
    supported = ((kind, RESOURCE_MODELS[kind]) for kind in REST_TYPES)
    return {kind: model for kind, model in supported if model in available}


class InvalidFHIRResource(ValueError):
    """Raised when a resource is invalid for the supported R5 boundary."""


def canonical_json(resource: Mapping[str, Any]) -> str:
    """Return stable JSON used for hashing, never for display or logging."""
    try:
        return json.dumps(resource, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise InvalidFHIRResource("FHIR resources must contain only JSON values") from exc


def content_hash(resource: Mapping[str, Any]) -> str:
    """Hash a resource without exposing its clinical content."""
    return hashlib.sha256(canonical_json(resource).encode()).hexdigest()


def validate_resource(
    resource: Mapping[str, Any],
    *,
    expected_type: str | None = None,
    expected_id: str | None = None,
) -> dict[str, Any]:
    """Validate a supported R5 resource and retain its input JSON shape."""
    return _validate(
        resource, RESOURCE_MODELS, expected_type=expected_type, expected_id=expected_id
    )[0]


def validate_candidate(resource: Mapping[str, Any]) -> dict[str, Any]:
    """Offline structure/profile mechanics only; never enables repository or REST."""
    return _validate(resource, CANDIDATE_MODELS)[0]


def validate_with_evidence(
    resource,
    *,
    registry=DEFAULT_REGISTRY,
    required=(),
    overlays=(),
    required_by_type=None,
    provider=None,
    expected_type=None,
    expected_id=None,
):
    """Composition-selected rules and provider; never selected by a request body."""
    return _validate(
        resource,
        RESOURCE_MODELS,
        registry=registry,
        required=required,
        overlays=overlays,
        required_by_type=required_by_type,
        provider=provider,
        expected_type=expected_type,
        expected_id=expected_id,
    )


def _validate(
    resource,
    models,
    *,
    expected_type=None,
    expected_id=None,
    registry=DEFAULT_REGISTRY,
    required=(),
    overlays=(),
    required_by_type=None,
    provider=None,
):
    if type(registry) is not ProfileRegistry:
        raise InvalidFHIRResource("Invalid profile registry")
    copied = copy.deepcopy(dict(resource))
    resource_type = copied.get("resourceType")
    if not isinstance(resource_type, str):
        raise InvalidFHIRResource("resourceType is required")
    if expected_type is not None and resource_type != expected_type:
        raise InvalidFHIRResource("resourceType does not match the request path")
    model = models.get(resource_type)
    if model is None:
        raise InvalidFHIRResource("Unsupported FHIR R5 resource type")
    resource_id = copied.get("id")
    if expected_id is not None and resource_id != expected_id:
        raise InvalidFHIRResource("Resource id does not match the request path")
    try:
        model.model_validate(copied)
        json.dumps(copied, allow_nan=False)
        evidence = registry.validate(
            copied, required=required, overlays=overlays, provider=provider
        )
        evidence["contained"] = []
        for contained in copied.get("contained", []):
            if "contained" in contained:
                raise ProfileRejected()
            _, child_evidence = _validate(
                contained,
                models,
                registry=registry,
                required=(required_by_type or {}).get(contained.get("resourceType"), ()),
                provider=provider,
            )
            evidence["contained"].append(child_evidence)
            evidence["terminology_receipts"].extend(child_evidence["terminology_receipts"])
        _narratives(copied)
    except ValidationError, ProfileRejected, TypeError, ValueError:
        raise InvalidFHIRResource("Resource failed bounded FHIR R5 validation") from None
    return copied, evidence


def profile_canonicals(resource: Mapping[str, Any]) -> tuple[str, ...]:
    """Return sorted, distinct profile canonicals from `meta.profile`."""
    meta = resource.get("meta")
    profiles = meta.get("profile", []) if isinstance(meta, Mapping) else []
    if not isinstance(profiles, list):
        return ()
    return tuple(sorted({value for value in profiles if isinstance(value, str) and value}))


def _narratives(value):
    from .hybrid.narrative import validate_narrative

    if isinstance(value, dict):
        text = value.get("text")
        if isinstance(text, dict) and "div" in text:
            validate_narrative(text["div"])
        for item in value.values():
            _narratives(item)
    elif isinstance(value, list):
        for item in value:
            _narratives(item)
