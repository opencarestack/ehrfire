"""Tests for FHIR reference classification and narrative validation."""

import pytest
from ehrfire_fhir_r5.hybrid.narrative import render_escaped_narrative, validate_narrative
from ehrfire_fhir_r5.hybrid.references import classify_reference
from ehrfire_fhir_r5.registry import InvalidFHIRResource, validate_resource


@pytest.mark.parametrize(
    ("value", "form", "target", "version"),
    [
        ({"reference": "Patient/synthetic"}, "relative", "synthetic", None),
        ({"reference": "Observation/synthetic/_history/7"}, "versioned-relative", "synthetic", "7"),
        ({"reference": "https://example.invalid/fhir/Patient/synthetic"}, "absolute", None, None),
        ({"reference": "#synthetic"}, "contained", "synthetic", None),
        (
            {"identifier": {"system": "https://example.invalid", "value": "synthetic"}},
            "logical",
            None,
            None,
        ),
        ({"reference": "urn:uuid:12345678-1234-4234-8234-123456789abc"}, "urn", None, None),
        ({"reference": "../Patient/synthetic"}, "unresolved", None, None),
        ({"display": "Synthetic"}, "unresolved", None, None),
    ],
)
def test_reference_forms_are_preserved_but_never_resolved(value, form, target, version):
    result = classify_reference(value, source_path="Observation.subject")
    assert result.original == value
    assert result.form == form
    assert result.logical_id == target
    assert result.version == version
    assert result.resolution == "unresolved"
    value["display"] = "modified"
    assert result.original.get("display") != "modified"


@pytest.mark.parametrize(
    "xhtml",
    [
        '<div xmlns="http://www.w3.org/1999/xhtml"><script>alert(1)</script></div>',
        '<div><img src="https://example.invalid/tracker" onerror="alert(1)"></div>',
        '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><div>&e;</div>',
        '<div><a href="javascript:alert(1)">click</a><svg onload="alert(1)"/></div>',
    ],
)
def test_narrative_preview_is_escaped_data_not_active_html(xhtml):
    rendered = render_escaped_narrative(xhtml)
    assert "<" not in rendered and ">" not in rendered
    assert "&lt;" in rendered
    with pytest.raises(ValueError):
        validate_narrative(xhtml)
    with pytest.raises(InvalidFHIRResource):
        validate_resource(
            {
                "resourceType": "Patient",
                "id": "synthetic",
                "text": {"status": "generated", "div": xhtml},
            }
        )


def test_absolute_version_hint_does_not_become_a_local_identity():
    ref = classify_reference(
        {"reference": "https://example.invalid/fhir/Observation/synthetic/_history/3"},
        source_path="Observation.derivedFrom[0]",
    )
    assert ref.form == "versioned-absolute" and ref.version == "3"
    assert ref.logical_id is None and ref.target_type is None
    assert ref.resolution == "unresolved"
