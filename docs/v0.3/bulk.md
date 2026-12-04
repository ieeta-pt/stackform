---
title: Bulk routes
description: How a controller's bulk block derives one POST endpoint that runs its create, update or delete route once per item, the request and response envelopes, dry runs, and the validation errors.
---

A controller's `bulk` block derives one endpoint per listed operation. Each runs
the controller's route of the same name once per item, so every item gets the
same access rules, validation and result as a single request.

```yaml
controllers:
  posts:
    base_path: /posts
    routes:
      create: { service: posts, method: POST, path: "" }
      update: { service: posts, method: PATCH, path: "/{id}" }
      delete: { service: posts, method: DELETE, path: "/{id}" }
    bulk:
      update: { fields: [title, ownerId], max: 200 }
      delete: {}
      create: { max: 500 }
```

| Key | Derived endpoint | Runs |
| --- | --- | --- |
| `create` | `POST /posts/bulk/create` | `create` once per item |
| `update` | `POST /posts/bulk/update` | `update` once per id |
| `delete` | `POST /posts/bulk/delete` | `delete` once per id |

The endpoint is the source route's collection path followed by `/bulk/<op>`.

- `max` caps the items or ids in one request. The default is 200.
- `fields` (update only) lists the patch keys a bulk update may set. A patch
  with any other key is rejected. Without `fields`, the patch is checked only by
  the update route's own validation.
- A bulk route has no `access` key. It always uses the source route's rules,
  checked again for every item.

## Requests

| Operation | Body |
| --- | --- |
| `create` | `{"items": [record, ...], "dryRun": false}` |
| `update` | `{"ids": [id, ...], "patch": {...}, "dryRun": false}` |
| `delete` | `{"ids": [id, ...], "dryRun": false}` |

- `dryRun` is optional and defaults to `false`.
- `items` and `ids` need 1 to `max` entries, and ids must not repeat.
- Unknown keys, or a patch key not in `fields`, reject the whole request with
  `422`. So do a malformed body or too many items, and nothing runs.
- Without credentials, or with invalid ones, the source route's authentication
  fails the whole request with `401`.

## Responses

A request that passes those checks answers `200` with one result per item, in
request order:

```json
{
  "dryRun": false,
  "summary": {"total": 3, "ok": 1, "forbidden": 1, "notFound": 1, "invalid": 0, "conflict": 0, "error": 0},
  "results": [
    {"index": 0, "id": "a1", "status": "ok", "code": 200, "record": {"id": "a1", "title": "Done"}},
    {"index": 1, "id": "b2", "status": "forbidden", "code": 403, "message": "Forbidden"},
    {"index": 2, "id": "c3", "status": "not_found", "code": 404, "message": "Resource not found"}
  ]
}
```

- Each result's `code` is the status the single route would have returned:
  `200`, `403`, `404`, `409` (unique conflict), `422` (invalid record) or `500`.
  Its `status` is one of `ok`, `forbidden`, `not_found`, `conflict`, `invalid`
  and `error`.
- A failed item's `message` is the `detail` the single route would have
  answered; a `500` says only `Internal Server Error`.
- Update and create results carry the stored `record` on success. Delete
  results carry none.
- Update and delete results carry the item's `id`. Create results carry only
  its `index`.
- Items run one after another, each on its own. A failed item does not undo
  earlier items or stop later ones.

## Dry runs

With `"dryRun": true`, every item goes through the same steps against a
repository that reads but never writes. Each write returns the record it would
have produced, and nothing is stored. The response looks the same, with
`"dryRun": true`.

A dry run cannot detect unique-key conflicts, because those come from the
datastore when a write happens. An item that would hit `409` reports `200` in a
dry run.

## Validation errors

| Code | Cause |
| --- | --- |
| `BULK_ROUTE_MISSING` | The controller has no route named after the bulk key |
| `BULK_OPERATION_UNSUPPORTED` | That route is not a repository CRUD route of that operation, has a handler, belongs to an entity with file fields, or (for update and delete) does not end with its record parameter |
| `BULK_ACCESS_RESTATED` | The entry declares `access` |
| `BULK_FIELD_UNKNOWN` | A `fields` entry is not a field of the route's entity |
| `BULK_FIELDS_UNSUPPORTED` | `fields` on a bulk `create` or `delete` |
| `BULK_PATH_COLLISION` | The derived endpoint collides with a declared route |
| `BULK_UNSUPPORTED_TARGET` | The spec is generated for `drf` or `raw`. Only the development server and the `fastapi` target serve bulk routes |
