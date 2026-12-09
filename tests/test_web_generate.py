"""Generation content tests: serializer types, nested sub-serializers,
web handlers, forms, urls, settings and HTML templates."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import EXAMPLES, MASTER_YAML

from yamlgen_django.codegen import generate_all
from yamlgen_django.loader import load_config


def _generate(config: Path, out: Path):
    cfg, d = load_config(path=str(config))
    assert not d.has_errors, d.format_report()
    return generate_all(cfg, out)


@pytest.fixture(scope="module")
def master(tmp_path_factory):
    root = tmp_path_factory.mktemp("master")
    return _generate(MASTER_YAML, root).root


@pytest.fixture(scope="module")
def sqlite(tmp_path_factory):
    root = tmp_path_factory.mktemp("sqlite")
    return _generate(EXAMPLES / "sqlite_local.yaml", root).root


# ---------------------------------------------------------------------------
# serializers: types + nested sub-serialization
# ---------------------------------------------------------------------------

def test_nested_sub_serializers(master):
    ser = (master / "apps/blog/serializers.py").read_text()
    assert "class PostAuthorNestedSerializer(serializers.ModelSerializer):" in ser
    assert "class PostCategoryNestedSerializer(serializers.ModelSerializer):" in ser
    assert 'model = User' in ser
    assert 'fields = ["id", "name"]' in ser
    # nested read field on the parent serializer
    assert "author = PostAuthorNestedSerializer(many=False, read_only=True)" in ser
    assert "category = PostCategoryNestedSerializer(many=False, read_only=True)" in ser
    # writable pk field (category is NOT the auto user FK)
    assert 'category_id = serializers.PrimaryKeyRelatedField(source="category"' in ser
    assert '"category_id"' in ser  # listed in Meta.fields
    # the auto user FK (author) is server-set: no author_id write field
    assert 'author_id = serializers.PrimaryKeyRelatedField' not in ser
    # cross-app import of the nested target model
    assert "from apps.accounts.models import User" in ser
    # Post.author was popped from extra_kwargs (it is declared explicitly)
    post_block = ser.split("class PostSerializer(")[1].split("class ")[0]
    assert "extra_kwargs" not in post_block


def test_hyperlinked_serializer(master):
    ser = (master / "apps/blog/serializers.py").read_text()
    assert "class CategorySerializer(serializers.HyperlinkedModelSerializer):" in ser
    assert 'url = serializers.HyperlinkedIdentityField(view_name="blog:category-detail")' in ser
    assert '"url"' in ser


def test_plain_model_serializer_unchanged(master):
    ser = (master / "apps/blog/serializers.py").read_text()
    # Comment keeps the default ModelSerializer + read-only auto author
    assert "class CommentSerializer(serializers.ModelSerializer):" in ser
    assert "extra_kwargs = {'author': {'read_only': True}}" in ser


def test_serializer_docstring_mentions_nested(master):
    ser = (master / "apps/blog/serializers.py").read_text()
    assert "Post - full CRUD serializer with nested relations" in ser


# ---------------------------------------------------------------------------
# web layer: handlers / forms / urls / settings / templates
# ---------------------------------------------------------------------------

def test_web_files_exist(master):
    for rel in (
        "apps/blog/forms.py",
        "apps/blog/views_web.py",
        "apps/blog/urls_web.py",
        "apps/blog/templates/blog/post_list.html",
        "apps/blog/templates/blog/post_detail.html",
        "apps/blog/templates/blog/post_form.html",
        "apps/blog/templates/blog/post_confirm_delete.html",
        "apps/core/views_web.py",
        "apps/core/urls_web.py",
        "apps/core/templates/core/base.html",
        "apps/core/templates/core/home.html",
        "apps/core/templates/core/login.html",
    ):
        assert (master / rel).is_file(), f"missing {rel}"


def test_web_class_based_handlers(master):
    v = (master / "apps/blog/views_web.py").read_text()
    for cls in ("class PostListView(generic.ListView)",
                "class PostDetailView(generic.DetailView)",
                "class PostCreateView(EditorRequiredMixin, "
                "SuccessMessageMixin, generic.CreateView)",
                "class PostUpdateView(PostOwnerRequiredMixin, "
                "SuccessMessageMixin, generic.UpdateView)",
                "class PostDeleteView(AdminRequiredMixin, "
                "generic.DeleteView)"):
        assert cls in v, cls
    # public pages have no login mixin
    assert "class CategoryListView(generic.ListView):" in v
    # create sets the auto user FK from the session user
    assert "form.instance.author = self.request.user" in v
    # own update: owner mixin compares the FK attname
    assert "return obj.author_id == self.request.user.id" in v
    # delete is a soft delete
    assert "self.object.soft_delete()" in v
    # role mixins exist (role field or Django group)
    assert 'getattr(user, "role", None) == "editor"' in v
    assert 'user.groups.filter(name="editor").exists()' in v
    # 'own' list page filters the queryset (Comment)
    assert "qs = qs.filter(author=self.request.user)" in v


def test_web_forms(master):
    f = (master / "apps/blog/forms.py").read_text()
    assert "class PostForm(forms.ModelForm):" in f
    # Post form: editable fields + category FK; author excluded (auto-set),
    # Postgres array (tags) excluded from HTML forms
    assert 'fields = ["title", "slug", "content", "status", "views", "rating", ' \
           '"meta", "published_at", "cover", "category", "reviewers"]' in f
    assert '"author"' not in f
    assert '"tags"' not in f


def test_web_urls(master):
    u = (master / "apps/blog/urls_web.py").read_text()
    for frag in (
        'path("posts/", views_web.PostListView.as_view(), name="post_list")',
        'path("posts/new/", views_web.PostCreateView.as_view(), name="post_create")',
        'path("posts/<int:pk>/", views_web.PostDetailView.as_view(), name="post_detail")',
        'path("posts/<int:pk>/edit/", views_web.PostUpdateView.as_view(), name="post_update")',
        'path("posts/<int:pk>/delete/", views_web.PostDeleteView.as_view(), name="post_delete")',
    ):
        assert frag in u

    cfg = (master / "config/urls.py").read_text()
    assert 'path("", include("apps.core.urls_web"))' in cfg
    assert 'path("", include("apps.blog.urls_web"))' in cfg

    core = (master / "apps/core/urls_web.py").read_text()
    assert 'path("", views_web.HomeView.as_view(), name="home")' in core
    assert 'path("login/"' in core and 'path("logout/"' in core


def test_web_settings_login_urls(master):
    s = (master / "config/settings.py").read_text()
    assert 'LOGIN_URL = "/login/"' in s
    assert 'LOGOUT_REDIRECT_URL = "/"' in s


def test_web_templates_content(master):
    lst = (master / "apps/blog/templates/blog/post_list.html").read_text()
    assert '{% extends "core/base.html" %}' in lst
    assert "{% url 'post_create' %}" in lst
    assert "{% for obj in posts %}" in lst
    assert '{{ obj.get_status_display|default_if_none:"' in lst   # enum column
    assert "{% empty %}" in lst
    assert "{% if is_paginated %}" in lst

    detail = (master / "apps/blog/templates/blog/post_detail.html").read_text()
    assert "{{ object.pk }}" in detail
    assert '{% url \'post_update\' object.pk %}' in detail

    form = (master / "apps/blog/templates/blog/post_form.html").read_text()
    assert "{% csrf_token %}" in form and "{{ form.as_p }}" in form

    confirm = (master / "apps/blog/templates/blog/post_confirm_delete.html").read_text()
    assert "soft delete" in confirm  # Post has soft_delete enabled
    assert "{% csrf_token %}" in confirm

    base = (master / "apps/core/templates/core/base.html").read_text()
    assert "{% if user.is_authenticated %}" in base
    assert "{% url 'logout' %}" in base
    assert "{% if messages %}" in base

    home = (master / "apps/core/templates/core/home.html").read_text()
    assert "{% url 'post_list' %}" in home
    assert "{% url 'category_list' %}" in home


def test_web_login_view_email_form(master):
    v = (master / "apps/core/views_web.py").read_text()
    assert "class EmailAuthenticationForm(auth_views.AuthenticationForm):" in v
    assert "username = forms.EmailField(label=\"Email\")" in v
    assert "authentication_form = EmailAuthenticationForm" in v
    assert "class HomeView(TemplateView):" in v


def test_no_web_files_when_disabled(tmp_path):
    from conftest import minimal_cfg
    from yamlgen_django.loader import load_config as lc
    cfg, d = lc(minimal_cfg())
    assert not d.has_errors
    res = generate_all(cfg, tmp_path)
    rels = [str(p.relative_to(res.root)) for p in res.written]
    assert not any("views_web" in r or "urls_web" in r or "/templates/" in r
                   for r in rels)
    assert 'LOGIN_URL' not in (res.root / "config/settings.py").read_text()


def test_only_web_layer(tmp_path):
    cfg, d = load_config(path=str(MASTER_YAML))
    assert not d.has_errors
    res = generate_all(cfg, tmp_path, only="web")
    written = [str(p.relative_to(res.root)) for p in res.written]
    assert any(w.endswith("views_web.py") for w in written)
    assert any(w.endswith("forms.py") for w in written)
    assert any("/templates/" in w for w in written)
    assert any(w.endswith("config/urls.py") for w in written)
    assert not any(w.endswith("models.py") for w in written)
    assert not any(w.endswith("serializers.py") for w in written)


def test_readme_documents_serializer_responses(master):
    r = (master / "README.md").read_text()
    assert "## Serializers - types & example responses" in r
    assert "### Post - model serializer" in r
    assert "### Category - hyperlinked serializer" in r
    assert '"category_id": 3' in r or "category_id" in r
    assert "## HTML web pages" in r
    assert "`/posts/`" in r
    # example JSON shows the nested author object
    assert '"author": {' in r


# ---------------------------------------------------------------------------
# sqlite example keeps the same features (used by E2E)
# ---------------------------------------------------------------------------

def test_sqlite_example_web_and_serializers(sqlite):
    ser = (sqlite / "apps/blog/serializers.py").read_text()
    assert "class PostAuthorNestedSerializer" in ser
    assert "class PostCategoryNestedSerializer" in ser
    assert "class CategorySerializer(serializers.HyperlinkedModelSerializer):" in ser
    v = (sqlite / "apps/blog/views_web.py").read_text()
    assert "class PostListView(generic.ListView):" in v
    assert "class CommentListView(LoginRequiredMixin, generic.ListView):" in v
    assert "qs = qs.filter(author=self.request.user)" in v
