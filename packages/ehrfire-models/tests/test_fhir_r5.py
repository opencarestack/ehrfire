from __future__ import annotations

import pytest
from ehrfire_fhir_r5 import (
    FHIR_CORE_PACKAGE,
    InvalidFHIRResource,
    content_hash,
    extract_search_values,
    validate_resource,
)


def patient() -> dict[str, object]:
    return {
        "resourceType": "Patient",
        "id": "synthetic-patient",
        "active": True,
        "identifier": [{"system": "https://example.invalid/mrn", "value": "SYNTHETIC-001"}],
        "name": [{"family": "Example", "given": ["Synthetic"]}],
    }


def test_r5_registry_validates_and_retains_the_input_shape() -> None:
    resource = patient()
    assert FHIR_CORE_PACKAGE == "hl7.fhir.r5.core#5.0.0"
    assert validate_resource(resource, expected_type="Patient") == resource


def test_registry_rejects_path_mismatches_and_unsupported_resources() -> None:
    with pytest.raises(InvalidFHIRResource, match="request path"):
        validate_resource(patient(), expected_type="Encounter")
    with pytest.raises(InvalidFHIRResource, match="Unsupported"):
        validate_resource({"resourceType": "Account", "id": "synthetic"})


def test_hash_and_search_extraction_are_deterministic() -> None:
    resource = patient()
    reversed_resource = dict(reversed(resource.items()))
    assert content_hash(resource) == content_hash(reversed_resource)
    values = extract_search_values(resource)
    assert [(value.parameter, value.kind, value.system, value.value) for value in values] == [
        ("identifier", "token", "https://example.invalid/mrn", "SYNTHETIC-001"),
        ("name", "string", "", "synthetic"),
        ("name", "string", "", "example"),
        ("name", "string", "", "synthetic example"),
    ]


def test_primitive_metadata_and_extensions_are_retained_losslessly() -> None:
    resource = patient()
    resource["birthDate"] = "1980-01-01"
    resource["_birthDate"] = {
        "extension": [
            {
                "url": "https://example.invalid/fhir/StructureDefinition/synthetic-precision",
                "valueCode": "day",
            }
        ]
    }
    resource["extension"] = [
        {
            "url": "https://example.invalid/fhir/StructureDefinition/synthetic-marker",
            "valueBoolean": True,
        }
    ]
    assert validate_resource(resource, expected_type="Patient") == resource
