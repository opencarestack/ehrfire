"""Root routes for the standalone EHRFire application."""

from django.urls import path

from .fhir_urls import fhir_urlpatterns
from .health import health, ready
from .snapshots import ClinicalSnapshotView

urlpatterns = [
    path("healthz", health),
    path("readyz", ready),
    path(
        "internal/v1/clinical-snapshots",
        ClinicalSnapshotView.as_view(),
        name="clinical-snapshot",
    ),
    *fhir_urlpatterns(include_workload=True),
]
