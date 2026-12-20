# HANDOFF/claim — t_d6b4c216 SAGE re-architect → CHED CMO dataset

Run 4 (2026-12-21, orchestrator pass after runs 2/3 were reclaimed/timeout).
This pass did **salvage + decomposition only**; no product code was changed or committed.

## 1. Salvage inventory (measured, not remembered)

Workspace: `/home/kaoru/Desktop/sorted/projects/notion-mcp` (shared `dir` workspace).

`git status` at salvage time:
```
On branch main
Your branch is behind 'origin/main' by 1 commit, and can be fast-forwarded.
Changes not staged for commit:
	modified:   sage/services/etl/seeder.py
Untracked files:
	HANDOFF.md
	sage/services/etl/load_cmo_dataset.py
```
HEAD = `38347cf` (signed, GPG good, kuyacarlo). Nothing was committed by prior runs.

### Real artifacts left by prior runs (preserved, copied to this dir as `.bak`)

| Artifact | What it does | State |
|---|---|---|
| `sage/services/etl/load_cmo_dataset.py` (10,843 B, untracked) | Reads the local CHED CMO index (CSV+JSONL, 970 rows) and upserts mapped rows into `cmo_records`. Has `csv_rows/jsonl_rows/all_rows/map_row_to_record/load_dataset_into_db/seed_from_dataset/get_dataset_stats` + `__main__` CLI. | Compiles; **never run against a DB in this workspace** |
| `sage/services/etl/seeder.py` (modified) | Adds `seed_from_dataset()` / `get_dataset_stats()` re-exports and docstrings. | **BROKEN**: `seed_from_dataset` is imported then shadowed by a same-named function that calls itself → infinite recursion. Also imports `FailedExtraction` unused, and drops the `PROGRAMS_UPSERT_SQL` constant in favour of an inline SQL string. |
| `HANDOFF.md` (untracked) | Project inventory note (function list, stack, status, blockers). | Not this task's; predates the run. Do not commit blindly. |

Copies of the touched files are in this directory as `*.bak` for reference.
The live files were **left as found** (not reverted) so no prior work is lost.

## 2. Environment facts established this run

- Dataset: `/home/kaoru/Desktop/Data/cmo/ched-cmo-search/ched-cmo-data/data/cmo_index.{csv,jsonl}`
  → CSV 970 lines (969 rows + header), JSONL 969 rows. Columns: `year, cmo_no, cmo_reference,
  title, category, url, file_size_bytes, page_count, is_ocr_needed, is_corrupted, status`.
  Note: **this is a CMO document index, not a course curriculum** — there are no course codes,
  year levels or semesters in it. `map_row_to_record` therefore synthesizes `course_code`
  from `cmo_no` and uses `year` as `program_code`, which is semantically wrong for
  `cmo_records` (see decision D1 below).
- DB: `SUPABASE_DB_URL` in `.env` points at the remote Supabase pooler
  `db.wcgfjuxjqivduehcnhfm.supabase.co:5432` (credential redacted here).
  A local Postgres also listens on `127.0.0.1:55432`. **Writes to the remote DB are a live-system
  action** and need explicit approval before a seeding lane runs for real.
- Git: `origin` = `github.com/kuyacarlo/sage-mcp.git`; `forgejo`/`sage-mcp` remotes mirror it.
  `commit.gpgsign=true`, signingkey `4A987C0AE7A8B422`, profile `kuyacarlo`.
  `git profile use kuyacarlo` before any commit.
- Tooling on PATH: `dispatch-worker`, `devin`, `hermes-dispatch`, `lane-fleet`.
- No `tests/` directory and no pytest suite in the repo; only `debug/*.py` scratch scripts.
  Any "tests pass" claim for this repo has to name what was actually run.
- `.venv/` exists (python 3.11).

## 3. Decisions carried forward

- **D1 (scope correction):** The CHED index rows are CMO *documents*, not curriculum courses.
  Loading them into `cmo_records` (which requires `course_code`/`course_title`/`competency_tags`)
  conflates two models. The re-architecture must decide the target schema first
  (`cmo_documents` vs reusing `cmo_records`) before any real seeding runs.
- **D2 (no remote writes without approval):** Seeding against the Supabase URL is a live-system
  mutation. Child lanes must use a local/disposable DB (e.g. `127.0.0.1:55432`) or stop and ask.
- **D3 (fix before extending):** `seeder.py`'s self-recursive `seed_from_dataset` must be repaired
  (or deleted) before new work is layered on it.
- **D4 (no push):** The card authorizes no push. Commits stay local unless a human asks.

## 4. Decomposition (child cards)

See the parent card's completion summary for the created child ids. Lanes were split so each is
independently reviewable and ≤ 2700 s: schema decision → dataset loader repair → seeder repair →
API surface → local-DB proof. Destructive/live steps are dependent children.
