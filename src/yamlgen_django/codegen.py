"""GenerateAll: turn a validated Config into a complete Django project.

Layout (single project, per the Go version's ``project.dir``)::

    <dir>/manage.py, .env.example, requirements.txt, README.md, .gitignore
    <dir>/config/{__init__,settings,urls,asgi,wsgi,celery}.py
    <dir>/apps/__init__.py
    <dir>/apps/<app>/{__init__,apps,models,serializers,filters,views,urls,admin}.py
    <dir>/apps/<app>/migrations/__init__.py        (never overwritten)
    <dir>/apps/<app>/tasks.py                       (when Celery tasks exist)
    <dir>/apps/<app>/{forms,views_web,urls_web}.py  (when web pages enabled)
    <dir>/apps/<app>/templates/<app>/*.html         (web page templates)
    <dir>/apps/core/{__init__,apps,views,urls,pagination}.py
    <dir>/apps/core/{views_web,urls_web}.py + templates/core/*.html (web front)

The ``--only`` flag mirrors the Go generator's layer-only flags
(--dto-only etc.): restrict emission to one layer (models, serializers,
views, filters, admin, urls, tasks, settings, web).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .context import project_context, web_role_mixin
from .cronexpr import cron_args
from .generator import TEMPLATES_DIR, Writer, normalize_py
from .naming import camel
from .schema import Config
from . import webui

LAYERS = ("models", "serializers", "views", "filters", "admin", "urls", "tasks",
          "settings", "web")

# layer -> (path prefix, path suffix) filter for --only
_LAYER_FILTERS = {
    "models": ("apps/", "models.py"),
    "serializers": ("apps/", "serializers.py"),
    "views": ("apps/", "views.py"),
    "filters": ("apps/", "filters.py"),
    "admin": ("apps/", "admin.py"),
    "urls": ("apps/", "urls.py"),
    "tasks": ("apps/", "tasks.py"),
    "settings": ("config/", ".py"),
}


CORE_SUPPORT = {"apps/core/exceptions.py", "apps/core/validators.py",
                "apps/core/tokens.py", "apps/core/signup.py"}


@dataclass
class GenResult:
    root: Path
    written: list[Path] = dc_field(default_factory=list)
    kept: list[Path] = dc_field(default_factory=list)
    outdated: list[Path] = dc_field(default_factory=list)  # kept, but m.yaml needs new content
    log: list[str] = dc_field(default_factory=list)


_ENV = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=False, trim_blocks=True, lstrip_blocks=True,
    keep_trailing_newline=True, undefined=StrictUndefined,
)
_ENV.globals["cron_args"] = cron_args


def _pyrepr(value) -> str:
    """Python-literal rendering for template values (dicts with True/False)."""
    return repr(value)


_ENV.filters["tojson_pyd"] = _pyrepr


def _trim_api(base_path: str) -> str:
    """/api/posts -> posts (strip the api/ mount point, keep deeper prefixes)."""
    p = (base_path or "").strip("/")
    if p.startswith("api/"):
        p = p[len("api/"):]
    return p


_ENV.filters["trim_api"] = _trim_api


def _docstr(value) -> str:
    """Make user text safe inside a triple-quoted docstring."""
    text = str(value).replace("\\", "\\\\").replace('"""', "'''")
    return text + " " if text.endswith('"') else text


_ENV.filters["docstr"] = _docstr


def _render(template: str, ctx: dict) -> str:
    return _ENV.get_template(template).render(**ctx)


