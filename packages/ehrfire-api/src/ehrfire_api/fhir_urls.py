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
from .schema import OpenAPIView

_PATTERNS = [
    path("fhir/R5/metadata", CapabilityStatementView.as_view(), name="fhir-capability"),
    path("fhir/R5", BundleView.as_view(), name="fhir-bundle"),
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

app_name = "ehrfire"


def fhir_urlpatterns(*, include_workload=False):
    patterns = [
        path(
            "fhir/R5/openapi.json",
            OpenAPIView.as_view(include_workload=include_workload),
            name="ehrfire-openapi",
        ),
        *_PATTERNS[:-1],
    ]
    # Slash aliases preserve the request body. Only canonical routes are named.
    aliases = [path(f"{pattern.pattern}/", pattern.callback) for pattern in patterns]
    return [*patterns, *aliases, _PATTERNS[-1]]


urlpatterns = fhir_urlpatterns()
