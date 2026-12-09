"""Loader tests for the serializer: and web: model sections."""

from __future__ import annotations

from conftest import minimal_cfg


def _models(extra: str) -> str:
    return f"""
project:
  name: mysite

database:
  engine: sqlite

auth:
  enabled: true
  user_model: User

models:
  - name: User
    app: accounts
    fields:
      - {{name: name, type: string}}
      - {{name: role, type: enum, choices: [admin, editor, viewer], default: viewer}}
  - name: Category
    app: blog
    fields:
      - {{name: title, type: string}}
  - name: Post
    app: blog
    fields:
      - {{name: title, type: string}}
    relations:
      - {{name: author, type: belongs_to, model: User, on_delete: CASCADE, related_name: posts}}
      - {{name: category, type: belongs_to, model: Category, on_delete: PROTECT, related_name: posts, nullable: true}}
{extra}
"""


BASE = _models("")


def test_web_defaults(load):
    cfg, d = load(BASE)
    assert not d.has_errors, d.format_report()
    post = cfg.model_by_name("Post")
    assert post.web.enabled is False
    assert post.web.auth == "authenticated"
    assert post.serializer.type == "model"
    assert post.serializer.nested == {}
    assert not cfg.uses_web


def test_web_enabled_generates_paths(load):
    cfg, d = load(_models("""
    web:
      enabled: true
      permissions:
        create: role:editor
        update: own
"""))
    assert not d.has_errors, d.format_report()
    post = cfg.model_by_name("Post")
    assert post.web.base_path == "/posts"       # default plural kebab
    assert cfg.uses_web is True


def test_serializer_nested_resolved(load):
    cfg, d = load(_models("""
    serializer:
      nested:
        author: [id, name]
        category: [id, title]
"""))
    assert not d.has_errors, d.format_report()
    post = cfg.model_by_name("Post")
    assert post.serializer.nested == {"author": ["id", "name"],
                                      "category": ["id", "title"]}


def test_serializer_type_invalid(load):
    cfg, d = load(_models("""
    serializer:
      type: xml
"""))
    assert any("serializer.type" in e.path for e in d.errors)


def test_serializer_depth_bounds(load):
    _, d = load(_models("""
    serializer:
      depth: 11
"""))
    assert any("serializer.depth" in e.path for e in d.errors)


def test_serializer_nested_unknown_relation(load):
    _, d = load(_models("""
    serializer:
      nested:
        publisher: [id]
"""))
    assert any("serializer.nested" in e.path for e in d.errors)


def test_serializer_nested_unknown_field(load):
    _, d = load(_models("""
    serializer:
      nested:
        category: [id, nope]
"""))
    assert any("serializer.nested.category" in e.path for e in d.errors)


def test_hyperlinked_requires_api(load):
    _, d = load(_models("""
    api:
      enabled: false
    serializer:
      type: hyperlinked
"""))
    assert any("hyperlinked" in e.message for e in d.errors)


def test_hyperlinked_needs_relation_target_api(load):
    cfg_yaml = _models("")
    # Category without api -> hyperlink relation from Post would break reverse()
    yaml = cfg_yaml.replace(
        "  - name: Category",
        "  - name: Category\n    api:\n      enabled: false", 1)
    _, d = load(yaml + """
    serializer:
      type: hyperlinked
""")
    assert any("hyperlinked" in e.message for e in d.errors)


def test_web_own_requires_user_fk(load):
    yaml = f"""
project:
  name: mysite
database:
  engine: sqlite
auth:
  enabled: false
models:
  - name: Note
    app: notes
    fields:
      - {{name: body, type: text}}
    web:
      enabled: true
      permissions:
        update: own
"""
    _, d = load(yaml)
    assert any("own" in e.message for e in d.errors)


def test_web_own_not_valid_for_create(load):
    _, d = load(_models("""
    web:
      enabled: true
      permissions:
        create: own
"""))
    assert any("create" in e.message and "own" in e.message for e in d.errors)


def test_web_page_token_must_be_single(load):
    _, d = load(_models("""
    web:
      enabled: true
      permissions:
        update: authenticated, role:admin
"""))
    assert any("exactly one token" in e.message for e in d.errors)


def test_web_unknown_page(load):
    _, d = load(_models("""
    web:
      enabled: true
      permissions:
        retrieve: public
"""))
    assert any("unknown page" in e.message for e in d.errors)


def test_web_unknown_role(load):
    _, d = load(_models("""
    web:
      enabled: true
      permissions:
        create: role:ghost
"""))
    assert any("role 'ghost'" in e.message for e in d.errors)


def test_web_base_path_reserved_and_duplicate(load):
    _, d = load(_models("""
    web:
      enabled: true
      base_path: /admin/posts
"""))
    assert any("reserved" in e.message for e in d.errors)

    two = _models("""
    web:
      enabled: true
      base_path: /pages
""") + """  - name: Article
    app: news
    fields:
      - {name: title, type: string}
    web:
      enabled: true
      base_path: /pages/
"""
    _, d = load(two)
    assert any("already used" in e.message for e in d.errors)


def test_web_fields_reference_check(load):
    _, d = load(_models("""
    web:
      enabled: true
      fields: [title, ghost_column]
"""))
    assert any("ghost_column" in e.message for e in d.errors)


def test_web_rejects_user_model(load):
    yaml = _models("")
    # the user model itself gets no web pages
    yaml2 = yaml.replace("  - name: User", "  - name: User\n    web:\n      enabled: true", 1)
    cfg, d = load(yaml2)
    assert any("user model" in e.message for e in d.errors)
    assert not cfg.model_by_name("User").web.enabled
    assert not cfg.uses_web
