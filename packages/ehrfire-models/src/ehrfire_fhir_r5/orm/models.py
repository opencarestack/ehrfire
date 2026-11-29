"""Register Django models for the installed FHIR R5 package."""

from pydantic_djmodel import register

from ..discovery import FHIR_SOURCE, schema_exclusions

globals().update(register(FHIR_SOURCE, __name__, exclude=schema_exclusions()))
