"""Discover and register R5 schemas during Django's normal model import."""

from django.conf import settings
from fhir_core.fhirabstractmodel import FHIRAbstractModel
from fhir_core.types import FhirBase, FhirElementOrResourceBase
from pydantic_djmodel import FieldMapping, MappingProfile, register_models, register_profile

from .apps import R5ModelsConfig


def _resolve_concrete_type(annotation):
    if issubclass(annotation, FhirBase) and not issubclass(annotation, FhirElementOrResourceBase):
        return annotation.get_model_klass()
    return None


def _mapping(_model, field):
    if field.source_name.endswith("__ext") or field.alias in {"extension", "modifierExtension"}:
        return FieldMapping("json", "tagged-value-v1")
    if field.kind in {"string", "integer", "boolean"}:
        return FieldMapping("scalar")
    if field.kind == "model":
        return FieldMapping("owned")
    if field.kind == "list" and field.type_ir.children[0].kind == "model":
        return FieldMapping("ordered")
    return FieldMapping("json", "tagged-value-v1")


register_profile(MappingProfile("fhir_r5_models", "1.0.0", _mapping))
register_models(
    globals(),
    "fhir.resources",
    app_label=R5ModelsConfig.label,
    base=FHIRAbstractModel,
    exclude=getattr(settings, "EHRFIRE_R5_EXCLUDE_MODELS", ()),
    mapping_profile="fhir_r5_models",
    resolve_model=_resolve_concrete_type,
    reserved_field_prefix="fhir",
)
