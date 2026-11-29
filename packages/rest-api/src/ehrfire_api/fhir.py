from __future__ import annotations

import io
import json
import re
import uuid
from collections.abc import Mapping
from datetime import datetime
from email.utils import format_datetime
from typing import Any

from django.conf import settings
from django.core import signing
from django.core.exceptions import RequestDataTooBig
from django.http import Http404
from django.urls import reverse
from django.utils.crypto import salted_hmac
from ehrfire_core.authorization import Action, AuthorizationRequest, Principal
from ehrfire_core.authorization.enforcement import AccessDenied
from ehrfire_core.fhir_store.services import (
    ResourceConflict,
    ResourceNotFound,
    UnsupportedSearch,
    VersionConflict,
    create_resource,
    delete_resource,
    read_resource,
    read_resource_version,
    resource_history,
    search_resources,
    update_resource,
)
from ehrfire_core.representation import resource_json
from ehrfire_core.tenancy.models import Tenant, TenantMembership
from ehrfire_fhir_r5 import FHIR_VERSION, InvalidFHIRResource
from ehrfire_fhir_r5.catalog import SEARCH_PARAMETERS
from ehrfire_fhir_r5.registry import rest_resource_models
from rest_framework import exceptions, status
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from . import RELEASE_VERSION

FHIR_MEDIA_TYPE = "application/fhir+json"
FHIR_BASE = "/fhir/R5"
MAX_BODY_BYTES = 1_048_576
CURSOR_EXTENSION = "urn:ehrfire:search-cursor:1"

ETAG_PATTERN = re.compile(r'^(?:W/)?"(?P<version>[1-9][0-9]*)"$')


def operation_outcome(code: str, diagnostics: str) -> dict[str, object]:
    return {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": "error",
                "code": code,
                "diagnostics": diagnostics,
            }
        ],
    }


def fhir_response(
    payload: Mapping[str, Any],
    *,
    response_status: int = status.HTTP_200_OK,
    headers: Mapping[str, str] | None = None,
) -> Response:
    return Response(
        dict(payload),
        status=response_status,
        headers=dict(headers or {}),
        content_type=FHIR_MEDIA_TYPE,
    )


class BoundedJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        raw = stream.read(MAX_BODY_BYTES + 1)
        if len(raw) > MAX_BODY_BYTES:
            raise RequestDataTooBig()

        def pairs(values):
            result = {}
            for key, value in values:
                if key in result:
                    raise ValueError
                result[key] = value
            return result

        try:
            return json.loads(
                raw,
                object_pairs_hook=pairs,
                parse_constant=lambda value: (_ for _ in ()).throw(ValueError()),
            )
        except ValueError, UnicodeError, RecursionError:
            raise exceptions.ParseError("Invalid JSON request") from None


class FHIRJSONParser(BoundedJSONParser):
    media_type = FHIR_MEDIA_TYPE


class BoundedFormParser(FormParser):
    def parse(self, stream, media_type=None, parser_context=None):
        raw = stream.read(MAX_BODY_BYTES + 1)
        if len(raw) > MAX_BODY_BYTES:
            raise RequestDataTooBig()
        return super().parse(io.BytesIO(raw), media_type, parser_context)


class FHIRJSONRenderer(JSONRenderer):
    media_type = FHIR_MEDIA_TYPE
    format = "json"


def tenant_for_request(request: Request, *, write: bool = False) -> Tenant:
    if not getattr(request.user, "is_authenticated", False):
        raise exceptions.NotAuthenticated()
    supplied = request.headers.get("X-EHRFIRE-Tenant-ID", "")
    try:
        tenant_id = uuid.UUID(supplied)
    except ValueError as exc:
        raise exceptions.PermissionDenied("Active tenant membership is required") from exc
    memberships = TenantMembership.objects.select_related("tenant").filter(
        tenant_id=tenant_id,
        tenant__is_active=True,
        user=request.user,
        is_active=True,
    )
    membership = memberships.first()
    if membership is None:
        raise exceptions.PermissionDenied("Active tenant membership is required")
    write_roles = {
        TenantMembership.Role.ADMINISTRATOR,
        TenantMembership.Role.CLINICIAN,
        TenantMembership.Role.NURSE,
    }
    if write and not memberships.filter(role__in=write_roles).exists():
        raise exceptions.PermissionDenied("Clinical write access is not permitted")
    return membership.tenant


