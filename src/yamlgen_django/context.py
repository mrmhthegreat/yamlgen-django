"""Build template contexts from the validated config.

Everything the templates need is precomputed here so the .py.j2 templates
stay declarative and the output is deterministic.
"""

from __future__ import annotations

import json
import keyword
import re
from typing import Any

from . import fields as field_registry
from .pyfmt import py
from .schema import Config, Model, ModelField, Relation

RESERVED_APP_LABELS = {
    "auth", "admin", "contenttypes", "sessions", "sites", "messages",
    "staticfiles", "gis", "postgres", "account", "socialaccount", "headless",
    "rest_framework", "django_filters", "phonenumber_field", "corsheaders",
    "core", "migrations", "django_celery_beat",
}


def _snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _kebab(name: str) -> str:
    return _snake(name).replace("_", "-")


def _plural(word: str) -> str:
    if word.endswith("s") or word.endswith("x") or word.endswith("ch") or word.endswith("sh"):
        return word + "es"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def enum_class_name(field_name: str) -> str:
    return "".join(p.capitalize() or "_" for p in field_name.split("_")) + "Choices"


def enum_values(choices: list) -> list[tuple[str, str, str]]:
    """-> [(CONST_NAME, value, label)]"""
    out = []
    for c in choices:
        if isinstance(c, dict):
            value = str(c.get("value"))
            label = str(c.get("label", value.replace("_", " ").capitalize()))
        else:
            value = str(c)
            label = value.replace("_", " ").capitalize()
        const = value.upper() if re.match(r"^[A-Za-z0-9_]+$", value) else "V" + str(len(out))
        if not const.isidentifier():
            const = "V" + str(len(out))
        out.append((const, value, label))
    return out


# ---------------------------------------------------------------------------
# model field declaration
# ---------------------------------------------------------------------------


def _default_for(field: ModelField, spec: field_registry.FieldSpec, model: Model) -> Any:
    return field.default


def model_field_decl(field: ModelField, model: Model, cfg: Config) -> dict:
    """Build the ``models.XxxField(...)`` declaration kwargs for one field."""
    spec = field_registry.get_spec(field.type)
    assert spec is not None, f"unvalidated field type {field.type}"
    mod = {"models": "models", "gis": "gis", "phonenumber": "phone", "postgres": "postgres"}[spec.module]

    # special: user model bookkeeping fields
    if model.is_user_model and field.name == "date_joined":
        return {
            "name": field.name, "field": field, "spec": spec, "module": "models",
            "class": spec.model_field, "cls_ref": "models.DateTimeField",
            "kwargs": [("auto_now_add", "True")], "is_gis": False,
        }

    kwargs: list[tuple[str, str]] = []

    def _has(key: str) -> bool:
        return any(k == key for k, _ in kwargs)

    if spec.yaml_type == "enum":
        choices = enum_values(field.choices)
        max_len = max(len(v) for _, v, _ in choices)
        kwargs.append(("choices", f"{enum_class_name(field.name)}.choices"))
        kwargs.append(("max_length", str(max_len)))
        if field.default is not None:
            kwargs.append(("default", py(str(field.default))))
    elif spec.yaml_type == "array":
        item_spec = field_registry.get_spec(field.items)
        if item_spec.yaml_type == "string":
            base = "models.CharField(max_length=255)"
        elif item_spec.yaml_type in ("enum",):
            base = "models.CharField(max_length=255)"
        elif item_spec.yaml_type in ("int", "bigint", "smallint", "positive_int"):
            base = "models.IntegerField()"
        elif item_spec.yaml_type in ("float",):
            base = "models.FloatField()"
        elif item_spec.yaml_type in ("bool",):
            base = "models.BooleanField()"
        else:
            base = f"models.CharField(max_length=255)"
        kwargs.append(("base_field", base))
        if field.nullable:
            kwargs.append(("null", "True"))
        kwargs.append(("blank", "True"))
    else:
        if spec.needs_max_length:
            kwargs.append(("max_length", str(field.max_length or spec.defaults.get("max_length", 255))))
        if spec.yaml_type == "decimal":
            kwargs.append(("max_digits", str(field.max_digits or 10)))
            kwargs.append(("decimal_places", str(field.decimal_places or 2)))

    # common options
    if field.nullable:
        if not _has("null"):
            kwargs.append(("null", "True"))
        if not _has("blank"):
            kwargs.append(("blank", "True"))
    if field.unique:
        kwargs.append(("unique", "True"))
    if field.index:
        kwargs.append(("db_index", "True"))
    if spec.yaml_type in ("file", "image"):
        upload_to = field.upload_to or f"{model.app}/{_plural(_snake(field.name))}/"
        kwargs.append(("upload_to", py(upload_to)))
        if not _has("blank"):
            kwargs.append(("blank", "True"))
        if field.nullable and not _has("null"):
            kwargs.append(("null", "True"))
    if field.default is not None and spec.yaml_type not in ("enum",):
        kwargs.append(("default", py(field.default)))
    if field.help_text:
        kwargs.append(("help_text", py(field.help_text)))
    if field.verbose_name:
        kwargs.append(("verbose_name", py(field.verbose_name)))
    if field.primary:
        kwargs.insert(0, ("primary_key", "True"))

    validators: list[str] = []
    if field.min_length is not None:
        validators.append(f"validators.MinLengthValidator({field.min_length})")
    if field.max_length is None and field.max_length is not None:
        pass
    if field.minimum is not None:
        validators.append(f"validators.MinValueValidator({field.minimum})")
    if field.maximum is not None:
        validators.append(f"validators.MaxValueValidator({field.maximum})")
    if field.regex:
        validators.append(f"validators.RegexValidator(regex={py(field.regex)})")
    if validators:
        kwargs.append(("validators", "[" + ", ".join(validators) + "]"))

    # string fields need blank=True when not required (serializer ergonomics)
    if not field.nullable and spec.module == "models" and spec.yaml_type in (
            "string", "text", "email", "url", "slug") and field.default is None and not field.primary:
        # leave required; Django blank defaults False
        pass
    if not field.nullable and spec.yaml_type in ("phone_number",):
        kwargs.append(("blank", "True"))
        if field.default is None:
            kwargs.append(("default", '""'))

    if mod == "models":
        cls_ref = f"models.{spec.model_field}"
    elif mod == "gis":
        cls_ref = f"gis_models.{spec.model_field}"
    elif mod == "phone":
        cls_ref = "PhoneNumberField"
    else:  # postgres
        cls_ref = "ArrayField"

    return {
        "name": field.name,
        "field": field,
        "spec": spec,
        "module": mod,
        "class": spec.model_field,
        "cls_ref": cls_ref,
        "kwargs": kwargs,
        "is_gis": "gis" in spec.features,
    }


