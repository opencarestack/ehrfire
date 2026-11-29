"""FHIR policy is external to the generic converter and grants no clinical use."""

from __future__ import annotations

import hashlib
import inspect
import json
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, get_args, get_origin

from fhir.resources import __fhir_version__, get_fhir_model_class
from pydantic import BaseModel, ValidationError

from . import wire
from .schema import LAYOUT

POLICY_VERSION = "fhir_hybrid/1.0.0"
RESOURCES = ("Patient", "Observation")
PROFILES = tuple(f"http://hl7.org/fhir/StructureDefinition/{name}" for name in RESOURCES)


def get_model(name):
    # Names originate in the compiled schema, never a caller-supplied import path.
    return get_fhir_model_class(name)


def fields_by_alias(model):
    return {field.alias or name: field for name, field in model.model_fields.items()}


def nested_model(annotation):
    if get_origin(annotation) is Annotated:
        return nested_model(get_args(annotation)[0])
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            return annotation
        getter = getattr(annotation, "get_model_klass", None)
        if getter:
            return getter()
    for item in get_args(annotation):
        found = nested_model(item)
        if found:
            return found
    return None


def choice_groups(model):
    groups = {}
    for alias, field in fields_by_alias(model).items():
        extra = field.json_schema_extra or {}
        group = extra.get("one_of_many") if isinstance(extra, dict) else None
        if group:
            groups.setdefault(group, []).append(alias)
    return {key: sorted(values) for key, values in sorted(groups.items())}


def check_choices(value, model):
    for alternatives in choice_groups(model).values():
        present = [key for key in alternatives if key in value or "_" + key in value]
        if len(present) > 1:
            raise wire.InvalidSnapshot("FHIR choice alternatives are mutually exclusive")


def _validate_shape(value, model, depth=0):
    if depth > wire.MAX_DEPTH or not isinstance(value, dict) or not value:
        raise wire.InvalidSnapshot("Invalid FHIR object shape")
    if value.get("resourceType") in RESOURCES:
        _validate_profiles(value)
    if model.__name__ == "Narrative":
        from .narrative import validate_narrative

        try:
            validate_narrative(value.get("div"))
        except ValueError as exc:
            raise wire.InvalidSnapshot("Narrative is outside the passive XHTML subset") from exc
    fields = fields_by_alias(model)
    check_choices(value, model)
    for key, item in value.items():
        if key == "resourceType":
            continue
        field = fields.get(key)
        if field is None:
            raise wire.InvalidSnapshot("Unknown FHIR property")
        if item is None or item == "" or item == [] or item == {}:
            raise wire.InvalidSnapshot("FHIR properties cannot be null or empty")
        nested = nested_model(field.annotation)
        if isinstance(item, list):
            # Nulls are only legal as primitive/primitive-metadata padding.
            partner = value.get(key[1:] if key.startswith("_") else "_" + key, [])
            if not isinstance(partner, list):
                raise wire.InvalidSnapshot("Primitive repetition metadata must be an array")
            primitive = key.startswith("_") or "_" + key in fields
            for index, child in enumerate(item):
                if child is None:
                    if not primitive or index >= len(partner) or partner[index] is None:
                        raise wire.InvalidSnapshot("Unpaired null in FHIR repetition")
                    continue
                if child == "" or child == [] or child == {}:
                    raise wire.InvalidSnapshot("Empty FHIR repetition item")
                if isinstance(child, dict) and nested:
                    child_model = nested
                    if key == "contained":
                        kind = child.get("resourceType")
                        if kind not in RESOURCES or "contained" in child:
                            raise wire.InvalidSnapshot("Unsupported/nested contained resource")
                        child_model = get_model(kind)
                    _validate_shape(child, child_model, depth + 1)
        elif isinstance(item, dict) and nested:
            _validate_shape(item, nested, depth + 1)


def _validate_profiles(value):
    kind = value["resourceType"]
    meta = value.get("meta", {})
    if not isinstance(meta, dict):
        raise wire.InvalidSnapshot("Invalid FHIR metadata")
    profiles = meta.get("profile", [])
    allowed = {
        f"http://hl7.org/fhir/StructureDefinition/{kind}",
        f"http://hl7.org/fhir/StructureDefinition/{kind}|5.0.0",
    }
    if not isinstance(profiles, list) or any(profile not in allowed for profile in profiles):
        raise wire.InvalidSnapshot("Profile is not approved for this structural experiment")


