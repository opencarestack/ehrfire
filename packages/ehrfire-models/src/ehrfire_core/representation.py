"""Transport representation, never a rewrite of immutable source JSON/hashes."""

from copy import deepcopy


def resource_json(version):
    if version.is_deleted:
        raise ValueError("A tombstone has no resource representation")
    payload = deepcopy(version.payload)
    if not isinstance(payload.get("meta"), dict):
        payload["meta"] = {}
    payload["meta"].update(
        {
            "versionId": str(version.version),
            "lastUpdated": version.recorded_at.isoformat().replace("+00:00", "Z"),
        }
    )
    return payload
