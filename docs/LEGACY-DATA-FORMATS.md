# Legacy data formats — notion-mcp SAGE (reference only)

**History, not current architecture.** SAGE v0.1 was a Notion-MCP workspace
builder. Its corpus, Notion, OAuth, ETL, and sensor code are deleted per the
re-architecture (`decisions.md`, 2026-12-25). This file records the *data
vocabulary* carried forward as SAGE's contract, plus the MCP surface that was
kept, renamed, or removed.

Sources (read-only, tag `mlh-submission-2026` / `6ebf445`):

- `git show mlh-submission-2026:sage/models/cmo.py` — `CMORecord`
- `git show mlh-submission-2026:sage/services/mcp_tools/workspace.py` — `expand_topics_for_course`
- `git show mlh-submission-2026:sage/services/mcp_tools/server.py` — MCP tools/resources
- `git show mlh-submission-2026:sage/services/mcp_tools/commons.py` — `get_commons_tree`
- `git show mlh-submission-2026:sage/services/agent.py` — `SAGE_SYSTEM_PROMPT`, tool schema

## 1. `CMORecord` (kept as field vocabulary)

Pydantic model in `sage/models/cmo.py` (legacy). Constraints as written:

| Field | Type / constraint |
| --- | --- |
| `id` | `UUID` |
| `program_code` | `str` |
| `cmo_reference` | `str \| None` |
| `academic_year` | `str \| None` |
| `classification` | `str \| None` — comment: `core_gened, shared_major, program_specific, elective` |
| `year_level` | `int \| None`, `ge=1, le=5` |
| `semester` | `int \| None`, `ge=1, le=4` |
| `course_code` | `str` |
| `course_title` | `str` |
| `competency_tags` | `list[str]`, `min_length=1, max_length=4` |
| `source` | `str = "ched_cmo"` |
| `created_at` | `datetime` |
| `embedding` | `list[float] \| None` |

`CMORecordCreate` mirrors the same fields without `id`/`created_at`, with
`embedding: None`. `FailedExtraction` carried `program_code`, `raw_data`,
`error_message`, `created_at`.

Carried into `sage/models/study.py` today as: `ExtractedCourse` (extraction
result), `Course` (stored row), with `source` now `cmo` | `syllabus`,
`evidence` added, `upstream_document_id` added, and no `embedding`. The legacy
`competency_tags` limit of 4 is not enforced on current `Course.competency_tags`
(an unconstrained list).

## 2. `curriculum_topics` and topic expansion

Legacy read query in `expand_topics_for_course` (workspace.py):

```sql
SELECT topic_name as topic, competency, summary, study_prompt
FROM curriculum_topics
WHERE course_code = $1
ORDER BY topic_order
```

Fields implied by that query and its writers: `topic_name`, `competency`,
`summary`, `study_prompt`, `topic_order`, `course_code`. **The DDL lived
outside the repo (managed in Supabase) — `OPEN`: exact column types/constraints.**
Current SAGE stores the equivalent shape in `topics` with `topic_order`,
`topic_name`, `competency`, `summary`, `study_prompt` plus `source`,
`syllabus_id`, `evidence`.

### Expansion JSON contract (legacy, verbatim)

System prompt used for LLM fallback when no predefined topics existed:

```
You are a curriculum expert. Given a university course and its competency areas, generate specific study topics.
Respond ONLY with valid JSON. No markdown, no preamble.

Output schema:
[
  {
    "topic": "specific topic name",
    "competency": "which competency tag this belongs to",
    "summary": "2 sentence explanation of this topic",
    "study_prompt": "one focused question to guide studying"
  }
]

Rules:
- Generate 2-4 topics per competency tag
- Topics must be specific, not generic
- topic names should sound like actual lecture titles
- summary must be beginner-friendly
- study_prompt must be one actionable question
```

