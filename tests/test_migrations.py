import psycopg
import pytest

from reading_summarizer.__main__ import main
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


def test_check_tables_fails_until_the_migration_ran(
    empty_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", empty_database_url)

    assert main(["check-tables"]) == 1
    assert "raw_items" in capsys.readouterr().out

    migrate(empty_database_url)

    assert main(["check-tables"]) == 0


def test_the_release_preview_shows_the_sql_without_a_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["migration-sql"]) == 0

    sql = capsys.readouterr().out
    assert "CREATE TABLE raw_items" in sql
    assert "CREATE TABLE pipeline_runs" in sql
