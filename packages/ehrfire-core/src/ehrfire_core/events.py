"""Content-free EHRFire resource-change contract; not authorization to read a chart."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

SCHEMA_VERSION = "1.0.0"
EVENT_TYPES = ("EhrResourceCreated", "EhrResourceUpdated", "EhrResourceDeleted")
UUID_FIELDS = ("event_id", "tenant_id", "resource_id", "version_id", "correlation_id")
# Frozen wire vocabularies, deliberately independent of REST activation stages.
V1_RESOURCE_TYPES = ("Patient", "Observation", "Encounter")
V2_RESOURCE_TYPES = (
    "RelatedPerson",
    "Practitioner",
    "PractitionerRole",
    "Organization",
    "Location",
)


def schema_version_for(resource_type):
    if resource_type in V1_RESOURCE_TYPES:
        return "1.0.0"
    if resource_type in V2_RESOURCE_TYPES:
        return "2.0.0"
    raise ValueError("No EHRFire resource-change schema for this type")


def event_schema(schema_version="1.0.0") -> dict:
    if schema_version not in {"1.0.0", "2.0.0"}:
        raise ValueError("Unknown EHRFire event schema version")
    properties = {
        **{name: {"type": "string", "format": "uuid"} for name in UUID_FIELDS},
        "schema_version": {"const": schema_version},
        "event_type": {"enum": list(EVENT_TYPES)},
        "resource_type": {
            "enum": list(V1_RESOURCE_TYPES if schema_version == "1.0.0" else V2_RESOURCE_TYPES)
        },
        "version": {"type": "integer", "minimum": 1},
        "occurred_at": {"type": "string", "format": "date-time"},
        "classification": {"const": "restricted-identifiers"},
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:ehrfire:event:resource-change:{schema_version}",
        "title": "EHRFire resource change v1 (no clinical or Consent events enabled)"
        if schema_version == "1.0.0"
        else "EHRFire foundation resource changes v2 (synthetic repository only)",
        "type": "object",
        "additionalProperties": False,
        "allOf": [
            {
                "if": {"properties": {"event_type": {"const": "EhrResourceCreated"}}},
                "then": {"properties": {"version": {"const": 1}}},
                "else": {"properties": {"version": {"minimum": 2}}},
            }
        ],
        "required": sorted(properties),
        "properties": properties,
    }


def validate_event(value: dict) -> None:
    try:
        if type(value) is not dict or set(value) != set(
            event_schema(value.get("schema_version"))["required"]
        ):
            raise ValueError
        for name in UUID_FIELDS:
            if type(value[name]) is not str or str(UUID(value[name])) != value[name]:
                raise ValueError
        if (
            value["schema_version"] not in {"1.0.0", "2.0.0"}
            or value["classification"] != "restricted-identifiers"
            or value["event_type"] not in EVENT_TYPES
            or value["resource_type"]
            not in (V1_RESOURCE_TYPES if value["schema_version"] == "1.0.0" else V2_RESOURCE_TYPES)
            or type(value["version"]) is not int
            or value["version"] < 1
            or (value["event_type"] == EVENT_TYPES[0]) != (value["version"] == 1)
            or type(value["occurred_at"]) is not str
            or re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})",
                value["occurred_at"],
            )
            is None
            or datetime.fromisoformat(value["occurred_at"]).utcoffset() is None
        ):
            raise ValueError
    except KeyError, TypeError, ValueError, AttributeError:
        raise ValueError("Invalid EHRFire resource-change envelope") from None
