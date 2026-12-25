"""Field registry, enum parsing and cron expression tests."""

from __future__ import annotations

import pytest

from yamlgen_django.context import enum_values, model_field_decl
from yamlgen_django.cronexpr import cron_args
from yamlgen_django.fields import REGISTRY, get_spec
from yamlgen_django.schema import Model, ModelField, Config


def test_registry_has_rich_types():
    for t in ("phone_number", "point", "polygon", "geometrycollection", "array",
              "image", "decimal", "enum", "json", "uuid"):
        assert t in REGISTRY, f"{t} missing from registry"


def test_geo_specs_carry_gis_feature():
    assert "gis" in get_spec("point").features
    assert get_spec("point").module == "gis"
    assert get_spec("multipolygon").model_field == "MultiPolygonField"


def test_pointer_syntax_marks_nullable():
    spec = get_spec("*string")
    assert spec is not None and spec.yaml_type == "string"


def test_unknown_type_returns_none():
    assert get_spec("wibble") is None


def test_enum_values_plain_and_labeled():
    out = enum_values(["draft", {"value": "published", "label": "Published"}])
    assert out == [("DRAFT", "draft", "Draft"),
                   ("PUBLISHED", "published", "Published")]


def test_cron_args_variants():
    assert cron_args("* * * * *") == ""  # crontab() already means every minute
    assert cron_args("0 3 * * *") == "minute=0, hour=3"
    assert cron_args("*/15 * * * *") == 'minute="*/15"'
    assert cron_args("0 0 1 1 *") == "minute=0, hour=0, day_of_month=1, month_of_year=1"
    assert cron_args("30 8 * * 1-5") == 'minute=30, hour=8, day_of_week="1-5"'
    assert cron_args("0 9 * * 7") == "minute=0, hour=9, day_of_week=0"
    assert cron_args("0 9 * * 5-7") == 'minute=0, hour=9, day_of_week="5,6,0"'
    assert cron_args("0 9 * * mon-fri") == 'minute=0, hour=9, day_of_week="1-5"'
    for bad in ("99 * * * *", "*/0 * * * *", "0 24 * * *", "0 0 0 * *", "30-10 * * * *"):
        with pytest.raises(ValueError):
            cron_args(bad)
    with pytest.raises(ValueError):
        cron_args("* * * *")
    with pytest.raises(ValueError):
        cron_args("* * * * oops")


def _mk_field(name="status", type_="enum", **kw):
    f = ModelField(name=name, type=type_, **kw)
    return f


def test_enum_field_decl_uses_textchoices():
    cfg = Config()
    m = Model(name="Post", app="blog")
    m.is_user_model = False
    f = _mk_field(choices=["draft", "published"], default="draft")
    decl = model_field_decl(f, m, cfg)
    assert decl["kwargs"][0] == ("choices", "StatusChoices.choices")
    assert ("default", "'draft'") in decl["kwargs"]


def test_decimal_defaults():
    f = ModelField(name="price", type="decimal")
    m = Model(name="P", app="blog")
    decl = model_field_decl(f, m, Config())
    assert dict(decl["kwargs"])["max_digits"] == "10"
    assert dict(decl["kwargs"])["decimal_places"] == "2"


def test_nullable_adds_null_and_blank_once():
    f = ModelField(name="phone", type="phone_number", nullable=True)
    decl = model_field_decl(f, Model(name="U", app="accounts"), Config())
    keys = [k for k, _ in decl["kwargs"]]
    assert keys.count("null") == 1
    assert keys.count("blank") == 1


def test_now_default_becomes_timezone_now():
    f = ModelField(name="seen_at", type="datetime", default="now()")
    decl = model_field_decl(f, Model(name="V", app="blog"), Config())
    assert ("default", "timezone.now") in decl["kwargs"]


def test_user_model_date_joined_auto_now_add():
    m = Model(name="User", app="accounts")
    m.is_user_model = True
    f = ModelField(name="date_joined", type="datetime")
    decl = model_field_decl(f, m, Config())
    assert decl["kwargs"] == [("auto_now_add", "True")]
