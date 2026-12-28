# SAGE (formerly notion-mcp)

## Function List
- Notion API server with MCP (Model-Context-Protocol) interface
- Content retrieval and update via natural language commands
- Page and database query abstraction
- Content collection management and schema enforcement
- Rate limiting and authentication middleware
- Export/import functionality for Notion workspaces

## Tech Stack
- Language: Python
- Framework: FastAPI, Starlette
- Build/Deploy: uvicorn, Docker, Cloudflare Workers
- DB/Storage: PostgreSQL, Notion API
- Other: .git repo; public canonical GitHub kuyacarlo/sage, personal Forgejo index kuyacarlo/sage, Notion integration token; MLH submission locked on branch/tag submission/mlh-submission-2026 at 6ebf445

## Current Status
- State: active prototype
- Last known working: API endpoints for page query and content update functional; forgejo remote configured
- Blockers: Authentication/authorization scheme, rate limiting, CMS schema finalization
- Repo ownership: kuyacarlo

## Location
- sorted/projects/sage (symlink notion-mcp kept)

## Dedup Candidate
- no — unique Notion MCP server

## Merge Target
- merged 2026-12-25: public canonical repo GitHub kuyacarlo/sage; personal index Forgejo kuyacarlo/sage; submission locked at 6ebf445