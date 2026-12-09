import os
import subprocess
import sys
from textwrap import dedent


def test_real_fhir_package_registers_models_and_relationships():
    code = dedent("""\
        import django
        from django.apps import apps
        from django.conf import settings
        from django.core.checks import run_checks
        from django.db import models

        settings.configure(
            INSTALLED_APPS=["ehrfire_fhir_r5.orm"],
            EHRFIRE_R5_EXCLUDE_MODELS=["Organization"],
        )
        django.setup()

        app = apps.get_app_config("ehrfire_r5_models")
        assert not run_checks()
        assert app.get_model("AllergyIntolerance")
        assert not any(model.__name__.startswith(("R4B", "STU3")) for model in app.get_models())
        patient = app.get_model("Patient")
        assert isinstance(patient._meta.get_field("pydantic_id"), models.CharField)
        assert isinstance(patient._meta.get_field("managing_organization"), models.JSONField)
        observation = app.get_model("Observation")
        encounter = observation._meta.get_field("encounter")
        assert isinstance(encounter, models.ForeignKey)
        assert encounter.related_model is app.get_model("Encounter")
        assert isinstance(observation._meta.get_field("subject"), models.JSONField)
        assert isinstance(observation._meta.get_field("contained"), models.JSONField)
        assert isinstance(observation._meta.get_field("focus"), models.JSONField)
        appointment = app.get_model("Appointment")
        replaces = appointment._meta.get_field("replaces")
        assert isinstance(replaces, models.ManyToManyField)
        assert replaces.related_model is appointment
        assert not replaces.remote_field.symmetrical
        """)
    env = os.environ.copy()
    env.pop("DJANGO_SETTINGS_MODULE", None)
    subprocess.run([sys.executable, "-c", code], env=env, check=True)  # noqa: S603 - test fixture


def test_selected_models_migrate_with_only_selected_relationships(tmp_path):
    migrations = tmp_path / "r5_migrations"
    migrations.mkdir()
    (migrations / "__init__.py").touch()
    code = dedent("""\
        import django
        from django.apps import apps
        from django.conf import settings
        from django.core.management import call_command
        from django.db import connection, models

        settings.configure(
            INSTALLED_APPS=["ehrfire_fhir_r5.orm"],
            DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
            MIGRATION_MODULES={"ehrfire_r5_models": "r5_migrations"},
            EHRFIRE_R5_INCLUDE_MODELS=[
                "Patient", "fhir.resources.organization.Organization", "Observation",
            ],
            EHRFIRE_R5_EXCLUDE_MODELS=["fhir.resources.observation"],
        )
        django.setup()
        app = apps.get_app_config("ehrfire_r5_models")
        patient = app.get_model("Patient")
        organization = app.get_model("Organization")
        assert set(app.get_models()) == {patient, organization}
        assert patient._meta.get_field("managing_organization").related_model is organization
        assert isinstance(organization._meta.get_field("endpoint"), models.JSONField)

        call_command("makemigrations", app.label, interactive=False, verbosity=0)
        call_command("migrate", interactive=False, verbosity=0)
        call_command("makemigrations", app.label, dry_run=True, check=True, verbosity=0)
        tables = set(connection.introspection.table_names())
        expected = {model._meta.db_table for model in app.get_models(include_auto_created=True)}
        assert tables == expected | {"django_migrations"}
        saved_org = organization.objects.create(pydantic_id="o1")
        saved = patient.objects.create(pydantic_id="p1", managing_organization=saved_org)
        assert patient.objects.get(pk=saved.pk).managing_organization == saved_org
        """)
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True)  # noqa: S603
