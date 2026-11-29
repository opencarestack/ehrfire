from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest
from ehrfire_fhir_r5.hybrid import wire
from ehrfire_fhir_r5.hybrid.generation import check_artifacts, generate
from ehrfire_fhir_r5.hybrid.mapping import from_projection, to_projection
from ehrfire_fhir_r5.hybrid.narrative import render_escaped_narrative, validate_narrative
from ehrfire_fhir_r5.hybrid.policy import compiled_policy, reference_inventory, validate_snapshot
from ehrfire_fhir_r5.hybrid.references import classify_reference

PACKAGE = Path(__file__).parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("filename", ["patient-hybrid.json", "observation-hybrid.json"])
def test_lossless_selected_projection_and_residual_content(filename):
    value = wire.loads((FIXTURES / filename).read_text())
    validate_snapshot(value)
    kind = value["resourceType"]
    projection = to_projection(value, kind, path=kind)
    restored = from_projection(projection, kind, path=kind)
    assert wire.dumps(restored) == wire.dumps(value)
    assert all(r.resolution == "unresolved" for r in reference_inventory(value))
    if kind == "Observation":
        assert projection.value_choice == "valueQuantity"
        assert projection.component[1].value_choice == "valueString"
        assert projection.component[1].value_has_value is False
        assert projection.value_quantity.value_lexeme == "1234567890.123456789012345678900"
    else:
        assert projection.deceased_has_value and projection.deceased_boolean is False
        assert projection.birth_date == "1980"
        assert projection.name[0].given == ["Synthetic", None, "Third"]


@pytest.mark.parametrize(
    "value", ['{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}', '{"a":[[[[[[', '{"a":1} trailing']
)
def test_strict_json_rejects_ambiguous_inputs(value):
    with pytest.raises(wire.InvalidSnapshot):
        wire.loads(value)


def test_decimal_and_number_types_do_not_silently_round():
    value = wire.loads('{"value":1.2300000000000000000001,"count":123,"zero":-0.00}')
    assert isinstance(value["value"], Decimal)
    assert type(value["count"]) is int
    assert wire.dumps(value) == '{"count":123,"value":1.2300000000000000000001,"zero":-0.00}'
    with pytest.raises(wire.InvalidSnapshot, match="binary floats"):
        wire.dumps({"value": 1.23})
    cyclic = {}
    cyclic["nested"] = cyclic
    with pytest.raises(wire.InvalidSnapshot):
        wire.dumps(cyclic)


@pytest.mark.parametrize(
    "patch",
    [
        {"deceasedBoolean": True, "deceasedDateTime": "2020-01-01"},
        {
            "deceasedBoolean": True,
            "_deceasedDateTime": {
                "extension": [{"url": "https://example.invalid/x", "valueCode": "unknown"}]
            },
        },
        {"active": None},
        {"name": []},
        {"name": [{}]},
        {"name": [{"given": [None]}]},
        {"meta": {"profile": ["https://example.invalid/unapproved"]}},
        {"unknown": "synthetic"},
        {"contained": [{"resourceType": "Organization", "id": "synthetic"}]},
    ],
)
def test_invalid_or_unapproved_shapes_fail_closed(patch):
    value = {"resourceType": "Patient", "id": "synthetic", **patch}
    with pytest.raises(wire.InvalidSnapshot):
        validate_snapshot(value)


def test_primitive_extension_suffix_padding_does_not_rewrite_input():
    value = {
        "resourceType": "Patient",
        "id": "synthetic",
        "name": [
            {
                "given": ["First", "Second"],
                "_given": [
                    {
                        "extension": [
                            {"url": "https://example.invalid/x", "valueString": "synthetic"}
                        ]
                    }
                ],
            }
        ],
    }
    validate_snapshot(value)
    projected = to_projection(value, "Patient", path="Patient")
    assert from_projection(projected, "Patient", path="Patient") == value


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
    with pytest.raises(wire.InvalidSnapshot):
        validate_snapshot(
            {
                "resourceType": "Patient",
                "id": "synthetic",
                "text": {"status": "generated", "div": xhtml},
            }
        )


def test_policy_is_explicit_and_generated_code_is_current():
    policy = compiled_policy()
    assert policy["resources"] == ["Patient", "Observation"]
    assert "contained" in policy["models"]["Patient"]["preserved"]
    assert "_given" in policy["models"]["HumanName"]["preserved"]
    lock = json.loads((PACKAGE / "fhir-package-lock.json").read_text())
    generated = generate(lock=lock, diagnostic=True)
    committed = PACKAGE / "src" / "ehrfire_fhir_r5" / "generated"
    assert generated.source == (committed / "models.py").read_text()
    assert generated == generate(lock=lock, diagnostic=True)
    assert generated.manifest["hybrid"]["accepted_inputs"] is False
    assert generated.manifest["source_metadata"]["policy"]["sha256"] == policy["sha256"]
    # Whole manifests also bind runtime versions; full --check is an exact-matrix job.
    assert (
        json.loads((committed / "manifest.json").read_text())["source_sha256"] == generated.sha256
    )
    with pytest.raises(ValueError, match="integrity"):
        generate(lock=lock)


def test_drift_detection_and_reviewable_upgrade(tmp_path):
    from pydantic_djmodel.compiler import diff_manifests
    from pydantic_djmodel.compiler.diff import migration_proposal

    lock = json.loads((PACKAGE / "fhir-package-lock.json").read_text())
    generated = generate(lock=lock, diagnostic=True)
    source, manifest = tmp_path / "models.py", tmp_path / "manifest.json"
    generated.write(source, manifest)
    assert check_artifacts(generated, source, manifest)
    source.write_text(source.read_text() + "# tamper\n")
    assert not check_artifacts(generated, source, manifest)
    changed = copy.deepcopy(generated.manifest)
    changed["models"][0]["fields"][0]["target_name"] = "renamed"
    proposal = migration_proposal(diff_manifests(generated.manifest, changed))
    assert proposal["requires_human_approval"] and not proposal["applies_migrations"]
    assert any(item["action"] == "review-rename" for item in proposal["proposals"])


def test_absolute_version_hint_does_not_become_a_local_identity():
    ref = classify_reference(
        {"reference": "https://example.invalid/fhir/Observation/synthetic/_history/3"},
        source_path="Observation.derivedFrom[0]",
    )
    assert ref.form == "versioned-absolute" and ref.version == "3"
    assert ref.logical_id is None and ref.target_type is None
    assert ref.resolution == "unresolved"
