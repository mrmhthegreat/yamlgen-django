"""Load, coerce and validate ``m.yaml`` - port of the Go ``pkg/config`` loader.

Pipeline: YAML -> raw dict -> typed dataclasses (apply defaults, coerce)
-> auto-injection (user model fields, relation defaults)
-> per-module validation -> cross-module dependency checks.

Hard errors abort generation; warnings are reported but generation proceeds.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from . import fields as field_registry
from .errors import ConfigError, Diagnostics
from .schema import (
    AdminConfig, Api, ApiConfig, Auth, BackgroundJobs, Config, Cors,
    Database, Email, JobDef, JwtConfig, Model, ModelField, PasswordValidation,
    PaginationConfig, Project, RegistrationConfig, Relation, SerializerConfig,
    SocialProvider, SoftDelete, TaskDef, ThrottlingConfig, WebConfig,
)

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
MODEL_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")
CRON_FIELD_RE = re.compile(r"^(\*|\d+|\*/\d+|[\d,\-]+(/[1-9]\d*)?)$")

KNOWN_SOCIAL_PROVIDERS = {
    "google", "github", "facebook", "apple", "microsoft", "discord",
    "linkedin", "linkedin_oauth2", "twitter", "x", "gitlab", "amazon",
    "bitbucket", "keycloak", "okta", "auth0", "openid_connect",
}

ON_DELETE_VALUES = {"CASCADE", "PROTECT", "SET_NULL", "SET_DEFAULT", "DO_NOTHING", "RESTRICT"}

VALID_ACTIONS = {"list", "retrieve", "create", "update", "partial_update", "destroy"}
WEB_ACTIONS = {"list", "detail", "create", "update", "delete"}

# first path segments the web front may never shadow (Django's own URLs)
RESERVED_WEB_PREFIXES = {"api", "admin", "accounts", "login", "logout",
                         "static", "media", "healthcheck"}

SERIALIZER_TYPES = {"model", "hyperlinked"}


def _snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _plural(word: str) -> str:
    if word.endswith("s") or word.endswith("x") or word.endswith("ch") or word.endswith("sh"):
        return word + "es"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


# ---------------------------------------------------------------------------
# generic mapping helpers
# ---------------------------------------------------------------------------


def _apply(obj: Any, data: dict, path: str, d: Diagnostics, *,
           known: dict[str, Any] | None = None,
           exclude: set[str] | None = None) -> None:
    """Copy matching keys from a raw dict onto a dataclass instance.

    ``exclude`` lists keys handled by the caller (nested structures with
    their own loaders) so they are not blindly assigned here.
    """
    if not isinstance(data, dict):
        d.error(f"expected a mapping, got {type(data).__name__}", path)
        return
    exclude = exclude or set()
    for key, value in data.items():
        if key in exclude:
            continue
        attr = key.replace("-", "_")
        if not hasattr(obj, attr):
            hint = ""
            if known:
                close = [k for k in known if k.startswith(attr[:3])]
                if close:
                    hint = f" (did you mean: {', '.join(close)}?)"
            d.warning(f"unknown option '{key}' ignored{hint}", path)
            continue
        current = getattr(obj, attr)
        try:
            setattr(obj, attr, _coerce_value(current, value, f"{path}.{key}", d))
        except ConfigError as e:
            d.error(str(e), f"{path}.{key}")


def _coerce_value(current: Any, value: Any, path: str, d: Diagnostics) -> Any:
    if isinstance(current, bool) or current is None and isinstance(value, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"expected true/false, got {value!r}")
        return value
    if isinstance(current, int) and not isinstance(current, bool):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ConfigError(f"expected an integer, got {value!r}")
    if isinstance(current, str):
        if not isinstance(value, str):
            raise ConfigError(f"expected a string, got {value!r}")
        return value
    if isinstance(current, list):
        if isinstance(value, list):
            return list(value)  # copy: never alias the raw YAML list
        return [value]
    return value


# ---------------------------------------------------------------------------
# sub-structures
# ---------------------------------------------------------------------------


def _load_field(raw: dict, idx: int, path: str, d: Diagnostics) -> ModelField:
    f = ModelField()
    if not isinstance(raw, dict):
        d.error(f"field #{idx} must be a mapping", path)
        return f
    # min/max aliases are accepted from the Go heritage (schema uses minimum/maximum)
    raw = dict(raw)
    min_alias = raw.pop("min", None)
    max_alias = raw.pop("max", None)
    _apply(f, raw, path, d, known={"name", "type", "nullable", "unique", "index",
                                   "default", "primary", "help_text", "verbose_name",
                                   "max_length", "min_length", "min", "max", "regex",
                                   "choices", "max_digits", "decimal_places", "items",
                                   "upload_to", "srid", "read_only", "write_only",
                                   "required", "blank"})
    if min_alias is not None:
        f.minimum = min_alias
    if max_alias is not None:
        f.maximum = max_alias

    if not f.name:
        d.error("field is missing 'name'", path)
    elif not IDENT_RE.match(f.name):
        d.error(f"field name '{f.name}' is not a valid Python identifier", path)

    if not f.type:
        d.error(f"field '{f.name or '?'}' is missing 'type'", path)
    else:
        base = f.type[1:] if f.type.startswith("*") else f.type
        spec = field_registry.get_spec(f.type)
        if spec is None:
            known = ", ".join(field_registry.known_types())
            d.error(f"unknown field type '{f.type}' (known: {known})", f"{path}.type")
        else:
            if base != f.type:
                f.is_nullable_ptr = True
                f.nullable = True
            if spec.yaml_type == "enum" and not f.choices:
                d.error(f"enum field '{f.name}' requires 'choices' (list of values or value/label maps)", path)
            if spec.yaml_type == "array":
                if field_registry.get_spec(f.items) is None:
                    d.error(f"array field '{f.name}' has unknown item type '{f.items}'", f"{path}.items")
    return f


def _load_relation(raw: dict, idx: int, path: str, d: Diagnostics) -> Relation:
    r = Relation()
    if not isinstance(raw, dict):
        d.error(f"relation #{idx} must be a mapping", path)
        return r
    _apply(r, raw, path, d, known={"name", "type", "model", "on_delete", "related_name", "nullable"})
    if not r.name:
        d.error("relation is missing 'name'", path)
    if not r.type:
        d.error(f"relation '{r.name or '?'}' is missing 'type'", path)
    elif r.type not in ("belongs_to", "has_many", "has_one", "many_to_many", "one_to_one"):
        d.error(
            f"relation '{r.name}': unknown type '{r.type}' "
            "(expected belongs_to | has_many | has_one | many_to_many | one_to_one)",
            path,
        )
    if not r.model:
        d.error(f"relation '{r.name or '?'}' is missing 'model'", path)
    if r.on_delete not in ON_DELETE_VALUES:
        d.error(
            f"relation '{r.name or '?'}': invalid on_delete '{r.on_delete}' "
            f"(expected {' | '.join(sorted(ON_DELETE_VALUES))})", path,
        )
    if r.type in ("belongs_to", "one_to_one") and r.on_delete == "SET_NULL" and not r.nullable:
        d.error(f"relation '{r.name}': on_delete SET_NULL requires nullable: true", path)
    return r


def _load_model(raw: dict, path: str, d: Diagnostics) -> Model:
    m = Model()
    # soft_delete accepts bool or {enabled, include_restore}; handled manually below
    raw = dict(raw)
    soft_delete_raw = raw.pop("soft_delete", False)
    _apply(m, raw, path, d,
           exclude={"fields", "relations", "api", "admin", "serializer", "web"},
           known={"name", "app", "table_name", "timestamps", "soft_delete",
                  "fields", "relations", "api", "admin", "serializer", "web"})
    if not m.name:
        d.error("model is missing 'name'", path)
        return m
    if not MODEL_RE.match(m.name):
        d.error(f"model name '{m.name}' must be PascalCase (e.g. BlogPost)", path)
    if not m.app:
        m.app = _snake(m.name)
    elif not m.app.isidentifier() or not m.app.islower():
        d.error(f"app '{m.app}' must be a lowercase snake_case identifier", f"{path}.app")

    # fields - snapshot BEFORE _apply may alias m.fields to the raw list
    raw_fields = list(raw.get("fields") or []) if isinstance(raw.get("fields"), list) else None
    if raw_fields is None:
        raw_fields = []
        if raw.get("fields") is not None:
            d.error("'fields' must be a list", f"{path}.fields")
    for i, rf in enumerate(raw_fields):
        m.fields.append(_load_field(rf, i, f"{path}.fields[{i}]", d))
    if not m.fields:
        d.error(f"model '{m.name}' has no fields", path)

    # relations - snapshot for the same aliasing reason
    raw_rels = list(raw.get("relations") or []) if isinstance(raw.get("relations"), list) else None
    if raw_rels is None:
        raw_rels = []
        if raw.get("relations") is not None:
            d.error("'relations' must be a list", f"{path}.relations")
    for i, rr in enumerate(raw_rels):
        m.relations.append(_load_relation(rr, i, f"{path}.relations[{i}]", d))

    # soft delete: bool or {enabled, include_restore}
    if isinstance(soft_delete_raw, dict):
        cfg = SoftDelete()
        _apply(cfg, soft_delete_raw, f"{path}.soft_delete", d,
               known={"enabled", "include_restore"})
        m.soft_delete_cfg = cfg
    elif soft_delete_raw is True:
        m.soft_delete_cfg = SoftDelete(enabled=True, include_restore=True)
    else:
        m.soft_delete_cfg = SoftDelete(enabled=False)

    # api
    raw_api = raw.get("api")
    if raw_api is not None:
        api = ApiConfig()
        _apply(api, raw_api, f"{path}.api", d,
               known={"enabled", "base_path", "auth", "permissions", "own_records",
                      "filters", "search_fields", "ordering", "pagination",
                      "page_size", "throttle"})
        for action, perm in list(api.permissions.items()):
            if action not in VALID_ACTIONS:
                d.error(
                    f"permissions: unknown action '{action}' "
                    f"(expected {' | '.join(sorted(VALID_ACTIONS))})", f"{path}.api.permissions",
                )
        m.api = api

    # admin
    raw_admin = raw.get("admin")
    if raw_admin is not None:
        admin = AdminConfig()
        _apply(admin, raw_admin, f"{path}.admin", d,
               known={"enabled", "list_display", "list_filter", "search_fields"})
        m.admin = admin

    # serializer
    raw_ser = raw.get("serializer")
    if raw_ser is not None:
        ser = SerializerConfig()
        if not isinstance(raw_ser, dict):
            d.error("'serializer' must be a mapping (type, depth, nested)",
                    f"{path}.serializer")
        else:
            raw_ser = dict(raw_ser)
            nested_raw = raw_ser.pop("nested", None)
            _apply(ser, raw_ser, f"{path}.serializer", d,
                   known={"type", "depth", "nested"})
            if nested_raw is not None:
                if not isinstance(nested_raw, dict):
                    d.error("serializer.nested must be a mapping of relation: [field, ...]",
                            f"{path}.serializer.nested")
                else:
                    ser.nested = {}
                    for k, v in nested_raw.items():
                        if isinstance(v, list) and all(isinstance(x, str) for x in v) and v:
                            ser.nested[k] = list(v)
                        else:
                            d.error(
                                f"serializer.nested.{k} must be a non-empty list of field "
                                f"names on the target model",
                                f"{path}.serializer.nested.{k}",
                            )
        m.serializer = ser

    # web (HTML pages, class-based handlers)
    raw_web = raw.get("web")
    if raw_web is not None:
        web = WebConfig()
        if not isinstance(raw_web, dict):
            d.error("'web' must be a mapping (enabled, base_path, auth, permissions, ...)",
                    f"{path}.web")
        else:
            raw_web = dict(raw_web)
            _apply(web, raw_web, f"{path}.web", d,
                   known={"enabled", "base_path", "auth", "permissions", "paginate_by",
                          "fields"})
            perms = {}
            for action, spec in (web.permissions or {}).items():
                if action not in WEB_ACTIONS:
                    d.error(
                        f"web.permissions: unknown page '{action}' "
                        f"(expected {' | '.join(sorted(WEB_ACTIONS))})",
                        f"{path}.web.permissions",
                    )
                    continue
                perms[action] = str(spec)
            web.permissions = perms
        m.web = web

    return m


# ---------------------------------------------------------------------------
# user-model auto-injection (port of Go ensureModelFields)
# ---------------------------------------------------------------------------


def _inject_user_fields(cfg: Config, d: Diagnostics) -> None:
    user = cfg.model_by_name(cfg.auth.user_model)
    if user is None:
        return
    user.is_user_model = True

    have = {f.name for f in user.fields}
    login_by = cfg.auth.login_by

    def _ensure(name: str, type_: str, **kw) -> None:
        if name not in have:
            f = ModelField(name=name, type=type_, **kw)
            user.fields.append(f)
            have.add(name)
            d.warning(f"user model: auto-injected '{name}' ({type_}) for auth", "auth")

    if login_by in ("email", "email_or_username"):
        _ensure("email", "email", unique=True, max_length=254)
    if login_by in ("username", "email_or_username"):
        _ensure("username", "string", unique=True, max_length=150)
    _ensure("is_active", "bool", default=True)
    _ensure("is_staff", "bool", default=False)
    _ensure("date_joined", "datetime")

    # force unique + index on the USERNAME_FIELD
    username_field = "email" if login_by in ("email", "email_or_username") else "username"
    for f in user.fields:
        if f.name == username_field:
            f.unique = True
            f.index = True
            f.nullable = False


# ---------------------------------------------------------------------------
# feature analysis
# ---------------------------------------------------------------------------


def _analyze_features(cfg: Config, d: Diagnostics) -> None:
    for m in cfg.models:
        if m.web.enabled and not m.is_user_model:
            cfg.uses_web = True
        for f in m.fields:
            spec = field_registry.get_spec(f.type)
            if spec is None:
                continue
            if "gis" in spec.features:
                cfg.uses_gis = True
                if cfg.database.engine not in ("postgresql", "sqlite"):
                    d.error(
                        f"model '{m.name}' field '{f.name}': geo fields require "
                        "database.engine postgresql (PostGIS) or sqlite (SpatiaLite)",
                        f"models[{m.name}].fields[{f.name}]",
                    )
            if "phone" in spec.features:
                cfg.uses_phone = True
            if "postgres" in spec.features:
                cfg.uses_postgres = True
                if cfg.database.engine != "postgresql":
                    d.error(
                        f"model '{m.name}' field '{f.name}': array fields are "
                        "PostgreSQL-only; use database.engine postgresql or a json field",
                        f"models[{m.name}].fields[{f.name}]",
                    )
            if "pillow" in spec.features:
                cfg.uses_pillow = True


# ---------------------------------------------------------------------------
# cross-module validation (port of the Go dependency matrix)
# ---------------------------------------------------------------------------


def _resolve_roles(cfg: Config) -> tuple[set[str], str | None]:
    """Roles available for role:<name> permissions."""
    user = cfg.model_by_name(cfg.auth.user_model) if cfg.auth.enabled else None
    role_field = None
    if user is not None:
        for f in user.fields:
            if f.name == "role" and f.type == "enum" and f.choices:
                role_field = f
                break
    if role_field is not None:
        values = set()
        for c in role_field.choices:
            if isinstance(c, dict):
                values.add(str(c.get("value")))
            else:
                values.add(str(c))
        return values, "user.role field"
    return set(cfg.auth.groups), "auth.groups"


def _validate_auth(cfg: Config, d: Diagnostics) -> None:
    if not cfg.auth.enabled:
        if cfg.cors.enabled or cfg.auth.social_providers:
            pass
        return

    if not cfg.models:
        d.error("auth.enabled requires at least one model (the user model)", "auth")
        return
    user = cfg.model_by_name(cfg.auth.user_model)
    if user is None:
        d.error(
            f"auth.user_model '{cfg.auth.user_model}' does not match any model "
            f"(models: {', '.join(m.name for m in cfg.models)})", "auth.user_model",
        )
        return

    if cfg.auth.login_by not in ("email", "username", "email_or_username"):
        d.error(
            f"auth.login_by '{cfg.auth.login_by}' invalid "
            "(expected email | username | email_or_username)", "auth.login_by",
        )
    if cfg.auth.email_verification not in ("mandatory", "optional", "none"):
        d.error(
            f"auth.email_verification '{cfg.auth.email_verification}' invalid "
            "(expected mandatory | optional | none)", "auth.email_verification",
        )
    if cfg.auth.email_verification != "none" and not cfg.email.enabled:
        d.warning(
            "auth.email_verification needs email delivery; enable the email module "
            "or emails will only print to the console (dev backend)",
            "auth.email_verification",
        )

    for p in cfg.auth.social_providers:
        if p.name not in KNOWN_SOCIAL_PROVIDERS:
            d.error(
                f"social provider '{p.name}' is not in the curated list "
                f"(known: {', '.join(sorted(KNOWN_SOCIAL_PROVIDERS))})", "auth.social",
            )
        if not p.client_id_env:
            p.client_id_env = f"{p.name.upper().replace('OAUTH2', '')}_CLIENT_ID"
            d.warning(f"social provider '{p.name}': client_id_env defaulted to {p.client_id_env}",
                      "auth.social")
        if not p.secret_env:
            p.secret_env = f"{p.name.upper().replace('OAUTH2', '')}_SECRET"
            d.warning(f"social provider '{p.name}': secret_env defaulted to {p.secret_env}",
                      "auth.social")

    if cfg.auth.jwt.blacklist and not cfg.auth.jwt.rotate_refresh:
        d.warning("jwt.blacklist only matters together with rotate_refresh", "auth.jwt")


def _validate_models(cfg: Config, d: Diagnostics) -> None:
    seen_names: set[str] = set()
    seen_paths: dict[str, str] = {}
    seen_web_paths: dict[str, str] = {}

    for m in cfg.models:
        mpath = f"models[{m.name}]"

        if m.name in seen_names:
            d.error(f"duplicate model name '{m.name}'", mpath)
        seen_names.add(m.name)

        # field names unique, primary count
        fseen: set[str] = set()
        primaries = 0
        for f in m.fields:
            if f.name in fseen:
                d.error(f"duplicate field '{f.name}'", f"{mpath}.fields")
            fseen.add(f.name)
            if f.primary:
                primaries += 1
            if f.type == "file" and f.type == "image":
                pass
            if f.nullable and f.primary:
                d.error(f"field '{f.name}' cannot be both primary and nullable", f"{mpath}.fields")
        if primaries > 1:
            d.error(f"model '{m.name}' has {primaries} primary fields (max 1)", f"{mpath}.fields")

        # relations
        rseen: set[str] = set()
        for r in m.relations:
            if r.name in fseen or r.name in rseen:
                d.error(f"duplicate field/relation name '{r.name}'", f"{mpath}.relations")
            rseen.add(r.name)
            target = cfg.model_by_name(r.model)
            if target is None:
                d.error(f"relation '{r.name}' references unknown model '{r.model}'",
                        f"{mpath}.relations")
                continue
            if r.type == "has_many":
                reverse = any(
                    rr.type in ("belongs_to", "one_to_one") and rr.model == m.name
                    for rr in target.relations
                )
                if not reverse:
                    d.warning(
                        f"has_many '{r.name}': target model '{target.name}' declares no "
                        f"belongs_to/one_to_one back to '{m.name}'; "
                        "the reverse relation will not exist",
                        f"{mpath}.relations",
                    )
            if r.type == "belongs_to" and target.is_user_model and not r.related_name:
                r.related_name = _plural(_snake(m.name))  # e.g. posts
            if r.type in ("belongs_to", "one_to_one"):
                if r.on_delete == "SET_NULL" and not r.nullable:
                    d.error(f"relation '{r.name}': SET_NULL requires nullable: true",
                            f"{mpath}.relations")

        # does this model connect to the user model (needed for 'own')
        user_model_name = cfg.auth.user_model if cfg.auth.enabled else None
        has_user_fk = user_model_name is not None and (
            m.name == user_model_name
            or any(
                rr.type in ("belongs_to", "one_to_one") and rr.model == user_model_name
                for rr in m.relations
            )
        )
        role_values, role_source = _resolve_roles(cfg)

        # api base path uniqueness
        if m.api.enabled:
            if not m.api.base_path:
                m.api.base_path = "/api/" + _plural(_snake(m.name)).replace("_", "-")
            if not m.api.base_path.startswith("/"):
                d.error(f"api.base_path '{m.api.base_path}' must start with '/'", f"{mpath}.api")
            if m.api.base_path in seen_paths:
                d.error(
                    f"api.base_path '{m.api.base_path}' already used by model "
                    f"'{seen_paths[m.api.base_path]}'", f"{mpath}.api",
                )
            seen_paths[m.api.base_path] = m.name

            # filters / search / ordering reference real fields or relations
            known = fseen | rseen
            for ref in m.api.filters:
                if ref not in known:
                    d.error(f"api.filters references unknown field '{ref}'", f"{mpath}.api.filters")
            for ref in m.api.search_fields:
                if ref not in known:
                    d.error(f"api.search_fields references unknown field '{ref}'",
                            f"{mpath}.api.search_fields")
            for ref in m.api.ordering:
                base = ref.lstrip("-")
                if base not in known and base not in ("created_at", "updated_at"):
                    d.error(f"api.ordering references unknown field '{ref}'",
                            f"{mpath}.api.ordering")

            # own_records needs a belongs_to to the user model
            if m.api.own_records and not has_user_fk:
                d.error(
                    "api.own_records requires auth.enabled and either the model IS the "
                    f"user model or has a belongs_to relation to '{user_model_name}'",
                    f"{mpath}.api",
                )

            # permissions / roles
            perms = dict(m.api.permissions)
            perms.setdefault("default", m.api.auth)
            for action, spec in perms.items():
                for token in re.split(r"[,\s]+", spec):
                    if not token:
                        continue
                    if token in ("public", "allow_any"):
                        continue
                    if token in ("authenticated", "is_authenticated"):
                        continue
                    if token in ("staff", "admin"):
                        continue
                    if token == "own":
                        if not has_user_fk:
                            d.error(
                                f"permissions.{action}: 'own' requires the model to be the "
                                "user model or have a belongs_to relation to it "
                                "(or set api.own_records: true)", f"{mpath}.api.permissions",
                            )
                        continue
                    if token.startswith("role:"):
                        role = token.split(":", 1)[1]
                        if role not in role_values:
                            d.error(
                                f"permissions.{action}: role '{role}' not found in {role_source} "
                                f"(available: {', '.join(sorted(role_values)) or 'none'})",
                                f"{mpath}.api.permissions",
                            )
                        continue
                    d.error(
                        f"permissions.{action}: unknown permission token '{token}' "
                        "(expected public | authenticated | staff | role:<name> | own)",
                        f"{mpath}.api.permissions",
                    )

        # admin references
        known = fseen | rseen
        for ref in m.admin.list_display:
            if ref not in known and ref not in ("id", "created_at", "updated_at"):
                d.error(f"admin.list_display references unknown field '{ref}'",
                        f"{mpath}.admin")
        for ref in m.admin.list_filter:
            if ref not in known and ref not in ("id", "created_at", "updated_at"):
                d.error(f"admin.list_filter references unknown field '{ref}'",
                        f"{mpath}.admin")
        for ref in m.admin.search_fields:
            if ref not in known:
                d.error(f"admin.search_fields references unknown field '{ref}'",
                        f"{mpath}.admin")

        # serializer -----------------------------------------------------
        ser = m.serializer
        declared = {r.name: r for r in m.relations
                    if r.type in ("belongs_to", "one_to_one", "many_to_many")}
        if m.is_user_model and (ser.type != "model" or ser.depth or ser.nested):
            d.warning(
                "serializer.* on the user model is ignored (a fixed, safe profile "
                "serializer is generated)", f"{mpath}.serializer",
            )
        if ser.type not in SERIALIZER_TYPES:
            d.error(
                f"serializer.type '{ser.type}' invalid (model | hyperlinked)",
                f"{mpath}.serializer.type",
            )
        if not 0 <= ser.depth <= 10:
            d.error("serializer.depth must be between 0 and 10",
                    f"{mpath}.serializer.depth")
        if ser.type == "hyperlinked" and not m.api.enabled and not m.is_user_model:
            d.error(
                "serializer.type hyperlinked requires api.enabled "
                "(hyperlinks need a routed detail endpoint)",
                f"{mpath}.serializer",
            )
        for rel_name, nfields in (ser.nested or {}).items():
            rel = declared.get(rel_name)
            if rel is None:
                d.error(
                    f"serializer.nested.{rel_name}: '{rel_name}' is not a "
                    "belongs_to / one_to_one / many_to_many relation of "
                    f"{m.name}", f"{mpath}.serializer.nested",
                )
                continue
            target = cfg.model_by_name(rel.model)
            if target is None:
                continue  # already reported by relation validation
            tfields = ({f.name for f in target.fields}
                       | {r.name for r in target.relations
                          if r.type in ("belongs_to", "one_to_one", "many_to_many")}
                       | {"id", "created_at", "updated_at"})
            for nf in nfields:
                if nf not in tfields:
                    d.error(
                        f"serializer.nested.{rel_name}: target model {target.name} "
                        f"has no field '{nf}'", f"{mpath}.serializer.nested.{rel_name}",
                    )
        if ser.type == "hyperlinked" and not m.is_user_model:
            for r in m.relations:
                if r.type in ("belongs_to", "one_to_one", "many_to_many"):
                    target = cfg.model_by_name(r.model)
                    if target is not None and not target.api.enabled:
                        d.error(
                            f"serializer.type hyperlinked: relation '{r.name}' target "
                            f"'{r.model}' needs api.enabled (its hyperlink view_name "
                            "would not resolve)", f"{mpath}.serializer",
                        )

        # web ------------------------------------------------------------
        if m.web.enabled:
            if m.is_user_model:
                d.error(
                    "web: enabled is not supported on the user model itself - manage "
                    "users through the Django admin or the auth API",
                    f"{mpath}.web",
                )
                m.web.enabled = False
                continue
            if not m.web.base_path:
                m.web.base_path = "/" + _plural(_snake(m.name)).replace("_", "-")
            base = m.web.base_path
            if not base.startswith("/"):
                d.error(f"web.base_path '{base}' must start with '/'", f"{mpath}.web.base_path")
                base = "/" + base.lstrip("/")
            base = "/" + base.lstrip("/").rstrip("/")
            m.web.base_path = base
            first_seg = base.strip("/").split("/")[0]
            if first_seg in RESERVED_WEB_PREFIXES:
                d.error(
                    f"web.base_path '{base}' must not start with the reserved prefix "
                    f"'{first_seg}/' (reserved: {'/'.join(sorted(RESERVED_WEB_PREFIXES))})",
                    f"{mpath}.web.base_path",
                )
            if base in seen_web_paths:
                d.error(
                    f"web.base_path '{base}' already used by model "
                    f"'{seen_web_paths[base]}'", f"{mpath}.web.base_path",
                )
            seen_web_paths[base] = m.name

            # per-page auth tokens (exactly one token per page)
            pages = {a: m.web.auth for a in WEB_ACTIONS}
            pages.update(m.web.permissions or {})
            for page, spec in pages.items():
                tokens = [t for t in re.split(r"[,\s]+", spec or "") if t]
                if len(tokens) != 1:
                    d.error(
                        f"web.permissions.{page}: exactly one token expected "
                        "(public | authenticated | staff | role:<name> | own), "
                        f"got '{spec}'", f"{mpath}.web.permissions",
                    )
                    continue
                token = tokens[0]
                if token in ("public", "allow_any", "authenticated", "is_authenticated",
                             "staff", "admin"):
                    continue
                if token == "own":
                    if page == "create":
                        d.error("web.permissions.create: 'own' is not valid for the "
                                "create page (there is no object yet)",
                                f"{mpath}.web.permissions")
                    elif not has_user_fk:
                        d.error(
                            f"web.permissions.{page}: 'own' requires the model to have "
                            "a belongs_to relation to the user model "
                            f"('{user_model_name}')", f"{mpath}.web.permissions",
                        )
                    continue
                if token.startswith("role:"):
                    role = token.split(":", 1)[1]
                    if role not in role_values:
                        d.error(
                            f"web.permissions.{page}: role '{role}' not found in "
                            f"{role_source} (available: "
                            f"{', '.join(sorted(role_values)) or 'none'})",
                            f"{mpath}.web.permissions",
                        )
                    continue
                d.error(
                    f"web.permissions.{page}: unknown token '{token}' "
                    "(expected public | authenticated | staff | role:<name> | own)",
                    f"{mpath}.web.permissions",
                )

            # web form fields reference real fields/relations
            for ref in m.web.fields:
                if ref not in fseen and ref not in rseen:
                    d.error(f"web.fields references unknown field '{ref}'",
                            f"{mpath}.web.fields")


def _validate_background_jobs(cfg: Config, d: Diagnostics) -> None:
    bj = cfg.background_jobs
    if not bj.enabled:
        return
    if not bj.timezone:
        bj.timezone = cfg.project.time_zone

    known_tasks = set()
    for t in bj.tasks:
        tpath = f"background_jobs.tasks[{t.name}]"
        if not t.name:
            d.error("task is missing 'name'", tpath)
            continue
        if not IDENT_RE.match(t.name):
            d.error(f"task name '{t.name}' must be a snake_case identifier", tpath)
        t.app = t.app or "core"
        known_tasks.add(f"apps.{t.app}.tasks.{t.name}")

    for j in bj.jobs:
        jpath = f"background_jobs.jobs[{j.name}]"
        if not j.name:
            d.error("job is missing 'name'", jpath)
        if not j.task:
            d.error(f"job '{j.name}' is missing 'task'", jpath)
        elif j.task not in known_tasks:
            d.error(
                f"job '{j.name}' references unknown task '{j.task}' "
                "(declare it under background_jobs.tasks)",
                jpath,
            )
        if j.schedule and j.interval:
            d.error(f"job '{j.name}': provide either schedule (cron) or interval, not both",
                    jpath)
        if not j.schedule and not j.interval:
            d.error(f"job '{j.name}': missing schedule (5-field cron) or interval (seconds)",
                    jpath)
        if j.schedule:
            parts = j.schedule.split()
            if len(parts) != 5:
                d.error(
                    f"job '{j.name}': cron expression must have 5 fields "
                    f"'minute hour day-of-month month day-of-week', got {len(parts)}",
                    jpath,
                )
            else:
                for i, p in enumerate(parts):
                    if not CRON_FIELD_RE.match(p):
                        d.error(f"job '{j.name}': invalid cron field '{p}' "
                                f"(position {i + 1})", jpath)
        if j.interval and j.interval < 5:
            d.warning(f"job '{j.name}': interval under 5s will hammer the broker", jpath)

    if bj.schedule_store not in ("static", "database"):
        d.error("background_jobs.schedule_store must be static | database",
                "background_jobs.schedule_store")
    if bj.schedule_store == "database" and not bj.jobs:
        d.warning("database schedule store enabled but no jobs declared", "background_jobs")


# ---------------------------------------------------------------------------
# top-level load
# ---------------------------------------------------------------------------


def load_config(text: str | None = None, *, path: str = "m.yaml") -> tuple[Config, Diagnostics]:
    """Parse and validate m.yaml. Returns (config, diagnostics).

    Raises ConfigError for I/O or YAML syntax problems; per-section problems
    are collected in diagnostics instead.
    """
    if text is None:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError("top level of m.yaml must be a mapping")

    d = Diagnostics()
    cfg = Config(raw=raw)

    for section in ("project", "database", "api", "cors", "auth", "email", "background_jobs"):
        data = raw.get(section)
        if data is not None and not isinstance(data, dict):
            d.error(f"section '{section}' must be a mapping", section)
            data = None
        if section == "project":
            _apply(cfg.project, data or {}, "project", d,
                   known={"name", "dir", "python_version", "description", "secret_key_env",
                          "debug_env", "allowed_hosts_env", "time_zone", "language_code"})
        elif section == "database":
            _apply(cfg.database, data or {}, "database", d,
                   known={"engine", "name_env", "user_env", "password_env", "host_env",
                          "port_env", "sqlite_path_env", "conn_max_age", "ssl_require",
                          "spatialite_library"})
        elif section == "api":
            api_data = data or {}
            pag = PaginationConfig()
            _apply(pag, api_data.get("pagination") or {}, "api.pagination", d,
                   known={"enabled", "page_size", "page_size_query_param", "max_page_size"})
            thr = ThrottlingConfig()
            _apply(thr, api_data.get("throttling") or {}, "api.throttling", d,
                   known={"enabled", "anon", "user"})
            cfg.api = Api(pagination=pag, throttling=thr)
        elif section == "cors":
            _apply(cfg.cors, data or {}, "cors", d,
                   known={"enabled", "allow_origins_env", "allow_all"})
        elif section == "auth":
            _apply(cfg.auth, data or {}, "auth", d,
                   exclude={"registration", "password_validation", "jwt", "social"},
                   known={"enabled", "user_model", "login_by", "registration",
                          "email_verification", "password_validation", "groups", "jwt",
                          "social"})
            reg_data = api_dict(data or {}, "registration")
            _apply(cfg.auth.registration, reg_data, "auth.registration", d,
                   known={"enabled", "extra_fields"})
            pv_data = api_dict(data or {}, "password_validation")
            _apply(cfg.auth.password_validation, pv_data, "auth.password_validation", d,
                   known={"min_length", "require_uppercase", "require_lowercase",
                          "require_number", "require_special"})
            jwt_data = api_dict(data or {}, "jwt")
            _apply(cfg.auth.jwt, jwt_data, "auth.jwt", d,
                   known={"access_token_minutes", "refresh_token_days", "rotate_refresh",
                          "blacklist"})
            social = (data or {}).get("social") or {}
            if isinstance(social, dict):
                for pname, pdata in social.items():
                    if not isinstance(pdata, dict):
                        d.error(f"social provider '{pname}' must be a mapping", "auth.social")
                        continue
                    if pdata.get("enabled") is False:
                        continue  # explicitly disabled - skip entirely
                    p = SocialProvider(name=pname)
                    _apply(p, pdata, f"auth.social.{pname}", d,
                           known={"enabled", "client_id_env", "secret_env"})
                    cfg.auth.social_providers.append(p)
            elif social:
                d.error("auth.social must be a mapping of providers", "auth.social")
        elif section == "email":
            _apply(cfg.email, data or {}, "email", d,
                   known={"enabled", "host_env", "port_env", "user_env", "password_env",
                          "use_tls", "from_email"})
        elif section == "background_jobs":
            bj = cfg.background_jobs
            _apply(bj, data or {}, "background_jobs", d,
                   exclude={"tasks", "jobs"},
                   known={"enabled", "broker_url_env", "result_backend_env", "timezone",
                          "schedule_store", "tasks", "jobs"})
            raw_tasks = (data or {}).get("tasks") or []
            if not isinstance(raw_tasks, list):
                d.error("'tasks' must be a list", "background_jobs.tasks")
                raw_tasks = []
            for t in raw_tasks:
                task = TaskDef()
                if isinstance(t, dict):
                    _apply(task, t, "background_jobs.tasks", d,
                           known={"name", "app", "description"})
                else:
                    d.error(f"task entry must be a mapping, got {type(t).__name__}",
                            "background_jobs.tasks")
                bj.tasks.append(task)
            raw_jobs = (data or {}).get("jobs") or []
            if not isinstance(raw_jobs, list):
                d.error("'jobs' must be a list", "background_jobs.jobs")
                raw_jobs = []
            for j in raw_jobs:
                job = JobDef()
                if isinstance(j, dict):
                    _apply(job, j, "background_jobs.jobs", d,
                           known={"name", "task", "schedule", "interval", "queue",
                                  "enabled", "expires"})
                else:
                    d.error(f"job entry must be a mapping, got {type(j).__name__}",
                            "background_jobs.jobs")
                bj.jobs.append(job)

    # models
    raw_models = raw.get("models")
    if raw_models is not None:
        if not isinstance(raw_models, list):
            d.error("'models' must be a list of model mappings", "models")
        else:
            for i, rm in enumerate(raw_models):
                cfg.models.append(_load_model(rm, f"models[{i}]", d))

    # project hard requirement
    if not cfg.project.name:
        d.error("project.name is required (e.g. 'myblog')", "project")
    elif not IDENT_RE.match(cfg.project.name) or not cfg.project.name.islower():
        d.error(f"project.name '{cfg.project.name}' must be a lowercase python identifier",
                "project")

    # database engine
    if cfg.database.engine not in ("postgresql", "sqlite"):
        d.error(f"database.engine '{cfg.database.engine}' invalid (postgresql | sqlite)",
                "database.engine")

    # default user model when auth on but not configured
    if cfg.auth.enabled and cfg.models and cfg.auth.user_model not in {m.name for m in cfg.models}:
        d.error(
            f"auth.user_model '{cfg.auth.user_model}' does not match any model "
            f"(models: {', '.join(m.name for m in cfg.models)})", "auth.user_model",
        )

    _inject_user_fields(cfg, d)
    _analyze_features(cfg, d)

    _validate_auth(cfg, d)
    _validate_models(cfg, d)
    _validate_background_jobs(cfg, d)

    return cfg, d


def api_dict(data: dict, key: str) -> dict:
    v = data.get(key)
    return v if isinstance(v, dict) else {}
