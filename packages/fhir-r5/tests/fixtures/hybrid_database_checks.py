"""Executed only by pytest in a fresh temporary SQLite database and migration module."""

import sys
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import django
from django.conf import settings

settings.configure(
    INSTALLED_APPS=["ehrfire_fhir_r5.generated.apps.R5ProjectionConfig"],
    DATABASES={
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": str(Path.cwd() / "synthetic.sqlite3"),
        }
    },
    MIGRATION_MODULES={"ehrfire_r5_projection": "r5_test_migrations"},
    DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
    USE_TZ=True,
    SECRET_KEY="synthetic-test-only",
)
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import IntegrityError, transaction  # noqa: E402
from ehrfire_fhir_r5.generated import models  # noqa: E402
from ehrfire_fhir_r5.hybrid import wire  # noqa: E402
from ehrfire_fhir_r5.hybrid.mapping import ProjectionRepository  # noqa: E402

call_command("check", verbosity=0)
call_command("makemigrations", "ehrfire_r5_projection", verbosity=0)
call_command("migrate", verbosity=0)
call_command("makemigrations", "ehrfire_r5_projection", check=True, dry_run=True, verbosity=0)
try:
    ProjectionRepository(models)
except ValueError as exc:
    assert "input acceptance" in str(exc)
else:
    raise AssertionError("Unaccepted inputs enabled ordinary projection use")

repository = ProjectionRepository(models, diagnostic=True)
tenant, other_tenant = UUID(int=1), UUID(int=2)
fixtures = Path(sys.argv[1])
for index in range(4):
    for name in ("patient-hybrid.json", "observation-hybrid.json"):
        resource = wire.loads((fixtures / name).read_text())
        resource["id"] += f"-{index}"
        expected = wire.dumps(resource)
        key = repository.create(resource, tenant_key=tenant, source_version="1")
        assert repository.read(key, tenant_key=tenant, source_version="1") == expected
        for context in ((other_tenant, "1"), (tenant, "2")):
            try:
                repository.read(key, tenant_key=context[0], source_version=context[1])
            except wire.InvalidSnapshot:
                pass
            else:
                raise AssertionError("Cross-tenant/version lookup was accepted")
        try:
            repository.create(resource, tenant_key=tenant, source_version="1")
        except Exception as exc:
            from django.core.exceptions import ValidationError

            assert isinstance(exc, (ValidationError, IntegrityError))
        else:
            raise AssertionError("Duplicate source snapshot was accepted")

observation = models.ObservationProjection.objects.first()
assert observation is not None
try:
    with transaction.atomic():
        models.ObservationProjection.objects.filter(pk=observation.pk).update(value_boolean=True)
except IntegrityError:
    pass
else:
    raise AssertionError("DB choice exclusivity failed")
try:
    with transaction.atomic():
        models.ObservationProjection.objects.filter(pk=observation.pk).update(
            value_choice="unknown"
        )
except IntegrityError:
    pass
else:
    raise AssertionError("Unknown DB discriminator was accepted")

snapshot = models.ProjectionSnapshot.objects.filter(resource_type="Observation").first()
quantity = snapshot.observation.value_quantity
models.QuantityProjection.objects.filter(pk=quantity.pk).update(value_lexeme="1.00")
try:
    repository.read(snapshot.pk, tenant_key=tenant, source_version="1")
except ValueError:
    pass
else:
    raise AssertionError("Altered projection was accepted")

# Also reject coherent column/preservation edits which disagree with immutable input.
quantity.refresh_from_db()
state = quantity._djmodel_state
state["scalar_values"]["value_lexeme"] = "1.00"
models.QuantityProjection.objects.filter(pk=quantity.pk).update(_djmodel_state=state)
try:
    repository.read(snapshot.pk, tenant_key=tenant, source_version="1")
except wire.InvalidSnapshot as exc:
    assert "divergence" in str(exc)
else:
    raise AssertionError("Projection-to-snapshot equivalence was not enforced")

# Failures after writing a complete graph still roll back every component/child row.
tracked = [getattr(models, spec["target"]) for spec in models.DJMODEL_BINDING["models"].values()]
before = {model.__name__: model.objects.count() for model in tracked}
resource = wire.loads((fixtures / "patient-hybrid.json").read_text())
resource["id"] = "synthetic-rollback"
with patch.object(repository, "read", return_value="{}"):
    try:
        repository.create(resource, tenant_key=tenant, source_version="1")
    except wire.InvalidSnapshot:
        pass
    else:
        raise AssertionError("Snapshot mismatch was accepted")
assert before == {model.__name__: model.objects.count() for model in tracked}
print("8 exact persisted R5 round trips; tenant/version/choice/tamper/rollback checks passed")
