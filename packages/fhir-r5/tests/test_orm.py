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

        settings.configure(INSTALLED_APPS=["ehrfire_fhir_r5.orm"])
        django.setup()

        app = apps.get_app_config("ehrfire_r5_models")
        assert not run_checks()
        assert app.get_model("AllergyIntolerance")
        assert not any(model.__name__.startswith(("R4B", "STU3")) for model in app.get_models())
        patient_id = app.get_model("Patient")._meta.get_field("pydantic_id")
        assert isinstance(patient_id, models.CharField)
        observation = app.get_model("Observation")
        encounter = observation._meta.get_field("encounter")
        assert isinstance(encounter, models.ForeignKey)
        assert encounter.related_model is app.get_model("Encounter")
        assert isinstance(observation._meta.get_field("subject"), models.JSONField)
        assert isinstance(observation._meta.get_field("contained"), models.JSONField)
        """)
    env = os.environ.copy()
    env.pop("DJANGO_SETTINGS_MODULE", None)
    subprocess.run([sys.executable, "-c", code], env=env, check=True)  # noqa: S603 - test fixture
