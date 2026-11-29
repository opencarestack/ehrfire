#!/bin/sh
# No Docker, retained database, external service, or private workspace dependency.
set -eu
PACKAGE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
python3 - <<'PY_ENV'
import os
if any(os.getenv(key) for key in (
    "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_FIND_LINKS",
    "DJANGO_SETTINGS_MODULE", "EHRFIRE_DATABASE_URL", "HIPERCARE_DATABASE_URL",
    "EHRFIRE_TEST_DATABASE_URL", "HIPERCARE_TEST_DATABASE_URL", "DJANGO_SECRET_KEY",
)):
    raise SystemExit("Refusing inherited service or package-index/configuration overrides")
PY_ENV
TEMP_ROOT=${TMPDIR:-/tmp}
WORK=$(mktemp -d "$TEMP_ROOT/pydantic-djmodel-standalone.XXXXXXXX")
trap 'rm -rf "$WORK"' EXIT HUP INT TERM
mkdir "$WORK/package"
cp "$PACKAGE/pyproject.toml" "$PACKAGE/README.md" "$PACKAGE/LICENSE" "$PACKAGE/UPSTREAM.md" "$WORK/package/"
python3 - "$PACKAGE" "$WORK/package" <<'PYTHON'
import shutil
import sys
from pathlib import Path
source, target = map(Path, sys.argv[1:])
for directory in ("src", "tests"):
    shutil.copytree(source / directory, target / directory,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
PYTHON
# Test the built wheel in disposable Python 3.14 tooling.
unset PYTHONPATH DJANGO_SETTINGS_MODULE
cd "$WORK/package"
python -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install --isolated build
"$WORK/venv/bin/python" -m build --outdir "$WORK/dist"
"$WORK/venv/bin/python" -m pip install --isolated --group test "$WORK"/dist/*.whl
"$WORK/venv/bin/python" -c 'import hypothesis; import django; import pydantic_djmodel; assert "/site-packages/" in pydantic_djmodel.__file__'
"$WORK/venv/bin/python" -m pytest -c pyproject.toml tests
"$WORK/venv/bin/python" -m pydantic_djmodel schema > "$WORK/schema.json"
