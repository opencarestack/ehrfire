from django.urls import include, path

urlpatterns = [
    path("records/", include("ehrfire_api.fhir_urls", namespace="chart")),
    path("alternate/", include("ehrfire_api.fhir_urls", namespace="alternate")),
]
