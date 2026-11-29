"""Reference classification only. No database lookup, fetch or tenant inference."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

ID = r"[A-Za-z0-9\-.]{1,64}"
RELATIVE = re.compile(
    rf"(?P<type>[A-Z][A-Za-z0-9]*)/(?P<id>{ID})(?:/_history/(?P<version>{ID}))?\Z"
)


@dataclass(frozen=True, slots=True)
class ReferenceValue:
    source_path: str
    original: dict
    form: str
    target_type: str | None = None
    logical_id: str | None = None
    version: str | None = None
    canonical_url: str | None = None
    resolution: str = "unresolved"


def classify_reference(value: dict, *, source_path: str) -> ReferenceValue:
    if not isinstance(value, dict):
        raise ValueError("Reference must be an object")
    original = copy.deepcopy(value)
    reference = value.get("reference")
    form, target_type, logical_id, version, canonical = "unresolved", None, None, None, None
    if reference is None and "identifier" in value:
        form = "logical"
    elif isinstance(reference, str):
        if re.fullmatch(rf"#{ID}", reference):
            form, logical_id = "contained", reference[1:]
        elif match := RELATIVE.fullmatch(reference):
            form = "versioned-relative" if match["version"] else "relative"
            target_type, logical_id, version = match["type"], match["id"], match["version"]
        else:
            try:
                parsed = urlsplit(reference)
            except ValueError:
                parsed = None
            if (
                parsed
                and parsed.scheme in {"https", "http"}
                and parsed.netloc
                and reference == reference.strip()
                and not any(ord(c) < 32 for c in reference)
            ):
                form, canonical = "absolute", reference
                parts = parsed.path.strip("/").split("/")
                tail = "/".join(parts[-4:])
                versioned = RELATIVE.fullmatch(tail)
                if versioned and versioned["version"]:
                    form, version = "versioned-absolute", versioned["version"]
                # An absolute URL never establishes a local logical ID or tenant.
            elif parsed and parsed.scheme == "urn":
                form = "urn"
    return ReferenceValue(source_path, original, form, target_type, logical_id, version, canonical)