def relation_decl(rel: Relation, cfg: Config) -> dict:
    target = cfg.model_by_name(rel.model)
    target_label = target.app if target else rel.model
    if rel.type == "belongs_to":
        cls, base = "ForeignKey", f'"{target_label}.{rel.model}"'
    elif rel.type == "one_to_one":
        cls, base = "OneToOneField", f'"{target_label}.{rel.model}"'
    elif rel.type == "many_to_many":
        cls, base = "ManyToManyField", f'"{target_label}.{rel.model}"'
    else:  # has_many / has_one -> nothing to emit on this model
        return {"name": rel.name, "reverse_only": True}

    kwargs: list[tuple[str, str]] = []
    if rel.type in ("belongs_to", "one_to_one"):
        kwargs.append(("on_delete", f"models.{rel.on_delete}"))
        if rel.nullable:
            kwargs.append(("null", "True"))
            kwargs.append(("blank", "True"))
        related = rel.related_name or _plural(_snake(rel.model))
    else:
        # ManyToManyField has no on_delete
        related = rel.related_name or rel.name
    kwargs.append(("related_name", py(related)))
    if rel.type == "many_to_many":
        kwargs.append(("blank", "True"))

    return {
        "name": rel.name,
        "rel": rel,
        "class": cls,
        "base": base,
        "kwargs": kwargs,
        "reverse_only": False,
        "target": rel.model,
        "target_label": target_label,
    }


# ---------------------------------------------------------------------------
# serializer field info
# ---------------------------------------------------------------------------


def serializer_fields(model: Model, cfg: Config) -> list[dict]:
    out = []
    auto = {"id": "AutoField"}
    for f in model.fields:
        spec = field_registry.get_spec(f.type)
        if spec is None:
            continue
        entry = {
            "name": f.name,
            "explicit": "",
            "extra": "",
            "kind": "standard",
        }
        if f.type == "phone_number":
            entry["explicit"] = "PhoneNumberField()"
            entry["kind"] = "phone"
        elif "gis" in spec.features:
            entry["explicit"] = "GeometryField()"
            entry["kind"] = "gis"
        elif f.type == "array":
            entry["kind"] = "array"
        out.append(entry)
    for rel in model.relations:
        if rel.type in ("belongs_to", "one_to_one", "many_to_many"):
            out.append({"name": rel.name, "explicit": "", "extra": "", "kind": "relation",
                        "many": rel.type == "many_to_many"})
    if model.timestamps:
        out.append({"name": "created_at", "explicit": "", "extra": "read_only", "kind": "auto"})
        out.append({"name": "updated_at", "explicit": "", "extra": "read_only", "kind": "auto"})
    if model.soft_delete_cfg.enabled:
        out.append({"name": "deleted_at", "explicit": "", "extra": "read_only", "kind": "auto"})
    return out


