"""Strict, bounded official-package inspection; never extract or execute archives."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path, PurePosixPath

EXPECTED = {
    "canonical": "http://hl7.org/fhir",
    "fhir_version": "5.0.0",
    "license": "CC0-1.0",
    "name": "hl7.fhir.r5.core",
    "registry": "https://packages.fhir.org",
    "version": "5.0.0",
}
PYTHON_MODELS = {"distribution": "fhir.resources", "fhir_version": "5.0.0", "version": "8.3.0"}
MAX_ARCHIVE = 100_000_000
MAX_EXPANDED = 1_000_000_000
MAX_MEMBER = 50_000_000


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def read_json(content):
    def invalid_constant(value):
        raise ValueError("Non-finite JSON number")

    return json.loads(content, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def validate_lock(lock: dict, *, strict: bool = False) -> dict:
    if not isinstance(lock, dict) or lock.get("schema_version") != "1.0.0":
        raise ValueError("Unsupported FHIR package-lock schema")
    packages = lock.get("packages")
    if not isinstance(packages, list) or len(packages) != 1:
        raise ValueError("Exactly one R5 core package is required")
    core = packages[0]
    if not isinstance(core, dict) or any(core.get(k) != v for k, v in EXPECTED.items()):
        raise ValueError("Unexpected core package identity/version/license")
    if lock.get("python_models") != PYTHON_MODELS:
        raise ValueError("Python FHIR models must remain exactly pinned")
    integrity = core.get("integrity")
    if integrity is None:
        if strict or core.get("integrity_status") != "unresolved-network-unavailable":
            raise ValueError("Official R5 artifact integrity is unresolved")
    elif (
        not isinstance(integrity, str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", integrity)
        or core.get("integrity_status") != "verified-local-artifact"
    ):
        raise ValueError("Invalid R5 artifact integrity record")
    return core


def inspect_archive(path: Path, *, definitions: tuple[str, ...] = ()) -> dict:
    """Inspect regular package members, metadata and optional base definitions."""
    if not path.is_file() or path.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Missing or oversized FHIR archive")
    content = path.read_bytes()
    if len(content) > MAX_ARCHIVE:
        raise ValueError("Oversized FHIR archive")
    digest = hashlib.sha256(content).hexdigest()
    selected = {
        "package/package.json",
        *(f"package/StructureDefinition-{name}.json" for name in definitions),
    }
    contents, seen, expanded = {}, set(), 0
    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
            for index, member in enumerate(archive):
                name = PurePosixPath(member.name)
                if (
                    index > 100_000
                    or name.is_absolute()
                    or ".." in name.parts
                    or "\\" in member.name
                    or not name.parts
                    or name.parts[0] != "package"
                    or name.as_posix() in seen
                ):
                    raise ValueError("Unsafe or duplicate FHIR archive member")
                seen.add(name.as_posix())
                if member.isdir():
                    continue
                if not member.isfile() or member.size > MAX_MEMBER:
                    raise ValueError("FHIR archive must contain bounded regular files only")
                expanded += member.size
                if expanded > MAX_EXPANDED:
                    raise ValueError("Expanded FHIR archive exceeds limit")
                if member.name in selected:
                    stream = archive.extractfile(member)
                    if stream is None:
                        raise ValueError("Unreadable FHIR archive member")
                    content = stream.read(MAX_MEMBER + 1)
                    contents[member.name] = (
                        read_json(content),
                        hashlib.sha256(content).hexdigest(),
                    )
    except (tarfile.TarError, OSError, UnicodeError, EOFError, RecursionError) as exc:
        raise ValueError("Invalid FHIR archive") from exc
    if selected - contents.keys():
        raise ValueError("Required FHIR metadata/StructureDefinition missing")
    metadata = contents["package/package.json"][0]
    if not isinstance(metadata, dict) or any(
        metadata.get(k) != EXPECTED[k] for k in ("canonical", "license", "name", "version")
    ):
        raise ValueError("Archive identity/version/license mismatch")
    versions = metadata.get("fhirVersions", metadata.get("fhirVersion"))
    if versions not in (["5.0.0"], "5.0.0"):
        raise ValueError("Archive must declare exactly FHIR R5 5.0.0")
    fingerprints = {}
    for name in definitions:
        definition, checksum = contents[f"package/StructureDefinition-{name}.json"]
        snapshot = definition.get("snapshot") if isinstance(definition, dict) else None
        elements = snapshot.get("element") if isinstance(snapshot, dict) else None
        if (
            not isinstance(definition, dict)
            or definition.get("resourceType") != "StructureDefinition"
            or definition.get("url") != f"http://hl7.org/fhir/StructureDefinition/{name}"
            or definition.get("version") != "5.0.0"
            or definition.get("type") != name
            or not isinstance(elements, list)
            or not elements
            or any(
                not isinstance(element, dict) or not isinstance(element.get("path"), str)
                for element in elements
            )
        ):
            raise ValueError("Base StructureDefinition identity/snapshot mismatch")
        fingerprints[name] = {
            "sha256": checksum,
            "paths": sorted(
                {
                    element["path"]
                    for element in definition["snapshot"]["element"]
                    if isinstance(element, dict) and isinstance(element.get("path"), str)
                }
            ),
        }
    return {"integrity": f"sha256:{digest}", "metadata": metadata, "definitions": fingerprints}


def verify_archive(path: Path, lock: dict, *, definitions: tuple[str, ...] = ()) -> dict:
    core = validate_lock(lock, strict=True)
    evidence = inspect_archive(path, definitions=definitions)
    if evidence["integrity"] != core["integrity"]:
        raise ValueError("Archive does not match locked integrity")
    return evidence
