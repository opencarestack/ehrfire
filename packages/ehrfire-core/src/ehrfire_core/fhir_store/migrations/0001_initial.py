from __future__ import annotations

import uuid

import django.db.models.deletion
from django.db import migrations, models

import ehrfire_core.fhir_store.models


class Migration(migrations.Migration):
    initial = True

    dependencies = [("emrfire_tenancy", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="FhirResource",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("Encounter", "Encounter"),
                            ("Observation", "Observation"),
                            ("Patient", "Patient"),
                        ],
                        max_length=64,
                    ),
                ),
                (
                    "logical_id",
                    models.CharField(
                        max_length=64,
                        validators=[ehrfire_core.fhir_store.models.fhir_id_validator],
                    ),
                ),
                ("current_version", models.PositiveBigIntegerField(default=0)),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fhir_resources",
                        to="emrfire_tenancy.tenant",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["tenant", "resource_type", "logical_id"],
                        name="emrfire_fhir_lookup_idx",
                    )
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirResourceVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("version", models.PositiveBigIntegerField()),
                ("payload", models.JSONField(null=True)),
                ("is_deleted", models.BooleanField(default=False)),
                ("profiles", models.JSONField(default=list)),
                ("content_hash", models.CharField(max_length=64)),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                ("actor_reference", models.CharField(blank=True, max_length=200)),
                ("request_id", models.UUIDField(default=uuid.uuid4, editable=False)),
                ("provenance_reference", models.CharField(blank=True, max_length=200)),
                (
                    "resource",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="emrfire_fhir_store.fhirresource",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["resource", "-version"], name="emrfire_fhir_history_idx")
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirSearchDate",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("parameter", models.CharField(max_length=80)),
                ("start_value", models.CharField(max_length=40)),
                ("end_value", models.CharField(blank=True, max_length=40)),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="search_dates",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["parameter", "start_value"], name="emrfire_fhir_date_idx")
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirAuditEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("create", "Create"),
                            ("history", "History"),
                            ("read", "Read"),
                            ("search", "Search"),
                            ("update", "Update"),
                            ("vread", "Version read"),
                            ("delete", "Delete"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("Encounter", "Encounter"),
                            ("Observation", "Observation"),
                            ("Patient", "Patient"),
                        ],
                        max_length=64,
                    ),
                ),
                ("logical_id", models.CharField(blank=True, max_length=64)),
                ("actor_reference", models.CharField(blank=True, max_length=200)),
                ("request_id", models.UUIDField(default=uuid.uuid4, editable=False)),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fhir_audit_events",
                        to="emrfire_tenancy.tenant",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_events",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["tenant", "recorded_at"],
                        name="emrfire_fhir_audit_tenant_idx",
                    ),
                    models.Index(fields=["request_id"], name="emrfire_fhir_audit_request_idx"),
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirIdempotencyRecord",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("key_hash", models.CharField(max_length=64)),
                ("request_hash", models.CharField(max_length=64)),
                (
                    "operation",
                    models.CharField(choices=[("create", "Create")], max_length=16),
                ),
                (
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("Encounter", "Encounter"),
                            ("Observation", "Observation"),
                            ("Patient", "Patient"),
                        ],
                        max_length=64,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fhir_idempotency_records",
                        to="emrfire_tenancy.tenant",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="idempotency_records",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FhirOutboxEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "event_type",
                    models.CharField(
                        choices=[
                            ("create", "Create"),
                            ("delete", "Delete"),
                            ("update", "Update"),
                        ],
                        max_length=16,
                    ),
                ),
                ("occurred_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("last_error", models.CharField(blank=True, max_length=200)),
                (
                    "resource",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outbox_events",
                        to="emrfire_fhir_store.fhirresource",
                    ),
                ),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fhir_outbox_events",
                        to="emrfire_tenancy.tenant",
                    ),
                ),
                (
                    "version",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outbox_event",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["published_at", "occurred_at"],
                        name="emrfire_fhir_outbox_idx",
                    )
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirSearchReference",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("parameter", models.CharField(max_length=80)),
                ("reference", models.CharField(max_length=500)),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="search_references",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["parameter", "reference"], name="emrfire_fhir_ref_idx")
                ]
            },
        ),
        migrations.CreateModel(
            name="FhirSearchString",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("parameter", models.CharField(max_length=80)),
                ("value", models.TextField()),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="search_strings",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["parameter"], name="emrfire_fhir_string_idx")]
            },
        ),
        migrations.CreateModel(
            name="FhirSearchToken",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("parameter", models.CharField(max_length=80)),
                ("system", models.CharField(blank=True, max_length=500)),
                ("code", models.CharField(max_length=500)),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="search_tokens",
                        to="emrfire_fhir_store.fhirresourceversion",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["parameter", "system", "code"], name="emrfire_fhir_token_idx"
                    )
                ]
            },
        ),
        migrations.AddConstraint(
            model_name="fhirresource",
            constraint=models.UniqueConstraint(
                fields=("tenant", "resource_type", "logical_id"),
                name="emrfire_fhir_logical_id_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhirresource",
            constraint=models.CheckConstraint(
                condition=models.Q(("resource_type__in", ["Encounter", "Observation", "Patient"])),
                name="emrfire_fhir_resource_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhirresourceversion",
            constraint=models.UniqueConstraint(
                fields=("resource", "version"), name="emrfire_fhir_resource_version_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="fhirresourceversion",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(is_deleted=True, payload__isnull=True)
                    | models.Q(is_deleted=False, payload__isnull=False)
                ),
                name="emrfire_fhir_version_payload_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhirresourceversion",
            constraint=models.CheckConstraint(
                condition=models.Q(is_deleted=False) | models.Q(version__gt=1),
                name="emrfire_fhir_delete_after_create",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhirauditevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("resource_type__in", ["Encounter", "Observation", "Patient"])),
                name="emrfire_fhir_audit_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhiridempotencyrecord",
            constraint=models.UniqueConstraint(
                fields=("tenant", "key_hash"),
                name="emrfire_fhir_idem_key_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhiridempotencyrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("operation__in", ["create"])),
                name="emrfire_fhir_idem_op_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fhiroutboxevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_type__in", ["create", "delete", "update"])),
                name="emrfire_fhir_outbox_type_valid",
            ),
        ),
    ]
