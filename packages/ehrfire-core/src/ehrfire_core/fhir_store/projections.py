"""Gated bridge to static R5 projections, always in the kernel transaction.

No backend currently installs accepted generated artifacts. Enabling the flag
without those prerequisites fails closed; diagnostic=True is never used here.
"""

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from ehrfire_core.authorization.scope import current_scope


def repository():
    if not apps.is_installed("ehrfire_fhir_r5.generated"):
        raise ImproperlyConfigured("Accepted R5 projection app is not installed")
    from ehrfire_fhir_r5.generated import models
    from ehrfire_fhir_r5.hybrid.mapping import ProjectionRepository

    return ProjectionRepository(models)


def synchronize(version):
    current_scope()
    enabled = getattr(settings, "EHRFIRE_PROJECTIONS_ENABLED", False)
    if enabled is False:
        return "not-activated"
    if enabled is not True:
        raise ImproperlyConfigured("Invalid projection selection")
    adapter = repository()  # Check accepted inputs even for tombstones.
    if version.is_deleted:
        return "tombstone"
    pk = adapter.create(
        version.payload,
        tenant_key=version.resource.tenant_id,
        source_version=str(version.pk),
    )
    binding = {"id": str(pk), "source_version": str(version.pk)}
    verify(version, binding)
    return binding


def verify(version, binding=None):
    from ehrfire_fhir_r5.hybrid import wire

    from .integrity import IntegrityFailure

    binding = version.envelope.get("projection") if binding is None else binding
    if binding in (None, "not-activated", "tombstone"):
        return
    if type(binding) is not dict or binding.get("source_version") != str(version.pk):
        raise IntegrityFailure()
    source = repository().read(
        binding["id"],
        tenant_key=version.resource.tenant_id,
        source_version=str(version.pk),
    )
    if source != wire.dumps(version.payload):
        raise IntegrityFailure()
