"""Generation tests: files exist, compile, and are deterministic."""

from __future__ import annotations

import py_compile
from pathlib import Path

import pytest
from conftest import EXAMPLES, MASTER_YAML, run_py

from yamlgen_django.codegen import generate_all
from yamlgen_django.loader import load_config

EXPECTED_FILES = [
    "manage.py",
    ".env.example",
    "requirements.txt",
    "README.md",
    ".gitignore",
    "config/__init__.py",
    "config/settings.py",
    "config/urls.py",
    "config/asgi.py",
    "config/wsgi.py",
    "apps/core/views.py",
    "apps/core/urls.py",
    "apps/core/pagination.py",
    "apps/accounts/models.py",
    "apps/accounts/serializers.py",
    "apps/accounts/views.py",
    "apps/accounts/urls.py",
    "apps/accounts/admin.py",
    "apps/accounts/permissions.py",
    "apps/blog/models.py",
    "apps/blog/serializers.py",
    "apps/blog/views.py",
    "apps/blog/urls.py",
    "apps/blog/admin.py",
    "apps/blog/filters.py",
    "apps/blog/forms.py",
    "apps/blog/views_web.py",
    "apps/blog/urls_web.py",
    "apps/blog/templates/blog/post_list.html",
    "apps/blog/templates/blog/post_form.html",
    "apps/core/views_web.py",
    "apps/core/urls_web.py",
    "apps/core/templates/core/base.html",
    "apps/blog/migrations/__init__.py",
    "apps/accounts/migrations/__init__.py",
]


def _generate(config_path: Path, out: Path, only=None):
    cfg, d = load_config(path=str(config_path))
    assert not d.has_errors, d.format_report()
    return generate_all(cfg, out, only=only)


def test_master_generation_complete(tmp_path):
    result = _generate(MASTER_YAML, tmp_path)
    root = result.root
    for rel in EXPECTED_FILES:
        assert (root / rel).is_file(), f"missing {rel}"
    # celery.py only when background_jobs enabled (off in master)
    assert not (root / "config/celery.py").exists()


def test_generated_code_compiles(tmp_path):
    result = _generate(MASTER_YAML, tmp_path)
    py_files = [p for p in result.root.rglob("*.py")]
    assert len(py_files) >= 30
    for f in py_files:
        py_compile.compile(str(f), doraise=True)


