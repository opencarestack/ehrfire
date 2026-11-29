from __future__ import annotations

import copy
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest
from ehrfire_fhir_r5.artifacts import EXPECTED, inspect_archive, validate_lock, verify_archive

LOCK = json.loads((Path(__file__).parents[1] / "fhir-package-lock.json").read_text())


def synthetic_archive(path, *, metadata=None, extras=()):
    # A fake package is a negative/unit-test fixture, never official evidence.
    metadata = metadata or {k: EXPECTED[k] for k in ("name", "version", "canonical", "license")}
    metadata["fhirVersions"] = ["5.0.0"]
    with tarfile.open(path, "w:gz") as archive:
        content = json.dumps(metadata).encode()
        member = tarfile.TarInfo("package/package.json")
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
        for name, kind, payload in extras:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.size = len(payload)
            archive.addfile(member, io.BytesIO(payload))
    return path


def test_strict_lock_requires_actual_integrity_and_matching_archive(tmp_path):
    assert validate_lock(LOCK)["integrity"] is None
    with pytest.raises(ValueError, match="unresolved"):
        validate_lock(LOCK, strict=True)
    archive = synthetic_archive(tmp_path / "synthetic.tgz")
    inspected = inspect_archive(archive)
    lock = copy.deepcopy(LOCK)
    lock["packages"][0].update(
        integrity=inspected["integrity"], integrity_status="verified-local-artifact"
    )
    assert (
        verify_archive(archive, lock)["integrity"]
        == "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()
    )
    lock["packages"][0]["integrity"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="locked integrity"):
        verify_archive(archive, lock)
    with pytest.raises(ValueError, match="missing"):
        inspect_archive(archive, definitions=("Patient",))


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("../escape", tarfile.REGTYPE),
        ("/package/escape", tarfile.REGTYPE),
        ("package/link", tarfile.SYMTYPE),
        ("package/link", tarfile.LNKTYPE),
        ("package/package.json", tarfile.REGTYPE),
        ("other/file", tarfile.REGTYPE),
    ],
)
def test_unsafe_archives_never_extract_or_change_the_lock(tmp_path, name, kind):
    archive = synthetic_archive(tmp_path / "unsafe.tgz", extras=[(name, kind, b"{}")])
    with pytest.raises(ValueError):
        inspect_archive(archive)
    assert not (tmp_path / "escape").exists()
    assert LOCK["packages"][0]["integrity"] is None


def test_wrong_package_metadata_fails(tmp_path):
    metadata = {k: EXPECTED[k] for k in ("name", "version", "canonical", "license")}
    metadata["version"] = "4.0.1"
    with pytest.raises(ValueError, match="mismatch"):
        inspect_archive(synthetic_archive(tmp_path / "wrong.tgz", metadata=metadata))


def test_definition_identity_and_snapshot_paths_are_bound_to_archive(tmp_path):
    definition = {
        "resourceType": "StructureDefinition",
        "url": "http://hl7.org/fhir/StructureDefinition/Patient",
        "version": "5.0.0",
        "type": "Patient",
        "snapshot": {"element": [{"path": "Patient.id"}]},
    }
    archive = synthetic_archive(
        tmp_path / "definitions.tgz",
        extras=[
            (
                "package/StructureDefinition-Patient.json",
                tarfile.REGTYPE,
                json.dumps(definition).encode(),
            )
        ],
    )
    evidence = inspect_archive(archive, definitions=("Patient",))
    assert evidence["definitions"]["Patient"]["paths"] == ["Patient.id"]
    definition["snapshot"] = []
    archive = synthetic_archive(
        tmp_path / "invalid.tgz",
        extras=[
            (
                "package/StructureDefinition-Patient.json",
                tarfile.REGTYPE,
                json.dumps(definition).encode(),
            )
        ],
    )
    with pytest.raises(ValueError, match="snapshot mismatch"):
        inspect_archive(archive, definitions=("Patient",))
