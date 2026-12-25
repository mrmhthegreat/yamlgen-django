"""Python-literal formatting helpers for template contexts."""

from __future__ import annotations

import datetime
from typing import Any


def py(value: Any) -> str:
    """Format a YAML value as a Python literal (safe repr for codegen).

    Dates and times become ``datetime.xxx(...)`` calls; models.py imports
    ``datetime`` whenever one of its declarations mentions it.
    """
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return f'float("{value}")'
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        # special callables (models.py imports `from django.utils import timezone`)
        if value == "now()":
            return "timezone.now"
        if value == "uuid4()":
            return "uuid.uuid4"
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(py(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{py(k)}: {py(v)}" for k, v in value.items()) + "}"
    if isinstance(value, datetime.datetime):
        # naive YAML timestamps are taken as UTC, like the ISO strings DRF emits
        if value.tzinfo is None:
            value = value.replace(tzinfo=datetime.timezone.utc)
        value = value.astimezone(datetime.timezone.utc)
        args = [value.year, value.month, value.day, value.hour, value.minute, value.second]
        return f"datetime.datetime({', '.join(map(str, args))}, tzinfo=datetime.timezone.utc)"
    if isinstance(value, datetime.timedelta):
        return f"datetime.timedelta(seconds={value.total_seconds():g})"
    if isinstance(value, (datetime.date, datetime.time)):
        return repr(value)
    return repr(value)
