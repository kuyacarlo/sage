# SAGE — study layer over CHED CMO data

Live: <https://sage.kuyacarlo.dev> (`/` landing, `/workspace` study workspace).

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
2. `sage/upstream/cmo.py` holds the typed `CmoClient` for kurso.
3. `sage/extract` holds deterministic extractors (CMO courses, syllabus topics).
4. `sage/store.py` persists derived rows in Postgres (`asyncpg`).
5. `sage/migrations/001_init.sql` is the schema; migrations run on connect (`sage/database.py`).
6. `sage/models/study.py` is the typed data contract.
7. `sage/routers/study.py` exposes the HTTP surface under `/api`.
8. `sage/mcp/server.py` exposes the MCP tools/resources (mounted at `/mcp-server`).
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
| Postgres schema (`001_init.sql`) | Implemented |
| Typed models (`sage/models/study.py`) | Implemented |
| Store layer (`sage/store.py`) | Implemented |
| Settings + DB pool/migrations | Implemented |
| `CmoClient` (`sage/upstream/cmo.py`) | Implemented (unit-tested with `httpx.MockTransport`) |
| Extractors (`sage/extract`) | Implemented (deterministic, provenance-first) |
| HTTP routers (`sage/routers/study.py`) | Implemented under `/api` |
| MCP surface (`sage/mcp/server.py`) | Implemented (8 tools + `cmo://` resource) |
| `sage/main.py` | Implemented (`/health`, `/`, `/api`, `/mcp-server`) |
| Upstream cache | read-through `upstream_documents` snapshot; serves programs/docs when kurso is unavailable |
| Tests | 33 offline tests passing (`pytest -q`) |
| UI | Landing at `/`, study workspace at `/workspace` (static HTML/CSS/JS, Oxford Academe design system) |
| Notion publish connector | Optional, later — not in core |

### HTTP API

- `GET /api/programs?q=&limit=` — upstream CHED curriculum-program search for the program picker
- `GET /api/search?q=&year=&category=&limit=` — upstream CMO search
- `GET /api/cmo/{id_or_reference}` — CMO document from upstream
- `GET /api/cmo/{id_or_reference}/courses?refresh=` — extract/cached courses
- `GET /api/courses/{id}` / `/topics` / `/syllabi`
- `GET|POST /api/courses/{id}/study-brief` — overview + references + starter prompt
- `POST /api/syllabi` — register a user-provided syllabus; `GET /api/syllabi/{id}`

### MCP tools

`search_programs`, `search_cmo`, `get_cmo`, `get_courses`, `get_course`,
`get_topics`, `upload_syllabus`, `get_syllabus`, `get_study_brief`, plus the
`cmo://{id_or_reference}` resource.

## Legacy snapshot

The prior Notion-MCP SAGE is preserved at tag `mlh-submission-2026`
(commit `6ebf445`). Read its README with
`git show mlh-submission-2026:README.md`. The data vocabulary worth preserving
is recorded in [`docs/LEGACY-DATA-FORMATS.md`](docs/LEGACY-DATA-FORMATS.md).
