"""Select R5 schemas for both Django model registration and the REST API."""

from collections.abc import Collection, Mapping
from functools import lru_cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from pydantic import BaseModel
from pydantic_djmodel.registry import ModelRegistry

FHIR_SOURCE = "fhir.resources"
_OTHER_RELEASES = (f"{FHIR_SOURCE}.R4B", f"{FHIR_SOURCE}.STU3")


def _selectors(setting: str) -> tuple[str, ...] | None:
    value = getattr(settings, setting, None) if settings.configured else None
    if value is None:
        return None
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, Collection) or isinstance(value, (bytes, Mapping)):
        raise ImproperlyConfigured(f"{setting} expects model names or dotted paths")
    tokens = set()
    for item in value:
        if not isinstance(item, str):
            raise ImproperlyConfigured(f"{setting} entries must be strings")
        if token := item.strip():
            tokens.add(token)
    return tuple(sorted(tokens))


@lru_cache(maxsize=8)
def _discover(exclude: tuple[str, ...]) -> frozenset[type[BaseModel]]:
    return frozenset(ModelRegistry().discover(FHIR_SOURCE, exclude=exclude).schemas.values())


@lru_cache(maxsize=8)
def _unselected_models(include: tuple[str, ...]) -> tuple[str, ...]:
    # Keep the same discovery root so a selection cannot rename Django models or tables.
    paths = {f"{model.__module__}.{model.__qualname__}" for model in _discover(_OTHER_RELEASES)}
    selected = set()
    for selector in include:
        matches = {
            path
            for path in paths
            if selector == path.rsplit(".", 1)[-1]
            or selector == path
            or ("." in selector and path.startswith(selector + "."))
        }
        if not matches:
            raise ImproperlyConfigured(f"EHRFIRE_R5_INCLUDE_MODELS matched no R5 model: {selector}")
        selected.update(matches)
    return tuple(sorted(paths - selected))


def schema_exclusions() -> tuple[str, ...]:
    include = _selectors("EHRFIRE_R5_INCLUDE_MODELS")
    exclude = _OTHER_RELEASES + (_selectors("EHRFIRE_R5_EXCLUDE_MODELS") or ())
    if include is None:
        return exclude
    if not include:
        return (FHIR_SOURCE,)
    return exclude + _unselected_models(include)


def registered_schemas() -> frozenset[type[BaseModel]]:
    return _discover(schema_exclusions())
