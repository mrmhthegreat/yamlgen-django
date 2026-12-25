# Models and fields

```yaml
models:
  - name: Post              # PascalCase, required
    app: blog               # Django app; defaults to the model name
    table_name: posts       # optional
    timestamps: true        # adds created_at and updated_at
    soft_delete: true       # see below
    fields: []
    relations: []
```

Models with the same `app` share one Django app. Labels used by Django or its packages
(`auth`, `account`, `admin`, `core`, ...) are refused.

## Field types

| Kind | Types |
|---|---|
| Text | `string` `text` `slug` `email` `url` `uuid` `ip` |
| Numbers | `int` `smallint` `bigint` `positive_int` `positive_smallint` `float` `decimal` `bool` |
| Date and time | `date` `datetime` `time` `duration` |
| Structured | `json` `enum` `array` (PostgreSQL only) |
| Files | `file` `image` |
| Phone | `phone_number`, stored in international format (`+923001234567`) |
| Geo | `point` `linestring` `polygon` `multipoint` `multilinestring` `multipolygon` `geometrycollection` `geometry` |

## Field options

| Option | For | Meaning |
|---|---|---|
| `nullable` | all | May be empty. `type: "*string"` is a shortcut |
| `unique`, `index` | all | Unique value, database index |
| `default` | all | `now()` for datetime, `uuid4()` for uuid, seconds for duration |
| `primary` | text, uuid, integers | Use this field instead of the automatic `id` |
| `max_length`, `min_length`, `regex` | text | Length and pattern |
| `min`, `max` | numbers | Allowed range |
| `max_digits`, `decimal_places` | decimal | Defaults `10` and `2` |
| `choices` | enum | Values, or `{value: ..., label: ...}` |
| `items` | array | Item type, default `string` |
| `upload_to` | file, image | Folder below `media/` |
| `srid` | geo | Default `4326` |
| `read_only`, `write_only`, `required` | all | API behaviour |
| `help_text`, `verbose_name` | all | Shown in forms and the admin |

!!! tip "Quote yes, no, on and off"
    YAML reads them as true and false. Write `choices: ["yes", "no"]`. Quote times too:
    `default: "12:30"`.

## Relations

```yaml
relations:
  - {name: author, type: belongs_to, model: User}
  - {name: category, type: belongs_to, model: Category, on_delete: SET_NULL, nullable: true}
  - {name: tags, type: many_to_many, model: Tag}
```

| Type | Generates |
|---|---|
| `belongs_to` | `ForeignKey` |
| `one_to_one` | `OneToOneField` |
| `many_to_many` | `ManyToManyField` |
| `has_many`, `has_one` | Nothing here; names the reverse side of the other model's relation |

`on_delete` is `CASCADE` (default), `PROTECT`, `RESTRICT`, `SET_NULL` (needs
`nullable: true`) or `DO_NOTHING`.

The reverse name is chosen like this unless you set `related_name`:

1. the name of a matching `has_many` / `has_one` on the other model
2. the plural of this model: `Comment.post` gives `post.comments`
3. relation and plural, when two relations point at the same model:
   `Post.author` and `Post.editor` give `user.author_posts` and `user.editor_posts`

## Soft delete

With `soft_delete: true`, deleting sets `deleted_at` and hides the row. `Post.objects`
skips deleted rows and `Post.all_objects` includes them. `POST /api/posts/<id>/restore/`
brings a row back and needs the same permission as deleting; turn it off with
`soft_delete: {enabled: true, include_restore: false}`.

A deleted row still holds its unique values, so a new row cannot reuse them.

## Admin

```yaml
admin:
  enabled: true
  list_display: [title, status]
  list_filter: [status]
  search_fields: [title]
```

Sensible columns are chosen when you leave these out.
