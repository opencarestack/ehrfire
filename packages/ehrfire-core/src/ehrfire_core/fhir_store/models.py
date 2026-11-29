from __future__ import annotations

import hashlib
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from ehrfire_fhir_r5 import content_hash
from ehrfire_fhir_r5.catalog import REPOSITORY_TYPES
from ehrfire_fhir_r5.registry import profile_canonicals

from ehrfire_core.common.models import UUIDTimeStampedModel
from ehrfire_core.tenancy.models import Tenant

fhir_id_validator = RegexValidator(
    regex=r"^[A-Za-z0-9\-.]{1,64}\Z",
    message="FHIR logical ids may contain letters, numbers, hyphens, and periods",
)
DELETION_CONTENT_HASH = hashlib.sha256(b"emrfire.fhir.deleted.v1").hexdigest()


def require_tenant_scope(tenant_id, *, write=False):
    from ehrfire_core.authorization import Action
    from ehrfire_core.authorization.enforcement import AccessDenied
    from ehrfire_core.authorization.scope import current_scope

    request = current_scope().decision.request
    if request.tenant_id != tenant_id or (
        write and request.action not in {Action.CREATE, Action.UPDATE, Action.DELETE}
    ):
        raise AccessDenied()


class ResourceQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Resource changes require the authorized repository")

    def delete(self):
        raise TypeError("Resources require logical deletion")

    def bulk_create(self, *args, **kwargs):
        raise TypeError("Resources require the authorized repository")


class FhirResource(UUIDTimeStampedModel):
    """Mutable identity/current pointer for one tenant-scoped FHIR resource."""

    class ResourceType(models.TextChoices):
        ENCOUNTER = "Encounter", "Encounter"
        OBSERVATION = "Observation", "Observation"
        PATIENT = "Patient", "Patient"
        RELATED_PERSON = "RelatedPerson", "Related person"
        PRACTITIONER = "Practitioner", "Practitioner"
        PRACTITIONER_ROLE = "PractitionerRole", "Practitioner role"
        ORGANIZATION = "Organization", "Organization"
        LOCATION = "Location", "Location"

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="fhir_resources")
    resource_type = models.CharField(max_length=64, choices=ResourceType.choices)
    logical_id = models.CharField(max_length=64, validators=[fhir_id_validator])
    current_version = models.PositiveBigIntegerField(default=0)
    deleted_at = models.DateTimeField(null=True, blank=True)
    objects = ResourceQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "resource_type", "logical_id"],
                name="emrfire_fhir_logical_id_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(resource_type__in=REPOSITORY_TYPES),
                name="emrfire_fhir_resource_type_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "resource_type", "logical_id"], name="emrfire_fhir_lookup_idx"
            )
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        require_tenant_scope(self.tenant_id, write=True)
        self.full_clean(validate_unique=False, validate_constraints=False)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Resources require logical deletion")


class ImmutableVersionQuerySet(models.QuerySet["FhirResourceVersion"]):
    def bulk_create(self, *args, **kwargs):
        raise TypeError("Evidence requires the authorized repository")

    def update(self, **kwargs: object) -> int:
        raise TypeError("FHIR resource versions are append-only")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR resource versions are append-only")


