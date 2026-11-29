#!/usr/bin/env python3
"""Lock/cache a separately reviewed official artifact; never infer authenticity."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "ehrfire-models" / "src"))
from ehrfire_fhir_r5.artifacts import inspect_archive, read_json, verify_archive  # noqa: E402

LOCK_PATH = ROOT / "packages" / "ehrfire-models" / "fhir-package-lock.json"
SOURCE_URL = "https://packages.fhir.org/hl7.fhir.r5.core/5.0.0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--reviewed-sha256",
        help="Separately reviewed expected digest; required before changing the lock",
    )
    parser.add_argument(
        "--cache-dir", type=Path, help="Optional ignored content-addressed archive cache"
    )
    args = parser.parse_args()
    try:
        lock = read_json(LOCK_PATH.read_text())
        if args.check:
            evidence = verify_archive(args.archive, lock)
        else:
            if not args.reviewed_sha256 or not re.fullmatch(r"[0-9a-f]{64}", args.reviewed_sha256):
                raise ValueError(
                    "A separately reviewed SHA-256 is required to update the official lock"
                )
            evidence = inspect_archive(args.archive)
            if evidence["integrity"] != "sha256:" + args.reviewed_sha256:
                raise ValueError("Artifact differs from the reviewed digest")
        if args.cache_dir:
            args.cache_dir.mkdir(parents=True, exist_ok=True)
            destination = args.cache_dir / (evidence["integrity"].split(":")[1] + ".tgz")
            content = args.archive.read_bytes()
            if "sha256:" + hashlib.sha256(content).hexdigest() != evidence["integrity"]:
                raise ValueError("Artifact changed during inspection")
            if destination.is_symlink():
                raise ValueError("Cache entries cannot be symbolic links")
            if destination.exists():
                if (
                    hashlib.sha256(destination.read_bytes()).hexdigest()
                    != hashlib.sha256(content).hexdigest()
                ):
                    raise ValueError("Existing cache entry differs; never overwrite it")
            else:
                with destination.open("xb") as stream:
                    stream.write(content)
        if not args.check:
            core = lock["packages"][0]
            core.update(
                integrity=evidence["integrity"],
                integrity_status="verified-local-artifact",
                source_url=SOURCE_URL,
                reviewed_sha256=args.reviewed_sha256,
            )
            temporary = LOCK_PATH.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n")
            temporary.replace(LOCK_PATH)
        print(evidence["integrity"])
        return 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
