"""Register Django models for the installed FHIR R5 package."""

from django.conf import settings
from pydantic_djmodel import register

excluded_models = getattr(settings, "EHRFIRE_R5_EXCLUDE_MODELS", ())
if isinstance(excluded_models, str):
    excluded_models = (excluded_models,)
globals().update(
    register(
        "fhir.resources",
        __name__,
        exclude=("fhir.resources.R4B", "fhir.resources.STU3", *excluded_models),
    )
)