class FhirResourceVersion(models.Model):
    """Immutable accepted JSON representation of a FHIR resource version."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    resource = models.ForeignKey(
        FhirResource,
        on_delete=models.PROTECT,
        related_name="versions",
    )
    version = models.PositiveBigIntegerField()
    payload = models.JSONField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    profiles = models.JSONField(default=list, blank=True)
    content_hash = models.CharField(max_length=64)
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)
    actor_reference = models.CharField(max_length=200, blank=True)
    request_id = models.UUIDField(default=uuid.uuid4, editable=False)
    provenance_reference = models.CharField(max_length=200, blank=True)

    # Empty values on retained rows mean legacy/unattested, not approved metadata.
    envelope = models.JSONField(default=dict, blank=True)
    provenance = models.JSONField(default=dict, blank=True)
    previous_hash = models.CharField(max_length=64, blank=True)
    record_hash = models.CharField(max_length=64, blank=True)

    objects = ImmutableVersionQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["resource", "version"], name="emrfire_fhir_resource_version_uniq"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_deleted=True, payload__isnull=True)
                    | models.Q(is_deleted=False, payload__isnull=False)
                ),
                name="emrfire_fhir_version_payload_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(is_deleted=False) | models.Q(version__gt=1),
                name="emrfire_fhir_delete_after_create",
            ),
        ]
        indexes = [models.Index(fields=["resource", "-version"], name="emrfire_fhir_history_idx")]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise TypeError("FHIR resource versions are append-only")
        require_tenant_scope(self.resource.tenant_id, write=True)
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        if self.version != self.resource.current_version + 1:
            raise ValidationError(
                {"version": "FHIR resource versions must be appended monotonically"}
            )
        if self.is_deleted:
            errors: dict[str, str] = {}
            if self.version == 1:
                errors["version"] = "A deletion tombstone cannot be the first version"
            if self.payload is not None:
                errors["payload"] = "Deleted versions cannot retain a clinical payload"
            if self.profiles:
                errors["profiles"] = "Deleted versions cannot declare profiles"
            if self.content_hash != DELETION_CONTENT_HASH:
                errors["content_hash"] = "Deleted-version marker hash is invalid"
            if errors:
                raise ValidationError(errors)
            return
        if self.payload is None:
            raise ValidationError({"payload": "Active versions require a FHIR payload"})
        from .validation import validate_resource

        try:
            payload = validate_resource(
                self.payload,
                expected_type=self.resource.resource_type,
                expected_id=self.resource.logical_id,
            )
        except ValueError as exc:
            raise ValidationError({"payload": str(exc)}) from exc
        if self.content_hash != content_hash(payload):
            raise ValidationError({"content_hash": "Hash does not match the immutable payload"})
        if self.profiles != list(profile_canonicals(payload)):
            raise ValidationError({"profiles": "Profiles do not match payload meta.profile"})

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR resource versions are append-only")


class FhirAuditEventQuerySet(models.QuerySet["FhirAuditEvent"]):
    def bulk_create(self, *args, **kwargs):
        raise TypeError("Audit requires the authorized repository")

    def update(self, **kwargs: object) -> int:
        raise TypeError("FHIR audit events are append-only")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR audit events are append-only")


class FhirAuditEvent(models.Model):
    """Minimum-necessary, append-only record of FHIR data access or mutation."""

    class Action(models.TextChoices):
        CREATE = "create", "Create"
        HISTORY = "history", "History"
        READ = "read", "Read"
        SEARCH = "search", "Search"
        REINDEX = "reindex", "Rebuild derived search indexes"
        UPDATE = "update", "Update"
        VREAD = "vread", "Version read"
        DELETE = "delete", "Delete"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="fhir_audit_events")
    action = models.CharField(max_length=16, choices=Action.choices)
    resource_type = models.CharField(max_length=64, choices=FhirResource.ResourceType.choices)
    logical_id = models.CharField(max_length=64, blank=True)
    version = models.ForeignKey(
        FhirResourceVersion,
        on_delete=models.PROTECT,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    actor_reference = models.CharField(max_length=200, blank=True)
    request_id = models.UUIDField(default=uuid.uuid4, editable=False)
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)

    sequence = models.PositiveBigIntegerField(default=0)
    policy = models.JSONField(default=dict, blank=True)
    fhir = models.JSONField(default=dict, blank=True)
    previous_hash = models.CharField(max_length=64, blank=True)
    record_hash = models.CharField(max_length=64, blank=True)

    objects = FhirAuditEventQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(resource_type__in=FhirResource.ResourceType.values),
                name="emrfire_fhir_audit_type_valid",
            ),
            models.UniqueConstraint(
                fields=["tenant", "sequence"],
                condition=models.Q(sequence__gt=0),
                name="ehrfire_audit_sequence_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "recorded_at"], name="emrfire_fhir_audit_tenant_idx"),
            models.Index(fields=["request_id"], name="emrfire_fhir_audit_request_idx"),
        ]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise TypeError("FHIR audit events are append-only")
        require_tenant_scope(self.tenant_id)
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        if self.version_id is None:
            return
        resource = self.version.resource
        errors: dict[str, str] = {}
        if resource.tenant_id != self.tenant_id:
            errors["tenant"] = "Audit tenant must match the resource tenant"
        if resource.resource_type != self.resource_type:
            errors["resource_type"] = "Audit resource type must match the resource"
        if resource.logical_id != self.logical_id:
            errors["logical_id"] = "Audit logical id must match the resource"
        if self.action == self.Action.CREATE and (
            self.version.version != 1 or self.version.is_deleted
        ):
            errors["action"] = "Create audit must reference an active first version"
        if self.action == self.Action.UPDATE and (
            self.version.version == 1 or self.version.is_deleted
        ):
            errors["action"] = "Update audit must reference an active later version"
        if self.action == self.Action.DELETE and not self.version.is_deleted:
            errors["action"] = "Delete audit must reference a deletion tombstone"
        if errors:
            raise ValidationError(errors)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR audit events are append-only")


class FhirOutboxEventQuerySet(models.QuerySet["FhirOutboxEvent"]):
    mutable_fields = frozenset(
        {
            "attempts",
            "last_error",
            "published_at",
            "lease_token",
            "lease_until",
            "next_attempt_at",
            "dead_lettered_at",
        }
    )

    def update(self, **kwargs: object) -> int:
        if not set(kwargs).issubset(self.mutable_fields):
            raise TypeError("FHIR outbox event identity is append-only")
        return super().update(**kwargs)

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR outbox events cannot be deleted")


class FhirOutboxEvent(models.Model):
    """Transactional, content-free notification of an accepted resource change."""

    class EventType(models.TextChoices):
        CREATE = "create", "Create"
        DELETE = "delete", "Delete"
        UPDATE = "update", "Update"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="fhir_outbox_events")
    resource = models.ForeignKey(
        FhirResource,
        on_delete=models.PROTECT,
        related_name="outbox_events",
    )
    version = models.OneToOneField(
        FhirResourceVersion,
        on_delete=models.PROTECT,
        related_name="outbox_event",
    )
    event_type = models.CharField(max_length=16, choices=EventType.choices)
    occurred_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True)
    lease_token = models.UUIDField(null=True, blank=True, editable=False)
    lease_until = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    dead_lettered_at = models.DateTimeField(null=True, blank=True)

    objects = FhirOutboxEventQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(event_type__in=["create", "delete", "update"]),
                name="emrfire_fhir_outbox_type_valid",
            )
        ]
        indexes = [
            models.Index(
                fields=["published_at", "occurred_at"],
                name="emrfire_fhir_outbox_idx",
            )
        ]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args: object, **kwargs: object) -> None:
        if self._state.adding:
            require_tenant_scope(self.tenant_id, write=True)
        else:
            original = (
                type(self)
                .objects.only("tenant_id", "resource_id", "version_id", "event_type", "occurred_at")
                .get(pk=self.pk)
            )
            immutable_fields = (
                "tenant_id",
                "resource_id",
                "version_id",
                "event_type",
                "occurred_at",
            )
            if any(getattr(self, field) != getattr(original, field) for field in immutable_fields):
                raise TypeError("FHIR outbox event identity is append-only")
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.resource.tenant_id != self.tenant_id:
            errors["tenant"] = "Outbox tenant must match the resource tenant"
        if self.version.resource_id != self.resource_id:
            errors["version"] = "Outbox version must belong to the resource"
        expected_type = (
            self.EventType.DELETE
            if self.version.is_deleted
            else self.EventType.CREATE
            if self.version.version == 1
            else self.EventType.UPDATE
        )
        if self.event_type != expected_type:
            errors["event_type"] = "Outbox event type does not match the resource version"
        if errors:
            raise ValidationError(errors)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR outbox events cannot be deleted")


class OutboxRetryQuerySet(models.QuerySet):
    def bulk_create(self, *args, **kwargs):
        raise TypeError("Outbox retry receipts require the operator service")

    def update(self, **kwargs):
        raise TypeError("Outbox retry receipts are append-only")

    def delete(self):
        raise TypeError("Outbox retry receipts are append-only")


class FhirOutboxRetryReceipt(models.Model):
    """Protected operator evidence, separate from clinical access/Provenance."""

    class Reason(models.TextChoices):
        TRANSPORT_RESTORED = "transport-restored", "Transport restored"
        CONFIGURATION_CORRECTED = "configuration-corrected", "Configuration corrected"
        OPERATOR_REVIEWED = "operator-reviewed", "Operator reviewed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    event = models.ForeignKey(FhirOutboxEvent, on_delete=models.PROTECT, related_name="retries")
    operator_membership = models.ForeignKey(
        "emrfire_tenancy.TenantMembership", on_delete=models.PROTECT
    )
    operator_reference = models.CharField(max_length=200)
    request_id = models.UUIDField()
    reason = models.CharField(max_length=32, choices=Reason.choices)
    policy_version = models.CharField(max_length=64)
    previous_dead_lettered_at = models.DateTimeField()
    previous_attempts = models.PositiveIntegerField()
    previous_error_code = models.CharField(max_length=32)
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)
    record_hash = models.CharField(max_length=64)

    objects = OutboxRetryQuerySet.as_manager()

    class Meta:
        default_permissions = ()  # No editable admin surface or implicit CRUD grants.
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "request_id"], name="ehrfire_retry_request_uniq"
            ),
            models.UniqueConstraint(
                fields=["event", "previous_dead_lettered_at"], name="ehrfire_retry_episode_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    reason__in=[
                        "transport-restored",
                        "configuration-corrected",
                        "operator-reviewed",
                    ]
                ),
                name="ehrfire_retry_reason_valid",
            ),
        ]

    def __str__(self):
        return self.__class__.__name__

    def save(self, *args, **kwargs):
        from .outbox_retry import receipt_hash, require_retry_scope

        if not self._state.adding:
            raise TypeError("Outbox retry receipts are append-only")
        require_retry_scope(self)
        if (
            self.event.tenant_id != self.tenant_id
            or self.operator_membership.tenant_id != self.tenant_id
            or self.operator_reference != str(self.operator_membership.user_id)
            or self.record_hash != receipt_hash(self)
        ):
            raise ValidationError("Invalid outbox retry evidence")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Outbox retry receipts are append-only")


class ImmutableIdempotencyQuerySet(models.QuerySet["FhirIdempotencyRecord"]):
    def bulk_create(self, *args, **kwargs):
        raise TypeError("Idempotency evidence requires its owning transaction")

    def update(self, **kwargs: object) -> int:
        raise TypeError("FHIR idempotency records are append-only")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR idempotency records are append-only")


class FhirIdempotencyRecord(models.Model):
    """Hashed request identity and the immutable response version for a create."""

    class Operation(models.TextChoices):
        CREATE = "create", "Create"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.PROTECT,
        related_name="fhir_idempotency_records",
    )
    key_hash = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    operation = models.CharField(max_length=16, choices=Operation.choices)
    resource_type = models.CharField(max_length=64, choices=FhirResource.ResourceType.choices)
    version = models.ForeignKey(
        FhirResourceVersion,
        on_delete=models.PROTECT,
        related_name="idempotency_records",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableIdempotencyQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "key_hash"],
                name="emrfire_fhir_idem_key_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(operation__in=["create"]),
                name="emrfire_fhir_idem_op_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise TypeError("FHIR idempotency records are append-only")
        require_tenant_scope(self.tenant_id, write=True)
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        resource = self.version.resource
        errors: dict[str, str] = {}
        if resource.tenant_id != self.tenant_id:
            errors["tenant"] = "Idempotency tenant must match the response resource"
        if resource.resource_type != self.resource_type:
            errors["resource_type"] = "Idempotency type must match the response resource"
        if (
            self.operation != self.Operation.CREATE
            or self.version.version != 1
            or self.version.is_deleted
        ):
            errors["operation"] = "Create idempotency must reference the first version"
        if errors:
            raise ValidationError(errors)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise TypeError("FHIR idempotency records are append-only")


class FhirSearchToken(models.Model):
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.CASCADE, related_name="search_tokens"
    )
    parameter = models.CharField(max_length=80)
    system = models.CharField(max_length=500, blank=True)
    code = models.CharField(max_length=500)

    class Meta:
        indexes = [
            models.Index(fields=["parameter", "system", "code"], name="emrfire_fhir_token_idx")
        ]

    def __str__(self) -> str:
        return self.__class__.__name__


class FhirSearchString(models.Model):
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.CASCADE, related_name="search_strings"
    )
    parameter = models.CharField(max_length=80)
    value = models.TextField()

    class Meta:
        indexes = [models.Index(fields=["parameter"], name="emrfire_fhir_string_idx")]

    def __str__(self) -> str:
        return self.__class__.__name__


class FhirSearchReference(models.Model):
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.CASCADE, related_name="search_references"
    )
    parameter = models.CharField(max_length=80)
    reference = models.CharField(max_length=500)

    class Meta:
        indexes = [models.Index(fields=["parameter", "reference"], name="emrfire_fhir_ref_idx")]

    def __str__(self) -> str:
        return self.__class__.__name__


class FhirSearchDate(models.Model):
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.CASCADE, related_name="search_dates"
    )
    parameter = models.CharField(max_length=80)
    start_value = models.CharField(max_length=40)
    end_value = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["parameter", "start_value"], name="emrfire_fhir_date_idx")]

    def __str__(self) -> str:
        return self.__class__.__name__


class FhirReferenceIndex(models.Model):
    """Immutable resolution evidence at source-version acceptance, never a grant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.PROTECT, related_name="references"
    )
    source_path = models.CharField(max_length=1000)
    original = models.JSONField()
    form = models.CharField(max_length=32)
    target_type = models.CharField(max_length=64, blank=True)
    target_logical_id = models.CharField(max_length=64, blank=True)
    target_version = models.CharField(max_length=64, blank=True)
    canonical_url = models.TextField(blank=True)
    resolution = models.CharField(max_length=32)
    resolved_version = models.ForeignKey(
        FhirResourceVersion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incoming_references",
    )

    objects = ImmutableVersionQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["version", "source_path"], name="ehrfire_reference_path_uniq"
            )
        ]
        indexes = [
            models.Index(
                fields=["target_type", "target_logical_id"], name="ehrfire_reference_target_idx"
            )
        ]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Reference resolution evidence is append-only")
        require_tenant_scope(self.version.resource.tenant_id, write=True)
        if (
            self.resolved_version_id
            and self.resolved_version.resource.tenant_id != self.version.resource.tenant_id
        ):
            raise ValidationError("Reference tenant mismatch")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Reference resolution evidence is append-only")


