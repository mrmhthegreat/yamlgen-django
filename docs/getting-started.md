# Getting started

## Install

You need Python 3.11 or newer for the generator, and 3.12 or newer for the
project it generates (Django 6 requires it).

```bash
pip install git+https://github.com/mrmhthegreat/yamlgen-django.git
```

You can also download a wheel from the
[releases page](https://github.com/mrmhthegreat/yamlgen-django/releases).

## Write a config

Save this as `m.yaml`. It uses SQLite, so there is no database to set up.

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

## Generate and run

```bash
yamlgen-django check     # optional: only look for mistakes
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

On Windows, activate the environment with `.venv\Scripts\activate` and use `copy`
instead of `cp`.

## Try the API

Get a token with the account you just created, then create a post:

```bash
curl -X POST http://localhost:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "your-password"}'

curl -X POST http://localhost:8000/api/posts/ \
  -H "Authorization: Bearer ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title": "Hello"}'
```

The author is filled in from the token. Anyone can read the post at
`/api/posts/`; only its author can change or delete it.

## Changing the config later

Edit `m.yaml`, run `yamlgen-django gen` again, then `makemigrations` and `migrate`.

!!! warning "Your edits to generated files are overwritten"
    Running `gen` again replaces the generated Python and HTML files. Commit first and
    review the difference, or put your own code in new files. These are always kept:
    migrations, `.env`, `.env.example` and `requirements.txt` (the last two are
    replaced with `--force`).
