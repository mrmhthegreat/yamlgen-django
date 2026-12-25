"""Build template contexts from the validated config.

Everything the templates need is precomputed here so the .py.j2 templates
stay declarative and the output is deterministic.
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any

from . import fields as field_registry
from .naming import camel as _camel, plural as _plural, snake as _snake
from .pyfmt import py
from .schema import Config, Model, ModelField, Relation

def enum_class_name(field_name: str, model: Model | None = None,
                    cfg: Config | None = None) -> str:
    """``status`` -> ``StatusChoices``.

    Two models of one app may both have a ``status`` enum; their classes live
    in the same models.py, so those get the model name as a prefix.
    """
    base = _camel(field_name) + "Choices"
    if model is None or cfg is None:
        return base
    same = [m for m in cfg.models if m.app == model.app
            for f in m.fields if f.type == "enum" and _camel(f.name) + "Choices" == base]
    names = {m.name for m in cfg.models}
    return f"{model.name}{base}" if len(same) > 1 or base in names else base


def enum_values(choices: list) -> list[tuple[str, str, str]]:
    """-> [(CONST_NAME, value, label)]"""
    out: list[tuple[str, str, str]] = []
    used: set[str] = set()
    for c in choices:
        if isinstance(c, dict):
            value = str(c.get("value"))
            label = str(c.get("label") or value.replace("_", " ").capitalize())
        else:
            value = str(c)
            label = value.replace("_", " ").capitalize()
        const = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").upper()
        if not const or not const.isascii() or const[0].isdigit() or const in used:
            const = f"V{len(out)}"
        used.add(const)
        out.append((const, value, label))
    return out


# ---------------------------------------------------------------------------
# model field declaration
# ---------------------------------------------------------------------------


ARRAY_BASE_FIELDS = {
    "int": "models.IntegerField()", "smallint": "models.SmallIntegerField()",
    "bigint": "models.BigIntegerField()", "positive_int": "models.PositiveIntegerField()",
    "positive_smallint": "models.PositiveSmallIntegerField()",
    "float": "models.FloatField()", "bool": "models.BooleanField()",
    "decimal": "models.DecimalField(max_digits=10, decimal_places=2)",
    "text": "models.TextField()", "uuid": "models.UUIDField()", "date": "models.DateField()",
    "datetime": "models.DateTimeField()", "time": "models.TimeField()",
    "duration": "models.DurationField()", "ip": "models.GenericIPAddressField()",
    "email": "models.EmailField()", "url": "models.URLField()",
}


def _default_expr(field: ModelField, model: Model) -> str:
    """Python expression for ``default=``; mutable values become callables."""
    if isinstance(field.default, (dict, list)):
        if not field.default:
            return type(field.default).__name__  # default=dict / default=list
        return f"default_{_snake(model.name)}_{field.name}"
    return py(field.default)


def default_functions(model: Model) -> list[dict]:
    """Module-level factories for non-empty json / array defaults."""
    return [{"name": _default_expr(f, model), "value": py(f.default)}
            for f in model.fields if isinstance(f.default, (dict, list)) and f.default]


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

    # an integer "id" primary key is numbered by the database, like Django's own
    if field.primary and field.name == "id" and field.default is None \
            and spec.yaml_type in ("int", "smallint", "bigint", "positive_int",
                                   "positive_smallint"):
        cls = {"smallint": "SmallAutoField", "positive_smallint": "SmallAutoField",
               "bigint": "BigAutoField"}.get(spec.yaml_type, "AutoField")
        return {
            "name": field.name, "field": field, "spec": spec, "module": "models",
            "class": cls, "cls_ref": f"models.{cls}",
            "kwargs": [("primary_key", "True")], "is_gis": False,
        }

    kwargs: list[tuple[str, str]] = []

    def _has(key: str) -> bool:
        return any(k == key for k, _ in kwargs)

    if spec.yaml_type == "enum":
        choices = enum_values(field.choices)
        max_len = max(1, *(len(v) for _, v, _ in choices))
        kwargs.append(("choices", f"{enum_class_name(field.name, model, cfg)}.choices"))
        kwargs.append(("max_length", str(max_len)))
        if field.default is not None:
            kwargs.append(("default", py(str(field.default))))
    elif spec.yaml_type == "array":
        item_spec = field_registry.get_spec(field.items)
        base = ARRAY_BASE_FIELDS.get(item_spec.yaml_type, "models.CharField(max_length=255)")
        kwargs.append(("base_field", base))
        if field.nullable:
            kwargs.append(("null", "True"))
        kwargs.append(("blank", "True"))
    else:
        if spec.needs_max_length:
            kwargs.append(("max_length", str(field.max_length or spec.defaults.get("max_length", 255))))
        if spec.yaml_type == "decimal":
            kwargs.append(("max_digits", str(10 if field.max_digits is None else field.max_digits)))
            kwargs.append(("decimal_places", str(2 if field.decimal_places is None else field.decimal_places)))

    if "gis" in spec.features and field.srid != 4326:
        kwargs.append(("srid", str(field.srid)))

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
        kwargs.append(("default", _default_expr(field, model)))
    if field.help_text:
        kwargs.append(("help_text", py(field.help_text)))
    if field.verbose_name:
        kwargs.append(("verbose_name", py(field.verbose_name)))
    if field.primary:
        kwargs = [("primary_key", "True")] + [k for k in kwargs if k[0] != "unique"]
        if spec.yaml_type == "uuid" and field.default is None:
            kwargs += [("default", "uuid.uuid4"), ("editable", "False")]

    validators: list[str] = []
    if spec.yaml_type == "text" and field.max_length is not None:
        kwargs.append(("max_length", str(field.max_length)))
        validators.append(f"validators.MaxLengthValidator({field.max_length})")
    if field.min_length is not None:
        validators.append(f"validators.MinLengthValidator({field.min_length})")
    if field.minimum is not None:
        validators.append(f"validators.MinValueValidator({py(field.minimum)})")
    if field.maximum is not None:
        validators.append(f"validators.MaxValueValidator({py(field.maximum)})")
    if field.regex:
        validators.append(f"validators.RegexValidator(regex={py(field.regex)})")
    if validators:
        kwargs.append(("validators", "[" + ", ".join(validators) + "]"))

    # an optional phone is stored as ""; a unique one must stay required, since
    # two empty strings would collide
    if spec.yaml_type == "phone_number" and not field.nullable and not field.unique:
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
    if rel.related_name:  # resolved by checks.assign_related_names
        kwargs.append(("related_name", py(rel.related_name)))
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


def _explicit_kwargs(f: ModelField, model: Model) -> str:
    """Arguments DRF would have derived had the field not been declared by hand."""
    phone = f.type == "phone_number"
    optional = f.nullable or f.default is not None or (phone and not f.unique)
    kwargs = []
    if f.read_only:
        return "read_only=True"
    if f.write_only:
        kwargs.append("write_only=True")
    required = (not optional) if f.required is None else f.required
    if not required:
        kwargs.append("required=False")
    if f.nullable:
        kwargs.append("allow_null=True")
    if phone and optional:
        kwargs.append("allow_blank=True")
    if f.unique:
        kwargs.append(f"validators=[UniqueValidator(queryset={model.name}.objects.all())]")
    return ", ".join(kwargs)


def serializer_fields(model: Model, cfg: Config) -> list[dict]:
    out = []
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
            entry["explicit"] = f"PhoneNumberField({_explicit_kwargs(f, model)})"
            entry["kind"] = "phone"
        elif "gis" in spec.features:
            entry["explicit"] = f"GeometryField({_explicit_kwargs(f, model)})"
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
        if f.type == "phone_number" or f.type in field_registry.GEO_TYPES:
            continue  # declared explicitly, see _explicit_kwargs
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

_TOKEN_ALIASES = {"allow_any": "public", "is_authenticated": "authenticated",
                  "admin": "staff"}


def permission_tokens(spec: str) -> list[str]:
    return [_TOKEN_ALIASES.get(t, t) for t in re.split(r"[,\s]+", spec or "") if t]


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
            if tok == "public":
                exprs.append("permissions.AllowAny")
            elif tok == "authenticated":
                exprs.append("permissions.IsAuthenticated")
            elif tok == "staff":
                exprs.append("permissions.IsAdminUser")
            elif tok == "own":
                imports.add("OwnRecord")
                exprs.append("OwnRecord")
            elif tok.startswith("role:"):
                cls = role_map[tok.split(":", 1)[1]]
                imports.add(cls)
                exprs.append(cls)
            else:
                exprs.append("permissions.IsAuthenticated")
        return exprs or ["permissions.AllowAny"]

    api = model.api
    flat = convert(permission_tokens(api.auth) or ["public"])
    per_action = None
    table = per_action_permissions(model)
    if table is not None:
        per_action = {action: convert(tokens) for action, tokens in table.items()}
        # undoing a delete needs the same rights as deleting
        per_action["restore"] = per_action["destroy"]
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

    list_tokens = permission_tokens(api.permissions.get("list", api.auth))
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
    rel_types = {r.name for r in model.relations
                 if r.type in ("belongs_to", "one_to_one", "many_to_many")}
    for ref in api.filters:
        if ref in field_types:
            filters_fields[ref] = FILTER_LOOKUPS.get(field_types[ref], ["exact"])
        elif ref in rel_types:
            filters_fields[ref] = ["exact"]
        elif ref in ("created_at", "updated_at", "deleted_at"):
            filters_fields[ref] = ["exact", "year", "month", "gte", "lte"]
        elif ref == model.pk_name:
            filters_fields[ref] = ["exact"]

    # "-created_at" sorts by default; ?ordering= is matched on the bare name
    ordering_fields = list(dict.fromkeys(o.removeprefix("-") for o in api.ordering))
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
        "auto_user_nullable": any(r.name == auto_user_field and r.nullable
                                  for r in model.relations),
        "public_create": permission_tokens(api.permissions.get("create", api.auth))
                         in (["public"], []),
        "own_list": uses_own and "own" in list_tokens and not api.own_records,
        "filters_fields": filters_fields,
        "search_fields": list(api.search_fields),
        "ordering_fields": ordering_fields,
        "qs_related": qs_related,
        "owner_field": owner_field,
        "uses_own": uses_own,
        "per_action": perm["per_action"],
        "perm_imports": perm["imports"],
        "flat_perms": perm["flat"],
        "page_size": api.page_size,
        "throttle_scope": _snake(model.name) if api.throttle else "",
        "has_restore": (model.soft_delete_cfg.enabled and model.soft_delete_cfg.include_restore
                        and not model.is_user_model),
        "has_filters": bool(filters_fields),
        "has_search": bool(api.search_fields),
        "has_ordering": bool(ordering_fields),
    }


VALID_ACTIONS = ("list", "retrieve", "create", "update", "partial_update", "destroy")
WEB_PAGES = ("list", "detail", "create", "update", "delete")


# ---------------------------------------------------------------------------
# serializer info (type / nested sub-serializers / hyperlinks)
# ---------------------------------------------------------------------------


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
                "nullable": rel.nullable and rel.type != "many_to_many",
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
        "depth": 0 if model.is_user_model else ser.depth,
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


def web_role_mixin(role: str) -> str:
    name = _camel(role)
    # "StaffRequiredMixin" is the built-in staff check
    return f"Role{name}RequiredMixin" if name == "Staff" else f"{name}RequiredMixin"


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
            if f.name == "password" or f.read_only:
                continue
            if f.primary and (f.name == "id" or f.type == "uuid"):
                continue  # assigned automatically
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
            return ["StaffRequiredMixin"]
        if tok.startswith("role:"):
            # the role mixin already inherits LoginRequiredMixin
            return [web_role_mixin(tok.split(":", 1)[1])]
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
        "pk_converter": {"uuid": "uuid", "string": "str", "slug": "slug"}.get(
            model.pk_field.type if model.pk_field else "", "int"),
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
    if f.default is not None and f.default not in ("now()", "uuid4()") and f.type != "enum":
        return f.default
    if f.type == "enum" and f.choices:
        c = f.choices[0]
        return c.get("value") if isinstance(c, dict) else str(c)
    if f.type == "array":
        return ["a", "b"]
    if f.nullable:
        return None
    return EXAMPLE_VALUES.get(f.type, "example")


def _example_pk(model: Model) -> Any:
    pk = model.pk_field
    return 1 if pk is None or pk.name == "id" and pk.type != "uuid" \
        else EXAMPLE_VALUES.get(pk.type, 1)


def _json_default(value: Any) -> str:
    if isinstance(value, datetime.timedelta):
        return str(value)
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def example_response(model: Model, cfg: Config) -> str:
    """Pretty-printed example JSON of a retrieve response for the README."""
    ser = model.serializer
    hyperlinked = ser.type == "hyperlinked" and not model.is_user_model
    data: dict[str, Any] = {}
    if hyperlinked:
        data["url"] = f"http://localhost:8000{model.api.base_path}/1/"
    data[model.pk_name] = _example_pk(model)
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
        return json.dumps(data, indent=2, ensure_ascii=False, default=_json_default)
    for f in model.fields:
        if not f.write_only and not f.primary:
            data[f.name] = _example_field_value(f)
    for rel in model.relations:
        if rel.type not in ("belongs_to", "one_to_one", "many_to_many"):
            continue
        nfields = (ser.nested or {}).get(rel.name)
        if nfields:
            target = cfg.model_by_name(rel.model)
            sub = {}
            for nf in nfields:
                if nf == target.pk_name:
                    sub[nf] = _example_pk(target)
                    continue
                if nf in ("created_at", "updated_at"):
                    sub[nf] = "2026-01-31T12:00:00Z"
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
    return json.dumps(data, indent=2, ensure_ascii=False, default=_json_default)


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
        "enabled": model.admin.enabled,
        "list_display": display or [model.pk_name],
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
    all_fields = [model.pk_name]
    if ser_info["hyperlinked"]:
        all_fields.append("url")
    all_fields += [sf["name"] for sf in serializer_fields(model, cfg)
                   if sf["name"] not in all_fields]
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
                "class_name": enum_class_name(f.name, model, cfg),
                "choices": enum_values(f.choices),
                "max_len": max(len(v) for _, v, _ in enum_values(f.choices)),
                "default": f.default,
            }
            for f in model.fields if f.type == "enum"
        ],
        "default_functions": default_functions(model),
        "pk_name": model.pk_name,
        # soft-deleted rows still occupy their unique values
        "unique_fields": [f.name for f in model.fields if f.unique and not f.primary],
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
        # what createsuperuser asks for next to the login name and password
        ctx["required_fields"] = [
            f.name for f in model.fields
            if not f.nullable and f.default is None
            and f.name not in (ctx["username_field"], "password", "date_joined")
            and (f.unique or f.type in ("int", "smallint", "bigint", "positive_int",
                                        "positive_smallint", "float", "decimal", "date",
                                        "datetime", "time", "duration", "uuid"))
            and not f.primary
        ] + [r.name for r in model.relations
             if r.type in ("belongs_to", "one_to_one") and not r.nullable]
        personal = [f.name for f in model.fields
                    if f.name not in ("is_active", "is_staff", "date_joined",
                                      ctx["username_field"], "password") and not f.primary]
        ctx["admin_relations"] = [r.name for r in model.relations
                                  if r.type in ("belongs_to", "one_to_one", "many_to_many")]
        ctx["personal_fields"] = personal
        ctx["user_serializer_fields"] = (
            [model.pk_name, ctx["username_field"]]
            + [f["name"] for f in ctx["serializer_fields"]
               if f["name"] in personal and f["kind"] != "relation"]
            + ["date_joined"]
        )
        # `role` drives permissions, so users may see it but never change it
        ctx["user_read_only_fields"] = [ctx["username_field"], "date_joined"] + [
            f.name for f in model.fields
            if f.name in personal and (f.name == "role" or f.read_only)
        ]
        ctx["user_extra_kwargs"] = {
            f.name: {"write_only": True} for f in model.fields
            if f.name in personal and f.write_only
            and f.type != "phone_number" and f.type not in field_registry.GEO_TYPES
        }
        add_fields = [f.name for f in model.fields
                      if f.name in (cfg.auth.registration.extra_fields or [])]
        ctx["signup_fields"] = add_fields
    return ctx


def ordering_meta(model: Model) -> list[str]:
    if model.api.ordering:
        return list(model.api.ordering)
    if model.timestamps:
        return ["-created_at"]
    return ["pk"]  # pagination needs a stable order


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
        {"name": n, "class_name": "Is" + _camel(n),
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
    if cfg.background_jobs.enabled:  # an app may exist only for its tasks
        for t in cfg.background_jobs.tasks:
            if t.app not in seen and t.app != "core":
                seen.append(t.app)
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
        "user_has_email": bool(user_model and any(
            f.name == "email" for f in user_model.fields)),
        "uses_depth": any(m["serializer"]["depth"] for m in models),
        # allauth asks for these itself; everything else needs a signup form
        "signup_extra_fields": [
            f for f in cfg.auth.registration.extra_fields if f not in ("email", "username")
        ] if cfg.auth.enabled else [],
        "queues": sorted({"celery", *(j.queue for j in cfg.background_jobs.jobs)}),
    }


def db_engine(cfg: Config) -> str:
    if cfg.database.engine == "postgresql":
        return ("django.contrib.gis.db.backends.postgis" if cfg.uses_gis
                else "django.db.backends.postgresql")
    return ("django.contrib.gis.db.backends.spatialite" if cfg.uses_gis
            else "django.db.backends.sqlite3")
