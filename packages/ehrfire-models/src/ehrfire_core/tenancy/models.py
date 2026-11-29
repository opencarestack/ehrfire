from __future__ import annotations

from django.conf import settings
from django.db import models

from ehrfire_core.common.models import UUIDTimeStampedModel


class Tenant(UUIDTimeStampedModel):
    """Top-level clinical and authorization isolation boundary."""

    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.slug


class TenantMembership(UUIDTimeStampedModel):
    """A deny-by-default workforce relationship to one tenant."""

    class Role(models.TextChoices):
        CLINICIAN = "clinician", "Clinician"
        NURSE = "nurse", "Nurse"
        REVIEWER = "reviewer", "Reviewer"
        ADMINISTRATOR = "administrator", "Administrator"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="emrfire_tenant_memberships",
    )
    role = models.CharField(max_length=24, choices=Role.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "user", "role"], name="emrfire_tenant_user_role_uniq"
            )
        ]
