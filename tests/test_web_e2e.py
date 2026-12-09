"""End-to-end smoke test: generate a web-enabled project, migrate it, and
run a Django TestCase suite inside the generated project.

The config is deliberately free of geo/phone fields so the E2E runs on any
host (no SpatiaLite needed). It covers:
  - session login/logout for the HTML front
  - class-based web handlers: list / detail / create / update / delete
  - per-page auth tokens: public, role:<name>, own
  - soft delete via the delete page
  - serializer types: nested sub-serialization (read + _id write) and
    hyperlinked (url + HyperlinkedRelatedField)
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from conftest import run_py

from yamlgen_django.codegen import generate_all
from yamlgen_django.loader import load_config

E2E_YAML = """
project:
  name: webe2e
  dir: backend

database:
  engine: sqlite

auth:
  enabled: true
  user_model: User
  login_by: email
  registration: {enabled: false}
  email_verification: none
  groups: [admin, editor, viewer]
  jwt: {access_token_minutes: 30, refresh_token_days: 7, rotate_refresh: false, blacklist: false}

models:
  - name: User
    app: accounts
    fields:
      - {name: name, type: string, max_length: 150}
      - {name: role, type: enum, choices: [admin, editor, viewer], default: viewer}
    api:
      base_path: /api/users
      auth: authenticated
      permissions: {list: role:admin, retrieve: own}

  - name: Category
    app: blog
    fields:
      - {name: title, type: string, max_length: 100, unique: true}
      - {name: description, type: text, nullable: true}
    api: {base_path: /api/categories, auth: public}
    serializer: {type: hyperlinked}
    web: {enabled: true, auth: public}

  - name: Post
    app: blog
    timestamps: true
    soft_delete: {enabled: true, include_restore: true}
    fields:
      - {name: title, type: string, max_length: 200, min_length: 3}
      - {name: slug, type: slug, unique: true}
      - {name: content, type: text}
      - {name: status, type: enum, choices: [draft, published], default: draft}
      - {name: views, type: positive_int, default: 0}
      - {name: rating, type: float, min: 0, max: 5}
    relations:
      - {name: author, type: belongs_to, model: User, on_delete: CASCADE, related_name: posts}
      - {name: category, type: belongs_to, model: Category, on_delete: PROTECT, related_name: posts, nullable: true}
    serializer:
      nested:
        author: [id, name]
        category: [id, title]
    api:
      base_path: /api/posts
      auth: public
      permissions:
        create: authenticated, role:editor
        update: own, role:editor
        partial_update: own, role:editor
        destroy: role:admin
    web:
      enabled: true
      base_path: /posts
      auth: authenticated
      permissions:
        list: public
        detail: public
        create: role:editor
        update: own
        delete: role:admin

  - name: Comment
    app: blog
    timestamps: true
    soft_delete: true
    fields:
      - {name: body, type: text, min_length: 1}
    relations:
      - {name: post, type: belongs_to, model: Post, on_delete: CASCADE, related_name: comments}
      - {name: author, type: belongs_to, model: User, on_delete: CASCADE, related_name: comments}
    api:
      base_path: /api/comments
      auth: authenticated
      own_records: true
    web:
      enabled: true
      base_path: /comments
      auth: authenticated
      permissions: {list: own, detail: own, update: own, delete: own}
