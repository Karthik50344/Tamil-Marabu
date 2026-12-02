# Architecture

## Layout
```
app/core/            config · database · security · logging · middleware · exceptions · pagination · rate_limit · permissions
app/modules/<x>/     models.py · schemas.py · service.py (+ dependencies.py where needed)
app/api/crud.py      declarative admin CRUD factory (permission + audit + revision on every route)
app/api/v1/endpoints thin route modules (auth, discovery, literature, reading, search, personal, admin_*, system)
app/integrations/    email (console/smtp/outbox) · storage (local / S3-compatible)
migrations/ seeds/ scripts/ tests/
```
Modules are grouped by domain rather than one folder per table (e.g. `content` holds text versions, translations, explanations,
commentaries and glossary) to avoid dozens of near-empty packages; boundaries are still explicit and each can be split out later.

## Significant decisions
| Decision | Why |
|---|---|
| Services commit explicitly; the session dependency only closes/rolls back | transactions are visible and atomic with their audit rows |
| Content workflow is generic over entity types (`review/registry.py`) | one tested state machine for works, units, text versions, translations, explanations, commentaries, glossary, authors |
| `original_text` immutable (API + DB trigger), corrections = new versions | preservation requirement; `original_text_sha256` allows integrity checks |
| Published-only `search_documents` table, rebuilt on publish/archive/edit | public search can never leak drafts; normalized text kept apart from display text |
| Postgres `simple` FTS + `pg_trgm` (+ Python-side NFC/zero-width/Tamil-digit normalization) | verified on Tamil Unicode; no stemmer is assumed for Tamil. Normalizer is configurable (`SearchNormalizer`) |
| Polymorphic `content_citations(entity_type, entity_id)` | one citation mechanism for every content type; integrity of the target is enforced in the service layer (documented trade-off) |
| Access tokens carry `token_version` | immediate invalidation on logout-all / role change / password reset without a token blacklist |
| Collections (Ettuthogai, …) are reference data with a direct `publication_status`, outside the review workflow | they hold names only; the works inside still need review. Seeded works are drafts flagged `awaiting_source` |
| Seed data = names + classification only | no invented text, authors, dates or citations; periods carry `dating_certainty = uncertain` and no years |
| In-process background-task helper, no queue | nothing yet needs one (daily poem is date-gated at query time); see `core/tasks.py` |

## Not implemented / deliberate limits
* `user_collections` (personal collections) were marked "if needed" and are not built; bookmarks, notes, progress and history are.
* Scheduled publication of works at a future time (only the daily poem is date-gated).
* Redis-backed caching (Redis is used only for optional rate limiting).
* No Tamil morphological analysis; search is token/prefix/substring/trigram based.

## ER diagram
```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : grants
  roles ||--o{ role_permissions : has
  permissions ||--o{ role_permissions : in
  users ||--o| user_profiles : has
  users ||--o{ refresh_tokens : sessions
  users ||--o{ password_reset_tokens : resets

  literature_categories ||--o{ literature_categories : parent
  literature_categories ||--o{ work_categories : classifies
  literary_works ||--o{ work_categories : in
  literary_periods ||--o{ literary_works : dates
  genres ||--o{ work_genres : tags
  literary_works ||--o{ work_genres : has
  authors ||--o{ work_authors : attributed
  literary_works ||--o{ work_authors : has
  literary_collections ||--o{ collection_works : groups
  literary_works ||--o{ collection_works : in

  literary_works ||--o{ literary_sections : contains
  literary_sections ||--o{ literary_sections : parent
  literary_works ||--o{ literary_units : contains
  literary_sections ||--o{ literary_units : groups

  literary_units ||--o{ text_versions : editions
  text_versions ||--o{ text_versions : supersedes
  literary_units ||--o{ translations : translated
  literary_units ||--o{ explanations : explained
  literary_units ||--o{ commentaries : commented
  literary_units ||--o{ literary_unit_glossary : uses
  glossary_entries ||--o{ literary_unit_glossary : defines
  languages ||--o{ translations : target
  source_editions ||--o{ content_citations : cited
  source_editions ||--o{ text_versions : from

  content_revisions }o--|| users : by
  content_review_tasks ||--o{ content_approvals : decisions
  literary_units ||--o{ daily_poems : scheduled
  users ||--o{ bookmarks : owns
  users ||--o{ reading_progress : owns
  users ||--o{ reading_history : owns
  users ||--o{ personal_notes : owns
  users ||--o{ audit_logs : acts
  users ||--o{ import_jobs : uploads
```
`content_revisions`, `content_review_tasks`, `content_approvals`, `content_citations` and `audit_logs` reference content polymorphically via `(entity_type, entity_id)`.
`search_documents` is a derived, published-only index (not shown).
