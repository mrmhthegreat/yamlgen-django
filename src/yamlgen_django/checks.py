"""Checks that keep a config from producing a project that cannot start.

``loader.py`` covers the shape of the YAML. This module covers what Django,
DRF, django-filter and allauth would reject later: clashing names, defaults
of the wrong type, references to fields that cannot be filtered, and so on.
Every problem is reported against its YAML path before a file is written.
"""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import re
import uuid
import zoneinfo
from typing import Any

from . import fields as field_registry
from .errors import Diagnostics
from .naming import is_identifier, plural, snake
from .schema import Config, Model, ModelField, Relation

FORWARD = ("belongs_to", "one_to_one", "many_to_many")
FK_TYPES = ("belongs_to", "one_to_one")

# labels of installed third-party / Django apps; an app label must be unique
RESERVED_APP_LABELS = {
    "auth", "admin", "contenttypes", "sessions", "sites", "messages",
    "staticfiles", "gis", "postgres", "account", "socialaccount", "headless",
    "allauth", "rest_framework", "django_filters", "phonenumber_field",
    "corsheaders", "core", "migrations", "token_blacklist", "django_celery_beat",
}
# names every Django model already uses
RESERVED_FIELD_NAMES = {
    "pk", "objects", "all_objects", "check", "clean", "clean_fields", "delete",
    "full_clean", "save", "save_base", "refresh_from_db", "serializable_value",
    "validate_unique", "validate_constraints", "soft_delete", "restore", "Meta",
    "from_db", "get_deferred_fields", "date_error_message",
    "get_constraints", "prepare_database_save", "unique_error_message",
    "arefresh_from_db", "asave", "adelete",
}
USER_BUILTINS = {
    "last_login", "is_superuser", "groups", "user_permissions", "is_anonymous",
    "is_authenticated", "set_password", "check_password", "has_perm", "has_perms",
    "has_module_perms", "get_username", "natural_key",
}
# class names the generated modules import next to the models
RESERVED_MODEL_NAMES = {
    "APIView", "Response", "MeAPIView", "ArrayField", "PhoneNumberField",
    "GeometryField", "AbstractBaseUser", "BaseUserManager", "PermissionsMixin",
    "ActiveManager", "AllObjectsManager", "ScopedRateThrottle", "DefaultPagination",
    "DjangoFilterBackend", "LoginRequiredMixin", "UserPassesTestMixin",
    "StaffRequiredMixin", "SuccessMessageMixin", "HttpResponseRedirect",
    "GISModelAdmin", "DjangoUserAdmin", "UniqueValidator", "SafeNestedMixin", "OwnRecord",
    "NotAuthenticated", "IntegrityError", "ProtectedError", "RestrictedError",
}

NUMERIC = {"int", "smallint", "bigint", "positive_int", "positive_smallint",
           "float", "decimal"}
TEXTUAL = {"string", "text", "slug", "email", "url"}
UNFILTERABLE = {"json", "array", "file", "image", *field_registry.GEO_TYPES}
ARRAY_ITEMS_EXCLUDED = {"array", "file", "image", "json", "phone_number",
                        *field_registry.GEO_TYPES}
