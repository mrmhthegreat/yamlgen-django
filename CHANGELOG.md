# Changelog

## 0.3.0

Upgrade as soon as you can: earlier versions generated projects with security
problems. Regenerate your project, then run `makemigrations` and `migrate`.
See "Upgrading from 0.2.0" below.

### Security fixes in generated projects

- `own` compared the object's id with the user's id instead of checking the owner,
  so users could change other people's objects and were locked out of their own.
- Users could give themselves any `role` through `PATCH /api/auth/me/`.
- `serializer.depth` returned every column of related users, including the password hash.
- `POST .../restore/` could be called by anyone. It now needs the same permission as delete.
- `list: own` returned everybody's rows.
- `role:<name>` never matched users in `auth.groups` when the user model had no `role` field.
- The upper case, lower case, number and special character password rules were not enforced.
- JWT login ignored `email_verification: mandatory`.
- Settings refuse to start with the development secret key when debug is off, and no
  longer accept every host name in that case.
- The `admin` permission on HTML pages let in any logged-in user.

### Fixed

- Projects that could not start: `web` pages with `auth: staff`, two models pointing at
  the same model, `login_by: username`, `api.enabled: false` on the user model, timestamps
  on the user model, roles with a hyphen, `linkedin` and other renamed social providers.
- Two models in one app with an enum of the same name now get separate classes.
- Requests that ended in a 500 page: anonymous requests to models with an owner, deleting
  an object that is still referenced (now 409), reusing a unique value of a soft-deleted
  row (now 409, or a form error on HTML pages).
- UUID and other custom primary keys work in the API and on HTML pages.
- Cron `* * * * *` ran once an hour instead of every minute; `7` works for Sunday.
- `schedule_store: database` never loaded the jobs from `m.yaml`, and its
  `requirements.txt` could not be installed. Such projects use Django 6.0 until
  django-celery-beat supports 6.1.
- Tasks in an app without models were not generated.
- Options that were ignored: `admin.enabled`, `api.pagination`, `srid`, `decimal_places: 0`,
  `read_only` / `write_only` on phone, geo and user fields, `registration.extra_fields`.
- JSON and array defaults are no longer shared between rows; date and time defaults work.
- Optional phone and geo fields are optional in the API; nullable relations can be cleared.
- `--strict` no longer fails on every project that has accounts.
- `social: {github: ~}` is accepted, as `m.yaml` always said.
- The generated worker command listens to every queue your jobs use.

### Added

- Far more checks before anything is written, with the location and a suggestion for typos.
  Duplicate YAML keys are an error.
- `gen` writes nothing if generation fails, and says when a kept `requirements.txt` or
  `.env.example` is out of date.
- Documentation site, continuous integration and automatic releases.

### Upgrading from 0.2.0

- Relations without `related_name` get a new reverse name: `Comment.post` is now
  `post.comments` (it was `post.posts`). Set `related_name` to keep an old name.
- `base_path` values outside `/api/` are now shown as they were always served, under `/api/`.
- `* * * * *` schedules now really run every minute.
- Compare your `requirements.txt` with a fresh one, or replace it with `gen --force`.

## 0.2.0

- The version before this changelog was started.
