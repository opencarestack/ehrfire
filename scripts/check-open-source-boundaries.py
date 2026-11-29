#!/usr/bin/env python3
"""Check that standalone source does not import proprietary modules."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_MODULES = (
    "hipercare",
    "hipercare_core",
    "hipercare_access_policies",
    "hipercare_ehrfire",
    "operations_kit",
    "pipeline_sdk",
)


def imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            function = node.func
            is_import = (
                isinstance(function, ast.Name)
                and function.id in {"__import__", "import_module"}
            ) or (
                isinstance(function, ast.Attribute) and function.attr == "import_module"
            )
            if is_import and isinstance(node.args[0].value, str):
                yield node.args[0].value


def main() -> int:
    failures = set()
    for folder in ("apps", "packages"):
        for path in (ROOT / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for name in imports(tree):
                if name.split(".")[0] in PRIVATE_MODULES:
                    failures.add(f"{path.relative_to(ROOT)} imports {name}")
        for pattern in ("*.ts", "*.tsx", "package.json", "pyproject.toml"):
            for path in (ROOT / folder).rglob(pattern):
                if any(part in {"node_modules", "dist"} for part in path.parts):
                    continue
                text = path.read_text(encoding="utf-8")
                uses_private_python = path.name == "pyproject.toml" and "hipercare-" in text
                if "@hipercare/" in text or uses_private_python:
                    failures.add(f"{path.relative_to(ROOT)} references a proprietary package")
    for failure in sorted(failures):
        print(failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
