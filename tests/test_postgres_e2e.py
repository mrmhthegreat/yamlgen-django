"""Run the full master m.yaml on PostgreSQL + PostGIS.

Needs a server: set TEST_POSTGRES_PORT (role, password and database are all
``blogapi`` by default, the PostGIS extension must be available). The role
must be allowed to create databases.
"""

from __future__ import annotations

import os

import pytest
from conftest import MASTER_YAML, run_py

from yamlgen_django.codegen import generate_all
from yamlgen_django.loader import load_config

PORT = os.environ.get("TEST_POSTGRES_PORT")

TESTS = '''
from django.test import Client, TestCase

from apps.accounts.models import User


class FullStack(TestCase):
    def test_arrays_geo_phone_and_pages(self):
        user = User.objects.create_superuser("a@x.com", "pw", name="A", role="editor")
        c = Client()
        c.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        r = c.post("/api/posts/", {"title": "Hello", "slug": "h", "content": "c", "rating": 3,
                                   "tags": ["a", "b"]}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["tags"], ["a", "b"])
        point = {"type": "Point", "coordinates": [67.0, 30.0]}
        r = c.patch("/api/auth/me/", {"location": point, "phone": "+14155552671"},
                    content_type="application/json")
        self.assertEqual((r.status_code, r.json()["location"]), (200, point))
        pk = r.json()["id"]
        for page in ("/", "/posts/", "/posts/new/", "/api/posts/?search=hello",
                     "/admin/blog/post/", f"/admin/accounts/user/{pk}/change/"):
            self.assertEqual(c.get(page).status_code, 200, page)
'''


@pytest.mark.smoke
@pytest.mark.skipif(not PORT, reason="TEST_POSTGRES_PORT is not set")
def test_master_config_on_postgis(tmp_path):
    cfg, d = load_config(path=str(MASTER_YAML))
    assert not d.has_errors, d.format_report()
    root = generate_all(cfg, tmp_path).root
    env = {"POSTGRES_PORT": PORT, "POSTGRES_PASSWORD": "blogapi"}
    (root / "full_tests.py").write_text(TESTS, encoding="utf-8")
    for cmd in (["makemigrations", "accounts", "blog"], ["test", "full_tests", "--noinput"]):
        r = run_py(root, "manage.py", *cmd, env_extra=env)
        assert r.returncode == 0, r.stdout + r.stderr
