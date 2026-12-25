# HTML pages

`web: {enabled: true}` adds plain HTML pages for a model, with no JavaScript or CSS
framework. The templates are in `apps/<app>/templates/`.

| Page | Path |
|---|---|
| `list` | `/posts/` |
| `detail` | `/posts/<id>/` |
| `create` | `/posts/new/` |
| `update` | `/posts/<id>/edit/` |
| `delete` | `/posts/<id>/delete/` |

A home page, `/login/` and `/logout/` are added too.

```yaml
web:
  enabled: true
  base_path: /posts
  auth: authenticated
  permissions: {list: public, detail: public, update: own, delete: role:admin}
  paginate_by: 20
  fields: [title, content, status]
```

The [permission tokens](api.md#permissions) are the same as for the API, with these
differences: each page takes exactly one token, `own` also lets staff in, and `role:<name>`
accepts either the `role` field or a group.

`fields` chooses the form fields. By default the form has everything that can be edited,
except geo and array fields and the owner, which is the logged-in user.

The user model has no HTML pages; use the admin.
