from django.urls import path, re_path

from .bundles import BundleView
from .fhir import (
    CapabilityStatementView,
    ResourceCollectionView,
    ResourceDetailView,
    ResourceHistoryView,
    ResourceSearchView,
    ResourceVersionView,
    UnsupportedFHIRView,
)
from .health import health, ready
from .schema import OpenAPIView
from .snapshots import ClinicalSnapshotView

urlpatterns = [
    path("healthz", health),
    path("readyz", ready),
    path("fhir/R5/metadata", CapabilityStatementView.as_view(), name="fhir-capability"),
    path("fhir/R5/openapi.json", OpenAPIView.as_view(), name="ehrfire-openapi"),
    path("fhir/R5", BundleView.as_view(), name="fhir-bundle"),
    path(
        "internal/v1/clinical-snapshots", ClinicalSnapshotView.as_view(), name="clinical-snapshot"
    ),
    path(
        "fhir/R5/<str:resource_type>/_search",
        ResourceSearchView.as_view(),
        name="fhir-resource-search",
    ),
    path(
        "fhir/R5/<str:resource_type>",
        ResourceCollectionView.as_view(),
        name="fhir-resource-collection",
    ),
    path(
        "fhir/R5/<str:resource_type>/<str:logical_id>",
        ResourceDetailView.as_view(),
        name="fhir-resource-detail",
    ),
    path(
        "fhir/R5/<str:resource_type>/<str:logical_id>/_history",
        ResourceHistoryView.as_view(),
        name="fhir-resource-history",
    ),
    path(
        "fhir/R5/<str:resource_type>/<str:logical_id>/_history/<int:version>",
        ResourceVersionView.as_view(),
        name="fhir-resource-version",
    ),
    re_path(r"^fhir/.*$", UnsupportedFHIRView.as_view(), name="fhir-unsupported"),
]

# Canonical contracts use slashless URLs; FHIR aliases never redirect a POST body.
for pattern in tuple(urlpatterns[:-1]):
    if str(pattern.pattern).startswith("fhir/"):
        urlpatterns.insert(-1, path(str(pattern.pattern) + "/", pattern.callback))
