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
        patient_id = app.get_model("Patient")._meta.get_field("fhir_id")
        assert isinstance(patient_id, models.CharField)
        observation = app.get_model("Observation")
        subject = observation._meta.get_field("subject")
        assert isinstance(subject, models.OneToOneField)
        assert subject.related_model is app.get_model("Reference")
        component_items = observation._meta.get_field("djmodel_component").related_model
        assert component_items._meta.get_field("value").related_model is app.get_model(
            "ObservationComponent"
        )
        contained = observation._meta.get_field("contained")
        assert isinstance(contained, models.JSONField)
        """)
    env = os.environ.copy()
    env.pop("DJANGO_SETTINGS_MODULE", None)
    subprocess.run([sys.executable, "-c", code], env=env, check=True)  # noqa: S603 - test fixture