def serializer_extra_kwargs(model: Model, cfg: Config) -> dict[str, dict]:
    """Field-level serializer overrides (write_only / read_only / required)."""
    kw: dict[str, dict] = {}
    for f in model.fields:
        entry: dict = {}
        if f.write_only:
            entry["write_only"] = True
        if f.read_only:
            entry["read_only"] = True
        if f.required is not None:
            entry["required"] = bool(f.required)
        if entry:
            kw[f.name] = entry
    # the auto user FK (e.g. author) is set by the view, never by clients
    if cfg.auth.enabled and not model.is_user_model:
        user_model = cfg.model_by_name(cfg.auth.user_model)
        if user_model is not None:
            for rel in model.relations:
                if rel.type in ("belongs_to", "one_to_one") and rel.model == user_model.name:
                    kw.setdefault(rel.name, {"read_only": True})
                    break
    return kw


# ---------------------------------------------------------------------------
# shared ownership / auto-user helpers
# ---------------------------------------------------------------------------


def auto_user_field_of(model: Model, cfg: Config) -> str | None:
    """First belongs_to/one_to_one to the user model (set automatically on create)."""
    if not cfg.auth.enabled or model.is_user_model:
        return None
    user_model = cfg.model_by_name(cfg.auth.user_model)
    if user_model is None:
        return None
    for rel in model.relations:
        if rel.type in ("belongs_to", "one_to_one") and rel.model == user_model.name:
            return rel.name
    return None


def owner_field_of(model: Model, cfg: Config) -> str | None:
    """Owner relation name for 'own' access. None = unsupported, "" = self."""
    if not cfg.auth.enabled:
        return None
    user_model = cfg.model_by_name(cfg.auth.user_model)
    if user_model is None:
        return None
    if model.is_user_model:
        return ""
    for rel in model.relations:
        target = cfg.model_by_name(rel.model)
        if (rel.type in ("belongs_to", "one_to_one") and target
                and target.is_user_model):
            return rel.name
    return None


# ---------------------------------------------------------------------------
# permissions resolution
# ---------------------------------------------------------------------------


def permission_tokens(spec: str) -> list[str]:
    return [t for t in re.split(r"[,\s]+", spec or "") if t]


def per_action_permissions(model: Model) -> dict[str, list[str]] | None:
    """Build action -> token list. None when a single flat class suffices."""
    api = model.api
    actions = {}
    for action in VALID_ACTIONS:
        spec = api.permissions.get(action, api.auth)
        actions[action] = permission_tokens(spec) or ["public"]
    if all(a == actions["list"] for a in actions.values()):
        return None
    return actions


def _perm_expr(model: Model, cfg: Config) -> dict:
    """Resolve all permission tokens of a model to expressions + imports."""
    role_map = {r["name"]: r["class_name"] for r in collect_roles(cfg)}
    imports: set[str] = set()

    def convert(tokens: list[str]) -> list[str]:
        # expressions assume `from rest_framework import permissions` in views
        exprs = []
        for tok in tokens:
            if tok in ("public", "allow_any"):
                exprs.append("permissions.AllowAny")
            elif tok in ("authenticated", "is_authenticated"):
                exprs.append("permissions.IsAuthenticated")
            elif tok in ("staff", "admin"):
                exprs.append("permissions.IsAdminUser")
            elif tok == "own":
                imports.add("OwnRecord")
                exprs.append("OwnRecord")
            elif tok.startswith("role:"):
                cls = role_map.get(tok.split(":", 1)[1], "IsAuthenticated")
                imports.add(cls)
                exprs.append(cls)
            else:
                exprs.append("permissions.IsAuthenticated")
        return exprs or ["permissions.AllowAny"]

    api = model.api
    flat = convert(permission_tokens(api.auth) or ["public"])
    per_action = None
    if per_action_permissions(model) is not None:
        per_action = {}
        for action, tokens in per_action_permissions(model).items():
            per_action[action] = convert(tokens)
    return {"flat": flat, "per_action": per_action, "imports": sorted(imports)}


# ---------------------------------------------------------------------------
# viewset info
# ---------------------------------------------------------------------------