def validate_snapshot(value):
    wire.dumps(value)  # No non-finite values, duplicate parser keys or lossy float coercion.
    if not isinstance(value, dict) or value.get("resourceType") not in RESOURCES:
        raise wire.InvalidSnapshot("Resource is outside the experimental R5 allowlist")
    kind = value["resourceType"]
    model = get_model(kind)
    _validate_shape(value, model)
    try:
        model.model_validate(value)
    except ValidationError as exc:
        raise wire.InvalidSnapshot("FHIR R5 model validation failed") from exc
    return value


def compiled_policy():
    """Explicit selected/residual field inventory and exact installed source hashes."""
    if __fhir_version__ != "5.0.0":
        raise ValueError("Only the official R5 model namespace is supported")
    models = {}
    for name, (dto, selected) in sorted(LAYOUT.items()):
        model = get_model(name)
        fields = fields_by_alias(model)
        if set(selected) - fields.keys():
            raise ValueError(f"Reviewed mapping no longer matches {name}")
        source = Path(inspect.getfile(model)).read_bytes()
        models[name] = {
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "selected": selected,
            "preserved": sorted(fields.keys() - selected.keys()),
            "choices": choice_groups(model),
            "dto": dto.__name__,
        }
    evidence = {
        "policy_version": POLICY_VERSION,
        "fhir_release": "5.0.0",
        "resources": list(RESOURCES),
        "profiles": list(PROFILES),
        "versions": {key: version(key) for key in ("fhir.resources", "fhir-core", "pydantic")},
        "models": models,
        "implementation_sha256": {
            name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in (
                "policy.py",
                "mapping.py",
                "schema.py",
                "wire.py",
                "references.py",
                "narrative.py",
                "generation.py",
            )
        },
        "preservation": {
            "extensions": "lossless-wire-json",
            "primitive_extensions": "lossless-wire-json-with-ordinal-alignment",
            "contained": "lossless-wire-json-no-resolution",
            "unselected_fields": "enumerated-residual-wire-json",
            "narrative": "passive-xhtml-subset-original-wire-escaped-text-preview-only",
            "decimal": "number-lexeme-text-no-fixed-precision",
            "temporal": "original-lexeme-no-timezone-or-precision-normalization",
        },
    }
    evidence["sha256"] = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return evidence


def register_mapping_profile():
    from pydantic_djmodel.compiler.profiles import MappingProfile, get_profile, register_profile

    try:
        existing = get_profile("fhir_hybrid")
    except ValueError:
        register_profile(MappingProfile("fhir_hybrid", "1.0.0", _select))
    else:
        if existing.version != "1.0.0" or existing.select is not _select:
            raise ValueError("Conflicting fhir_hybrid registration")


def _select(model_ir, field_ir):
    from pydantic_djmodel.compiler.profiles import get_profile

    if model_ir.source_module != "ehrfire_fhir_r5.hybrid.schema":
        raise ValueError("fhir_hybrid accepts only the reviewed lossless projection DTOs")
    return get_profile("default").select(model_ir, field_ir)


def reference_inventory(value, model=None, *, path=None):
    """Walk validated source structure, including preserved fields/contained values."""
    from .references import classify_reference

    if model is None:
        model = get_model(value["resourceType"])
        path = value["resourceType"]
    references = []
    if model.__name__ == "Reference":
        references.append(classify_reference(value, source_path=path))
    for alias, field in fields_by_alias(model).items():
        if alias not in value:
            continue
        nested = nested_model(field.annotation)
        if nested is None:
            continue
        item = value[alias]
        children = list(enumerate(item)) if isinstance(item, list) else [(None, item)]
        for index, child in children:
            if not isinstance(child, dict):
                continue
            child_model = get_model(child["resourceType"]) if alias == "contained" else nested
            child_path = f"{path}.{alias}" + (f"[{index}]" if index is not None else "")
            references.extend(reference_inventory(child, child_model, path=child_path))
    return references
