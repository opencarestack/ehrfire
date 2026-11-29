"""Version-linked native assertions, never verified identities or access grants."""

import re

from .models import FhirRelationshipIndex

# Each rule fixes source path, semantic category and target type. Unreviewed paths
# stay in the generic reference inventory rather than becoming authority facts.
RULES = {
    "RelatedPerson.patient": ("patient-subject", ("Patient",)),
    "Encounter.subject": ("patient-subject", ("Patient",)),
    "Observation.subject": ("patient-subject", ("Patient",)),
    "Patient.managingOrganization": ("custodian-assertion", ("Organization",)),
    "Patient.generalPractitioner[]": (
        "care-assertion",
        ("Practitioner", "PractitionerRole", "Organization"),
    ),
    "PractitionerRole.practitioner": ("practitioner-assertion", ("Practitioner",)),
    "PractitionerRole.organization": ("organization-assertion", ("Organization",)),
    "PractitionerRole.location[]": ("location-assertion", ("Location",)),
    "Location.managingOrganization": ("custodian-assertion", ("Organization",)),
    "Location.partOf": ("part-of", ("Location",)),
    "Organization.partOf": ("part-of", ("Organization",)),
}


def manifest(version, resolutions):
    records = []
    if version.is_deleted:
        return records
    if version.resource.resource_type == "Patient":
        records.append({"path": "Patient.id", "kind": "patient-subject", "target": str(version.pk)})
    for value, status, target in resolutions:
        rule = RULES.get(re.sub(r"\[\d+\]", "[]", value.source_path))
        if rule is None or status not in {"self", "resolved-at-write"}:
            continue
        target = version if status == "self" else target
        if target.resource.resource_type not in rule[1]:
            from ehrfire_fhir_r5.registry import InvalidFHIRResource

            raise InvalidFHIRResource("Relationship target type is not supported")
        records.append({"path": value.source_path, "kind": rule[0], "target": str(target.pk)})
    return sorted(records, key=lambda value: (value["path"], value["kind"]))


def index_relationships(version, resolutions):
    for item in manifest(version, resolutions):
        FhirRelationshipIndex.objects.create(
            version=version,
            source_path=item["path"],
            kind=item["kind"],
            target_version_id=item["target"],
        )


def verify_relationships(version):
    from .integrity import IntegrityFailure, digest

    expected = version.envelope.get("relationship_index_hash")
    if expected is None:  # Retained M04/legacy rows are not retro-attested.
        return
    actual = sorted(
        [
            {"path": item.source_path, "kind": item.kind, "target": str(item.target_version_id)}
            for item in version.relationships.all()
        ],
        key=lambda value: (value["path"], value["kind"]),
    )
    if expected != digest({"relationships": actual}):
        raise IntegrityFailure()
