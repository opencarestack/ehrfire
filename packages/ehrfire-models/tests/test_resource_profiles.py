import copy
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from ehrfire_fhir_r5 import catalog
from ehrfire_fhir_r5.profiles import (
    BASE_PROFILES,
    DEFAULT_REGISTRY,
    Binding,
    Invariant,
    Profile,
    ProfileRegistry,
    ProfileRejected,
)
from ehrfire_fhir_r5.registry import InvalidFHIRResource, validate_candidate, validate_resource
from ehrfire_fhir_r5.terminology import (
    Coding,
    TerminologyPin,
    TerminologyUnavailable,
    ValidationRequest,
    ValidationResult,
    validate_binding,
)

FIXTURES = json.loads((Path(__file__).parent / "fixtures/m05-resource-candidates.json").read_text())


@pytest.mark.parametrize("payload", FIXTURES, ids=lambda value: value["resourceType"])
def test_candidates_are_lossless_structure_only(payload):
    result = validate_candidate(payload)
    assert result == payload
    assert result is not payload
    evidence = DEFAULT_REGISTRY.validate(result)
    assert evidence["clinical_approved"] is False
    assert evidence["official_validator"] == "not-executed"
    if payload["resourceType"] in catalog.CANDIDATE_TYPES:
        with pytest.raises(InvalidFHIRResource, match="Unsupported"):
            validate_resource(payload)
    else:
        assert validate_resource(payload) == payload


@pytest.mark.parametrize(
    "profile",
    [
        "https://example.invalid/unapproved-sensitive-profile|1",
        "http://hl7.org/fhir/StructureDefinition/Patient|4.0.1",
        "http://hl7.org/fhir/StructureDefinition/Observation|5.0.0",
    ],
)
def test_unknown_or_incompatible_claims_fail_without_echoing_input(profile):
    with pytest.raises(InvalidFHIRResource) as error:
        validate_resource({"resourceType": "Patient", "meta": {"profile": [profile]}})
    assert profile not in str(error.value)


def test_unversioned_base_is_resolved_but_not_custom_profile():
    base = "http://hl7.org/fhir/StructureDefinition/Patient"
    for key in (base, base + "|5.0.0"):
        assert validate_resource({"resourceType": "Patient", "meta": {"profile": [key]}})
    with pytest.raises(InvalidFHIRResource):
        validate_resource({"resourceType": "Patient", "meta": None})


def test_required_and_must_support_are_distinct_and_overlays_only_narrow():
    custom = Profile(
        "https://example.invalid/profile/demo",
        "1",
        "Patient",
        required_paths=("active",),
        must_support_paths=("birthDate",),
        permitted_extensions=("https://example.invalid/allowed",),
    )
    narrower = Profile(
        "https://example.invalid/profile/overlay",
        "1",
        "Patient",
        required_paths=("name.family",),
        permitted_extensions=(),
    )
    registry = ProfileRegistry((*BASE_PROFILES, custom, narrower))
    payload = {"resourceType": "Patient", "active": False}
    report = registry.validate(payload, required=(custom.key,))
    assert custom.key in report["profiles"]  # False is present; Must Support isn't cardinality.
    with pytest.raises(ProfileRejected):
        registry.validate(payload, required=(custom.key,), overlays=(narrower.key,))
    payload["name"] = [{"family": "SYNTHETIC"}]
    registry.validate(payload, required=(custom.key,), overlays=(narrower.key,))
    payload["extension"] = [{"url": "https://example.invalid/allowed", "valueBoolean": True}]
    registry.validate(payload, required=(custom.key,))
    with pytest.raises(ProfileRejected):
        registry.validate(payload, required=(custom.key,), overlays=(narrower.key,))
    with pytest.raises(ProfileRejected):
        registry.validate({"resourceType": "Patient"}, required=(custom.canonical,))


def test_known_invariant_vocabulary_and_registration_are_strict():
    custom = Profile(
        "https://example.invalid/profile/invariant",
        "1",
        "Patient",
        invariants=(Invariant("requires", ("birthDate", "active")),),
    )
    registry = ProfileRegistry((*BASE_PROFILES, custom))
    with pytest.raises(ProfileRejected):
        registry.validate({"resourceType": "Patient", "birthDate": "2000"}, required=(custom.key,))
    with pytest.raises(ProfileRejected):
        ProfileRegistry((custom, custom))
    with pytest.raises(ProfileRejected):
        replace(custom, invariants=(Invariant("arbitrary-fhirpath", ("a", "b")),))
    with pytest.raises(ProfileRejected):
        replace(custom, fhir_release="4.0.1")


