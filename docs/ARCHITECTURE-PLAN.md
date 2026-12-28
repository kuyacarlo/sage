Status: P1 URL ingest + P2 read surface landed in PR #1 (merged at `fa8dafb`, 2026-12-25). P3 proven 2026-12-25 on disposable Postgres 17 with live CHED 2026 listing URL + CMO 1 s2000 PDF URL, including corpus-style URL reuse.

Status: P1 URL ingest + P2 read surface implemented in commits `150bf94`, `35a9c5c`, `1d0a649`. P3 proven 2026-12-25 on disposable Postgres 17 with live CHED 2026 listing URL + CMO 1 s2000 PDF URL. Rewritten 2026-12-23 for kanban card `t_24f48e2b` after scope correction:
SAGE should take one CHED CMO source URL and make the government documents behind it
agent-readable. No heavy ingestion platform.

## The flow (minimal)

```
URL in ──► fetch gov docs ──► extract text ──► cmo_documents ──► MCP/HTTP read
```

1. **URL in.** One entry point: `POST /sources` with `{"url": "..."}` (MCP twin:
   `ingest_source(url)`). Accept:
   - a CHED year listing page (`https://legacy.ched.gov.ph/{year}-ched-memorandum-orders/`),
   - an index JSONL/CSV URL (`cmo_index.jsonl` / `.csv`),
   - a single CMO PDF URL.
   That is the only required input. No local paths, no extra configuration for the caller.
2. **Fetch.** Listing page → scrape CMO anchors (same rule as
   `ched-cmo-search/scripts/refresh-data.mjs`). Index → read rows. PDF → one document.
3. **Extract.** Download PDF bytes and reuse SAGE's existing `local_parser` (PyMuPDF text
   layer first, then Tesseract OCR). Text only, plain as the source gives.
4. **Store.** Use the existing `cmo_documents` table only:
   `cmo_reference` (PK), `academic_year`, `title`, `category`, `url`, `text`, `text_chars`,
   `source`, timestamps. Idempotent upsert by `cmo_reference`; skip rows with existing
   non-empty text unless `force=true`. No new tables, no migrations.
5. **Read.** Expose the documents to agents through the existing surfaces:
   - MCP tools: `ingest_source(url)`, `search_cmo(query, year_min?, year_max?, category?)`,
     `get_cmo(cmo_reference)` → metadata + full text (paginated by `offset/limit_chars`).
   - MCP resource: `cmo://{cmo_reference}` → the document text.
   - HTTP mirrors: `GET /commons/documents/search`, `GET /commons/documents/{cmo_reference}`.

## Rules

- SAGE reads the **government documents**, not Notion. Notion workspace building stays as-is.
- `cmo_records` (course-level) is untouched; no fabricated program/course rows.
- No `source_jobs`, no `cmo_document_chunks`, no tsvector GIN migration, no pgvector.
- Ingestion may run inside a FastAPI background task for multi-PDF listings; a single PDF
  returns its document directly. Keep a simple `status`/error in the response, not a job DB.
- Idempotent and safe: upsert keyed by `cmo_reference`; record per-document failures in the
  response summary; never touch the remote Supabase DB without explicit approval.

## What already exists (reuse)

- `sage/services/etl/cmo_corpus.py` — `iter_documents`, `ensure_cmo_documents_table`,
  `load_corpus_into_db`, `UPSERT_SQL` for `cmo_documents` (969 rows / 4.71M chars from the
  local corpus).
- `sage/services/etl/load_cmo_dataset.py` — index readers (`cmo_index.csv/jsonl`).
- `sage/services/etl/local_parser.py` — PDF text/OCR extraction.
- `sage/services/mcp_tools/server.py` — existing FastMCP tool registry.

## Build order (small)

- **P1 — URL ingest:** `sage/services/ingest/` fetch + adapter (listing/index/pdf) reusing
  `local_parser` and `cmo_documents` upsert; `POST /sources` + `ingest_source` MCP tool.
- **P2 — Read surface:** `search_cmo` + `get_cmo` + MCP resource/HTTP routes.
- **P3 — Proof:** ingest one CHED year listing URL and one single PDF URL into a disposable
  local Postgres; call `search_cmo`/`get_cmo`; re-run URL returns unchanged/skipped.

Done when: one URL in returns gov-document records and an MCP client can search and read
their text. That is the whole product surface.