class FhirEventReceipt(models.Model):
    """Idempotent local consumer commit. Network side effects need their own outbox."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consumer = models.CharField(max_length=80)
    event_id = models.UUIDField()
    tenant_id = models.UUIDField()
    envelope_hash = models.CharField(max_length=64)
    received_at = models.DateTimeField(default=timezone.now, editable=False)
    objects = ImmutableIdempotencyQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["consumer", "event_id"], name="ehrfire_event_receipt_uniq"
            )
        ]

    def __str__(self) -> str:
        return self.__class__.__name__

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Event receipts are append-only")
        self.full_clean(validate_unique=False, validate_constraints=False)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Event receipts are append-only")


class FhirRelationshipIndex(models.Model):
    """Immutable native-resource assertions; this table cannot verify principals."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.PROTECT, related_name="relationships"
    )
    source_path = models.CharField(max_length=1000)
    kind = models.CharField(max_length=40)
    target_version = models.ForeignKey(
        FhirResourceVersion, on_delete=models.PROTECT, related_name="incoming_relationships"
    )
    objects = ImmutableVersionQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["version", "source_path", "kind"], name="ehrfire_relationship_path_uniq"
            )
        ]
        indexes = [
            models.Index(fields=["kind", "target_version"], name="ehrfire_relationship_target_idx")
        ]

    def __str__(self):
        return self.__class__.__name__

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Relationship assertions are append-only")
        require_tenant_scope(self.version.resource.tenant_id, write=True)
        if self.version.resource.tenant_id != self.target_version.resource.tenant_id:
            raise ValidationError("Relationship tenant mismatch")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Relationship assertions are append-only")
