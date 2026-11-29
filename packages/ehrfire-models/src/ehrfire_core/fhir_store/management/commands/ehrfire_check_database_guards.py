"""Read-only acceptance check; never grants privileges or changes retained data."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Require PostgreSQL evidence guards and a separated, non-owner runtime role."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("Database guard acceptance requires PostgreSQL")
        tables = [
            "emrfire_fhir_store_" + name
            for name in (
                "fhirresource",
                "fhirresourceversion",
                "fhirauditevent",
                "fhiridempotencyrecord",
                "fhirreferenceindex",
                "fhiroutboxevent",
                "fhireventreceipt",
                "fhirrelationshipindex",
                "fhiroutboxretryreceipt",
            )
        ]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rolsuper, rolbypassrls, rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user"
            )
            if any(cursor.fetchone()):
                raise CommandError("Runtime role has privileged capabilities")
            for table in tables:
                cursor.execute(
                    "SELECT pg_has_role(relowner, 'MEMBER'), "
                    "has_table_privilege(oid, 'TRUNCATE') "
                    "FROM pg_class WHERE oid = to_regclass(%s)",
                    [table],
                )
                flags = cursor.fetchone()
                if flags is None or any(flags):
                    raise CommandError(
                        "Runtime table ownership/TRUNCATE separation is not established"
                    )
            expected = {
                ("emrfire_fhir_store_" + name, "ehrfire_immutable")
                for name in (
                    "fhirresourceversion",
                    "fhirauditevent",
                    "fhiridempotencyrecord",
                    "fhirreferenceindex",
                    "fhireventreceipt",
                    "fhirrelationshipindex",
                    "fhiroutboxretryreceipt",
                )
            } | {
                ("emrfire_fhir_store_fhirresourceversion", "ehrfire_version_insert"),
                ("emrfire_fhir_store_fhirresourceversion", "ehrfire_mutation_evidence"),
                ("emrfire_fhir_store_fhirresource", "ehrfire_resource_pointer"),
                ("emrfire_fhir_store_fhiroutboxevent", "ehrfire_outbox_identity"),
                ("emrfire_fhir_store_fhiroutboxevent", "ehrfire_outbox_retry"),
            }
            cursor.execute(
                "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE c.oid = ANY(SELECT to_regclass(x) FROM unnest(%s::text[]) x) "
                "AND t.tgenabled IN ('O', 'A')",
                [tables],
            )
            if not expected.issubset(set(cursor.fetchall())):
                raise CommandError("Required EHRFire database guards are missing or disabled")
        self.stdout.write(
            "Runtime-role and evidence-trigger checks passed; this is not a security certification."
        )
