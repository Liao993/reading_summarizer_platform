import psycopg

from reading_summarizer.db import migrate


def tables(url: str) -> set[str]:
    with psycopg.connect(url) as connection:
        rows = connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
        return {row[0] for row in rows}


def test_the_migration_goes_forwards_backwards_and_forwards(
    empty_database_url: str,
) -> None:
    migrate(empty_database_url)
    assert {"raw_items", "pipeline_runs"} <= tables(empty_database_url)

    migrate(empty_database_url, "base")
    assert tables(empty_database_url) == {"alembic_version"}

    migrate(empty_database_url)
    assert {"raw_items", "pipeline_runs"} <= tables(empty_database_url)
