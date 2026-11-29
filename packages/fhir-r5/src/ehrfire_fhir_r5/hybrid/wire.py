"""Bounded lossless JSON numbers and stable snapshots; not FHIR canonicalization."""

from __future__ import annotations

import json
from decimal import Decimal

from ehrfire_fhir_r5.artifacts import unique_object

MAX_BYTES = 2_000_000
MAX_DEPTH = 64
MAX_NODES = 100_000


class InvalidSnapshot(ValueError):
    pass


def dumps(value) -> str:
    nodes = 0

    def write(item, depth):
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise InvalidSnapshot("Snapshot complexity exceeds bound")
        if item is None:
            return "null"
        if type(item) is bool:
            return "true" if item else "false"
        if type(item) is int:
            return str(item)
        if isinstance(item, Decimal):
            if not item.is_finite():
                raise InvalidSnapshot("Non-finite number")
            return str(item)
        if type(item) is str:
            return json.dumps(item, ensure_ascii=False)
        if type(item) is list:
            return "[" + ",".join(write(v, depth + 1) for v in item) + "]"
        if type(item) is dict and all(type(k) is str for k in item):
            return (
                "{"
                + ",".join(
                    json.dumps(k, ensure_ascii=False) + ":" + write(item[k], depth + 1)
                    for k in sorted(item)
                )
                + "}"
            )
        raise InvalidSnapshot(
            "Use JSON-native values and Decimal; binary floats lose wire precision"
        )

    try:
        result = write(value, 0)
        if len(result.encode("utf-8")) > MAX_BYTES:
            raise InvalidSnapshot("Snapshot size exceeds bound")
        return result
    except (UnicodeError, RecursionError, OverflowError) as exc:
        raise InvalidSnapshot("Invalid or overlarge snapshot") from exc


def loads(content: str) -> object:
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_BYTES:
        raise InvalidSnapshot("Invalid or overlarge JSON input")

    def invalid_constant(value):
        raise InvalidSnapshot("Non-finite number")

    try:
        value = json.loads(
            content,
            parse_float=Decimal,
            parse_constant=invalid_constant,
            object_pairs_hook=unique_object,
        )
        dumps(value)
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidSnapshot("Invalid, duplicate-key or overlarge JSON input") from exc
