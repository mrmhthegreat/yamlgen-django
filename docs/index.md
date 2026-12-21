# yamlgen-django

Describe your data in one YAML file and get a complete Django project: models,
REST API, accounts, permissions, admin, background jobs and optional HTML pages.

```yaml
models:
  - name: Post
    app: blog
    timestamps: true
    fields:
      - {name: title, type: string, max_length: 200}
    relations:
      - {name: author, type: belongs_to, model: User}
    api:
      auth: public
      permissions: {create: authenticated, update: own, destroy: own}
```

```bash
yamlgen-django gen
```

The result is ordinary Django code. It does not import yamlgen-django, so you can
edit it, or stop using the generator, at any time.

## Where to go next

- [Getting started](getting-started.md): install, generate and run a first project
- [Models and fields](models.md): every field type and relation
- [API and permissions](api.md): who may do what
- [Going live](deployment.md): settings to change before production

## What it is built on

Django 6.1, Django REST Framework, django-allauth (headless), SimpleJWT, django-filter,
and, when your config needs them, Celery, GeoDjango, django-phonenumber-field and Pillow.
