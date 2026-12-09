"""Python-literal formatting helpers for template contexts."""

from __future__ import annotations

from typing import Any


def py(value: Any) -> str:
    """Format a YAML value as a Python literal (safe repr for codegen)."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        # special callables (models.py imports `from django.utils import timezone`)
        if value == "now()":
            return "timezone.now"
        if value == "uuid4()":
            return "uuid.uuid4"
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(py(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{py(k)}: {py(v)}" for k, v in value.items()) + "}"
    return repr(value)
