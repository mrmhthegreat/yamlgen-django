# yamlgen-django

[![CI](https://github.com/mrmhthegreat/yamlgen-django/actions/workflows/ci.yml/badge.svg)](https://github.com/mrmhthegreat/yamlgen-django/actions/workflows/ci.yml)
[![Docs](https://github.com/mrmhthegreat/yamlgen-django/actions/workflows/docs.yml/badge.svg)](https://mrmhthegreat.github.io/yamlgen-django/)
[![Release](https://img.shields.io/github/v/release/mrmhthegreat/yamlgen-django)](https://github.com/mrmhthegreat/yamlgen-django/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Describe your data in one YAML file and get a complete Django project: models,
REST API, authentication, permissions, admin, background jobs and optional HTML
pages. The output is ordinary Django code that you own and can edit.

```
m.yaml  ──►  yamlgen-django gen  ──►  Django 6.1 + DRF + allauth + Celery project
```

**[Read the documentation](https://mrmhthegreat.github.io/yamlgen-django/)**

## What you get

| Part | Details |
|---|---|
| **Models** | Text, numbers, dates, JSON, enums, files, phone numbers, PostgreSQL arrays and GeoDjango shapes; relations, timestamps, soft delete |
| **REST API** | One viewset per model with filters, search, ordering, pagination and throttling |
| **Accounts** | Custom user model, signup / login / email verification / password reset (django-allauth headless) and JWT |
| **Permissions** | `public`, `authenticated`, `staff`, `role:<name>` and `own`, per action |
| **HTML pages** | Optional list / detail / create / edit / delete pages in plain HTML |
| **Background jobs** | Celery tasks with cron or interval schedules |
| **Admin** | Every model registered, with map widgets for geo fields |

The config is checked before anything is written. Mistakes are reported with the
place they occur, for example:

```
ERROR   models[Post].api.ordering: api.ordering references unknown field 'created_at' (needs timestamps: true)
```

## Install

Python 3.11 or newer; the generated project needs Python 3.12 or newer.

```bash
pip install git+https://github.com/mrmhthegreat/yamlgen-django.git
```

## Quick start

Save this as `m.yaml`:

```yaml
project: {name: myblog}
database: {engine: sqlite}

auth:
  enabled: true
  user_model: User
  email_verification: none

models:
  - name: User
    app: accounts
    fields:
      - {name: name, type: string, max_length: 150}

  - name: Post
    app: blog
    timestamps: true
    fields:
      - {name: title, type: string, max_length: 200}
      - {name: status, type: enum, choices: [draft, published], default: draft}
    relations:
      - {name: author, type: belongs_to, model: User}
    api:
      auth: public
      permissions: {create: authenticated, update: own, partial_update: own, destroy: own}
      filters: [status, author]
      search_fields: [title]
    web: {enabled: true}
```

Generate the project and run it:

```bash
yamlgen-django gen
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

- API: <http://localhost:8000/api/posts/>
- Pages: <http://localhost:8000/posts/>
- Admin: <http://localhost:8000/admin/>

`yamlgen-django init` writes a larger starter file. [`m.yaml`](m.yaml) in this
repository is a complete example with every option explained in comments, and
[`examples/sqlite_local.yaml`](examples/sqlite_local.yaml) is the same idea for SQLite.

## Commands

| Command | What it does |
|---|---|
| `yamlgen-django init` | Write a starter `m.yaml` |
| `yamlgen-django check` | Check the config without generating |
| `yamlgen-django gen` | Check, then generate |
| `yamlgen-django version` | Print the version |

`gen` takes `--config`, `--output`, `--only LAYER`, `--strict` and `--force`.

> **Running `gen` again overwrites the generated Python and HTML files.** Migrations,
> `.env`, `.env.example` and `requirements.txt` are kept. Commit your project first, so
> you can review the changes and keep your own edits.

## Contributing

```bash
git clone https://github.com/mrmhthegreat/yamlgen-django.git
cd yamlgen-django
pip install --upgrade pip
pip install -e . --group dev
pytest
```

See [contributing](docs/contributing.md) for the release process.

## Author and license

Made by Hassaan Ahmad (<mrmhthegreat@gmail.com>). Released under the [MIT license](LICENSE).
