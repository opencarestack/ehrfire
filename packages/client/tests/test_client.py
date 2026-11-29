import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from ehrfire_client import Client, ClientError, TransportResponse
from ehrfire_client.validation import validate


def request():
    return {
        "schema_version": "1.0.0",
        "patient_id": "patient",
        "categories": ["demographics"],
        "resources": [{"resource_type": "Patient", "logical_id": "patient", "version": 1}],
    }


def response(tenant):
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "patient", "meta": {"versionId": "1"}}}
        ],
    }
    return {
        "schema_version": "1.0.0",
        "snapshot_id": str(uuid4()),
        "tenant_id": tenant,
        "purpose": "synthetic-demo",
        "correlation_id": str(uuid4()),
        "captured_at": datetime.now(UTC).isoformat(),
        "clinical_approved": False,
        "bundle": bundle,
        "content_hash": hashlib.sha256(
            json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "versions": [{**request()["resources"][0], "content_hash": "a" * 64}],
        "authority": {
            "workload_id": "synthetic",
            "delegation_id": str(uuid4()),
            "decisions": [
                {
                    "decision_id": str(uuid4()),
                    "policy_version": "synthetic/1",
                    "authority_revision": "1",
                }
            ],
        },
    }


class Transport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return self.response


def test_client_has_fixed_private_path_no_identity_claims_or_retries():
    tenant = str(uuid4())
    body = response(tenant)
    transport = Transport(
        TransportResponse(
            200, body, {"Content-Type": "application/json", "Cache-Control": "no-store"}
        )
    )
    assert Client(transport, tenant).create_snapshot(request()) == body
    assert len(transport.calls) == 1
    method, path, options = transport.calls[0]
    assert (method, path) == ("POST", "/internal/v1/clinical-snapshots")
    assert "Authorization" not in options["headers"]  # Authenticated adapter owns credentials.


@pytest.mark.parametrize(
    "failure",
    ["tenant", "hash", "versions", "approved", "schema", "extra", "media", "cache", "status"],
)
def test_response_failures_are_sanitized(failure):
    tenant = str(uuid4())
    body = response(tenant)
    headers = {"Content-Type": "application/json", "Cache-Control": "no-store"}
    status = 200
    if failure == "tenant":
        body["tenant_id"] = str(uuid4())
    if failure == "hash":
        body["content_hash"] = "b" * 64
    if failure == "versions":
        body["versions"][0]["version"] = 2
    if failure == "approved":
        body["clinical_approved"] = True
    if failure == "schema":
        body["schema_version"] = "2"
    if failure == "extra":
        body["sensitive"] = "SYNTHETIC private"
    if failure == "media":
        headers["Content-Type"] = "text/html"
    if failure == "cache":
        headers.pop("Cache-Control")
    if failure == "status":
        status = 403
    with pytest.raises(ClientError) as error:
        Client(Transport(TransportResponse(status, body, headers)), tenant).create_snapshot(
            request()
        )
    assert "SYNTHETIC" not in str(error.value)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "2"},
        {"principal": "forged"},
        {"resources": []},
        {"categories": ["demographics", "demographics"]},
    ],
)
def test_generated_contract_rejects_bad_requests_before_transport(change):
    transport = Transport(None)
    with pytest.raises(ValueError):
        Client(transport, str(uuid4())).create_snapshot({**request(), **change})
    assert not transport.calls


def test_draft_intents_are_shapes_not_activated_operations():
    validate(
        "TransparencyQueryDraft", {"schema_version": "1.0.0", "patient_id": "patient", "count": 1}
    )
    assert not hasattr(Client, "grant_access")
    assert not hasattr(Client, "promote_update")
