# yamlgen-django

**YAML-driven Django REST API code generator** — the Django/Python flavor of
[yaml-gen](https://github.com/mrmhthegreat/yaml-gen). One `m.yaml` in, a
complete, runnable Django project out.

```
m.yaml  ──►  yamlgen-django gen  ──►  Django 6.1 + DRF + allauth + Celery project
```

What you get, generated from a single YAML file:

| Generated | Details |
|---|---|
| **Models** | Django ORM models with first-class **geo** (GeoDjango), **phone number**, enum, array, JSON, decimal, file/image, uuid, slug, email, URL fields |
| **REST API** | DRF `ModelViewSet`s + django-filter FilterSets + search/ordering/pagination/throttling per model |
| **Serializers** | per-model `serializer:` section: `type: model` / `type: hyperlinked` (url + `HyperlinkedRelatedField`), **nested sub-serialization** (`author: [id, name]` → nested object on read, `author_id` on write), `depth: N` |
| **Web pages** | optional `web:` section per model — **simple HTML pages with class-based handlers** (list / detail / create / update / delete) + a home page and session `/login/` / `/logout/`; plain HTML, no JS framework, templates are yours to restyle |
| **Auth** | [django-allauth](https://docs.allauth.org/) in **headless mode** (pure JSON: signup / login / email verification / password reset, **no HTML templates**) + **SimpleJWT** access/refresh tokens + `/api/auth/me/` |
| **Permissions** | per-action tokens: `public`, `authenticated`, `staff`, `role:<name>`, `own` (ownership) — compiled to DRF permission classes on the API and to `LoginRequiredMixin` / role / owner mixins on the web pages |
| **Background jobs** | **Celery** workers + **beat** schedules from YAML cron expressions — the Django-native replacement for the Go edition's cron registry + queue |
| **Admin** | every model auto-registered in Django admin (with geo widgets when needed) |
| **Project** | settings (env-driven, `.env` support without python-dotenv), urls, celery.py, asgi/wsgi, requirements.txt, .env.example, README (with response examples) |

## Install

```bash
pip install yamlgen-django      # once published
# or from a checkout:
pip install -e .
```

Requires Python 3.11+.

## Quickstart

```bash
yamlgen-django init                     # writes a documented starter m.yaml
# edit m.yaml: project, database, auth, models
yamlgen-django check --config m.yaml     # validate only
yamlgen-django gen --config m.yaml       # generate into <project.dir>/
```

Then, in the generated project:

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Admin: http://localhost:8000/admin/ · API: http://localhost:8000/api/
Health: `GET /api/health/`

## The m.yaml file

The repo root ships a **master `m.yaml` that is both a valid config and the
full documentation** — every option annotated `[C]`ompulsory / `[O]ptional /
[D]efault / `!` warning / `[?]` conditional — the same style as the Go
edition. Highlights:

```yaml
project: {name: blogapi, dir: backend}

auth:
  enabled: true
  user_model: User          # your custom user model, generated too
  login_by: email           # email | username | email_or_username
  jwt: {access_token_minutes: 30, refresh_token_days: 7}

models:
  - name: Post
    app: blog
    timestamps: true
    soft_delete: {enabled: true, include_restore: true}
    fields:
      - {name: title, type: string, max_length: 200, min_length: 3}
      - {name: status, type: enum, choices: [draft, published], default: draft}
      - {name: tags, type: array, items: string, nullable: true}
      - {name: phone, type: phone_number, nullable: true}   # E.164 validated
      - {name: location, type: point, nullable: true}        # GeoDjango
    relations:
      - {name: author, type: belongs_to, model: User, on_delete: CASCADE, related_name: posts}
    serializer:            # serializer type + sub-serialization
      nested:
        author: [id, name] # read: "author": {"id": 1, "name": "Ada"}
      # type: hyperlinked   # or: HyperlinkedModelSerializer + url field
    api:
      base_path: /api/posts
      auth: public
      permissions:
        create: authenticated, role:editor
        destroy: role:admin
      own_records: false
      filters: [status, author, published_at]
      search_fields: [title, content]
      ordering: [created_at]
      throttle: 1000/day
    web:                  # simple HTML pages (class-based handlers)
      enabled: true       # /posts, /posts/new/, /posts/<id>/edit/, …
      auth: authenticated
      permissions: {list: public, detail: public, delete: role:admin}
      paginate_by: 20
```

### Serializer types (what the API returns)

```yaml
serializer:
  type: model          # default: relations as primary keys -> "category": 3
  # type: hyperlinked  # -> "url": "/api/posts/1/", "category": "/api/categories/3/"
  nested:              # sub-serialization per relation
    author: [id, name] # read:  "author": {"id": 1, "name": "Ada"}
                       # write: "author_id": 1 (or "reviewers_ids": [1, 2] for m2m)
  depth: 2             # DRF Meta.depth nested read (whole-model alternative)
```

Every generated project README includes an example JSON response per model.

### Web pages (class-based handlers)

`web: {enabled: true}` per model generates five **class-based handlers** —
`ListView`, `DetailView`, `CreateView`, `UpdateView`, `DeleteView` — plus a
`ModelForm`, URL wiring and four plain-HTML templates per model:
`/posts/`, `/posts/new/`, `/posts/<id>/`, `/posts/<id>/edit/`,
`/posts/<id>/delete/`. A home page and session login/logout pages come along
for the ride (allauth stays API-only). Page auth uses the same tokens as the
API — `public` / `authenticated` / `staff` / `role:<name>` / `own` —
per page via `web.permissions`. Soft delete is honoured by the delete page;
the auto user FK (e.g. `author`) is set from the logged-in user on create.

### Serializer types (what the API returns)

```yaml
serializer:
  type: model          # default: relations as primary keys -> "category": 3
  # type: hyperlinked  # -> "url": "/api/posts/1/", "category": "/api/categories/3/"
  nested:              # sub-serialization per relation
    author: [id, name] # read:  "author": {"id": 1, "name": "Ada"}
                       # write: "author_id": 1 ("reviewers_ids": [1, 2] for m2m)
  depth: 2             # DRF Meta.depth nested read (whole-model alternative)
```

Every generated project README includes an example JSON response per model.

### Web pages (class-based handlers)

`web: {enabled: true}` per model generates five **class-based handlers**:
`ListView`, `DetailView`, `CreateView`, `UpdateView`, `DeleteView` - plus a
`ModelForm`, URL wiring and four plain-HTML templates per model: `/posts/`,
`/posts/new/`, `/posts/<id>/`, `/posts/<id>/edit/`, `/posts/<id>/delete/`.
A home page and session login/logout pages come along for the ride (allauth
stays API-only). Page auth uses the same tokens as the API -
`public` / `authenticated` / `staff` / `role:<name>` / `own` - per page via
`web.permissions`. Soft delete is honoured by the delete page; the auto user
FK (e.g. `author`) is set from the logged-in user on create.

### Field types

`string` `text` `slug` `email` `url` `uuid` `ip` · `int` `smallint` `bigint`
`positive_int` `positive_smallint` `float` `decimal` `bool` · `date` `datetime`
`time` `duration` · `json` `enum` `array` (Postgres) · **`phone_number`** ·
**`point` `linestring` `polygon` `multipoint` `multilinestring`
`multipolygon` `geometrycollection` `geometry`** · `file` `image`

Pointer-style nullable syntax from the Go edition works too: `type: "*string"`
= `string` + `nullable: true`.

### Go edition → Django edition map

| Go (yaml-gen) | Django (yamlgen-django) |
|---|---|
| chi / fiber / gin framework switch | fixed: Django + DRF |
| sqlc + SQL + DTO/response layers | Django ORM + ModelSerializer |
| custom JWT + token handlers | SimpleJWT |
| login/signup/verify/reset handlers | django-allauth headless |
| RBAC matrix + permissions.yaml | DRF permission tokens (`role:`, `own`, `staff`) + Django groups |
| cron registry + queue workers | Celery + beat (cron strings parsed to `crontab`) |
| web dashboard block | `web:` section: class-based HTML handlers + plain templates (plus Django admin) |
| i18n / template_engine / static_files | Django built-ins (out of scope) |
| chat / fcm / imap / sse / websocket / payment / seo / storage providers | out of scope in v1 (planned: Channels) |
| `--dto-only` etc. layer flags | `--only models\|serializers\|views\|filters\|admin\|urls\|tasks\|settings\|web` |
| gofmt / goimports postgen | deterministic output, no formatter needed |

## CLI reference

```
yamlgen-django gen     --config m.yaml [--output DIR] [--only LAYER] [--force] [--strict]
yamlgen-django check   --config m.yaml [--strict]
yamlgen-django init    [--output m.yaml]
yamlgen-django version
```

`gen` regenerates cleanly: **migrations, `.env` and `requirements.txt` are
never overwritten**, so your edits survive a re-run.

## Geo databases

* PostgreSQL: install PostGIS, then `CREATE EXTENSION IF NOT EXISTS postgis;`
  (GeoDjango + `rest_framework_gis` are wired automatically when any geo
  field is present).
* SQLite: `sudo apt install libsqlite3-mod-spatialite` (local dev only);
  set `SPATIALITE_LIBRARY_PATH` if the library is not on the loader path.

## Development

```bash
pip install -e . --group dev
pytest            # config + generator tests
pytest -m smoke   # generates a project and runs check/makemigrations/migrate
```

## License

MIT — same as the original yaml-gen.