FILTER_LOOKUPS = {
    "string": ["exact"], "email": ["exact"], "slug": ["exact"], "url": ["exact"],
    "uuid": ["exact"], "ip": ["exact"], "enum": ["exact"],
    "int": ["exact", "gte", "lte"], "smallint": ["exact", "gte", "lte"],
    "bigint": ["exact", "gte", "lte"], "positive_int": ["exact", "gte", "lte"],
    "positive_smallint": ["exact", "gte", "lte"], "float": ["exact", "gte", "lte"],
    "decimal": ["exact", "gte", "lte"], "bool": ["exact"],
    "date": ["exact", "year", "month", "gte", "lte"],
    "datetime": ["exact", "year", "month", "gte", "lte"],
    "time": ["exact"], "json": ["exact"], "phone_number": ["exact"],
}


def viewset_info(model: Model, cfg: Config) -> dict:
    api = model.api
    qs_related = []
    for rel in model.relations:
        if rel.type in ("belongs_to", "one_to_one"):
            qs_related.append(("select_related", rel.name))
        elif rel.type == "many_to_many":
            qs_related.append(("prefetch_related", rel.name))

    all_specs = [api.auth] + list(api.permissions.values())
    uses_own = api.own_records or any(
        "own" in permission_tokens(s or "") for s in all_specs)

    owner_field = None
    if uses_own:
        owner_field = owner_field_of(model, cfg)
        if owner_field is None:
            uses_own = False

    filters_fields: dict[str, list[str]] = {}
    field_types = {f.name: f.type for f in model.fields}
    rel_types = {r.name: "fk" for r in model.relations if r.type in ("belongs_to", "one_to_one")}
    for ref in api.filters:
        if ref in field_types:
            filters_fields[ref] = FILTER_LOOKUPS.get(field_types[ref], ["exact"])
        elif ref in rel_types:
            filters_fields[ref] = ["exact"]
        elif ref in ("created_at", "updated_at") and model.timestamps:
            filters_fields[ref] = ["exact", "year", "month", "gte", "lte"]

    ordering_fields = list(api.ordering)
    if not ordering_fields and model.timestamps:
        ordering_fields = ["created_at"]

    qs_expr = f"{model.name}.objects.all()" + "".join(
        f'.{kind}("{name}")' for kind, name in qs_related
    )

    # first belongs_to to the user model is auto-set on create (author/user)
    auto_user_field = auto_user_field_of(model, cfg)

    perm = _perm_expr(model, cfg)
    return {
        "qs_expr": qs_expr,
        "auto_user_field": auto_user_field,
        "filters_fields": filters_fields,
        "search_fields": list(api.search_fields),
        "ordering_fields": ordering_fields,
        "default_ordering": (ordering_fields[0] if ordering_fields else ""),
        "qs_related": qs_related,
        "owner_field": owner_field,
        "uses_own": uses_own,
        "per_action": perm["per_action"],
        "perm_imports": perm["imports"],
        "flat_perms": perm["flat"],
        "page_size": api.page_size,
        "throttle_scope": _snake(model.name) if api.throttle else "",
        "has_restore": model.soft_delete_cfg.enabled and model.soft_delete_cfg.include_restore,
        "has_filters": bool(filters_fields),
        "has_search": bool(api.search_fields),
        "has_ordering": bool(ordering_fields),
    }


VALID_ACTIONS = ("list", "retrieve", "create", "update", "partial_update", "destroy")
WEB_PAGES = ("list", "detail", "create", "update", "delete")


# ---------------------------------------------------------------------------
# serializer info (type / nested sub-serializers / hyperlinks)
# ---------------------------------------------------------------------------


def _camel(name: str) -> str:
    return "".join(p.capitalize() or "_" for p in name.split("_"))


