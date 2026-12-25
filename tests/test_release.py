"""The version being built must be described in the changelog."""

import subprocess
import sys

from conftest import ROOT

import yamlgen_django


def _run(*args):
    return subprocess.run([sys.executable, str(ROOT / "scripts/release_notes.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")


def test_changelog_describes_this_version():
    assert _run("--version").stdout.strip() == yamlgen_django.__version__
    result = _run()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
