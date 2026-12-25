"""Behaviour of a generated project: permissions, accounts and data conflicts.

Generates one project that uses the features where a mistake would be a
security hole or a 500 page, then runs a Django test suite inside it.
"""

from __future__ import annotations

import pytest
from conftest import run_py

from yamlgen_django.codegen import generate_all
from yamlgen_django.loader import load_config

CONFIG = """
project: {name: behave, dir: backend}
database: {engine: sqlite}
auth:
  enabled: true
  user_model: User
  login_by: email
  registration: {extra_fields: [name, phone]}
  email_verification: mandatory
  password_validation: {require_special: true}
  groups: [editor]
models:
  - name: User
    app: accounts
    timestamps: true
    fields:
      - {name: name, type: string, max_length: 150}
      - {name: phone, type: phone_number, nullable: true}
      - {name: role, type: enum, choices: [admin, viewer], default: viewer}
    api: {permissions: {list: staff, retrieve: own}, filters: [created_at]}
  - name: Tag
    app: blog
    fields: [{name: label, type: string, unique: true}]
    api: {auth: public, pagination: false}
    web: {enabled: true, auth: staff}
  - name: Post
    app: blog
    timestamps: true
    soft_delete: true
    fields:
      - {name: title, type: string}
      - {name: slug, type: slug, unique: true}
      - {name: meta, type: json, default: {a: [1]}}
      - {name: status, type: enum, choices: [draft, live], default: draft}
    relations:
      - {name: author, type: belongs_to, model: User}
      - {name: editor, type: belongs_to, model: User, nullable: true}
      - {name: tag, type: belongs_to, model: Tag, on_delete: PROTECT, nullable: true}
    serializer: {nested: {tag: [id, label]}}
    api:
      auth: public
      permissions: {update: own, partial_update: own, destroy: own}
      ordering: [-created_at]
    web: {enabled: true, auth: authenticated}
  - name: Deep
    app: blog
    fields: [{name: title, type: string}, {name: status, type: enum, choices: [on_hold], default: on_hold}]
    relations: [{name: owner, type: belongs_to, model: User, nullable: true}]
    serializer: {depth: 1}
    api: {auth: public}
  - name: Note
    app: blog
    fields: [{name: body, type: text}]
    relations: [{name: owner, type: belongs_to, model: User}]
    api: {auth: authenticated, permissions: {list: own}}
  - name: Diary
    app: blog
    fields: [{name: body, type: text}]
    relations: [{name: owner, type: belongs_to, model: User}]
    api: {auth: public, own_records: true}
  - name: Ticket
    app: shop
    fields: [{name: uid, type: uuid, primary: true}, {name: title, type: string}]
    api: {auth: public}
    web: {enabled: true, auth: public}
"""

