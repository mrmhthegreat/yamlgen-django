"""Name helpers shared by the loader, the context builder and the templates."""

from __future__ import annotations

import keyword
import re


def snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def plural(word: str) -> str:
    if word.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def camel(name: str) -> str:
    """``super-user`` / ``super_user`` -> ``SuperUser`` (always identifier-safe)."""
    out = "".join(p.capitalize() for p in re.split(r"[^A-Za-z0-9]+", name) if p)
    return out or "X"


def is_identifier(name: str) -> bool:
    """True for a usable Python name (keywords such as ``class`` are not)."""
    return name.isascii() and name.isidentifier() and not keyword.iskeyword(name)
