"""Typed dataclasses for the ``m.yaml`` config (Django edition).

One dataclass per YAML section, mirroring the Go generator's ``pkg/modules``.
Defaults are applied here; validation happens in ``loader.py``.
Field names map 1:1 to the YAML keys (snake_case).
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from typing import Any, Optional

# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------


@dataclass
class Project:
    name: str = ""                       # [C] python-valid project name
    dir: str = "backend"                 # [O] output directory
    python_version: str = "3.12"
    description: str = ""
    secret_key_env: str = "DJANGO_SECRET_KEY"
    debug_env: str = "DJANGO_DEBUG"
    allowed_hosts_env: str = "DJANGO_ALLOWED_HOSTS"
    time_zone: str = "UTC"
    language_code: str = "en-us"


# ---------------------------------------------------------------------------
# database
# ---------------------------------------------------------------------------


@dataclass
class Database:
    engine: str = "postgresql"           # postgresql | sqlite
    name_env: str = "POSTGRES_DB"
    user_env: str = "POSTGRES_USER"
    password_env: str = "POSTGRES_PASSWORD"
    host_env: str = "POSTGRES_HOST"
    port_env: str = "POSTGRES_PORT"
    sqlite_path_env: str = "SQLITE_PATH"
    conn_max_age: int = 60
    ssl_require: bool = False
    # auto (set by loader when geo fields are used with sqlite)
    spatialite_library: str = "mod_spatialite.so"


# ---------------------------------------------------------------------------
# api (global REST defaults)
# ---------------------------------------------------------------------------


@dataclass
class PaginationConfig:
    enabled: bool = True
    page_size: int = 20
    page_size_query_param: str = "page_size"
    max_page_size: int = 200


@dataclass
class ThrottlingConfig:
    enabled: bool = False
    anon: str = "100/day"
    user: str = "1000/day"


@dataclass
class Api:
    pagination: PaginationConfig = dc_field(default_factory=PaginationConfig)
    throttling: ThrottlingConfig = dc_field(default_factory=ThrottlingConfig)


# ---------------------------------------------------------------------------
# cors
# ---------------------------------------------------------------------------


@dataclass
class Cors:
    enabled: bool = False
    allow_origins_env: str = "CORS_ALLOWED_ORIGINS"
    allow_all: bool = False


# ---------------------------------------------------------------------------
# auth (django-allauth headless + SimpleJWT)
# ---------------------------------------------------------------------------


@dataclass
class PasswordValidation:
    min_length: int = 8
    require_uppercase: bool = True
    require_lowercase: bool = True
    require_number: bool = True
    require_special: bool = False


@dataclass
class RegistrationConfig:
    enabled: bool = True
    extra_fields: list[str] = dc_field(default_factory=list)


@dataclass
class JwtConfig:
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    rotate_refresh: bool = True
    blacklist: bool = True


@dataclass
class SocialProvider:
    name: str = ""                        # google | github | facebook | ...
    enabled: bool = True
    client_id_env: str = ""
    secret_env: str = ""


@dataclass
class Auth:
    enabled: bool = False
    user_model: str = "User"              # [C when enabled] must match a model
    login_by: str = "email"               # email | username | email_or_username
    registration: RegistrationConfig = dc_field(default_factory=RegistrationConfig)
    email_verification: str = "mandatory"  # mandatory | optional | none
    password_validation: PasswordValidation = dc_field(default_factory=PasswordValidation)
    groups: list[str] = dc_field(default_factory=list)
    jwt: JwtConfig = dc_field(default_factory=JwtConfig)
    social_providers: list[SocialProvider] = dc_field(default_factory=list)


# ---------------------------------------------------------------------------
# email
# ---------------------------------------------------------------------------


@dataclass
class Email:
    enabled: bool = False
    host_env: str = "EMAIL_HOST"
    port_env: str = "EMAIL_PORT"
    user_env: str = "EMAIL_USER"
    password_env: str = "EMAIL_PASSWORD"
    use_tls: bool = True
    from_email: str = "webmaster@localhost"


# ---------------------------------------------------------------------------
# background_jobs (Celery + beat)
# ---------------------------------------------------------------------------


@dataclass
class TaskDef:
    name: str = ""                        # snake_case function name
    app: str = "core"                     # apps.<app>.tasks.<name>
    description: str = ""


@dataclass
class JobDef:
    name: str = ""                        # beat entry name
    task: str = ""                        # dotted path apps.<app>.tasks.<fn>
    schedule: str = ""                    # 5-field cron expression
    interval: int = 0                     # alternative: run every N seconds
    queue: str = "celery"
    enabled: bool = True
    expires: int = 0


@dataclass
class BackgroundJobs:
    enabled: bool = False
    broker_url_env: str = "CELERY_BROKER_URL"
    result_backend_env: str = "CELERY_RESULT_BACKEND"
    timezone: str = ""                    # default: project.time_zone
    schedule_store: str = "static"        # static | database
    tasks: list[TaskDef] = dc_field(default_factory=list)
    jobs: list[JobDef] = dc_field(default_factory=list)


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


@dataclass
class ModelField:
    name: str = ""
    type: str = ""                        # string | int | enum | phone_number | point | ...
    # common options
    nullable: bool = False                # null=True, blank=True
    unique: bool = False
    index: bool = False
    default: Any = None                   # python literal
    primary: bool = False
    help_text: str = ""
    verbose_name: str = ""
    # validation
    max_length: Optional[int] = None
    min_length: Optional[int] = None
    minimum: Optional[float] = None       # min numeric value
    maximum: Optional[float] = None       # max numeric value
    regex: str = ""
    # type-specific
    choices: list = dc_field(default_factory=list)       # enum values
    max_digits: Optional[int] = None                      # decimal
    decimal_places: Optional[int] = None                  # decimal
    items: str = "string"                # array item type
    upload_to: str = ""                   # file/image
    srid: int = 4326                      # geo spatial reference id
    # serializer control
    read_only: bool = False
    write_only: bool = False
    required: Optional[bool] = None

    # resolved by loader
    is_nullable_ptr: bool = False         # came from "*type" syntax


@dataclass
class Relation:
    name: str = ""
    type: str = ""                        # belongs_to | has_many | has_one | many_to_many | one_to_one
    model: str = ""
    on_delete: str = "CASCADE"            # CASCADE | PROTECT | SET_NULL | SET_DEFAULT | DO_NOTHING | RESTRICT
    related_name: str = ""                # default: model_snake_case + "s" (or model name for m2m)
    nullable: bool = False


@dataclass
class SoftDelete:
    enabled: bool = True
    include_restore: bool = True


@dataclass
class AdminConfig:
    enabled: bool = True
    list_display: list[str] = dc_field(default_factory=list)   # auto when empty
    list_filter: list[str] = dc_field(default_factory=list)
    search_fields: list[str] = dc_field(default_factory=list)


@dataclass
class SerializerConfig:
    """How the DRF serializer for this model is generated."""
    type: str = "model"                   # model | hyperlinked
    depth: int = 0                        # Meta.depth (nested READ of relations)
    nested: dict[str, list[str]] = dc_field(default_factory=dict)
    # relation name -> target-model fields shown in the nested (sub) serializer
    # e.g. {author: [id, name]}  ->  "author": {"id": 1, "name": "Ada"}
    # plus a writable "author_id" primary-key field on the parent serializer


@dataclass
class ApiConfig:
    enabled: bool = True
    base_path: str = ""                   # default: /api/<model_plural>
    auth: str = "authenticated"           # public | authenticated | staff | role:<name> | <list>
    permissions: dict[str, str] = dc_field(default_factory=dict)  # per-action overrides
    own_records: bool = False             # scope retrieve/update/destroy (+list) to owner
    filters: list[str] = dc_field(default_factory=list)
    search_fields: list[str] = dc_field(default_factory=list)
    ordering: list[str] = dc_field(default_factory=list)
    pagination: bool = True
    page_size: Optional[int] = None
    throttle: str = ""                    # e.g. "1000/day" for this model


@dataclass
class WebConfig:
    """Simple server-rendered HTML CRUD pages (class-based handlers)."""
    enabled: bool = False
    base_path: str = ""                   # default: /<plural-kebab> (no trailing slash)
    auth: str = "authenticated"           # public | authenticated | staff | role:<name> | own
    permissions: dict[str, str] = dc_field(default_factory=dict)
    # per-page overrides: {list, detail, create, update, delete}
    paginate_by: int = 20                 # ListView page size
    fields: list[str] = dc_field(default_factory=list)  # form fields; auto when empty


@dataclass
class Model:
    name: str = ""                        # [C] PascalCase model name
    app: str = ""                         # app label; default: snake_case(name)
    table_name: str = ""                  # Meta db_table
    timestamps: bool = False
    soft_delete: Any = False              # bool | SoftDelete dict
    fields: list[ModelField] = dc_field(default_factory=list)
    relations: list[Relation] = dc_field(default_factory=list)
    api: ApiConfig = dc_field(default_factory=ApiConfig)
    admin: AdminConfig = dc_field(default_factory=AdminConfig)
    serializer: SerializerConfig = dc_field(default_factory=SerializerConfig)
    web: WebConfig = dc_field(default_factory=WebConfig)

    # resolved by loader
    soft_delete_cfg: SoftDelete = dc_field(default_factory=SoftDelete)
    is_user_model: bool = False

    @property
    def pk_field(self) -> Optional[ModelField]:
        return next((f for f in self.fields if f.primary), None)

    @property
    def pk_name(self) -> str:
        """Primary key column: the ``primary: true`` field or Django's ``id``."""
        return self.pk_field.name if self.pk_field else "id"


# ---------------------------------------------------------------------------
# root
# ---------------------------------------------------------------------------


@dataclass
class Config:
    project: Project = dc_field(default_factory=Project)
    database: Database = dc_field(default_factory=Database)
    api: Api = dc_field(default_factory=Api)
    cors: Cors = dc_field(default_factory=Cors)
    auth: Auth = dc_field(default_factory=Auth)
    email: Email = dc_field(default_factory=Email)
    background_jobs: BackgroundJobs = dc_field(default_factory=BackgroundJobs)
    models: list[Model] = dc_field(default_factory=list)

    # cross-cutting analysis (filled by loader)
    raw: dict[str, Any] = dc_field(default_factory=dict)

    # derived feature flags
    uses_gis: bool = False
    uses_phone: bool = False
    uses_postgres: bool = False
    uses_pillow: bool = False
    uses_web: bool = False

    def model_by_name(self, name: str) -> Optional[Model]:
        for m in self.models:
            if m.name == name:
                return m
        return None