User message: `Course: {course_title}\nCompetencies: {', '.join(competency_tags)}`.
Model: `Qwen2.5-Coder-32B-Instruct`, `temperature: 0.3`. Response handling:
strip to first `\[.*\]` via regex, `json.loads`, then coerce any unknown
`competency` to the first valid tag. On any exception the legacy fallback was
one placeholder topic per tag:
`{"topic": str(tag), "competency": str(tag), "summary": "", "study_prompt": ""}`.

Note for current SAGE: the legacy fallback fabricated rows (empty summary/prompt
from the tag alone). Current extraction guarantees (see `ARCHITECTURE.md`) say
do not write ungrounded rows; if kept, treat placeholders as extraction runs
with `status = empty` rather than stored topics.

## 3. MCP surface: kept, renamed, deleted

Legacy `server.py` registered the following. Disposition for the rebuilt SAGE
(planned MCP layer in `sage/mcp`):

| Legacy name | Kind | Disposition |
| --- | --- | --- |
| `search_cmo(query, year_min, year_max, category)` | tool | Kept — now calls upstream `/api/v1/search` via `CmoClient` |
| `get_cmo(cmo_reference, offset, limit_chars)` | tool | Kept — now upstream `/api/v1/documents/{id}` + fulltext |
| `cmo://{cmo_reference}` resource | resource | Kept as a proxied upstream read; no local document store |
| `get_commons_tree(program_code, year_level, semester)` | tool | Replaced by `get_courses` (reads SAGE `courses`, not Ghost Commons; no background seeding) |
| `ingest_source(url, force)` | tool | Deleted — corpus ingest belongs to upstream |
| `commons://programs`, `commons://topics` | resources | Deleted — no local registry |
| `create_semester_tree` | tool | Deleted — Notion workspace builder |
| `breakdown_task` | tool | Deleted — Notion task sensor lane |
| `get_weekly_load`, `block_calendar_slot`, `get_dismissed_blocks` | tools | Deleted — burnout/calendar sensor lane |
| `sage_system_prompt`, `breakdown_system_prompt` | prompts | Deleted — assistant prompts attached to the legacy agent |

### Legacy `get_commons_tree` response shape (for migration reference)

```json
{
  "program_code": "BSCPE",
  "year_level": 2,
  "semester": 1,
  "courses": [{"course_code": "...", "course_title": "...", "competency_tags": ["..."], "cmo_reference": "..."}],
  "total_courses": 1,
  "seeding_status": "ready"
}
```

When no rows existed it kicked off `seed_program(...)` and returned
`seeding_status: "seeding_in_progress"`, and the agent was told to ask the user
to retry in 30-60 s. Both the seeding trigger and the status are gone in the new
design: `get_courses` returns stored rows for a `cmo_reference` or course, and
extraction is an explicit request that records a run.

## 4. Study prompt tone and persona (legacy reference)

`SAGE_SYSTEM_PROMPT` (agent.py) rules worth carrying into any new prompt copy:

- Call the read step before the build step; build in one session once data is ready.
- Summarize results in plain language; be encouraging, not clinical.
- Never mention token limits, API calls, or errors.
- Use "we" language ("We built your semester"), not "I created".
- `program_code` always UPPERCASE (`BSCPE`, `BSIT`, `BSCS`, `BSECE`, `BSIE`).
- Tone: "supportive, direct, peer-level. Senior student helping a junior — not
  a chatbot, not a professor."

Legacy `TOOLS_SCHEMA` (agent.py) was a hand-written JSON function schema for the
six tools above; with the tool list reduced, any remaining prompt tool schemas
must match the new MCP tools and nothing else.

## 5. What was deleted wholesale

Notion OAuth/encryption, `sage/services/notion.py`, Notion routers, `etl/`
(corpus scraping, DocumentAI, `gaffa`, `load_cmo_dataset`), `ingest/`, the
`cmo_records` / `programs` / `curriculum_topics` corpus tables (now upstream
kurso), the static web UI, and the `HANDOFF/claim/*` backups. See the
`mlh-submission-2026` tag for the full legacy tree.
