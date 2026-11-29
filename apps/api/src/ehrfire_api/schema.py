from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .contracts import openapi
from .fhir import FhirAPIView


class OpenAPIView(FhirAPIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        return Response(openapi())
