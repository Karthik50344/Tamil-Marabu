# API notes

Envelope: `{success, message, data, meta?}`; errors `{success:false, message, error:{code, details[], request_id}}`.
Codes: `VALIDATION_ERROR 422 · UNAUTHORIZED/TOKEN_EXPIRED/INVALID_TOKEN/TOKEN_REVOKED 401 · FORBIDDEN/ESCALATION_BLOCKED 403 · NOT_FOUND 404 ·
CONFLICT/IN_USE/WORKFLOW_VIOLATION/FOUR_EYES_REQUIRED/PUBLICATION_BLOCKED 409 · PAYLOAD_TOO_LARGE 413 · RATE_LIMITED 429 · INTERNAL_ERROR 500`.
Pagination: `?page=&page_size=` (max 100) with `meta.{page,page_size,total,total_pages}` on collections. Singular/aggregate endpoints have no `meta`.
Request bodies reject unknown fields. `publication_status`, `published_at`, `created_by_id` and `verification_status = verified|reviewed` can only change through the workflow endpoints.

## Public
`/health{,/live,/ready}` · `/api/v1/system/version` · `/home{,/featured,/daily-poem,/recently-added}` · `/discover` · `/categories{,/slug}` · `/periods{,/slug}` · `/genres` ·
`/literature{,/slug,/slug/collections,/contents,/related,/authors}` · `/sections/{id}{,/contents}` · `/units/{id}{,/text,/translations,/explanations,/commentaries,/glossary,/sources,/related}` ·
`/authors{,/slug,/slug/works}` · `/search{,/suggestions,/advanced}`

## Authenticated reader
`/auth/{register,login,refresh,logout,logout-all,forgot-password,reset-password,verify-email,me}` · `/bookmarks` · `/reading-progress` (PUT = last-write-wins via `client_updated_at`) · `/reading-history` · `/notes`

## Admin (`/api/v1/admin`) and required permissions
| Area | Endpoints | Permission |
|---|---|---|
| Dashboard | `GET /dashboard` | `dashboard.read` |
| Literature | CRUD `/literature`; `POST /literature/{id}/{submit-review,approve,reject,publish,archive,restore}`; `POST /literature/{id}/cover` | read `literature.read` · write `literature.create/update/delete` · publish `literature.publish` · approve/reject `content.approve/reject` |
| Generic workflow | `POST /content/{entity_type}/{id}/{submit-review,approve,reject,publish,archive,restore}`, `GET …/revisions`, `POST /content/bulk-publish`, `GET /review/tasks` | as above; revisions/queue `content.review` |
| Taxonomy | CRUD `/categories /periods /genres /collections`, `PUT /collections/{id}/works` | `taxonomy.manage` |
| Structure | CRUD `/sections /units` | `literature.*` |
| Editions | CRUD `/text-versions` (no `original_text` updates), `/translations`, `/explanations`, `/commentaries`, `/glossary-entries`, `/unit-glossary` | `text.*`, `translation.*`, `explanation.*`, `commentary.*`, `glossary.manage` (+ `translation.approve` / `commentary.approve` to approve those types) |
| Authors, sources | CRUD `/authors`, `/sources`, `/citations` | `author.manage`, `source.create/update` |
| Daily poem | CRUD `/daily-poems`, `PUT /daily-poems/{id}/status` | `daily_poem.manage` |
| Users & roles | `/users`, `/users/{id}/roles`, `/contributors`, `/roles`, `/permissions` | `user.read/manage`, `role.read/manage` |
| Settings, audit | `/settings`, `GET /audit-logs` (read-only) | `settings.manage`, `audit.read` |
| Import / export | `POST /imports`, `GET /imports`, `POST /imports/{id}/commit|reject`, `GET /export` | `content.import` (+`content.approve` to commit), `content.export` |

Entity types: `literary_work, literary_section, literary_unit, text_version, translation, explanation, commentary, glossary_entry, author`.
