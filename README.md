# SAGE — study layer over CHED CMO data

SAGE is a **downstream study layer**. It does not own the CHED CMO corpus. A
separate upstream service (`ched-cmo-search` / kurso,
`https://kurso.kuyacarlo.dev`) owns the documents, OCR, full-text search, and
document reads. SAGE consumes that service and turns one CMO (or one class
syllabus) into a per-course study brief.

- **Not a Notion MCP app.** Legacy Notion code lives only in git history.
- **Not a corpus owner.** No ingest, OCR, or search index in this repo.
- **Not a syllabus fetcher.** A user-provided class syllabus is the alternate
  entry point.

## The chain

```
get CMO -> get courses (extracted, with provenance) -> get syllabus
        -> get topics -> study brief (overview + references/search links + starter prompt)
```

A class syllabus supplied by the user can enter the chain at "get syllabus"
without going through a CMO.

## Architecture in 10 lines

1. SAGE is FastAPI + FastMCP (`pyproject.toml`).
2. `sage/upstream` will hold a typed `CmoClient` for kurso.
3. `sage/extract` will hold deterministic extractors (courses, syllabus topics).
4. `sage/store.py` persists derived rows in Postgres (`asyncpg`).
5. `sage/migrations/001_init.sql` is the schema; migrations run on connect (`sage/database.py`).
6. `sage/models/study.py` is the typed data contract.
7. `sage/routers` will expose the HTTP surface.
8. `sage/mcp` will expose the MCP surface.
9. SAGE never returns a row whose `evidence` it cannot point at in the source.
10. Notion, if it returns, is an optional publish connector — never core.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Setup

```sh
cp .env.example .env        # fill in values; never commit .env
uv sync --dev               # install from uv.lock
# ensure Postgres is reachable (or: docker compose up -d db)
uv run uvicorn sage.main:app --host 0.0.0.0 --port 5463
```

Migrations in `sage/migrations/` are applied automatically when the app connects
to Postgres. `docker compose up -d` runs both `db` (postgres:17-alpine) and `web`.

> `sage/main.py` (the ASGI entrypoint) is **not in the tree yet** — the base
> commit is a skeleton. The uvicorn command above is the intended invocation and
> will work once `sage/main.py` lands.

### Environment

| Variable | Default | Purpose |
| --- | --- | --- |
| `DB_URL` | `postgresql://postgres:postgres@127.0.0.1:5432/sage` | Postgres DSN (required) |
| `KURSO_API_BASE_URL` | `https://kurso.kuyacarlo.dev` | Upstream CMO service |
| `KURSO_API_TIMEOUT_SECONDS` | `20` | Upstream request timeout |
| `ADMIN_KEY` | unset | Reserved for future maintenance endpoints |
| `HOST` / `PORT` | `0.0.0.0` / `5463` | Server bind |

## What exists today

| Piece | State |
| --- | --- |
| Postgres schema (`001_init.sql`) | Present |
| Typed models (`sage/models/study.py`) | Present |
| Store layer (`sage/store.py`) | Present |
| Settings + DB pool/migrations | Present |
| `CmoClient` (`sage/upstream`) | Not built (placeholder `__init__.py`) |
| Extractors (`sage/extract`) | Not built (placeholder `__init__.py`) |
| HTTP routers (`sage/routers`) | Not built (placeholder `__init__.py`) |
| MCP surface (`sage/mcp`) | Not built |
| `sage/main.py` | Not built |
| UI / design | **Pending user grilling** — no scaffold, no promises |
| Notion publish connector | Optional, later — not in core |

## Legacy snapshot

The prior Notion-MCP SAGE is preserved at tag `mlh-submission-2026`
(commit `6ebf445`). Read its README with
`git show mlh-submission-2026:README.md`. The data vocabulary worth preserving
is recorded in [`docs/LEGACY-DATA-FORMATS.md`](docs/LEGACY-DATA-FORMATS.md).