def serializer_info(model: Model, cfg: Config) -> dict:
    """How the DRF serializer is generated: class family + nested relations."""
    ser = model.serializer
    auto_user = auto_user_field_of(model, cfg)
    rel_by_name = {r.name: r for r in model.relations
                   if r.type in ("belongs_to", "one_to_one", "many_to_many")}

    nested = []
    if not model.is_user_model:  # the user model keeps its fixed safe serializer
        for rel_name, nfields in (ser.nested or {}).items():
            rel = rel_by_name.get(rel_name)
            target = cfg.model_by_name(rel.model) if rel else None
            if rel is None or target is None:
                continue  # already reported by the loader
            nested.append({
                "rel": rel_name,
                "target": target.name,
                "target_app": target.app,
                "many": rel.type == "many_to_many",
                "fields": list(nfields),
                "class_name": f"{model.name}{_camel(rel_name)}NestedSerializer",
                "auto_user": rel_name == auto_user,  # server-set: read-only nested display
                "required": not (rel.nullable or rel.type == "many_to_many"),
                "write_name": rel_name + ("_ids" if rel.type == "many_to_many" else "_id"),
            })

    hyperlinked = ser.type == "hyperlinked" and not model.is_user_model
    hyper_rel = []
    if hyperlinked:
        for rel in model.relations:
            if rel.type not in ("belongs_to", "one_to_one", "many_to_many"):
                continue
            if rel.name in (ser.nested or {}):
                continue  # an explicit nested declaration wins for this relation
            target = cfg.model_by_name(rel.model)
            if target is None:
                continue
            hyper_rel.append({
                "name": rel.name,
                "target": target.name,
                "target_app": target.app,
                "target_snake": _snake(target.name),
                "many": rel.type == "many_to_many",
                "nullable": rel.nullable,
                "auto_user": rel.name == auto_user,
            })

    declared: set[str] = set()
    for n in nested:
        declared.add(n["rel"])
        if not n["auto_user"]:
            declared.add(n["write_name"])
    for h in hyper_rel:
        declared.add(h["name"])

    return {
        "type": "model" if model.is_user_model else ser.type,
        "hyperlinked": hyperlinked,
        "depth": ser.depth,
        "nested": nested,
        "hyper_rel": hyper_rel,
        "declared_fields": declared,
        "auto_user": auto_user,
    }


# ---------------------------------------------------------------------------
# web (HTML pages) info
# ---------------------------------------------------------------------------


def _field_label(f) -> str:
    if getattr(f, "verbose_name", ""):
        return f.verbose_name
    return f.name.replace("_", " ").title()


_LIST_HIDDEN_KINDS = {"m2m", "file", "geo", "json", "array"}


def web_info(model: Model, cfg: Config) -> dict:
    """Class-based HTML handlers: pages, auth tokens, form fields, columns."""
    web = model.web
    if not web.enabled or model.is_user_model:
        return {"enabled": False}

    tokens: dict[str, str] = {}
    for page in WEB_PAGES:
        spec = (web.permissions or {}).get(page, web.auth)
        toks = permission_tokens(spec)
        tokens[page] = toks[0] if toks else "authenticated"

    auto_user = auto_user_field_of(model, cfg)
    owner = owner_field_of(model, cfg)

    # ---- form fields (ModelForm) ---------------------------------------------
    if web.fields:
        form_fields = list(web.fields)
    else:
        form_fields = []
        for f in model.fields:
            spec = field_registry.get_spec(f.type)
            if f.primary or f.name == "password":
                continue
            if spec is None:
                continue
            if "gis" in spec.features or f.type == "array":
                continue  # no plain-HTML widget for these by default
            form_fields.append(f.name)
        for rel in model.relations:
            if rel.type not in ("belongs_to", "one_to_one", "many_to_many"):
                continue
            # the auto user FK is set from the logged-in user unless the
            # create page is public (then a <select> is needed)
            if rel.name == auto_user and tokens["create"] != "public":
                continue
            form_fields.append(rel.name)

    # ---- list columns / detail rows ------------------------------------------
    columns: list[dict] = []
    detail: list[dict] = []
    for f in model.fields:
        spec = field_registry.get_spec(f.type) or None
        kind = "scalar"
        if f.type == "enum":
            kind = "enum"
        elif f.type == "json":
            kind = "json"
        elif f.type == "array":
            kind = "array"
        elif spec and "gis" in spec.features:
            kind = "geo"
        elif f.type in ("file", "image"):
            kind = "file"
        row = {"name": f.name, "label": _field_label(f), "kind": kind}
        if kind in ("enum", "scalar", "json", "array"):
            row["expr"] = f"obj.{f.name}"
        if kind not in _LIST_HIDDEN_KINDS:
            columns.append(row)
        detail.append(row)
    for rel in model.relations:
        if rel.type not in ("belongs_to", "one_to_one", "many_to_many"):
            continue
        kind = "m2m" if rel.type == "many_to_many" else "fk"
        row = {"name": rel.name, "label": _field_label(rel), "kind": kind}
        detail.append(row)
        if kind == "fk":
            columns.append(row)
    if model.timestamps:
        detail.append({"name": "created_at", "label": "Created At", "kind": "scalar",
                       "expr": "obj.created_at"})
        detail.append({"name": "updated_at", "label": "Updated At", "kind": "scalar",
                       "expr": "obj.updated_at"})
    columns = columns[:6]

    roles = sorted({t.split(":", 1)[1] for t in tokens.values()
                   if t.startswith("role:")})

    # ---- handler mixin bases per page --------------------------------------
    own_mixin = f"{model.name}OwnerRequiredMixin"

    def _bases(page: str) -> list[str]:
        tok = tokens[page]
        if tok == "public":
            return []
        if tok == "staff":
            return ["LoginRequiredMixin", "StaffRequiredMixin"]
        if tok.startswith("role:"):
            # the role mixin already inherits LoginRequiredMixin
            return [_camel(tok.split(":", 1)[1]) + "RequiredMixin"]
        if tok == "own" and page != "list":
            # the owner mixin already inherits LoginRequiredMixin;
            # list pages scope the queryset instead (see qs_own_filter)
            return [own_mixin]
        return ["LoginRequiredMixin"]

    mixins = {page: _bases(page) for page in WEB_PAGES}
    mixins["create"].append("SuccessMessageMixin")
    mixins["update"].append("SuccessMessageMixin")

    uses_own = tokens["list"] == "own" or any(
        tokens[p] == "own" for p in ("detail", "update", "delete"))

    return {
        "enabled": True,
        "base_path": web.base_path,
        "prefix": web.base_path.strip("/") + "/",
        "pages": tokens,
        "paginate_by": web.paginate_by,
        "form_fields": form_fields,
        "list_columns": columns,
        "detail_fields": detail,
        "mixins": mixins,
        "qs_own_filter": tokens["list"] == "own" and owner is not None,
        "qs_owner_field": owner if tokens["list"] == "own" else None,
        "form_auto_user": auto_user if tokens["create"] != "public" else None,
        "owner_field": owner if uses_own else None,
        "uses_own": uses_own,
        "soft_delete": model.soft_delete_cfg.enabled,
        "timestamps": model.timestamps,
        "roles": roles,
    }


