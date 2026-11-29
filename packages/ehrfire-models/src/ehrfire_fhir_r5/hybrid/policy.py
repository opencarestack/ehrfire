"""Walk the FHIR schema to locate references in validated resources."""

from __future__ import annotations

from typing import Annotated, get_args, get_origin

from fhir.resources import get_fhir_model_class
from pydantic import BaseModel

from .references import classify_reference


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


def reference_inventory(value, model=None, *, path=None):
    """Find FHIR references in a validated resource."""
    if model is None:
        model = get_fhir_model_class(value["resourceType"])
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
            child_model = (
                get_fhir_model_class(child["resourceType"]) if alias == "contained" else nested
            )
            child_path = f"{path}.{alias}" + (f"[{index}]" if index is not None else "")
            references.extend(reference_inventory(child, child_model, path=child_path))
    return references
