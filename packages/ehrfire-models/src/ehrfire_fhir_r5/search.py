"""Bounded R5 search-parameter extraction for the first repository slice."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

SearchKind = Literal["date", "reference", "string", "token"]


@dataclass(frozen=True, slots=True)
class SearchValue:
    """One normalized value for a supported FHIR search parameter."""

    parameter: str
    kind: SearchKind
    value: str
    system: str = ""
    end_value: str = ""


def normalize_string(value: str) -> str:
    """Normalize a searchable string without using locale-dependent rules."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(normalized.split())


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _patient(resource: Mapping[str, Any]) -> list[SearchValue]:
    values: list[SearchValue] = []
    for identifier in _list(resource.get("identifier")):
        if not isinstance(identifier, Mapping):
            continue
        code = identifier.get("value")
        system = identifier.get("system", "")
        if isinstance(code, str) and code:
            values.append(
                SearchValue(
                    parameter="identifier",
                    kind="token",
                    value=code,
                    system=system if isinstance(system, str) else "",
                )
            )
    for name in _list(resource.get("name")):
        if not isinstance(name, Mapping):
            continue
        parts: list[str] = []
        text = name.get("text")
        if isinstance(text, str):
            parts.append(text)
        for given in _list(name.get("given")):
            if isinstance(given, str):
                parts.append(given)
        family = name.get("family")
        if isinstance(family, str):
            parts.append(family)
        seen: set[str] = set()
        for candidate in [*parts, " ".join(parts)]:
            normalized = normalize_string(candidate)
            if normalized and normalized not in seen:
                values.append(SearchValue(parameter="name", kind="string", value=normalized))
                seen.add(normalized)
    return values


def _encounter(resource: Mapping[str, Any]) -> list[SearchValue]:
    values: list[SearchValue] = []
    subject = resource.get("subject")
    reference = subject.get("reference") if isinstance(subject, Mapping) else None
    if isinstance(reference, str) and reference:
        values.append(SearchValue(parameter="subject", kind="reference", value=reference))
    actual_period = resource.get("actualPeriod")
    if isinstance(actual_period, Mapping):
        start = actual_period.get("start")
        end = actual_period.get("end", "")
        if isinstance(start, str) and isinstance(end, str):
            values.append(SearchValue(parameter="date", kind="date", value=start, end_value=end))
        elif isinstance(start, str):
            values.append(SearchValue(parameter="date", kind="date", value=start))
    return values


def _observation(resource: Mapping[str, Any]) -> list[SearchValue]:
    values: list[SearchValue] = []
    subject = resource.get("subject")
    reference = subject.get("reference") if isinstance(subject, Mapping) else None
    if isinstance(reference, str) and reference:
        values.append(SearchValue(parameter="subject", kind="reference", value=reference))
    code = resource.get("code")
    codings = code.get("coding") if isinstance(code, Mapping) else None
    for coding in _list(codings):
        if not isinstance(coding, Mapping):
            continue
        value = coding.get("code")
        system = coding.get("system", "")
        if isinstance(value, str) and value:
            values.append(
                SearchValue(
                    parameter="code",
                    kind="token",
                    value=value,
                    system=system if isinstance(system, str) else "",
                )
            )
    effective = resource.get("effectiveDateTime")
    if isinstance(effective, str):
        values.append(SearchValue(parameter="date", kind="date", value=effective))
    return values


EXTRACTORS = {
    "Encounter": _encounter,
    "Observation": _observation,
    "Patient": _patient,
}


def _foundation(resource: Mapping[str, Any]) -> list[SearchValue]:
    """Selected native foundation fields; no identity matching or relationship grants."""
    kind = resource["resourceType"]
    if kind in {"RelatedPerson", "Practitioner"}:
        values = _patient(resource)
    else:
        values = [value for value in _patient(resource) if value.parameter == "identifier"]
        for name in [resource.get("name"), *_list(resource.get("alias"))]:
            if isinstance(name, str) and normalize_string(name):
                values.append(SearchValue("name", "string", normalize_string(name)))
    fields = {
        "RelatedPerson": {"patient": "patient"},
        "Practitioner": {},
        "PractitionerRole": {
            "practitioner": "practitioner",
            "organization": "organization",
            "location": "location",
        },
        "Organization": {"partOf": "partof"},
        "Location": {"managingOrganization": "organization", "partOf": "partof"},
    }
    for field, parameter in fields[kind].items():
        raw = resource.get(field, [])
        for item in raw if isinstance(raw, list) else [raw]:
            reference = item.get("reference") if isinstance(item, Mapping) else None
            if isinstance(reference, str) and reference:
                values.append(SearchValue(parameter, "reference", reference))
    return values


EXTRACTORS.update(
    {
        kind: _foundation
        for kind in (
            "RelatedPerson",
            "Practitioner",
            "PractitionerRole",
            "Organization",
            "Location",
        )
    }
)


def extract_search_values(resource: Mapping[str, Any]) -> tuple[SearchValue, ...]:
    """Extract values only for the explicitly supported initial parameters."""
    resource_type = resource.get("resourceType")
    extractor = EXTRACTORS.get(resource_type) if isinstance(resource_type, str) else None
    return tuple(extractor(resource)) if extractor is not None else ()