def authorization_for_request(
    request: Request,
    action: Action,
    resource_type: str,
    logical_id: str | None = None,
    version: int | None = None,
) -> AuthorizationRequest:
    tenant = tenant_for_request(
        request, write=action in {Action.CREATE, Action.UPDATE, Action.DELETE}
    )
    return AuthorizationRequest(
        principal=Principal(subject=str(request.user.pk)),
        tenant_id=tenant.pk,
        action=action,
        resource_type=resource_type,
        logical_id=logical_id,
        version=version,
        correlation_id=request_id(request),
    )


def request_id(request: Request) -> uuid.UUID:
    if not hasattr(request, "_ehrfire_request_id"):
        supplied = request.headers.get("X-Request-ID", "")
        try:
            request._ehrfire_request_id = uuid.UUID(supplied)
        except ValueError:
            request._ehrfire_request_id = uuid.uuid4()
    return request._ehrfire_request_id


def parse_if_match(request: Request) -> int:
    supplied = request.headers.get("If-Match", "")
    matched = ETAG_PATTERN.fullmatch(supplied)
    if matched is None:
        raise exceptions.ParseError('If-Match must contain a resource ETag such as W/"1"')
    if len(matched.group("version")) > 10 or int(matched.group("version")) > 2147483647:
        raise exceptions.ParseError("Invalid version precondition")
    return int(matched.group("version"))


def fhir_path(request: Request, name: str, **kwargs: str | int) -> str:
    namespace = request.resolver_match.namespace if request.resolver_match else ""
    return reverse(f"{namespace}:{name}" if namespace else name, kwargs=kwargs)


def version_headers(
    request: Request,
    resource_type: str,
    logical_id: str,
    version: int,
    recorded_at: datetime,
) -> dict[str, str]:
    return {
        "ETag": f'W/"{version}"',
        "Last-Modified": format_datetime(recorded_at, usegmt=True),
        "Location": fhir_path(
            request,
            "fhir-resource-version",
            resource_type=resource_type,
            logical_id=logical_id,
            version=version,
        ),
    }


