"""Error collection, mirroring the Go generator's hard-error / warning split.

Diagnostics are accumulated while loading and validating ``m.yaml``:

* **hard errors** - generation is refused, the config is broken;
* **warnings** - generation proceeds, but the user should take a look.

Every diagnostic carries a module path (e.g. ``models[Post].fields[3].type``)
so the offending YAML line is easy to find.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class ConfigError(Exception):
    """Raised when the YAML file cannot be parsed at all."""

    def __init__(self, message: str, path: str = ""):
        self.message = message
        self.path = path
        super().__init__(f"{path}: {message}" if path else message)


class ValidationError(ConfigError):
    """Raised at the end of validation if hard errors were collected."""


@dataclass
class Diagnostic:
    level: str  # "error" | "warning" | "note"
    message: str
    path: str

    def __str__(self) -> str:
        loc = f"{self.path}: " if self.path else ""
        return f"[{self.level}] {loc}{self.message}"


@dataclass
class Diagnostics:
    """Accumulated errors + warnings in config-declaration order."""

    items: list[Diagnostic] = field(default_factory=list)

    # -- recording ---------------------------------------------------------
    def error(self, message: str, path: str = "") -> None:
        self.items.append(Diagnostic("error", message, path))

    def warning(self, message: str, path: str = "") -> None:
        self.items.append(Diagnostic("warning", message, path))

    def note(self, message: str, path: str = "") -> None:
        """Worth knowing, but nothing to fix (``--strict`` ignores notes)."""
        self.items.append(Diagnostic("note", message, path))

    # -- reporting ---------------------------------------------------------
    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.items if d.level == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.items if d.level == "warning"]

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def raise_if_errors(self) -> None:
        if self.has_errors:
            raise ValidationError(
                "configuration has %d error(s):\n" % len(self.errors)
                + "\n".join(f"  {e}" for e in self.errors)
            )

    def format_report(self) -> str:
        lines = []
        for d in self.errors:
            lines.append(f"ERROR   {d.path}: {d.message}" if d.path else f"ERROR   {d.message}")
        for d in self.warnings:
            lines.append(f"warning {d.path}: {d.message}" if d.path else f"warning {d.message}")
        for d in self.items:
            if d.level == "note":
                lines.append(f"note    {d.path}: {d.message}" if d.path else f"note    {d.message}")
        return "\n".join(lines)

    def merge(self, other: "Diagnostics") -> None:
        self.items.extend(other.items)
