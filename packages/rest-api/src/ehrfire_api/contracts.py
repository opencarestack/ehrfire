"""Versioned API contracts and live schemas derived from installed R5 models."""

import re

from ehrfire_fhir_r5.registry import rest_resource_models

VERSION = "1.0.0"


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def obj(properties, required=None, **extra):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
        **extra,
    }


def array(items, maximum=20):
    return {"type": "array", "items": items, "minItems": 1, "maxItems": maximum}


def schemas(resource_type, bundle_types):
    string = {"type": "string", "minLength": 1, "maxLength": 256}
    identifier = {"type": "string", "pattern": r"^[A-Za-z0-9.-]{1,64}$"}
    uuid = {"type": "string", "format": "uuid"}
    number = {"type": "integer", "minimum": 1, "maximum": 2147483647}
    timestamp = {"type": "string", "format": "date-time"}
    digest = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    resource_ref = {"resource_type": resource_type, "logical_id": identifier, "version": number}
    return {
        "FHIRResource": obj(
            {"resourceType": resource_type},
            additionalProperties=True,
            description=(
                "Opaque R5 JSON validated by the server; no duplicated generated FHIR types."
            ),
        ),
        "FHIRBundle": obj(
            {
                "resourceType": {"type": "string", "const": "Bundle"},
                "type": {
                    "type": "string",
                    "enum": [
                        "collection",
                        "history",
                        "searchset",
                        "batch-response",
                        "transaction-response",
                    ],
                },
            },
            additionalProperties=True,
        ),
        "OutcomeIssue": obj({"severity": string, "code": string, "diagnostics": string}),
        "OperationOutcome": obj(
            {
                "resourceType": {"type": "string", "const": "OperationOutcome"},
                "issue": array(ref("OutcomeIssue")),
            }
        ),
        "ResourceRef": obj(resource_ref),
        "VersionEvidence": obj({**resource_ref, "content_hash": digest}),
        "DecisionEvidence": obj(
            {"decision_id": uuid, "policy_version": string, "authority_revision": string}
        ),
        "SnapshotAuthority": obj(
            {
                "workload_id": string,
                "delegation_id": uuid,
                "decisions": array(ref("DecisionEvidence"), 22),
            }
        ),
        "SnapshotRequest": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "patient_id": identifier,
                "encounter_id": identifier,
                "categories": {
                    **array(
                        {"type": "string", "enum": ["demographics", "encounter", "observations"]}, 3
                    ),
                    "uniqueItems": True,
                },
                "resources": array(ref("ResourceRef")),
            },
            ["schema_version", "patient_id", "categories", "resources"],
        ),
        "SnapshotResponse": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "snapshot_id": uuid,
                "tenant_id": uuid,
                "purpose": {"type": "string", "const": "synthetic-demo"},
                "correlation_id": uuid,
                "captured_at": timestamp,
                "clinical_approved": {"type": "boolean", "const": False},
                "bundle": ref("FHIRBundle"),
                "content_hash": digest,
                "versions": array(ref("VersionEvidence")),
                "authority": ref("SnapshotAuthority"),
            }
        ),
        "BundleEntryRequest": obj(
            {
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE"]},
                "url": {
                    "type": "string",
                    "pattern": (
                        rf"^({bundle_types})"
                        r"(/[A-Za-z0-9.-]{1,64}(/_history/[1-9][0-9]*)?)?$"
                    ),
                },
                "ifMatch": {"type": "string", "pattern": r'^(W/)?"[1-9][0-9]*"$'},
            },
            ["method", "url"],
        ),
        "BundleEntry": obj(
            {
                "fullUrl": {"type": "string", "pattern": "^urn:uuid:[0-9a-f-]{36}$"},
                "resource": ref("FHIRResource"),
                "request": ref("BundleEntryRequest"),
            },
            ["request"],
        ),
        "BundleRequest": obj(
            {
                "resourceType": {"type": "string", "const": "Bundle"},
                "type": {"type": "string", "enum": ["batch", "transaction"]},
                "entry": array(ref("BundleEntry")),
            },
            description=(
                "Disabled by default; bounded exact-URL interactions only. Creates"
                " require stable fullUrl UUIDs; PUT/DELETE require ifMatch. No "
                "overall Bundle idempotency receipt."
            ),
        ),
        "GrantIntentDraft": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "patient_id": identifier,
                "recipient_principal_id": uuid,
                "purpose": string,
                "resource_types": array(resource_type, 3),
                "expires_at": timestamp,
            },
            description="DESIGN ONLY. No grant endpoint, identity proof or policy approval.",
            **{"x-ehrfire-stage": "design-only"},
        ),
        "AmendmentIntentDraft": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "source": ref("ResourceRef"),
                "statement": {"type": "string", "minLength": 1, "maxLength": 2048},
            },
            description=(
                "DESIGN ONLY. A request for review, never permission to change signed content."
            ),
            **{"x-ehrfire-stage": "design-only"},
        ),
        "TransparencyQueryDraft": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "patient_id": identifier,
                "count": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            description="DESIGN ONLY. Disclosure rules and response fields await M07.",
            **{"x-ehrfire-stage": "design-only"},
        ),
        "ProposedUpdateDraft": obj(
            {
                "schema_version": {"type": "string", "const": VERSION},
                "snapshot_id": uuid,
                "source": ref("ResourceRef"),
                "resource": ref("FHIRResource"),
            },
            description="DESIGN ONLY. No promotion endpoint or worker chart-write authority.",
            **{"x-ehrfire-stage": "design-only"},
        ),
    }


