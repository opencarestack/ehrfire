"""Register Django models for the installed FHIR R5 package."""

from fhir.resources.fhirtypes import ReferenceType
from pydantic.fields import FieldInfo
from pydantic_djmodel import register

from ..discovery import FHIR_SOURCE, schema_exclusions


def _reference_target(field: FieldInfo, annotation: object) -> str | None:
    """Return the concrete R5 target named by a FHIR Reference field."""
    metadata = field.json_schema_extra
    if annotation is ReferenceType and isinstance(metadata, dict):
        match metadata.get("enum_reference_types"):
            case [str(target)] if target not in {"Resource", "DomainResource"}:
                return target
    return None


globals().update(
    register(
        FHIR_SOURCE,
        __name__,
        exclude=schema_exclusions(),
        resolve_reference=_reference_target,
    )
)
