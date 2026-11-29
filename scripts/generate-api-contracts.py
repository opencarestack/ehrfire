#!/usr/bin/env python3
"""Generate checked-in OpenAPI and narrow Python/TS DTOs. Never duplicate FHIR models."""

import argparse
import json
from pathlib import Path

from ehrfire_api.contracts import openapi

ROOT = Path(__file__).resolve().parents[1]


def schema_type(schema, language):
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[1]
    if "const" in schema or "enum" in schema:
        values = schema.get("enum", [schema.get("const")])
        rendered = [repr(value) if language == "py" else json.dumps(value) for value in values]
        return f"Literal[{', '.join(rendered)}]" if language == "py" else " | ".join(rendered)
    kind = schema["type"]
    if kind == "array":
        child = schema_type(schema["items"], language)
        return f"list[{child}]" if language == "py" else f"Array<{child}>"
    return {
        "string": "str" if language == "py" else "string",
        "integer": "int" if language == "py" else "number",
        "boolean": "bool" if language == "py" else "boolean",
    }[kind]


def generated(document, language):
    output = [
        (
            "# Generated from openapi-v1.json; do not edit.\n# fmt: off\n"
            "from __future__ import annotations\n\n"
            "from typing import Any, Literal, NotRequired, TypedDict\n"
        )
        if language == "py"
        else "// Generated from openapi-v1.json; do not edit.\n"
    ]
    for name, schema in document["components"]["schemas"].items():
        if schema.get("additionalProperties") is True:
            output.append(
                f"{name} = dict[str, Any]\n"
                if language == "py"
                else f"export type {name} = Record<string, unknown>;\n"
            )
            continue
        output.append(
            f"class {name}(TypedDict):" if language == "py" else f"export interface {name} {{"
        )
        for key, field in schema["properties"].items():
            annotation = schema_type(field, language)
            optional = key not in schema["required"]
            if language == "py":
                output.append(
                    f"    {key}: {'NotRequired[' + annotation + ']' if optional else annotation}"
                )
            else:
                output.append(f"  {key}{'?' if optional else ''}: {annotation};")
        output.append("" if language == "py" else "}\n")
    return "\n".join(output).rstrip() + "\n"


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
document = openapi()
serialized = json.dumps(document, sort_keys=True, indent=2) + "\n"
outputs = {
    ROOT / "packages/rest-api/src/ehrfire_api/schemas/openapi-v1.json": serialized,
    ROOT / "packages/client/src/ehrfire_client/schemas/openapi-v1.json": serialized,
    ROOT / "packages/client/src/ehrfire_client/generated.py": generated(document, "py"),
}
# The web client is independently packaged outside the Django backend distribution.
web = ROOT / "packages/ehrfire-client"
outputs[web / "src/schema.ts"] = generated(document, "ts")
for path, expected in outputs.items():
    if args.check:
        if not path.exists() or path.read_text() != expected:
            raise SystemExit("EHRFire API contract/client drift: " + path.name)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(expected)
