"""Private workload-only adapter. No header-derived identity or session fallback."""

from django.conf import settings
from django.utils.module_loading import import_string
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.snapshots import WorkloadAuthenticator, create_snapshot, current
from ehrfire_core.tenancy.models import Tenant
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .fhir import BoundedJSONParser, FhirAPIView, request_id


class ClinicalSnapshotView(FhirAPIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    parser_classes = (BoundedJSONParser,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        try:
            if request.COOKIES or request.query_params or not request.headers.get("Authorization"):
                raise AccessDenied()
            backend = import_string(settings.EHRFIRE_WORKLOAD_AUTHENTICATOR)()
            if not isinstance(backend, WorkloadAuthenticator):
                raise AccessDenied()
            context = backend.authenticate(request)
            current(backend, context)
            if request.headers.get("X-EHRFIRE-Tenant-ID", str(context.tenant_id)) != str(
                context.tenant_id
            ):
                raise AccessDenied()
            tenant = Tenant.objects.get(pk=context.tenant_id, is_active=True)
        except Exception:
            raise AccessDenied() from None
        return Response(
            create_snapshot(
                tenant=tenant,
                payload=request.data,
                context=context,
                authenticator=backend,
                correlation_id=request_id(request),
            )
        )