def _resource_schemas(components, resource_models):
    resources = []
    for resource_type, model in resource_models.items():
        name = f"R5{resource_type}"
        schema = model.model_json_schema(ref_template=f"#/components/schemas/{name}_{{model}}")
        for definition, value in schema.pop("$defs", {}).items():
            components[f"{name}_{definition}"] = value
        schema["properties"]["resourceType"] = {"const": resource_type}
        schema.setdefault("required", []).append("resourceType")
        components[name] = schema
        resources.append(ref(name))
    if resources:
        components["FHIRResource"] = {"oneOf": resources}


def openapi(*, include_resource_schemas=False):
    resource_models = rest_resource_models()
    resource_type = (
        {"type": "string", "enum": list(resource_models)} if resource_models else {"not": {}}
    )
    bundle_types = "|".join(map(re.escape, resource_models)) or "(?!)"
    components = schemas(resource_type, bundle_types)
    if include_resource_schemas:
        _resource_schemas(components, resource_models)

    def operation(
        name,
        *,
        request=None,
        response="FHIRResource",
        code="200",
        public=False,
        media="application/fhir+json",
    ):
        result = {
            "operationId": name,
            "security": [] if public else [{"browserSession": []}],
            "responses": {
                code: {
                    "description": "Bounded synthetic response",
                    "content": {media: {"schema": ref(response)}},
                },
                "default": {
                    "description": "Sanitized failure",
                    "content": {"application/fhir+json": {"schema": ref("OperationOutcome")}},
                },
            },
        }
        if request:
            result["requestBody"] = {"required": True, "content": {media: {"schema": ref(request)}}}
        return result

    paths = {
        "/fhir/R5/metadata": {
            "get": {
                **operation("getCapabilities", public=True),
                "responses": {
                    "200": {
                        "description": "Experimental R5 CapabilityStatement with engine identity",
                        "content": {"application/fhir+json": {"schema": {"type": "object"}}},
                    }
                },
            }
        },
        "/fhir/R5": {
            "post": {
                **operation("submitBundle", request="BundleRequest", response="FHIRBundle"),
                "x-ehrfire-default-disabled": True,
            }
        },
        "/fhir/R5/{resource_type}": {
            "get": operation("listResources", response="FHIRBundle"),
            "post": operation("createResource", request="FHIRResource", code="201"),
        },
        "/fhir/R5/{resource_type}/{logical_id}": {
            "get": operation("readResource"),
            "put": operation("updateResource", request="FHIRResource"),
            "delete": operation("deleteResource", code="204"),
        },
        "/fhir/R5/{resource_type}/{logical_id}/_history": {
            "get": operation("resourceHistory", response="FHIRBundle")
        },
        "/fhir/R5/{resource_type}/{logical_id}/_history/{version}": {
            "get": operation("readVersion")
        },
        "/fhir/R5/{resource_type}/_search": {
            "post": {
                **operation("searchResources", response="FHIRBundle"),
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/x-www-form-urlencoded": {
                            "schema": {
                                "type": "object",
                                "additionalProperties": {"type": "string", "maxLength": 512},
                                "description": (
                                    "Type-specific allowlist from CapabilityStatement. "
                                    "_count 1..100, _cursor optional. Repeat the same "
                                    "body filters for cursor paging;"
                                    " cursors are not snapshot isolation."
                                ),
                            }
                        }
                    },
                },
            }
        },
        "/internal/v1/clinical-snapshots": {
            "post": {
                **operation(
                    "createClinicalSnapshot",
                    request="SnapshotRequest",
                    response="SnapshotResponse",
                    media="application/json",
                ),
                "security": [{"verifiedWorkload": []}],
                "description": (
                    "Private workload plus delegated user context. No authenticator "
                    "shipped; cookies/session fallback forbidden. Reauthorization on "
                    "every request."
                ),
            }
        },
    }
    path_parameters = {
        "resource_type": resource_type,
        "logical_id": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,64}$"},
        "version": {"type": "integer", "minimum": 1, "maximum": 2147483647},
    }
    for path, operations in paths.items():
        operations["parameters"] = [
            {"in": "path", "name": key, "required": True, "schema": value}
            for key, value in path_parameters.items()
            if "{" + key + "}" in path
        ]
        for method, value in list(operations.items()):
            if method == "parameters" or value["operationId"] == "getCapabilities":
                continue
            if not path.startswith("/internal"):
                value["parameters"] = [
                    {
                        "in": "header",
                        "name": "X-EHRFIRE-Tenant-ID",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    }
                ]
                if method in {"post", "put", "delete"}:
                    value["parameters"].append(
                        {
                            "in": "header",
                            "name": "X-CSRFToken",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    )
            if value["operationId"] in {"updateResource", "deleteResource", "createResource"}:
                header = "Idempotency-Key" if method == "post" else "If-Match"
                value["parameters"].append(
                    {"in": "header", "name": header, "required": True, "schema": {"type": "string"}}
                )
    for route in paths.values():
        for method, operation in route.items():
            if method not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                continue
            for status in ("401", "413", "414", "429", "503"):
                operation["responses"].setdefault(
                    status,
                    {
                        "description": (
                            "Shared request/session infrastructure failure; "
                            "not a clinical authorization decision"
                        ),
                        "content": {"application/fhir+json": {"schema": ref("OperationOutcome")}},
                    },
                )
    # DELETE success is bodyless.
    paths["/fhir/R5/{resource_type}/{logical_id}"]["delete"]["responses"]["204"].pop("content")
    for method in ("put", "delete"):
        paths["/fhir/R5/{resource_type}/{logical_id}"][method]["responses"]["412"] = {
            "description": "If-Match does not identify the current version",
            "content": {"application/fhir+json": {"schema": ref("OperationOutcome")}},
        }
    for route, extra in (
        ("/fhir/R5/{resource_type}", {"_cursor": {"type": "string", "maxLength": 512}}),
        (
            "/fhir/R5/{resource_type}/{logical_id}/_history",
            {"_before": {"type": "integer", "minimum": 1}},
        ),
    ):
        paths[route]["get"]["parameters"].extend(
            {"in": "query", "name": key, "required": False, "schema": schema}
            for key, schema in {
                "_count": {"type": "integer", "minimum": 1, "maximum": 100},
                **extra,
            }.items()
        )
    return {
        "openapi": "3.1.0",
        "info": {"title": "EHRFire bounded synthetic API", "version": VERSION},
        "servers": [{"url": "/"}],
        "paths": paths,
        "x-ehrfire-request-byte-limit": 1048576,
        "x-ehrfire-clinical-approved": False,
        "components": {
            "schemas": components,
            "securitySchemes": {
                "browserSession": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "ehrfire_sessionid",
                    "description": (
                        "Authenticated session plus CSRF on unsafe methods; never an "
                        "authorization grant."
                    ),
                },
                "verifiedWorkload": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "Authorization",
                    "description": (
                        "Opaque credential verified by the unconfigured "
                        "workload/delegation authenticator. Header presence alone never "
                        "authenticates."
                    ),
                },
            },
        },
    }
