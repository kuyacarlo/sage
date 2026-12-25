# SAGE architecture

Status: implemented backend + static UI at `rearchitect` (core chain, tests,
landing page, program-first study workspace). The LLM enrichment layer is
deliberately not built yet; extraction stays deterministic and provenance-first.

## Components and boundaries

| Concern | Owner | Where |
| --- | --- | --- |
| CMO document corpus, OCR, full-text index, search, document reads | Upstream `ched-cmo-search` / kurso | `https://kurso.kuyacarlo.dev` (Cloudflare Worker + D1) |
| Derived course rows, syllabi, topics, study briefs, extraction runs | SAGE | Postgres (`001_init.sql`) |
| CMO -> courses extraction with evidence | SAGE | `sage/extract/courses.py` |
| Syllabus parsing (user-provided text) | SAGE | `sage/extract/syllabus.py` |
| Study-brief composition | SAGE | `sage/services/study.py` |
| HTTP API | SAGE | `sage/routers/study.py` |
| MCP server | SAGE | `sage/mcp/server.py` |
| Notion publishing (optional connector, later) | SAGE (not core) | none — do not add Notion code to core |

SAGE holds **no** `cmo_documents`, `programs`, or `curriculum_topics` corpus
tables any more. The only upstream contract SAGE needs is the typed
`CmoClient` (HTTP, `httpx`, timeout `KURSO_API_TIMEOUT_SECONDS`).

### Upstream endpoints (verified live 2026-12-25)

| Call | Returns |
| --- | --- |
| `GET {base}/api/v1/search?q=...` | `{items: [...], meta: {...}, notice: "..."}`; each item has `id`, `cmo_reference`, `year`, `title`, `score`, ... |
| `GET {base}/api/v1/documents?limit=&offset=&year=&category=` | `{items: [{id, cmo_reference, year, title, category, source_url, url}], meta: {count, total, ...}}` |
| `GET {base}/api/v1/documents/{id}` | `id, cmo_reference, year, title, category, source_url, url, fulltext_url, text_length, markdown, notice` — maps to `CmoDocument` |
| `GET {base}/api/fulltext/cmo/{id}` | `{text: "..."}` |

Upstream may be re-architected; treat responses as provisional and verify on
`KURSO_API_BASE_URL` before relying on a field. The `notice` field says OCR text
and relevance scores may contain errors and to verify against `source_url`.

## Flow

Entry point A — CMO:

```
search/select CMO (upstream)
  -> fetch CmoDocument by id (upstream)
  -> extract courses with evidence (local)         -> courses rows + extraction_run
  -> get topics for a course
       from CMO text (local)  or  from a user-provided syllabus (local)
  -> compose study brief: overview + references/search links + starter prompt
```

Entry point B — user-provided class syllabus:

```
SyllabusCreate(text, title?, source_filename?, course_hint?, course_id?)
  -> resolve or create course (store.ensure_course_for_syllabus)
  -> save syllabus (store.save_syllabus, sha256 content_hash)
  -> parse topics (local)                           -> topics rows + extraction_run
  -> compose study brief
```

## Data model

Tables from `sage/migrations/001_init.sql`. Models in `sage/models/study.py`.

| Table | Key columns | Notes |
| --- | --- | --- |
| `courses` | `id`, `source` (`cmo` \| `syllabus`), `cmo_reference`, `program_code`, `course_code`, `course_title`, `units`, `classification`, `year_level`, `semester`, `competency_tags text[]`, `evidence`, `upstream_document_id`, `extraction_run_id` | Unique identity: `(source, coalesce(cmo_reference,''), coalesce(course_code,''), lower(course_title))` |
| `syllabi` | `id`, `course_id` (nullable FK), `raw_text`, `title`, `source_filename`, `course_code`, `course_title`, `content_hash` | `content_hash = sha256(raw_text)` |
| `topics` | `id`, `course_id` (FK cascade), `syllabus_id` (FK set null), `topic_order`, `topic_name`, `competency`, `summary`, `study_prompt`, `source`, `evidence` | `replace_topics` swaps one `(course, source[, syllabus])` slice atomically |
| `study_briefs` | `course_id` (PK, FK cascade), `overview`, `refs jsonb`, `starter_prompt`, `source_hash`, `updated_at` | One brief per course; upsert on `course_id` |
| `extraction_runs` | `id`, `kind`, `input_hash`, `extractor`, `status`, `diagnostics jsonb` | Audit trail for every extraction attempt |
| `upstream_documents` | `id`, `cmo_reference`, `title`, `year`, `category`, `source_url`, `document_url`, `markdown`, `fetched_at` | Read-through cache of upstream kurso documents for outage resilience |

`upstream_document_id` holds the kurso document `id` (UUID string). `refs` is a
list of `Reference {label, url, kind}`; `kind` defaults to `upstream`.
`extraction_runs.status` is `ok` when rows were produced, `empty` when the
extractor returned nothing (see `store.save_cmo_courses`).

## Extraction and provenance guarantees

- **Never fabricate a row.** If the extractor finds nothing, no `courses` or
  `topics` row is written, and the run is recorded with `status = empty`.
- **Every extracted row carries evidence.** `ExtractedCourse.evidence` and
  `ExtractedTopic.evidence` hold the source snippet or locator from the CMO
  document or the syllabus text. The column is nullable (`str | None`) by
  schema, but extractors must populate it and tests should assert it; a row
  without evidence is untrusted.
- **Source is explicit.** `source` is `cmo` or `syllabus`; rows from a syllabus
  set `syllabus_id` so the two slices can coexist and be replaced separately.
