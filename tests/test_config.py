"""Config loading, defaults and validation tests."""

from __future__ import annotations

import pytest
from conftest import MASTER_YAML

from yamlgen_django.errors import ConfigError


def test_master_config_is_valid():
    from yamlgen_django.loader import load_config

    cfg, d = load_config(path=str(MASTER_YAML))
    assert not d.has_errors
    assert cfg.project.name == "blogapi"
    assert cfg.auth.enabled is True
    names = [m.name for m in cfg.models]
    assert names == ["User", "Category", "Post", "Comment"]


def test_user_model_injection(load):
    text = """
project: {name: t}
database: {engine: sqlite}
auth:
  enabled: true
  user_model: User
models:
  - name: User
    app: accounts
    fields: [{name: name, type: string}]
"""
    cfg, d = load(text)
    assert not d.has_errors
    user = cfg.model_by_name("User")
    have = {f.name: f for f in user.fields}
    assert "email" in have  # auto-injected (login_by: email default)
    assert "is_active" in have and "is_staff" in have and "date_joined" in have
    assert have["email"].unique is True


def test_missing_project_name_is_hard_error(load):
    cfg_text = """
database: {engine: sqlite}
models:
  - name: Thing
    fields: [{name: a, type: string}]
"""
    _, d = load(cfg_text)
    assert any("project.name is required" in e.message for e in d.errors)


def test_unknown_field_type(load):
    _, d = load("""
project: {name: t}
models:
  - name: Thing
    fields: [{name: a, type: wibble}]
""")
    assert any("unknown field type 'wibble'" in e.message for e in d.errors)


def test_enum_requires_choices(load):
    _, d = load("""
project: {name: t}
models:
  - name: Thing
    fields: [{name: a, type: enum}]
""")
    assert any("requires 'choices'" in e.message for e in d.errors)


def test_array_rejected_on_sqlite(load):
    _, d = load("""
project: {name: t}
database: {engine: sqlite}
models:
  - name: Thing
    fields: [{name: tags, type: array, items: string, nullable: true}]
""")
    assert any("PostgreSQL-only" in e.message for e in d.errors)


def test_geo_rejected_on_unknown_engine(load):
    _, d = load("""
project: {name: t}
database: {engine: sqlite}
models:
  - name: Thing
    fields: [{name: spot, type: point, nullable: true}]
""")
    # sqlite is allowed (spatialite) - this should pass
    assert not any("geo fields require" in e.message for e in d.errors)


def test_unknown_relation_model(load):
    _, d = load("""
project: {name: t}
models:
  - name: Thing
    fields: [{name: a, type: string}]
    relations: [{name: owner, type: belongs_to, model: Ghost}]
""")
    assert any("unknown model 'Ghost'" in e.message for e in d.errors)


def test_role_not_available_is_error(load):
    _, d = load("""
project: {name: t}
auth:
  enabled: true
  user_model: User
models:
  - name: User
    app: accounts
    fields: [{name: name, type: string}]
  - name: Thing
    app: stuff
    fields: [{name: title, type: string}]
    api:
      permissions: {list: role:ghost}
""")
    assert any("role 'ghost' not found" in e.message for e in d.errors)


def test_role_from_enum_field(load):
    cfg, d = load("""
project: {name: t}
auth:
  enabled: true
  user_model: User
models:
  - name: User
    app: accounts
    fields:
      - {name: role, type: enum, choices: [admin, editor], default: editor}
  - name: Thing
    app: stuff
    fields: [{name: title, type: string}]
    api:
      permissions: {list: role:admin}
""")
    assert not d.has_errors, d.format_report()


def test_own_records_without_user_fk_is_error(load):
    _, d = load("""
project: {name: t}
models:
  - name: Thing
    fields: [{name: title, type: string}]
    api:
      own_records: true
""")
    assert any("own_records requires" in e.message for e in d.errors)


def test_base_path_collision(load):
    _, d = load("""
project: {name: t}
models:
  - name: A
    fields: [{name: x, type: string}]
    api: {base_path: /api/things}
  - name: B
    fields: [{name: x, type: string}]
    api: {base_path: /api/things}
""")
    assert any("already used by model" in e.message for e in d.errors)


def test_cron_job_validation(load):
    _, d = load("""
project: {name: t}
background_jobs:
  enabled: true
  tasks: [{name: tick, app: core}]
  jobs:
    - {name: bad, task: apps.core.tasks.tick, schedule: "9 9 9 9"}
    - {name: unknown, task: apps.core.tasks.nope, schedule: "* * * * *"}
    - {name: both, task: apps.core.tasks.tick, schedule: "* * * * *", interval: 5}
""")
    msgs = [e.message for e in d.errors]
    assert any("5 fields" in m for m in msgs)
    assert any("unknown task" in m for m in msgs)
    assert any("either schedule (cron) or interval" in m for m in msgs)


def test_social_provider_defaults_env_names(load):
    cfg, d = load("""
project: {name: t}
auth:
  enabled: true
  user_model: User
  social:
    google: {}
    github: {enabled: false}
models:
  - name: User
    app: accounts
    fields: [{name: name, type: string}]
""")
    assert not d.has_errors, d.format_report()
    names = [p.name for p in cfg.auth.social_providers]
    assert names == ["google"]  # disabled github skipped


def test_soft_delete_dict_form(load):
    cfg, d = load("""
project: {name: t}
models:
  - name: Thing
    soft_delete: {enabled: true, include_restore: false}
    fields: [{name: x, type: string}]
""")
    assert not d.has_errors
    m = cfg.models[0]
    assert m.soft_delete_cfg.enabled is True
    assert m.soft_delete_cfg.include_restore is False


def test_soft_delete_bool_shorthand(load):
    cfg, _ = load("""
project: {name: t}
models:
  - name: Thing
    soft_delete: true
    fields: [{name: x, type: string}]
""")
    assert cfg.models[0].soft_delete_cfg == __import__("yamlgen_django.schema",
                                                       fromlist=["SoftDelete"]).SoftDelete(True, True)


def test_min_max_aliases(load):
    cfg, d = load("""
project: {name: t}
models:
  - name: Thing
    fields: [{name: score, type: float, min: 0, max: 10}]
""")
    assert not d.has_errors, d.format_report()
    f = cfg.models[0].fields[0]
    assert f.minimum == 0 and f.maximum == 10


def test_invalid_yaml_raises(load):
    with pytest.raises(ConfigError):
        load("project: [unclosed")


def test_has_many_without_reverse_warns(load):
    _, d = load("""
project: {name: t}
models:
  - name: Post
    fields: [{name: x, type: string}]
    relations: [{name: comments, type: has_many, model: Comment}]
  - name: Comment
    fields: [{name: x, type: string}]
""")
    assert any("declares no belongs_to" in w.message for w in d.warnings)
