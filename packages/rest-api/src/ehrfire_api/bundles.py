"""Bounded synthetic Bundle protocol; domain mutations remain core-owned.

No conditional operations, PATCH, nested Bundles, cyclic creates or URI fetching.
Create retries use stable fullUrl UUIDs; stale update/delete retries conflict.
"""

import copy
import re
from dataclasses import replace
from uuid import UUID

from django.conf import settings
from django.http import Http404
from ehrfire_core.authorization import Action
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.fhir_store import services
from ehrfire_core.representation import resource_json
from ehrfire_core.transactions import atomic_repository
from ehrfire_fhir_r5.catalog import REST_TYPES
from ehrfire_fhir_r5.hybrid.policy import reference_inventory
from ehrfire_fhir_r5.registry import RESOURCE_MODELS, InvalidFHIRResource
from rest_framework.exceptions import APIException

from .fhir import (
    ETAG_PATTERN,
    FhirAPIView,
    authorization_for_request,
    fhir_response,
    operation_outcome,
    tenant_for_request,
)

URL = re.compile(
    r"(Patient|Encounter|Observation)(?:/([A-Za-z0-9.-]{1,64})(?:/_history/([1-9][0-9]*))?)?\Z"
)


def invalid():
    return InvalidFHIRResource("Unsupported or invalid bounded Bundle interaction")


class DeletedEntry(APIException):
    status_code = 410
    default_detail = "Transaction entry was not completed"


def prepare(entry):
    try:
        if type(entry) is not dict or set(entry) - {"fullUrl", "resource", "request"}:
            raise invalid()
        request = entry["request"]
        if type(request) is not dict or set(request) - {"method", "url", "ifMatch"}:
            raise invalid()
        match = URL.fullmatch(request["url"])
        if match is None:
            raise invalid()
        kind, logical_id, version = match.groups()
        method = request["method"]
        if kind not in REST_TYPES or method not in {"GET", "POST", "PUT", "DELETE"}:
            raise invalid()
        payload = copy.deepcopy(entry.get("resource"))
        full_url = entry.get("fullUrl")
        if method == "POST":
            if (
                logical_id
                or "ifMatch" in request
                or type(payload) is not dict
                or type(full_url) is not str
                or not full_url.startswith("urn:uuid:")
            ):
                raise invalid()
            allocated = str(UUID(full_url.removeprefix("urn:uuid:")))
            if full_url != "urn:uuid:" + allocated:
                raise invalid()
            logical_id = payload.setdefault("id", allocated)
        else:
            if not logical_id or full_url is not None or (version and method != "GET"):
                raise invalid()
        if method in {"POST", "PUT"}:
            if (
                type(payload) is not dict
                or payload.get("resourceType") != kind
                or payload.get("id") != logical_id
            ):
                raise invalid()
            RESOURCE_MODELS[kind].model_validate(payload)
        elif payload is not None:
            raise invalid()
        expected = None
        if method in {"PUT", "DELETE"}:
            tag = ETAG_PATTERN.fullmatch(request.get("ifMatch", ""))
            if tag is None:
                raise invalid()
            expected = int(tag["version"])
        elif "ifMatch" in request:
            raise invalid()
        if (version and not 1 <= int(version) <= 2147483647) or (
            expected and expected > 2147483647
        ):
            raise invalid()
        return {
            "method": method,
            "kind": kind,
            "id": logical_id,
            "version": int(version) if version else None,
            "expected": expected,
            "payload": payload,
            "full_url": full_url,
        }
    except ValueError, KeyError, TypeError:
        raise invalid() from None


def resolve_urns(entries, *, batch=False):
    urls = {entry["full_url"]: index for index, entry in enumerate(entries) if entry["full_url"]}
    local = {
        f"{entry['kind']}/{entry['id']}": index
        for index, entry in enumerate(entries)
        if entry["method"] == "POST"
    }
    if len(urls) != sum(bool(entry["full_url"]) for entry in entries):
        raise invalid()
    writes = [(entry["kind"], entry["id"]) for entry in entries if entry["method"] != "GET"]
    if len(writes) != len(set(writes)):
        raise invalid()
    dependencies = {i: set() for i in range(len(entries))}
    for index, entry in enumerate(entries):
        if entry["payload"] is None:
            continue
        for reference in reference_inventory(entry["payload"]):
            original = reference.original.get("reference", "")
            target = urls.get(original) if original.startswith("urn:") else local.get(original)
            if original.startswith("urn:") and target is None:
                raise invalid()
            if target is None:
                continue
            if batch:
                raise invalid()
            if target != index:
                dependencies[index].add(target)
            if original in urls:
                container = entry["payload"]
                for token in re.findall(r"[A-Za-z][A-Za-z0-9]*|\d+", reference.source_path)[1:]:
                    container = (
                        container[int(token)] if isinstance(container, list) else container[token]
                    )
                container["reference"] = f"{entries[target]['kind']}/{entries[target]['id']}"
    order, pending = [], set(dependencies)
    rank = {"DELETE": 0, "POST": 1, "PUT": 2, "GET": 3}
    while pending:
        ready = [i for i in pending if not dependencies[i] & pending]
        if not ready:
            raise invalid()
        first = min(
            ready, key=lambda i: (rank[entries[i]["method"]], entries[i]["kind"], entries[i]["id"])
        )
        order.append(first)
        pending.remove(first)
    return order


