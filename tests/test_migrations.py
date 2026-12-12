import subprocess
import sys

from sqlalchemy import text

from app.core.database import engine


async def test_schema_tables_extension_and_indexes_exist() -> None:
    """Verify pgvector extension, all 4 tables, HNSW index, and unique constraint exist."""
    async with engine.connect() as conn:
        ext_result = await conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        assert ext_result.scalar_one_or_none() == "vector"

        tables_result = await conn.execute(
            text(
                """
                SELECT tablename
                FROM pg_tables
                WHERE schemaname = 'public'
                  AND tablename IN ('agents', 'posts', 'routing_logs', 'comments')
                """
            )
        )
        tables = {row[0] for row in tables_result.fetchall()}
        assert tables == {"agents", "posts", "routing_logs", "comments"}

        hnsw_result = await conn.execute(
            text(
                """
                SELECT indexname
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename = 'agents'
                  AND indexname = 'ix_agents_interest_embedding_hnsw'
                """
            )
        )
        assert hnsw_result.scalar_one_or_none() == "ix_agents_interest_embedding_hnsw"

        uq_result = await conn.execute(
            text(
                """
                SELECT conname
                FROM pg_constraint
                WHERE conname = 'uq_routing_logs_post_target'
                """
            )
        )
        assert uq_result.scalar_one_or_none() == "uq_routing_logs_post_target"


def test_alembic_downgrade_and_upgrade_cleanly() -> None:
    """Verify migrations downgrade to base and upgrade back to head cleanly."""
    alembic_cmd = [sys.executable, "-m", "alembic"]

    downgrade = subprocess.run(
        [*alembic_cmd, "downgrade", "base"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert downgrade.returncode == 0, downgrade.stderr

    upgrade = subprocess.run(
        [*alembic_cmd, "upgrade", "head"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert upgrade.returncode == 0, upgrade.stderr
