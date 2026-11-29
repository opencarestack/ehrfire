#!/usr/bin/env python3
"""Check in an honest stage matrix; this is not conformance evidence generation."""

import argparse
import json
from pathlib import Path

from ehrfire_fhir_r5.catalog import support_matrix

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
target = (
    Path(__file__).resolve().parents[1]
    / "packages/ehrfire-models/src/ehrfire_fhir_r5/resource-support.json"
)
expected = json.dumps(support_matrix(), indent=2, sort_keys=True) + "\n"
if args.check:
    if not target.exists() or target.read_text() != expected:
        raise SystemExit("EHRFire resource support matrix is stale")
else:
    target.write_text(expected)
