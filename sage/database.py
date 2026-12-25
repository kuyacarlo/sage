from __future__ import annotations

import logging
from pathlib import Path

import asyncpg

from sage.config import settings

logger = logging.getLogger("database")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    def __init__(self) -> None:
        self.pool: asyncpg.Pool | None = None

    async def connect(self, url: str | None = None) -> None:
        dsn = url or settings.db_url
        self.pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=10)
        await self.run_migrations()
        logger.info("SAGE database ready")

    async def disconnect(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def run_migrations(self) -> None:
        if self.pool is None:
            raise RuntimeError("Database pool is not initialized")
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version text PRIMARY KEY,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            applied = {
                row["version"] for row in await conn.fetch("SELECT version FROM schema_migrations")
            }
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if path.name in applied:
                    continue
                async with conn.transaction():
                    await conn.execute(path.read_text(encoding="utf-8"))
                    await conn.execute(
                        "INSERT INTO schema_migrations (version) VALUES ($1)", path.name
                    )
                logger.info("Applied migration %s", path.name)


db = Database()


async def get_db_pool() -> asyncpg.Pool:
    if db.pool is None:
        raise RuntimeError("Database pool is not initialized")
    return db.pool