def build_app_contexts(cfg: Config) -> list[dict]:
    """Group model contexts by app label + compute per-app import needs."""
    pctx = project_context(cfg)
    apps: dict[str, dict] = {}
    for label in pctx["model_apps"]:
        apps[label] = {
            "app": label,
            "class_name": camel(label) + "Config",
            "models": [],
            "tasks": [t for t in cfg.background_jobs.tasks if t.app == label]
            if cfg.background_jobs.enabled else [],
        }
    for m in pctx["models"]:
        apps[m["app"]]["models"].append(m)

    for label, app in apps.items():
        ms = app["models"]
        app["any_gis"] = any(f["is_gis"] for m in ms for f in m["fields"])
        app["any_phone"] = any(f["field"].type == "phone_number" for m in ms for f in m["fields"])
        app["any_postgres"] = any(f["module"] == "postgres" for m in ms for f in m["fields"])
        app["any_soft_delete"] = any(m["soft_delete"].enabled for m in ms)
        app["any_restore"] = any(m["viewset"]["has_restore"] for m in ms)
        app["has_user_model"] = any(m["is_user_model"] for m in ms)
        app["api_models"] = [m for m in ms if m["api"].enabled]
        app["user_model_ctx"] = next((m for m in ms if m["is_user_model"]), None)
        # /api/auth/me/ needs the user serializer even when api.enabled is false
        app["serializer_models"] = [m for m in ms if m["api"].enabled or m["is_user_model"]]
        explicit = [sf for m in app["serializer_models"] for sf in m["serializer_fields"]]
        app["ser_gis"] = any(sf["kind"] == "gis" for sf in explicit)
        app["ser_phone"] = any(sf["kind"] == "phone" for sf in explicit)
        app["ser_unique"] = any("UniqueValidator" in sf["explicit"] for sf in explicit)
        app["ser_depth"] = any(m["serializer"]["depth"] for m in app["serializer_models"])
        app["admin_models"] = [m for m in ms if m["admin"]["enabled"]]
        app["admin_gis"] = any(m["admin"]["has_geo"] for m in app["admin_models"])
        app["admin_user"] = any(m["is_user_model"] for m in app["admin_models"])
        app["needs_validation_error"] = any(
            m["soft_delete"].enabled and m["unique_fields"] for m in ms)
        app["needs_not_authenticated"] = any(
            m["viewset"]["auto_user_field"] and m["viewset"]["public_create"]
            and not m["viewset"]["auto_user_nullable"] for m in app["api_models"])
        decls = [kw for m in ms for f in m["fields"] for _, kw in f["kwargs"]]
        # look at the generated code, not at user text inside quotes
        code = [re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", kw) for kw in decls]
        code += [fn["value"] for m in ms for fn in m["default_functions"]]
        app["uses_validators"] = any("validators." in c for c in code)
        app["uses_timezone"] = any(c == "timezone.now" for c in code)
        app["uses_uuid"] = any("uuid.uuid4" in c for c in code)
        app["uses_datetime"] = any("datetime." in c for c in code)
        for m in ms:
            m["rel_fields"] = [r for r in m["relations"] if not r.get("reverse_only")]
            m["has_rel_fields"] = bool(m["rel_fields"])
        # does this app import permission classes from the user app?
        app["has_restore"] = app["any_restore"]
        app["needs_perm_import"] = bool(
            any(m["viewset"]["per_action"] or m["viewset"]["uses_own"]
                for m in app["api_models"])
        )
        app["perm_imports"] = sorted({
            cls for m in app["api_models"] for cls in m["viewset"]["perm_imports"]
        })
        app["throttle_any"] = any(m["viewset"]["throttle_scope"] for m in app["api_models"])
        app["pagination_any"] = any(
            m["viewset"]["page_size"] and m["api"].pagination for m in app["api_models"])
        # ---- web (HTML pages) ----
        web_models = [m for m in ms if m["web"]["enabled"]]
        app["web_models"] = web_models
        page_tokens = [t for m in web_models for t in m["web"]["pages"].values()]
        app["web_login_any"] = any(t != "public" for t in page_tokens)
        app["web_staff_any"] = "staff" in page_tokens
        app["web_test_any"] = any(t.startswith("role:") or t == "own" for t in page_tokens)
        app["web_roles"] = [
            {"name": r, "class_name": web_role_mixin(r)}
            for r in sorted({r for m in web_models for r in m["web"]["roles"]})
        ]
        # ---- serializer cross-app model imports ----
        cross: dict[tuple[str, str], None] = {}
        for m in app["api_models"]:
            for n in m["serializer"]["nested"]:
                if n["target_app"] != label:
                    cross[(n["target_app"], n["target"])] = None
            for h in m["serializer"]["hyper_rel"]:
                if h["target_app"] != label and not h["auto_user"]:
                    cross[(h["target_app"], h["target"])] = None
        app["ser_cross_imports"] = "".join(
            f"\nfrom apps.{a}.models import {n}" for a, n in sorted(cross.keys())
        )
        app["needs_filter_backends"] = any(
            m["viewset"]["has_search"] or m["viewset"]["has_ordering"]
            for m in app["api_models"]
        )
        app["has_filters"] = any(m["viewset"]["has_filters"] for m in app["api_models"])
    return [apps[label] for label in pctx["model_apps"]]


def _layer_wanted(only: str | None, rel: str, template: str) -> bool:
    if not only:
        return True
    if only == "settings":
        # config package + env/requirements + manage.py
        if rel in CORE_SUPPORT:  # modules that settings.py points at
            return True
        return (rel.startswith("config/") and rel.endswith(".py")) or \
            rel in (".env.example", "requirements.txt") or rel == "manage.py" or \
            rel.endswith("celery.py")
    if only == "web":
        # HTML pages + handlers/forms + their URL wiring
        rel_l = rel.replace("\\", "/")
        if rel_l.startswith("apps/") and (
            rel_l.endswith(("/forms.py", "/views_web.py", "/urls_web.py"))
            or "/templates/" in rel_l
        ):
            return True
        return rel in ("config/urls.py", "config/settings.py")
    if only == "views" and rel.endswith("/permissions.py"):
        return True
    prefix, suffix = _LAYER_FILTERS.get(only, (None, None))
    if prefix is None:
        return True
    return rel.startswith(prefix) and rel.endswith(suffix)


def generate_all(cfg: Config, out_root: Path, *, only: str | None = None,
                 force: bool = False) -> GenResult:
    """Render the full project tree into out_root/<project.dir>.

    Everything is rendered in memory first: if a template fails, nothing on
    disk has changed.
    """
    if only is not None and only not in LAYERS:
        raise ValueError(f"unknown layer '{only}' (expected {' | '.join(LAYERS)})")
    pctx = project_context(cfg)
    apps = build_app_contexts(cfg)
    root = Path(out_root) / cfg.project.dir
    w = _WriterFacade(root, only, force)

    # -- project scaffolding ------------------------------------------------
    w.emit("manage.py", "manage.py.j2", pctx)
    w.emit(".gitignore", "gitignore.j2", pctx)

    # -- config package -------------------------------------------------------
    w.emit("config/__init__.py", "config/__init__.py.j2", pctx)
    w.emit("config/settings.py", "config/settings.py.j2", pctx)
    w.emit("config/urls.py", "config/urls.py.j2", pctx)
    w.emit("config/asgi.py", "config/asgi.py.j2", pctx)
    w.emit("config/wsgi.py", "config/wsgi.py.j2", pctx)
    if cfg.background_jobs.enabled:
        w.emit("config/celery.py", "config/celery.py.j2", pctx)
    w.emit(".env.example", "env.example.j2", pctx)
    w.emit("requirements.txt", "requirements.txt.j2", pctx)
    w.emit("README.md", "README.md.j2", pctx)

    # -- apps -----------------------------------------------------------------
    w.raw_write("apps/__init__.py", "")
    for app in apps:
        base = f"apps/{app['app']}"
        ctx = {**pctx, "app": app}

        w.raw_write(f"{base}/__init__.py", "")
        w.emit(f"{base}/apps.py", "app/apps.py.j2", ctx)
        w.raw_write(f"{base}/migrations/__init__.py", "")
        if app["models"]:
            w.emit(f"{base}/models.py", "app/models.py.j2", ctx)
        if app["serializer_models"]:
            w.emit(f"{base}/serializers.py", "app/serializers.py.j2", ctx)
            w.emit(f"{base}/views.py", "app/views.py.j2", ctx)
        if app["api_models"]:
            w.emit(f"{base}/urls.py", "app/urls.py.j2", ctx)
        if any(m["viewset"]["has_filters"] for m in app["api_models"]):
            w.emit(f"{base}/filters.py", "app/filters.py.j2", ctx)
        if app["admin_models"]:
            w.emit(f"{base}/admin.py", "app/admin.py.j2", ctx)
        if app["tasks"]:
            w.emit(f"{base}/tasks.py", "app/tasks.py.j2", ctx)
        if app["has_user_model"] and cfg.auth.enabled:
            w.emit(f"{base}/permissions.py", "app/permissions.py.j2", ctx)

        # -- web front: class-based HTML handlers + simple templates -------
        if app["web_models"]:
            w.emit(f"{base}/forms.py", "app/forms.py.j2", ctx)
            w.emit(f"{base}/views_web.py", "app/views_web.py.j2", ctx)
            w.emit(f"{base}/urls_web.py", "app/urls_web.py.j2", ctx)
            for m in app["web_models"]:
                for kind, content in webui.model_templates(m).items():
                    w.emit_text(
                        f"{base}/templates/{app['app']}/{m['snake']}_{kind}.html",
                        content,
                    )

    # -- core app extras -------------------------------------------------------
    core = ["views", "urls", "pagination", "exceptions", "validators"]
    if cfg.auth.enabled and cfg.auth.email_verification == "mandatory":
        core.append("tokens")
    if pctx["signup_extra_fields"] and cfg.auth.registration.enabled:
        core.append("signup")
    if pctx["uses_depth"]:
        core.append("serializers")
    for name in core:
        w.emit(f"apps/core/{name}.py", f"core/{name}.py.j2", pctx)

    # -- core web front (home / login / logout + shared base template) ---------
    if pctx["uses_web"]:
        w.emit("apps/core/views_web.py", "core/views_web.py.j2", pctx)
        w.emit("apps/core/urls_web.py", "core/urls_web.py.j2", pctx)
        w.emit_text("apps/core/templates/core/base.html", webui.base_html(pctx))
        w.emit_text("apps/core/templates/core/home.html", webui.home_html(pctx))
        w.emit_text("apps/core/templates/core/login.html", webui.login_html(pctx))

    return w.finish()


class _WriterFacade:
    """Collects rendered files, filtered by --only, and writes them at the end."""

    def __init__(self, root: Path, only: str | None, force: bool):
        self.only = only
        self.writer = Writer(root, force=force)
        self.pending: dict[str, str] = {}

    def emit(self, rel: str, template: str, ctx: dict) -> None:
        if not _layer_wanted(self.only, rel, template):
            return
        content = _render(template, ctx)
        self.pending[rel] = normalize_py(content) if rel.endswith(".py") else content

    def emit_text(self, rel: str, content: str) -> None:
        """Queue pre-rendered content (HTML templates) with layer filtering."""
        if _layer_wanted(self.only, rel, ""):
            self.pending[rel] = content

    def raw_write(self, rel: str, content: str) -> None:
        if not self.only:
            self.pending[rel] = content

    def finish(self) -> GenResult:
        for rel, content in self.pending.items():
            self.writer.write(rel, content)
        return GenResult(root=self.writer.root, written=self.writer.written,
                         kept=self.writer.skipped, outdated=self.writer.outdated,
                         log=self.writer.log)
