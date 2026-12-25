# Command line

## gen

```bash
yamlgen-django gen [--config m.yaml] [--output .] [--only LAYER] [--strict] [--force]
```

| Option | Meaning |
|---|---|
| `-c`, `--config` | Config file, default `m.yaml` |
| `-o`, `--output` | Parent folder of the project, default the current one |
| `--only` | One layer: `models`, `serializers`, `views`, `filters`, `admin`, `urls`, `tasks`, `settings` or `web` |
| `--strict` | Stop on warnings too |
| `--force` | Also replace `requirements.txt` and `.env.example` |

Files are only written once everything has been generated without errors.

## check

```bash
yamlgen-django check [--config m.yaml] [--strict]
```

Reports errors and warnings without writing anything. Useful in CI.

## init

```bash
yamlgen-django init [--output m.yaml]
```

Writes a starter config. It never overwrites a file.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | The config has errors, or warnings with `--strict` |
| 2 | Wrong usage, or the file is missing or not valid YAML |