TESTS = '''
import re

from django.contrib import admin
from django.core import mail
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.blog.models import Deep, Diary, Note, Post, Tag
from apps.shop.models import Ticket

JSON = {"content_type": "application/json"}
SIGNUP = "/api/auth/app/v1/auth/signup"


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_superuser("root@x.com", "pw-Root1!", name="Root")
        cls.ann = User.objects.create_user("ann@x.com", "pw-Ann11!", name="Ann")
        cls.bob = User.objects.create_user("bob@x.com", "pw-Bob11!", name="Bob")
        cls.tag = Tag.objects.create(label="t")
        cls.post = Post.objects.create(title="P", slug="p", author=cls.ann, tag=cls.tag)

    def as_(self, user):
        c = Client(raise_request_exception=False)
        if user:
            c.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        return c


class Accounts(Base):
    def test_user_cannot_change_own_role(self):
        r = self.as_(self.ann).patch("/api/auth/me/", {"role": "admin", "name": "Annie"}, **JSON)
        self.assertEqual(r.status_code, 200)
        self.ann.refresh_from_db()
        self.assertEqual((self.ann.role, self.ann.name), ("viewer", "Annie"))

    def test_signup_rules_extra_fields_and_verification(self):
        c = self.as_(None)
        data = {"email": "new@x.com", "password": "nospecial1A", "name": "New",
                "phone": "+14155552671"}
        self.assertEqual(c.post(SIGNUP, data, **JSON).status_code, 400)
        data["password"] = "Fine-Passw0rd"
        r = c.post(SIGNUP, data, **JSON)
        self.assertEqual(r.status_code, 401, r.content)  # pending email verification
        user = User.objects.get(email="new@x.com")
        self.assertEqual((user.name, str(user.phone)), ("New", "+14155552671"))
        login = {"email": "new@x.com", "password": "Fine-Passw0rd"}
        self.assertEqual(c.post("/api/auth/token/", login, **JSON).status_code, 401)
        self.assertEqual(len(mail.outbox), 1)
        user.emailaddress_set.update(verified=True)
        self.assertEqual(c.post("/api/auth/token/", login, **JSON).status_code, 200)

    def test_depth_does_not_expose_the_user(self):
        deep = Deep.objects.create(title="d", owner=self.ann)
        body = self.as_(None).get(f"/api/deeps/{deep.pk}/")
        self.assertNotIn("password", body.content.decode())
        self.assertEqual(body.json()["owner"], {"id": self.ann.pk})


class Permissions(Base):
    def test_restore_needs_destroy_permission(self):
        self.post.soft_delete()
        url = f"/api/posts/{self.post.pk}/restore/"
        self.assertEqual(self.as_(None).post(url).status_code, 401)
        self.assertEqual(self.as_(self.bob).post(url).status_code, 403)
        self.assertEqual(self.as_(self.ann).post(url).status_code, 200)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_own_means_the_owner_not_a_matching_id(self):
        # a post whose id equals bob's user id is still ann's post
        bob = self.bob
        other = Post.objects.create(pk=bob.pk, title="Y", slug="y", author=self.ann)
        url = f"/api/posts/{other.pk}/"
        self.assertEqual(self.as_(bob).patch(url, {"title": "h"}, **JSON).status_code, 403)
        self.assertEqual(self.as_(self.ann).patch(url, {"title": "h"}, **JSON).status_code, 200)

    def test_own_list_is_filtered(self):
        Note.objects.create(body="a", owner=self.ann)
        Note.objects.create(body="b", owner=self.bob)
        r = self.as_(self.ann).get("/api/notes/")
        self.assertEqual([n["body"] for n in r.json()["results"]], ["a"])

    def test_anonymous_requests_never_crash(self):
        c = self.as_(None)
        self.assertEqual(c.get("/api/diaries/").json()["results"], [])
        r = c.post("/api/posts/", {"title": "x", "slug": "x", "meta": {}}, **JSON)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(c.options("/api/posts/").status_code, 200)

    def test_staff_pages(self):
        self.assertEqual(self.as_(None).get("/tags/").status_code, 302)
        self.assertEqual(self.as_(self.ann).get("/tags/").status_code, 403)
        self.assertEqual(self.as_(self.staff).get("/tags/").status_code, 200)


class Data(Base):
    def test_delete_protected_object(self):
        r = self.as_(None).delete(f"/api/tags/{self.tag.pk}/")
        self.assertEqual(r.status_code, 409)
        r = self.as_(self.staff).post(f"/tags/{self.tag.pk}/delete/", follow=True)
        self.assertContains(r, "still in use")

    def test_unique_value_of_deleted_row(self):
        self.post.soft_delete()
        r = self.as_(self.bob).post("/posts/new/", {"title": "x", "slug": "p", "meta": "{}", "status": "draft"})
        self.assertContains(r, "deleted Post already uses this slug")

    def test_nullable_nested_relation_can_be_cleared(self):
        r = self.as_(self.ann).patch(f"/api/posts/{self.post.pk}/", {"tag_id": None}, **JSON)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["tag"])

    def test_defaults_enums_and_reverse_names(self):
        a, b = Post(), Post()
        a.meta["a"].append(2)
        self.assertEqual(b.meta, {"a": [1]})
        self.assertEqual(Deep().status, "on_hold")
        self.assertEqual(Post().status, "draft")
        self.assertEqual(self.ann.author_posts.count(), 1)
        self.assertEqual(self.tag.posts.count(), 1)

    def test_pagination_off_and_ordering(self):
        self.assertIsInstance(self.as_(None).get("/api/tags/").json(), list)
        Post.objects.create(title="Q", slug="q", author=self.ann)
        titles = [p["title"] for p in
                  self.as_(None).get("/api/posts/?ordering=created_at").json()["results"]]
        self.assertEqual(titles, ["P", "Q"])

    def test_uuid_primary_key(self):
        c = self.as_(None)
        r = c.post("/api/tickets/", {"title": "x"}, **JSON)
        self.assertEqual(r.status_code, 201, r.content)
        uid = r.json()["uid"]
        self.assertEqual(c.get(f"/api/tickets/{uid}/").status_code, 200)
        self.assertEqual(c.get("/tickets/").status_code, 200)
        self.assertEqual(c.get(f"/tickets/{uid}/edit/").status_code, 200)
        self.assertEqual(c.post("/tickets/new/", {"title": "y"}).status_code, 302)
        self.assertEqual(Ticket.objects.count(), 2)


class Conflict(TransactionTestCase):
    def test_api_reports_unique_value_of_deleted_row(self):
        user = User.objects.create_user("ann@x.com", "pw-Ann11!")
        Post.objects.create(title="P", slug="p", author=user).soft_delete()
        c = Client(raise_request_exception=False)
        c.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        r = c.post("/api/posts/", {"title": "x", "slug": "p", "meta": {}}, **JSON)
        self.assertEqual(r.status_code, 409)


class Admin(Base):
    def test_every_admin_page_opens(self):
        c = self.as_(self.staff)
        for model in admin.site._registry:
            name = f"admin:{model._meta.app_label}_{model._meta.model_name}"
            for page in ("changelist", "add"):
                r = c.get(reverse(f"{name}_{page}"))
                self.assertIn(r.status_code, (200, 403), f"{name}_{page}")
        r = c.get(reverse("admin:accounts_user_change", args=[self.ann.pk]))
        self.assertEqual(r.status_code, 200)

    def test_admin_can_add_a_user(self):
        r = self.as_(self.staff).post(reverse("admin:accounts_user_add"), {
            "email": "z@x.com", "name": "Z", "role": "viewer", "usable_password": "true",
            "password1": "Fine-Passw0rd", "password2": "Fine-Passw0rd"})
        self.assertEqual(r.status_code, 302, re.findall("errorlist.*", r.content.decode()))
        self.assertTrue(User.objects.get(email="z@x.com").check_password("Fine-Passw0rd"))
'''


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    cfg, d = load_config(CONFIG)
    assert not d.has_errors, d.format_report()
    root = generate_all(cfg, tmp_path_factory.mktemp("behave")).root
    for cmd in (["check", "--fail-level", "WARNING"],
                ["makemigrations", "accounts", "blog", "shop"],
                ["makemigrations", "--check", "--dry-run"]):
        r = run_py(root, "manage.py", *cmd)
        assert r.returncode == 0, r.stdout + r.stderr
    return root


@pytest.mark.smoke
def test_generated_project_behaviour(project):
    (project / "behaviour_tests.py").write_text(TESTS, encoding="utf-8")
    r = run_py(project, "manage.py", "test", "behaviour_tests")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.smoke
def test_production_refuses_the_development_secret(project):
    r = run_py(project, "manage.py", "check", env_extra={"DJANGO_DEBUG": "false"})
    assert r.returncode != 0 and "DJANGO_SECRET_KEY" in r.stderr
    r = run_py(project, "manage.py", "check", env_extra={
        "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "x" * 60})
    assert r.returncode == 0, r.stderr
