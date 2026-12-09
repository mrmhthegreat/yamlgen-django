"""yamlgen-django: YAML-driven Django REST API code generator.

Reads a single ``m.yaml`` master config and generates a complete, runnable
Django project: DRF viewsets/serializers/filters, django-allauth (headless) +
SimpleJWT auth, Celery workers/beat, GeoDjango and phone-number fields,
Django admin registration - with no HTML templates to maintain.
"""

__version__ = "0.2.0"

from .errors import ConfigError, Diagnostics, ValidationError

__all__ = ["__version__", "ConfigError", "ValidationError", "Diagnostics"]
