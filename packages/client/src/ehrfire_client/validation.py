"""Validate only the packaged schema subset; not a general JSON Schema engine."""

import json
import re
from datetime import datetime
from importlib.resources import files
from uuid import UUID

SCHEMAS = json.loads(files("ehrfire_client").joinpath("schemas/openapi-v1.json").read_text())[
    "components"
]["schemas"]


def _supported(schema):
    allowed = {
        "$ref",
        "type",
        "const",
        "enum",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "format",
        "pattern",
        "description",
        "x-ehrfire-stage",
    }
    if set(schema) - allowed or schema.get("type") not in {
        None,
        "object",
        "array",
        "string",
        "integer",
        "boolean",
    }:
        raise RuntimeError("Unsupported packaged contract schema")
    if schema.get("format") not in {None, "uuid", "date-time"}:
        raise RuntimeError("Unsupported packaged contract format")
    for child in schema.get("properties", {}).values():
        _supported(child)
    if "items" in schema:
        _supported(schema["items"])


for _schema in SCHEMAS.values():
    _supported(_schema)


def validate(name, value):
    try:
        if (
            len(
                json.dumps(
                    value, allow_nan=False, ensure_ascii=False, separators=(",", ":")
                ).encode()
            )
            > 1_048_576
        ):
            raise ValueError
        _validate(SCHEMAS[name], value)
    except KeyError, TypeError, ValueError, RecursionError:
        raise ValueError("EHRFire contract validation failed") from None


def _validate(schema, value):
    if "$ref" in schema:
        return _validate(SCHEMAS[schema["$ref"].rsplit("/", 1)[1]], value)
    expected = {"object": dict, "array": list, "integer": int, "string": str, "boolean": bool}[
        schema["type"]
    ]
    if type(value) is not expected:
        raise ValueError
    if "const" in schema and value != schema["const"]:
        raise ValueError
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError
    if expected is dict:
        if not set(schema.get("required", ())) <= value.keys():
            raise ValueError
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and value.keys() - props.keys():
            raise ValueError
        for key in value.keys() & props.keys():
            _validate(props[key], value[key])
    elif expected is list:
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 100):
            raise ValueError
        if schema.get("uniqueItems") and len(
            {json.dumps(item, sort_keys=True) for item in value}
        ) != len(value):
            raise ValueError
        for item in value:
            _validate(schema["items"], item)
    elif expected is str:
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1_048_576):
            raise ValueError
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise ValueError
        if schema.get("format") == "uuid" and str(UUID(value)) != value:
            raise ValueError
        if schema.get("format") == "date-time" and datetime.fromisoformat(value).tzinfo is None:
            raise ValueError
    elif expected is int and not schema.get("minimum", value) <= value <= schema.get(
        "maximum", value
    ):
        raise ValueError