# ---------------------------------------------------------------------------
# example API response (for the generated README)
# ---------------------------------------------------------------------------

EXAMPLE_VALUES = {
    "string": "Example text", "text": "Longer example content ...",
    "email": "ada@example.com", "slug": "example-slug",
    "url": "https://example.com", "uuid": "3f8e2f56-8b6a-4d9a-9b0c-1a2b3c4d5e6f",
    "ip": "203.0.113.7",
    "int": 42, "smallint": 42, "bigint": 42, "positive_int": 42,
    "positive_smallint": 42, "float": 4.5, "decimal": "19.99", "bool": True,
    "date": "2026-01-31", "datetime": "2026-01-31T12:00:00Z", "time": "12:00:00",
    "duration": "1 00:00:00", "json": {"key": "value"},
    "phone_number": "+15551234567", "image": "/media/posts/covers/example.png",
    "file": "/media/posts/files/example.pdf",
    "point": "SRID=4326;POINT (48.8584 2.2945)",
    "linestring": "SRID=4326;LINESTRING (1 1, 2 2)",
    "polygon": "SRID=4326;POLYGON ((0 0, 0 1, 1 1, 1 0, 0 0))",
    "multipoint": "SRID=4326;MULTIPOINT (1 1, 2 2)",
    "multilinestring": "SRID=4326;MULTILINESTRING ((1 1, 2 2))",
    "multipolygon": "SRID=4326;MULTIPOLYGON (((0 0, 0 1, 1 1, 1 0, 0 0)))",
    "geometrycollection": "SRID=4326;GEOMETRYCOLLECTION (POINT (1 1))",
    "geometry": "SRID=4326;POINT (48.8584 2.2945)",
}


def _example_field_value(f: ModelField) -> Any:
    if f.default is not None and f.type != "enum":
        return f.default
    if f.type == "enum" and f.choices:
        c = f.choices[0]
        return c.get("value") if isinstance(c, dict) else str(c)
    if f.type == "array":
        return ["a", "b"]
    if f.nullable:
        return None
    return EXAMPLE_VALUES.get(f.type, "example")


