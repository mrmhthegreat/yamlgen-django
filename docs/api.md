# API and permissions

Every model gets an endpoint unless you set `api: {enabled: false}`.

| Option | Default | Meaning |
|---|---|---|
| `base_path` | `/api/<plural-name>` | Always below `/api/` |
| `auth` | `authenticated` | Who may use the endpoint |
| `permissions` | none | Different rules per action |
| `own_records` | `false` | Users only see their own rows; staff see all |
| `filters` | none | `?status=draft`, `?created_at__gte=2026-01-01` |
| `search_fields` | none | `?search=hello` |
| `ordering` | newest first with timestamps | Default order, and what `?ordering=` accepts |
| `pagination` | `true` | `false` returns a plain list |
| `page_size` | global value | |
| `throttle` | none | Such as `1000/day` |

## Permissions

| Token | Allows |
|---|---|
| `public` | Everyone |
| `authenticated` | Logged-in users |
| `staff` | Users with `is_staff` |
| `role:<name>` | Users whose `role` field has this value or, if the user model has no `role` enum, members of that group from `auth.groups` |
| `own` | The owner: the user the first `belongs_to` / `one_to_one` relation to the user model points at |

Actions are `list`, `retrieve`, `create`, `update` (PUT), `partial_update` (PATCH) and
`destroy`. Anything you leave out uses `auth`.

```yaml
api:
  auth: public
  permissions:
    create: authenticated
    update: own
    partial_update: own
    destroy: role:admin
```

!!! warning "Several tokens mean all of them"
    `own, role:editor` is "the owner, who must also be an editor", not "either one".
    Set both `update` and `partial_update`, since PUT and PATCH are separate actions.

`own` is strict: staff do not get past it in the API, though they can use the admin.
With `list: own`, the list only contains the user's rows.

### The owner is set for you

When a model belongs to the user model, the first such relation is filled in from the
logged-in user and cannot be sent by clients. If creating is `public` and the relation is
not nullable, anonymous requests get a 401.

## Response format

```yaml
serializer:
  type: model               # or hyperlinked
  nested:
    author: [id, name]
    category: [id, title]
```

| Setting | Reading | Writing |
|---|---|---|
| default | `"category": 3` | `"category": 3` |
| `type: hyperlinked` | `"category": "http://.../api/categories/3/"` plus `url` | the same URL |
| `nested` | `"category": {"id": 3, "title": "News"}` | `"category_id": 3` (`tags_ids` for many-to-many) |
| `depth: 1` | every relation expanded | relations cannot be written |

With `depth`, users appear only as their id, so account data is not exposed. Use `nested`
to choose which user fields to show.

## Errors

| Status | When |
|---|---|
| 400 | Invalid data, listed per field |
| 401, 403 | Not logged in, not allowed |
| 409 | Still referenced by other objects, or conflicts with existing data |
| 429 | Throttled |