@pytest.mark.parametrize(
    "extra",
    [
        {"implicitRules": "https://example.invalid/unsupported"},
        {
            "modifierExtension": [
                {"url": "https://example.invalid/unsupported", "valueBoolean": True}
            ]
        },
        {
            "text": {
                "status": "generated",
                "div": '<div xmlns="http://www.w3.org/1999/xhtml"><script>bad</script></div>',
            }
        },
    ],
)
def test_uninterpreted_modifier_rules_and_active_narratives_are_rejected(extra):
    with pytest.raises(InvalidFHIRResource):
        validate_resource({"resourceType": "Patient", **extra})


def request():
    return ValidationRequest(
        Coding("urn:example:synthetic", "1", "DEMO"),
        "https://example.invalid/ValueSet/demo",
        "1",
        TerminologyPin("synthetic-fixture", "1", "a" * 64, "synthetic-test-only"),
    )


@pytest.mark.parametrize(
    "failure", ["missing", "exception", "false", "string", "mismatch", "expired", "unknown-schema"]
)
def test_required_terminology_failures_deny_and_redact(failure):
    value = request()
    result = ValidationResult(
        value.fingerprint, True, "synthetic-validator/1", datetime.now(UTC) + timedelta(minutes=1)
    )
    provider = Mock()
    if failure == "missing":
        provider = None
    elif failure == "exception":
        provider.validate.side_effect = RuntimeError("sensitive provider response")
    else:
        changes = {
            "false": {"valid": False},
            "string": {"valid": "true"},
            "mismatch": {"request_fingerprint": "wrong"},
            "expired": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
            "unknown-schema": {"schema_version": "2"},
        }
        provider.validate.return_value = replace(result, **changes[failure])
    with pytest.raises(
        TerminologyUnavailable, match=r"^Required terminology validation is unavailable$"
    ):
        validate_binding(value, provider)


def test_pinned_coding_binding_preserves_display_and_text():
    value = request()
    profile = Profile(
        "https://example.invalid/profile/coding",
        "1",
        "Observation",
        bindings=(Binding("code.coding", value.value_set, value.value_set_version, value.pin),),
    )
    registry = ProfileRegistry((*BASE_PROFILES, profile))
    payload = {
        "resourceType": "Observation",
        "code": {
            "text": "SYNTHETIC original text",
            "coding": [
                {
                    "system": value.coding.system,
                    "version": "1",
                    "code": "DEMO",
                    "display": "Original display",
                }
            ],
        },
    }
    original = copy.deepcopy(payload)
    with pytest.raises(TerminologyUnavailable):
        registry.validate(payload, required=(profile.key,))
    provider = Mock()
    provider.validate.side_effect = lambda req: ValidationResult(
        req.fingerprint, True, "synthetic/1", datetime.now(UTC) + timedelta(seconds=30)
    )
    report = registry.validate(payload, required=(profile.key,), provider=provider)
    assert report["terminology_receipts"]
    assert report["clinical_approved"] is False
    assert payload == original
    assert not hasattr(provider.validate.call_args.args[0].coding, "display")
    with pytest.raises(ValueError):
        replace(value.pin, license_review_id="")
    with pytest.raises(ValueError):
        replace(value.pin, version="latest")


def test_support_matrix_is_packaged_current_and_never_claims_clinical_acceptance():
    path = Path(catalog.__file__).with_name("resource-support.json")
    assert json.loads(path.read_text()) == catalog.support_matrix()
    rows = {item["resource_type"]: item for item in catalog.support_matrix()["resources"]}
    assert all(not row["clinical_ready"] for row in rows.values())
    assert all(
        rows[kind]["rest"] == "disabled"
        for kind in catalog.FOUNDATION_TYPES + catalog.CANDIDATE_TYPES
    )
    assert all(rows[kind]["repository"] == "disabled" for kind in catalog.CANDIDATE_TYPES)


@pytest.mark.parametrize(
    "change",
    [
        {"canonical": None},
        {"version": "1.*"},
        {"version": 1},
        {"required_paths": []},
        {"permitted_extensions": (None,)},
        {"bindings": (Binding("code.coding", "urn:example:synthetic", "latest", request().pin),)},
        {"bindings": (Binding("code.coding", "urn:example:synthetic", "1", None),)},
    ],
)
def test_malformed_profile_registration_fails_closed(change):
    profile = Profile("https://example.invalid/StructureDefinition/synthetic", "1", "Patient")
    with pytest.raises(ProfileRejected):
        replace(profile, **change)


@pytest.mark.parametrize("version", ["latest", "*", "1.*", ">=1", "^1", "~1", "1|2", None, 1])
def test_terminology_pins_cannot_be_floating_or_malformed(version):
    with pytest.raises(ValueError):
        replace(request().pin, version=version)


@pytest.mark.parametrize("kind", catalog.CANDIDATE_TYPES)
def test_candidate_structure_has_negative_fixtures(kind):
    with pytest.raises(InvalidFHIRResource):
        validate_candidate(
            {"resourceType": kind, "status": "not-a-valid-r5-status", "unknown": True}
        )
