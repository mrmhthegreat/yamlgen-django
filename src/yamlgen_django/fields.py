"""Field-type registry: YAML ``type:`` -> Django model field + serializer.

This is the Django equivalent of the Go generator's coercion registry.
Each entry knows:

* ``model_field``    - the Django model field class name
* ``module``         - where it lives (``models`` / ``gis`` / ``phonenumber``)
* ``features``       - which generator features the type requires
                       (``gis``, ``phone``, ``postgres``, ``pillow``)
* ``serializer``     - explicit DRF serializer field to use (optional;
                       when empty, ModelSerializer derives it from the model)
* ``defaults``       - constructor kwargs always applied
* ``options``        - YAML options this field type accepts
* ``needs_max_length`` - whether an implicit max_length default is applied
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field


@dataclass(frozen=True)
class FieldSpec:
    yaml_type: str
    model_field: str
    module: str = "models"  # models | gis | phonenumber | postgres
    features: frozenset[str] = frozenset()
    serializer: str = ""  # "" -> derive from model automatically
    serializer_module: str = ""  # import path for explicit serializer fields
    defaults: dict = dc_field(default_factory=dict)
    needs_max_length: bool = False
    description: str = ""


GEO_TYPES = {
    "point": "PointField",
    "linestring": "LineStringField",
    "polygon": "PolygonField",
    "multipoint": "MultiPointField",
    "multilinestring": "MultiLineStringField",
    "multipolygon": "MultiPolygonField",
    "geometrycollection": "GeometryCollectionField",
    "geometry": "GeometryField",
}

REGISTRY: dict[str, FieldSpec] = {}


def _register(spec: FieldSpec) -> None:
    REGISTRY[spec.yaml_type] = spec


# -- text-ish ---------------------------------------------------------------
_register(FieldSpec("string", "CharField", needs_max_length=True,
                     defaults={"max_length": 255}, description="short text"))
_register(FieldSpec("text", "TextField", description="long text, no max length"))
_register(FieldSpec("slug", "SlugField", needs_max_length=True,
                    defaults={"max_length": 255}, description="URL slug [a-z0-9-]"))
_register(FieldSpec("email", "EmailField", needs_max_length=True,
                    defaults={"max_length": 254}, description="email address"))
_register(FieldSpec("url", "URLField", needs_max_length=True,
                    defaults={"max_length": 200}, description="URL"))
_register(FieldSpec("uuid", "UUIDField", description="UUID v4 key"))
_register(FieldSpec("ip", "GenericIPAddressField",
                    description="IPv4/IPv6 address"))

# -- numbers ---------------------------------------------------------------
_register(FieldSpec("int", "IntegerField", description="32-bit integer"))
_register(FieldSpec("smallint", "SmallIntegerField", description="16-bit integer"))
_register(FieldSpec("bigint", "BigIntegerField", description="64-bit integer"))
_register(FieldSpec("positive_int", "PositiveIntegerField", description="integer >= 0"))
_register(FieldSpec("positive_smallint", "PositiveSmallIntegerField", description="small int >= 0"))
_register(FieldSpec("float", "FloatField", description="double precision float"))
_register(FieldSpec("decimal", "DecimalField",
                    defaults={"max_digits": 10, "decimal_places": 2},
                    description="exact decimal (max_digits/decimal_places)"))
_register(FieldSpec("bool", "BooleanField", description="true/false"))

# -- date & time -----------------------------------------------------------
_register(FieldSpec("date", "DateField", description="YYYY-MM-DD"))
_register(FieldSpec("datetime", "DateTimeField", description="ISO-8601 timestamp (UTC)"))
_register(FieldSpec("time", "TimeField", description="HH:MM:SS"))
_register(FieldSpec("duration", "DurationField", description="timedelta seconds"))

# -- structured ------------------------------------------------------------
_register(FieldSpec("json", "JSONField", description="arbitrary JSON object/array"))
_register(FieldSpec("enum", "CharField", needs_max_length=True,
                    description="TextChoices enum - requires `choices:`"))

# -- third-party (the "Django makes it easy" extras) -----------------------
_register(FieldSpec(
    "phone_number", "PhoneNumberField", module="phonenumber",
    features=frozenset({"phone"}),
    serializer="PhoneNumberField",
    serializer_module="phonenumber_field.serializerfields",
    description="E.164 phone number via django-phonenumber-field",
))

# -- geo (GeoDjango via django.contrib.gis; PostGIS or SpatiaLite) ---------
for _yaml, _django in GEO_TYPES.items():
    _register(FieldSpec(
        _yaml, _django, module="gis",
        features=frozenset({"gis"}),
        serializer="GeometryField",
        serializer_module="rest_framework_gis.fields",
        description=f"GeoDjango {_yaml}",
    ))

# -- files -----------------------------------------------------------------
_register(FieldSpec("file", "FileField", description="uploaded file (storage)"))
_register(FieldSpec("image", "ImageField", features=frozenset({"pillow"}),
                    description="uploaded image (Pillow)"))

# -- postgres arrays -------------------------------------------------------
_register(FieldSpec("array", "ArrayField", module="postgres",
                    features=frozenset({"postgres"}),
                    description="typed array - PostgreSQL only; requires `items:`"))


def get_spec(yaml_type: str) -> FieldSpec | None:
    if yaml_type in REGISTRY:
        return REGISTRY[yaml_type]
    # pointer-style nullable, e.g. "*string" -> string + nullable
    if yaml_type.startswith("*") and yaml_type[1:] in REGISTRY:
        return REGISTRY[yaml_type[1:]]
    return None


def known_types() -> list[str]:
    return sorted(REGISTRY)
