"""Cron expression -> celery.schedules.crontab kwargs.

Accepts the standard 5-field cron expression used by the Go edition
(``minute hour day-of-month month day-of-week``) and returns a kwarg
string for ``crontab(...)``. Fields equal to ``*`` are omitted so the
celery defaults (also ``*``) apply.
"""

from __future__ import annotations

import re

CRON_FIELD_RE = re.compile(r"^(\*|\d+|\*/\d+|[\d,\-]+(/[1-9]\d*)?)$")

FIELDS = ("minute", "hour", "day_of_month", "month_of_year", "day_of_week")


def cron_args(expr: str) -> str:
    parts = (expr or "").split()
    if len(parts) != 5:
        raise ValueError(f"cron expression must have 5 fields: {expr!r}")
    kwargs = []
    for name, value in zip(FIELDS, parts):
        value = value.strip()
        if not CRON_FIELD_RE.match(value):
            raise ValueError(f"invalid cron field {value!r} in {expr!r}")
        if value == "*":
            continue
        if re.fullmatch(r"\d+", value):
            kwargs.append(f"{name}={value}")
        else:
            kwargs.append(f'{name}="{value}"')
    return ", ".join(kwargs) or "minute=0"