def execute(entry, tenant, template):
    method, kind, logical_id = entry["method"], entry["kind"], entry["id"]
    action = {
        "POST": Action.CREATE,
        "PUT": Action.UPDATE,
        "DELETE": Action.DELETE,
        "GET": Action.VREAD if entry["version"] else Action.READ,
    }[method]
    arguments = {
        "tenant": tenant,
        "resource_type": kind,
        "authorization": replace(
            template,
            action=action,
            resource_type=kind,
            logical_id=logical_id,
            version=entry["version"],
        ),
    }
    if method == "POST":
        stored = services.create_resource(
            **arguments,
            payload=entry["payload"],
            idempotency_key="bundle:" + entry["full_url"].removeprefix("urn:uuid:"),
        ).version
        code = "201"
    else:
        arguments["logical_id"] = logical_id
        if method == "PUT":
            stored = services.update_resource(
                **arguments, payload=entry["payload"], expected_version=entry["expected"]
            )
        elif method == "DELETE":
            stored = services.delete_resource(**arguments, expected_version=entry["expected"])
        elif entry["version"]:
            stored = services.read_resource_version(**arguments, version=entry["version"])
        else:
            stored = services.read_resource(**arguments)
        code = "204" if method == "DELETE" else "410" if stored.is_deleted else "200"
    response = {
        "status": code,
        "etag": f'W/"{stored.version}"',
        "lastModified": stored.recorded_at.isoformat(),
        "location": f"{kind}/{logical_id}/_history/{stored.version}",
    }
    return {
        "response": response,
        **({"resource": resource_json(stored)} if not stored.is_deleted else {}),
    }


def error_entry(error):
    code = (
        403
        if isinstance(error, AccessDenied)
        else 404
        if isinstance(error, services.ResourceNotFound)
        else 412
        if isinstance(error, services.VersionConflict)
        else 409
        if isinstance(error, services.ResourceConflict)
        else 400
        if isinstance(error, (InvalidFHIRResource, services.UnsupportedSearch))
        else 500
    )
    return {
        "response": {
            "status": str(code),
            "outcome": operation_outcome("processing", "Bundle entry was not completed"),
        }
    }


class BundleView(FhirAPIView):
    def initial(self, request, *args, **kwargs):
        if getattr(settings, "EHRFIRE_BUNDLES_ENABLED", False) is not True:
            raise Http404
        return super().initial(request, *args, **kwargs)

    def post(self, request):
        payload = request.data
        if (
            type(payload) is not dict
            or set(payload) != {"resourceType", "type", "entry"}
            or payload["resourceType"] != "Bundle"
            or payload["type"] not in {"batch", "transaction"}
            or type(payload["entry"]) is not list
            or not 1 <= len(payload["entry"]) <= 20
            or request.query_params
            or "Idempotency-Key" in request.headers
        ):
            raise invalid()
        tenant = tenant_for_request(request)
        template = authorization_for_request(request, Action.SEARCH, "Patient")
        output = [None] * len(payload["entry"])
        if payload["type"] == "transaction":
            entries = [prepare(entry) for entry in payload["entry"]]
            order = resolve_urns(entries)
            with atomic_repository():
                for index in order:
                    output[index] = execute(entries[index], tenant, template)
                    if int(output[index]["response"]["status"]) >= 400:
                        # A tombstone read is not a successful transaction entry.
                        raise DeletedEntry()
        else:
            # No URN substitution or cross-entry dependencies in a batch.
            prepared = []
            for raw in payload["entry"]:
                try:
                    prepared.append(prepare(raw))
                except InvalidFHIRResource:
                    prepared.append(None)
            for index, raw in enumerate(payload["entry"]):
                try:
                    entry = prepare(raw)
                    peers = [other for i, other in enumerate(prepared) if i != index and other]
                    if any(
                        (other["kind"], other["id"]) == (entry["kind"], entry["id"])
                        and (other["method"] != "GET" or entry["method"] != "GET")
                        for other in peers
                    ):
                        raise invalid()
                    peer_creates = {
                        f"{other['kind']}/{other['id']}"
                        for other in peers
                        if other["method"] == "POST"
                    }
                    if entry["payload"] and any(
                        ref.original.get("reference", "").startswith("urn:")
                        or ref.original.get("reference") in peer_creates
                        for ref in reference_inventory(entry["payload"])
                    ):
                        raise invalid()
                    with atomic_repository():
                        output[index] = execute(entry, tenant, template)
                except Exception as error:
                    output[index] = error_entry(error)
        return fhir_response(
            {"resourceType": "Bundle", "type": payload["type"] + "-response", "entry": output}
        )
