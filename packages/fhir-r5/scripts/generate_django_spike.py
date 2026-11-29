#!/usr/bin/env python3
"""Generate inactive bounded R5 hybrid artifacts; exact inputs required by default."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ehrfire_fhir_r5.hybrid.generation import check_artifacts, generate

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
OUTPUT = PACKAGE_ROOT / "src" / "ehrfire_fhir_r5" / "generated"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--diagnostic",
        action="store_true",
        help="Explicitly record unaccepted local inputs; never activate projections",
    )
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        generated = generate(
            lock=json.loads((PACKAGE_ROOT / "fhir-package-lock.json").read_text()),
            archive=args.archive,
            diagnostic=args.diagnostic,
        )
        source, manifest = args.output / "models.py", args.output / "manifest.json"
        if args.check:
            if not check_artifacts(generated, source, manifest):
                print("R5 hybrid generated source/manifest is stale", file=sys.stderr)
                return 1
            print("R5 hybrid artifacts match inputs; diagnostic success is not input acceptance")
            return 0
        generated.write(source, manifest)
        return 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
