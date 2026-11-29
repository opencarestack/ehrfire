"""Lossless selected projections with exact reconstruction from persisted columns."""

from __future__ import annotations

import hashlib
import re
from uuid import UUID

from . import wire
from .policy import (
    POLICY_VERSION,
    check_choices,
    choice_groups,
    compiled_policy,
    get_model,
    reference_inventory,
    validate_snapshot,
)
from .references import classify_reference
from .schema import CHOICE_COLUMNS, LAYOUT, SOURCE_MODELS, ProjectionSnapshot


def to_projection(value: dict, kind: str, *, path: str):
    dto, selected = LAYOUT[kind]
    model = get_model(kind)
    check_choices(value, model)
    values = {
        "source_path": path,
        "preserved_wire": wire.dumps({k: v for k, v in value.items() if k not in selected}),
    }
    for alias, nested in selected.items():
        if alias not in value:
            continue
        item = value[alias]
        if nested == "number-lexeme":
            item = wire.dumps(item)
        elif nested:
            if isinstance(item, list):
                item = [
                    to_projection(v, nested, path=f"{path}.{alias}[{i}]")
                    for i, v in enumerate(item)
                ]
            else:
                item = to_projection(item, nested, path=f"{path}.{alias}")
        values[alias] = item
    if kind in CHOICE_COLUMNS:
        group = CHOICE_COLUMNS[kind][0]
        aliases = choice_groups(model)[group]
        present = [alias for alias in aliases if alias in value or "_" + alias in value]
        values[group + "_choice"] = present[0] if present else None
        values[group + "_has_value"] = bool(present and present[0] in value)
    if kind == "Reference":
        ref = classify_reference(value, source_path=path)
        values.update(
            form=ref.form,
            target_type=ref.target_type,
            logical_id=ref.logical_id,
            target_version=ref.version,
            canonical_url=ref.canonical_url,
            resolution=ref.resolution,
        )
    return dto.model_validate(values)


def from_projection(projection, kind: str, *, path: str):
    dto, selected = LAYOUT[kind]
    if not isinstance(projection, dto) or projection.source_path != path:
        raise wire.InvalidSnapshot("Projection type/source-path mismatch")
    result = wire.loads(projection.preserved_wire)
    if not isinstance(result, dict) or set(result) & selected.keys():
        raise wire.InvalidSnapshot("Residual JSON overlaps selected projection fields")
    by_alias = {field.alias or name: name for name, field in dto.model_fields.items()}
    for alias, nested in selected.items():
        name = by_alias[alias]
        if name not in projection.model_fields_set:
            continue
        item = getattr(projection, name)
        if nested == "number-lexeme":
            item = wire.loads(item)
        elif nested:
            if isinstance(item, list):
                item = [
                    from_projection(v, nested, path=f"{path}.{alias}[{i}]")
                    for i, v in enumerate(item)
                ]
            else:
                item = from_projection(item, nested, path=f"{path}.{alias}")
        result[alias] = item
    rebuilt = to_projection(result, kind, path=path)
    # Derived discriminator/reference fields and paths cannot drift independently.
    if rebuilt.model_dump(mode="python") != projection.model_dump(mode="python"):
        raise wire.InvalidSnapshot("Derived projection metadata mismatch")
    return result


class ProjectionRepository:
    """Inactive experiment, not the authorized chart repository. Create/read only.

    Every lookup binds caller-supplied tenant and source version. Integration with
    the authoritative version repository and policy is deferred to M04; no backend
    installs this app or exposes these methods as endpoints.
    """

    def __init__(self, generated_module, *, using="default", diagnostic=False):
        from pydantic_djmodel.compiler import Mapper

        manifest = generated_module.HYBRID_PROVENANCE
        actual = compiled_policy()
        if manifest["policy_sha256"] != actual["sha256"]:
            raise ValueError("Generated R5 policy/dependency fingerprint is stale")
        if not diagnostic and (
            not manifest["accepted_inputs"] or actual["versions"]["fhir.resources"] != "8.3.0"
        ):
            raise ValueError("Integrity-pinned R5 input acceptance is required")
        self.mapper = Mapper(generated_module, SOURCE_MODELS, using=using)
        self.module, self.using = generated_module, using

    @staticmethod
    def _context(tenant_key, source_version):
        if (
            not isinstance(tenant_key, UUID)
            or not isinstance(source_version, str)
            or not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", source_version)
        ):
            raise ValueError("Explicit opaque tenant UUID and source version are required")
        return str(tenant_key)

    def create(self, value, *, tenant_key: UUID, source_version: str):
        from django.db import transaction

        tenant = self._context(tenant_key, source_version)
        value = wire.loads(value) if isinstance(value, str) else wire.loads(wire.dumps(value))
        validate_snapshot(value)
        kind, logical_id = value["resourceType"], value.get("id")
        if not isinstance(logical_id, str) or not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", logical_id):
            raise wire.InvalidSnapshot("Projection snapshots require an explicit FHIR logical id")
        snapshot = wire.dumps(value)
        data = ProjectionSnapshot(
            tenant_key=tenant,
            source_version=source_version,
            resource_type=kind,
            logical_id=logical_id,
            snapshot_wire=snapshot,
            snapshot_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
            references=[
                to_projection(ref.original, "Reference", path=ref.source_path)
                for ref in reference_inventory(value)
            ],
            **{kind.lower(): to_projection(value, kind, path=kind)},
        )
        with transaction.atomic(using=self.using):
            row = self.mapper.persist(data)
            if self.read(row.pk, tenant_key=tenant_key, source_version=source_version) != snapshot:
                raise wire.InvalidSnapshot(
                    "Projection/snapshot divergence; transaction rolled back"
                )
            return row.pk

    def read(self, pk, *, tenant_key: UUID, source_version: str):
        tenant = self._context(tenant_key, source_version)
        row = (
            self.module.ProjectionSnapshot.objects.using(self.using)
            .filter(pk=pk, tenant_key=tenant, source_version=source_version)
            .first()
        )
        if row is None:
            raise wire.InvalidSnapshot("Projection snapshot unavailable in this context")
        data = self.mapper.reconstruct(row, ProjectionSnapshot)
        if (
            data.tenant_key != tenant
            or data.source_version != source_version
            or data.policy_version != POLICY_VERSION
        ):
            raise wire.InvalidSnapshot("Snapshot context mismatch")
        if hashlib.sha256(data.snapshot_wire.encode()).hexdigest() != data.snapshot_sha256:
            raise wire.InvalidSnapshot("Snapshot content hash mismatch")
        reconstructed = from_projection(
            getattr(data, data.resource_type.lower()), data.resource_type, path=data.resource_type
        )
        validate_snapshot(reconstructed)
        if (
            reconstructed.get("id") != data.logical_id
            or wire.dumps(reconstructed) != data.snapshot_wire
        ):
            raise wire.InvalidSnapshot("Projection/snapshot divergence")
        stored_references = [
            (ref.source_path, wire.dumps(from_projection(ref, "Reference", path=ref.source_path)))
            for ref in data.references
        ]
        expected_references = [
            (ref.source_path, wire.dumps(ref.original))
            for ref in reference_inventory(reconstructed)
        ]
        if stored_references != expected_references:
            raise wire.InvalidSnapshot("Reference inventory differs from snapshot")
        return data.snapshot_wire
