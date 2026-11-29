"""Shared R5 source and exclusions for schema discovery and Django registration."""

from functools import lru_cache

from django.conf import settings
from pydantic import BaseModel
from pydantic_djmodel.registry import ModelRegistry

FHIR_SOURCE = "fhir.resources"


def schema_exclusions() -> tuple[str, ...]:
    selected = getattr(settings, "EHRFIRE_R5_EXCLUDE_MODELS", ()) if settings.configured else ()
    if isinstance(selected, str):
        selected = (selected,)
    return (f"{FHIR_SOURCE}.R4B", f"{FHIR_SOURCE}.STU3", *selected)


@lru_cache(maxsize=8)
def _discover(exclude: tuple[str, ...]) -> frozenset[type[BaseModel]]:
    return frozenset(ModelRegistry().discover(FHIR_SOURCE, exclude=exclude).schemas.values())


def registered_schemas() -> frozenset[type[BaseModel]]:
    return _discover(schema_exclusions())
