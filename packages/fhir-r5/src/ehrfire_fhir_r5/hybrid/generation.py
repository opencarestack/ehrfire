"""Build-time R5 projection artifacts. Diagnostic inputs never become accepted pins."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

from ehrfire_fhir_r5.artifacts import verify_archive

from .policy import (
    choice_groups,
    compiled_policy,
    fields_by_alias,
    get_model,
    register_mapping_profile,
)
from .schema import CHOICE_COLUMNS, LAYOUT, SOURCE_MODELS


def _append_constraints(source, constraints_by_model):
    # Fail rather than discard any future generic compiler constraints.
    tree = ast.parse(source)
    lines = source.splitlines()
    insertions = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name in constraints_by_model:
            meta = next(
                item for item in node.body if isinstance(item, ast.ClassDef) and item.name == "Meta"
            )
            if any(
                isinstance(item, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "constraints" for t in item.targets)
                for item in meta.body
            ):
                raise ValueError(
                    "Generic constraints changed; review R5 composition before generation"
                )
            insertions.append(
                (
                    meta.end_lineno,
                    [
                        "        constraints = [",
                        *[f"            {value}," for value in constraints_by_model[node.name]],
                        "        ]",
                    ],
                )
            )
    if len(insertions) != len(constraints_by_model):
        raise ValueError("Missing expected generated projection class")
    for position, extra in sorted(insertions, reverse=True):
        lines[position:position] = extra
    return "\n".join(lines) + "\n"


def _choice_constraints():
    constraints = {}
    for kind, (group, selected) in CHOICE_COLUMNS.items():
        model = get_model(kind)
        aliases = fields_by_alias(model)
        alternatives = choice_groups(model)[group]

        def condition(alias, has_value, group=group, selected=selected):
            columns = [f"{group}_choice={alias!r}", f"{group}_has_value={has_value!r}"]
            columns.extend(
                f"{column}__isnull={not (has_value and key == alias)!r}"
                for key, column in selected.items()
            )
            return f"models.Q({', '.join(columns)})"

        branches = [condition(None, False)]
        for alias in alternatives:
            branches.append(condition(alias, True))
            if "_" + alias in aliases:
                branches.append(condition(alias, False))
        name = f"r5_{kind.lower()}_{group}"[:30]
        constraints[LAYOUT[kind][0].__name__] = [
            f"models.CheckConstraint(condition=({' | '.join(branches)}), name={name!r})"
        ]
    constraints["ProjectionSnapshot"] = [
        "models.CheckConstraint(condition=(models.Q(resource_type='Patient', "
        "patient__isnull=False, observation__isnull=True) | models.Q("
        "resource_type='Observation', patient__isnull=True, observation__isnull=False)), "
        "name='r5_snapshot_one_projection')",
        "models.UniqueConstraint(fields=('tenant_key', 'resource_type', 'logical_id', "
        "'source_version'), name='r5_snapshot_tenant_version')",
    ]
    return constraints


def generate(*, lock: dict, archive: Path | None = None, diagnostic=False):
    from pydantic_djmodel.compiler import GenerationConfig, generate_django_module

    from ehrfire_fhir_r5.artifacts import validate_lock

    validate_lock(lock, strict=not diagnostic)
    policy = compiled_policy()
    artifact = None
    if not diagnostic:
        if policy["versions"]["fhir.resources"] != "8.3.0" or archive is None:
            raise ValueError("Exact Python FHIR dependency and locked archive are required")
        artifact = verify_archive(
            archive, lock, definitions=tuple(sorted(set(LAYOUT) - {"ObservationComponent"}))
        )
        for name, (_, selected) in LAYOUT.items():
            base = "Observation" if name == "ObservationComponent" else name
            prefix = "Observation.component" if name == "ObservationComponent" else name
            paths = artifact["definitions"][base]["paths"]
            for alias in selected:
                full = f"{prefix}.{alias}"
                if full not in paths and not any(
                    path.endswith("[x]")
                    and re.fullmatch(re.escape(path[:-3]) + r"[A-Z][A-Za-z0-9]*", full)
                    for path in paths
                ):
                    raise ValueError(
                        f"Reviewed mapping {full} is absent from the official snapshot"
                    )
    register_mapping_profile()
    generated = generate_django_module(
        SOURCE_MODELS,
        GenerationConfig(
            module_name="ehrfire_fhir_r5.generated.models",
            app_label="ehrfire_r5_projection",
            mapping_profile="fhir_hybrid",
            source_metadata={
                "policy": policy,
                "official_archive": artifact,
                "accepted_inputs": not diagnostic,
                "diagnostic_only": diagnostic,
            },
        ),
    )
    source = (
        "# fmt: off\n"
        "# Nullable text preserves omission/choice semantics; never substitute empty strings.\n"
        "# ruff: noqa: E501, DJ008, DJ001\n"
        + _append_constraints(generated.source, _choice_constraints())
    )
    source = source.replace(
        "from django.db import models\n\nclass", "from django.db import models\n\n\nclass"
    )
    provenance = {
        "accepted_inputs": not diagnostic,
        "policy_sha256": policy["sha256"],
        "artifact_integrity": artifact["integrity"] if artifact else None,
        "fhir_models_version": policy["versions"]["fhir.resources"],
    }
    source += f"HYBRID_PROVENANCE = {provenance!r}\n"
    ast.parse(source)
    digest = hashlib.sha256(source.encode()).hexdigest()
    manifest = {
        **generated.manifest,
        "source_sha256": digest,
        "hybrid": provenance,
        "extra_constraints": _choice_constraints(),
        "conformance": "not-established",
        "activation": "uninstalled-experiment",
    }
    return replace(generated, source=source, manifest=manifest, sha256=digest)


def check_artifacts(generated, source_path: Path, manifest_path: Path) -> bool:
    return (
        source_path.is_file()
        and manifest_path.is_file()
        and source_path.read_text() == generated.source
        and manifest_path.read_text()
        == json.dumps(generated.manifest, indent=2, sort_keys=True) + "\n"
    )
