"""Explicit resource capability stages, independent of Django and private policy.

Presence of a Python model is not a persistence, REST or clinical release grant.
Changing a stage requires corresponding migrations/contracts/tests and evidence.
"""

CATALOG_VERSION = "ehrfire.resources/1.0.0"
REST_TYPES = ("Patient", "Encounter", "Observation")
FOUNDATION_TYPES = ("RelatedPerson", "Practitioner", "PractitionerRole", "Organization", "Location")
REPOSITORY_TYPES = REST_TYPES + FOUNDATION_TYPES
CANDIDATE_TYPES = (
    "Appointment",
    "EpisodeOfCare",
    "Condition",
    "AllergyIntolerance",
    "Procedure",
    "DocumentReference",
)
VALIDATION_TYPES = REPOSITORY_TYPES + CANDIDATE_TYPES
DEFERRED_TYPES = (
    "ServiceRequest",
    "DiagnosticReport",
    "Specimen",
    "ImagingStudy",
    "Medication",
    "MedicationRequest",
    "MedicationStatement",
    "CarePlan",
    "Consent",
    "Provenance",
    "AuditEvent",
    "CapabilityStatement",
    "OperationOutcome",
    "Bundle",
)

# Bounded implementation parameters, not a full official SearchParameter package.
SEARCH_PARAMETERS = {
    "Patient": {"identifier": "token", "name": "string"},
    "Encounter": {"date": "date", "subject": "reference"},
    "Observation": {"code": "token", "date": "date", "subject": "reference"},
    "RelatedPerson": {"identifier": "token", "name": "string", "patient": "reference"},
    "Practitioner": {"identifier": "token", "name": "string"},
    "PractitionerRole": {
        "identifier": "token",
        "practitioner": "reference",
        "organization": "reference",
        "location": "reference",
    },
    "Organization": {"identifier": "token", "name": "string", "partof": "reference"},
    "Location": {
        "identifier": "token",
        "name": "string",
        "organization": "reference",
        "partof": "reference",
    },
}


def support_matrix() -> dict:
    rows = []
    for kind in VALIDATION_TYPES + DEFERRED_TYPES:
        stored = kind in REPOSITORY_TYPES
        rows.append(
            {
                "resource_type": kind,
                "base_profile": f"http://hl7.org/fhir/StructureDefinition/{kind}|5.0.0",
                "structural_validation": "diagnostic" if kind in VALIDATION_TYPES else "pending",
                "repository": "synthetic-experiment" if stored else "disabled",
                "rest": "retained-experiment" if kind in REST_TYPES else "disabled",
                "internal_representation": {
                    "Provenance": "version-evidence-experiment",
                    "AuditEvent": "access-mutation-evidence-experiment",
                    "CapabilityStatement": "metadata-response-experiment",
                    "OperationOutcome": "error-response-experiment",
                    "Bundle": "search-history-snapshot-and-disabled-transaction-experiment",
                }.get(kind, "none"),
                "generated_persistence": "unaccepted-experiment"
                if kind in ("Patient", "Observation")
                else "pending",
                "round_trip": "diagnostic-json" if stored else "pending",
                "authorization": "default-deny-tested" if stored else "pending",
                "search": SEARCH_PARAMETERS.get(kind, {}),
                "history": "diagnostic" if stored else "pending",
                "profiles_and_invariants": "base-structure-only"
                if kind in VALIDATION_TYPES
                else "pending",
                "terminology": "not-approved",
                "official_conformance": "not-established",
                "clinical_ready": False,
            }
        )
    return {
        "schema_version": "1.0.0",
        "catalog_version": CATALOG_VERSION,
        "fhir_release": "5.0.0",
        "scope": "synthetic-only",
        "resources": rows,
    }