- **Re-runs are auditable.** Each extraction records an `extraction_runs` row
  with `kind`, `input_hash`, `extractor`, `status`, `diagnostics`. Course rows
  link back through `extraction_run_id`.
- **Identity is idempotent.** Course upsert matches on
  `(source='cmo', cmo_reference, course_code, lower(course_title))`; topic
  replacement deletes only its own slice.
- **Citations stay attached.** Study brief `source_hash` records the input
  digest; `references` carry upstream URLs plus search links.

## API and MCP surface

| Step | MCP tool | HTTP | Backed by |
| --- | --- | --- | --- |
| Program picker | `search_programs` | `GET /api/programs` | upstream `CmoClient.search`/`list_documents` (curriculum_program) |
| Search CMO | `search_cmo` | `GET /api/search` | upstream `CmoClient.search` |
| Get CMO | `get_cmo` | `GET /api/cmo/{id_or_reference}` | upstream `CmoClient.resolve` |
| Get courses (extract/cache) | `get_courses` | `GET /api/cmo/{id_or_reference}/courses` | `sage/extract/courses.py` + `store.save_cmo_courses` |
| Get one course | `get_course` | `GET /api/courses/{id}` | `store.get_course` |
| Add syllabus | `upload_syllabus` | `POST /api/syllabi` | `sage/extract/syllabus.py` + `store.save_syllabus` |
| Get syllabus | `get_syllabus` | `GET /api/syllabi/{id}` | `store.get_syllabus` + topics |
| Get topics | `get_topics` | `GET /api/courses/{id}/topics` | `store.list_topics` (syllabus preferred, CMO/baseline fallback) |
| Study brief | `get_study_brief` | `GET\|POST /api/courses/{id}/study-brief` | `sage/services/study.py` + `store` |

MCP resource: `cmo://{id_or_reference}` returns the upstream markdown (or
fulltext when markdown is absent). MCP is mounted at `/mcp-server`.

## Module map

| Path | Role | Current state |
| --- | --- | --- |
| `sage/config.py` | `Settings` (`DB_URL`, `KURSO_API_BASE_URL`, `KURSO_API_TIMEOUT_SECONDS`, `ADMIN_KEY`, `HOST`, `PORT`) | Implemented |
| `sage/database.py` | `asyncpg` pool, `Database.run_migrations()` applies `sage/migrations/*.sql` once via `schema_migrations` | Implemented |
| `sage/store.py` | All Postgres reads/writes for courses, syllabi, topics, briefs, runs | Implemented |
| `sage/models/study.py` | Pydantic contract: `CmoDocument`, `ExtractedCourse`, `Course`, `ExtractedTopic`, `Topic`, `ParsedSyllabus`, `SyllabusCreate`, `Syllabus`, `Reference`, `StudyBrief` | Implemented |
| `sage/migrations/001_init.sql` | Schema above | Implemented |
| `sage/upstream/cmo.py` | Typed `CmoClient` over kurso HTTP endpoints, with `httpx.MockTransport` tests | Implemented |
| `sage/extract/courses.py` | Deterministic CMO course extraction (tables, code lines, unit lines, program-of-study tokens) with effort diagnostics | Implemented |
| `sage/extract/syllabus.py` | Deterministic syllabus metadata + ordered topic parser | Implemented |
| `sage/services/study.py` | Orchestration: extract -> store -> brief composition | Implemented |
| `sage/routers/study.py` | HTTP API under `/api` | Implemented |
| `sage/mcp/server.py` | FastMCP tools + `cmo://` resource | Implemented |
| `sage/main.py` | ASGI entrypoint (`sage.main:app`); DB connect on startup, MCP mounted at `/mcp-server`, static UI at `/` and `/workspace` | Implemented |
| `sage/static/` | Landing page, program-first study workspace, Oxford Academe CSS tokens, JS wiring | Implemented, Playwright/axe proven |
| `sage/security.py` | Sliding-window upload rate limiter, body-size guard, security headers | Implemented |
| `tests/` | pytest suite (`asyncio_mode = "auto"`, offline; disposable Postgres proof script is external) | 33 tests passing |

### Extraction limits (known)

The CMO course extractor is deliberately conservative. It reads markdown
tables, explicit `CODE — Title` / `Title N units` lines, explicit
`CODE N UNITS` tokens in flattened programs of study, and prose-style
`Course Title` / `Course Name` specification lines in CHED PSG annexes (for
example CMO No. 74 s2017 BEEd yields 24 courses). OCR noise still survives in
some taxonomy titles; anything unparsed is reported in diagnostics rather than
guessed. Improving structured curriculum extraction (and optional grounded
LLM extraction) is the next product step.

## Out of scope / optional

- **UI**: served as static files from `sage/static/` at `/` (landing) and
  `/workspace` (program-first study workspace), using the Oxford Academe tokens
  in `sage/static/styles.css`. Backed by `/api/programs`,
  `/api/cmo/{id}/courses`, `/api/courses/{id}/topics`,
  `/api/courses/{id}/study-brief`, and `POST /api/syllabi`.
- **Notion**: optional publish connector later; no Notion code in core.
- **Corpus ingest / OCR / FTS**: upstream only.
- **LLM topic expansion**: legacy used Vultr `Qwen2.5-Coder-32B-Instruct`. Any
  LLM use in SAGE must still attach evidence and must not emit rows not grounded
  in source text; see `docs/LEGACY-DATA-FORMATS.md` for the legacy prompt.
