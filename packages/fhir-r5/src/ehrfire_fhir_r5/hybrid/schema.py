"""Static DTOs for explicitly selected projections, not replacement FHIR models.

Wire values are validated by the pinned FHIR implementation before conversion.
Unselected accepted fields live in explicit lossless residual JSON text. Decimal
and partial temporal lexemes intentionally use text, never guessed precision.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ComponentProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    source_path: str
    preserved_wire: str = "{}"


class CodingProjection(ComponentProjection):
    system: str | None = None
    code: str | None = None
    display: str | None = None


class CodeableConceptProjection(ComponentProjection):
    coding: list[CodingProjection] | None = None
    text: str | None = None


class IdentifierProjection(ComponentProjection):
    use: str | None = None
    system: str | None = None
    value: str | None = None


class HumanNameProjection(ComponentProjection):
    use: str | None = None
    text: str | None = None
    family: str | None = None
    given: list[str | None] | None = None
    prefix: list[str | None] | None = None
    suffix: list[str | None] | None = None


class QuantityProjection(ComponentProjection):
    value_lexeme: str | None = Field(default=None, alias="value")
    comparator: str | None = None
    unit: str | None = None
    system: str | None = None
    code: str | None = None


class ReferenceProjection(ComponentProjection):
    reference: str | None = None
    type_hint: str | None = Field(default=None, alias="type")
    identifier: IdentifierProjection | None = None
    display: str | None = None
    form: str
    target_type: str | None = None
    logical_id: str | None = None
    target_version: str | None = None
    canonical_url: str | None = None
    resolution: Literal["unresolved"] = "unresolved"


class ObservationComponentProjection(ComponentProjection):
    code: CodeableConceptProjection
    value_quantity: QuantityProjection | None = Field(default=None, alias="valueQuantity")
    value_string: str | None = Field(default=None, alias="valueString")
    value_boolean: bool | None = Field(default=None, alias="valueBoolean")
    value_integer: int | None = Field(default=None, alias="valueInteger")
    value_choice: str | None = None
    value_has_value: bool = False


class PatientProjection(ComponentProjection):
    logical_id: str | None = Field(default=None, alias="id")
    active: bool | None = None
    gender: str | None = None
    birth_date: str | None = Field(default=None, alias="birthDate")
    name: list[HumanNameProjection] | None = None
    identifier: list[IdentifierProjection] | None = None
    deceased_boolean: bool | None = Field(default=None, alias="deceasedBoolean")
    deceased_date_time: str | None = Field(default=None, alias="deceasedDateTime")
    deceased_choice: str | None = None
    deceased_has_value: bool = False


class ObservationProjection(ComponentProjection):
    logical_id: str | None = Field(default=None, alias="id")
    status: str | None = None  # Extension-only required primitive is a valid shape.
    code: CodeableConceptProjection
    subject: ReferenceProjection | None = None
    effective_date_time: str | None = Field(default=None, alias="effectiveDateTime")
    value_quantity: QuantityProjection | None = Field(default=None, alias="valueQuantity")
    value_string: str | None = Field(default=None, alias="valueString")
    value_boolean: bool | None = Field(default=None, alias="valueBoolean")
    value_integer: int | None = Field(default=None, alias="valueInteger")
    value_choice: str | None = None
    value_has_value: bool = False
    component: list[ObservationComponentProjection] | None = None


class ProjectionSnapshot(BaseModel):
    tenant_key: str
    source_version: str
    resource_type: Literal["Patient", "Observation"]
    logical_id: str
    snapshot_wire: str
    references: list[ReferenceProjection] = Field(default_factory=list)
    snapshot_sha256: str
    policy_version: Literal["fhir_hybrid/1.0.0"] = "fhir_hybrid/1.0.0"
    patient: PatientProjection | None = None
    observation: ObservationProjection | None = None


SOURCE_MODELS = (
    CodingProjection,
    CodeableConceptProjection,
    IdentifierProjection,
    HumanNameProjection,
    QuantityProjection,
    ReferenceProjection,
    ObservationComponentProjection,
    PatientProjection,
    ObservationProjection,
    ProjectionSnapshot,
)

# Each alias not selected here is enumerated as preserved in the compiled policy.
LAYOUT = {
    "Coding": (CodingProjection, {"system": None, "code": None, "display": None}),
    "CodeableConcept": (CodeableConceptProjection, {"coding": "Coding", "text": None}),
    "Identifier": (IdentifierProjection, {"use": None, "system": None, "value": None}),
    "HumanName": (
        HumanNameProjection,
        {"use": None, "text": None, "family": None, "given": None, "prefix": None, "suffix": None},
    ),
    "Quantity": (
        QuantityProjection,
        {"value": "number-lexeme", "comparator": None, "unit": None, "system": None, "code": None},
    ),
    "Reference": (
        ReferenceProjection,
        {"reference": None, "type": None, "identifier": "Identifier", "display": None},
    ),
    "ObservationComponent": (
        ObservationComponentProjection,
        {
            "code": "CodeableConcept",
            "valueQuantity": "Quantity",
            "valueString": None,
            "valueBoolean": None,
            "valueInteger": None,
        },
    ),
    "Patient": (
        PatientProjection,
        {
            "id": None,
            "active": None,
            "gender": None,
            "birthDate": None,
            "name": "HumanName",
            "identifier": "Identifier",
            "deceasedBoolean": None,
            "deceasedDateTime": None,
        },
    ),
    "Observation": (
        ObservationProjection,
        {
            "id": None,
            "status": None,
            "code": "CodeableConcept",
            "subject": "Reference",
            "effectiveDateTime": None,
            "valueQuantity": "Quantity",
            "valueString": None,
            "valueBoolean": None,
            "valueInteger": None,
            "component": "ObservationComponent",
        },
    ),
}
CHOICE_COLUMNS = {
    "Patient": (
        "deceased",
        {"deceasedBoolean": "deceased_boolean", "deceasedDateTime": "deceased_date_time"},
    ),
    "Observation": (
        "value",
        {
            "valueQuantity": "value_quantity",
            "valueString": "value_string",
            "valueBoolean": "value_boolean",
            "valueInteger": "value_integer",
        },
    ),
    "ObservationComponent": (
        "value",
        {
            "valueQuantity": "value_quantity",
            "valueString": "value_string",
            "valueBoolean": "value_boolean",
            "valueInteger": "value_integer",
        },
    ),
}
