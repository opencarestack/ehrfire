import os
import subprocess
import sys
from pathlib import Path


def test_generated_hybrid_database_round_trips_and_invariants(tmp_path):
    migrations = tmp_path / "r5_test_migrations"
    migrations.mkdir()
    (migrations / "__init__.py").touch()
    fixtures = (Path(__file__).parent / "fixtures").resolve()
    env = {
        **os.environ,
        "PYTHONPATH": str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    env.pop("DJANGO_SETTINGS_MODULE", None)
    result = subprocess.run(  # noqa: S603 - fixed maintained test in a disposable workspace
        [sys.executable, str(fixtures / "hybrid_database_checks.py"), str(fixtures)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "8 exact persisted R5 round trips" in result.stdout
    assert (migrations / "0001_initial.py").is_file()
