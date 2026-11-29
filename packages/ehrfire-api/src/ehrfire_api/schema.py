from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .contracts import openapi
from .fhir import FHIR_BASE, FhirAPIView, fhir_path


class OpenAPIView(FhirAPIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)
    include_workload = True

    def get(self, request):
        document = openapi(include_resource_schemas=True)
        path = fhir_path(request, "fhir-bundle")
        document["servers"] = [{"url": path.removesuffix(FHIR_BASE) or "/"}]
        schemes = document["components"]["securitySchemes"]
        schemes["browserSession"]["name"] = settings.SESSION_COOKIE_NAME
        if not self.include_workload:
            del document["paths"]["/internal/v1/clinical-snapshots"]
            del schemes["verifiedWorkload"]
        return Response(document)
