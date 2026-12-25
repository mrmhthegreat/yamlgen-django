# Troubleshooting

**`expected a string, got 3.12`**
:   YAML turned the value into a number. Put quotes around it: `"3.12"`.

**`app label 'account' is already used by the generated project`**
:   A model without `app:` uses its own name. Give it another one, such as `app: accounts`.

**`Could not find the GDAL library`**
:   Geo fields need system libraries. On Debian or Ubuntu:
    `sudo apt install gdal-bin libsqlite3-mod-spatialite`. If a geo field came from the
    starter config and you do not need it, delete it.

**`type "geometry" does not exist`**
:   Enable PostGIS in your database: `CREATE EXTENSION IF NOT EXISTS postgis;`

**`No module named ...` after changing `m.yaml`**
:   A new feature needs another package, but your `requirements.txt` was kept. Run
    `yamlgen-django gen --force` and install it again. Copy your own additions first.

**`Set DJANGO_SECRET_KEY to a long random value in production`**
:   Debug is off and the key is still the example one. See [Going live](deployment.md).

**An editor gets 403 on their own post**
:   Tokens are combined with "and". Check that every token in the rule applies to the user,
    and that `partial_update` is set as well as `update`.

**The verification email never arrives**
:   Without `email.enabled: true`, messages are printed in the `runserver` console.

Still stuck? [Open an issue](https://github.com/mrmhthegreat/yamlgen-django/issues) with the
smallest `m.yaml` that shows the problem.
