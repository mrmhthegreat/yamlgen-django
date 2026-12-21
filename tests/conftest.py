"""Shared fixtures: paths, sample configs, loader shortcut."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MASTER_YAML = ROOT / "m.yaml"
EXAMPLES = ROOT / "examples"


@pytest.fixture
def load():
    from yamlgen_django.loader import load_config

    def _load(text: str):
        return load_config(text)

    return _load


def minimal_cfg(models_yaml: str = "", auth: str = "enabled: false") -> str:
    models_yaml = models_yaml or (
        "  - name: Thing\n    fields:\n      - {name: title, type: string}")
    return f"""
project:
  name: mysite

database:
  engine: sqlite

auth:
  {auth}

models:
{models_yaml}
"""


def run_py(cwd: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    """Run the current interpreter inside a generated project directory."""
    import os

    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run(
        [sys.executable, *args], cwd=cwd, capture_output=True, text=True, env=env,
        timeout=300,
    )
