"""Bounded profile-registry mechanics, not an IG publisher or FHIRPath engine.

Base entries provide structural experiments only. Must Support is descriptive,
not minimum cardinality. Tenant/jurisdiction overlays intersect constraints;
there is no automatic country-pack/profile selection or clinical approval.
"""

import json
import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from types import MappingProxyType

from .catalog import VALIDATION_TYPES
from .terminology import Coding, TerminologyPin, ValidationRequest, exact_version, validate_binding

REGISTRY_VERSION = "ehrfire.profiles/1.0.0"
PATH = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*\Z")


class ProfileRejected(ValueError):
    def __init__(self):
        super().__init__("Resource profile or constraint is not supported")


@dataclass(frozen=True)
class Binding:
    path: str
    value_set: str
    version: str
    pin: TerminologyPin
    strength: str = "required"


@dataclass(frozen=True)
class Invariant:
    """Explicit small rule vocabulary, not arbitrary FHIRPath evaluation."""

    rule: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class Profile:
    canonical: str
    version: str
    resource_type: str
    required_paths: tuple[str, ...] = ()
    must_support_paths: tuple[str, ...] = ()
    # None preserves ordinary extensions without claiming their interpretation.
    permitted_extensions: tuple[str, ...] | None = None
    invariants: tuple[Invariant, ...] = ()
    bindings: tuple[Binding, ...] = ()
    fhir_release: str = "5.0.0"

    def __post_init__(self):
        if (
            type(self.canonical) is not str
            or not self.canonical.startswith(("https://", "http://"))
            or "|" in self.canonical
            or not exact_version(self.version)
            or self.fhir_release != "5.0.0"
            or self.resource_type not in VALIDATION_TYPES
        ):
            raise ProfileRejected()
        if (
            type(self.required_paths) is not tuple
            or type(self.must_support_paths) is not tuple
            or type(self.invariants) is not tuple
            or type(self.bindings) is not tuple
            or (
                self.permitted_extensions is not None
                and type(self.permitted_extensions) is not tuple
            )
        ):
            raise ProfileRejected()
        paths = self.required_paths + self.must_support_paths
        if self.permitted_extensions is not None and any(
            type(url) is not str or not url for url in self.permitted_extensions
        ):
            raise ProfileRejected()
        for invariant in self.invariants:
            if (
                type(invariant) is not Invariant
                or type(invariant.paths) is not tuple
                or type(invariant.rule) is not str
                or invariant.rule not in {"at-most-one", "requires"}
                or len(invariant.paths) != 2
            ):
                raise ProfileRejected()
            paths += invariant.paths
        for binding in self.bindings:
            if (
                type(binding) is not Binding
                or binding.strength != "required"
                or type(binding.value_set) is not str
                or not binding.value_set
                or not exact_version(binding.version)
                or type(binding.pin) is not TerminologyPin
            ):
                raise ProfileRejected()  # Extensible/preferred need separately reviewed semantics.
            paths += (binding.path,)
        if any(not isinstance(path, str) or PATH.fullmatch(path) is None for path in paths):
            raise ProfileRejected()

    @property
    def key(self):
        return f"{self.canonical}|{self.version}"


def values_at(value, path):
    """Only dotted element paths, with repetition flattening; never eval/FHIRPath."""
    current = [value]
    for key in path.split("."):
        following = []
        for item in current:
            if isinstance(item, dict) and key in item:
                child = item[key]
                following.extend(child if isinstance(child, list) else [child])
        current = following
    return [value for value in current if value is not None]


def extensions(value):
    if isinstance(value, dict):
        if value.get("modifierExtension") or value.get("implicitRules"):
            raise ProfileRejected()  # No semantic handlers approved.
        for key, child in value.items():
            if key == "extension":
                for item in child:
                    yield item["url"]
            yield from extensions(child)
    elif isinstance(value, list):
        for child in value:
            yield from extensions(child)


class ProfileRegistry:
    def __init__(self, profiles: tuple[Profile, ...]):
        if type(profiles) is not tuple or any(type(item) is not Profile for item in profiles):
            raise ProfileRejected()
        data = {profile.key: profile for profile in profiles}
        if len(data) != len(profiles):
            raise ProfileRejected()
        self._profiles = MappingProxyType(data)

    def require(self, key, resource_type):
        profile = self._profiles.get(key)
        if profile is None or profile.resource_type != resource_type:
            raise ProfileRejected()
        return profile

    def validate(self, payload, *, required=(), overlays=(), provider=None):
        """All declared/required/overlay constraints apply; an overlay cannot widen."""
        try:
            kind = payload["resourceType"]
            meta = payload.get("meta", {})
            declared = meta.get("profile", [])
            if not isinstance(declared, list) or any(not isinstance(key, str) for key in declared):
                raise ProfileRejected()
            keys = set(required) | set(overlays)
            # Only base R5 canonicals have a fixed unversioned interpretation.
            base = f"http://hl7.org/fhir/StructureDefinition/{kind}"
            keys.add(base + "|5.0.0")
            keys.update(key + "|5.0.0" if key == base else key for key in declared)
            profiles = [self.require(key, kind) for key in sorted(keys)]
            found_extensions = set(extensions(payload))
            receipts = []
            for profile in profiles:
                if any(not values_at(payload, path) for path in profile.required_paths):
                    raise ProfileRejected()
                if profile.permitted_extensions is not None and not found_extensions <= set(
                    profile.permitted_extensions
                ):
                    raise ProfileRejected()
                for invariant in profile.invariants:
                    left, right = [bool(values_at(payload, path)) for path in invariant.paths]
                    if (invariant.rule == "at-most-one" and left and right) or (
                        invariant.rule == "requires" and left and not right
                    ):
                        raise ProfileRejected()
                for binding in profile.bindings:
                    for value in values_at(payload, binding.path):
                        if not isinstance(value, dict):
                            raise ProfileRejected()
                        request = ValidationRequest(
                            Coding(
                                value.get("system", ""),
                                value.get("version", ""),
                                value.get("code", ""),
                            ),
                            binding.value_set,
                            binding.version,
                            binding.pin,
                        )
                        result = validate_binding(request, provider)
                        receipts.append(
                            {
                                "request_hash": result.request_fingerprint,
                                "validator": result.validator_version,
                                "expires_at": result.expires_at.isoformat(),
                            }
                        )
            return {
                "registry_version": REGISTRY_VERSION,
                "profiles": sorted(keys),
                "rules_sha256": sha256(
                    json.dumps([asdict(item) for item in profiles], sort_keys=True).encode()
                ).hexdigest(),
                "level": "structural-experiment",
                "clinical_approved": False,
                "terminology_receipts": receipts,
                "official_validator": "not-executed",
            }
        except KeyError, TypeError, AttributeError:
            raise ProfileRejected() from None


BASE_PROFILES = tuple(
    Profile(f"http://hl7.org/fhir/StructureDefinition/{kind}", "5.0.0", kind)
    for kind in VALIDATION_TYPES
)
DEFAULT_REGISTRY = ProfileRegistry(BASE_PROFILES)
