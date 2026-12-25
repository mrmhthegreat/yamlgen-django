# Configuration

Everything lives in one file, `m.yaml` by default. Only `project.name` is required;
the tables below show the default for every other option. The
[`m.yaml`](https://github.com/mrmhthegreat/yamlgen-django/blob/main/m.yaml) in the
repository is a complete, commented example.

Options ending in `_env` hold the *name* of an environment variable, not the value.

## project

| Option | Default | Meaning |
|---|---|---|
| `name` | required | Lower case Python name, such as `myblog` |
| `dir` | `backend` | Folder to generate into, relative to `--output` |
| `description` | empty | Used in the generated README |
| `python_version` | `"3.12"` | Shown in the generated README; quote it |
| `time_zone` | `UTC` | For example `Asia/Karachi` |
| `language_code` | `en-us` | Django language code |
| `secret_key_env` | `DJANGO_SECRET_KEY` | |
| `debug_env` | `DJANGO_DEBUG` | |
| `allowed_hosts_env` | `DJANGO_ALLOWED_HOSTS` | |

## database

| Option | Default | Meaning |
|---|---|---|
| `engine` | `postgresql` | `postgresql` or `sqlite` |
| `name_env`, `user_env`, `password_env`, `host_env`, `port_env` | `POSTGRES_DB`, `POSTGRES_USER`, ... | PostgreSQL connection |
| `sqlite_path_env` | `SQLITE_PATH` | SQLite file |
| `conn_max_age` | `60` | Seconds to keep a connection open |
| `ssl_require` | `false` | Require TLS to PostgreSQL |
| `spatialite_library` | `mod_spatialite.so` | For geo fields on SQLite |

Geo fields need PostGIS (`CREATE EXTENSION IF NOT EXISTS postgis;`) or SpatiaLite
(`sudo apt install libsqlite3-mod-spatialite gdal-bin`).

## api

| Option | Default |
|---|---|
| `pagination.enabled` | `true` |
| `pagination.page_size` | `20` |
| `pagination.page_size_query_param` | `page_size` (`""` stops clients changing it) |
| `pagination.max_page_size` | `200` |
| `throttling.enabled` | `false` |
| `throttling.anon` / `throttling.user` | `100/day` / `1000/day` |

## cors

| Option | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Allow browser apps on other origins |
| `allow_origins_env` | `CORS_ALLOWED_ORIGINS` | Comma-separated list |
| `allow_all` | `false` | Development only |

## email

| Option | Default |
|---|---|
| `enabled` | `false` (messages are printed to the console while debugging) |
| `host_env`, `port_env`, `user_env`, `password_env` | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD` |
| `use_tls` | `true` |
| `from_email` | `webmaster@localhost` |

## Other sections

- `auth`: [Accounts and login](auth.md)
- `background_jobs`: [Background jobs](jobs.md)
- `models`: [Models and fields](models.md), [API and permissions](api.md), [HTML pages](web.md)
