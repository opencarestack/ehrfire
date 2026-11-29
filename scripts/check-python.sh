#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

python -m ruff check .
python -m ruff format --check .
python scripts/check-open-source-boundaries.py

for component in packages/rest-api packages/client packages/security packages/fhir-r5 packages/pydantic-djmodel; do
    python -m pytest -c "$component/pyproject.toml" "$component/tests"
done

python apps/api/manage.py makemigrations --check --dry-run
python scripts/generate-api-contracts.py --check
python scripts/generate-event-schema.py --check
python scripts/generate-support-matrix.py --check
python packages/fhir-r5/scripts/generate_django_spike.py --diagnostic --check
