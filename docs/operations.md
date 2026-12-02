# Operations

## Environments
| | development | testing | staging / production |
|---|---|---|---|
| `APP_ENV` | development | testing | staging / production |
| Settings validation | lenient | lenient | **refuses** debug, placeholder/short secrets, placeholder DB creds, `*` CORS, non-JSON logs |
| API docs | on | on | off (unless `DEBUG`) |
| Rate limiting | on (memory) | off in tests | on; set `REDIS_URL` for multi-worker/instance accuracy |

## Local development
See README quick start. Run tests with `pytest` (rebuilds `TEST_DATABASE_URL` from migrations). Postgres 15+ is required.

## Docker-based development
`docker-compose.yml` runs `db` (no host port), `api`, one-shot `migrate`, optional `redis` (`--profile redis`). Secrets are required from the environment (`POSTGRES_PASSWORD`, `JWT_SECRET_KEY`) — nothing is hardcoded.

## Staging / production
1. Build and push the image; provide secrets through your platform's secret store (never in the image or repo).
2. **Run migrations once per release** as a separate step before rolling out workers: `python -m scripts.run_migrations` (or `docker compose run --rm migrate`). Workers never migrate themselves.
3. First deploy only: `python -m seeds.seed` (idempotent reference data) then `python -m scripts.create_admin`. Never run `--development` seeds in production (refused).
4. Run behind a TLS-terminating proxy; set `TRUST_PROXY_HEADERS=true` only if the proxy overwrites `X-Forwarded-For`. Add HSTS/CSP at the proxy.
5. Probes: liveness `/health/live`, readiness `/health/ready` (checks DB + migration presence; Redis shown as optional). Graceful shutdown: SIGTERM → uvicorn drains for 20 s.
6. Workers: `WEB_CONCURRENCY` (default 2). Each worker has its own pool (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`); keep workers × pool below Postgres `max_connections`.
7. Rollback: `alembic downgrade -1` only if the release's migration has a safe downgrade (review the script); prefer restoring a backup for destructive changes.
8. After bulk data changes made outside the API: `python -m scripts.reindex_search`.

### Migration workflow
`alembic revision --autogenerate -m "…"` → read and edit the generated script (extensions, triggers and data backfills are hand-written) → `alembic upgrade head` locally → `pytest` (includes fresh→head, previous→head and downgrade round-trip tests) → commit. Never edit a migration that has been applied elsewhere; add a new one.

## Backup & restore (PostgreSQL)
```bash
# nightly logical backup (custom format, compressed)
pg_dump --format=custom --no-owner --file=tamil_marabu_$(date +%F).dump "$DATABASE_URL_SYNC"
# restore into an empty database
createdb tamil_marabu_restore
pg_restore --no-owner --dbname=tamil_marabu_restore tamil_marabu_2026-11-27.dump
python -m scripts.check_database          # with DATABASE_URL pointing at the restored DB
python -m scripts.reindex_search          # optional: rebuild the derived search index
```
Also back up the uploads volume / bucket (cover images). For point-in-time recovery use WAL archiving (e.g. pgBackRest/WAL-G) on managed Postgres. Test restores regularly. Keep `audit_logs` in every backup — it is append-only by design.

## Observability
JSON logs to stdout with `timestamp, level, environment, app, module, message, request_id, correlation_id, user_id, http_method, path, status, duration_ms`.
Passwords, JWTs, bearer headers and e-mail addresses are redacted; request bodies and personal notes are never logged. Send `X-Request-ID` (8–64 safe chars) to correlate; it is echoed in the response and in error bodies.
