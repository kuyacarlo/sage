#!/usr/bin/env python3
"""Seed SAGE's upstream_documents read-through cache from a kurso snapshot.

Usage: python scripts/cache_kurso_snapshot.py /path/to/snapshot

The snapshot directory is expected to contain:
  cmo_index.jsonl
  downloads/<year>/<stem>.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sage import store  # noqa: E402
from sage.database import db  # noqa: E402

CMO_ID_NAMESPACE = uuid.UUID("3f1f6a9e-8b6d-4c70-9f19-2a7b5d0c8e11")
KURSO_BASE = "https://kurso.kuyacarlo.dev"


def cmo_id_for(source_url: str) -> str:
    return str(uuid.uuid5(CMO_ID_NAMESPACE, f"ched-cmo:{source_url}"))


def derive_markdown_path(record: dict, root: Path) -> Path:
    pathname = urlparse(record["url"]).path
    filename = unquote(pathname.rsplit("/", 1)[-1])
    stem = re.sub(r"\.[^.]+$", "", filename)
    return root / "downloads" / str(record["year"]) / f"{stem}.md"


def strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        match = re.match(r"^---\r?\n.*?\r?\n---\r?\n?", text, re.S)
        if match:
            return text[match.end() :]
    return text


async def seed(root: Path) -> tuple[int, int]:
    index_path = root / "cmo_index.jsonl"
    records = [
        json.loads(line)
        for line in index_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    await db.connect()
    seeded = 0
    missing = 0
    try:
        for record in records:
            markdown: str | None = None
            md_path = derive_markdown_path(record, root)
            if md_path.is_file():
                markdown = strip_frontmatter(md_path.read_text(encoding="utf-8"))
            else:
                missing += 1
            doc_id = cmo_id_for(record["url"])
            try:
                year = int(record["year"])
            except (TypeError, ValueError):
                year = None
            await store.cache_upstream_document(
                id=doc_id,
                cmo_reference=str(record["cmo_reference"]),
                title=str(record["title"]),
                year=year,
                category=record.get("category"),
                source_url=record["url"],
                document_url=f"{KURSO_BASE}/api/v1/documents/{doc_id}",
                markdown=markdown,
            )
            seeded += 1
    finally:
        await db.disconnect()
    return seeded, missing


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot_dir", type=Path)
    args = parser.parse_args()
    seeded, missing = asyncio.run(seed(args.snapshot_dir))
    print(json.dumps({"seeded": seeded, "missing_markdown": missing}))


if __name__ == "__main__":
    main()
