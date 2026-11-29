"""FHIR R5 boundary; artifact tooling can import without model dependencies."""

from importlib import import_module

__all__ = [
    "FHIR_CORE_PACKAGE",
    "FHIR_VERSION",
    "InvalidFHIRResource",
    "SearchValue",
    "canonical_json",
    "content_hash",
    "extract_search_values",
    "validate_resource",
]


def __getattr__(name: str):
    if name not in __all__:
        raise AttributeError(name)
    module = "search" if name in {"SearchValue", "extract_search_values"} else "registry"
    return getattr(import_module(f".{module}", __name__), name)