_THROTTLE_RE = re.compile(r"^[1-9]\d*/(s|sec|second|m|min|minute|h|hour|d|day)$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# ---------------------------------------------------------------------------
# reverse accessor names
# ---------------------------------------------------------------------------


def assign_related_names(cfg: Config, d: Diagnostics) -> None:
    """Give every forward relation a reverse name that is unique on its target.

    A name declared by the user always wins. Otherwise the target's
    ``has_many`` / ``has_one`` entry names it, then the plural of the owning
    model (``Comment.post`` -> ``post.comments``), then
    ``<relation>_<plural>`` when one model points at the same target twice.
    """
    taken: dict[str, set[str]] = {}
    for m in cfg.models:
        names = {f.name for f in m.fields} | {r.name for r in m.relations if r.type in FORWARD}
        names |= RESERVED_FIELD_NAMES | {m.pk_name}
        if m.timestamps:
            names |= {"created_at", "updated_at"}
        if m.soft_delete_cfg.enabled:
            names.add("deleted_at")
        if m.is_user_model:
            names |= USER_BUILTINS | {"password"}
        taken[m.name] = names

    pending: list[tuple[Model, Relation]] = []
    for m in cfg.models:
        for r in m.relations:
            if r.type not in FORWARD or r.model not in taken:
                continue
            if not r.related_name:
                # a many-to-many to itself is symmetrical: there is no reverse side
                if not (r.type == "many_to_many" and r.model == m.name):
                    pending.append((m, r))
                continue
            where = f"models[{m.name}].relations[{r.name}].related_name"
            if r.related_name.endswith("+"):
                continue
            if not is_identifier(r.related_name):
                d.error(f"'{r.related_name}' is not a valid Python identifier", where)
            elif r.related_name in taken[r.model]:
                d.error(f"'{r.related_name}' is already used on model '{r.model}'", where)
            taken[r.model].add(r.related_name)

    for m, r in pending:
        siblings = [x for owner, x in pending if owner is m and x.model == r.model]
        target = cfg.model_by_name(r.model)
        declared = [x.name for x in target.relations
                    if x.type in ("has_many", "has_one") and x.model == m.name]
        one = r.type == "one_to_one"
        base = snake(m.name) if one else plural(snake(m.name))
        candidates = []
        if len(siblings) == 1:
            candidates = declared[:1] + [base]
        candidates += [f"{r.name}_{base}", f"{snake(m.name)}_{r.name}_set"]
        r.related_name = next(
            (c for c in candidates if is_identifier(c) and c not in taken[r.model]),
            f"{m.app}_{snake(m.name)}_{r.name}_set")
        taken[r.model].add(r.related_name)

    for m in cfg.models:
        for r in m.relations:
            if r.type not in ("has_many", "has_one"):
                continue
            target = cfg.model_by_name(r.model)
            reverse = [x.related_name for x in target.relations
                       if x.type in FK_TYPES and x.model == m.name] if target else []
            if reverse and r.name not in reverse:
                d.warning(f"{r.type} '{r.name}' is available as '{reverse[0]}' "
                          f"(related_name on '{r.model}')", f"models[{m.name}].relations")


# ---------------------------------------------------------------------------
# single values
# ---------------------------------------------------------------------------


def _choice_values(f: ModelField) -> list[str]:
    return [str(c.get("value")) if isinstance(c, dict) else str(c) for c in f.choices]


def _check_choices(f: ModelField, where: str, d: Diagnostics) -> None:
    for c in f.choices:
        value = c.get("value") if isinstance(c, dict) else c
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            d.error(f"enum choice {c!r} must be text or a number, or a mapping with 'value' "
                    "(YAML reads yes/no/on/off as booleans - quote them)", f"{where}.choices")
            return
    values = _choice_values(f)
    dupes = sorted({v for v in values if values.count(v) > 1})
    if dupes:
        d.error(f"duplicate enum choice: {', '.join(dupes)}", f"{where}.choices")
    if f.default is not None and str(f.default) not in values:
        d.error(f"default {f.default!r} is not one of the choices ({', '.join(values)})",
                f"{where}.default")


def _bad_default(f: ModelField) -> str | None:
    """Return what was expected when the default does not fit the type."""
    v, t = f.default, f.type.lstrip("*")
    if v is None or t in ("json", "enum"):
        return None
    if t == "array":
        return None if isinstance(v, list) else "a list"
    if t == "bool":
        return None if isinstance(v, bool) else "true or false"
    if t in field_registry.GEO_TYPES:
        return None if isinstance(v, str) else "a WKT string"
    if t in NUMERIC:
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            return "a number"
        if isinstance(v, str):
            try:
                f.default = decimal.Decimal(v)
            except decimal.InvalidOperation:
                return "a number"
            f.default = int(f.default) if f.default == int(f.default) else float(f.default)
        if t not in ("float", "decimal") and f.default != int(f.default):
            return "a whole number"
        if t.startswith("positive") and f.default < 0:
            return "a number that is 0 or more"
        return None
    if t == "duration":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return "a number of seconds"
        f.default = datetime.timedelta(seconds=v)
        return None
    if t in ("date", "datetime", "time"):
        if v == "now()":
            return None if t == "datetime" else f"a {t} (now() only works for datetime)"
        cls = {"date": datetime.date, "datetime": datetime.datetime, "time": datetime.time}[t]
        if isinstance(v, str):
            try:
                f.default = cls.fromisoformat(v)
                return None
            except ValueError:
                return f"an ISO {t}"
        if t == "datetime" and type(v) is datetime.date:
            f.default = datetime.datetime(v.year, v.month, v.day)
            return None
        if type(v) is cls:
            return None
        return f"an ISO {t}" + (' in quotes, e.g. "12:30"' if t == "time" else "")
    if t == "uuid":
        try:
            return None if v == "uuid4()" or uuid.UUID(str(v)) else "a UUID"
        except ValueError:
            return "uuid4() or a UUID"
    if not isinstance(v, str):
        return "a string (put quotes around it)"
    if f.max_length and len(v) > f.max_length:
        return f"at most {f.max_length} characters"
    return None


def _check_field(m: Model, f: ModelField, d: Diagnostics) -> None:
    where = f"models[{m.name}].fields[{f.name}]"
    spec = field_registry.get_spec(f.type)
    if spec is None:
        return
    kind = spec.yaml_type
    f.type = kind  # "*string" -> "string"; nullable is already set

    if f.name in RESERVED_FIELD_NAMES or (m.is_user_model and f.name in USER_BUILTINS):
        d.error(f"field name '{f.name}' is reserved by Django", where)
    if "__" in f.name or f.name.endswith("_") or f.name.startswith("_"):
        d.error(f"field name '{f.name}' may not contain '__' or start/end with '_'", where)
    if f.name == "id" and not f.primary:
        d.error("a field named 'id' must be the primary key (primary: true); "
                "leave it out to get an automatic one", where)
    if kind == "enum":
        _check_choices(f, where, d)
    expected = _bad_default(f)
    if expected:
        d.error(f"default {f.default!r} should be {expected}", f"{where}.default")
    if kind == "array" and f.items.lstrip("*") in ARRAY_ITEMS_EXCLUDED:
        d.error(f"arrays of '{f.items}' are not supported", f"{where}.items")
    if f.unique and kind == "json":
        d.error("a json field cannot be unique", where)

    for opt in ("max_length", "max_digits"):
        value = getattr(f, opt)
        if value is not None and value < 1:
            d.error(f"{opt} must be 1 or more", f"{where}.{opt}")
    if f.min_length is not None and f.max_length is not None and f.min_length > f.max_length:
        d.error("min_length is larger than max_length", where)
    if f.minimum is not None and f.maximum is not None and f.minimum > f.maximum:
        d.error("min is larger than max", where)
    if (f.minimum is not None or f.maximum is not None) and kind not in NUMERIC:
        d.error(f"min / max only apply to numbers, not '{kind}' "
                "(use min_length / max_length for text)", where)
    if (f.min_length is not None or f.regex) and kind not in TEXTUAL:
        d.error(f"min_length / regex only apply to text, not '{kind}'", where)
    if kind == "decimal":
        digits = 10 if f.max_digits is None else f.max_digits
        places = 2 if f.decimal_places is None else f.decimal_places
        if not 0 <= places <= digits:
            d.error("decimal_places must be between 0 and max_digits", where)
    if f.regex:
        try:
            re.compile(f.regex)
        except re.error as e:
            d.error(f"invalid regex: {e}", f"{where}.regex")
    if f.read_only and f.write_only:
        d.error("a field cannot be both read_only and write_only", where)
    if f.read_only and f.required:
        d.error("a read_only field cannot be required", where)
    if f.primary and kind not in ("int", "smallint", "bigint", "positive_int",
                                  "positive_smallint", "uuid", "string", "slug"):
        d.error(f"a '{kind}' field cannot be the primary key", where)


# ---------------------------------------------------------------------------
# per model
# ---------------------------------------------------------------------------


def _check_references(m: Model, d: Diagnostics) -> None:
    fields = {f.name: f.type for f in m.fields}
    rels = {r.name: r.type for r in m.relations}
    auto = {m.pk_name} | ({"created_at", "updated_at"} if m.timestamps else set())
    if m.soft_delete_cfg.enabled:
        auto.add("deleted_at")
    base = f"models[{m.name}]"

    def known(ref: str, where: str, *, allow_rel: tuple[str, ...]) -> bool:
        if ref in rels and rels[ref] not in allow_rel:
            d.error(f"{where} cannot use the {rels[ref]} relation '{ref}'", f"{base}.{where}")
            return False
        if ref not in fields and ref not in rels and ref not in auto:
            hint = " (needs timestamps: true)" if ref in ("created_at", "updated_at") else ""
            d.error(f"{where} references unknown field '{ref}'{hint}", f"{base}.{where}")
            return False
        return True

    if m.api.enabled:
        for ref in m.api.filters:
            if known(ref, "api.filters", allow_rel=FORWARD) and fields.get(ref) in UNFILTERABLE:
                d.error(f"api.filters: '{fields[ref]}' field '{ref}' cannot be filtered",
                        f"{base}.api.filters")
        for ref in m.api.search_fields:
            if known(ref, "api.search_fields", allow_rel=()) \
                    and fields.get(ref) in {"array", *field_registry.GEO_TYPES}:
                d.error(f"api.search_fields: '{fields[ref]}' field '{ref}' cannot be searched",
                        f"{base}.api.search_fields")
        for ref in m.api.ordering:
            name = ref.removeprefix("-")
            if known(name, "api.ordering", allow_rel=FK_TYPES) \
                    and fields.get(name) in field_registry.GEO_TYPES:
                d.error(f"api.ordering: cannot order by '{fields[name]}' field '{name}'",
                        f"{base}.api.ordering")
        if m.api.page_size is not None and m.api.page_size < 1:
            d.error("page_size must be 1 or more", f"{base}.api.page_size")
        if m.api.throttle and not _THROTTLE_RE.match(m.api.throttle):
            d.error(f"throttle '{m.api.throttle}' must look like '1000/day' "
                    "(second | minute | hour | day)", f"{base}.api.throttle")
    if m.admin.enabled:
        for ref in m.admin.list_display:
            known(ref, "admin.list_display", allow_rel=FK_TYPES)
        for ref in m.admin.list_filter:
            known(ref, "admin.list_filter", allow_rel=FORWARD)
        for ref in m.admin.search_fields:
            known(ref, "admin.search_fields", allow_rel=())
    if m.web.enabled:
        for ref in m.web.fields:
            if ref in auto - set(fields):
                d.error(f"web.fields: '{ref}' is set automatically and cannot be edited",
                        f"{base}.web.fields")
            else:
                known(ref, "web.fields", allow_rel=FORWARD)
        if m.web.paginate_by < 1:
            d.error("paginate_by must be 1 or more", f"{base}.web.paginate_by")


def _check_model(m: Model, cfg: Config, d: Diagnostics) -> None:
    where = f"models[{m.name}]"
    for f in m.fields:
        _check_field(m, f, d)

    generated = set()
    if m.timestamps:
        generated |= {"created_at", "updated_at"}
    if m.soft_delete_cfg.enabled:
        generated.add("deleted_at")
    names = {f.name for f in m.fields}
    for name in sorted(generated & (names | {r.name for r in m.relations})):
        d.error(f"'{name}' is generated by timestamps / soft_delete; remove the field", where)
    for r in m.relations:
        if r.type in FK_TYPES and f"{r.name}_id" in names:
            d.error(f"field '{r.name}_id' clashes with the column of relation '{r.name}'", where)
        if "__" in r.name or r.name.endswith("_") or r.name.startswith("_") \
                or r.name in RESERVED_FIELD_NAMES:
            d.error(f"relation name '{r.name}' is not allowed by Django", where)
        if r.type in FK_TYPES and r.on_delete == "SET_DEFAULT":
            d.error(f"relation '{r.name}': SET_DEFAULT needs a default, which relations do not "
                    "have; use SET_NULL with nullable: true", where)
    if m.serializer.type == "hyperlinked" and "url" in names and not m.is_user_model:
        d.error("a hyperlinked serializer adds its own 'url' field; rename the model field",
                where)
    if m.name in RESERVED_MODEL_NAMES:
        d.error(f"model name '{m.name}' clashes with a class the generated code imports", where)
    if m.app in RESERVED_APP_LABELS:
        d.error(f"app label '{m.app}' is already used by the generated project; set 'app:' "
                f"to something else (e.g. {plural(m.app)})", f"{where}.app")
    if m.table_name and not _TABLE_RE.match(m.table_name):
        d.error(f"table_name '{m.table_name}' may only contain letters, digits and '_'",
                f"{where}.table_name")

    required_rels = [r.name for r in m.relations if r.type in FK_TYPES and not r.nullable
                     and r.name not in m.serializer.nested and r.model != cfg.auth.user_model]
    if m.serializer.depth and not m.is_user_model and required_rels \
            and m.serializer.type == "model":
        d.warning(f"serializer.depth makes relations read-only, so {', '.join(required_rels)} "
                  "cannot be set through the API; use serializer.nested for writable relations",
                  f"{where}.serializer.depth")
    _check_references(m, d)


# ---------------------------------------------------------------------------
# project-wide
# ---------------------------------------------------------------------------


def _check_project(cfg: Config, d: Diagnostics) -> None:
    parts = re.split(r"[\\/]", cfg.project.dir)
    if not cfg.project.dir or parts[0] == "" or ".." in parts or ":" in parts[0]:
        d.error(f"project.dir '{cfg.project.dir}' must be a relative path inside the output "
                "directory", "project.dir")
    zones = [("project.time_zone", cfg.project.time_zone)]
    if cfg.background_jobs.enabled:
        zones.append(("background_jobs.timezone", cfg.background_jobs.timezone))
    for where, zone in zones:
        try:
            zoneinfo.ZoneInfo(zone)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
            if zone != "UTC":  # Windows without tzdata still knows UTC
                d.error(f"unknown time zone '{zone}' (use a name such as Asia/Karachi)", where)
    if not re.fullmatch(r"[A-Za-z]{2,3}([-_][A-Za-z0-9]+)*", cfg.project.language_code):
        d.error(f"invalid language_code '{cfg.project.language_code}'", "project.language_code")

    sections: list[tuple[str, Any]] = [
        ("project", cfg.project), ("database", cfg.database), ("cors", cfg.cors),
        ("email", cfg.email), ("background_jobs", cfg.background_jobs)]
    sections += [(f"auth.social.{p.name}", p) for p in cfg.auth.social_providers]
    for path, section in sections:
        for fld in dataclasses.fields(section):
            if fld.name.endswith("_env") and not _ENV_RE.match(getattr(section, fld.name)):
                d.error(f"'{getattr(section, fld.name)}' is not a valid environment variable "
                        "name", f"{path}.{fld.name}")

    pag, thr = cfg.api.pagination, cfg.api.throttling
    if pag.page_size < 1 or pag.max_page_size < 1:
        d.error("page sizes must be 1 or more", "api.pagination")
    if pag.page_size_query_param and not _ENV_RE.match(pag.page_size_query_param):
        d.error("page_size_query_param must be a simple name", "api.pagination")
    for name in ("anon", "user"):
        if thr.enabled and not _THROTTLE_RE.match(getattr(thr, name)):
            d.error(f"'{getattr(thr, name)}' must look like '100/day' "
                    "(second | minute | hour | day)", f"api.throttling.{name}")


def _check_auth(cfg: Config, d: Diagnostics) -> None:
    auth = cfg.auth
    if not auth.enabled:
        return
    user = cfg.model_by_name(auth.user_model)
    if auth.jwt.access_token_minutes < 1 or auth.jwt.refresh_token_days < 1:
        d.error("token lifetimes must be 1 or more", "auth.jwt")
    if auth.password_validation.min_length < 1:
        d.error("min_length must be 1 or more", "auth.password_validation.min_length")
    if user is None:
        return
    fields = {f.name: f for f in user.fields}
    blocked = {"role", "is_staff", "is_active", "is_superuser", "date_joined",
               "password", "groups", "user_permissions"}
    for name in auth.registration.extra_fields:
        where = "auth.registration.extra_fields"
        if name in blocked:
            d.error(f"'{name}' may not be chosen by the person signing up", where)
        elif name not in fields:
            d.error(f"'{name}' is not a field of {user.name}", where)
        elif name not in ("email", "username") and fields[name].type in UNFILTERABLE:
            d.error(f"'{fields[name].type}' field '{name}' cannot be part of signup", where)


def _check_background_jobs(cfg: Config, d: Diagnostics) -> None:
    if not cfg.background_jobs.enabled:
        return
    for t in cfg.background_jobs.tasks:
        if t.app != "core" and (t.app in RESERVED_APP_LABELS or not is_identifier(t.app)
                                or not t.app.islower()):
            d.error(f"task app '{t.app}' is not a usable app label",
                    f"background_jobs.tasks[{t.name}].app")


def run_checks(cfg: Config, d: Diagnostics) -> None:
    _check_project(cfg, d)
    _check_auth(cfg, d)
    for m in cfg.models:
        _check_model(m, cfg, d)
    _check_background_jobs(cfg, d)

    # URL names and template files are keyed by the snake_case model name
    seen: dict[str, str] = {}
    for m in cfg.models:
        key = snake(m.name)
        if key in seen and seen[key] != m.name:
            d.error(f"model names '{seen[key]}' and '{m.name}' both become '{key}'",
                    f"models[{m.name}]")
        seen[key] = m.name
