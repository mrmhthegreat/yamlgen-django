"""CLI for yamlgen-django (typer).

Commands:
    gen      generate the Django project from m.yaml
    check    validate m.yaml without generating
    init     write a starter m.yaml
    version  print the package version
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import typer

from . import __version__
from .codegen import LAYERS, generate_all
from .errors import ConfigError
from .loader import load_config

app = typer.Typer(
    name="yamlgen-django",
    help="YAML-driven Django REST API code generator (Django flavor of yaml-gen).",
    no_args_is_help=True,
    add_completion=False,
)


@app.command()
def gen(
    config: Path = typer.Option(Path("m.yaml"), "--config", "-c",
                               help="Path to the m.yaml master config."),
    output: Path = typer.Option(Path("."), "--output", "-o",
                                help="Parent directory for <project.dir>/."),
    only: str = typer.Option(None, "--only",
                             help=f"Generate only one layer: {' | '.join(LAYERS)}."),
    force: bool = typer.Option(False, "--force",
                               help="Overwrite .env.example and requirements.txt too."),
    strict: bool = typer.Option(False, "--strict",
                                 help="Treat warnings as errors."),
) -> None:
    """Load m.yaml, validate it, and generate the Django project."""
    try:
        cfg, diagnostics = load_config(path=str(config))
    except ConfigError as e:
        typer.secho(f"error: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)

    if diagnostics.items:
        typer.echo(diagnostics.format_report())
    if diagnostics.has_errors:
        typer.secho(f"{len(diagnostics.errors)} error(s) - generation aborted.",
                    fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    if strict and diagnostics.warnings:
        typer.secho("--strict: warnings treated as errors.", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)

    if only and only not in LAYERS:
        typer.secho(f"error: --only must be one of: {' | '.join(LAYERS)}",
                    fg=typer.colors.RED, err=True)
        raise typer.Exit(2)

    try:
        result = generate_all(cfg, output, only=only, force=force)
    except Exception as e:  # noqa: BLE001 - surface template errors cleanly
        typer.secho(f"generation failed: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)

    typer.secho(f"project '{cfg.project.name}' -> {result.root}", fg=typer.colors.GREEN)
    typer.echo(f"  {len(result.written)} file(s) written, {len(result.kept)} kept")
    for path in result.outdated:
        typer.secho(f"  note: {path.name} was kept but differs from what this m.yaml needs; "
                    "compare it by hand or replace it with --force", fg=typer.colors.YELLOW)
    if not only:
        typer.echo("\nnext steps:")
        typer.echo(f"  cd {output.resolve() / cfg.project.dir}")
        typer.echo("  pip install -r requirements.txt")
        typer.echo("  cp .env.example .env")
        typer.echo("  python manage.py makemigrations && python manage.py migrate")
        typer.echo("  python manage.py createsuperuser && python manage.py runserver")


@app.command()
def check(
    config: Path = typer.Option(Path("m.yaml"), "--config", "-c"),
    strict: bool = typer.Option(False, "--strict", help="Warnings are errors."),
) -> None:
    """Validate m.yaml without generating anything."""
    try:
        _, diagnostics = load_config(path=str(config))
    except ConfigError as e:
        typer.secho(f"error: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)
    if diagnostics.items:
        typer.echo(diagnostics.format_report())
    if diagnostics.has_errors:
        typer.secho(f"invalid: {len(diagnostics.errors)} error(s)",
                    fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    if strict and diagnostics.warnings:
        typer.secho("--strict: warnings treated as errors.", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    typer.secho(f"{config} is valid" +
                (f" ({len(diagnostics.warnings)} warning(s))" if diagnostics.warnings else ""),
                fg=typer.colors.GREEN)


@app.command()
def init(
    output: Path = typer.Option(Path("m.yaml"), "--output", "-o",
                                help="Where to write the starter config."),
) -> None:
    """Write a starter m.yaml."""
    if output.exists():
        typer.secho(f"error: {output} already exists", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)
    starter = resources.files("yamlgen_django").joinpath("starter.yaml")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(starter.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError as e:
        typer.secho(f"error: cannot write {output}: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)
    typer.secho(f"wrote {output} - prune it to your needs, then run "
                f"'yamlgen-django gen --config {output}'", fg=typer.colors.GREEN)


@app.command()
def version() -> None:
    """Print the yamlgen-django version."""
    typer.echo(f"yamlgen-django {__version__}")


if __name__ == "__main__":
    app()
