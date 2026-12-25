# Background jobs

```yaml
background_jobs:
  enabled: true
  tasks:
    - {name: send_digest, app: blog, description: "Email the weekly digest"}
  jobs:
    - name: weekly-digest
      task: apps.blog.tasks.send_digest
      schedule: "0 8 * * mon"
    - name: heartbeat
      task: apps.blog.tasks.send_digest
      interval: 300
```

Each task becomes a function in `apps/<app>/tasks.py` for you to fill in. Move the finished
code elsewhere and call it from the task, since `gen` rewrites `tasks.py`.

A job has either a `schedule` or an `interval` in seconds. It also takes `queue`
(default `celery`), `enabled` and `expires` (seconds).

## Schedules

Five fields: minute, hour, day of month, month, day of week.

| Schedule | Runs |
|---|---|
| `* * * * *` | every minute |
| `*/15 * * * *` | every 15 minutes |
| `0 3 * * *` | daily at 03:00 |
| `30 8 * * mon-fri` | weekdays at 08:30 |
| `0 0 1 * *` | on the first of each month |

Times use `background_jobs.timezone`, which defaults to `project.time_zone`.

## Running

You need Redis. Start a worker and the scheduler next to the web server; the generated
README has the exact commands, including your queues.

```bash
celery -A config worker -Q celery -l info
celery -A config beat -l info
```

## Editing schedules in the admin

`schedule_store: database` keeps the schedules in the database, where you can edit them in
the admin. Jobs from `m.yaml` are written there each time beat starts, replacing edits to
those jobs. These projects use Django 6.0, because django-celery-beat does not support 6.1 yet.