"""

# Written into the generated project and run with `manage.py test e2e_tests`.
E2E_TESTS = '''
"""E2E checks for the generated web front + serializer types."""
from django.test import Client, TestCase

from apps.accounts.models import User
from apps.blog.models import Category, Comment, Post


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            "admin@x.com", "pw-Admin1", name="Ada", role="admin", is_staff=True)
        cls.editor = User.objects.create_user(
            "editor@x.com", "pw-Editor1", name="Eve", role="editor")
        cls.viewer = User.objects.create_user(
            "viewer@x.com", "pw-Viewer1", name="Vic", role="viewer")
        cls.category = Category.objects.create(title="Tech")
        cls.post = Post.objects.create(
            title="Hello", slug="hello", content="World", status="draft",
            views=0, rating=4.0, author=cls.editor, category=cls.category)
        cls.other_post = Post.objects.create(
            title="Viewer post", slug="viewer-post", content="...", status="draft",
            views=0, rating=1.0, author=cls.viewer)
        cls.comment = Comment.objects.create(
            post=cls.post, body="hi", author=cls.editor)


class HomeLoginTest(Base):
    def test_home_page(self):
        r = Client().get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Posts")

    def test_login_page_and_flow(self):
        c = Client()
        r = c.get("/login/")
        self.assertEqual(r.status_code, 200)
        # wrong password: form re-rendered with an error, no redirect
        r = c.post("/login/", {"username": "editor@x.com", "password": "wrong"})
        self.assertEqual(r.status_code, 200)
        # correct email login works (custom user, USERNAME_FIELD = email)
        ok = c.login(email="editor@x.com", password="pw-Editor1")
        self.assertTrue(ok)
        r = c.get("/posts/")
        self.assertEqual(r.status_code, 200)


class CategoryWebTest(Base):
    """Public web CRUD (auth: public for every page)."""

    def test_public_list_and_create(self):
        c = Client()
        r = c.get("/categories/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tech")
        r = c.get("/categories/new/")
        self.assertEqual(r.status_code, 200)
        r = c.post("/categories/new/", {"title": "News", "description": ""})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Category.objects.filter(title="News").exists())
        # update + delete pages are public too
        r = c.get("/categories/%d/edit/" % self.category.pk)
        self.assertEqual(r.status_code, 200)
        fresh = Category.objects.get(title="News")
        r = c.post("/categories/%d/delete/" % fresh.pk)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Category.objects.filter(pk=fresh.pk).exists())
        # PROTECT works: a category referenced by a post cannot be deleted
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.category.delete()


class PostWebTest(Base):
    def test_list_and_detail_public(self):
        r = Client().get("/posts/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Hello")
        self.assertContains(r, "Viewer post")
        r = Client().get("/posts/%d/" % self.post.pk)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "World")

    def test_create_page_requires_editor_role(self):
        c = Client()
        r = c.get("/posts/new/")
        self.assertEqual(r.status_code, 302)  # anonymous -> login redirect
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        self.assertEqual(c.get("/posts/new/").status_code, 403)
        self.assertTrue(c.login(email="editor@x.com", password="pw-Editor1"))
        self.assertEqual(c.get("/posts/new/").status_code, 200)

    def test_editor_creates_post_author_auto_set(self):
        c = Client()
        self.assertTrue(c.login(email="editor@x.com", password="pw-Editor1"))
        r = c.post("/posts/new/", {
            "title": "New post", "slug": "new-post", "content": "Body",
            "status": "draft", "views": 0, "rating": 3.5,
            "category": str(self.category.pk),
        })
        self.assertEqual(r.status_code, 302,
                         r.context and r.context["form"].errors.as_text())
        post = Post.objects.get(slug="new-post")
        self.assertEqual(post.author, self.editor)  # set from the session user
        r = c.get("/posts/%d/" % post.pk)
        self.assertContains(r, "New post")

    def test_update_page_own(self):
        c = Client()
        self.assertTrue(c.login(email="editor@x.com", password="pw-Editor1"))
        r = c.get("/posts/%d/edit/" % self.post.pk)
        self.assertEqual(r.status_code, 200)
        r = c.post("/posts/%d/edit/" % self.post.pk, {
            "title": "Hello edited", "slug": "hello", "content": "World",
            "status": "draft", "views": 0, "rating": 4.0,
            "category": str(self.category.pk),
        })
        self.assertEqual(r.status_code, 302)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Hello edited")
        # another user's post -> 403 (own)
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        r = c.get("/posts/%d/edit/" % self.post.pk)
        self.assertEqual(r.status_code, 403)

    def test_delete_page_soft_deletes_role_admin(self):
        c = Client()
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        r = c.post("/posts/%d/delete/" % self.post.pk)
        self.assertEqual(r.status_code, 403)  # only role:admin may delete
        self.assertTrue(c.login(email="admin@x.com", password="pw-Admin1"))
        r = c.post("/posts/%d/delete/" % self.post.pk)
        self.assertEqual(r.status_code, 302)
        self.post.refresh_from_db()
        self.assertIsNotNone(self.post.deleted_at)          # soft deleted
        self.assertEqual(Post.all_objects.filter(pk=self.post.pk).count(), 1)
        self.assertEqual(Post.objects.filter(pk=self.post.pk).count(), 0)
        self.assertEqual(c.get("/posts/%d/" % self.post.pk).status_code, 404)


class CommentWebTest(Base):
    def test_own_scoped_pages(self):
        c = Client()
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        Comment.objects.create(post=self.post, body="viewer comment",
                               author=self.viewer)
        r = c.get("/comments/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "viewer comment")
        self.assertNotContains(r, ">hi<")  # editor's comment is invisible
        # detail page of someone else's comment -> 403
        r = c.get("/comments/%d/" % self.comment.pk)
        self.assertEqual(r.status_code, 403)

    def test_comment_create_author_auto_set(self):
        c = Client()
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        r = c.post("/comments/new/", {
            "body": "nice one", "post": str(self.post.pk), "parent": "",
        })
        self.assertEqual(r.status_code, 302,
                         r.context and r.context["form"].errors.as_text())
        cmt = Comment.objects.get(body="nice one")
        self.assertEqual(cmt.author, self.viewer)


class SerializerApiTest(Base):
    def test_nested_read_response(self):
        c = Client()
        self.assertTrue(c.login(email="editor@x.com", password="pw-Editor1"))
        r = c.get("/api/posts/%d/" % self.post.pk)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["author"], {"id": self.editor.pk, "name": "Eve"})
        self.assertEqual(data["category"],
                         {"id": self.category.pk, "title": "Tech"})

    def test_nested_write_side_takes_id(self):
        c = Client()
        self.assertTrue(c.login(email="editor@x.com", password="pw-Editor1"))
        r = c.post("/api/posts/", {
            "title": "API post", "slug": "api-post", "content": "Body",
            "status": "draft", "views": 0, "rating": 4.0,
            "category_id": self.category.pk,
        })
        self.assertEqual(r.status_code, 201, r.content.decode())
        data = r.json()
        self.assertEqual(data["category"]["id"], self.category.pk)

    def test_hyperlinked_response(self):
        r = Client().get("/api/categories/%d/" % self.category.pk)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("url", data)
        self.assertIn("/api/categories/", data["url"])
        r = Client().get("/api/categories/")
        self.assertIn("url", r.json()["results"][0])


class ApiRegressionTest(Base):
    """The API stack that predates the web front keeps working."""

    def test_jwt_and_me(self):
        r = Client().post("/api/auth/token/",
                          {"email": "editor@x.com", "password": "pw-Editor1"})
        self.assertEqual(r.status_code, 200, r.content.decode())
        access = r.json()["access"]
        c = Client(HTTP_AUTHORIZATION="Bearer " + access)
        r = c.get("/api/auth/me/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["email"], "editor@x.com")

    def test_comment_own_records(self):
        c = Client()
        self.assertTrue(c.login(email="viewer@x.com", password="pw-Viewer1"))
        Comment.objects.create(post=self.post, body="mine", author=self.viewer)
        r = c.get("/api/comments/")
        bodies = [x["body"] for x in r.json()["results"]]
        self.assertEqual(bodies, ["mine"])
        # someone else's comment is filtered out of the queryset -> 404
        r = c.patch("/api/comments/%d/" % self.comment.pk, {"body": "x"},
                    content_type="application/json")
        self.assertEqual(r.status_code, 404)

    def test_post_restore_action(self):
        self.post.soft_delete()
        c = Client()
        self.assertTrue(c.login(email="admin@x.com", password="pw-Admin1"))
        r = c.post("/api/posts/%d/restore/" % self.post.pk)
        self.assertEqual(r.status_code, 200, r.content.decode())
        self.post.refresh_from_db()
        self.assertIsNone(self.post.deleted_at)
'''


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    cfg, d = load_config(E2E_YAML)
    assert not d.has_errors, d.format_report()
    root = generate_all(cfg, tmp).root
    (root / ".env").write_text("DJANGO_DEBUG=True\n")
    return root


@pytest.mark.smoke
def test_generated_project_checks_and_migrates(project):
    r = run_py(project, "manage.py", "check")
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_py(project, "manage.py", "makemigrations", "accounts", "blog")
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_py(project, "manage.py", "migrate", "--run-syncdb")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.smoke
def test_web_front_and_serializers_end_to_end(project):
    (project / "e2e_tests.py").write_text(E2E_TESTS, encoding="utf-8")
    r = run_py(project, "manage.py", "test", "e2e_tests", "-v", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    # Django's test runner reports results on stderr
    assert "OK" in r.stderr
