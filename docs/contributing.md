# Contributing

```bash
git clone https://github.com/mrmhthegreat/yamlgen-django.git
cd yamlgen-django
python -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -e . --group dev
pytest
```

| Command | Runs |
|---|---|
| `pytest` | Everything |
| `pytest -m "not smoke"` | Only the generator; fast |
| `TEST_POSTGRES_PORT=5432 pytest tests/test_postgres_e2e.py` | The full example on PostGIS |

The smoke tests generate real projects, migrate them and run Django tests inside them. When
you fix a bug in generated code, add a case to `tests/test_behaviour_e2e.py`; for a config
that should be refused, use `tests/test_robustness.py`.

## How the code is organised

| File | Job |
|---|---|
| `schema.py` | The options and their defaults |
| `loader.py`, `checks.py` | Read the YAML and find mistakes |
| `context.py` | Work out what the templates need |
| `templates/`, `webui.py` | The generated code and HTML |
| `codegen.py`, `generator.py` | Decide which files to write, and write them |

## Documentation

```bash
pip install --group docs
mkdocs serve
```

## Releasing

1. Change `__version__` in `src/yamlgen_django/__init__.py`.
2. Add a `## <version>` section to `CHANGELOG.md`.
3. Merge to `main`.

When the tests pass, GitHub Actions creates the tag and the release, with the changelog
section and the built package. If the version already has a tag, nothing happens.

### One-time setup

- **Docs:** in *Settings → Pages*, set the source to *GitHub Actions*.
- **PyPI (optional):** on PyPI, add a
  [trusted publisher](https://docs.pypi.org/trusted-publishers/) for this repository with
  workflow `release.yml` and environment `pypi`. Then, in
  *Settings → Secrets and variables → Actions → Variables*, add `PUBLISH_TO_PYPI` = `true`.
  No password or token is needed.
