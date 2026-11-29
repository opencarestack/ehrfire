"""Deterministic Pydantic-to-Django source generation."""

from importlib import metadata as importlib_metadata

from ._version import VERSION
from .diff import ManifestDiff, SchemaChange, diff_manifests
from .generator import GeneratedModule, GenerationConfig, generate_django_module
from .ir import ExternalReference, FieldIR, ModelIR, TypeIR, build_model_ir, model_graph
from .mapping import Mapper
from .profiles import FieldMapping, MappingProfile, register_profile
from .registry import register_models
from .strategies import FieldOverride


def get_version() -> str:
    """Return the installed distribution version."""
    try:
        return importlib_metadata.version("pydantic-djmodel")
    except importlib_metadata.PackageNotFoundError:  # pragma: no cover
        return VERSION


__version__ = get_version()
__author__ = "Ivan Ogasawara"
__email__ = "ivan.ogasawara@gmail.com"

__all__ = [
    "ExternalReference",
    "FieldIR",
    "FieldMapping",
    "FieldOverride",
    "GeneratedModule",
    "GenerationConfig",
    "ManifestDiff",
    "Mapper",
    "MappingProfile",
    "ModelIR",
    "SchemaChange",
    "TypeIR",
    "build_model_ir",
    "diff_manifests",
    "generate_django_module",
    "model_graph",
    "register_models",
    "register_profile",
]
