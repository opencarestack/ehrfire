import os
import subprocess
import sys


def test_package_changes_are_detected_by_makemigrations(tmp_path):
    app = tmp_path / "testapp"
    app.mkdir()
    (app / "__init__.py").touch()
    (app / "models.py").write_text(
        "from pydantic_djmodel import register_models\n"
        "register_models(globals(), 'schemas', app_label='testapp', exclude=['Ignored'])\n"
    )
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    (schemas / "__init__.py").touch()
    record = schemas / "record.py"
    original = (
        "from pydantic import BaseModel\n"
        "class Record(BaseModel):\n"
        "    name: str\n"
        "class Ignored(BaseModel):\n"
        "    private_value: str\n"
    )
    record.write_text(original)
    (tmp_path / "settings.py").write_text(
        "INSTALLED_APPS = ['testapp']\n"
        "DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'\n"
        "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'db.sqlite3'}}\n"
    )
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "settings", "PYTHONDONTWRITEBYTECODE": "1"}

    def django(*args):
        return subprocess.run(  # noqa: S603 - fixed executable and test commands
            [sys.executable, "-m", "django", *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    first = django("makemigrations", "testapp", "--noinput")
    assert "Create model Record" in first
    assert "Ignored" not in first
    django("migrate", "--noinput")

    (schemas / "detail.py").write_text(
        "from pydantic import BaseModel\nclass Detail(BaseModel):\n    description: str\n"
    )
    record.write_text(
        original.replace("class Record", "from .detail import Detail\nclass Record").replace(
            "    name: str\n", "    name: str\n    detail: Detail | None\n"
        )
    )

    second = django("makemigrations", "testapp", "--noinput")
    assert "Create model Detail" in second
    assert "Add field detail to record" in second
    django("migrate", "--noinput")
    assert "No changes detected" in django("makemigrations", "testapp", "--check", "--dry-run")