def example_response(model: Model, cfg: Config) -> str:
    """Pretty-printed example JSON of a retrieve response for the README."""
    ser = model.serializer
    auto_user = auto_user_field_of(model, cfg)
    hyperlinked = ser.type == "hyperlinked" and not model.is_user_model
    data: dict[str, Any] = {}
    if hyperlinked:
        data["url"] = f"http://localhost:8000{model.api.base_path}/1/"
    data["id"] = 1
    if model.is_user_model:
        # mirror the fixed, safe profile serializer (no password / is_staff)
        username = ("email" if cfg.auth.login_by in ("email", "email_or_username")
                    else "username")
        data[username] = EXAMPLE_VALUES.get(username, "ada@example.com")
        for f in model.fields:
            if f.name in (username, "is_active", "is_staff", "date_joined", "password",
                          "last_login"):
                continue
            data[f.name] = _example_field_value(f)
        data["date_joined"] = "2026-01-31T12:00:00Z"
        return json.dumps(data, indent=2, ensure_ascii=False)
    for f in model.fields:
        data[f.name] = _example_field_value(f)
    for rel in model.relations:
        if rel.type not in ("belongs_to", "one_to_one", "many_to_many"):
            continue
        nfields = (ser.nested or {}).get(rel.name)
        if nfields:
            target = cfg.model_by_name(rel.model)
            sub = {"id": 1}
            for nf in nfields:
                if nf in ("id", "created_at", "updated_at"):
                    sub[nf] = 1 if nf == "id" else "2026-01-31T12:00:00Z"
                    continue
                tf = next((x for x in target.fields if x.name == nf), None)
                sub[nf] = _example_field_value(tf) if tf else "example"
            data[rel.name] = [sub] if rel.type == "many_to_many" else sub
        elif hyperlinked:
            base = cfg.model_by_name(rel.model)
            url = f"http://localhost:8000{base.api.base_path}/1/"
            data[rel.name] = [url] if rel.type == "many_to_many" else url
        elif rel.type == "many_to_many":
            data[rel.name] = [1, 2]
        else:
            data[rel.name] = 1
    if model.timestamps:
        data["created_at"] = "2026-01-31T12:00:00Z"
        data["updated_at"] = "2026-01-31T12:00:00Z"
    if model.soft_delete_cfg.enabled:
        data["deleted_at"] = None
    return json.dumps(data, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# admin info
# ---------------------------------------------------------------------------


def admin_info(model: Model, cfg: Config) -> dict:
    scalar_types = {
        "string", "email", "slug", "url", "uuid", "ip", "int", "smallint",
        "bigint", "positive_int", "positive_smallint", "float", "decimal",
        "bool", "date", "datetime", "time", "enum", "phone_number",
    }
    display = [f.name for f in model.fields if f.type in scalar_types][:6]
    if model.admin.list_display:
        display = list(model.admin.list_display)
    list_filter = [f.name for f in model.fields if f.type in ("enum", "bool")]
    if model.admin.list_filter:
        list_filter = list(model.admin.list_filter)
    search = [f.name for f in model.fields if f.type in ("string", "text", "email", "slug")][:3]
    if model.admin.search_fields:
        search = list(model.admin.search_fields)
    raw_id = [r.name for r in model.relations if r.type in ("belongs_to", "one_to_one")]
    has_geo = any(f.type in field_registry.GEO_TYPES for f in model.fields)
    return {
        "list_display": display or ["id"],
        "list_filter": list_filter,
        "search_fields": search,
        "raw_id_fields": raw_id,
        "has_geo": has_geo,
    }


# ---------------------------------------------------------------------------
# full model context
# ---------------------------------------------------------------------------


def model_context(model: Model, cfg: Config) -> dict:
    ser_info = serializer_info(model, cfg)
    all_fields = ["id"]
    if ser_info["hyperlinked"]:
        all_fields.append("url")
    all_fields += [sf["name"] for sf in serializer_fields(model, cfg)]
    for n in ser_info["nested"]:
        if not n["auto_user"]:
            all_fields.append(n["write_name"])
    extra_kwargs = serializer_extra_kwargs(model, cfg)
    for k in ser_info["declared_fields"]:
        extra_kwargs.pop(k, None)
    ctx: dict[str, Any] = {
        "name": model.name,
        "app": model.app,
        "app_label": model.app,
        "snake": _snake(model.name),
        "plural_snake": _plural(_snake(model.name)),
        "plural_title": _plural(model.name),
        "table_name": model.table_name,
        "timestamps": model.timestamps,
        "soft_delete": model.soft_delete_cfg,
        "is_user_model": model.is_user_model,
        "fields": [model_field_decl(f, model, cfg) for f in model.fields],
        "relations": [relation_decl(r, cfg) for r in model.relations],
        "enums": [
            {
                "field": f.name,
                "class_name": enum_class_name(f.name),
                "choices": enum_values(f.choices),
                "max_len": max(len(v) for _, v, _ in enum_values(f.choices)),
                "default": f.default,
            }
            for f in model.fields if f.type == "enum"
        ],
        "serializer_fields": serializer_fields(model, cfg),
        "serializer_all_fields": all_fields,
        "serializer_extra_kwargs": extra_kwargs,
        "serializer": ser_info,
        "viewset": viewset_info(model, cfg),
        "admin": admin_info(model, cfg),
        "web": web_info(model, cfg),
        "api": model.api,
        "ordering": ordering_meta(model),
        "example_response": example_response(model, cfg),
        "str_field": next(
            (f.name for f in model.fields if f.type in ("string", "email", "slug")), None),
    }
    if model.is_user_model:
        ctx["username_field"] = ("email" if cfg.auth.login_by in ("email", "email_or_username")
                                 else "username")
        ctx["required_fields"] = []
        ctx["has_username"] = cfg.auth.login_by in ("username", "email_or_username")
        ctx["has_email"] = cfg.auth.login_by in ("email", "email_or_username")
        personal = [f.name for f in model.fields
                    if f.name not in ("is_active", "is_staff", "date_joined",
                                      ctx["username_field"], "password")]
        ctx["personal_fields"] = personal
        ctx["user_serializer_fields"] = (
            [ctx["username_field"]]
            + [f["name"] for f in ctx["serializer_fields"]
               if f["name"] in personal and f["kind"] != "relation"]
            + ["date_joined"]
        )
        add_fields = [f.name for f in model.fields
                      if f.name in (cfg.auth.registration.extra_fields or [])]
        ctx["signup_fields"] = add_fields
    return ctx


def ordering_meta(model: Model) -> list[str]:
    if model.api.ordering:
        return list(model.api.ordering)
    if model.timestamps:
        return ["-created_at"]
    if model.is_user_model:
        return ["id"]
    return []


# ---------------------------------------------------------------------------
# project-wide context
# ---------------------------------------------------------------------------


def collect_roles(cfg: Config) -> list[dict]:
    """All distinct role:<name> tokens across all models (API + web pages)."""
    names: list[str] = []
    for m in cfg.models:
        specs = [m.api.auth] + list(m.api.permissions.values())
        if m.web.enabled:
            specs.append(m.web.auth)
            specs += list((m.web.permissions or {}).values())
        for spec in specs:
            for token in permission_tokens(spec or ""):
                if token.startswith("role:"):
                    role = token.split(":", 1)[1]
                    if role not in names:
                        names.append(role)
    user = cfg.model_by_name(cfg.auth.user_model) if cfg.auth.enabled else None
    role_via_field = False
    if user is not None:
        role_via_field = any(f.name == "role" and f.type == "enum" for f in user.fields)
    return [
        {"name": n, "class_name": "Is" + "".join(p.capitalize() or "_" for p in n.split("_")),
         "via_field": role_via_field, "field": "role"}
        for n in sorted(names)
    ]


def collect_own_users(cfg: Config) -> bool:
    """Any model uses own permission or own_records."""
    for m in cfg.models:
        specs = [m.api.auth] + list(m.api.permissions.values())
        if m.api.own_records or any("own" in permission_tokens(s or "") for s in specs):
            return True
    return False


def apps_of(cfg: Config) -> list[str]:
    """Unique app labels in declaration order, user app first."""
    seen: list[str] = []
    if cfg.auth.enabled:
        user = cfg.model_by_name(cfg.auth.user_model)
        if user and user.app not in seen:
            seen.append(user.app)
    for m in cfg.models:
        if m.app not in seen:
            seen.append(m.app)
    seen.append("core")  # always generated (health endpoint)
    return seen


def project_context(cfg: Config) -> dict:
    user_model = cfg.model_by_name(cfg.auth.user_model) if cfg.auth.enabled else None
    models = [model_context(m, cfg) for m in cfg.models]
    web_apps: list[str] = []
    for m in models:
        if m["web"]["enabled"] and m["app"] not in web_apps:
            web_apps.append(m["app"])
    return {
        "project": cfg.project,
        "database": cfg.database,
        "api": cfg.api,
        "cors": cfg.cors,
        "auth": cfg.auth,
        "email": cfg.email,
        "background_jobs": cfg.background_jobs,
        "user_model": user_model.name if user_model else "",
        "user_app": user_model.app if user_model else "",
        "user_label": user_model.app if user_model else "",
        "uses_gis": cfg.uses_gis,
        "uses_phone": cfg.uses_phone,
        "uses_postgres": cfg.uses_postgres,
        "uses_pillow": cfg.uses_pillow,
        "uses_web": cfg.uses_web,
        "web_apps": web_apps,
        "models": models,
        "model_apps": apps_of(cfg),
        "api_apps": [
            app for app in apps_of(cfg)
            if app != "core" and any(m.api.enabled for m in cfg.models if m.app == app)
        ],
        "roles": collect_roles(cfg),
        "uses_own": collect_own_users(cfg),
        "has_model_throttles": any(m.api.throttle for m in cfg.models),
        "db_engine": db_engine(cfg),
    }


def db_engine(cfg: Config) -> str:
    if cfg.database.engine == "postgresql":
        return ("django.contrib.gis.db.backends.postgis" if cfg.uses_gis
                else "django.db.backends.postgresql")
    return ("django.contrib.gis.db.backends.spatialite" if cfg.uses_gis
            else "django.db.backends.sqlite3")
