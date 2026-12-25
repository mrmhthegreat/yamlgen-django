"""Cron expression -> celery.schedules.crontab kwargs.

Accepts the standard 5-field cron expression used by the Go edition
(``minute hour day-of-month month day-of-week``) and returns a kwarg
string for ``crontab(...)``. Fields equal to ``*`` are omitted because
that is already Celery's default, so ``* * * * *`` is a bare ``crontab()``.
"""

from __future__ import annotations

import re

FIELDS = ("minute", "hour", "day_of_month", "month_of_year", "day_of_week")
_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_NAMES: dict[int, dict[str, int]] = {
    3: {n: i + 1 for i, n in enumerate(
        "jan feb mar apr may jun jul aug sep oct nov dec".split())},
    4: {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())},
}
_PART_RE = re.compile(r"^(?:\*|(\w+)(?:-(\w+))?)(?:/(\d+))?$", re.ASCII)


def _number(token: str, pos: int, field: str) -> int:
    value = _NAMES.get(pos, {}).get(token.lower())
    if value is None:
        if not token.isdigit():
            raise ValueError(f"invalid cron field {field!r} ({FIELDS[pos]})")
        value = int(token)
    low, high = _RANGES[pos]
    if not low <= value <= high:
        raise ValueError(
            f"invalid cron field {field!r}: {FIELDS[pos]} must be {low}-{high}")
    return value


def _normalise_field(field: str, pos: int) -> str:
    """Validate one field and rewrite it in the syntax Celery understands."""
    low, high = _RANGES[pos]
    out: list[str] = []
    for part in field.split(","):
        m = _PART_RE.match(part)
        if not m:
            raise ValueError(f"invalid cron field {field!r} ({FIELDS[pos]})")
        start, end, step = m.groups()
        if step is not None and int(step) < 1:
            raise ValueError(f"invalid cron field {field!r}: step must be 1 or more")
        if start is None:
            out.append(part)
            continue
        first = _number(start, pos, field)
        last = _number(end, pos, field) if end is not None else None
        if last is None and step is None:
            out.append(str(first % 7 if pos == 4 else first))
            continue
        if last is None:
            last = 6 if pos == 4 else high  # "5/10" means "from 5 to the end, every 10"
        if last < first:
            raise ValueError(f"invalid cron field {field!r}: range runs backwards")
        if pos == 4 and last == 7:
            # cron allows 7 for Sunday, Celery only knows 0: spell the days out
            days = range(first, 8, int(step or 1))
            out.extend(str(d % 7) for d in days)
        else:
            out.append(f"{first}-{last}" + (f"/{step}" if step else ""))
    return ",".join(out)


def parse_cron(expr: str) -> list[str]:
    """Return the five normalised fields or raise ValueError."""
    parts = (expr or "").split()
    if len(parts) != 5:
        raise ValueError(
            "cron expression must have 5 fields "
            f"'minute hour day-of-month month day-of-week', got {len(parts)}")
    return [_normalise_field(p, i) for i, p in enumerate(parts)]


def cron_args(expr: str) -> str:
    kwargs = []
    for name, value in zip(FIELDS, parse_cron(expr)):
        if value == "*":
            continue
        kwargs.append(f"{name}={value}" if value.isdigit() else f'{name}="{value}"')
    return ", ".join(kwargs)
