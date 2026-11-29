"""No implicit credentials, retries, redirects, logging or retained clinical state."""

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from .generated import SnapshotRequest, SnapshotResponse
from .validation import validate


class ClientError(RuntimeError):
    def __init__(self, status=0):
        self.status = status
        super().__init__(f"EHRFire request failed ({status})")


@dataclass(frozen=True)
class TransportResponse:
    status: int
    body: dict
    headers: dict[str, str]


class Transport(Protocol):
    """Reviewed adapter owns workload credentials, fixed origin, TLS and timeouts.

    It must bound response bytes, reject redirects and never log body/credentials.
    No implementation or network integration is included with this package.
    """

    def request(
        self, method: str, path: str, *, headers: dict, json: dict
    ) -> TransportResponse: ...


class Client:
    def __init__(self, transport: Transport, tenant_id: str):
        self.transport = transport
        self.tenant_id = str(UUID(tenant_id))

    def create_snapshot(self, request: SnapshotRequest) -> SnapshotResponse:
        validate("SnapshotRequest", request)
        try:
            result = self.transport.request(
                "POST",
                "/internal/v1/clinical-snapshots",
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "X-EHRFIRE-Tenant-ID": self.tenant_id,
                },
                json=request,
            )
        except Exception:
            raise ClientError() from None
        try:
            if type(result) is not TransportResponse or result.status != 200:
                raise ClientError(result.status if type(result) is TransportResponse else 0)
            headers = {key.lower(): value for key, value in result.headers.items()}
            if headers.get("content-type", "").split(";")[
                0
            ] != "application/json" or "no-store" not in headers.get("cache-control", ""):
                raise ClientError(result.status)
            validate("SnapshotResponse", result.body)
            body = result.body
            expected = hashlib.sha256(
                json.dumps(
                    body["bundle"], ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
            ).hexdigest()
            if body["tenant_id"] != self.tenant_id or body["content_hash"] != expected:
                raise ClientError(result.status)
            if [
                {key: ref[key] for key in ("resource_type", "logical_id", "version")}
                for ref in body["versions"]
            ] != request["resources"]:
                raise ClientError(result.status)
            entries = body["bundle"].get("entry", [])
            if body["bundle"]["type"] != "collection" or len(entries) != len(request["resources"]):
                raise ClientError(result.status)
            for entry, ref in zip(entries, request["resources"], strict=True):
                resource = entry["resource"]
                if (resource["resourceType"], resource["id"], resource["meta"]["versionId"]) != (
                    ref["resource_type"],
                    ref["logical_id"],
                    str(ref["version"]),
                ):
                    raise ClientError(result.status)
            return body
        except Exception:
            raise ClientError(result.status if type(result) is TransportResponse else 0) from None