def test_sqlite_example_generation(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    assert (result.root / "config/celery.py").is_file()
    assert (result.root / "apps/core/tasks.py").is_file()
    content = (result.root / "config/celery.py").read_text()
    assert 'crontab(minute=0, hour=3)' in content
    assert 'purge_stale_tokens' in (result.root / "apps/core/tasks.py").read_text()


def test_deterministic_output(tmp_path):
    r1 = _generate(MASTER_YAML, tmp_path / "a")
    r2 = _generate(MASTER_YAML, tmp_path / "b")
    files1 = sorted(p.relative_to(r1.root) for p in r1.root.rglob("*") if p.is_file())
    files2 = sorted(p.relative_to(r2.root) for p in r2.root.rglob("*") if p.is_file())
    assert files1 == files2
    for rel in files1:
        assert (r1.root / rel).read_text() == (r2.root / rel).read_text(), f"diff in {rel}"


def test_rerun_keeps_env_and_requirements(tmp_path):
    _generate(MASTER_YAML, tmp_path)
    env_file = tmp_path / "backend/.env.example"
    env_file.write_text("# my custom env\nCUSTOM=1\n")
    result = _generate(MASTER_YAML, tmp_path)
    assert "# my custom env" in env_file.read_text()
    assert any("keep" in line for line in result.log)


def test_only_layer_flag(tmp_path):
    result = _generate(MASTER_YAML, tmp_path, only="models")
    written = [str(p.relative_to(result.root)) for p in result.written]
    assert any(w.endswith("models.py") for w in written)
    assert not any(w.endswith("serializers.py") for w in written)
    assert not any(w.endswith("views.py") for w in written)


def test_migrations_never_overwritten(tmp_path):
    _generate(MASTER_YAML, tmp_path)
    mig = tmp_path / "backend/apps/blog/migrations/0001_initial.py"
    mig.parent.mkdir(parents=True, exist_ok=True)
    mig.write_text("# my migration\n")
    _generate(MASTER_YAML, tmp_path)
    assert mig.read_text() == "# my migration\n"


def test_sensitive_fields_not_serialized(tmp_path):
    result = _generate(MASTER_YAML, tmp_path)
    ser = (result.root / "apps/accounts/serializers.py").read_text()
    assert '"password"' not in ser
    assert '"is_staff"' not in ser


def test_generated_urls_cover_all_models(tmp_path):
    result = _generate(MASTER_YAML, tmp_path)
    urls = (result.root / "config/urls.py").read_text()
    for app in ("accounts", "blog"):
        assert f'apps.{app}.urls' in urls


def test_user_admin_fieldsets(tmp_path):
    result = _generate(MASTER_YAML, tmp_path)
    admin = (result.root / "apps/accounts/admin.py").read_text()
    assert "DjangoUserAdmin" in admin
    assert "USERNAME_FIELD" not in admin  # interpolated, not left as placeholder
    assert '"password1"' in admin  # add_fieldsets
    assert "ordering = (\"email\",)" in admin


def test_geo_serializer_fields(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    ser = (result.root / "apps/accounts/serializers.py").read_text()
    assert "from rest_framework_gis.fields import GeometryField" in ser
    assert "location = GeometryField(required=False, allow_null=True)" in ser
    models = (result.root / "apps/accounts/models.py").read_text()
    assert "from django.contrib.gis.db import models as gis_models" in models
    assert "gis_models.PointField" in models


def test_phone_fields(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    ser = (result.root / "apps/accounts/serializers.py").read_text()
    assert "from phonenumber_field.serializerfields import PhoneNumberField" in ser
    assert "phone = PhoneNumberField(required=False, allow_null=True, allow_blank=True)" in ser


def test_role_permission_classes(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    perms = (result.root / "apps/accounts/permissions.py").read_text()
    assert "class IsAdmin(" in perms
    assert "class IsEditor(" in perms
    views = (result.root / "apps/blog/views.py").read_text()
    assert "IsAdmin" in views or "IsEditor" in views


def test_own_records_queryset_scoping(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    views = (result.root / "apps/blog/views.py").read_text()
    assert "qs = qs.filter(author=user)" in views


def test_restore_action(tmp_path):
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    views = (result.root / "apps/blog/views.py").read_text()
    assert "def restore(self" in views
    assert "perform_destroy" in views
    models = (result.root / "apps/blog/models.py").read_text()
    assert "def soft_delete(self)" in models


@pytest.mark.smoke
def test_generated_project_django_check(tmp_path):
    """manage.py check + makemigrations inside the generated project."""
    result = _generate(EXAMPLES / "sqlite_local.yaml", tmp_path)
    root = result.root
    (root / ".env").write_text((root / ".env.example").read_text())

    import os
    spatialite = os.environ.get("SPATIALITE_LIBRARY_PATH")
    env = {"SPATIALITE_LIBRARY_PATH": spatialite} if spatialite else {}
    if spatialite is None:
        # try the system default name; skip test if the lib is unavailable
        probe = run_py(root, "-c",
                       "import sqlite3,sys;"
                       "c=sqlite3.connect(':memory:');c.enable_load_extension(True);"
                       "c.load_extension('mod_spatialite')", env_extra=env)
        if probe.returncode != 0:
            pytest.skip("mod_spatialite not available - geo smoke test skipped")

    r = run_py(root, "manage.py", "check", env_extra=env)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_py(root, "manage.py", "makemigrations", "accounts", "blog", env_extra=env)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_py(root, "manage.py", "migrate", env_extra=env)
    assert r.returncode == 0, r.stdout + r.stderr