class FhirAPIView(APIView):
    """Translate all expected failures to minimally revealing OperationOutcome values."""

    parser_classes = (FHIRJSONParser, BoundedJSONParser)
    renderer_classes = (FHIRJSONRenderer,)

    def initial(self, request, *args, **kwargs):
        kind = kwargs.get("resource_type")
        if kind is not None and kind not in rest_resource_models():
            raise Http404
        logical_id = kwargs.get("logical_id")
        if logical_id is not None and re.fullmatch(r"[A-Za-z0-9.-]{1,64}", logical_id) is None:
            raise Http404
        if "version" in kwargs and not 1 <= kwargs["version"] <= 2147483647:
            raise Http404
        if request.query_params and not (
            request.method == "GET"
            and isinstance(self, (ResourceCollectionView, ResourceHistoryView))
        ):
            raise UnsupportedSearch("Unsupported query parameters")
        for header in (request.content_type, request.headers.get("Accept", "")):
            versions = re.findall(r'fhirVersion\s*=\s*"?([^";, ]+)', header, re.IGNORECASE)
            if any(value not in {"5.0", "5.0.0"} for value in versions):
                raise exceptions.UnsupportedMediaType("Unsupported FHIR version")
        return super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        response["X-Request-ID"] = str(request_id(request))
        response["Vary"] = "Accept, Cookie, Authorization, X-EHRFIRE-Tenant-ID"
        return response

    def handle_exception(self, exc: Exception) -> Response:
        if isinstance(exc, RequestDataTooBig):
            return fhir_response(
                operation_outcome("too-long", "Request exceeds the size limit"), response_status=413
            )
        if isinstance(exc, exceptions.NotAuthenticated):
            return fhir_response(
                operation_outcome("login", "Authentication is required"),
                response_status=status.HTTP_401_UNAUTHORIZED,
            )
        if isinstance(exc, (exceptions.PermissionDenied, AccessDenied)):
            return fhir_response(
                operation_outcome("forbidden", "Access is not permitted"),
                response_status=status.HTTP_403_FORBIDDEN,
            )
        if isinstance(exc, exceptions.ParseError | InvalidFHIRResource):
            return fhir_response(
                operation_outcome("invalid", "Request validation failed"),
                response_status=status.HTTP_400_BAD_REQUEST,
            )
        if isinstance(exc, exceptions.UnsupportedMediaType):
            return fhir_response(
                operation_outcome("invalid", "Content-Type must identify a supported JSON format"),
                response_status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            )
        if isinstance(exc, exceptions.NotAcceptable):
            return fhir_response(
                operation_outcome("not-supported", "Requested response format is not supported"),
                response_status=status.HTTP_406_NOT_ACCEPTABLE,
            )
        if isinstance(exc, exceptions.MethodNotAllowed):
            return fhir_response(
                operation_outcome("not-supported", "FHIR interaction is not supported"),
                response_status=status.HTTP_405_METHOD_NOT_ALLOWED,
            )
        if isinstance(exc, exceptions.Throttled):
            return fhir_response(
                operation_outcome("throttled", "Request rate limit exceeded"),
                response_status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        if isinstance(exc, UnsupportedSearch):
            return fhir_response(
                operation_outcome("not-supported", str(exc)),
                response_status=status.HTTP_400_BAD_REQUEST,
            )
        if isinstance(exc, VersionConflict):
            return fhir_response(
                operation_outcome("conflict", "Version precondition failed"), response_status=412
            )
        if isinstance(exc, ResourceConflict):
            return fhir_response(
                operation_outcome("conflict", str(exc)),
                response_status=status.HTTP_409_CONFLICT,
            )
        if isinstance(exc, (ResourceNotFound, Http404)):
            return fhir_response(
                operation_outcome("not-found", "FHIR resource was not found"),
                response_status=status.HTTP_404_NOT_FOUND,
            )
        if isinstance(exc, exceptions.ValidationError):
            return fhir_response(
                operation_outcome("invalid", "Request validation failed"),
                response_status=status.HTTP_400_BAD_REQUEST,
            )
        if isinstance(exc, exceptions.APIException):
            return fhir_response(
                operation_outcome("processing", "Request could not be completed"),
                response_status=exc.status_code,
            )
        # Do not reflect provider/database payloads or exception traces into a response.
        return fhir_response(
            operation_outcome("exception", "Request could not be completed"), response_status=500
        )


class CapabilityStatementView(FhirAPIView):
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        resources = []
        for resource_type in sorted(rest_resource_models()):
            search_parameters = SEARCH_PARAMETERS[resource_type].items()
            resources.append(
                {
                    "type": resource_type,
                    "profile": f"http://hl7.org/fhir/StructureDefinition/{resource_type}",
                    "documentation": (
                        "Synthetic-only bounded experiment; no official conformance. "
                        "Search values use POST _search. Dates match stored lexemes only."
                    ),
                    "interaction": [
                        {"code": "read"},
                        {"code": "vread"},
                        {"code": "update"},
                        {"code": "create"},
                        {"code": "delete"},
                        {"code": "search-type"},
                        {"code": "history-instance"},
                    ],
                    "versioning": "versioned-update",
                    "conditionalCreate": False,
                    "conditionalUpdate": False,
                    "searchParam": [
                        {"name": parameter, "type": parameter_type}
                        for parameter, parameter_type in search_parameters
                    ],
                }
            )
        return fhir_response(
            {
                "resourceType": "CapabilityStatement",
                "status": "draft",
                "experimental": True,
                "date": "2026-09-16",
                "kind": "instance",
                "fhirVersion": FHIR_VERSION,
                "software": {
                    "name": "EHRFire",
                    "version": getattr(settings, "EHRFIRE_RELEASE_VERSION", RELEASE_VERSION),
                },
                "format": ["application/fhir+json"],
                "implementation": {
                    "description": getattr(settings, "EHRFIRE_BRAND_NAME", "EHRFire")
                    + " — EHRFire synthetic reference API"
                },
                "rest": [
                    {
                        "mode": "server",
                        "resource": resources,
                        "security": {
                            "description": (
                                "Default-deny repository; session CSRF. "
                                "No OIDC/SMART or clinical authorization approval."
                            )
                        },
                        **(
                            {"interaction": [{"code": "batch"}, {"code": "transaction"}]}
                            if getattr(settings, "EHRFIRE_BUNDLES_ENABLED", False) is True
                            else {}
                        ),
                    }
                ],
            }
        )


class ResourceCollectionView(FhirAPIView):
    def get(self, request: Request, resource_type: str) -> Response:
        if set(request.query_params) - {"_count", "_cursor"}:
            raise UnsupportedSearch("Search values must use a POST _search body, not a URL")
        return search_response(request, resource_type, request.query_params)

    def post(self, request: Request, resource_type: str) -> Response:
        if not isinstance(request.data, Mapping):
            raise exceptions.ParseError("FHIR request body must be a JSON object")
        tenant = tenant_for_request(request, write=True)
        result = create_resource(
            authorization=authorization_for_request(
                request, Action.CREATE, resource_type, request.data.get("id")
            ),
            tenant=tenant,
            resource_type=resource_type,
            payload=request.data,
            idempotency_key=request.headers.get("Idempotency-Key", ""),
            actor=request.user,
            request_id=request_id(request),
        )
        version = result.version
        return fhir_response(
            resource_json(version),
            response_status=status.HTTP_201_CREATED,
            headers={
                **version_headers(
                    request,
                    resource_type,
                    version.resource.logical_id,
                    version.version,
                    version.recorded_at,
                ),
                "Idempotency-Replayed": str(result.replayed).lower(),
            },
        )


class ResourceDetailView(FhirAPIView):
    def get(self, request: Request, resource_type: str, logical_id: str) -> Response:
        tenant = tenant_for_request(request)
        version = read_resource(
            authorization=authorization_for_request(
                request, Action.READ, resource_type, logical_id
            ),
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
        )
        if version.is_deleted:
            return fhir_response(
                operation_outcome("deleted", "FHIR resource was deleted"),
                response_status=status.HTTP_410_GONE,
                headers=version_headers(
                    request,
                    resource_type,
                    logical_id,
                    version.version,
                    version.recorded_at,
                ),
            )
        return fhir_response(
            resource_json(version),
            headers=version_headers(
                request,
                resource_type,
                logical_id,
                version.version,
                version.recorded_at,
            ),
        )

    def put(self, request: Request, resource_type: str, logical_id: str) -> Response:
        if not isinstance(request.data, Mapping):
            raise exceptions.ParseError("FHIR request body must be a JSON object")
        version = update_resource(
            authorization=authorization_for_request(
                request, Action.UPDATE, resource_type, logical_id
            ),
            tenant=tenant_for_request(request, write=True),
            resource_type=resource_type,
            logical_id=logical_id,
            payload=request.data,
            expected_version=parse_if_match(request),
            actor=request.user,
            request_id=request_id(request),
        )
        return fhir_response(
            resource_json(version),
            headers=version_headers(
                request,
                resource_type,
                logical_id,
                version.version,
                version.recorded_at,
            ),
        )

    def delete(self, request: Request, resource_type: str, logical_id: str) -> Response:
        version = delete_resource(
            authorization=authorization_for_request(
                request, Action.DELETE, resource_type, logical_id
            ),
            tenant=tenant_for_request(request, write=True),
            resource_type=resource_type,
            logical_id=logical_id,
            expected_version=parse_if_match(request),
            actor=request.user,
            request_id=request_id(request),
        )
        return Response(
            status=status.HTTP_204_NO_CONTENT,
            headers=version_headers(
                request,
                resource_type,
                logical_id,
                version.version,
                version.recorded_at,
            ),
        )


class ResourceHistoryView(FhirAPIView):
    def get(self, request: Request, resource_type: str, logical_id: str) -> Response:
        tenant = tenant_for_request(request)
        if set(request.query_params) - {"_count", "_before"} or any(
            len(request.query_params.getlist(key)) != 1 for key in request.query_params
        ):
            raise UnsupportedSearch("Unsupported history controls")
        try:
            count = int(request.query_params.get("_count", "50"))
            before = (
                int(request.query_params["_before"]) if "_before" in request.query_params else None
            )
        except ValueError:
            raise UnsupportedSearch("Invalid history controls") from None
        versions = resource_history(
            limit=count,
            before=before,
            authorization=authorization_for_request(
                request, Action.HISTORY, resource_type, logical_id
            ),
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
        )
        return fhir_response(
            {
                "resourceType": "Bundle",
                "type": "history",
                "link": [
                    {"relation": "self", "url": request.build_absolute_uri(request.path)},
                    *(
                        [
                            {
                                "relation": "next",
                                "url": request.build_absolute_uri(request.path)
                                + f"?_count={count}&_before={versions[-1].version}",
                            }
                        ]
                        if len(versions) == count
                        else []
                    ),
                ],
                "entry": [
                    {
                        "fullUrl": request.build_absolute_uri(
                            fhir_path(
                                request,
                                "fhir-resource-detail",
                                resource_type=resource_type,
                                logical_id=logical_id,
                            )
                        ),
                        **({} if version.is_deleted else {"resource": resource_json(version)}),
                        "request": {
                            "method": (
                                "DELETE"
                                if version.is_deleted
                                else "POST"
                                if version.version == 1
                                else "PUT"
                            ),
                            "url": (
                                resource_type
                                if version.version == 1
                                else f"{resource_type}/{logical_id}"
                            ),
                        },
                        "response": {
                            "status": (
                                "204"
                                if version.is_deleted
                                else "201"
                                if version.version == 1
                                else "200"
                            ),
                            "location": (
                                f"{resource_type}/{logical_id}/_history/{version.version}"
                            ),
                            "etag": f'W/"{version.version}"',
                            "lastModified": version.recorded_at.isoformat().replace("+00:00", "Z"),
                        },
                    }
                    for version in versions
                ],
            }
        )


class ResourceVersionView(FhirAPIView):
    def get(
        self,
        request: Request,
        resource_type: str,
        logical_id: str,
        version: int,
    ) -> Response:
        tenant = tenant_for_request(request)
        stored = read_resource_version(
            authorization=authorization_for_request(
                request, Action.VREAD, resource_type, logical_id, version
            ),
            tenant=tenant,
            resource_type=resource_type,
            logical_id=logical_id,
            version=version,
        )
        if stored.is_deleted:
            return fhir_response(
                operation_outcome("deleted", "FHIR resource version is a deletion tombstone"),
                response_status=status.HTTP_410_GONE,
                headers=version_headers(
                    request,
                    resource_type,
                    logical_id,
                    stored.version,
                    stored.recorded_at,
                ),
            )
        return fhir_response(
            resource_json(stored),
            headers=version_headers(
                request,
                resource_type,
                logical_id,
                stored.version,
                stored.recorded_at,
            ),
        )


def search_response(request, resource_type, values):
    if not hasattr(values, "getlist") or any(len(values.getlist(key)) != 1 for key in values):
        raise UnsupportedSearch("Repeated or malformed search parameters")
    if len(values) > 12 or any(len(value) > 512 for value in values.values()):
        raise UnsupportedSearch("Search exceeds parameter limits")
    parameters = {key: value for key, value in values.items() if key not in {"_count", "_cursor"}}
    try:
        count = int(values.get("_count", "50"))
    except ValueError:
        raise UnsupportedSearch("Invalid search count") from None
    tenant = tenant_for_request(request)
    binding = salted_hmac(
        "ehrfire-search-v1",
        json.dumps(
            [str(tenant.pk), str(request.user.pk), resource_type, count, parameters], sort_keys=True
        ),
        algorithm="sha256",
    ).hexdigest()
    after = None
    if values.get("_cursor"):
        try:
            cursor = signing.loads(values["_cursor"], salt="ehrfire-search-v1", max_age=300)
            if set(cursor) != {"binding", "after"} or cursor["binding"] != binding:
                raise ValueError
            after = uuid.UUID(cursor["after"])
        except signing.BadSignature, TypeError, ValueError, KeyError:
            raise UnsupportedSearch("Invalid or expired search cursor") from None
    versions = search_resources(
        tenant=tenant,
        resource_type=resource_type,
        parameters=parameters,
        limit=count,
        after=after,
        authorization=authorization_for_request(request, Action.SEARCH, resource_type),
    )
    bundle = {
        "resourceType": "Bundle",
        "type": "searchset",
        "entry": [
            {
                "fullUrl": request.build_absolute_uri(
                    fhir_path(
                        request,
                        "fhir-resource-detail",
                        resource_type=resource_type,
                        logical_id=version.resource.logical_id,
                    )
                ),
                "resource": resource_json(version),
                "search": {"mode": "match"},
            }
            for version in versions
        ],
    }
    if len(versions) == count:
        bundle["extension"] = [
            {
                "url": CURSOR_EXTENSION,
                "valueString": signing.dumps(
                    {"binding": binding, "after": str(versions[-1].resource_id)},
                    salt="ehrfire-search-v1",
                ),
            }
        ]
    return fhir_response(bundle)


class ResourceSearchView(FhirAPIView):
    parser_classes = (BoundedFormParser,)

    def post(self, request, resource_type):
        if request.query_params:
            raise UnsupportedSearch("Search parameters belong in the request body")
        return search_response(request, resource_type, request.data)


class UnsupportedFHIRView(FhirAPIView):
    permission_classes = (AllowAny,)

    def initial(self, request, *args, **kwargs):
        raise Http404
